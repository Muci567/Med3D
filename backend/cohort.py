"""Multi-tissue human-reference evaluation, with patient and leakage accounting.

The evaluation process is separate from inference. Independence of the *data*
must be established externally and is never inferred from a high Dice score.
"""
from datetime import datetime, timezone
import csv
import hashlib
import json
from pathlib import Path
import re
from time import perf_counter

from backend.algorithms.metrics import evaluate, validate_labels
from backend.algorithms.volume import assert_same_grid
from backend.batch import summarize
from backend.io_formats.images import read_image
from backend.model_adapters import sha256_file
from backend.pipeline import git_revision, write_json


def _identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", value):
        raise ValueError("Identifiers must be 1..80 ASCII letters, digits, underscores or hyphens.")
    return value


def load_cohort(path):
    path = Path(path).resolve()
    raw = path.read_bytes()
    doc = json.loads(raw)
    if not isinstance(doc, dict) or doc.get("schema_version") != "2.0":
        raise ValueError('Multi-tissue manifest requires schema_version "2.0".')
    dataset = doc.get("dataset", {})
    if (not isinstance(dataset, dict) or dataset.get("annotation_origin") != "human"
            or not dataset.get("source") or not dataset.get("license")):
        raise ValueError("Dataset requires human annotation_origin, source and license.")
    if dataset.get("training_overlap") not in {"unknown", "possible", "known", "excluded_by_documented_split"}:
        raise ValueError("Declare training_overlap explicitly; do not assume an external dataset is held out.")
    if dataset["training_overlap"] == "excluded_by_documented_split" and not dataset.get("split_evidence"):
        raise ValueError("A declared held-out split requires split_evidence.")
    targets = doc.get("targets")
    if not isinstance(targets, list) or not targets:
        raise ValueError("A nonempty targets list is required.")
    names = set()
    for target in targets:
        if not isinstance(target, dict):
            raise ValueError("Each target must be an object.")
        name = _identifier(target.get("name"))
        if name.casefold() in names:
            raise ValueError("Target names must be unique.")
        names.add(name.casefold())
        validate_labels(target.get("prediction_labels"))
        validate_labels(target.get("truth_labels"))
        if not target.get("anatomical_definition"):
            raise ValueError("Each target requires an anatomical_definition to audit label equivalence.")
    if not isinstance(doc.get("cases"), list) or not doc["cases"]:
        raise ValueError("A nonempty cases list is required.")
    cases, seen, patients = [], set(), set()
    for case in doc["cases"]:
        if not isinstance(case, dict) or not isinstance(case.get("truth"), dict):
            raise ValueError("Each case must be an object with a truth mapping.")
        case_id, patient = _identifier(case.get("case_id")), _identifier(case.get("patient_id"))
        if case_id.casefold() in seen or patient.casefold() in patients:
            raise ValueError("Cases must have unique case_id and patient_id (one acquisition per patient).")
        seen.add(case_id.casefold())
        patients.add(patient.casefold())
        entry = {**case, "truth": {}}
        for field in ("prediction", "image"):
            if not isinstance(case.get(field), str) or not case[field].strip():
                raise ValueError(f"Case requires a {field} file.")
            entry[field] = (path.parent / case[field]).resolve()
        for target in targets:
            value = case.get("truth", {}).get(target["name"])
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Every selected target requires a human truth file for every case.")
            truth = (path.parent / value).resolve()
            if truth == entry["prediction"]:
                raise ValueError("Prediction cannot be its own reference annotation.")
            entry["truth"][target["name"]] = truth
        cases.append(entry)
    return doc, cases, hashlib.sha256(raw).hexdigest()


def run_cohort(manifest, output_dir):
    doc, cases, manifest_hash = load_cohort(manifest)
    output = Path(output_dir).resolve()
    if output.exists():
        raise FileExistsError(f"Output already exists: {output}")
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / "manifest.json", doc)
    report = {"schema_version": "2.0", "created_at_utc": datetime.now(timezone.utc).isoformat(),
              "manifest_sha256": manifest_hash, "dataset": doc["dataset"], "targets": doc["targets"],
              "git": git_revision(), "status": "running", "planned_patients": len(cases), "rows": [],
              "independence": {"training_overlap": doc["dataset"]["training_overlap"],
                               "split_evidence": doc["dataset"].get("split_evidence"),
                               "verification": "Dataset independence is declared, not independently certified by this tool."},
              "interpretation": "Descriptive per-patient/per-target metrics. No population, clinical or >=0.95 accuracy claim. "
                                "Empty references/predictions are reported, never silently removed. "
                                "Multiple targets in a patient are not independent patients."}
    seen_images = set()

    def save():
        report["summary_by_target"] = {target["name"]: summarize([r for r in report["rows"] if r["target"] == target["name"]])
                                       for target in doc["targets"]}
        temporary = output / "report.json.tmp"
        write_json(temporary, report)
        temporary.replace(output / "report.json")
        with (output / "cases.csv.tmp").open("w", encoding="utf-8-sig", newline="") as stream:
            fields = ["case_id", "patient_id", "target", "status", "dice", "iou", "assd_mm", "hd95_mm", "error"]
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            for row in report["rows"]:
                writer.writerow({key: (row["metrics"] or {}).get(key) if key in {"dice", "iou", "assd_mm", "hd95_mm"}
                                 else row.get(key) for key in fields})
        (output / "cases.csv.tmp").replace(output / "cases.csv")

    save()
    for case in cases:
        input_error, hashes, prediction = None, {}, None
        try:
            hashes = {field: sha256_file(case[field]) for field in ("image", "prediction")}
            if hashes["image"] in seen_images:
                raise ValueError("Duplicate image content under different patient IDs.")
            seen_images.add(hashes["image"])
            if hashes["image"] == hashes["prediction"]:
                raise ValueError("The input image cannot be used as a segmentation prediction.")
            prediction = read_image(case["prediction"], kind="label")
            assert_same_grid(read_image(case["image"]), prediction)
        except Exception as exc:
            input_error = f"{type(exc).__name__}: {exc}"
        for target in doc["targets"]:
            started = perf_counter()
            row = {"case_id": case["case_id"], "patient_id": case["patient_id"], "target": target["name"],
                   "status": "error", "metrics": None, "error": input_error,
                   "input_sha256": dict(hashes), "prediction": str(case["prediction"]),
                   "truth": str(case["truth"][target["name"]])}
            if input_error is None:
                try:
                    row["input_sha256"]["truth"] = sha256_file(row["truth"])
                    truth = read_image(row["truth"], kind="label")
                    result = evaluate(prediction, truth, prediction_labels=target["prediction_labels"],
                                      truth_labels=target["truth_labels"])
                    row.update(status=result["status"], metrics=result)
                except Exception as exc:
                    row["error"] = f"{type(exc).__name__}: {exc}"
            row["total_seconds"] = perf_counter() - started
            report["rows"].append(row)
            save()
    report["status"] = "completed_with_errors" if any(row["status"] == "error" for row in report["rows"]) else "completed"
    save()
    return report
