"""Read back a real registered-AI run, preview labels and test each surface.

No synthetic or threshold fallback. Functional evidence only without human GT.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from backend.algorithms.volume import assert_same_grid
from backend.io_formats.images import read_image
from backend.model_adapters import sha256_file
from backend.pipeline import git_revision, volume_digest, write_json


def make_preview(image, mask, dictionary, targets, destination):
    columns, width, height = 3, 440, 365
    canvas = Image.new("RGB", (columns * width, ((len(targets) + columns - 1) // columns) * height), "#101827")
    draw = ImageDraw.Draw(canvas)
    for panel, target in enumerate(targets):
        key = target["label_id"]
        binary = mask.data == key
        x, y = (panel % columns) * width, (panel // columns) * height
        draw.text((x + 12, y + 8), f"{key}: {target['name']} | {target['volume_ml']:.2f} mL", fill="white")
        if not binary.any():
            draw.text((x + 12, y + 45), "MISSING TARGET - not fabricated", fill="#ff9988")
            continue
        counts = binary.sum(axis=(0, 1))
        z = int(np.flatnonzero(counts == counts.max())[0])
        foreground = binary[:, :, z]
        points = np.argwhere(foreground)
        lower = np.maximum(0, points.min(axis=0) - 12)
        upper = np.minimum(foreground.shape, points.max(axis=0) + 13)
        bounds = tuple(slice(int(lo), int(hi)) for lo, hi in zip(lower, upper))
        # Every panel is a native source-Z slice, not reoriented anatomical MPR.
        if target["name"].startswith("lung_"):
            low, high = -1000, 400
        elif target["name"].startswith("rib_") or "hip" in target["name"] or "femur" in target["name"]:
            low, high = -400, 1200
        else:
            low, high = -160, 240
        pixels = np.clip((image.data[:, :, z][bounds] - low) / (high - low), 0, 1)
        rgb = np.repeat(pixels[:, :, None], 3, axis=2)
        chosen = foreground[bounds]
        color = np.array(dictionary["labels"][str(key)]["color"][:3]) / 255
        rgb[chosen] = .55 * rgb[chosen] + .45 * color
        visual = Image.fromarray(np.uint8(np.clip(rgb.transpose(1, 0, 2)[::-1], 0, 1) * 255))
        ratio = image.spacing[0] / image.spacing[1]
        visual = visual.resize((max(1, round(visual.width * ratio)), visual.height), Image.Resampling.BILINEAR)
        scale = min((width - 24) / visual.width, (height - 85) / visual.height)
        visual = visual.resize((max(1, round(visual.width * scale)), max(1, round(visual.height * scale))),
                               Image.Resampling.BILINEAR)
        canvas.paste(visual, (x + (width - visual.width) // 2, y + 36))
        draw.text((x + 12, y + height - 38), f"Native Z={z}; window {low}..{high} HU", fill="#bccbdc")
        draw.text((x + 12, y + height - 20), "Functional preview; no human accuracy assessment", fill="#bccbdc")
    canvas.save(destination)


def verify(image_path, run_dir, output, *, baseline_liver=None, truth_liver=None, reconstruct=True):
    output, run_dir = Path(output), Path(run_dir)
    if output.exists():
        raise FileExistsError("Verification output must be a new directory.")
    report = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    if report.get("status") != "success" or report.get("method") != "organs-ai" or not report.get("model"):
        raise ValueError("Expected a successful real registered-AI run.")
    image = read_image(image_path, modality="CT")
    mask = read_image(run_dir / "mask.nii.gz", kind="label")
    assert_same_grid(image, mask)
    if volume_digest(image) != report["source_volume_sha256"] or volume_digest(mask) != report["mask_volume_sha256"]:
        raise ValueError("Source/mask differs from the inference record.")
    for name, expected in report["file_sha256"].items():
        if sha256_file(run_dir / name) != expected:
            raise ValueError(f"AI output changed: {name}")
    dictionary = json.loads((run_dir / "label.json").read_text(encoding="utf-8"))
    output.mkdir(parents=True, exist_ok=False)
    make_preview(image, mask, dictionary, report["targets"], output / "native-slice-previews.png")
    summary = {"schema_version": "1.0", "status": "completed", "git": git_revision(),
               "inference_git": report["git"], "source_sha256": sha256_file(image_path),
               "mask_sha256": sha256_file(run_dir / "mask.nii.gz"), "source_grid_restored": True,
               "model": report["model"], "targets": report["targets"], "quality": report["quality"],
               "liver_baseline_foreground_identical": None, "reconstruction": [],
               "accuracy": {"kidneys": "not evaluated; no independent kidney annotation",
                            "bones": "not evaluated; no independent bone annotation",
                            "liver_reference_mean_dice": 0.945317987,
                            "liver_design_target_dice": 0.95,
                            "liver_target_met": False,
                            "note": "Liver figure is the earlier 10-case result, not a new evaluation of this run."}}
    if baseline_liver is not None:
        baseline = read_image(baseline_liver, kind="label")
        assert_same_grid(mask, baseline)
        summary["liver_baseline_foreground_identical"] = bool(np.array_equal(mask.data == 1, baseline.data == 1))
        a, b = mask.data == 1, baseline.data == 1
        denominator = int(np.count_nonzero(a) + np.count_nonzero(b))
        summary["liver_baseline_comparison"] = {
            "changed_voxels": int(np.count_nonzero(a != b)),
            "prediction_agreement_dice": float(2 * np.count_nonzero(a & b) / denominator) if denominator else None,
            "note": "Agreement between two predictions, not accuracy. Different roi_subset can change upstream cropping."
        }
    if truth_liver is not None:
        from backend.algorithms.metrics import evaluate
        truth = read_image(truth_liver, kind="label")
        summary["accuracy"]["liver_this_case"] = {
            "reference_sha256": sha256_file(truth_liver),
            "metrics": evaluate(mask, truth, prediction_labels=[1], truth_labels=[1, 2]),
            "scope": "MSD public training case; whole-liver union, not independent held-out accuracy or tumour accuracy"
        }
    summary["accuracy"]["other_targets"] = "No independent annotation supplied; nonempty prediction is not accuracy."
    if not reconstruct:
        summary["status"] = "functional_only"
        summary["reconstruction_status"] = "not_run_by_request"
        write_json(output / "verification.json", summary)
        return summary
    from backend.algorithms.reconstruction.pipeline import run_reconstruction
    for target in report["targets"]:
        item = {"label_id": target["label_id"], "name": target["name"],
                "boundary_faces": report["quality"][str(target["label_id"])]["boundary_faces"]}
        try:
            if not target["voxel_count"]:
                raise ValueError("Target absent; cannot reconstruct.")
            manifest = run_reconstruction(run_dir / "mask.nii.gz", output / "meshes" / target["name"] / "model.stl",
                                          label_id=target["label_id"], source_volume_mm3=target["volume_mm3"],
                                          case_info={"anon_code": "PUBLIC_REGISTERED_DEMO", "body_part": target["name"]})
            item.update(status="success", n_faces=manifest["n_faces"], volume_mm3=manifest["volume_mm3"],
                        quality=manifest["quality_check"],
                        limitation="Boundary contact may indicate truncated anatomy; padding is not anatomical completion.")
        except (ValueError, RuntimeError) as exc:
            item.update(status="blocked", error=str(exc))
        summary["reconstruction"].append(item)
        summary["status"] = "completed_with_blocks" if any(row["status"] != "success" for row in summary["reconstruction"]) else "completed"
        write_json(output / "verification.json", summary)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("run", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline-liver", type=Path)
    parser.add_argument("--truth-liver", type=Path, help="MSD liver labels {1,2}; never used as kidney truth")
    parser.add_argument("--skip-reconstruction", action="store_true", help="Verify member 1 outputs without running member 2 geometry")
    args = parser.parse_args()
    summary = verify(args.image, args.run, args.output, baseline_liver=args.baseline_liver, truth_liver=args.truth_liver,
                     reconstruct=not args.skip_reconstruction)
    print(json.dumps({"targets": summary["targets"], "liver_baseline_foreground_identical": summary["liver_baseline_foreground_identical"],
                      "reconstruction": [{key: value for key, value in item.items() if key != "quality"}
                                         for item in summary["reconstruction"]]}, indent=2))
