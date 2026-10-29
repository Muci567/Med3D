"""Reproduce and hand off a threshold bone candidate without deleting anatomy."""
import argparse
import json
from pathlib import Path

import numpy as np

from backend.algorithms.segmentation_diagnostics import component_inventory, voxel_topology_review
from backend.io_formats.images import read_image
from backend.model_adapters import sha256_file
from backend.pipeline import git_revision, run_segmentation, write_json


def analyze(image, output, *, lower=300, upper=3000, reference_mask=None):
    output = Path(output)
    if output.exists():
        raise FileExistsError("Bone analysis output must be a new directory.")
    report = run_segmentation(image, output / "threshold", modality="CT", method="threshold",
                              lower=lower, upper=upper, label_id=1, label_name="bone_candidate",
                              keep_components=None, fill_holes=False)
    path = output / "threshold" / "mask.nii.gz"
    mask = read_image(path, kind="label")
    inventory = component_inventory(mask, label_id=1, limit=50)
    topology = voxel_topology_review(mask)
    reference = None
    if reference_mask is not None:
        other = read_image(reference_mask, kind="label")
        from backend.algorithms.volume import assert_same_grid
        assert_same_grid(mask, other)
        reference = {"sha256": sha256_file(reference_mask),
                     "same_foreground": bool(np.array_equal(mask.data > 0, other.data > 0))}
        if not reference["same_foreground"]:
            raise ValueError("Reproduced threshold differs from supplied reference; inspect source/parameters.")
    from backend.algorithms.reconstruction.pipeline import run_reconstruction
    attempts = []
    for smoothing in (0, 10):
        try:
            manifest = run_reconstruction(path, output / f"mesh_smoothing_{smoothing}" / "candidate.stl",
                                          label_id=1, smoothing_iterations=smoothing,
                                          source_volume_mm3=report["target"]["volume_mm3"])
            attempts.append({"smoothing_iterations": smoothing, "status": "success",
                             "quality": manifest["quality_check"]})
        except (ValueError, RuntimeError) as exc:
            attempts.append({"smoothing_iterations": smoothing, "status": "blocked", "error": str(exc)})
    result = {"schema_version": "1.0", "status": "review_required", "git": git_revision(),
              "source_sha256": sha256_file(image), "reference": reference,
              "parameters": {"lower": lower, "upper": upper, "unit": "HU", "method": "threshold",
                             "keep_components": None, "fill_holes": False, "min_volume_mm3": 0},
              "mask_sha256": sha256_file(path), "target": report["target"],
              "quality": report["quality"], "components": inventory, "topology": topology,
              "reconstruction_attempts": attempts,
              "findings": [
                  "Threshold selects all voxels in range, including unrelated dense tissues; it is not bone AI.",
                  "6/26 connectivity differences and alternating faces expose diagonal contacts, not proven anatomy errors.",
                  "Smoothing is tested separately; a failed surface is not exported as successful.",
                  "All components retained. Do not silently keep only the largest bone or fill every anatomical hole.",
              ],
              "member2_handoff": {"mask": "threshold/mask.nii.gz", "labels": "threshold/label.json",
                                  "run": "threshold/run.json", "coordinate_system": "RAS", "unit": "mm",
                                  "next_action": "Review ambiguous contacts and repair/recheck geometry; preserve raw mask and record edits."},
              "accuracy_validation": "not performed; no independent bone annotation"}
    write_json(output / "bone-review.json", result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--lower", type=float, default=300)
    parser.add_argument("--upper", type=float, default=3000)
    parser.add_argument("--reference-mask", type=Path)
    args = parser.parse_args()
    report = analyze(args.image, args.output, lower=args.lower, upper=args.upper, reference_mask=args.reference_mask)
    print(json.dumps({"target": report["target"], "topology": {key: value for key, value in report["topology"].items() if key != "examples"},
                      "reconstruction_attempts": report["reconstruction_attempts"]}, indent=2))
