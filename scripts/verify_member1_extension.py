"""Verify real AI files, aortic seeded path and polygon/preflight handoffs.

This reuses recorded predictions. It does not call the model or assign accuracy
scores without human reference annotations. Images/full results stay on server.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

from backend.ai_catalog import AI_TARGETS, target_catalog
from backend.algorithms.volume import assert_same_grid
from backend.centerline import run_centerline
from backend.io_formats.images import read_image
from backend.mask_edit import run_mask_edit, validate_mask_edit
from backend.model_adapters import sha256_file
from backend.pipeline import git_revision, volume_digest, write_json
from scripts.verify_registered_ai import make_preview


def path_preview(mask, centerline, label_id, destination):
    binary = mask.data == label_id
    points = np.argwhere(binary)
    lo, hi = points.min(axis=0), points.max(axis=0) + 1
    width, height = 850, 650
    canvas = Image.new("RGB", (width, height), "#101827")
    draw = ImageDraw.Draw(canvas)
    draw.text((20, 16), "Aorta label projection + seeded path (RAS mm)", fill="white")
    projection = binary[lo[0]:hi[0], :, lo[2]:hi[2]].any(axis=1).T[::-1]
    rgb = np.zeros((*projection.shape, 3), dtype=np.uint8)
    rgb[:] = [22, 32, 46]
    rgb[projection] = [175, 65, 65]
    visual = Image.fromarray(rgb)
    scale = min((width - 100) / (visual.width * mask.spacing[0]), (height - 125) / (visual.height * mask.spacing[2]))
    w, h = max(1, round(visual.width * mask.spacing[0] * scale)), max(1, round(visual.height * mask.spacing[2] * scale))
    visual = visual.resize((w, h), Image.Resampling.NEAREST)
    x0, y0 = (width - w) // 2, 55
    canvas.paste(visual, (x0, y0))
    for path in centerline["paths"]:
        uv = [(x0 + (point[0] - lo[0] + .5) / projection.shape[1] * w,
               y0 + (hi[2] - .5 - point[2]) / projection.shape[0] * h) for point in path["indices_xyz"]]
        draw.line(uv, fill="#ffda67", width=3)
        for x, y in (uv[0], uv[-1]):
            draw.ellipse((x-5, y-5, x+5, y+5), fill="#73e4df")
    draw.text((20, height-49), f"Path length: {centerline['graph']['total_length_mm']:.2f} mm; user-defined endpoints", fill="white")
    draw.text((20, height-27), "Functional demonstration; no clinical centreline accuracy claim", fill="#c0cad9")
    canvas.save(destination)


def verify(image_path, run_dir, output):
    image_path, run_dir, output = Path(image_path), Path(run_dir), Path(output)
    if output.exists():
        raise FileExistsError("Extension verification output must be new.")
    report = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    if report.get("status") != "success" or report.get("method") != "organs-ai" or not report.get("model"):
        raise ValueError("Expected a successful recorded real AI run.")
    mask = read_image(run_dir / "mask.nii.gz", kind="label")
    image = read_image(image_path, modality="CT")
    assert_same_grid(mask, image)
    if volume_digest(image) != report["source_volume_sha256"] or volume_digest(mask) != report["mask_volume_sha256"]:
        raise ValueError("Image or mask differs from the recorded run.")
    hashes = {path.name: sha256_file(path) for path in run_dir.iterdir() if path.is_file()}
    for name, expected in report["file_sha256"].items():
        if hashes[name] != expected:
            raise ValueError(f"Changed inference output: {name}")
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / "target-catalog.json", target_catalog())
    dictionary = json.loads((run_dir / "label.json").read_text(encoding="utf-8"))
    selected = {"liver", "kidney_left", "lung_lower_lobe_left", "aorta", "iliopsoas_left",
                "rib_left_12", "urinary_bladder", "pancreas", "femur_right"}
    make_preview(image, mask, dictionary, [item for item in report["targets"] if item["name"] in selected],
                 output / "selected-native-previews.png")
    label_id = AI_TARGETS["aorta"]["label_id"]
    components, count = ndimage.label(mask.data == label_id)
    sizes = np.bincount(components.ravel())
    if count == 0:
        raise ValueError("No aorta label; cannot fabricate a real-image path.")
    component_id = int(np.argmax(sizes[1:]) + 1)
    binary = components == component_id
    indices = np.argwhere(binary)
    low, high = int(indices[:, 2].min()), int(indices[:, 2].max())
    if high - low < 3:
        raise ValueError("Insufficient aorta Z coverage for this demonstration.")
    distance = ndimage.distance_transform_edt(np.pad(binary, 1), sampling=mask.spacing)[1:-1, 1:-1, 1:-1]
    seeds = []
    for z in (low + 1, high - 1):
        x, y = np.unravel_index(np.argmax(distance[:, :, z]), binary.shape[:2])
        seeds.append(mask.index_to_world([x, y, z]).tolist())
    path_report = run_centerline(run_dir / "mask.nii.gz", output / "aorta-path", label_id=label_id,
                                 start_ras_mm=seeds[0], ends_ras_mm=[seeds[1]])
    path = json.loads((output / "aorta-path/centerline.json").read_text(encoding="utf-8"))
    path_preview(mask, path, label_id, output / "aorta-path-preview.png")
    kidney_id = AI_TARGETS["kidney_left"]["label_id"]
    kidney = mask.data == kidney_id
    z = int(np.argmax(kidney.sum(axis=(0, 1))))
    x, y = np.unravel_index(np.argmax(ndimage.distance_transform_edt(kidney[:, :, z])), kidney.shape[:2])
    vertices = [mask.index_to_world([x+dx, y+dy, z]).tolist() for dx, dy in ((-.4,-.4),(.4,-.4),(.4,.4),(-.4,.4))]
    operation = {"op": "polygon", "mode": "erase", "label_id": kidney_id, "slice_axis": 2,
                 "vertices_ras_mm": vertices, "overwrite": False}
    validated = validate_mask_edit(run_dir, [operation])
    edited = run_mask_edit(run_dir, output / "polygon-edit", operations=[operation])
    restored = run_mask_edit(output / "polygon-edit", output / "polygon-restored", restore_run_dir=run_dir)
    other_labels = mask.data != kidney_id
    saved = read_image(output / "polygon-edit/mask.nii.gz", kind="label")
    assert_same_grid(mask, saved)
    if not np.array_equal(saved.data[other_labels], mask.data[other_labels]):
        raise ValueError("Polygon edit changed another tissue.")
    if restored["mask_volume_sha256"] != report["mask_volume_sha256"]:
        raise ValueError("Restored mask differs from original.")
    # Deliberately invalid operation after a valid one: dry-run must identify it.
    invalid = {"op": "brush", "label_id": kidney_id, "points_ras_mm": [[1e9, 0, 0]], "radius_mm": 1}
    try:
        validate_mask_edit(run_dir, [operation, invalid])
    except ValueError as exc:
        rejected_index = getattr(exc, "operation_index", None)
        if rejected_index != 1:
            raise
    else:
        raise ValueError("Invalid second operation was not rejected.")
    if hashes != {path.name: sha256_file(path) for path in run_dir.iterdir() if path.is_file()}:
        raise ValueError("Original inference files changed during verification.")
    result = {"schema_version": "1.0", "status": "functional_verified", "git": git_revision(),
              "source_file_sha256": sha256_file(image_path), "inference_git": report["git"],
              "inference_created_at_utc": report["created_at_utc"], "model": report["model"],
              "geometry": mask.metadata(), "targets": report["targets"],
              "nonempty_count": sum(item["voxel_count"] > 0 for item in report["targets"]),
              "missing_targets": report["model"]["missing_targets"],
              "centerline": {"length_mm": path_report["total_length_mm"], "label_id": label_id,
                             "seed_selection": "Max EDT on two native-Z planes in largest component, demo only.",
                             "component_count": count, "seed_component_voxels": int(sizes[component_id]),
                             "source_components_removed": False, "seeds_ras_mm": seeds, "quality": path_report["quality"]},
              "polygon": {"preflight_changed_voxels": validated["changed_voxels"],
                          "saved_changed_voxels": edited["changed_voxels"], "other_labels_unchanged": True,
                          "restored_digest_identical": True, "invalid_operation_index": rejected_index},
              "source_files_unchanged": True,
              "accuracy": {"new_tissues": "Not evaluated; no independent human annotation supplied.",
                           "liver_previous_10case_mean_dice": .945317987, "target": .95, "target_met": False},
              "limitations": ["One public regression CT; labels may be absent or truncated by scan coverage.",
                              "No new patient count inferred from multiple labels.",
                              "No independent tumour, nerve, cartilage, bile-duct or ureter model.",
                              "New centerline/polygon/preflight are algorithm/CLI handoffs; web UI integration remains member 3."]}
    write_json(output / "verification.json", result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("run", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = verify(args.image, args.run, args.output)
    print(json.dumps({"status": result["status"], "nonempty_count": result["nonempty_count"],
                      "centerline": result["centerline"], "polygon": result["polygon"]}, indent=2))
