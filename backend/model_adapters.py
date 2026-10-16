"""Model loading/inference side effects are isolated from the array algorithms."""
import hashlib
from importlib.metadata import PackageNotFoundError, version
import os
from pathlib import Path

import nibabel as nib
import numpy as np

from backend.algorithms.volume import ImageVolume, assert_same_grid


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def liver_ai(volume, *, cache_dir="models/totalsegmentator", device="cpu", fast=True):
    if volume.modality != "CT" or volume.intensity_unit != "HU" or volume.kind != "image":
        raise ValueError("INPUT_NOT_SUPPORTED: liver model requires a CT image in HU, before normalization.")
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
    # Resolve upstream IDs by semantic name; project label 1 always means liver here.
    liver_id = next(i for i, name in class_map["total"].items() if name == "liver")
    source = nib.Nifti1Image(volume.data.astype(np.float32), volume.affine)
    source.header.set_xyzt_units("mm")
    output = totalsegmentator(
        source, output=None, ml=True, task="total", roi_subset=["liver"],
        fast=fast, device=device, quiet=True, nr_thr_resamp=1, nr_thr_saving=1,
    )
    prediction = ImageVolume(output.get_fdata(dtype=np.float32), output.affine, kind="label")
    assert_same_grid(volume, prediction)
    mask = (prediction.data == liver_id).astype(np.uint8)
    if not mask.any():
        raise RuntimeError("EMPTY_RESULT: model produced no liver; check image coverage and input modality.")
    model_ids = (297, 298) if fast else (291, 298)
    weights = []
    for model_id in model_ids:
        checkpoints = sorted((cache / "nnunet" / "results").glob(f"Dataset{model_id}_*/**/checkpoint_final.pth"))
        if not checkpoints:
            raise RuntimeError(f"MODEL_NOT_AVAILABLE: checkpoint provenance missing for Dataset{model_id}.")
        weights.extend({"path": str(p.relative_to(cache)), "sha256": sha256_file(p)} for p in checkpoints)
    provenance = {
        "adapter": "totalsegmentator_liver", "package_version": installed,
        "nnunet_version": version("nnunetv2"), "torch_version": version("torch"),
        "task": "total", "modality": "CT", "fast": fast, "device": device,
        "preprocessing": "upstream TotalSegmentator training pipeline, unchanged",
        "upstream_label": liver_id, "project_label": 1, "weights": weights,
        "confidence": "not exported by this adapter", "validation": "requires independent held-out data",
        "license": "Apache-2.0 (upstream total task)",
    }
    return ImageVolume(mask, volume.affine, "CT", "label", "label",
                       volume.history + ({"op": "liver_ai", "params": provenance},)), provenance
