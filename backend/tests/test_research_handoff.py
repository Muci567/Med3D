"""Research packaging must survive real editing contracts without promotion."""
from copy import deepcopy
from io import BytesIO
import json
from uuid import uuid4

from docx import Document
import numpy as np
import pytest

from backend.app.services.pipeline_service import mask_result
from backend.app.services.import_service import prepare_recorded_demo
from backend.app.main import create_app
from fastapi.testclient import TestClient
from backend.algorithms.volume import ImageVolume
from backend.io_formats.images import read_image, write_image
from backend.mask_edit import _load_run, run_mask_edit, validate_mask_edit
from backend.model_adapters import sha256_file
from backend.pipeline import volume_digest, write_json
from backend.research_handoff import adapt_recorded_tuned_liver, publish_tuned_liver, SCOPE
from backend.tests.platform.test_platform import client, segment, upload, wait_task


def legacy(tmp_path):
    image_path = tmp_path / 'ct.nii.gz'
    data = np.zeros((14, 12, 8), np.float32)
    affine = np.array([[0, -1.5, 0, 30], [-2, 0, 0, 40], [0, 0, 3, -20], [0, 0, 0, 1.]])
    write_image(ImageVolume(data, affine, 'CT', 'HU'), image_path)
    mask = np.zeros(data.shape, np.uint8)
    mask[3:10, 3:9, 2:6] = 1
    old = tmp_path / 'legacy'
    old.mkdir()
    write_image(ImageVolume(mask, affine, 'CT', 'label', 'label'), old/'mask.nii.gz')
    write_json(old/'label.json', {'labels': {'0': {'name': 'background'}, '1': {'name': 'candidate'}}})
    write_json(old/'quality.json', {'manual_review_required': True})
    report = {'algorithm': 'supervised-liver-tumour-prototype', 'status': 'success',
              'input_sha256': sha256_file(image_path), 'human_annotation_input': False,
              'source_study': '/server/results/frozen-study', 'checkpoint_sha256': 'a' * 64,
              'selected_step': 100, 'production_label_64_modified': False,
              'files': {name: sha256_file(old/name) for name in ('mask.nii.gz', 'label.json', 'quality.json')}}
    write_json(old/'run.json', report)
    return image_path, old


def test_legacy_conversion_edit_restore_retains_identity_and_research_flags(tmp_path):
    image_path, old = legacy(tmp_path)
    before = {p.name: p.read_bytes() for p in old.iterdir()}
    output = tmp_path/'standard'
    report = adapt_recorded_tuned_liver(image_path, old, output)
    loaded, mask, dictionary = _load_run(output)
    assert loaded['run_id'] == report['run_id']
    assert report['source_volume_sha256'] == volume_digest(read_image(image_path, modality='CT'))
    assert report['mask_volume_sha256'] == volume_digest(read_image(old/'mask.nii.gz', kind='label'))
    assert dictionary['labels']['1']['color'] == [245, 150, 45, 255]
    assert report['inference_provenance']['adapted_record']['original_run']['checkpoint_sha256'] == 'a' * 64
    operation = {'op': 'polygon', 'mode': 'erase', 'label_id': 1, 'slice_axis': 2,
                 'vertices_ras_mm': [mask.index_to_world([x, y, 3]).tolist() for x, y in [(4,4),(6,4),(6,6),(4,6)]]}
    assert validate_mask_edit(output, [operation])['changed_voxels'] == 9
    edited = run_mask_edit(output, tmp_path/'edited', operations=[operation])
    restored = run_mask_edit(tmp_path/'edited', tmp_path/'restored', restore_run_dir=output)
    for result in (report, edited, restored):
        assert result['research_only'] and result['manual_review_required'] and result['label_scope'] == SCOPE
        assert result['model']['research_only']
        assert mask_result(result, output if result is report else tmp_path/('edited' if result is edited else 'restored'))['research_only']
    assert restored['mask_volume_sha256'] == report['mask_volume_sha256']
    assert before == {p.name: p.read_bytes() for p in old.iterdir()}
    with pytest.raises(FileExistsError):
        adapt_recorded_tuned_liver(image_path, old, output)


@pytest.mark.parametrize('changed', ['image', 'mask', 'dictionary', 'quality'])
def test_legacy_conversion_rejects_changed_input_before_publication(tmp_path, changed):
    image_path, old = legacy(tmp_path)
    path = {'image': image_path, 'mask': old/'mask.nii.gz', 'dictionary': old/'label.json', 'quality': old/'quality.json'}[changed]
    with path.open('ab') as stream:
        stream.write(b'changed')
    with pytest.raises(ValueError, match='differs'):
        adapt_recorded_tuned_liver(image_path, old, tmp_path/'rejected')
    assert not (tmp_path/'rejected').exists()


def test_publisher_supports_empty_candidates_but_never_unregistered_labels(tmp_path):
    image_path, old = legacy(tmp_path)
    image = read_image(image_path, modality='CT')
    provenance = json.loads((old/'run.json').read_text())
    mask = ImageVolume(np.zeros(image.data.shape, np.uint8), image.affine, 'CT', 'label', 'label')
    report = publish_tuned_liver(image, mask, tmp_path/'empty', provenance=provenance)
    _load_run(tmp_path/'empty')
    assert report['empty_result'] and report['targets'][0]['voxel_count'] == 0
    assert report['quality']['1']['manual_review_required']
    data = np.zeros(image.data.shape, np.uint8); data[3,3,3] = 64
    with pytest.raises(ValueError, match='only labels 0 and 1'):
        publish_tuned_liver(image, ImageVolume(data, image.affine, 'CT', 'label', 'label'), tmp_path/'bad', provenance=provenance)
    assert not (tmp_path/'bad').exists()


def test_research_warning_survives_http_edit_reconstruction_and_report(client):
    case, affine = upload(client)
    baseline = segment(client, case)
    store = client.app.state.tasks
    source = read_image(store.case_dir(case['case_id'])/'source.nii.gz', modality='CT')
    mask = read_image(store.task_dir(baseline['task_id'])/'result/mask.nii.gz', kind='label', modality='CT')
    task_id = str(uuid4())
    directory = store.task_dir(task_id)/'result'
    report = publish_tuned_liver(source, mask, directory, provenance={
        'algorithm': 'supervised-liver-tumour-prototype', 'human_annotation_input': False,
        'checkpoint_sha256': 'b' * 64, 'input_sha256': sha256_file(store.case_dir(case['case_id'])/'source.nii.gz')})
    task = deepcopy(baseline)
    task.update(task_id=task_id, parameters={'method': 'research-liver-tumour'}, result=mask_result(report, directory))
    with store.lock:
        store.tasks[task_id] = task
        store._save_task(task)
        store.cases[case['case_id']].update(segmentation_task_id=task_id, latest_task_id=task_id)
        store._save_case(store.cases[case['case_id']])
    operation = {'op': 'erase', 'label_id': 1, 'slice_axis': 2, 'radius_mm': .1,
                 'points_ras_mm': [(affine @ [5,8,7,1])[:3].tolist()]}
    edited = wait_task(client, client.post(f"/api/cases/{case['case_id']}/mask-edits", json={'source_task_id': task_id, 'operations': [operation]}))
    assert edited['status'] == 'SUCCESS' and edited['result']['research_only']
    model = wait_task(client, client.post(f"/api/cases/{case['case_id']}/reconstruct", json={'source_task_id': edited['task_id'], 'smoothing_iterations': 0}))
    assert model['status'] == 'SUCCESS', model
    assert model['result']['manifest']['case_info']['research_only']
    doc = Document(BytesIO(client.get(model['result']['downloads']['model_report.docx']).content))
    text = '\n'.join(p.text for p in doc.paragraphs)
    assert '实验肿瘤候选，需人工确认' in text and SCOPE in text and 'b' * 64 in text


def test_offline_demo_import_checks_source_and_preserves_run_then_works_over_http(tmp_path):
    image, old = legacy(tmp_path)
    standard = tmp_path/'standard'
    report = adapt_recorded_tuned_liver(image, old, standard)
    workspace = tmp_path/'demo'
    provenance = {'kind': 'synthetic', 'name': 'Synthetic contract check', 'input_file_sha256': sha256_file(image)}
    with pytest.raises(ValueError, match='pinned'):
        prepare_recorded_demo(image, standard, workspace, provenance={**provenance, 'input_file_sha256': 'c' * 64})
    assert not workspace.exists()
    prepared = prepare_recorded_demo(image, standard, workspace, provenance=provenance)
    with pytest.raises(FileExistsError):
        prepare_recorded_demo(image, standard, workspace, provenance=provenance)
    assert (workspace/'tasks'/prepared['task_id']/'result/run.json').read_bytes() == (standard/'run.json').read_bytes()
    with TestClient(create_app(workspace)) as client:
        case = client.get('/api/cases/' + prepared['case_id']).json()
        task = client.get('/api/tasks/' + case['segmentation_task_id']).json()
        assert task['result']['run_id'] == report['run_id'] and task['result']['research_only']
        assert case['provenance']['inference_created_at'] == report['created_at_utc']
        assert client.get(task['result']['downloads']['label.json']).json()['scope'] == SCOPE
