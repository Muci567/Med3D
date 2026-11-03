"""OPT-LIVER-002: fixed development search, freeze, then eight-case confirmation."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback

import numpy as np

from backend.algorithms.volume import ImageVolume, assert_same_grid
from backend.cohort import run_cohort
from backend.experiment_log import ExperimentLog
from backend.io_formats.images import read_image, write_image
from backend.liver_refinement import constrain_to_liver, paired_scores, choose_development, accept_confirmation
from backend.model_adapters import sha256_file
from backend.pipeline import write_json
from scripts.compare_liver_models import _gpu, _run_child
from scripts.fetch_liver_validation import SOURCES
from scripts.infer_liver_candidate import INFERENCE_MODES, VARIANTS


def available_gpu(gpu, event, *, attempts=8):
    """Allow utilization counters to settle between our sequential child jobs."""
    for attempt in range(attempts):
        try:
            return _gpu(gpu)
        except RuntimeError as exc:
            if attempt == attempts - 1:
                raise
            event("waiting_for_idle_gpu", attempt=attempt + 1, reason=str(exc))
            time.sleep(2)


def infer_roi(image, cache, output):
    """Keep the AI liver completely separate from the human evaluation annotation."""
    from importlib.metadata import version
    if version("TotalSegmentator") != "2.18.0":
        raise ValueError("Expected TotalSegmentator 2.18.0.")
    os.environ.update(TOTALSEG_HOME_DIR=str(cache), TOTALSEG_WEIGHTS_PATH=str(cache / "nnunet/results"))
    from totalsegmentator.config import setup_totalseg, set_config_key
    from totalsegmentator.map_to_binary import class_map
    from totalsegmentator.python_api import totalsegmentator, get_task_config
    setup_totalseg()
    set_config_key("send_usage_stats", False)
    config = get_task_config("total", fast=True, quiet=True)
    if config["task_id"] != 297:
        raise ValueError("Unexpected liver ROI model.")
    output.mkdir(parents=True, exist_ok=False)
    import nibabel as nib
    image_volume = read_image(image, modality="CT")
    source = nib.Nifti1Image(image_volume.data.astype(np.float32), image_volume.affine)
    source.header.set_xyzt_units("mm")
    raw = totalsegmentator(source, output=None, task="total", fast=True, roi_subset=["liver"], ml=True,
                          device="gpu", quiet=True, nr_thr_resamp=1, nr_thr_saving=1)
    volume = ImageVolume(raw.get_fdata(), raw.affine, kind="label")
    assert_same_grid(image_volume, volume)
    identifier = next(i for i, name in class_map["total"].items() if name == "liver")
    mask = ImageVolume((volume.data == identifier).astype(np.uint8), volume.affine, "CT", "label", "label")
    if not mask.data.any():
        raise ValueError("AI liver ROI is empty.")
    write_image(mask, output / "mask.nii.gz")
    write_json(output / "run.json", {"task": "total", "fast": True, "model_id": 297,
               "input_sha256": sha256_file(image), "mask_sha256": sha256_file(output / "mask.nii.gz"),
               "config": config, "human_annotation_used": False,
               "weights": [{"path": p.relative_to(cache).as_posix(), "sha256": sha256_file(p)}
                           for p in sorted((cache / "nnunet/results").glob("Dataset297_*/**/checkpoint_final.pth"))]})


def candidate_names():
    names = [f"{variant}__{mode}__{guard}" for variant in VARIANTS for mode in INFERENCE_MODES
             for guard in ("raw", "liver3mm")]
    names += [f"{fusion}__standard__{guard}" for fusion in ("union", "intersection")
              for guard in ("raw", "liver3mm")]
    return names


def run(workspace, output, plan_path, gpu):
    workspace, output = Path(workspace).resolve(), Path(output).resolve()
    root = Path(__file__).resolve().parents[1]
    registered = Path(plan_path).read_bytes()
    plan = json.loads(registered)
    if (os.name != "posix" or not output.is_relative_to(workspace / "results")
            or plan["experiment_id"] != "OPT-LIVER-002"
            or plan["dataset"]["development_patients"] != [0, 45]
            or plan["dataset"]["confirmation_patients"] != [54, 77, 53, 72, 31, 75, 63, 66]):
        raise ValueError("Run the fixed OPT-LIVER-002 protocol in a new Linux server results directory.")
    ledger = ExperimentLog.create(output, {**plan, "registered_plan_sha256": hashlib.sha256(registered).hexdigest(),
                                          "source_manifest_sha256": sha256_file(SOURCES)}, source_root=root)
    (output / "registered-plan.json").write_bytes(registered)
    pinned = json.loads(SOURCES.read_text(encoding="utf-8"))
    members = {m["name"]: m for m in pinned["members"]}
    data, cache = workspace / "data/msd_liver", workspace / "models/totalsegmentator"
    runs = []

    def image_path(patient):
        return data / f"Task03_Liver/imagesTr/liver_{patient}.nii.gz"

    def verify(patients):
        for patient in patients:
            for folder in ("imagesTr", "labelsTr"):
                name = f"Task03_Liver/{folder}/liver_{patient}.nii.gz"
                if sha256_file(data / name) != members[name]["sha256"]:
                    raise ValueError("Input hash mismatch: " + name)
        ledger.event("inputs_verified", patients=patients)

    def invoke(patient, variant, mode):
        destination = output / "neural" / variant / mode / f"liver_{patient}"
        if (destination / "run.json").exists():
            return destination / "mask.nii.gz"
        if variant == "roi":
            command = [sys.executable, "-u", "-m", "scripts.run_liver_refinement", "--roi-image", str(image_path(patient)),
                       "--roi-cache", str(cache), "--roi-output", str(destination)]
        else:
            command = [sys.executable, "-u", "-m", "scripts.infer_liver_candidate", "--variant", variant, "--mode", mode,
                       "--image", str(image_path(patient)), "--cache", str(cache), "--output", str(destination)]
        log_path = output / "logs" / f"{variant}-{mode}-liver_{patient}.log"
        log_path.parent.mkdir(exist_ok=True)
        record = {"patient": patient, "variant": variant, "mode": mode, "command": command,
                  "log": str(log_path.relative_to(output))}
        try:
            device = available_gpu(gpu, ledger.event)
            environment = dict(os.environ, CUDA_VISIBLE_DEVICES=device["uuid"], CUDA_DEVICE_ORDER="PCI_BUS_ID",
                               OMP_NUM_THREADS="4", OPENBLAS_NUM_THREADS="4", MKL_NUM_THREADS="4",
                               ITK_GLOBAL_DEFAULT_NUMBER_OF_THREADS="4", nnUNet_compile="false")
            record["gpu"] = device
            ledger.event("inference_started", **record)
            code = _run_child(command, root, environment, log_path)
            record.update(status="success" if code == 0 else "failed", exit_code=code)
        except Exception as exc:
            record.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        runs.append(record)
        ledger.event("inference_finished", **record)
        return destination / "mask.nii.gz"

    def derive(patient, name):
        variant, mode, guard = name.split("__")
        variants = list(VARIANTS) if variant in ("union", "intersection") else [variant]
        paths = [invoke(patient, v, mode) for v in variants]
        volumes = [read_image(p, kind="label") for p in paths]
        reference = read_image(image_path(patient), modality="CT")
        for volume in volumes:
            assert_same_grid(reference, volume)
            if not set(np.unique(volume.data)) <= {0, 1}:
                raise ValueError("Expected experimental binary masks.")
        binary = volumes[0].data == 1
        if variant == "union":
            binary = binary | (volumes[1].data == 1)
        elif variant == "intersection":
            binary = binary & (volumes[1].data == 1)
        if guard == "liver3mm":
            roi_path = invoke(patient, "roi", "standard")
            roi = read_image(roi_path, kind="label")
            assert_same_grid(reference, roi)
            binary = constrain_to_liver(binary, roi.data == 1, reference.spacing, margin_mm=3)
            paths.append(roi_path)
        destination = output / "derived" / name / f"liver_{patient}"
        destination.mkdir(parents=True, exist_ok=False)
        write_image(ImageVolume(binary.astype(np.uint8), reference.affine, "CT", "label", "label"), destination / "mask.nii.gz")
        write_json(destination / "run.json", {"setting": name, "human_annotation_used": False,
                   "input_sha256": sha256_file(image_path(patient)),
                   "source_mask_sha256": {str(p.relative_to(output)): sha256_file(p) for p in paths},
                   "mask_sha256": sha256_file(destination / "mask.nii.gz"), "label": "experimental liver finding; not malignant diagnosis or production label 64",
                   "geometry_note": "Source identity geometry retained for liver_45; no guessed spacing."})
        return destination / "mask.nii.gz"

    def evaluate(stage, name, patients):
        cases = []
        for patient in patients:
            try:
                prediction = derive(patient, name)
            except Exception as exc:
                ledger.event("derivation_failed", stage=stage, candidate=name, patient=patient,
                             error=f"{type(exc).__name__}: {exc}")
                prediction = output / "missing-predictions" / stage / name / f"liver_{patient}.nii.gz"
            cases.append({"case_id": f"liver_{patient}", "patient_id": f"msd_{patient}", "image": str(image_path(patient)),
                          "prediction": str(prediction), "truth": {"tumour_reference": str(data / f"Task03_Liver/labelsTr/liver_{patient}.nii.gz")}})
        manifest = {"schema_version": "2.0", "dataset": {"name": "MSD OPT-LIVER-002 " + stage,
                    "source": pinned["upstream"], "license": pinned["license"], "annotation_origin": "human",
                    "training_overlap": "unknown", "role": stage, "candidate": name},
                    "targets": [{"name": "tumour_reference", "prediction_labels": [1], "truth_labels": [2],
                                 "anatomical_definition": "Experimental liver finding against MSD tumour annotation; broader lesion ontology not asserted equivalent."}], "cases": cases}
        manifest_path = output / "manifests" / f"{stage}-{name}.json"
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        write_json(manifest_path, manifest)
        report = run_cohort(manifest_path, output / "evaluation" / stage / name)
        ledger.event("evaluation_finished", stage=stage, candidate=name, status=report["status"])
        return report

    try:
        dev = plan["dataset"]["development_patients"]
        verify(dev)
        baseline_name = "baseline-008__standard__raw"
        baseline = evaluate("development", baseline_name, dev)
        comparisons = {}
        for name in candidate_names():
            if name == baseline_name:
                continue
            report = evaluate("development", name, dev)
            comparisons[name] = paired_scores(baseline, report, [f"liver_{p}" for p in dev])
        write_json(output / "development-comparisons.json", comparisons)
        selected = choose_development(comparisons)
        # Exclusive creation and event record must precede any confirmation inference.
        with (output / "selected-setting.json").open("x", encoding="utf-8") as stream:
            json.dump({"selected": selected, "rule": plan["selection"],
                       "development_comparisons_sha256": sha256_file(output / "development-comparisons.json")}, stream, indent=2)
        ledger.event("setting_frozen", selected=selected, sha256=sha256_file(output / "selected-setting.json"))
        confirmation = None
        if selected is not None:
            confirm = plan["dataset"]["confirmation_patients"]
            verify(confirm)
            before = evaluate("confirmation", baseline_name, confirm)
            after = evaluate("confirmation", selected, confirm)
            confirmation = paired_scores(before, after, [f"liver_{p}" for p in confirm])
        accepted = confirmation is not None and accept_confirmation(confirmation)
        result = {"experiment_id": "OPT-LIVER-002", "status": "completed", "selected": selected,
                  "development_comparisons": comparisons, "confirmation": confirmation,
                  "course_demonstration_criterion_met": accepted, "automatic_production_promotion": False,
                  "training_performed": False, "accuracy_0_95_claim": False, "runs": runs}
        ledger.finish(result)
        return result
    except Exception as exc:
        ledger.finish({"experiment_id": "OPT-LIVER-002", "status": "failed", "error": f"{type(exc).__name__}: {exc}",
                       "traceback": traceback.format_exc(), "runs": runs})
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--gpu", type=int, default=0)
    parser.add_argument("--roi-image", type=Path)
    parser.add_argument("--roi-cache", type=Path)
    parser.add_argument("--roi-output", type=Path)
    args = parser.parse_args()
    if args.roi_image:
        infer_roi(args.roi_image, args.roi_cache, args.roi_output)
    else:
        result = run(args.workspace, args.output, args.plan, args.gpu)
        raise SystemExit(0 if result["status"] == "completed" else 2)
