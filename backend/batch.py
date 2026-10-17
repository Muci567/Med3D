"""Case-wise evaluation with explicit label semantics and auditable failures."""
import csv
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import re
from time import perf_counter

import numpy as np

from backend.algorithms.metrics import evaluate, validate_labels
from backend.io_formats.images import read_image
from backend.model_adapters import sha256_file
from backend.pipeline import git_revision, run_segmentation, write_json

METRICS = ("dice", "iou", "assd_mm", "hd95_mm")


def load_manifest(path, *, infer_liver=False):
    path = Path(path).resolve()
    raw = path.read_bytes()
    doc = json.loads(raw)
    if not isinstance(doc, dict) or doc.get("schema_version") != "1.0":
        raise ValueError('Manifest must be an object with schema_version "1.0".')
    if not isinstance(doc.get("cases"), list) or not doc["cases"]:
        raise ValueError("Manifest cases must be a nonempty list.")
    pred_ids = validate_labels(doc.get("prediction_labels", [1]))
    truth_ids = validate_labels(doc.get("truth_labels", [1]))
    if infer_liver and pred_ids != [1]:
        raise ValueError("Liver AI exports project label 1; prediction_labels must be [1].")
    cases, seen = [], set()
    for case in doc["cases"]:
        if not isinstance(case, dict):
            raise ValueError("Each manifest case must be an object.")
        case_id = case.get("case_id")
        if not isinstance(case_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", case_id):
            raise ValueError("case_id must contain 1..80 ASCII letters, digits, underscores or hyphens.")
        if case_id.casefold() in seen or case_id.upper() in {
            "CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))
        }:
            raise ValueError("case_id must be unique (case insensitive) and safe as a directory name.")
        seen.add(case_id.casefold())
        resolved = {"case_id": case_id}
        fields = ("image", "truth") if infer_liver else ("prediction", "truth")
        if infer_liver and "prediction" in case:
            raise ValueError("Inference manifests must omit prediction; use image and truth.")
        for field in fields:
            value = case.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Case {case_id} requires a nonempty {field} path.")
            resolved[field] = (path.parent / value).resolve()
        cases.append(resolved)
    return doc, cases, pred_ids, truth_ids, hashlib.sha256(raw).hexdigest()


def summarize(rows):
    counts = {status: sum(row["status"] == status for row in rows)
              for status in ("ok", "one_empty", "both_empty", "error")}
    summary = {"total": len(rows), "evaluated": len(rows) - counts["error"], "counts": counts,
               "aggregation": "macro per case; null excluded per metric; population standard deviation",
               "metrics": {}}
    for metric in METRICS:
        samples = [(row["case_id"], row["metrics"][metric]) for row in rows
                   if row["metrics"] is not None and row["metrics"][metric] is not None]
        values = np.array([value for _, value in samples], dtype=float)
        worst = (min if metric in {"dice", "iou"} else max)(samples, key=lambda pair: pair[1]) if samples else None
        summary["metrics"][metric] = {
            "count": len(samples), "mean": float(values.mean()) if samples else None,
            "std": float(values.std()) if samples else None,
            "min": float(values.min()) if samples else None, "max": float(values.max()) if samples else None,
            "worst_case_id": worst[0] if worst else None,
        }
    summary["total_seconds"] = sum(row["total_seconds"] for row in rows)
    return summary


def _save(output, report):
    report["summary"] = summarize(report["cases"])
    # Replaced atomically after each case, so an interrupted run retains progress.
    temp = output / "report.json.tmp"
    write_json(temp, report)
    temp.replace(output / "report.json")
    fields = ["case_id", "status", "prediction", "truth", *METRICS,
              "prediction_volume_mm3", "truth_volume_mm3", "inference_seconds", "evaluation_seconds",
              "total_seconds", "error"]
    temp = output / "cases.csv.tmp"
    with temp.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in report["cases"]:
            flat = {field: row.get(field) for field in fields}
            flat.update({k: v for k, v in (row["metrics"] or {}).items() if k in fields})
            writer.writerow(flat)
    temp.replace(output / "cases.csv")


def run_batch(manifest, output_dir, *, infer_liver=False, model_cache="models/totalsegmentator",
              device="cpu", fast=True):
    output = Path(output_dir).resolve()
    if output.exists():
        raise FileExistsError(f"Output already exists; choose a new batch directory: {output}")
    doc, cases, pred_ids, truth_ids, manifest_hash = load_manifest(manifest, infer_liver=infer_liver)
    if device not in {"cpu", "gpu", "mps"}:
        raise ValueError("Device must be cpu, gpu or mps.")
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / "manifest.json", doc)
    report = {
        "schema_version": "1.0", "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "running", "planned_cases": len(cases),
        "mode": "liver-ai-and-evaluate" if infer_liver else "evaluate-existing",
        "manifest": {"path": str(Path(manifest).resolve()), "sha256": manifest_hash},
        "dataset": doc.get("dataset", {}), "prediction_labels": pred_ids, "truth_labels": truth_ids,
        "git": git_revision(), "dependencies": {p: version(p) for p in ("med3d-imaging", "numpy", "scipy", "nibabel")},
        "interpretation": "Descriptive results for listed cases; not evidence of independent held-out accuracy.",
        "cases": [],
    }
    _save(output, report)
    for case in cases:
        started = perf_counter()
        row = {"case_id": case["case_id"], "status": "error", "metrics": None, "error": None,
               "truth": str(case["truth"]), "prediction": str(case.get("prediction", "")),
               "inference_seconds": None, "evaluation_seconds": None, "input_sha256": {}}
        try:
            # Hash before inference to fail promptly on missing inputs and preserve provenance.
            for field in ("image", "truth") if infer_liver else ("prediction", "truth"):
                row["input_sha256"][field] = sha256_file(case[field])
            if infer_liver:
                row["image"] = str(case["image"])
                inference_dir = output / "predictions" / case["case_id"]
                inference_start = perf_counter()
                try:
                    run_segmentation(case["image"], inference_dir, modality="CT", method="liver-ai",
                                     model_cache=model_cache, device=device, fast=fast)
                finally:
                    row["inference_seconds"] = perf_counter() - inference_start
                prediction_path = inference_dir / "mask.nii.gz"
                row["prediction"] = str(prediction_path)
                row["input_sha256"]["prediction"] = sha256_file(prediction_path)
                row["inference_report"] = str(inference_dir / "run.json")
            else:
                prediction_path = case["prediction"]
            eval_start = perf_counter()
            try:
                result = evaluate(read_image(prediction_path, kind="label"), read_image(case["truth"], kind="label"),
                                  prediction_labels=pred_ids, truth_labels=truth_ids)
            finally:
                row["evaluation_seconds"] = perf_counter() - eval_start
            row.update(status=result["status"], metrics=result)
        except Exception as exc:
            row["error"] = f"{type(exc).__name__}: {exc}"
        row["total_seconds"] = perf_counter() - started
        report["cases"].append(row)
        _save(output, report)
    report["status"] = "completed_with_errors" if report["summary"]["counts"]["error"] else "completed"
    _save(output, report)
    return report
