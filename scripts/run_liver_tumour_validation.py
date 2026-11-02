"""Evaluate the fixed, previously downloaded liver cohort; no dataset download.

Use one inference process per patient to release model memory between cases.
The same command works on a server or, with --device cpu, existing local cases.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys

from backend.cohort import run_cohort
from backend.model_adapters import sha256_file
from backend.pipeline import git_revision, write_json
from scripts.fetch_liver_validation import SOURCES


def run(data_root, output, *, model_cache, device="cpu", threads=2):
    data_root, output = Path(data_root).resolve(), Path(output).resolve()
    model_cache = Path(model_cache).resolve()
    if output.exists():
        raise FileExistsError(f"Output already exists: {output}")
    if device not in {"cpu", "gpu", "mps"} or type(threads) is not int or not 1 <= threads <= 8:
        raise ValueError("Use an explicit supported device and 1..8 CPU threads.")
    pinned = json.loads(SOURCES.read_text(encoding="utf-8"))
    members = {member["name"]: member for member in pinned["members"]}
    cases = []
    for number in (0, 45):
        paths = {name: data_root / f"Task03_Liver/{folder}/liver_{number}.nii.gz"
                 for name, folder in (("image", "imagesTr"), ("truth", "labelsTr"))}
        for path in paths.values():
            name = path.relative_to(data_root).as_posix()
            if sha256_file(path) != members[name]["sha256"]:
                raise ValueError("Input differs from the pinned public case: " + name)
        cases.append({"case_id": f"liver_{number}", "patient_id": f"msd_liver_{number}",
                      "image": str(paths["image"]), "truth": {"liver_tumor": str(paths["truth"])},
                      "prediction": str(output / f"predictions/liver_{number}/mask.nii.gz")})
    output.mkdir(parents=True, exist_ok=False)
    job = {"status": "running", "started_at_utc": datetime.now(timezone.utc).isoformat(),
           "device": device, "threads": threads, "git": git_revision(), "runs": [],
           "runner_sha256": sha256_file(__file__), "dataset_downloaded": False,
           "data_root": str(data_root), "model_cache": str(model_cache),
           "boundary": "Two preselected human-labelled cases; pretrained training-patient overlap unknown."}
    write_json(output / "job.json", job)
    environment = dict(os.environ, OMP_NUM_THREADS=str(threads), MKL_NUM_THREADS=str(threads),
                       ITK_GLOBAL_DEFAULT_NUMBER_OF_THREADS=str(threads), nnUNet_compile="false",
                       PYTHONUNBUFFERED="1")
    root = Path(__file__).resolve().parents[1]
    try:
        for case in cases:
            log = output / f"{case['case_id']}.log"
            command = [sys.executable, "-m", "backend", "specialty-segment", case["image"],
                       "--output", str(Path(case["prediction"]).parent), "--task", "liver_vessels",
                       "--targets", "liver_tumor", "--model-cache", str(model_cache), "--device", device]
            record = {"case_id": case["case_id"], "log": str(log)}
            try:
                with log.open("xb") as stream:
                    result = subprocess.run(command, cwd=root, env=environment, stdout=stream,
                                            stderr=subprocess.STDOUT, timeout=1800)
                record.update(status="success" if result.returncode == 0 else "failed", exit_code=result.returncode)
            except subprocess.TimeoutExpired:
                record.update(status="failed", error="Own inference process exceeded the 1800-second hard timeout.")
            job["runs"].append(record)
            write_json(output / "job.json", job)
        manifest = {"schema_version": "2.0", "dataset": {
            "name": "MSD Task03 Liver preselected smoke2", "source": "http://medicaldecathlon.com/",
            "mirror": pinned["archive_url"], "mirror_revision": pinned["mirror_revision"],
            "license": "CC-BY-SA-4.0", "annotation_origin": "human", "training_overlap": "unknown",
            "selection": "Previously fixed cases 0 and 45, not selected by tumour scores.",
            "model_training": "Dataset008_HepaticVessel; cross-dataset patient exclusion not independently verified"},
            "targets": [{"name": "liver_tumor", "prediction_labels": [64], "truth_labels": [2],
                         "anatomical_definition": "Liver tumour only: reference 2, exclude normal liver label 1"}],
            "cases": cases}
        write_json(output / "manifest.json", manifest)
        report = run_cohort(output / "manifest.json", output / "evaluation")
        job.update(status="completed" if report["status"] == "completed" and all(
            row["status"] == "success" for row in job["runs"]) else "completed_with_errors",
                   summary=report["summary_by_target"])
    except Exception as exc:
        job.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        raise
    finally:
        job["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        write_json(output / "job.json", job)
    return job


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model-cache", type=Path, required=True)
    parser.add_argument("--device", choices=["cpu", "gpu", "mps"], default="cpu")
    parser.add_argument("--threads", type=int, default=2)
    args = parser.parse_args()
    result = run(args.data_root, args.output, model_cache=args.model_cache, device=args.device, threads=args.threads)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["status"] == "completed" else 2)
