"""Preregistered mirror inference and native-space ensembles of frozen checkpoints."""
import argparse
import json
import os
from pathlib import Path
import pickle
import traceback

import numpy as np

from backend.algorithms.metrics import evaluate
from backend.algorithms.volume import ImageVolume, assert_same_grid
from backend.experiment_log import ExperimentLog
from backend.io_formats.images import read_image, write_image
from backend.liver_refinement import threshold_foreground, retain_confident_components
from backend.model_adapters import sha256_file
from backend.pipeline import write_json
from scripts.finetune_liver import validation_acceptance
from scripts.run_liver_refinement import available_gpu
from scripts.refine_tuned_liver import apply_operation


def mean_probabilities(arrays):
    if not arrays or any(a.shape != arrays[0].shape for a in arrays):
        raise ValueError("A probability ensemble requires matching native-space class grids.")
    # Validate each source before averaging so corrupt values cannot cancel out.
    for array in arrays:
        threshold_foreground(array, .5)
    return sum((a.astype(np.float32) for a in arrays), np.zeros_like(arrays[0], dtype=np.float32)) / len(arrays)


def run(workspace, output, plan_path, gpu=0):
    import torch
    from nnunetv2.inference.predict_from_raw_data import nnUNetPredictor
    from nnunetv2.inference.export_prediction import convert_predicted_logits_to_segmentation_with_correct_shape
    workspace, output = Path(workspace).resolve(), Path(output).resolve()
    registered = Path(plan_path).read_bytes()
    plan = json.loads(registered)
    if (os.name != "posix" or not output.is_relative_to(workspace / "results")
            or plan["experiment_id"] not in {"OPT-LIVER-009", "OPT-LIVER-012", "OPT-LIVER-013"} or plan["validation_patients"] != [63, 66]):
        raise ValueError("Use registered validation and a new server results directory.")
    parent = workspace / "results" / plan["prepared_study"]
    for config in plan["weights"].values():
        if sha256_file(workspace / "results" / config["study"] / config["checkpoint"]) != config["sha256"]:
            raise ValueError("Frozen checkpoint changed.")
    ledger = ExperimentLog.create(output, plan, source_root=Path(__file__).resolve().parents[1])
    (output / "registered-plan.json").write_bytes(registered)
    try:
        device = available_gpu(gpu, ledger.event)
        os.environ.update(CUDA_VISIBLE_DEVICES=device["uuid"], CUDA_DEVICE_ORDER="PCI_BUS_ID", nnUNet_compile="false")
        torch.set_num_threads(4)
        torch.manual_seed(20261103)
        predictor = nnUNetPredictor(tile_step_size=.5, use_gaussian=True, use_mirroring=False,
            perform_everything_on_device=False, device=torch.device("cpu"), verbose=False,
            verbose_preprocessing=False, allow_tqdm=False)
        folder = next((workspace / "models/totalsegmentator/nnunet/results").glob("Dataset591_*/nnUNetTrainer*"))
        predictor.initialize_from_trained_model_folder(str(folder), use_folds=(0,))
        predictor.device = torch.device("cuda", 0)
        predictor.perform_everything_on_device = True
        predictor.network.to(predictor.device)
        parent_result = json.loads((parent / "result.json").read_text())
        data = workspace / "data/msd_liver/Task03_Liver"
        writer = predictor.plans_manager.image_reader_writer_class()

        def assess(patient, candidates, thresholds, stage, boundaries=None):
            boundaries = boundaries or plan.get("boundary_operations", ["raw"])
            prepared = parent / "prepared" / f"liver_{patient}"
            record = json.loads((prepared / "record.json").read_text())
            if sha256_file(prepared / "data.npy") != record["data_sha256"]:
                raise ValueError("Preprocessed image changed.")
            with (prepared / "properties.pkl").open("rb") as stream:
                properties = pickle.load(stream)
            original = read_image(data / "imagesTr" / f"liver_{patient}.nii.gz", modality="CT")
            if sha256_file(data / "imagesTr" / f"liver_{patient}.nii.gz") != record["source_image_sha256"]:
                raise ValueError("Source image changed.")
            destination = output / stage / f"liver_{patient}"
            destination.mkdir(parents=True, exist_ok=False)
            required = sorted({s for name in candidates for s in plan["candidates"][name]})
            tensors = torch.from_numpy(np.load(prepared / "data.npy"))
            sources = {}
            for source in required:
                reused = plan.get("reuse_probabilities", {}).get(f"{patient}/{source}") if stage == "validation" else None
                if reused:
                    path = workspace / "results" / reused["path"]
                    if sha256_file(path) != reused["sha256"]:
                        raise ValueError("Registered native probabilities changed.")
                    sources[source] = np.load(path)
                    ledger.event("probabilities_reused", patient=patient, source=source, sha256=reused["sha256"])
                    continue
                weight_name, mode = source.split("-")
                config = plan["weights"][weight_name]
                state = torch.load(workspace / "results" / config["study"] / config["checkpoint"], map_location="cpu", weights_only=False)
                predictor.network.load_state_dict(state["network_weights"], strict=True)
                predictor.list_of_parameters = [state["network_weights"]]
                predictor.use_mirroring = mode == "tta"
                logits = predictor.predict_logits_from_preprocessed_data(tensors)
                _, probabilities = convert_predicted_logits_to_segmentation_with_correct_shape(logits,
                    predictor.plans_manager, predictor.configuration_manager, predictor.label_manager,
                    properties, return_probabilities=True, num_threads_torch=4)
                np.save(destination / (source + ".npy"), probabilities, allow_pickle=False)
                sources[source] = probabilities
                ledger.event("probabilities_saved", patient=patient, source=source,
                    sha256=sha256_file(destination / (source + ".npy")),
                    mirror_axes=list(predictor.allowed_mirroring_axes) if predictor.use_mirroring else [])
            paths = []
            slices = tuple(slice(a, b) for a, b in record["bbox_xyz"])
            crop_image = read_image(prepared / "image.nii.gz", modality="CT")
            for name in candidates:
                probabilities = mean_probabilities([sources[s] for s in plan["candidates"][name]])
                for threshold in thresholds:
                    slug = f"{name}-{threshold:.2f}"
                    roi_path = destination / (slug + "-roi.nii.gz")
                    segmentation = (retain_confident_components(probabilities, threshold, plan["component_mean_thresholds"][name])
                                    if "component_mean_thresholds" in plan else threshold_foreground(probabilities, threshold))
                    writer.write_seg(segmentation, str(roi_path), properties)
                    roi = read_image(roi_path, kind="label")
                    assert_same_grid(crop_image, roi)
                    full = np.zeros(original.data.shape, np.uint8)
                    full[slices] = roi.data > 0
                    for boundary in boundaries:
                        modified = apply_operation(boundary, full, None, original.spacing)
                        path = destination / (slug + "-" + boundary + "-mask.nii.gz")
                        write_image(ImageVolume(modified.astype(np.uint8), original.affine, "CT", "label", "label"), path)
                        paths.append((name, threshold, boundary, path))
            truth_path = data / "labelsTr" / f"liver_{patient}.nii.gz"
            truth = read_image(truth_path, kind="label")
            rows = [{"patient": patient, "candidate": name, "threshold": threshold, "boundary": boundary,
                     "metrics": evaluate(read_image(path, kind="label"), truth, prediction_labels=[1], truth_labels=[2]),
                     "prediction_sha256": sha256_file(path), "image_sha256": record["source_image_sha256"],
                     "truth_sha256": sha256_file(truth_path)} for name, threshold, boundary, path in paths]
            write_json(destination / "metrics.json", rows)
            ledger.event("patient_scored", patient=patient, stage=stage, candidates=len(rows))
            return rows

        validation = [assess(p, list(plan["candidates"]), plan["thresholds"], "validation") for p in plan["validation_patients"]]
        comparisons = []
        for rows in zip(*validation):
            scores = [r["metrics"]["dice"] for r in rows]
            comparisons.append({"candidate": rows[0]["candidate"], "threshold": rows[0]["threshold"], "boundary": rows[0]["boundary"],
                "scores": scores, "mean_dice": float(np.mean(scores)), "patients": list(rows),
                "no_parent_regression": all(a >= b for a, b in zip(scores, parent_result["selection"]["validation_scores"]))})
        eligible = [c for c in comparisons if c["no_parent_regression"]]
        chosen = min(eligible, key=lambda c: (-c["mean_dice"], -min(c["scores"]), abs(c["threshold"]-.5), c["candidate"], c["boundary"])) if eligible else None
        selection = {"selected": chosen, "diagnostics_used_for_selection": False}
        write_json(output / "selected-ensemble.json", selection)
        ledger.event("ensemble_frozen", candidate=chosen["candidate"] if chosen else None, threshold=chosen["threshold"] if chosen else None)
        diagnostics = ([assess(p, [chosen["candidate"]], [chosen["threshold"]], "known-diagnostics", [chosen["boundary"]]) for p in plan["known_diagnostic_patients"]]
                       if chosen else [])
        accepted = bool(chosen and validation_acceptance(parent_result["validation_curve"][0]["scores"], chosen["scores"]))
        result = {"experiment_id": plan["experiment_id"], "status": "completed", "selection": selection,
            "comparisons": comparisons, "diagnostics": diagnostics, "course_validation_criterion_met": accepted,
            "course_demonstration_criterion_met": False, "fresh_confirmation": "required" if accepted else "not started: validation failed",
            "independent_final_test": False, "production_label_64_modified": False, "accuracy_0_95_claim": False}
        ledger.finish(result)
        return result
    except Exception as exc:
        ledger.finish({"experiment_id": plan["experiment_id"], "status": "failed", "error": str(exc), "traceback": traceback.format_exc()})
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("workspace", "output", "plan"):
        parser.add_argument("--" + key, required=True, type=Path)
    parser.add_argument("--gpu", default=0, type=int)
    args = parser.parse_args()
    run(args.workspace, args.output, args.plan, args.gpu)
