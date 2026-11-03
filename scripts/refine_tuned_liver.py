"""OPT-LIVER-004 fixed truth-free anatomical constraints on frozen neural masks."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import traceback

import numpy as np

from backend.algorithms.metrics import evaluate
from backend.algorithms.volume import ImageVolume, assert_same_grid
from backend.experiment_log import ExperimentLog
from backend.io_formats.images import read_image, write_image
from backend.liver_refinement import constrain_to_liver, retain_liver_components, physical_mask_boundary
from backend.model_adapters import sha256_file
from backend.pipeline import write_json
from scripts.finetune_liver import validation_acceptance


OPERATIONS = ("raw", "voxel-liver-3mm", "voxel-liver-6mm", "component-touches-liver-0mm", "component-touches-liver-3mm")
BOUNDARY_OPERATIONS = ("raw", "fill-holes", "dilate-0.75", "dilate-1", "dilate-1.5", "dilate-2",
                       "close-0.75", "close-1", "close-1.5", "close-2", "close-1-dilate-0.75")


def apply_operation(name, prediction, liver, spacing):
    if name == "raw":
        return np.asarray(prediction, bool).copy()
    if name in ("voxel-liver-3mm", "voxel-liver-6mm"):
        return constrain_to_liver(prediction, liver, spacing, margin_mm=3 if "3mm" in name else 6)
    if name in ("component-touches-liver-0mm", "component-touches-liver-3mm"):
        return retain_liver_components(prediction, liver, spacing, margin_mm=0 if "0mm" in name else 3)
    if name == "fill-holes":
        return physical_mask_boundary(prediction, spacing, operation=name)
    if name == "close-1-dilate-0.75":
        closed = physical_mask_boundary(prediction, spacing, operation="close", radius_mm=1)
        return physical_mask_boundary(closed, spacing, operation="dilate", radius_mm=.75)
    if name in BOUNDARY_OPERATIONS:
        operation, radius = name.split("-")
        return physical_mask_boundary(prediction, spacing, operation=operation, radius_mm=float(radius))
    raise ValueError("Unknown preregistered operation.")


def run(workspace, output, plan_path):
    workspace, output = Path(workspace).resolve(), Path(output).resolve()
    raw_plan = Path(plan_path).read_bytes()
    plan = json.loads(raw_plan)
    boundary = plan["experiment_id"] == "OPT-LIVER-011"
    operations = BOUNDARY_OPERATIONS if boundary else OPERATIONS
    if (os.name != "posix" or not output.is_relative_to(workspace / "results")
            or plan["experiment_id"] not in {"OPT-LIVER-004", "OPT-LIVER-011"} or tuple(plan["candidate_operations"]) != operations):
        raise ValueError("Use a registered server-only refinement protocol.")
    source = workspace / "results" / (plan["parent_study"] if boundary else "opt-liver-003-finetune-v1")
    if boundary and sha256_file(source / "result.json") != plan["parent_result_sha256"]:
        raise ValueError("Parent result changed.")
    selection = json.loads((source / "selected-checkpoint.json").read_text())
    step = selection["selected_step"]
    if sha256_file(source / selection["checkpoint"]) != selection["checkpoint_sha256"]:
        raise ValueError("Source checkpoint changed.")
    ledger = ExperimentLog.create(output, {**plan, "registered_plan_sha256": hashlib.sha256(raw_plan).hexdigest(),
                    "source_result_sha256": sha256_file(source / "result.json"), "checkpoint_selection": selection},
                    source_root=Path(__file__).resolve().parents[1])
    (output / "registered-plan.json").write_bytes(raw_plan)
    try:
        original = json.loads((source / "validation-step-0000.json").read_text())
        candidates = {}

        def score(patient, operation, stage):
            input_stage = "validation" if stage == "development" else "known-diagnostics" if patient in (0, 45) else "confirmation-selected"
            prediction_path = source / "evaluation" / input_stage / f"step-{step:04d}" / f"liver_{patient}" / "mask.nii.gz"
            roi_path = source / "prepared" / f"liver_{patient}" / "ai-liver/mask.nii.gz"
            prediction, liver = read_image(prediction_path, kind="label"), read_image(roi_path, kind="label")
            assert_same_grid(prediction, liver)
            # The operation receives no image intensities or human annotation.
            result = apply_operation(operation, prediction.data == 1, liver.data == 1, prediction.spacing)
            destination = output / "predictions" / stage / operation / f"liver_{patient}"
            destination.mkdir(parents=True, exist_ok=False)
            volume = ImageVolume(result.astype(np.uint8), prediction.affine, "CT", "label", "label")
            write_image(volume, destination / "mask.nii.gz")
            truth_path = workspace / f"data/msd_liver/Task03_Liver/labelsTr/liver_{patient}.nii.gz"
            truth = read_image(truth_path, kind="label")
            metrics = evaluate(volume, truth, prediction_labels=[1], truth_labels=[2])
            record = {"patient": patient, "operation": operation, "metrics": metrics,
                      "source_prediction_sha256": sha256_file(prediction_path), "ai_liver_sha256": sha256_file(roi_path),
                      "truth_sha256": sha256_file(truth_path), "output_sha256": sha256_file(destination / "mask.nii.gz"),
                      "human_mask_used_in_operation": False}
            write_json(destination / "record.json", record)
            return record

        for operation in operations:
            records = [score(patient, operation, "development") for patient in (63, 66)]
            scores = [r["metrics"]["dice"] for r in records]
            candidates[operation] = {"patients": records, "scores": scores,
                                    "eligible": validation_acceptance(original["scores"], scores)}
            ledger.event("candidate_scored", operation=operation, scores=scores, eligible=candidates[operation]["eligible"])
        if boundary:
            parent_scores = candidates["raw"]["scores"]
            for candidate in candidates.values():
                candidate["eligible"] &= all(a >= b for a, b in zip(candidate["scores"], parent_scores))
        eligible = [n for n in operations if candidates[n]["eligible"]]
        selected = min(eligible, key=lambda n: (-min(candidates[n]["scores"]), -np.mean(candidates[n]["scores"]), n)) if eligible else None
        with (output / "selected-operation.json").open("x", encoding="utf-8") as stream:
            json.dump({"selected": selected, "checkpoint_step": step, "diagnostics_used_for_selection": False}, stream)
        ledger.event("operation_frozen", selected=selected, sha256=sha256_file(output / "selected-operation.json"))
        diagnostics = [score(patient, selected, "known-diagnostics") for patient in ((0, 45, 44, 1) if boundary else (0, 45))] if selected else None
        result = {"experiment_id": plan["experiment_id"], "status": "completed", "source_checkpoint": selection,
                  "baseline_validation": original, "candidates": candidates, "selected": selected,
                  "known_diagnostics": diagnostics, "course_validation_criterion_met": selected is not None,
                  "course_demonstration_criterion_met": selected is not None and not boundary,
                  "independent_test": False, "production_label_64_modified": False, "accuracy_0_95_claim": False}
        ledger.finish(result)
        return result
    except Exception as exc:
        ledger.finish({"experiment_id": plan["experiment_id"], "status": "failed", "error": str(exc), "traceback": traceback.format_exc()})
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    args = parser.parse_args()
    run(args.workspace, args.output, args.plan)
