from datetime import datetime, timezone
from importlib.metadata import version
import hashlib
import json
from pathlib import Path
import subprocess
from uuid import uuid4

import numpy as np

from backend.algorithms import preprocess
from backend.algorithms.segmentation import postprocess, region_grow, threshold
from backend.algorithms.segmentation_diagnostics import mask_quality
from backend.algorithms.volume import assert_same_grid
from backend.io_formats.images import read_image, write_image
from backend.model_adapters import AI_TARGETS, sha256_file, validate_ai_targets


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def volume_digest(volume):
    digest = hashlib.sha256()
    digest.update(np.asarray(volume.data.shape, dtype="<i8").tobytes())
    digest.update(np.asarray(volume.data, dtype="<f4").tobytes(order="C"))
    digest.update(np.asarray(volume.affine, dtype="<f8").tobytes(order="C"))
    return digest.hexdigest()


def git_revision():
    try:
        root = Path(__file__).resolve().parents[1]
        revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, check=True).stdout.strip())
        return {"commit": revision, "dirty": dirty}
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "dirty": None}


def run_segmentation(input_path, output_dir, *, modality="UNKNOWN", method="threshold", lower=None,
                     upper=None, seeds_ras_mm=(), exclude_seeds_ras_mm=(), connectivity=1,
                     label_id=1, label_name="target", spacing=None,
                     orient=False, denoise=None, keep_components=None, fill_holes=False,
                     min_volume_mm3=0, max_volume_mm3=None, series_uid=None, roi_path=None,
                     model_cache="models/totalsegmentator", device="cpu", fast=True, ai_targets=None):
    output = Path(output_dir)
    if output.exists():
        raise FileExistsError(f"Output already exists; choose a new run directory: {output}")
    if method == "threshold" and (seeds_ras_mm or exclude_seeds_ras_mm
                                   or connectivity != 1 or max_volume_mm3 is not None):
        raise ValueError("Region-growing parameters apply only to region-grow.")
    if method != "region-grow" and (exclude_seeds_ras_mm or connectivity != 1):
        raise ValueError("Exclusion seeds and connectivity apply only to region-grow.")
    if connectivity not in (1, 2, 3):
        raise ValueError("Connectivity must be 1, 2 or 3 (6,18,26 neighbours).")
    if ai_targets is not None and method != "organs-ai":
        raise ValueError("ai_targets applies only to organs-ai.")
    selected = None
    if method == "organs-ai":
        selected = validate_ai_targets(["kidney_left", "kidney_right"] if ai_targets is None else ai_targets)
    if method in {"liver-ai", "organs-ai"} and (max_volume_mm3 is not None or min_volume_mm3 != 0):
        raise ValueError("AI does not accept region volume limits; apply explicit reviewed postprocessing separately.")
    original = read_image(input_path, modality=modality, series_uid=series_uid)
    processed = original
    roi = read_image(roi_path, kind="label") if roi_path else None
    if roi is not None:
        assert_same_grid(original, roi)
    if method in {"liver-ai", "organs-ai"} and (spacing is not None or orient or denoise):
        raise ValueError("AI adapter uses upstream training preprocessing; omit custom preprocessing flags.")
    if orient:
        processed = preprocess.orient_ras(processed)
    if spacing is not None:
        processed = preprocess.resample_spacing(processed, spacing)
    if denoise:
        processed = preprocess.denoise(processed, method=denoise)
    if roi is not None and (orient or spacing is not None):
        roi = preprocess.resample_to_reference(roi, processed)
    model = None
    definitions = {str(label_id): {"name": label_name, "color": [200, 60, 60, 255]}}
    if method in {"threshold", "region-grow"}:
        if lower is None or upper is None:
            raise ValueError("Semi-automatic segmentation requires explicit --lower and --upper.")
        if not label_name.strip():
            raise ValueError("Label name must not be empty.")
        if method == "threshold":
            mask = threshold(processed, lower=lower, upper=upper, label_id=label_id, roi=roi)
        else:
            mask = region_grow(processed, lower=lower, upper=upper, seeds_ras_mm=seeds_ras_mm,
                               exclude_seeds_ras_mm=exclude_seeds_ras_mm, connectivity=connectivity,
                               label_id=label_id, max_volume_mm3=max_volume_mm3, roi=roi)
    elif method == "liver-ai":
        if (roi is not None or lower is not None or upper is not None or label_id != 1
                or seeds_ras_mm or exclude_seeds_ras_mm or connectivity != 1):
            raise ValueError("Liver AI uses fixed project label 1 and does not accept threshold/region-grow/ROI options.")
        from backend.model_adapters import liver_ai
        mask, model = liver_ai(processed, cache_dir=model_cache, device=device, fast=fast)
        label_id, label_name = 1, "liver"
        definitions = {"1": {"name": "liver", **{key: value for key, value in AI_TARGETS["liver"].items() if key != "label_id"}}}
    elif method == "organs-ai":
        if (roi is not None or lower is not None or upper is not None or label_id != 1
                or seeds_ras_mm or exclude_seeds_ras_mm or connectivity != 1):
            raise ValueError("Registered AI uses fixed label IDs and does not accept threshold/region-grow/ROI options.")
        if keep_components is not None or fill_holes:
            raise ValueError("Multi-label AI preserves all components; apply reviewed per-label postprocessing separately.")
        from backend.model_adapters import organs_ai
        mask, model = organs_ai(processed, targets=selected, cache_dir=model_cache, device=device, fast=fast)
        definitions = {str(AI_TARGETS[name]["label_id"]): {"name": name, **{key: value for key, value in AI_TARGETS[name].items() if key != "label_id"}}
                       for name in selected}
    else:
        raise ValueError("Unknown segmentation method.")
    if orient or spacing is not None:
        mask = preprocess.resample_to_reference(mask, original)
    if method != "organs-ai":
        mask = postprocess(mask, label_id=label_id, keep_components=keep_components,
                           fill_holes=fill_holes, min_volume_mm3=min_volume_mm3)
    assert_same_grid(original, mask)
    targets = []
    for key, definition in definitions.items():
        count = int(np.count_nonzero(mask.data == int(key)))
        targets.append({"label_id": int(key), "name": definition["name"], "voxel_count": count,
                        "volume_mm3": count * original.voxel_volume_mm3,
                        "volume_ml": count * original.voxel_volume_mm3 / 1000})
    if not any(target["voxel_count"] for target in targets):
        raise ValueError("EMPTY_RESULT: no target voxels remain; adjust thresholds, seeds or postprocessing.")
    quality = {str(target["label_id"]): mask_quality(mask, label_ids=[target["label_id"]]) for target in targets}
    output.mkdir(parents=True, exist_ok=False)
    write_image(mask, output / "mask.nii.gz")
    write_image(processed, output / "preprocessed.nii.gz")
    write_json(output / "label.json", {"dict_version": "1.0", "task": method, "labels": {
        "0": {"name": "background", "color": [0, 0, 0, 0]},
        **definitions,
    }})
    write_json(output / "quality.json", quality)
    recorded_ai_targets = selected if method == "organs-ai" else ai_targets
    report = {
        "schema_version": "1.0", "run_id": str(uuid4()),
        "created_at_utc": datetime.now(timezone.utc).isoformat(), "method": method,
        "status": "success", "source": original.metadata(), "result": mask.metadata(),
        "source_volume_sha256": volume_digest(original), "mask_volume_sha256": volume_digest(mask),
        "target": next(target for target in targets if target["voxel_count"]), "targets": targets,
        "source_grid_restored": True, "model": model, "git": git_revision(),
        "dependencies": {p: version(p) for p in ["med3d-imaging", "numpy", "scipy", "nibabel", "SimpleITK", "pydicom"]},
        "accuracy_validation": "not performed; requires independent human-annotated held-out cases",
        "quality": quality,
        "segmentation_parameters": {
            "method": method, "lower": lower, "upper": upper,
            "seeds_ras_mm": [list(point) for point in seeds_ras_mm],
            "exclude_seeds_ras_mm": [list(point) for point in exclude_seeds_ras_mm],
            "connectivity": connectivity, "max_volume_mm3": max_volume_mm3,
            "label_id": label_id, "label_name": label_name,
            "keep_components": keep_components, "fill_holes": fill_holes,
            "min_volume_mm3": min_volume_mm3, "roi_applied": roi is not None,
            "roi_volume_sha256": volume_digest(roi) if roi is not None else None,
            "spacing": list(spacing) if spacing is not None else None,
            "orient": orient, "denoise": denoise, "series_uid": series_uid,
            "device": device, "fast": fast,
            "ai_targets": list(recorded_ai_targets) if recorded_ai_targets is not None else None,
        },
        "files": ["mask.nii.gz", "preprocessed.nii.gz", "label.json", "quality.json", "run.json"],
        "file_sha256": {name: sha256_file(output / name)
                        for name in ["mask.nii.gz", "label.json", "quality.json"]},
    }
    write_json(output / "run.json", report)
    return report
