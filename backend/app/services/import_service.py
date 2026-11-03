"""Offline preparation of a NEW demo workspace from a verified recorded run.

Never call this against an active or existing workspace. No inference is run,
and imported results keep their original run, model and research identities.
"""
from copy import deepcopy
from pathlib import Path
import shutil
from uuid import uuid4

from backend.app.services.pipeline_service import mask_result
from backend.io_formats.images import read_image, write_image
from backend.mask_edit import _load_run
from backend.model_adapters import sha256_file
from backend.pipeline import volume_digest, write_json


def prepare_recorded_demo(image_path, run_dir, workspace, *, provenance):
    from backend.app.tasks.manager import utc_now

    image_path, run_dir, workspace = map(Path, (image_path, run_dir, workspace))
    if workspace.exists():
        raise FileExistsError('Use a new isolated workspace; existing cases are never changed.')
    source_hash = sha256_file(image_path)
    if source_hash != provenance.get('input_file_sha256'):
        raise ValueError('Source file differs from the pinned provenance SHA256.')
    report, _, _ = _load_run(run_dir)
    if report.get('method') not in {'liver-ai', 'organs-ai', 'research-liver-tumour'}:
        raise ValueError('Offline demo import supports recorded liver, organs and research-liver AI runs only.')
    image = read_image(image_path, modality=report['source'].get('modality', 'CT'))
    if volume_digest(image) != report['source_volume_sha256']:
        raise ValueError('Recorded prediction belongs to a different source volume.')
    files = report.get('files')
    allowed = {'mask.nii.gz', 'label.json', 'quality.json', 'run.json', 'preprocessed.nii.gz'}
    if (not isinstance(files, list) or not set(('mask.nii.gz','label.json','quality.json','run.json')) <= set(files)
            or any(name not in allowed or not (run_dir/name).is_file() for name in files)):
        raise ValueError('Unsupported or incomplete recorded-run file manifest.')
    before = {name: sha256_file(run_dir/name) for name in files}
    case_id, task_id = str(uuid4()), str(uuid4())
    workspace.mkdir(parents=True, exist_ok=False)
    case_dir = workspace/'cases'/case_id
    case_dir.mkdir(parents=True)
    write_image(image, case_dir/'source.nii.gz')
    if volume_digest(read_image(case_dir/'source.nii.gz', modality=image.modality)) != report['source_volume_sha256']:
        raise ValueError('Saving source changed its volume identity.')
    destination = workspace/'tasks'/task_id/'result'
    destination.mkdir(parents=True)
    for name in files:
        shutil.copy2(run_dir/name, destination/name)
    _load_run(destination)
    if before != {name: sha256_file(destination/name) for name in files}:
        raise ValueError('Copying changed a recorded result file.')
    parameters = {'method': report['method']}
    if report['method'] == 'organs-ai':
        parameters['ai_targets'] = [item['name'] for item in report['targets']]
    result = mask_result(report, destination)
    result['downloads'] = {name: f'/api/tasks/{task_id}/files/{name}' for name in files}
    task = {'task_id': task_id, 'case_id': case_id, 'kind': 'segmentation', 'status': 'SUCCESS',
            'parameters': parameters, 'source_task_id': None, 'created_at': utc_now(),
            'started_at': None, 'finished_at': utc_now(), 'error': None, 'result': result,
            'imported': True, 'imported_from_run_id': report['run_id'],
            'imported_run_created_at': report['created_at_utc'], 'inference_repeated': False}
    case = {'case_id': case_id, 'created_at': utc_now(), 'display_name': provenance.get('name', image_path.name),
            'upload_type': 'nifti', 'geometry': image.metadata(), 'segmentation_task_id': task_id,
            'reconstruction_task_id': None, 'active_task_id': None, 'latest_task_id': task_id,
            'provenance': {**deepcopy(provenance), 'source_file_sha256': sha256_file(case_dir/'source.nii.gz'),
                           'imported_run_id': report['run_id'], 'inference_created_at': report['created_at_utc']}}
    write_json(destination.parent/'task.json', task)
    write_json(case_dir/'case.json', case)
    return {'workspace': str(workspace.resolve()), 'case_id': case_id, 'task_id': task_id,
            'source_run_id': report['run_id'], 'source_file_sha256': source_hash,
            'source_run_file_sha256': before['run.json'], 'inference_repeated': False}
