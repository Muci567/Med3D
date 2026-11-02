"""Task-specific CT models. These are deliberately separate from the total model.

No universal nerve/cartilage/tumour capability is implied by these registrations.
Outputs use the immutable member-one handoff contract and the native image grid.
"""
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
import os
from pathlib import Path
from uuid import uuid4

import nibabel as nib
import numpy as np

from backend.algorithms.segmentation_diagnostics import mask_quality
from backend.algorithms.volume import ImageVolume, assert_same_grid
from backend.io_formats.images import read_image, write_image
from backend.model_adapters import sha256_file
from backend.pipeline import git_revision, volume_digest, write_json


_TARGETS = [
    ("optic_nerve_left", 59, "左视神经", "head_glands_cavities", "nerve"),
    ("optic_nerve_right", 60, "右视神经", "head_glands_cavities", "nerve"),
    ("thyroid_cartilage", 61, "甲状软骨", "headneck_bones_vessels", "cartilage"),
    ("cricoid_cartilage", 62, "环状软骨", "headneck_bones_vessels", "cartilage"),
    ("liver_vessels", 63, "肝内血管", "liver_vessels", "vessel"),
    ("liver_tumor", 64, "肝肿瘤", "liver_vessels", "tumour"),
    ("parotid_gland_left", 65, "左腮腺", "head_glands_cavities", "organ"),
    ("parotid_gland_right", 66, "右腮腺", "head_glands_cavities", "organ"),
    ("submandibular_gland_left", 67, "左颌下腺", "head_glands_cavities", "organ"),
    ("submandibular_gland_right", 68, "右颌下腺", "head_glands_cavities", "organ"),
    ("internal_carotid_artery_left", 69, "左颈内动脉", "headneck_bones_vessels", "vessel"),
    ("internal_carotid_artery_right", 70, "右颈内动脉", "headneck_bones_vessels", "vessel"),
]
SPECIALTY_TARGETS = {
    name: {"label_id": identifier, "display_name": display, "task": task,
           "category": category, "color": [int(80 + identifier * 31 % 160),
                                             int(60 + identifier * 47 % 170),
                                             int(70 + identifier * 67 % 160), 255]}
    for name, identifier, display, task, category in _TARGETS
}
TASK_MODELS = {"head_glands_cavities": 775, "headneck_bones_vessels": 776, "liver_vessels": 8}
LIMITATIONS = [
    "Optic nerves only; no peripheral nerve, brachial plexus or whole-body nerve model.",
    "Thyroid/cricoid cartilage only; no knee articular cartilage or meniscus model.",
    "Liver tumour only; not a universal tumour detector, diagnosis or malignancy classifier.",
    "CT in HU only; MR, ultrasound and normalized arrays are unsupported.",
    "An empty prediction is retained for evaluation; it does not rule out disease.",
    "Registration and a nonempty mask are not accuracy validation; human review is required.",
]


def specialty_catalog():
    return {"schema_version": "1.0", "package_version": "2.18.0", "modality": "CT/HU",
            "license": "Apache-2.0 (these three upstream tasks)",
            "targets": [{"name": name, **entry} for name, entry in SPECIALTY_TARGETS.items()],
            "limitations": LIMITATIONS, "registration_is_accuracy_validation": False}


def validate_targets(task, targets=None):
    if task not in TASK_MODELS:
        raise ValueError("Unsupported specialty task: " + str(task))
    names = [name for name, entry in SPECIALTY_TARGETS.items() if entry["task"] == task] if targets is None else targets
    if (not isinstance(names, (list, tuple)) or not names or any(not isinstance(name, str) for name in names)
            or len(set(names)) != len(names)
            or any(name not in SPECIALTY_TARGETS or SPECIALTY_TARGETS[name]["task"] != task for name in names)):
        raise ValueError("Targets must be unique registered names belonging to the selected task.")
    return list(names)


def specialty_ai(volume, *, task, targets=None, cache_dir="models/totalsegmentator", device="cpu"):
    names = validate_targets(task, targets)
    if volume.modality != "CT" or volume.intensity_unit != "HU" or volume.kind != "image":
        raise ValueError("INPUT_NOT_SUPPORTED: specialty models require native CT in HU.")
    try:
        installed = version("TotalSegmentator")
    except PackageNotFoundError as exc:
        raise RuntimeError('MODEL_NOT_AVAILABLE: install the project "ai" extra.') from exc
    if installed != "2.18.0":
        raise RuntimeError("MODEL_NOT_AVAILABLE: TotalSegmentator 2.18.0 required.")
    if device not in {"cpu", "gpu", "mps"}:
        raise ValueError("Device must be cpu, gpu or mps.")
    import torch
    if device == "gpu" and not torch.cuda.is_available():
        raise ValueError("CUDA GPU unavailable.")
    if device == "mps" and not torch.backends.mps.is_available():
        raise ValueError("MPS unavailable.")
    cache = Path(cache_dir).resolve()
    cache.mkdir(parents=True, exist_ok=True)
    os.environ["TOTALSEG_HOME_DIR"] = str(cache)
    os.environ["TOTALSEG_WEIGHTS_PATH"] = str(cache / "nnunet/results")
    from totalsegmentator.config import setup_totalseg, set_config_key
    from totalsegmentator.map_to_binary import class_map
    from totalsegmentator.python_api import totalsegmentator
    setup_totalseg()
    set_config_key("send_usage_stats", False)
    upstream = {name: identifier for identifier, name in class_map[task].items()}
    if not set(names) <= upstream.keys():
        raise RuntimeError("Installed upstream label map differs from the registered specialty task.")
    source = nib.Nifti1Image(volume.data.astype(np.float32), volume.affine)
    source.header.set_xyzt_units("mm")
    raw = totalsegmentator(source, output=None, ml=True, task=task, fast=False,
                          device=device, quiet=True, nr_thr_resamp=1, nr_thr_saving=1)
    prediction = ImageVolume(raw.get_fdata(dtype=np.float32), raw.affine, kind="label")
    assert_same_grid(volume, prediction)
    if not np.isfinite(prediction.data).all() or not np.equal(prediction.data, np.rint(prediction.data)).all():
        raise ValueError("Model produced invalid non-integer labels.")
    if not set(np.unique(prediction.data).tolist()) <= {0, *class_map[task]}:
        raise ValueError("Model produced unregistered upstream labels.")
    mask = np.zeros(volume.data.shape, np.uint8)
    for name in names:
        mask[prediction.data == upstream[name]] = SPECIALTY_TARGETS[name]["label_id"]
    # These tasks use the 6-mm total model for cropping, not total full-resolution weights.
    weights = []
    for identifier in (TASK_MODELS[task], 298):
        files = sorted((cache / "nnunet/results").glob(f"Dataset{identifier:03d}_*/**/checkpoint_final.pth"))
        if not files:
            raise RuntimeError(f"MODEL_NOT_AVAILABLE: missing checkpoint provenance for Dataset{identifier:03d}.")
        weights.extend({"path": str(p.relative_to(cache)), "sha256": sha256_file(p)} for p in files)
    provenance = {"adapter": "totalsegmentator_specialty", "task": task, "package_version": "2.18.0",
                  "device": device, "fast": False, "modality": "CT", "weights": weights,
                  "torch_version": version("torch"), "nnunet_version": version("nnunetv2"),
                  "weight_model_ids": [TASK_MODELS[task], 298],
                  "preprocessing": "upstream task-specific pipeline, unchanged",
                  "requested_targets": names, "license": "Apache-2.0",
                  "label_mapping": {name: {"upstream_label": upstream[name],
                                           "project_label": SPECIALTY_TARGETS[name]["label_id"]} for name in names},
                  "missing_targets": [name for name in names if not np.any(mask == SPECIALTY_TARGETS[name]["label_id"])],
                  "limitations": LIMITATIONS}
    return ImageVolume(mask, volume.affine, "CT", "label", "label"), provenance


def run_specialty(input_path, output_dir, *, task, targets=None, modality="CT",
                  model_cache="models/totalsegmentator", device="cpu"):
    names = validate_targets(task, targets)
    output = Path(output_dir).resolve()
    if output.exists():
        raise FileExistsError(f"Output already exists: {output}")
    source = read_image(input_path, modality=modality)
    mask, model = specialty_ai(source, task=task, targets=names, cache_dir=model_cache, device=device)
    assert_same_grid(source, mask)
    definitions = {str(SPECIALTY_TARGETS[name]["label_id"]): {"name": name, **SPECIALTY_TARGETS[name]} for name in names}
    counts = [{"name": name, "label_id": SPECIALTY_TARGETS[name]["label_id"],
               "voxel_count": int(np.count_nonzero(mask.data == SPECIALTY_TARGETS[name]["label_id"]))} for name in names]
    for entry in counts:
        entry["volume_mm3"] = entry["voxel_count"] * source.voxel_volume_mm3
        entry["volume_ml"] = entry["volume_mm3"] / 1000
    quality = {str(entry["label_id"]): mask_quality(mask, label_ids=[entry["label_id"]]) for entry in counts}
    output.mkdir(parents=True, exist_ok=False)
    write_image(mask, output / "mask.nii.gz")
    write_json(output / "label.json", {"dict_version": "1.0", "task": task,
               "labels": {"0": {"name": "background", "color": [0, 0, 0, 0]}, **definitions}})
    write_json(output / "quality.json", quality)
    report = {"schema_version": "1.0", "run_id": str(uuid4()), "method": "specialty-ai", "status": "success",
              "created_at_utc": datetime.now(timezone.utc).isoformat(), "source": source.metadata(),
              "result": mask.metadata(), "source_volume_sha256": volume_digest(source),
              "mask_volume_sha256": volume_digest(mask), "source_grid_restored": True, "model": model,
              "input_file_sha256": sha256_file(input_path), "targets": counts, "target": counts[0],
              "quality": quality, "git": git_revision(), "empty_result": not bool(mask.data.any()),
              "accuracy_validation": "not established by inference; evaluate against human annotations separately",
              "files": ["mask.nii.gz", "label.json", "quality.json", "run.json"],
              "file_sha256": {name: sha256_file(output / name) for name in ["mask.nii.gz", "label.json", "quality.json"]}}
    write_json(output / "run.json", report)
    return report
