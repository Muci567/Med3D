"""Experimental binary predictions for recorded pipeline comparisons only.

The liver-lesion candidate is not registered as project tumour label 64.
"""
import argparse
from contextlib import nullcontext
from importlib.metadata import version
import os
from pathlib import Path
import random
from unittest.mock import patch

import nibabel as nib
import numpy as np

from backend.algorithms.volume import ImageVolume, assert_same_grid
from backend.io_formats.images import read_image, write_image
from backend.model_adapters import sha256_file
from backend.pipeline import write_json


VARIANTS = {
    "baseline-008": {"task": "liver_vessels", "model_id": 8, "crop_model_id": 298,
                     "upstream_target": "liver_tumor", "upstream_label": 2},
    "candidate-591": {"task": "liver_lesions", "model_id": 591, "crop_model_id": 297,
                      "upstream_target": "liver_lesions", "upstream_label": 1},
}
INFERENCE_MODES = {
    "standard": {"tta": False, "higher_order_resampling": False},
    "tta": {"tta": True, "higher_order_resampling": False},
    "logits": {"tta": False, "higher_order_resampling": True},
    "tta-logits": {"tta": True, "higher_order_resampling": True},
}


def infer(image, output, cache, variant, *, device="gpu", mode="standard", seed=20261103):
    spec = VARIANTS[variant]
    settings = INFERENCE_MODES[mode]
    output, cache = Path(output).resolve(), Path(cache).resolve()
    if output.exists():
        raise FileExistsError(output)
    if version("TotalSegmentator") != "2.18.0":
        raise ValueError("This registered experiment requires TotalSegmentator 2.18.0.")
    os.environ.update(TOTALSEG_HOME_DIR=str(cache), TOTALSEG_WEIGHTS_PATH=str(cache / "nnunet/results"))
    from totalsegmentator.config import setup_totalseg, set_config_key
    from totalsegmentator.map_to_binary import class_map
    from totalsegmentator.python_api import get_task_config, totalsegmentator
    import torch
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    setup_totalseg()
    set_config_key("send_usage_stats", False)
    config = get_task_config(spec["task"], fast=False, quiet=True, robust_crop=False)
    if config["task_id"] != spec["model_id"] or class_map[spec["task"]][spec["upstream_label"]] != spec["upstream_target"]:
        raise ValueError("Installed upstream configuration differs from the registered trial.")
    crop = 297 if config.get("robust_crop") else 298
    if crop != spec["crop_model_id"]:
        raise ValueError("Upstream crop dependency changed.")
    weights = []
    for identifier in (spec["model_id"], crop):
        files = sorted((cache / "nnunet/results").glob(f"Dataset{identifier:03d}_*/**/checkpoint_final.pth"))
        if not files:
            raise ValueError(f"Prepare and verify model {identifier} before inference.")
        weights.extend({"path": p.relative_to(cache).as_posix(), "sha256": sha256_file(p)} for p in files)
    volume = read_image(image, modality="CT")
    if volume.kind != "image" or volume.intensity_unit != "HU":
        raise ValueError("Expected original CT in HU.")
    output.mkdir(parents=True, exist_ok=False)
    provenance = {"variant": variant, **spec, "input_sha256": sha256_file(image), "weights": weights,
                  "mode": mode, "inference_settings": settings, "seed": seed,
                  "effective_upstream_config": config, "device": device, "fast": False,
                  "upstream_labels": {str(k): v for k, v in class_map[spec["task"]].items()},
                  "postprocessing": "none; experimental binary label mapping only",
                  "project_label_64_modified": False, "accuracy_claim": "none"}
    write_json(output / "attempt.json", provenance)
    source = nib.Nifti1Image(volume.data.astype(np.float32), volume.affine)
    source.header.set_xyzt_units("mm")
    # The public API imports this function inside totalsegmentator(), not as
    # a python_api module attribute. Patch its defining module process-locally.
    if settings["tta"]:
        import totalsegmentator.nnunet as upstream_nn
        original = upstream_nn.nnUNet_predict_image

    def with_final_tta(*args, **kwargs):
        identifier = kwargs.get("task_id", args[2] if len(args) > 2 else None)
        if identifier == spec["model_id"]:
            kwargs["tta"] = True
        return original(*args, **kwargs)

    context = patch.object(upstream_nn, "nnUNet_predict_image", with_final_tta) if settings["tta"] else nullcontext()
    extra = {"higher_order_resampling": True} if settings["higher_order_resampling"] else {}
    with context:
        raw = totalsegmentator(source, output=None, ml=True, task=spec["task"], fast=False,
                              device=device, quiet=True, nr_thr_resamp=1, nr_thr_saving=1, **extra)
    prediction = ImageVolume(raw.get_fdata(dtype=np.float32), raw.affine, kind="label")
    assert_same_grid(volume, prediction)
    if (not np.isfinite(prediction.data).all() or not np.equal(prediction.data, np.rint(prediction.data)).all()
            or not set(np.unique(prediction.data)) <= {0, *class_map[spec["task"]]}):
        raise ValueError("Invalid upstream prediction labels.")
    binary = (prediction.data == spec["upstream_label"]).astype(np.uint8)
    write_image(prediction, output / "upstream-mask.nii.gz")
    write_image(ImageVolume(binary, volume.affine, "CT", "label", "label"), output / "mask.nii.gz")
    write_json(output / "label.json", {"scope": "experiment only; not the project label dictionary",
               "labels": {"0": {"name": "background"}, "1": {"name": spec["upstream_target"]}}})
    write_json(output / "run.json", {**provenance, "status": "success", "empty": not bool(binary.any()),
               "source_grid_restored": True, "source_geometry": volume.metadata(),
               "files": {p: sha256_file(output / p) for p in ("upstream-mask.nii.gz", "mask.nii.gz", "label.json")}})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--variant", choices=list(VARIANTS), required=True)
    parser.add_argument("--device", choices=["gpu", "cpu"], default="gpu")
    parser.add_argument("--mode", choices=list(INFERENCE_MODES), default="standard")
    args = parser.parse_args()
    infer(args.image, args.output, args.cache, args.variant, device=args.device, mode=args.mode)
