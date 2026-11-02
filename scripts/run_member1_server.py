"""Run member 1's small CT validation on an explicitly selected idle server GPU."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys

# Also support an absolute script path from outside the source directory.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True, help="Server directory containing data/models/results")
    parser.add_argument("--output", type=Path, required=True, help="New result directory on the server")
    parser.add_argument("--gpu", type=int, required=True, help="Physical GPU index selected after a fresh resource probe")
    args = parser.parse_args()
    if args.gpu < 0:
        raise ValueError("GPU index must be nonnegative.")
    query = subprocess.run(["nvidia-smi", f"--id={args.gpu}", "--query-gpu=uuid,memory.free,utilization.gpu",
                            "--format=csv,noheader,nounits"], capture_output=True, text=True, check=True)
    uuid, memory, utilization = query.stdout.strip().split(",")
    if int(memory) < 8192 or int(utilization) > 10:
        raise RuntimeError("GPU is no longer idle; re-probe both servers instead of preempting a job.")
    os.environ["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"
    # UUID avoids CUDA/NVML ordinal differences on machines with multiple GPUs.
    os.environ["CUDA_VISIBLE_DEVICES"] = uuid.strip()
    os.environ["OMP_NUM_THREADS"] = "4"
    os.environ["MKL_NUM_THREADS"] = "4"
    os.environ["ITK_GLOBAL_DEFAULT_NUMBER_OF_THREADS"] = "4"
    import torch
    from backend.ai_catalog import AI_TARGETS
    from backend.model_adapters import sha256_file
    from backend.pipeline import run_segmentation, write_json
    from scripts.verify_member1_extension import verify

    if not torch.cuda.is_available():
        raise RuntimeError("Private environment has no working CUDA runtime.")
    torch.set_num_threads(4)
    workspace = args.workspace.resolve()
    image = workspace / "data/public_example/example_ct.nii.gz"
    source = json.loads((image.parent / "source.json").read_text(encoding="utf-8"))
    if sha256_file(image) != source["sha256"]:
        raise ValueError("Server dataset differs from the pinned source.")
    cache = workspace / "models/totalsegmentator"
    for model_id in (297, 298):
        if not any((cache / "nnunet/results").glob(f"Dataset{model_id}_*/**/checkpoint_final.pth")):
            raise FileNotFoundError(f"Server model Dataset{model_id} is not ready.")
    output = args.output.resolve()
    if not output.is_relative_to(workspace / "results"):
        raise ValueError("Keep full outputs inside this server workspace's results directory.")
    output.mkdir(parents=True, exist_ok=False)
    root = Path(__file__).resolve().parents[1]
    files = sorted([*root.glob("backend/**/*.py"), *root.glob("scripts/*.py"), root / "pyproject.toml"])
    write_json(output / "code-snapshot.json", {"files": {path.relative_to(root).as_posix(): sha256_file(path) for path in files}})
    job = {"status": "running", "started_at_utc": datetime.now(timezone.utc).isoformat(),
           "gpu_index": args.gpu, "gpu_uuid": uuid.strip(), "gpu_name": torch.cuda.get_device_name(0),
           "torch_version": torch.__version__, "cuda_version": torch.version.cuda,
           "input_sha256": source["sha256"], "code_snapshot_sha256": sha256_file(output / "code-snapshot.json"),
           "data_location": str(image), "model_cache": str(cache), "output": str(output)}
    write_json(output / "job.json", job)
    try:
        run_segmentation(image, output / "ai", modality="CT", method="organs-ai", ai_targets=list(AI_TARGETS),
                         model_cache=cache, device="gpu")
        result = verify(image, output / "ai", output / "verification")
        job.update(status="success", nonempty_targets=result["nonempty_count"],
                   centerline_length_mm=result["centerline"]["length_mm"],
                   accuracy="Functional verification only; no independent new-tissue annotation.")
    except Exception as exc:
        job.update(status="failed", error=str(exc))
        raise
    finally:
        job["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        write_json(output / "job.json", job)
    print(json.dumps(job, indent=2))


if __name__ == "__main__":
    main()
