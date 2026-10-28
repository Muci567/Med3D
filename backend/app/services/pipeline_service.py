"""Platform orchestration delegates algorithms to their existing owners."""
from pathlib import Path

import numpy as np

from backend.algorithms.reconstruction.pipeline import run_reconstruction
from backend.pipeline import run_segmentation
from backend.io_formats.images import read_image


def segment_case(source, output_dir, request, *, modality, model_cache):
    report = run_segmentation(
        source, output_dir, modality=modality, model_cache=str(model_cache), **request,
    )
    mask = read_image(Path(output_dir) / "mask.nii.gz", kind="label")
    counts = np.count_nonzero(mask.data == report["target"]["label_id"], axis=(0, 1))
    candidates = np.flatnonzero(counts == counts.max())
    return {
        "method": report["method"], "target": report["target"],
        "geometry": report["result"], "model": report["model"],
        "files": report["files"],
        "preview_z": int(candidates[len(candidates) // 2]),
    }


def reconstruct_case(mask_path, output_dir, request, *, label_id, case_info, source_volume_mm3):
    manifest = run_reconstruction(
        mask_path, Path(output_dir) / "model.stl", label_id=label_id,
        case_info=case_info, source_volume_mm3=source_volume_mm3, **request,
    )
    return {
        "manifest": manifest,
        "files": [entry["file"] for entry in manifest["lods"].values()]
        + [manifest["report_file"], "model_manifest.json"],
    }
