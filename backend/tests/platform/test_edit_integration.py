"""Integration regressions for immutable editing, label identity and reports."""
import base64
import hashlib
from io import BytesIO
import json

from docx import Document
from fastapi.testclient import TestClient
import numpy as np
from PIL import Image
import pytest

from backend.algorithms.volume import ImageVolume
from backend.app.main import create_app
from backend.io_formats.images import read_image
from backend.tests.platform.test_platform import client, image_bytes, segment, upload, wait_task


def erase(affine, *, label=1, point=(5, 8, 7), radius=.1):
    return {"op": "erase", "label_id": label, "points_ras_mm": [(affine @ [*point, 1])[:3].tolist()],
            "radius_mm": radius, "slice_axis": 2}


def reconstruct(client, case, task, label=1):
    return wait_task(client, client.post(f"/api/cases/{case['case_id']}/reconstruct", json={
        "source_task_id": task['task_id'], "label_id": label, "smoothing_iterations": 0,
    }))


def png():
    buffer = BytesIO()
    Image.new('RGB', (20, 20), (20, 30, 40)).save(buffer, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode()


@pytest.mark.parametrize('reflect', [False, True])
def test_edit_save_reconstruct_restore_preserves_parent_and_affine(client, reflect):
    case, affine = upload(client, reflect=reflect)
    original = segment(client, case)
    old_model = reconstruct(client, case, original)
    assert old_model['status'] == 'SUCCESS'
    store = client.app.state.tasks
    source_mask = store.task_dir(original['task_id']) / 'result/mask.nii.gz'
    original_hash = hashlib.sha256(source_mask.read_bytes()).hexdigest()
    payload = {'source_task_id': original['task_id'], 'operations': [erase(affine)]}
    edited = wait_task(client, client.post(f"/api/cases/{case['case_id']}/mask-edits", json=payload))
    assert edited['status'] == 'SUCCESS', edited
    assert edited['result']['target']['voxel_count'] == 899
    assert edited['result']['target']['volume_ml'] == pytest.approx(8.091)
    assert edited['result']['manually_edited']
    assert edited['result']['original_method'] == 'threshold'
    assert edited['result']['lineage']['parent_run_id'] == original['result']['run_id']
    assert hashlib.sha256(source_mask.read_bytes()).hexdigest() == original_hash
    saved = read_image(store.task_dir(edited['task_id']) / 'result/mask.nii.gz', kind='label')
    np.testing.assert_allclose(saved.affine, affine, atol=1e-5)
    assert client.get(f"/api/cases/{case['case_id']}").json()['reconstruction_task_id'] is None
    assert client.post(f"/api/tasks/{old_model['task_id']}/report", json={'screenshot_base64':png()}).status_code == 409
    # A stale page cannot write over the new current version.
    assert client.post(f"/api/cases/{case['case_id']}/mask-edits", json=payload).status_code == 409
    assert client.post(f"/api/cases/{case['case_id']}/reconstruct", json={'source_task_id':original['task_id']}).status_code == 409
    new_model = reconstruct(client, case, edited)
    assert new_model['status'] == 'SUCCESS', new_model
    manifest = new_model['result']['manifest']
    assert manifest['source_voxel_volume_mm3'] == pytest.approx(8091)
    assert manifest['processing']['source_mask_sha256'] == hashlib.sha256((store.task_dir(edited['task_id']) / 'result/mask.nii.gz').read_bytes()).hexdigest()
    restored = wait_task(client, client.post(f"/api/cases/{case['case_id']}/mask-edits", json={
        'source_task_id':edited['task_id'], 'restore_task_id':original['task_id'],
    }))
    assert restored['status'] == 'SUCCESS', restored
    assert restored['result']['target']['voxel_count'] == 900
    assert restored['result']['mask_volume_sha256'] == original['result']['mask_volume_sha256']
    assert restored['result']['original_method'] == 'threshold'
    assert restored['task_id'] not in {original['task_id'], edited['task_id']}
    assert len(client.get(f"/api/cases/{case['case_id']}/versions").json()['versions']) == 3


def test_multi_organ_http_selects_label_and_protects_other_organ(client, monkeypatch):
    from backend import model_adapters
    calls = []
    def model(volume, **kwargs):
        calls.append(kwargs)
        data = np.zeros(volume.data.shape, dtype=np.uint8)
        data[5:10,4:14,3:12] = 2
        data[10:15,4:14,3:12] = 3
        return ImageVolume(data, volume.affine, 'CT', 'label', 'label'), {'adapter':'TEST_DOUBLE'}
    monkeypatch.setattr(model_adapters, 'organs_ai', model)
    case, affine = upload(client)
    original = wait_task(client, client.post(f"/api/cases/{case['case_id']}/segment", json={'method':'organs-ai','ai_targets':['kidney_left','kidney_right']}))
    assert original['status'] == 'SUCCESS', original
    assert calls[0]['targets'] == ['kidney_left','kidney_right']
    assert [target['label_id'] for target in original['result']['targets']] == [2,3]
    world = (affine @ [10,8,7,1])[:3].tolist()
    edited = wait_task(client, client.post(f"/api/cases/{case['case_id']}/mask-edits", json={
        'source_task_id':original['task_id'], 'operations':[{'op':'brush','label_id':2,'points_ras_mm':[world],'radius_mm':.1,'slice_axis':2}],
    }))
    assert edited['status'] == 'SUCCESS', edited
    assert edited['result']['changed_voxels'] == 0
    assert edited['result']['segmentation_parameters'] == original['parameters']
    assert [target['voxel_count'] for target in edited['result']['targets']] == [450,450]
    mesh = reconstruct(client, case, edited, label=3)
    assert mesh['status'] == 'SUCCESS'
    assert mesh['result']['manifest']['label_id'] == 3
    assert mesh['result']['manifest']['case_info']['body_part'] == 'kidney_right'
    assert client.get(f"/api/cases/{case['case_id']}/preview?label_id=1").status_code == 422
    assert client.post(f"/api/cases/{case['case_id']}/reconstruct",json={'label_id':1}).status_code == 409


def test_failed_edit_keeps_current_result_and_model_and_cross_case_restore_rejected(client):
    case, affine = upload(client)
    original = segment(client, case)
    model = reconstruct(client, case, original)
    operation = erase(affine)
    operation['points_ras_mm'] = [[1e6,1e6,1e6]]
    failed = wait_task(client, client.post(f"/api/cases/{case['case_id']}/mask-edits",json={
        'source_task_id':original['task_id'],'operations':[operation],
    }))
    assert failed['status'] == 'FAILED'
    current = client.get(f"/api/cases/{case['case_id']}").json()
    assert current['segmentation_task_id'] == original['task_id']
    assert current['reconstruction_task_id'] == model['task_id']
    other, _ = upload(client)
    other_mask = segment(client, other)
    assert client.post(f"/api/cases/{case['case_id']}/mask-edits", json={
        'source_task_id':original['task_id'],'restore_task_id':other_mask['task_id'],
    }).status_code == 409
    unrelated = segment(client, case)
    failed_restore = wait_task(client, client.post(f"/api/cases/{case['case_id']}/mask-edits",json={
        'source_task_id':unrelated['task_id'],'restore_task_id':original['task_id'],
    }))
    assert failed_restore['status'] == 'FAILED' and 'same source and version root' in failed_restore['error']['message']


@pytest.mark.parametrize('operation', [
    {'op':'typo','label_id':1,'seed_ras_mm':[0,0,0]},
    {'op':'erase','label_id':1,'points_ras_mm':[[0,0,0]],'radius_mm':-1},
    {'op':'fill','label_id':1,'seed_ras_mm':[0,0,0],'overwrite':True},
])
def test_invalid_edit_request_is_rejected_before_task_creation(client, operation):
    case, _ = upload(client)
    original = segment(client, case)
    assert client.post(f"/api/cases/{case['case_id']}/mask-edits",json={'source_task_id':original['task_id'],'operations':[operation]}).status_code == 422


def test_screenshot_report_has_image_quality_and_trace_without_overwriting_base(client):
    case, _ = upload(client)
    original = segment(client, case)
    model = reconstruct(client, case, original)
    base_url = model['result']['downloads']['model_report.docx']
    base_bytes = client.get(base_url).content
    response = client.post(f"/api/tasks/{model['task_id']}/report",json={'screenshot_base64':png()})
    assert response.status_code == 200, response.text
    document = Document(BytesIO(response.content))
    text = '\n'.join(paragraph.text for paragraph in document.paragraphs)
    assert len(document.inline_shapes) == 1
    for expected in ['基础表面检查: 通过','自相交检测: 未检查','顶点流形检查: 未检查',case['case_id'],original['task_id'],model['task_id'],'RAS / mm','源掩膜文件 SHA256']:
        assert expected in text
    assert '自相交检测: 未发现' not in text
    assert client.get(base_url).content == base_bytes
    bad = client.post(f"/api/tasks/{model['task_id']}/report",json={'screenshot_base64':'data:image/png;base64,not-base64'})
    assert bad.status_code == 422
    assert client.post(f"/api/tasks/{original['task_id']}/report",json={'screenshot_base64':png()}).status_code == 409


@pytest.mark.parametrize('parameters', [
    {'method':'organs-ai','ai_targets':[]}, {'method':'organs-ai','ai_targets':['nerve']},
    {'method':'organs-ai','ai_targets':['kidney_left','kidney_left']},
    {'method':'organs-ai','fill_holes':True}, {'method':'liver-ai','ai_targets':['liver']},
])
def test_invalid_multi_ai_requests_rejected(client, parameters):
    case, _ = upload(client)
    assert client.post(f"/api/cases/{case['case_id']}/segment",json=parameters).status_code == 422


def test_source_is_explicit_and_never_inferred_from_filename(client):
    raw, _ = image_bytes()
    unknown = client.post('/api/cases',files=[('files',('liver_LiTS_fake.nii',raw))]).json()
    assert unknown['provenance']['kind'] == 'unverified'
    assert unknown['provenance']['verification'] == 'not_verified'
    assert len(unknown['provenance']['source_file_sha256']) == 64
    missing = client.post('/api/cases',files=[('files',('image.nii',raw))],data={'source_kind':'public'})
    assert missing.status_code == 422
    public = client.post('/api/cases',files=[('files',('image.nii',raw))],data={
        'source_kind':'public','source_name':'Test declared source','source_url':'https://example.org/data','source_license':'test-only',
    }).json()
    assert public['provenance']['verification'] == 'user_declared'
    assert public['segmentation_task_id'] is None and public['reconstruction_task_id'] is None
    assert client.get(f"/api/cases/{public['case_id']}/versions").json()['versions'] == []


def test_failed_resegmentation_retains_last_success_within_same_immutable_case(client):
    case, _ = upload(client)
    original = segment(client, case)
    model = reconstruct(client, case, original)
    failed = segment(client, case, lower=900, upper=1000)
    assert failed['status'] == 'FAILED'
    current = client.get(f"/api/cases/{case['case_id']}").json()
    assert current['segmentation_task_id'] == original['task_id']
    assert current['reconstruction_task_id'] == model['task_id']


def test_versions_survive_restart_and_empty_edit_cannot_reconstruct(tmp_path):
    root = tmp_path / 'workspace'
    with TestClient(create_app(root)) as client:
        case, affine = upload(client)
        original = segment(client, case)
        operation = erase(affine, point=(10,10,7), radius=100)
        operation['slice_axis'] = None
        edited = wait_task(client,client.post(f"/api/cases/{case['case_id']}/mask-edits",json={
            'source_task_id':original['task_id'],'operations':[operation],
        }))
        assert edited['status'] == 'SUCCESS', edited
        assert edited['result']['target']['voxel_count'] == 0
        assert client.post(f"/api/cases/{case['case_id']}/reconstruct",json={}).status_code == 409
    with TestClient(create_app(root)) as client:
        assert client.get(f"/api/cases/{case['case_id']}").json()['segmentation_task_id'] == edited['task_id']
        assert len(client.get(f"/api/cases/{case['case_id']}/versions").json()['versions']) == 2


@pytest.mark.parametrize('method', ['threshold', 'region-grow'])
def test_original_parameters_survive_legacy_edit_chain_restore_and_restart(tmp_path, method):
    root = tmp_path / 'workspace'
    with TestClient(create_app(root)) as client:
        case, affine = upload(client)
        parameters = {'method': method, 'lower': 350, 'upper': 650, 'label_id': 7,
                      'label_name': 'review_target', 'fill_holes': True, 'keep_components': 2}
        if method == 'region-grow':
            parameters['seeds_ras_mm'] = [(affine @ [8, 8, 7, 1])[:3].tolist()]
        original = wait_task(client, client.post(f"/api/cases/{case['case_id']}/segment", json=parameters))
        expected = original['parameters']
        parent = original
        for _ in range(2):
            parent = wait_task(client, client.post(f"/api/cases/{case['case_id']}/mask-edits", json={
                'source_task_id': parent['task_id'], 'operations': [erase(affine, label=7)],
            }))
            assert parent['status'] == 'SUCCESS', parent
            assert parent['result']['segmentation_parameters'] == expected
        restored = wait_task(client, client.post(f"/api/cases/{case['case_id']}/mask-edits", json={
            'source_task_id': parent['task_id'], 'restore_task_id': original['task_id'],
        }))
        assert restored['status'] == 'SUCCESS', restored
        # Derive the response for pre-existing tasks; never rewrite their immutable JSON.
        saved = root / 'tasks' / restored['task_id'] / 'task.json'
        before = saved.read_bytes()
        assert 'segmentation_parameters' not in json.loads(before)['result']
    with TestClient(create_app(root)) as client:
        assert client.get(f"/api/tasks/{restored['task_id']}").json()['result']['segmentation_parameters'] == expected
        assert saved.read_bytes() == before


def test_preview_rejects_stale_or_cross_case_version_instead_of_showing_new_mask(client):
    case, affine = upload(client)
    url = f"/api/cases/{case['case_id']}/preview?z=7&label_id=1"
    assert client.get(url + '&run=').status_code == 200
    original = segment(client, case)
    pinned = url + '&run=' + original['task_id']
    assert client.get(pinned).status_code == 200
    assert client.get(url + '&run=').status_code == 409
    edited = wait_task(client, client.post(f"/api/cases/{case['case_id']}/mask-edits", json={
        'source_task_id': original['task_id'], 'operations': [erase(affine)],
    }))
    assert edited['status'] == 'SUCCESS'
    assert client.get(pinned).status_code == 409
    assert client.get(pinned + '&overlay=false').status_code == 409
    assert client.get(url + '&run=' + edited['task_id']).status_code == 200
    other, _ = upload(client)
    other_mask = segment(client, other)
    assert client.get(url + '&run=' + other_mask['task_id']).status_code == 409
    assert client.get(url).status_code == 200  # Unpinned v1 clients remain compatible.


def polygon(affine, *, mode='erase', label=1):
    return {'op': 'polygon', 'mode': mode, 'label_id': label, 'slice_axis': 2,
            'vertices_ras_mm': [(affine @ [x, y, 7, 1])[:3].tolist()
                                for x, y in [(6, 6), (8, 6), (8, 8), (6, 8)]]}


@pytest.mark.parametrize('reflect', [False, True])
def test_polygon_dry_run_and_save_match_without_publishing_or_mutating_parent(client, reflect):
    case, affine = upload(client, reflect=reflect)
    original = segment(client, case)
    store = client.app.state.tasks
    parent = store.task_dir(original['task_id']) / 'result'
    before = {p.name: p.read_bytes() for p in parent.iterdir() if p.is_file()}
    url = f"/api/cases/{case['case_id']}/mask-edits"
    payload = {'source_task_id': original['task_id'], 'operations': [polygon(affine)]}
    tasks_before = set(store.tasks)
    case_before = store.get_case(case['case_id'])
    response = client.post(url + '/validate', json=payload)
    assert response.status_code == 200, response.text
    check = response.json()
    assert check['preview_only'] and not check['files_published']
    assert check['operation_changed_voxels'] == [9] and check['changed_voxels'] == 9
    assert check['source_task_id'] == original['task_id']
    assert set(store.tasks) == tasks_before
    assert store.get_case(case['case_id']) == case_before
    # Execute the operations in order; erase then re-add has zero net effect.
    both = {**payload, 'operations': [polygon(affine), polygon(affine, mode='add')]}
    checked = client.post(url + '/validate', json=both).json()
    assert checked['operation_changed_voxels'] == [9, 9] and checked['changed_voxels'] == 0
    edited = wait_task(client, client.post(url, json=payload))
    assert edited['status'] == 'SUCCESS', edited
    assert edited['result']['changed_voxels'] == check['changed_voxels']
    saved = read_image(store.task_dir(edited['task_id']) / 'result/mask.nii.gz', kind='label')
    np.testing.assert_allclose(saved.affine, affine, atol=1e-5)
    assert before == {p.name: p.read_bytes() for p in parent.iterdir() if p.is_file()}
    assert client.post(url + '/validate', json=payload).status_code == 409


def test_dry_run_reports_failed_stroke_and_rejects_cross_case_and_racing_version(client, monkeypatch):
    from backend import mask_edit
    case, affine = upload(client)
    original = segment(client, case)
    store = client.app.state.tasks
    url = f"/api/cases/{case['case_id']}/mask-edits/validate"
    payload = {'source_task_id': original['task_id'], 'operations': [erase(affine), polygon(affine)]}
    payload['operations'][1]['max_volume_mm3'] = 1
    count = len(store.tasks)
    response = client.post(url, json=payload)
    assert response.status_code == 422
    assert response.json()['detail']['operation_index'] == 1
    assert len(store.tasks) == count
    assert store.get_case(case['case_id'])['segmentation_task_id'] == original['task_id']
    other, _ = upload(client)
    other_task = segment(client, other)
    assert client.post(url, json={**payload, 'source_task_id': other_task['task_id']}).status_code == 409
    validate = mask_edit.validate_mask_edit

    def advance_case(*args, **kwargs):
        result = validate(*args, **kwargs)
        segment(client, case)
        return result

    monkeypatch.setattr(mask_edit, 'validate_mask_edit', advance_case)
    assert client.post(url, json={**payload, 'operations': [erase(affine)]}).status_code == 409


@pytest.mark.parametrize('extra', [
    {'vertices_ras_mm': [[0, 0, 0], [1, 0, 0]]},
    {'slice_axis': None}, {'radius_mm': 3}, {'mode': 'paint'},
])
def test_polygon_http_rejects_ambiguous_or_incomplete_parameters(client, extra):
    case, affine = upload(client)
    original = segment(client, case)
    response = client.post(f"/api/cases/{case['case_id']}/mask-edits/validate", json={
        'source_task_id': original['task_id'], 'operations': [{**polygon(affine), **extra}],
    })
    assert response.status_code == 422
