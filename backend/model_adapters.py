"""Model loading/inference side effects are isolated from the array algorithms."""
import hashlib
from importlib.metadata import PackageNotFoundError, version
import os
from pathlib import Path

import nibabel as nib
import numpy as np

from backend.algorithms.volume import ImageVolume, assert_same_grid


# Run-local dictionaries identify these stable project labels. Generic threshold
# label IDs remain caller-defined and must never be merged without the dictionary.
AI_TARGETS = {
    "liver": {"label_id": 1, "color": [200, 60, 60, 255]},
    "kidney_left": {"label_id": 2, "color": [240, 170, 50, 255]},
    "kidney_right": {"label_id": 3, "color": [80, 180, 240, 255]},
    "hip_left": {"label_id": 4, "color": [210, 210, 230, 255]},
    "hip_right": {"label_id": 5, "color": [170, 210, 210, 255]},
    "femur_left": {"label_id": 6, "color": [220, 160, 220, 255]},
    "femur_right": {"label_id": 7, "color": [160, 220, 160, 255]},
}


def validate_ai_targets(targets):
    if (not isinstance(targets, (list, tuple)) or not targets
            or any(not isinstance(name, str) or name not in AI_TARGETS for name in targets)
            or len(set(targets)) != len(targets)):
        raise ValueError("AI targets must be unique supported names: " + ", ".join(AI_TARGETS))
    return list(targets)


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def liver_ai(volume, *, cache_dir="models/totalsegmentator", device="cpu", fast=True):
    return _total_ai(volume, targets=["liver"], cache_dir=cache_dir, device=device, fast=fast,
                     adapter="totalsegmentator_liver")


def organs_ai(volume, *, targets=("kidney_left", "kidney_right"),
              cache_dir="models/totalsegmentator", device="cpu", fast=True):
    """Explicitly registered CT organs/bones, not a general all-tissue model."""
    return _total_ai(volume, targets=validate_ai_targets(targets), cache_dir=cache_dir,
                     device=device, fast=fast, adapter="totalsegmentator_registered")


def _total_ai(volume, *, targets, cache_dir, device, fast, adapter):
    if volume.modality != "CT" or volume.intensity_unit != "HU" or volume.kind != "image":
        raise ValueError("INPUT_NOT_SUPPORTED: CT models require a CT image in HU, before normalization.")
    try:
        installed = version("TotalSegmentator")
    except PackageNotFoundError as exc:
        raise RuntimeError('MODEL_NOT_AVAILABLE: install with python -m pip install -e ".[ai]".') from exc
    if installed != "2.18.0":
        raise RuntimeError(f"MODEL_NOT_AVAILABLE: expected TotalSegmentator 2.18.0; found {installed}.")
    if device not in {"cpu", "gpu", "mps"}:
        raise ValueError("Device must be cpu, gpu or mps.")
    import torch
    if device == "gpu" and not torch.cuda.is_available():
        raise ValueError("INPUT_NOT_SUPPORTED: CUDA GPU unavailable; use --device cpu.")
    if device == "mps" and not torch.backends.mps.is_available():
        raise ValueError("INPUT_NOT_SUPPORTED: MPS unavailable; use --device cpu.")
    cache = Path(cache_dir).resolve()
    cache.mkdir(parents=True, exist_ok=True)
    # Keep downloads/config inside the project cache, not in the user's global home.
    os.environ["TOTALSEG_HOME_DIR"] = str(cache)
    os.environ["TOTALSEG_WEIGHTS_PATH"] = str(cache / "nnunet" / "results")
    from totalsegmentator.config import setup_totalseg, set_config_key
    setup_totalseg()
    set_config_key("send_usage_stats", False)
    from totalsegmentator.python_api import totalsegmentator
    from totalsegmentator.map_to_binary import class_map
    upstream = {name: key for key, name in class_map["total"].items()}
    if any(name not in upstream for name in targets):
        raise RuntimeError("MODEL_NOT_AVAILABLE: installed model label map lacks a requested target.")
    source = nib.Nifti1Image(volume.data.astype(np.float32), volume.affine)
    source.header.set_xyzt_units("mm")
    output = totalsegmentator(
        source, output=None, ml=True, task="total", roi_subset=targets,
        fast=fast, device=device, quiet=True, nr_thr_resamp=1, nr_thr_saving=1,
    )
    prediction = ImageVolume(output.get_fdata(dtype=np.float32), output.affine, kind="label")
    assert_same_grid(volume, prediction)
    mask = np.zeros(volume.data.shape, np.uint8)
    for name in targets:
        mask[prediction.data == upstream[name]] = AI_TARGETS[name]["label_id"]
    if not mask.any():
        raise RuntimeError("EMPTY_RESULT: model produced no requested target; check coverage and input modality.")
    model_ids = (297, 298) if fast else (291, 298)
    weights = []
    for model_id in model_ids:
        checkpoints = sorted((cache / "nnunet" / "results").glob(f"Dataset{model_id}_*/**/checkpoint_final.pth"))
        if not checkpoints:
            raise RuntimeError(f"MODEL_NOT_AVAILABLE: checkpoint provenance missing for Dataset{model_id}.")
        weights.extend({"path": str(p.relative_to(cache)), "sha256": sha256_file(p)} for p in checkpoints)
    provenance = {
        "adapter": adapter, "package_version": installed,
        "nnunet_version": version("nnunetv2"), "torch_version": version("torch"),
        "task": "total", "modality": "CT", "fast": fast, "device": device,
        "preprocessing": "upstream TotalSegmentator training pipeline, unchanged",
        "label_mapping": {name: {"upstream_label": upstream[name], "project_label": AI_TARGETS[name]["label_id"]}
                          for name in targets},
        "requested_targets": targets,
        "missing_targets": [name for name in targets if not np.any(mask == AI_TARGETS[name]["label_id"])],
        "weights": weights,
        "confidence": "not exported by this adapter", "validation": "requires independent held-out data",
        "license": "Apache-2.0 (upstream total task)",
    }
    if targets == ["liver"]:
        provenance.update(upstream_label=upstream["liver"], project_label=1)
    return ImageVolume(mask, volume.affine, "CT", "label", "label",
                       volume.history + ({"op": "liver_ai" if adapter == "totalsegmentator_liver" else "organs_ai",
                                          "params": provenance},)), provenance
