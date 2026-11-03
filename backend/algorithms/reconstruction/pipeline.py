"""Member 1 xyz/RAS volume -> checked surface -> atomic task delivery."""
import datetime
import hashlib
import json
from pathlib import Path
import tempfile
import uuid

import numpy as np
import trimesh
from scipy.spatial import cKDTree
from skimage.measure import marching_cubes

from backend.algorithms.volume import ImageVolume
from backend.algorithms.quality.mesh_check import check_mesh_quality
from backend.algorithms.reconstruction.lod_generator import build_lod_meshes
from backend.io_formats.images import read_image
from backend.io_formats.mesh.mesh_io import export_stl
from backend.io_formats.mesh.manifest import generate_mesh_manifest, save_manifest
from backend.io_formats.reports.report_gen import generate_report


def _extract(volume, label_id):
    if volume.kind != "label" or not isinstance(label_id, (int, np.integer)) or label_id <= 0:
        raise ValueError("Require a label volume and positive integer label_id")
    foreground = volume.data == label_id
    if not foreground.any():
        raise ValueError(f"标签 {label_id} 为空，无法重建")
    vertices, faces, _, _ = marching_cubes(
        np.pad(foreground.astype(np.uint8), 1), level=0.5, allow_degenerate=False)
    # No spacing argument: the full affine already includes spacing.
    vertices = (vertices - 1) @ volume.affine[:3, :3].T + volume.affine[:3, 3]
    mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
    trimesh.repair.fix_normals(mesh, multibody=True)
    return mesh, int(foreground.sum()) * volume.voxel_volume_mm3


def _prepare(volume, label_id, smoothing_iterations):
    if not isinstance(smoothing_iterations, int) or smoothing_iterations < 0:
        raise ValueError("smoothing_iterations must be a nonnegative integer")
    raw, mask_volume = _extract(volume, label_id)
    mesh = raw.copy()
    mesh.merge_vertices()
    mesh.update_faces(mesh.nondegenerate_faces())
    mesh.update_faces(mesh.unique_faces())
    mesh.remove_unreferenced_vertices()
    # Do not silently fill large holes or discard bone components.
    trimesh.repair.fix_normals(mesh, multibody=True)
    repaired_volume = float(mesh.volume)
    if smoothing_iterations:
        trimesh.smoothing.filter_taubin(mesh, lamb=0.5, nu=0.53, iterations=smoothing_iterations)
    trimesh.repair.fix_normals(mesh, multibody=True)
    return raw, mesh, mask_volume, {
        "raw_volume_mm3": float(raw.volume), "repaired_volume_mm3": repaired_volume,
        "smoothed_volume_mm3": float(mesh.volume),
        "repair_actions": ["merge_vertices", "remove_degenerate_and_duplicate_faces",
                           "remove_unreferenced_vertices", "fix_normals_multibody"],
        "component_policy": "retain_all", "hole_filling": "not_attempted"}


def mask_to_mesh(mask_path, label_id=1, *, smoothing_iterations=0, purpose="preview"):
    volume = mask_path if isinstance(mask_path, ImageVolume) else read_image(mask_path, kind="label")
    _, mesh, _, _ = _prepare(volume, label_id, smoothing_iterations)
    quality = check_mesh_quality(mesh, purpose=purpose)
    if not quality["passed"]:
        raise ValueError(f"网格质检失败: {quality['issues']}")
    return mesh


def _error_metrics(raw, mesh, mask_volume, budget):
    # Deterministic bounded vertex samples, NOT a continuous-surface Hausdorff distance.
    a = raw.vertices[np.linspace(0, len(raw.vertices) - 1, min(5000, len(raw.vertices)), dtype=int)]
    b = mesh.vertices[np.linspace(0, len(mesh.vertices) - 1, min(5000, len(mesh.vertices)), dtype=int)]
    distances = np.concatenate((cKDTree(mesh.vertices).query(a)[0], cKDTree(raw.vertices).query(b)[0]))
    error = abs(float(mesh.volume) - mask_volume) / mask_volume
    return {"mask_volume_mm3": mask_volume, "mesh_volume_mm3": float(mesh.volume),
            "relative_volume_error": error, "volume_error_budget": budget,
            "volume_within_budget": error < budget,
            "surface_distance": {"status": "approximate", "method": "symmetric sampled vertex nearest-neighbour",
                                 "reference": "raw marching-cubes surface", "unit": "mm",
                                 "samples_per_mesh_max": 5000,
                                 "mean": float(distances.mean()), "max": float(distances.max()),
                                 "limitation": "不是连续表面距离或严格 Hausdorff 距离"}}


def run_reconstruction(mask_path, output_dir, *, label_id=1, base_name="model",
                       source_version=None, case_info=None, smoothing_iterations=0,
                       purpose="preview", volume_error_budget=0.02,
                       mid_faces=300000, low_faces=100000):
    """Publish a new directory in one rename; an existing empty directory is accepted.

    Returns absolute paths and the manifest. ValueError means input/quality rejection.
    Strict purposes also reject incomplete checks and volume-budget overruns.
    """
    if Path(base_name).name != base_name or not base_name or base_name in {".", ".."}:
        raise ValueError("base_name must be a plain file stem")
    if not np.isfinite(volume_error_budget) or volume_error_budget <= 0:
        raise ValueError("volume_error_budget must be finite and positive")
    target = Path(output_dir).resolve()
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise ValueError("输出任务目录必须不存在或为空；禁止覆盖旧成果")
    source = Path(mask_path).resolve()
    volume = read_image(source, kind="label")
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    raw, mesh, mask_volume, processing = _prepare(volume, label_id, smoothing_iterations)
    meshes = build_lod_meshes(mesh, mid_faces=mid_faces, low_faces=low_faces)
    qualities, errors = {}, {}
    for name, candidate in meshes.items():
        quality = check_mesh_quality(candidate, purpose=purpose)
        metrics = _error_metrics(raw, candidate, mask_volume, volume_error_budget)
        if not metrics["volume_within_budget"]:
            quality["warnings"].append("体积相对误差超预算")
            if purpose != "preview":
                quality["issues"].append("体积相对误差超预算")
                quality["passed"] = False
        if not quality["passed"]:
            raise ValueError(f"{name} 网格质检失败: {quality['issues']}")
        qualities[name], errors[name] = quality, metrics
    parameters = {"smoothing": "Taubin" if smoothing_iterations else "none",
                  "smoothing_iterations": smoothing_iterations, "lambda": 0.5, "nu": 0.53,
                  "mid_faces": mid_faces, "low_faces": low_faces, "purpose": purpose}
    manifest = generate_mesh_manifest(meshes["high"], str(source), f"{base_name}_high.stl", qualities["high"])
    manifest.update(version="1.1", run_id=uuid.uuid4().hex,
                    created_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    source_sha256=source_hash, source_version=source_version, label_id=int(label_id),
                    source_grid=volume.metadata(), parameters=parameters, processing=processing,
                    software={"trimesh": trimesh.__version__},
                    raw_file=f"{base_name}_raw.stl", report_file=f"{base_name}_report.docx",
                    lods={name: {"file": f"{base_name}_{name}.stl", "n_faces": len(m.faces),
                                 "n_vertices": len(m.vertices), "volume_mm3": float(m.volume),
                                 "quality_check": qualities[name], "errors": errors[name]}
                          for name, m in meshes.items()})
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".reconstruction-", dir=target.parent) as temporary:
        stage = Path(temporary) / "result"
        stage.mkdir()
        export_stl(raw, stage / manifest["raw_file"])
        for name, candidate in meshes.items():
            path = stage / manifest["lods"][name]["file"]
            export_stl(candidate, path)
            reread = trimesh.load_mesh(path, process=True)
            if (not np.allclose(reread.bounds, candidate.bounds, atol=1e-4, rtol=1e-6)
                    or not np.isclose(reread.volume, candidate.volume, rtol=1e-4, atol=1e-4)
                    or not check_mesh_quality(reread, purpose=purpose)["passed"]):
                raise ValueError(f"{name} STL 读回验证失败")
        generate_report(case_info=case_info or {}, output_path=str(stage / manifest["report_file"]),
                        measurements={"来源版本": source_version or "未知", "标签": label_id,
                                      "误差统计": json.dumps(errors, ensure_ascii=False),
                                      "处理记录": json.dumps(processing, ensure_ascii=False)},
                        volume_data={"掩膜体积": mask_volume, "重建体积": float(mesh.volume)},
                        quality_report=qualities["high"])
        save_manifest(manifest, stage / f"{base_name}_manifest.json")
        if target.exists():
            target.rmdir()  # Only an empty task directory can be replaced.
        stage.rename(target)
    return {"output_dir": str(target), "manifest": manifest,
            "manifest_path": str(target / f"{base_name}_manifest.json"),
            "lods": {name: str(target / item["file"]) for name, item in manifest["lods"].items()}}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mask", required=True)
    parser.add_argument("--out", required=True, help="新任务目录，或兼容的基础 STL 路径")
    parser.add_argument("--label", type=int, default=1)
    parser.add_argument("--purpose", choices=["preview", "print", "solid"], default="preview")
    parser.add_argument("--smoothing-iterations", type=int, default=0)
    args = parser.parse_args()
    output = Path(args.out)
    directory = output.with_suffix("") if output.suffix.lower() == ".stl" else output
    result = run_reconstruction(args.mask, directory, label_id=args.label,
                                base_name=output.stem if output.suffix == ".stl" else "model",
                                purpose=args.purpose, smoothing_iterations=args.smoothing_iterations)
    print(result["manifest_path"])