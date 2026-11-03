"""Run the preregistered OPT-LIVER-001 diagnostic comparison on a server GPU."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import traceback

from backend.cohort import run_cohort
from backend.experiment_log import ExperimentLog
from backend.model_adapters import sha256_file
from backend.pipeline import write_json
from scripts.fetch_liver_validation import SOURCES
from scripts.infer_liver_candidate import VARIANTS


METRICS = ("dice", "iou", "assd_mm", "hd95_mm")


def compare_reports(reports, patients):
    indexed = {}
    for variant in VARIANTS:
        indexed[variant] = {}
        for row in reports[variant]["rows"]:
            if row["case_id"] in indexed[variant] or row["case_id"] not in patients:
                raise ValueError("Unexpected or duplicate patient in comparison report.")
            indexed[variant][row["case_id"]] = row
        if set(indexed[variant]) != set(patients):
            raise ValueError("Comparison must retain every planned patient, including failed evaluations.")
    pairs = []
    for patient in patients:
        baseline, candidate = [indexed[v][patient] for v in VARIANTS]
        for field in ("image", "truth"):
            values = [row.get("input_sha256", {}).get(field) for row in (baseline, candidate)]
            if all(values) and values[0] != values[1]:
                raise ValueError("Paired reports have different image or truth hashes.")
        valid = all(row["status"] in {"ok", "one_empty", "both_empty"} and row.get("metrics") is not None
                    and row["metrics"].get("prediction_labels") == [1]
                    and row["metrics"].get("truth_labels") == [2]
                    and row.get("input_sha256", {}).get("image")
                    and row.get("input_sha256", {}).get("truth") for row in (baseline, candidate))
        before, after = baseline.get("metrics") or {}, candidate.get("metrics") or {}
        deltas = {m: after[m] - before[m] if valid and before.get(m) is not None and after.get(m) is not None else None
                  for m in METRICS}
        pairs.append({"case_id": patient, "status": "evaluated" if valid else "incomplete",
                      "baseline": {m: before.get(m) for m in METRICS},
                      "candidate": {m: after.get(m) for m in METRICS}, "delta_candidate_minus_baseline": deltas,
                      "baseline_status": baseline["status"], "candidate_status": candidate["status"],
                      "errors": [r.get("error") for r in (baseline, candidate) if r.get("error")]})
    complete = all(p["status"] == "evaluated" and p["delta_candidate_minus_baseline"]["dice"] is not None for p in pairs)
    mean_delta = sum(p["delta_candidate_minus_baseline"]["dice"] for p in pairs) / len(pairs) if complete else None
    regressions = [p["case_id"] for p in pairs if p["delta_candidate_minus_baseline"]["dice"] is not None
                   and p["delta_candidate_minus_baseline"]["dice"] < 0]
    return {"paired_complete": complete, "patients": len(patients), "pairs": pairs,
            "mean_dice_delta": mean_delta,
            "dice_regressions": regressions,
            "descriptive_improvement": bool(complete and mean_delta > 0 and not regressions),
            "distance_worsened": {m: [p["case_id"] for p in pairs if p["delta_candidate_minus_baseline"][m] is not None
                                      and p["delta_candidate_minus_baseline"][m] > 0] for m in ("assd_mm", "hd95_mm")},
            "automatic_production_promotion": False,
            "interpretation": "Development-case label agreement only; broader lesions are not synonymous with malignant tumour. "
                              "No independent held-out or clinical accuracy claim."}


def _gpu(gpu):
    query = subprocess.check_output(["nvidia-smi", f"--id={gpu}", "--query-gpu=uuid,memory.free,utilization.gpu",
                                     "--format=csv,noheader,nounits"], text=True)
    uuid, memory, utilization = [part.strip() for part in query.strip().split(",")]
    if int(memory) < 16000 or int(utilization) > 10:
        raise RuntimeError("GPU is no longer idle; no other job will be stopped.")
    return {"uuid": uuid, "free_mib": int(memory), "utilization_percent": int(utilization)}


def _run_child(command, root, environment, log_path):
    with log_path.open("xb") as stream:
        child = subprocess.Popen(command, cwd=root, env=environment, stdout=stream, stderr=subprocess.STDOUT,
                                 start_new_session=True)
        try:
            return child.wait(timeout=1800)
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGTERM)
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait(timeout=10)
            raise


def run(workspace, output, gpu, plan_path):
    workspace, output, plan_path = Path(workspace).resolve(), Path(output).resolve(), Path(plan_path).resolve()
    if not output.is_relative_to(workspace / "results") or os.name != "posix":
        raise ValueError("Run on a Linux server with outputs inside its private workspace/results.")
    if type(gpu) is not int or gpu < 0:
        raise ValueError("Choose a nonnegative physical GPU index.")
    registered = plan_path.read_bytes()
    plan = json.loads(registered)
    patients = ["liver_0", "liver_45"]
    if (plan["experiment_id"] != "OPT-LIVER-001" or plan["dataset"]["patients"] != patients
            or plan["dataset"]["truth_labels"] != [2]
            or plan["trials"] != [{"id": k, **v} for k, v in VARIANTS.items()]):
        raise ValueError("Plan does not match this recorded comparison protocol.")
    pinned = json.loads(SOURCES.read_text(encoding="utf-8"))
    members = {m["name"]: m for m in pinned["members"]}
    data = workspace / "data/msd_liver"
    inputs = []
    for patient in patients:
        paths = {name: f"Task03_Liver/{folder}/{patient}.nii.gz" for name, folder in (("image", "imagesTr"), ("truth", "labelsTr"))}
        inputs.append({"case_id": patient, "files": {k: {"path": str(data / p), "expected_sha256": members[p]["sha256"]}
                                                      for k, p in paths.items()}})
    effective_plan = {**plan, "registered_plan_sha256": hashlib.sha256(registered).hexdigest(),
                      "pinned_source_manifest_sha256": sha256_file(SOURCES), "inputs": inputs}
    root = Path(__file__).resolve().parents[1]
    ledger = ExperimentLog.create(output, effective_plan, source_root=root)
    (output / "registered-plan.json").write_bytes(registered)
    records, reports = [], {}
    try:
        for entry in inputs:
            for item in entry["files"].values():
                if sha256_file(item["path"]) != item["expected_sha256"]:
                    raise ValueError("Input differs from the pinned public case: " + item["path"])
        cache = workspace / "models/totalsegmentator"
        for identifier in (8, 591, 297, 298):
            if not list((cache / "nnunet/results").glob(f"Dataset{identifier:03d}_*/**/checkpoint_final.pth")):
                raise ValueError(f"Prepare model {identifier} before launching this comparison.")
        ledger.event("inputs_verified", patients=patients)
        for variant in VARIANTS:
            cases = []
            for entry in inputs:
                patient = entry["case_id"]
                destination = output / "predictions" / variant / patient
                logs = output / "logs"
                logs.mkdir(exist_ok=True)
                log_path = logs / f"{variant}-{patient}.log"
                command = [sys.executable, "-u", "-m", "scripts.infer_liver_candidate",
                           "--variant", variant, "--image", entry["files"]["image"]["path"],
                           "--cache", str(cache), "--output", str(destination), "--device", "gpu"]
                record = {"variant": variant, "case_id": patient, "command": command,
                          "log": log_path.relative_to(output).as_posix()}
                try:
                    device = _gpu(gpu)
                    environment = dict(os.environ, CUDA_VISIBLE_DEVICES=device["uuid"], CUDA_DEVICE_ORDER="PCI_BUS_ID",
                                       OMP_NUM_THREADS="4", OPENBLAS_NUM_THREADS="4", MKL_NUM_THREADS="4",
                                       ITK_GLOBAL_DEFAULT_NUMBER_OF_THREADS="4", nnUNet_compile="false")
                    record["gpu"] = device
                    ledger.event("inference_started", **record)
                    code = _run_child(command, root, environment, log_path)
                    record.update(status="success" if code == 0 else "failed", exit_code=code)
                except Exception as exc:
                    record.update(status="failed", error=f"{type(exc).__name__}: {exc}")
                records.append(record)
                ledger.event("inference_finished", **record)
                cases.append({"case_id": patient, "patient_id": "msd_" + patient,
                              "image": entry["files"]["image"]["path"], "prediction": str(destination / "mask.nii.gz"),
                              "truth": {"tumour_reference": entry["files"]["truth"]["path"]}})
            manifest = {"schema_version": "2.0", "dataset": {
                "name": "MSD Task03 Liver OPT-LIVER-001 development diagnostic cases",
                "source": pinned["upstream"], "license": pinned["license"], "annotation_origin": "human",
                "training_overlap": "unknown", "role": "development_diagnostic", "candidate_variant": variant,
                "definition_warning": "Candidate liver lesions may include non-malignant findings outside the tumour reference."},
                "targets": [{"name": "tumour_reference", "prediction_labels": [1], "truth_labels": [2],
                             "anatomical_definition": "Experimental prediction against human MSD tumour label 2 only; "
                             "candidate lesion ontology is broader and not asserted equivalent."}], "cases": cases}
            manifest_path = output / f"{variant}-manifest.json"
            write_json(manifest_path, manifest)
            reports[variant] = run_cohort(manifest_path, output / "evaluation" / variant)
            ledger.event("evaluation_finished", variant=variant, status=reports[variant]["status"],
                         report_sha256=sha256_file(output / "evaluation" / variant / "report.json"))
        comparison = compare_reports(reports, patients)
        successful = comparison["paired_complete"] and all(r["status"] == "success" for r in records)
        if not successful:
            comparison["descriptive_improvement"] = False
        result = {"experiment_id": plan["experiment_id"], "status": "completed" if successful else "completed_with_errors",
                  "runs": records, "comparison": comparison,
                  "summary_by_variant": {v: report["summary_by_target"] for v, report in reports.items()}}
        with (output / "comparison.csv").open("x", encoding="utf-8-sig", newline="") as stream:
            fields = ["case_id", "status"] + [f"{prefix}_{m}" for prefix in ("baseline", "candidate", "delta") for m in METRICS]
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            for pair in comparison["pairs"]:
                row = {"case_id": pair["case_id"], "status": pair["status"]}
                for prefix, key in (("baseline", "baseline"), ("candidate", "candidate"), ("delta", "delta_candidate_minus_baseline")):
                    row.update({f"{prefix}_{m}": pair[key][m] for m in METRICS})
                writer.writerow(row)
        ledger.finish(result)
        return result
    except Exception as exc:
        ledger.finish({"status": "failed", "error": f"{type(exc).__name__}: {exc}",
                       "traceback": traceback.format_exc(), "runs": records})
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--gpu", type=int, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.workspace, args.output, args.gpu, args.plan)
    raise SystemExit(0 if result["status"] == "completed" else 2)
