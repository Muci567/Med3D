"""Run the preselected CT specialty study on one freshly checked idle server GPU."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import traceback

from backend.pipeline import write_json


def run(workspace, output, gpu, tracks=("head-glands", "cartilage", "liver-tumour")):
    workspace, output = Path(workspace).resolve(), Path(output).resolve()
    if not output.is_relative_to(workspace / "results"):
        raise ValueError("Keep full outputs inside this server workspace's results directory.")
    if output.exists():
        raise FileExistsError(f"Output already exists: {output}")
    if type(gpu) is not int or gpu < 0:
        raise ValueError("GPU index must be a nonnegative integer.")
    if not tracks or len(set(tracks)) != len(tracks) or not set(tracks) <= {"head-glands", "cartilage", "liver-tumour"}:
        raise ValueError("Select unique supported study tracks.")
    query = subprocess.check_output(["nvidia-smi", f"--id={gpu}", "--query-gpu=uuid,memory.free,utilization.gpu",
                                     "--format=csv,noheader,nounits"], text=True)
    identifier, memory, utilization = [part.strip() for part in query.strip().split(",")]
    if int(memory) < 16000 or int(utilization) > 10:
        raise RuntimeError("Selected GPU is no longer idle; re-probe servers. No other job will be stopped.")
    os.environ.update(CUDA_VISIBLE_DEVICES=identifier, CUDA_DEVICE_ORDER="PCI_BUS_ID", OMP_NUM_THREADS="4",
                      MKL_NUM_THREADS="4", ITK_GLOBAL_DEFAULT_NUMBER_OF_THREADS="4", nnUNet_compile="false")
    import torch
    from backend.algorithms.volume import assert_same_grid
    from backend.cohort import run_cohort
    from backend.io_formats.images import read_image
    from backend.model_adapters import sha256_file
    from backend.specialty import SPECIALTY_TARGETS, run_specialty
    from scripts.fetch_han_validation import ANNOTATIONS

    if not torch.cuda.is_available():
        raise RuntimeError("Private Python has no working CUDA runtime.")
    torch.set_num_threads(4)
    required = {298} | {model for track, model in (("head-glands", 775), ("cartilage", 776), ("liver-tumour", 8)) if track in tracks}
    for model in required:
        if not list((workspace / "models/totalsegmentator/nnunet/results").glob(f"Dataset{model:03d}_*/**/checkpoint_final.pth")):
            raise ValueError(f"Prepare Dataset{model:03d} before launching the selected tracks.")
    han = workspace / "data/han-seg"
    if set(tracks) & {"head-glands", "cartilage"}:
        source = json.loads((han / "source.json").read_text())
        if source["selected_cases"] != [1, 2]:
            raise ValueError("Study cases were fixed to patient indices 1 and 2 before inference.")
        for member in source["members"]:
            if sha256_file(han / member["name"]) != member["sha256"]:
                raise ValueError("HaN-Seg input checksum mismatch: " + member["name"])
    liver = workspace / "data/msd_liver"
    if "liver-tumour" in tracks:
        liver_source = json.loads((liver / "source.json").read_text())
        for member in liver_source["members"]:
            if sha256_file(liver / member["name"]) != member["sha256"]:
                raise ValueError("MSD input checksum mismatch: " + member["name"])
    output.mkdir(parents=True, exist_ok=False)
    root = Path(__file__).resolve().parents[1]
    files = sorted([*root.glob("backend/**/*.py"), *root.glob("scripts/*.py"), root / "pyproject.toml"])
    write_json(output / "code-snapshot.json", {"files": {p.relative_to(root).as_posix(): sha256_file(p) for p in files}})
    job = {"status": "running", "started_at_utc": datetime.now(timezone.utc).isoformat(),
           "hostname": os.uname().nodename, "gpu_index": gpu, "gpu_uuid": identifier,
           "gpu_name": torch.cuda.get_device_name(0), "torch_version": torch.__version__, "cuda_version": torch.version.cuda,
           "datasets_on_server": [str(han), str(liver)], "model_cache": str(workspace / "models/totalsegmentator"),
           "code_snapshot_sha256": sha256_file(output / "code-snapshot.json"), "runs": [], "tracks": list(tracks),
           "boundary": "Human-reference descriptive validation; pretrained patient overlap unknown. "
                       "Cartilage has no matched human annotation in this cohort."}
    write_json(output / "job.json", job)
    cache = workspace / "models/totalsegmentator"

    def infer(image, destination, task, targets):
        record = {"image": str(image), "output": str(destination), "task": task}
        try:
            result = run_specialty(image, destination, task=task, targets=targets, model_cache=cache, device="gpu")
            record.update(status="success", targets=result["targets"], empty_result=result["empty_result"])
        except Exception as exc:
            record.update(status="failed", error=f"{type(exc).__name__}: {exc}", traceback=traceback.format_exc())
            print(record["traceback"], flush=True)
        job["runs"].append(record)
        write_json(output / "job.json", job)

    try:
        han_cases = []
        for number in ((1, 2) if set(tracks) & {"head-glands", "cartilage"} else ()):
            stem = f"case_{number:02d}"
            image = next(han.glob(f"HaN-Seg/*/{stem}/{stem}_IMG_CT.nrrd"))
            truth = {name: str(image.parent / f"{stem}_OAR_{annotation}.seg.nrrd") for name, annotation in ANNOTATIONS.items()}
            volume = read_image(image, modality="CT")
            for path in truth.values():
                assert_same_grid(volume, read_image(path, kind="label"))
            prediction = output / "predictions" / stem / "head-glands"
            if "head-glands" in tracks:
                infer(image, prediction, "head_glands_cavities", list(ANNOTATIONS))
            if "cartilage" in tracks:
                infer(image, output / "predictions" / stem / "cartilage", "headneck_bones_vessels",
                      ["thyroid_cartilage", "cricoid_cartilage"])
            han_cases.append({"case_id": stem, "patient_id": f"han_{number:02d}", "image": str(image),
                              "prediction": str(prediction / "mask.nii.gz"), "truth": truth})
        targets = [{"name": name, "prediction_labels": [SPECIALTY_TARGETS[name]["label_id"]], "truth_labels": [1],
                    "anatomical_definition": "HaN-Seg " + annotation + " matched to upstream " + name}
                   for name, annotation in ANNOTATIONS.items()]
        han_manifest = {"schema_version": "2.0", "dataset": {
            "name": "HaN-Seg v1.0, patients 01 and 02", "source": "https://doi.org/10.5281/zenodo.7442914",
            "license": "CC-BY-NC-ND-4.0", "annotation_origin": "human", "training_overlap": "unknown",
            "citation": "Podobnik et al., Medical Physics 2023, doi:10.1002/mp.16197",
            "selection": "First two patient indices fixed before inference; not score-selected.",
            "source_manifest_sha256": sha256_file(han / "source.json") if "head-glands" in tracks else None}, "targets": targets, "cases": han_cases}
        job["evaluation_status"] = {}
        if "head-glands" in tracks:
            write_json(output / "han-manifest.json", han_manifest)
            han_report = run_cohort(output / "han-manifest.json", output / "evaluation/han")
            job["evaluation_status"]["han"] = han_report["status"]
        liver_cases = []
        for number in ((0, 45) if "liver-tumour" in tracks else ()):
            stem = f"liver_{number}"
            image = liver / f"Task03_Liver/imagesTr/{stem}.nii.gz"
            prediction = output / "predictions" / stem / "tumour"
            infer(image, prediction, "liver_vessels", ["liver_vessels", "liver_tumor"])
            liver_cases.append({"case_id": stem, "patient_id": f"msd_{stem}", "image": str(image),
                                "prediction": str(prediction / "mask.nii.gz"),
                                "truth": {"liver_tumor": str(liver / f"Task03_Liver/labelsTr/{stem}.nii.gz")}})
        liver_manifest = {"schema_version": "2.0", "dataset": {
            "name": "MSD Task03 Liver, public cases 0 and 45", "source": "http://medicaldecathlon.com/",
            "license": "CC-BY-SA-4.0", "annotation_origin": "human", "training_overlap": "unknown",
            "model_training": "Dataset008_HepaticVessel; cross-dataset patient exclusion not independently verified",
            "selection": "Existing preselected smoke2 cases, reused; not newly selected on tumour scores.",
            "source_manifest_sha256": sha256_file(liver / "source.json") if "liver-tumour" in tracks else None},
            "targets": [{"name": "liver_tumor", "prediction_labels": [64], "truth_labels": [2],
                         "anatomical_definition": "MSD liver tumour label 2 ONLY; exclude normal liver label 1"}],
            "cases": liver_cases}
        if "liver-tumour" in tracks:
            write_json(output / "liver-tumour-manifest.json", liver_manifest)
            liver_report = run_cohort(output / "liver-tumour-manifest.json", output / "evaluation/liver-tumour")
            job["evaluation_status"]["liver_tumour"] = liver_report["status"]
        job["status"] = "completed" if all(r["status"] == "success" for r in job["runs"]) and all(
            value == "completed" for value in job["evaluation_status"].values()) else "completed_with_errors"
    except Exception as exc:
        job.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        raise
    finally:
        job["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        write_json(output / "job.json", job)
    return job


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--gpu", type=int, required=True)
    parser.add_argument("--tracks", choices=["head-glands", "cartilage", "liver-tumour"], nargs="+",
                        default=["head-glands", "cartilage", "liver-tumour"])
    args = parser.parse_args()
    print(json.dumps(run(args.workspace, args.output, args.gpu, args.tracks), indent=2))
