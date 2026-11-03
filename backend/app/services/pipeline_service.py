"""Platform orchestration delegates algorithms to their existing owners."""
from pathlib import Path

import numpy as np

from backend.pipeline import run_segmentation
from backend.mask_edit import run_mask_edit
from backend.io_formats.images import read_image


def segment_case(source, output_dir, request, *, modality, model_cache):
    report = run_segmentation(
        source, output_dir, modality=modality, model_cache=str(model_cache), **request,
    )
    return mask_result(report, output_dir)


def mask_result(report, output_dir):
    mask = read_image(Path(output_dir) / "mask.nii.gz", kind="label")
    counts = np.count_nonzero(mask.data == report["target"]["label_id"], axis=(0, 1))
    candidates = np.flatnonzero(counts == counts.max())
    return {
        "method": report["method"], "target": report["target"],
        "original_method": report.get("original_method", report["method"]),
        "geometry": report["result"], "model": report["model"],
        "targets": report.get("targets", [report["target"]]),
        "run_id": report["run_id"], "lineage": report.get("lineage", {}),
        "manually_edited": report.get("manually_edited", False),
        **{key: report[key] for key in ("research_only", "manual_review_required", "label_scope", "inference_provenance") if key in report},
        "changed_voxels": report.get("changed_voxels", 0),
        "source_volume_sha256": report["source_volume_sha256"],
        "mask_volume_sha256": report["mask_volume_sha256"],
        "quality": report.get("quality", {}),
        "preview_z_by_label": {
            str(target["label_id"]): int(np.argmax(np.count_nonzero(mask.data == target["label_id"], axis=(0, 1))))
            for target in report.get("targets", [report["target"]]) if target["voxel_count"]
        },
        "files": report["files"],
        "preview_z": int(candidates[len(candidates) // 2]),
    }


def edit_case(parent_dir, output_dir, request, *, restore_dir=None):
    report = run_mask_edit(parent_dir, output_dir, operations=request.get("operations"),
                           restore_run_dir=restore_dir)
    return mask_result(report, output_dir)


def reconstruct_case(mask_path, output_dir, request, *, label_id, case_info, source_volume_mm3):
    from backend.algorithms.reconstruction.pipeline import run_reconstruction

    manifest = run_reconstruction(
        mask_path, Path(output_dir) / "model.stl", label_id=label_id,
        case_info=case_info, source_volume_mm3=source_volume_mm3, **request,
    )
    return {
        "manifest": manifest,
        "files": [entry["file"] for entry in manifest["lods"].values()]
        + [manifest["report_file"], "model_manifest.json"],
    }
