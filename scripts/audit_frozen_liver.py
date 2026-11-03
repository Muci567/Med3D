"""Additional frozen audit; never converts failed development gates into a pass."""
import argparse
import gc
import json
from pathlib import Path
import traceback

from backend.algorithms.metrics import evaluate
from backend.experiment_log import ExperimentLog
from backend.io_formats.images import read_image
from backend.model_adapters import sha256_file
from backend.pipeline import write_json
from scripts.fetch_liver_adaptation import fetch
from scripts.finetune_liver import confirmation_acceptance
from scripts.predict_tuned_liver import predict


def run(workspace, output, plan_path):
    workspace, output = Path(workspace).resolve(), Path(output).resolve()
    registered = Path(plan_path).read_bytes()
    plan = json.loads(registered)
    root = Path(__file__).resolve().parents[1]
    if plan["experiment_id"] != "OPT-LIVER-014" or plan["patients"] != [35, 73]:
        raise ValueError("Use the preregistered fixed audit.")
    parent = workspace / "results" / plan["parent_study"]
    if sha256_file(parent / "result.json") != plan["parent_result_sha256"]:
        raise ValueError("Frozen parent result changed.")
    for name in ("baseline", "selected"):
        if sha256_file(parent / plan[name]["checkpoint"]) != plan[name]["checkpoint_sha256"]:
            raise ValueError("Frozen checkpoint changed.")
    verified_path = fetch(workspace, sources_path=root / plan["sources"],
                          preparation_name="opt-liver-014-preparation-v1", verified_name="confirmation-source-verified.json")
    verified = json.loads(verified_path.read_text())
    members = {m["name"]: m for m in verified["members"]}
    ledger = ExperimentLog.create(output, {**plan, "verified_sources_sha256": sha256_file(verified_path)}, source_root=root)
    (output / "registered-plan.json").write_bytes(registered)
    try:
        data = workspace / "data/msd_liver/Task03_Liver"
        for patient in plan["patients"]:
            for folder in ("imagesTr", "labelsTr"):
                name = f"Task03_Liver/{folder}/liver_{patient}.nii.gz"
                if sha256_file(workspace / "data/msd_liver" / name) != members[name]["sha256"]:
                    raise ValueError("Audit data changed before inference.")
        attempts = []
        for stage in ("baseline", "selected"):
            for patient in plan["patients"]:
                destination = output / stage / f"liver_{patient}"
                try:
                    predict(workspace, parent, data / "imagesTr" / f"liver_{patient}.nii.gz", destination,
                            recorded_selection=plan[stage])
                    attempt = {"stage": stage, "patient": patient, "status": "ok", "directory": str(destination)}
                except Exception as exc:
                    attempt = {"stage": stage, "patient": patient, "status": "failed", "error": str(exc)}
                attempts.append(attempt)
                ledger.event("inference_attempt", **attempt)
                import torch
                gc.collect()
                torch.cuda.empty_cache()
        rows = []
        # Both models and both patients are frozen and attempted before references
        # are opened for scoring. No tuning or checkpoint selection follows.
        for attempt in attempts:
            patient, stage = attempt["patient"], attempt["stage"]
            row = dict(attempt)
            if row["status"] == "ok":
                path = Path(row["directory"]) / "mask.nii.gz"
                truth_path = data / "labelsTr" / f"liver_{patient}.nii.gz"
                row.update(metrics=evaluate(read_image(path, kind="label"), read_image(truth_path, kind="label"),
                    prediction_labels=[1], truth_labels=[2]), prediction_sha256=sha256_file(path),
                    image_sha256=members[f"Task03_Liver/imagesTr/liver_{patient}.nii.gz"]["sha256"], truth_sha256=sha256_file(truth_path))
            rows.append(row)
        before = [r.get("metrics", {}).get("dice") for r in rows if r["stage"] == "baseline"]
        after = [r.get("metrics", {}).get("dice") for r in rows if r["stage"] == "selected"]
        result = {"experiment_id": plan["experiment_id"], "status": "completed", "patients": rows,
            "baseline_scores": before, "selected_scores": after,
            "error_count": sum(r["status"] != "ok" for r in rows),
            "extra_audit_criterion_met": confirmation_acceptance(before, after),
            "course_demonstration_criterion_met": False,
            "original_development_0_65_gate_met": False,
            "interpretation": "Additional small frozen audit; original failed development gate remains failed.",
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
    args = parser.parse_args()
    run(args.workspace, args.output, args.plan)
