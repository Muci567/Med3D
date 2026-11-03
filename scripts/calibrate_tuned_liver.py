"""Bounded probability calibration of a frozen recorded checkpoint, never on confirmation."""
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
from backend.liver_refinement import threshold_foreground
from backend.model_adapters import sha256_file
from backend.pipeline import write_json
from scripts.finetune_liver import validation_acceptance
from scripts.run_liver_refinement import available_gpu


def run(workspace, output, plan_path, gpu=0):
    import torch
    from nnunetv2.inference.predict_from_raw_data import nnUNetPredictor
    from nnunetv2.inference.export_prediction import convert_predicted_logits_to_segmentation_with_correct_shape

    workspace, output = Path(workspace).resolve(), Path(output).resolve()
    registered = Path(plan_path).read_bytes()
    plan = json.loads(registered)
    if (os.name != "posix" or not output.is_relative_to(workspace / "results")
            or plan["experiment_id"] != "OPT-LIVER-007" or plan["validation_patients"] != [63, 66]):
        raise ValueError("Use registered validation and a new server results directory.")
    parent = workspace / "results" / plan["parent_study"]
    checkpoint = parent / plan["checkpoint"]
    if (sha256_file(parent / "result.json") != plan["parent_result_sha256"]
            or sha256_file(checkpoint) != plan["checkpoint_sha256"]):
        raise ValueError("Parent result or checkpoint changed.")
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
        # Match the parent CPU construction followed by GPU transfer. Direct CUDA
        # construction enables cuDNN benchmark and can change borderline voxels.
        predictor.device = torch.device("cuda", 0)
        predictor.perform_everything_on_device = True
        predictor.network.to(predictor.device)
        state = torch.load(checkpoint, map_location="cpu", weights_only=False)
        predictor.network.load_state_dict(state["network_weights"], strict=True)
        predictor.list_of_parameters = [state["network_weights"]]
        parent_result = json.loads((parent / "result.json").read_text())
        data = workspace / "data/msd_liver/Task03_Liver"

        def assess(patient, thresholds, stage):
            prepared = parent / "prepared" / f"liver_{patient}"
            record = json.loads((prepared / "record.json").read_text())
            if sha256_file(prepared / "data.npy") != record["data_sha256"]:
                raise ValueError("Parent preprocessed image changed.")
            with (prepared / "properties.pkl").open("rb") as stream:
                properties = pickle.load(stream)  # Trusted local output of the pinned parent study.
            destination = output / stage / f"liver_{patient}"
            destination.mkdir(parents=True, exist_ok=False)
            logits = predictor.predict_logits_from_preprocessed_data(torch.from_numpy(np.load(prepared / "data.npy")))
            segmentation, probabilities = convert_predicted_logits_to_segmentation_with_correct_shape(logits,
                predictor.plans_manager, predictor.configuration_manager, predictor.label_manager,
                properties, return_probabilities=True, num_threads_torch=4)
            np.save(destination / "probabilities.npy", probabilities, allow_pickle=False)
            writer = predictor.plans_manager.image_reader_writer_class()
            writer.write_seg(segmentation, str(destination / "argmax-roi.nii.gz"), properties)
            original = read_image(data / "imagesTr" / f"liver_{patient}.nii.gz", modality="CT")
            if sha256_file(data / "imagesTr" / f"liver_{patient}.nii.gz") != record["source_image_sha256"]:
                raise ValueError("Source image changed since parent preprocessing.")
            slices = tuple(slice(a, b) for a, b in record["bbox_xyz"])
            argmax = read_image(destination / "argmax-roi.nii.gz", kind="label")
            full = np.zeros(original.data.shape, np.uint8)
            full[slices] = argmax.data > 0
            old_stage = ("validation" if patient in [63, 66] else
                         "known-diagnostics" if patient in [0, 45] else "confirmation-selected")
            old = read_image(parent / "evaluation" / old_stage / "step-0100" / f"liver_{patient}" / "mask.nii.gz", kind="label")
            assert_same_grid(original, old)
            if not np.array_equal(full, old.data > 0):
                raise ValueError("Recomputed argmax differs from the pinned parent; stop rather than compare a changed pipeline.")
            ledger.event("parent_argmax_reproduced", patient=patient, probabilities_sha256=sha256_file(destination / "probabilities.npy"),
                         properties_sha256=sha256_file(prepared / "properties.pkl"))
            predictions = []
            for threshold in thresholds:
                name = f"threshold-{threshold:.2f}"
                writer.write_seg(threshold_foreground(probabilities, threshold), str(destination / (name + "-roi.nii.gz")), properties)
                roi = read_image(destination / (name + "-roi.nii.gz"), kind="label")
                assert_same_grid(argmax, roi)
                full = np.zeros(original.data.shape, np.uint8)
                full[slices] = roi.data > 0
                path = destination / (name + "-mask.nii.gz")
                write_image(ImageVolume(full, original.affine, "CT", "label", "label"), path)
                predictions.append((threshold, path))
            # All predictions exist before the human reference is opened.
            truth = read_image(data / "labelsTr" / f"liver_{patient}.nii.gz", kind="label")
            rows = []
            for threshold, path in predictions:
                metrics = evaluate(read_image(path, kind="label"), truth, prediction_labels=[1], truth_labels=[2])
                rows.append({"patient": patient, "threshold": threshold, "metrics": metrics,
                    "prediction_sha256": sha256_file(path), "image_sha256": record["source_image_sha256"],
                    "truth_sha256": sha256_file(data / "labelsTr" / f"liver_{patient}.nii.gz")})
            write_json(destination / "metrics.json", rows)
            ledger.event("patient_scored", patient=patient, stage=stage, scores=[r["metrics"]["dice"] for r in rows])
            return rows

        validation = [assess(p, plan["probability_thresholds"], "validation") for p in plan["validation_patients"]]
        parent_scores = parent_result["selection"]["validation_scores"]
        comparisons = []
        for index, threshold in enumerate(plan["probability_thresholds"]):
            rows = [v[index] for v in validation]
            scores = [r["metrics"]["dice"] for r in rows]
            comparisons.append({"threshold": threshold, "scores": scores, "mean_dice": float(np.mean(scores)),
                "no_parent_regression": all(a >= b for a, b in zip(scores, parent_scores)), "patients": rows})
        eligible = [row for row in comparisons if row["no_parent_regression"]]
        chosen = min(eligible, key=lambda row: (-row["mean_dice"], abs(row["threshold"]-.5), row["threshold"])) if eligible else None
        selection = {"threshold": chosen["threshold"] if chosen else None, "validation": chosen,
            "checkpoint_sha256": plan["checkpoint_sha256"], "diagnostics_used_for_selection": False}
        write_json(output / "selected-threshold.json", selection)
        ledger.event("threshold_frozen", threshold=selection["threshold"])
        diagnostics = ([assess(p, [selection["threshold"]], "known-diagnostics") for p in plan["known_diagnostic_patients"]]
                       if chosen else [])
        accepted = bool(chosen and validation_acceptance(parent_result["validation_curve"][0]["scores"], chosen["scores"]))
        result = {"experiment_id": plan["experiment_id"], "status": "completed", "selection": selection,
            "threshold_comparisons": comparisons, "diagnostics": diagnostics,
            "course_validation_criterion_met": accepted, "course_demonstration_criterion_met": False,
            "fresh_confirmation": "requires separately registered confirmation" if accepted else "not started: validation failed",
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
