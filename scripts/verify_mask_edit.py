"""Reproducible member-1 handoff using an existing successful segmentation.

Deliberately erase/repaint one interior voxel to test editing, not to claim a
medical correction or improved accuracy. Inputs and existing runs stay intact.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from scipy import ndimage

from backend.io_formats.images import read_image
from backend.mask_edit import run_mask_edit
from backend.model_adapters import sha256_file
from backend.pipeline import git_revision, volume_digest, write_json


def verify(parent_run, output, *, reconstruct=False):
    parent_run, output = Path(parent_run), Path(output)
    if output.exists():
        raise FileExistsError("Verification output must be a new directory.")
    parent = json.loads((parent_run / "run.json").read_text(encoding="utf-8"))
    mask = read_image(parent_run / "mask.nii.gz", kind="label")
    label_id = parent["target"]["label_id"]
    target = mask.data == label_id
    if not target.any():
        raise ValueError("Verification requires a nonempty target label.")
    before = {name: sha256_file(parent_run / name) for name in ("mask.nii.gz", "run.json", "label.json")}
    interior_distance = ndimage.distance_transform_edt(np.pad(target, 1), sampling=mask.spacing)[1:-1, 1:-1, 1:-1]
    index = np.unravel_index(int(np.argmax(interior_distance)), target.shape)
    point = mask.index_to_world(index).tolist()
    operation = {"op": "erase", "label_id": label_id, "points_ras_mm": [point],
                 "radius_mm": float(mask.spacing.min() * 0.4), "slice_axis": 2}
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / "erase-operations.json", [operation])
    erased = run_mask_edit(parent_run, output / "01-erased", operations=[operation])
    painted = run_mask_edit(output / "01-erased", output / "02-repainted", operations=[{**operation, "op": "brush"}])
    restored = run_mask_edit(output / "01-erased", output / "03-restored", restore_run_dir=parent_run)
    if erased["changed_voxels"] != 1 or painted["changed_voxels"] != 1:
        raise RuntimeError("Expected exactly one deliberately changed voxel per edit.")
    for report in (painted, restored):
        if report["mask_volume_sha256"] != volume_digest(mask):
            raise RuntimeError("Repaint/restore did not recover the original mask.")
    after = {name: sha256_file(parent_run / name) for name in before}
    if before != after:
        raise RuntimeError("An original input was modified.")
    summary = {"schema_version": "1.0", "status": "success", "git": git_revision(),
               "purpose": "deliberate one-voxel edit/repaint/restore; not a medical correction or accuracy test",
               "source_method": parent["method"], "source_run_id": parent["run_id"],
               "source_mask_sha256": before["mask.nii.gz"], "original_files_unchanged": before == after,
               "shape": list(mask.data.shape), "affine_ras_mm": mask.affine.tolist(),
               "edit_point_ras_mm": point, "edited_voxels": erased["changed_voxels"],
               "changed_volume_mm3": erased["changed_volume_mm3"],
               "original_volume_ml": parent["target"]["volume_ml"], "edited_volume_ml": erased["target"]["volume_ml"],
               "repaint_matches_original": painted["mask_volume_sha256"] == parent["mask_volume_sha256"],
               "restore_matches_original": restored["mask_volume_sha256"] == parent["mask_volume_sha256"],
               "new_run_ids": [report["run_id"] for report in (erased, painted, restored)],
               "reconstruction": "not requested"}
    if reconstruct:
        from backend.algorithms.reconstruction.pipeline import run_reconstruction
        manifest = run_reconstruction(output / "01-erased" / "mask.nii.gz", output / "mesh" / "edited.stl",
                                      label_id=label_id, source_volume_mm3=erased["target"]["volume_mm3"],
                                      case_info={"anon_code": "PUBLIC_EDIT_DEMO", "body_part": erased["target"]["name"]})
        summary["reconstruction"] = {"status": "success", "volume_mm3": manifest["volume_mm3"],
                                     "quality_scope": manifest["quality_check"]["scope"],
                                     "unchecked": manifest["quality_check"]["unchecked"]}
    write_json(output / "verification.json", summary)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parent_run", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reconstruct", action="store_true")
    arguments = parser.parse_args()
    print(json.dumps(verify(arguments.parent_run, arguments.output, reconstruct=arguments.reconstruct),
                     ensure_ascii=False, indent=2, allow_nan=False))
