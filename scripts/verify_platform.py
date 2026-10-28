"""Verify a running platform with a real NIfTI and read back all deliverables.

Example: python -m scripts.verify_platform --image data/public_example/example_ct.nii.gz
         --method liver-ai --out outputs/platform_verified
"""
import argparse
import json
from pathlib import Path
import time

from docx import Document
import httpx
import numpy as np
import trimesh

from backend.algorithms.volume import assert_same_grid
from backend.io_formats.images import read_image
from backend.model_adapters import sha256_file


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--method", choices=["liver-ai", "threshold"], default="liver-ai")
    parser.add_argument("--lower", type=float, default=300)
    parser.add_argument("--upper", type=float, default=3000)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--timeout", type=float, default=900)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)

    with httpx.Client(base_url=args.url, timeout=120, trust_env=False) as client:
        def get_json(response):
            response.raise_for_status()
            return response.json()

        def wait(response):
            task = get_json(response)
            deadline = time.monotonic() + args.timeout
            previous = None
            while True:
                if task["status"] != previous:
                    print(task["kind"], task["task_id"], task["status"], flush=True)
                    previous = task["status"]
                if task["status"] == "SUCCESS":
                    return task
                if task["status"] == "FAILED":
                    raise RuntimeError(task["error"])
                if time.monotonic() >= deadline:
                    raise TimeoutError("Task still running; inspect /api/tasks/" + task["task_id"])
                time.sleep(1)
                task = get_json(client.get(f"/api/tasks/{task['task_id']}"))

        with args.image.open("rb") as stream:
            case = get_json(client.post("/api/cases", files={"files": (args.image.name, stream)}, data={"modality": "CT"}))
        parameters = {"method": args.method}
        if args.method == "threshold":
            parameters.update(lower=args.lower, upper=args.upper)
        segmentation = wait(client.post(f"/api/cases/{case['case_id']}/segment", json=parameters))
        reconstruction = wait(client.post(f"/api/cases/{case['case_id']}/reconstruct", json={}))
        for task in (segmentation, reconstruction):
            for name, url in task["result"]["downloads"].items():
                response = client.get(url)
                response.raise_for_status()
                (args.out / name).write_bytes(response.content)
        source = read_image(args.image, modality="CT")
        mask = read_image(args.out / "mask.nii.gz", kind="label")
        assert_same_grid(source, mask)
        target = segmentation["result"]["target"]
        count = int(np.count_nonzero(mask.data == target["label_id"]))
        assert count == target["voxel_count"]
        assert np.isclose(count * source.voxel_volume_mm3, target["volume_mm3"])
        manifest = reconstruction["result"]["manifest"]
        lods = {}
        for level, entry in manifest["lods"].items():
            mesh = trimesh.load_mesh(args.out / entry["file"], process=True)
            assert mesh.is_watertight and mesh.is_winding_consistent and mesh.volume > 0
            np.testing.assert_allclose(mesh.bounds, entry["bounds_ras_mm"])
            assert len(mesh.faces) == entry["n_faces"]
            lods[level] = {"faces": len(mesh.faces), "volume_ml": float(mesh.volume / 1000), "bounds_ras_mm": mesh.bounds.tolist()}
        report = Document(args.out / manifest["report_file"])
        assert case["case_id"] in "\n".join(p.text for p in report.paragraphs)
        preview = client.get(f"/api/cases/{case['case_id']}/preview", params={"z": segmentation["result"]["preview_z"]})
        preview.raise_for_status()
        (args.out / "preview.png").write_bytes(preview.content)
        summary = {
            "case_id": case["case_id"], "method": args.method,
            "segmentation_task_id": segmentation["task_id"], "reconstruction_task_id": reconstruction["task_id"],
            "source_sha256": sha256_file(args.image), "mask_sha256": sha256_file(args.out / "mask.nii.gz"),
            "source_grid_restored": True, "target": target, "model": segmentation["result"]["model"],
            "lods": lods, "quality_scope": manifest["quality_check"]["scope"],
            "unchecked": manifest["quality_check"]["unchecked"],
            "files": sorted(p.name for p in args.out.iterdir()),
            "validation": "HTTP functional integration; not an independent accuracy evaluation",
        }
        (args.out / "verification.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({k: summary[k] for k in ("case_id", "method", "target", "lods")}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
