"""Recorded small-cohort nnUNet adaptation; never a certified independent test."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import pickle
import random
import subprocess
import sys
import time
import traceback

import numpy as np
from scipy import ndimage

from backend.algorithms.metrics import evaluate
from backend.algorithms.volume import ImageVolume, assert_same_grid
from backend.experiment_log import ExperimentLog
from backend.io_formats.images import read_image, write_image
from backend.model_adapters import sha256_file
from backend.pipeline import write_json
from scripts.fetch_liver_validation import SOURCES
from scripts.run_liver_refinement import available_gpu
from scripts.compare_liver_models import _run_child


def sample_patch(data, target, foreground, rng, patch=(32, 128, 128), foreground_probability=.5):
    shape = np.asarray(data.shape[1:])
    if len(foreground) and rng.random() < foreground_probability:
        center = foreground[rng.integers(len(foreground))]
    else:
        center = np.asarray([rng.integers(n) for n in shape])
    starts = center - np.asarray(patch) // 2
    x, y = np.zeros((1, *patch), np.float32), np.zeros(patch, np.int64)
    lo, hi = np.maximum(starts, 0), np.minimum(starts + patch, shape)
    source = tuple(slice(int(a), int(b)) for a, b in zip(lo, hi))
    dest = tuple(slice(int(a), int(b)) for a, b in zip(lo - starts, hi - starts))
    x[(slice(None), *dest)] = data[(slice(None), *source)]
    y[dest] = (target[(0, *source)] > 0).astype(np.int64)
    for axis in range(3):
        if rng.random() < .5:
            x = np.flip(x, axis + 1)
            y = np.flip(y, axis)
    return x.copy(), y.copy()


def validation_acceptance(before, after):
    if len(before) != 2 or len(after) != 2:
        return False
    if any(v is None or not np.isfinite(v) for v in [*before, *after]):
        return False
    return bool(min(after) >= .5 and np.mean(after) >= .65
                and np.mean(after) - np.mean(before) >= .03
                and all(b >= a for a, b in zip(before, after)))


def configure_trainable(network, *, decoder_only=False):
    for name, parameter in network.named_parameters():
        parameter.requires_grad_(not decoder_only or (name.startswith("decoder.") and ".encoder." not in name))
    parameters = [p for p in network.parameters() if p.requires_grad]
    if not parameters or (decoder_only and all(p.requires_grad for p in network.parameters())):
        raise ValueError("Expected a nonempty trainable decoder with a frozen encoder.")
    return parameters


def confirmation_acceptance(before, after):
    return bool(len(before) == len(after) == 2
                and all(s is not None and np.isfinite(s) for s in [*before, *after])
                and min(after) >= .5 and all(b >= a for a, b in zip(before, after))
                and np.mean(after) - np.mean(before) >= .02)


def patient_sampling_weights(foreground_counts, uniform_fraction=.25):
    """Train-only inverse-sqrt lesion-size weighting, retaining negative patients."""
    counts = np.asarray(foreground_counts, dtype=float)
    if (counts.ndim != 1 or not len(counts) or not np.isfinite(counts).all()
            or np.any(counts < 0) or not 0 < uniform_fraction <= 1):
        raise ValueError("Expected nonnegative training counts and a positive uniform mixture.")
    inverse = np.zeros_like(counts)
    positive = counts > 0
    if not positive.any():
        return np.full(len(counts), 1 / len(counts))
    inverse[positive] = 1 / np.sqrt(counts[positive])
    return uniform_fraction / len(counts) + (1-uniform_fraction) * inverse / inverse.sum()


def run(workspace, output, plan_path, gpu):
    import torch
    import torch.nn.functional as F
    from nnunetv2.inference.predict_from_raw_data import nnUNetPredictor
    from nnunetv2.inference.export_prediction import convert_predicted_logits_to_segmentation_with_correct_shape

    workspace, output = Path(workspace).resolve(), Path(output).resolve()
    root = Path(__file__).resolve().parents[1]
    registered = Path(plan_path).read_bytes()
    plan = json.loads(registered)
    expanded = plan["experiment_id"] in {"OPT-LIVER-006", "OPT-LIVER-008", "OPT-LIVER-010"}
    train_patients = [54, 77, 53, 72, 31, 75] + ([74, 41, 42, 37, 46, 71] if expanded else [])
    if (os.name != "posix" or not output.is_relative_to(workspace / "results")
            or plan["experiment_id"] not in {"OPT-LIVER-003", "OPT-LIVER-005", "OPT-LIVER-006", "OPT-LIVER-008", "OPT-LIVER-010"}
            or plan["dataset"]["train_patients"] != train_patients
            or plan["dataset"]["validation_patients"] != [63, 66]
            or plan["dataset"]["known_diagnostic_patients"] != [0, 45]):
        raise ValueError("Use the registered server-only patient split and a new output directory.")
    config = plan["training"]
    sources_path = workspace / "data/msd_liver/adaptation-source-verified.json" if expanded else SOURCES
    ledger = ExperimentLog.create(output, {**plan, "registered_plan_sha256": __import__('hashlib').sha256(registered).hexdigest(),
                                          "source_manifest_sha256": sha256_file(sources_path)}, source_root=root)
    (output / "registered-plan.json").write_bytes(registered)
    start_time = time.monotonic()
    try:
        device = available_gpu(gpu, ledger.event)
        # CUDA has not been initialized before this point.
        os.environ.update(CUDA_VISIBLE_DEVICES=device["uuid"], CUDA_DEVICE_ORDER="PCI_BUS_ID", nnUNet_compile="false")
        torch.set_num_threads(4)
        seed = plan["training"]["seed"]
        random.seed(seed)
        np.random.seed(seed)
        torch.manual_seed(seed)
        rng = np.random.default_rng(seed)
        ledger.event("gpu_selected", **device)
        cache, data = workspace / "models/totalsegmentator", workspace / "data/msd_liver/Task03_Liver"
        source = json.loads(sources_path.read_text(encoding="utf-8"))
        if expanded and source["input_manifest_sha256"] != sha256_file(root / "scripts/liver_adaptation_sources.json"):
            raise ValueError("Adaptation sources do not match the registered static manifest.")
        members = {m["name"]: m for m in source["members"]}
        patient_groups = ("train_patients", "validation_patients", "known_diagnostic_patients") + (("confirmation_patients",) if expanded else ())
        for patient in sum([plan["dataset"][key] for key in patient_groups], []):
            for folder in ("imagesTr", "labelsTr"):
                name = f"Task03_Liver/{folder}/liver_{patient}.nii.gz"
                if sha256_file(workspace / "data/msd_liver" / name) != members[name]["sha256"]:
                    raise ValueError("Pinned input differs: " + name)
        model_folder = next((cache / "nnunet/results").glob("Dataset591_*/nnUNetTrainer*"))
        initial_checkpoint = model_folder / "fold_0/checkpoint_final.pth"
        if sha256_file(initial_checkpoint) != plan["initialization"]["checkpoint_sha256"]:
            raise ValueError("Unexpected pretrained checkpoint.")
        prepared = {}
        parent = None
        reuse_root = workspace / "results" / plan["initialization"]["reuse_preprocessing_study"] if expanded else None
        if plan["experiment_id"] == "OPT-LIVER-005":
            parent = workspace / "results" / plan["initialization"]["parent_study"]
            parent_checkpoint = parent / plan["initialization"]["parent_checkpoint"]
            if not parent_checkpoint.is_relative_to(workspace / "results") or sha256_file(parent_checkpoint) != plan["initialization"]["parent_checkpoint_sha256"]:
                raise ValueError("Parent checkpoint hash mismatch.")

        def prepare(patient, training):
            destination = output / "prepared" / f"liver_{patient}"
            previous_root = parent if parent is not None else reuse_root
            previous = previous_root / "prepared" / f"liver_{patient}" if previous_root else None
            if previous is not None and previous.exists():
                record = json.loads((previous / "record.json").read_text())
                if sha256_file(previous / "data.npy") != record["data_sha256"]:
                    raise ValueError("Parent preprocessed image changed.")
                if training and sha256_file(previous / "target.npy") != record["training_target_sha256"]:
                    raise ValueError("Parent training target changed.")
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.symlink_to(previous, target_is_directory=True)
                with (previous / "properties.pkl").open("rb") as stream:
                    properties = pickle.load(stream)  # Trusted, generated and retained by our parent run.
                item = {"patient": patient, "directory": destination,
                        "slices": tuple(slice(a, b) for a, b in record["bbox_xyz"]),
                        "x": np.load(previous / "data.npy", mmap_mode="r"), "properties": properties}
                if training:
                    item["y"] = np.load(previous / "target.npy", mmap_mode="r")
                    coords = np.argwhere(item["y"][0] > 0)
                    if len(coords) > 100000:
                        coords = coords[rng.choice(len(coords), 100000, replace=False)]
                    item["foreground"] = coords
                prepared[patient] = item
                ledger.event("preprocessed_case_reused", patient=patient, training=training, data_sha256=record["data_sha256"],
                             properties_sha256=sha256_file(previous / "properties.pkl"), parent=str(previous))
                return item
            destination.mkdir(parents=True, exist_ok=False)
            roi_directory = destination / "ai-liver"
            # Separate child to free its crop-model VRAM before training.
            command = [sys.executable, "-u", "-m", "scripts.run_liver_refinement", "--roi-image", str(data / "imagesTr" / f"liver_{patient}.nii.gz"),
                       "--roi-cache", str(cache), "--roi-output", str(roi_directory)]
            code = _run_child(command, root, dict(os.environ, OMP_NUM_THREADS="4", OPENBLAS_NUM_THREADS="4", MKL_NUM_THREADS="4"),
                              destination / "roi.log")
            if code:
                raise RuntimeError(f"Liver ROI failed for patient {patient}: exit {code}")
            image = read_image(data / "imagesTr" / f"liver_{patient}.nii.gz", modality="CT")
            roi = read_image(roi_directory / "mask.nii.gz", kind="label")
            assert_same_grid(image, roi)
            bounds = ndimage.find_objects(roi.data.astype(np.uint8))[0]
            padding = np.ceil(20 / np.asarray(image.spacing)).astype(int)
            starts = np.asarray([max(0, b.start - int(p)) for b, p in zip(bounds, padding)])
            stops = np.asarray([min(n, b.stop + int(p)) for n, b, p in zip(image.data.shape, bounds, padding)])
            slices = tuple(slice(int(a), int(b)) for a, b in zip(starts, stops))
            affine = image.affine.copy()
            affine[:3, 3] += affine[:3, :3] @ starts
            cropped = ImageVolume(image.data[slices], affine, "CT", "HU", "image")
            write_image(cropped, destination / "image.nii.gz")
            seg_path = None
            if training:
                truth = read_image(data / "labelsTr" / f"liver_{patient}.nii.gz", kind="label")
                assert_same_grid(image, truth)
                binary = (truth.data[slices] == 2).astype(np.uint8)
                seg_path = destination / "training-tumour.nii.gz"
                write_image(ImageVolume(binary, affine, "CT", "label", "label"), seg_path)
            preprocessor = predictor.configuration_manager.preprocessor_class(verbose=False)
            x, y, properties = preprocessor.run_case([str(destination / "image.nii.gz")], str(seg_path) if seg_path else None,
                predictor.plans_manager, predictor.configuration_manager, predictor.dataset_json)
            np.save(destination / "data.npy", x.astype(np.float32), allow_pickle=False)
            if training:
                np.save(destination / "target.npy", y.astype(np.int16), allow_pickle=False)
            with (destination / "properties.pkl").open("xb") as stream:
                pickle.dump(properties, stream)
            item = {"patient": patient, "directory": destination, "slices": slices,
                    "x": np.load(destination / "data.npy", mmap_mode="r"), "properties": properties}
            if training:
                item["y"] = np.load(destination / "target.npy", mmap_mode="r")
                coords = np.argwhere(item["y"][0] > 0)
                if len(coords) > 100000:
                    coords = coords[rng.choice(len(coords), 100000, replace=False)]
                item["foreground"] = coords
            write_json(destination / "record.json", {"patient": patient, "role": "train" if training else "inference",
                "bbox_xyz": [[int(a), int(b)] for a, b in zip(starts, stops)], "margin_mm": 20,
                "crop_source": "predicted liver only; no human truth used for bbox",
                "source_image_sha256": sha256_file(data / "imagesTr" / f"liver_{patient}.nii.gz"),
                "data_sha256": sha256_file(destination / "data.npy"),
                "training_target_sha256": sha256_file(destination / "target.npy") if training else None})
            ledger.event("case_preprocessed", patient=patient, training=training, shape=list(x.shape))
            prepared[patient] = item
            return item

        # Initialize on CPU; ROI children can use the GPU without competing with
        # a resident training network. Move the network only after preprocessing.
        predictor = nnUNetPredictor(tile_step_size=.5, use_gaussian=True, use_mirroring=False,
            perform_everything_on_device=False, device=torch.device("cpu"), verbose=False, verbose_preprocessing=False, allow_tqdm=False)
        predictor.initialize_from_trained_model_folder(str(model_folder), use_folds=(0,))
        # nnUNet initializes the architecture and defers loading weights until
        # prediction. Load explicitly before snapshotting step 0 or training.
        network_init = predictor.network.load_state_dict(predictor.list_of_parameters[0], strict=True)
        ledger.event("pretrained_network_loaded", checkpoint_sha256=sha256_file(initial_checkpoint),
                     missing_keys=list(network_init.missing_keys), unexpected_keys=list(network_init.unexpected_keys))
        if parent is not None:
            state = torch.load(parent_checkpoint, map_location="cpu", weights_only=False)
            predictor.network.load_state_dict(state["network_weights"], strict=True)
            ledger.event("parent_weights_loaded", path=str(parent_checkpoint), sha256=sha256_file(parent_checkpoint))
        for patient in plan["dataset"]["train_patients"]:
            prepare(patient, True)
        for patient in plan["dataset"]["validation_patients"]:
            prepare(patient, False)
        sample_weights = None
        if config.get("patient_sampling") == "inverse-sqrt-foreground-plus-uniform":
            counts = [int(np.count_nonzero(prepared[p]["y"] > 0)) for p in train_patients]
            sample_weights = patient_sampling_weights(counts)
            ledger.event("training_patient_sampling", patients=train_patients, foreground_counts=counts,
                         probabilities=sample_weights.tolist(), annotation_scope="training only")
        predictor.device = torch.device("cuda", 0)
        predictor.perform_everything_on_device = True
        network = predictor.network.to(predictor.device)
        trainable = configure_trainable(network, decoder_only=parent is not None)
        optimizer = torch.optim.AdamW(trainable, lr=config["learning_rate"], weight_decay=config["weight_decay"])
        ce_weights = torch.tensor([1., config.get("foreground_ce_weight", 1.)], device=predictor.device)
        scaler = torch.amp.GradScaler("cuda")
        validations = []
        best_mean, best_step, best_scores = -1., 0, None
        checkpoints = output / "checkpoints"
        checkpoints.mkdir()

        def weights_cpu():
            return {key: value.detach().cpu().clone() for key, value in network.state_dict().items()}

        def assess(step, patients, stage):
            network.eval()
            predictor.list_of_parameters = [weights_cpu()]
            records = []
            for patient in patients:
                item = prepared.get(patient)
                if item is None:
                    # Release training VRAM while the separate ROI child runs.
                    network.to("cpu")
                    torch.cuda.empty_cache()
                    item = prepare(patient, False)
                    network.to(predictor.device)
                tensor = torch.from_numpy(np.array(item["x"], copy=True))
                logits = predictor.predict_logits_from_preprocessed_data(tensor)
                segmentation = convert_predicted_logits_to_segmentation_with_correct_shape(logits,
                    predictor.plans_manager, predictor.configuration_manager,
                    predictor.label_manager, item["properties"], num_threads_torch=4)
                destination = output / "evaluation" / stage / f"step-{step:04d}" / f"liver_{patient}"
                destination.mkdir(parents=True, exist_ok=False)
                writer = predictor.plans_manager.image_reader_writer_class()
                writer.write_seg(segmentation, str(destination / "roi-prediction.nii.gz"), item["properties"])
                crop_prediction = read_image(destination / "roi-prediction.nii.gz", kind="label")
                cropped_image = read_image(item["directory"] / "image.nii.gz", modality="CT")
                assert_same_grid(cropped_image, crop_prediction)
                image = read_image(data / "imagesTr" / f"liver_{patient}.nii.gz", modality="CT")
                full = np.zeros(image.data.shape, np.uint8)
                full[item["slices"]] = (crop_prediction.data > 0).astype(np.uint8)
                prediction = ImageVolume(full, image.affine, "CT", "label", "label")
                write_image(prediction, destination / "mask.nii.gz")
                # Human annotation is opened for scoring only after prediction.
                truth = read_image(data / "labelsTr" / f"liver_{patient}.nii.gz", kind="label")
                metrics = evaluate(prediction, truth, prediction_labels=[1], truth_labels=[2])
                record = {"patient": patient, "metrics": metrics, "prediction_sha256": sha256_file(destination / "mask.nii.gz"),
                          "image_sha256": sha256_file(data / "imagesTr" / f"liver_{patient}.nii.gz"),
                          "truth_sha256": sha256_file(data / "labelsTr" / f"liver_{patient}.nii.gz")}
                write_json(destination / "metrics.json", record)
                records.append(record)
                del logits, tensor, segmentation
            scores = [r["metrics"]["dice"] for r in records]
            mean = float(np.mean(scores)) if all(s is not None for s in scores) else None
            result = {"step": step, "stage": stage, "mean_dice": mean, "scores": scores, "patients": records}
            write_json(output / f"{stage}-step-{step:04d}.json", result)
            ledger.event("scores_recorded", step=step, stage=stage, scores=scores, mean_dice=mean)
            return result

        def checkpoint(step):
            destination = checkpoints / f"step-{step:04d}.pt"
            with destination.open("xb") as stream:
                torch.save({"network_weights": weights_cpu(), "optimizer_state": optimizer.state_dict(),
                    "scaler_state": scaler.state_dict(), "step": step, "seed": seed,
                    "python_rng_state": random.getstate(), "numpy_rng_state": rng.bit_generator.state,
                    "torch_rng_state": torch.get_rng_state(), "cuda_rng_states": torch.cuda.get_rng_state_all(),
                    "initial_checkpoint_sha256": plan["initialization"]["checkpoint_sha256"],
                    "parent_checkpoint_sha256": plan["initialization"].get("parent_checkpoint_sha256"),
                    "target": "human MSD tumour label2 -> experimental label1", "experiment_id": plan["experiment_id"]}, stream)
            ledger.event("checkpoint_saved", step=step, path=str(destination.relative_to(output)), sha256=sha256_file(destination))

        baseline = assess(0, plan["dataset"]["validation_patients"], "validation")
        checkpoint(0)
        validations.append(baseline)
        if baseline["mean_dice"] is None:
            raise ValueError("Validation tumour Dice is undefined; retain evidence rather than select using invalid scores.")
        best_mean, best_scores = baseline["mean_dice"], baseline["scores"]
        ledger.event("training_started", train_patients=plan["dataset"]["train_patients"],
                     validation_patients=plan["dataset"]["validation_patients"], parameter_count=sum(p.numel() for p in network.parameters()),
                     trainable_parameter_count=sum(p.numel() for p in trainable))
        curve = (output / "training-curve.csv").open("x", encoding="utf-8", buffering=1)
        curve.write("step,patient,loss,cross_entropy,soft_dice_loss,elapsed_seconds\n")
        try:
            for step in range(1, config["steps"] + 1):
                if time.monotonic() - start_time > config["time_limit_seconds"]:
                    raise TimeoutError("Registered 1800-second experiment budget reached; no scores will be invented.")
                network.train()
                patient = int(rng.choice(plan["dataset"]["train_patients"], p=sample_weights))
                item = prepared[patient]
                x, y = sample_patch(item["x"], item["y"], item["foreground"], rng,
                                    patch=tuple(config["patch_size_zyx"]), foreground_probability=config["foreground_sampling_probability"])
                x = torch.from_numpy(x[None]).to(predictor.device)
                y = torch.from_numpy(y[None]).to(predictor.device)
                if config.get("z_scale_augmentation", True) and rng.random() < .3:
                    theta = torch.eye(3, 4, device=predictor.device)[None]
                    theta[0, 2, 2] = float(rng.uniform(.5, 2.))
                    grid = F.affine_grid(theta, x.shape, align_corners=False)
                    x = F.grid_sample(x, grid, align_corners=False)
                    y = F.grid_sample(y[:, None].float(), grid, mode="nearest", align_corners=False)[:, 0].long()
                optimizer.zero_grad(set_to_none=True)
                with torch.autocast(device_type="cuda", dtype=torch.float16):
                    logits = network(x)
                    if isinstance(logits, (tuple, list)):
                        logits = logits[0]
                    ce = F.cross_entropy(logits.float(), y, weight=ce_weights)
                    probability = logits.float().softmax(1)[:, 1]
                    target = y.float()
                    dice_loss = 1 - (2 * (probability * target).sum() + 1) / (probability.sum() + target.sum() + 1)
                    loss = ce + dice_loss
                if not torch.isfinite(loss):
                    raise ValueError("Nonfinite training loss.")
                scaler.scale(loss).backward()
                scaler.unscale_(optimizer)
                torch.nn.utils.clip_grad_norm_(network.parameters(), 12)
                scaler.step(optimizer)
                scaler.update()
                curve.write(f"{step},{patient},{loss.item():.9f},{ce.item():.9f},{dice_loss.item():.9f},{time.monotonic()-start_time:.3f}\n")
                if step % 25 == 0:
                    ledger.event("training_progress", step=step, loss=float(loss), patient=patient)
                del logits, x, y, loss, ce, probability, target, dice_loss
                if step in config["validation_steps"]:
                    metrics = assess(step, plan["dataset"]["validation_patients"], "validation")
                    checkpoint(step)
                    validations.append(metrics)
                    if metrics["mean_dice"] is not None and metrics["mean_dice"] > best_mean:
                        best_mean, best_step, best_scores = metrics["mean_dice"], step, metrics["scores"]
        finally:
            curve.close()
        selection = {"selected_step": best_step, "validation_mean_dice": best_mean, "validation_scores": best_scores,
                     "checkpoint": f"checkpoints/step-{best_step:04d}.pt", "checkpoint_sha256": sha256_file(checkpoints / f"step-{best_step:04d}.pt"),
                     "diagnostic_scores_used_for_selection": False}
        with (output / "selected-checkpoint.json").open("x", encoding="utf-8") as stream:
            json.dump(selection, stream, indent=2)
        ledger.event("checkpoint_frozen", **selection)
        selected = torch.load(checkpoints / f"step-{best_step:04d}.pt", map_location="cpu", weights_only=False)
        network.load_state_dict(selected["network_weights"])
        diagnostics = assess(best_step, plan["dataset"]["known_diagnostic_patients"], "known-diagnostics")
        confirmation = None
        acceptable = validation_acceptance(baseline["scores"], best_scores)
        if plan["experiment_id"] == "OPT-LIVER-006":
            original_weights = torch.load(initial_checkpoint, map_location="cpu", weights_only=False)["network_weights"]
            network.load_state_dict(original_weights, strict=True)
            before = assess(0, plan["dataset"]["confirmation_patients"], "confirmation-baseline")
            network.load_state_dict(selected["network_weights"], strict=True)
            after = assess(best_step, plan["dataset"]["confirmation_patients"], "confirmation-selected")
            confirmation = {"before": before, "after": after,
                            "criterion_met": confirmation_acceptance(before["scores"], after["scores"])}
            acceptable = acceptable and confirmation["criterion_met"]
        validation_met = validation_acceptance(baseline["scores"], best_scores)
        if plan["experiment_id"] in {"OPT-LIVER-008", "OPT-LIVER-010"}:
            acceptable = False  # Fresh confirmation belongs to a later registered run.
        result = {"experiment_id": plan["experiment_id"], "status": "completed", "selection": selection,
                  "validation_curve": validations, "diagnostics": diagnostics,
                  "confirmation": confirmation, "course_demonstration_criterion_met": acceptable,
                  "course_validation_criterion_met": validation_met,
                  "independent_final_test": False, "production_label_64_modified": False, "accuracy_0_95_claim": False,
                  "training_curve_sha256": sha256_file(output / "training-curve.csv"), "training_steps": config["steps"]}
        ledger.finish(result)
        return result
    except Exception as exc:
        ledger.finish({"experiment_id": plan["experiment_id"], "status": "failed", "error": f"{type(exc).__name__}: {exc}",
                       "traceback": traceback.format_exc()})
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--gpu", type=int, default=0)
    args = parser.parse_args()
    run(args.workspace, args.output, args.plan, args.gpu)
