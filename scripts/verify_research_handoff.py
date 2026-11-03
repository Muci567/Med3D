"""Verify packaging/edit/restore on a recorded prediction; do not rerun a model."""
import argparse
from pathlib import Path

import numpy as np

from backend.app.services.pipeline_service import mask_result
from backend.io_formats.images import read_image
from backend.mask_edit import _load_run, run_mask_edit, validate_mask_edit
from backend.model_adapters import sha256_file
from backend.pipeline import volume_digest, write_json
from backend.research_handoff import adapt_recorded_tuned_liver


def verify(image, run, output):
    image, run, output = map(Path, (image, run, output))
    before = {p.name: sha256_file(p) for p in run.iterdir() if p.is_file()}
    output.mkdir(parents=True, exist_ok=False)
    report = adapt_recorded_tuned_liver(image, run, output/'standard')
    _, mask, _ = _load_run(output/'standard')
    old_digest = volume_digest(read_image(run/'mask.nii.gz', kind='label'))
    if report['mask_volume_sha256'] != old_digest:
        raise ValueError('Packaging changed the predicted mask.')
    points = np.argwhere(mask.data == 1)
    if not len(points):
        raise ValueError('This edit demonstration needs a nonempty recorded candidate.')
    operation = {'op': 'erase', 'label_id': 1, 'slice_axis': 2, 'radius_mm': float(min(mask.spacing)/4),
                 'points_ras_mm': [mask.index_to_world(points[0]).tolist()]}
    checked = validate_mask_edit(output/'standard', [operation])
    edited = run_mask_edit(output/'standard', output/'edited', operations=[operation])
    restored = run_mask_edit(output/'edited', output/'restored', restore_run_dir=output/'standard')
    if checked['changed_voxels'] != 1 or edited['changed_voxels'] != 1:
        raise ValueError('Unexpected edit count.')
    if restored['mask_volume_sha256'] != old_digest or not mask_result(edited, output/'edited')['research_only']:
        raise ValueError('Restore or research provenance check failed.')
    if before != {p.name: sha256_file(p) for p in run.iterdir() if p.is_file()}:
        raise ValueError('Original inference files changed.')
    source_root = Path(__file__).resolve().parents[1]
    summary = {'status': 'passed', 'image_sha256': sha256_file(image), 'original_run_sha256': before['run.json'],
               'checkpoint_sha256': report.get('checkpoint_sha256'), 'standard_run_id': report['run_id'],
               'standard_mask_digest': report['mask_volume_sha256'], 'original_mask_digest': old_digest,
               'changed_voxels': edited['changed_voxels'], 'restored_digest': restored['mask_volume_sha256'],
               'source_unchanged': True, 'files_and_rgba_validated': True, 'pipeline_result_compatible': True,
               'research_status_preserved': True, 'inference_repeated': False, 'new_training': False,
               'code_sha256': {name: sha256_file(source_root/name) for name in (
                   'backend/research_handoff.py', 'backend/mask_edit.py', 'backend/app/services/pipeline_service.py',
                   'scripts/predict_tuned_liver.py', 'scripts/verify_research_handoff.py')},
               'output': str(output.resolve()),
               'interpretation': 'Deliberate one-voxel edit/restore; functional verification only. Accuracy conclusions unchanged.'}
    write_json(output/'verification.json', summary)
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('image', 'run', 'output'):
        parser.add_argument('--' + name, required=True, type=Path)
    args = parser.parse_args()
    result = verify(args.image, args.run, args.output)
    print(f"Research handoff verification: {result['status']}; no new inference.")
