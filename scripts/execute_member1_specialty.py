"""Prepare only the selected study assets, then recheck GPU and run the study.

Keep an execution record even when asset preparation fails before inference.
Use a private server workspace; this command does not deploy the application.
"""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import traceback

from backend.pipeline import write_json
from scripts.prepare_member1_specialty import prepare
from scripts.run_member1_specialty import run


def execute(workspace, output, gpu, *, tracks=("head-glands", "cartilage"), download_workers=4):
    workspace, output = Path(workspace).resolve(), Path(output).resolve()
    if not output.is_relative_to(workspace / "results"):
        raise ValueError("Keep study outputs inside the server workspace results directory.")
    if not tracks or len(set(tracks)) != len(tracks) or not set(tracks) <= {"head-glands", "cartilage", "liver-tumour"}:
        raise ValueError("Choose unique supported tracks.")
    if type(gpu) is not int or gpu < 0 or type(download_workers) is not int or not 1 <= download_workers <= 16:
        raise ValueError("Choose a nonnegative GPU index and 1..16 download workers.")
    record = output.with_name(output.name + "-execution.json")
    if output.exists() or record.exists():
        raise FileExistsError("Choose a new study name; existing results and execution records are immutable.")
    record.parent.mkdir(parents=True, exist_ok=True)
    assets = ["model-298"]
    if set(tracks) & {"head-glands", "cartilage"}:
        assets.append("han-data")
    assets.extend(name for track, name in (("head-glands", "model-775"), ("cartilage", "model-776"),
                                           ("liver-tumour", "model-8")) if track in tracks)
    if "liver-tumour" in tracks:
        assets.append("liver-data")
    job = {"status": "preparing", "started_at_utc": datetime.now(timezone.utc).isoformat(),
           "tracks": list(tracks), "assets": assets, "output": str(output), "gpu_index_requested": gpu,
           "gpu_recheck": "run_member1_specialty checks availability and binds GPU UUID immediately before inference"}
    write_json(record, job)
    try:
        prepare(workspace, assets=assets, download_workers=download_workers, asset_workers=3)
        job["status"] = "checking_gpu_and_running"
        write_json(record, job)
        result = run(workspace, output, gpu, tracks=tracks)
        job["status"] = result["status"]
        return job
    except Exception as exc:
        job.update(status="failed", error=f"{type(exc).__name__}: {exc}", traceback=traceback.format_exc())
        raise
    finally:
        job["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        write_json(record, job)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--gpu", type=int, required=True)
    parser.add_argument("--tracks", choices=["head-glands", "cartilage", "liver-tumour"], nargs="+",
                        default=["head-glands", "cartilage"])
    parser.add_argument("--download-workers", type=int, default=4)
    args = parser.parse_args()
    result = execute(args.workspace, args.output, args.gpu, tracks=args.tracks, download_workers=args.download_workers)
    raise SystemExit(0 if result["status"] == "completed" else 2)
