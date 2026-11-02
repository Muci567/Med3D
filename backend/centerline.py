"""Immutable JSON/CSV centreline handoff to reconstruction and platform owners."""
import csv
from datetime import datetime, timezone
import io
from pathlib import Path
import tempfile

from backend.algorithms.centerline import extract_centerline
from backend.io_formats.images import read_image
from backend.model_adapters import sha256_file
from backend.pipeline import git_revision, volume_digest, write_json


def run_centerline(mask_path, output_dir, *, label_id, start_ras_mm, ends_ras_mm,
                   center_weight=2., max_nodes=200000):
    output = Path(output_dir).resolve()
    if output.exists():
        raise FileExistsError("Centerline output must be a new directory.")
    mask = read_image(mask_path, kind="label")
    result = extract_centerline(mask, label_id=label_id, start_ras_mm=start_ras_mm,
                                ends_ras_mm=ends_ras_mm, center_weight=center_weight, max_nodes=max_nodes)
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["path_id", "point_id", "R_mm", "A_mm", "S_mm", "background_center_distance_mm"])
    for path in result["paths"]:
        for index, (point, distance) in enumerate(zip(path["points_ras_mm"], path["wall_distance_mm"])):
            writer.writerow([path["id"], index, *point, distance])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".centerline-", dir=output.parent) as temporary:
        stage = Path(temporary)
        write_json(stage / "centerline.json", result)
        (stage / "points.csv").write_text(buffer.getvalue(), encoding="utf-8")
        report = {"schema_version": "1.0", "status": "success", "method": result["method"],
                  "created_at_utc": datetime.now(timezone.utc).isoformat(), "git": git_revision(),
                  "source_file_sha256": sha256_file(mask_path), "mask_volume_sha256": volume_digest(mask),
                  "geometry": mask.metadata(), "label_id": label_id, "parameters": result["parameters"],
                  "paths": len(result["paths"]), "total_length_mm": result["graph"]["total_length_mm"],
                  "quality": result["quality"], "limitations": result["limitations"],
                  "files": ["centerline.json", "points.csv", "run.json"],
                  "file_sha256": {name: sha256_file(stage / name) for name in ("centerline.json", "points.csv")}}
        write_json(stage / "run.json", report)
        output.mkdir(exist_ok=False)
        published = []
        try:
            for name in report["files"]:
                with (output / name).open("xb") as stream:
                    published.append(output / name)
                    stream.write((stage / name).read_bytes())
        except Exception:
            for path in published:
                path.unlink(missing_ok=True)
            output.rmdir()
            raise
    return report
