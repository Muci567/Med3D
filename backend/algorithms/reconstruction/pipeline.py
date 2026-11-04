"""Reconstruct a labelmap in RAS millimetres, then publish a complete output set."""

import argparse
from datetime import datetime, timezone
from copy import deepcopy
from importlib.metadata import version
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

import numpy as np
from skimage.measure import marching_cubes
from scipy.spatial import cKDTree
import trimesh

from backend.algorithms.geometry.measure import calculate_mesh_volume_area
from backend.algorithms.quality.mesh_check import check_mesh_quality
from backend.algorithms.reconstruction.lod_generator import generate_lods
from backend.io_formats.images import read_image
from backend.io_formats.mesh.manifest import generate_mesh_manifest, save_manifest
from backend.io_formats.reports.report_gen import generate_report
from backend.pipeline import git_revision
from backend.model_adapters import sha256_file
from backend.algorithms.volume import ImageVolume
from backend.io_formats.mesh.mesh_io import export_stl


def _validate_parameters(label_id, smoothing_iterations):
    if isinstance(label_id, bool) or not isinstance(label_id, (int, np.integer)) or not 1 <= label_id <= 255:
        raise ValueError("label_id must be an integer from 1 to 255; 0 is background.")
    if (isinstance(smoothing_iterations, bool)
            or not isinstance(smoothing_iterations, (int, np.integer))
            or not 0 <= smoothing_iterations <= 100):
        raise ValueError("smoothing_iterations must be an integer from 0 to 100.")


class MeshQualityError(ValueError):
    """A surface exists, but must not enter qualified export."""


def _require_quality(mesh, purpose="preview"):
    report = check_mesh_quality(mesh, purpose=purpose)
    if not report["passed"]:
        raise MeshQualityError("Mesh quality check failed: " + "; ".join(report["issues"]))
    return report


def _extract_surface(mask_path, label_id=1, *, smoothing_iterations=0):
    """Extract one label and apply the full xyz-to-RAS affine exactly once.

    Padding closes structures touching the image boundary. This is a surface
    approximation of the selected voxels, not a repair of missing anatomy.
    """
    _validate_parameters(label_id, smoothing_iterations)
    volume = mask_path if isinstance(mask_path, ImageVolume) else read_image(mask_path, kind="label")
    if volume.kind != "label":
        raise ValueError("Reconstruction requires a label volume.")
    binary = volume.data == label_id
    if not binary.any():
        raise ValueError(f"Label {label_id} is absent from the input mask (标签为空).")

    # The shared reader supplies xyz arrays and RAS mm, including NIfTI units.
    # marching_cubes returns coordinates in the same axis order as its input.
    vertices, faces, _, _ = marching_cubes(
        np.pad(binary.astype(np.uint8), 1), level=0.5,
        gradient_direction="ascent", allow_degenerate=False,
    )
    vertices = (vertices - 1) @ volume.affine[:3, :3].T + volume.affine[:3, 3]
    if np.linalg.det(volume.affine[:3, :3]) < 0:
        faces = faces[:, ::-1]
    mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=True)
    # Inner cavity shells must retain negative signed volume. Forcing every
    # connected shell outward would incorrectly add cavities to the tissue.
    mesh.fix_normals(multibody=False)
    if smoothing_iterations:
        trimesh.smoothing.filter_taubin(
            mesh, lamb=0.5, nu=0.5, iterations=2 * smoothing_iterations,
        )
        mesh.fix_normals(multibody=False)
    source_hash = None if isinstance(mask_path, ImageVolume) else sha256_file(mask_path)
    mesh.metadata["reconstruction"] = {
        "source_mask_sha256": source_hash,
        "source_geometry": volume.metadata(),
        "label_id": int(label_id),
        "source_voxel_volume_mm3": int(binary.sum()) * volume.voxel_volume_mm3,
        "component_policy": "retain_all", "hole_filling": "not_attempted",
        "parameters": {
            "method": "marching_cubes", "level": 0.5, "padding_voxels": 1,
            "gradient_direction": "ascent",
            "smoothing": "taubin" if smoothing_iterations else "none",
            "smoothing_iterations": int(smoothing_iterations),
            "smoothing_passes": 2 * int(smoothing_iterations),
        },
    }
    return mesh


def mask_to_mesh(mask_path, label_id=1, *, smoothing_iterations=0, purpose="preview"):
    """Return a surface only after the existing export quality gate passes."""
    mesh = _extract_surface(mask_path, label_id, smoothing_iterations=smoothing_iterations)
    _require_quality(mesh, purpose)
    return mesh


def surface_preview(mask_path, label_id=1, *, smoothing_iterations=10):
    """Observation geometry; never a qualified model, measurement or export."""
    mesh = _extract_surface(mask_path, label_id, smoothing_iterations=smoothing_iterations)
    quality = check_mesh_quality(mesh)
    # Invalid geometry cannot safely be sent to the renderer, even for preview.
    if not len(mesh.faces) or not np.isfinite(mesh.vertices).all():
        raise ValueError("Surface preview contains no finite geometry.")
    return {
        "preview_only": True, "export_allowed": False,
        "coordinate_system": "RAS", "unit": "mm",
        "processing": mesh.metadata["reconstruction"],
        "quality_check": quality,
        "n_faces": len(mesh.faces),
        "positions": mesh.vertices.reshape(-1).tolist(),
        "indices": mesh.faces.reshape(-1).tolist(),
    }


def _error_metrics(raw, mesh, mask_volume, budget):
    a = raw.vertices[np.linspace(0, len(raw.vertices) - 1, min(5000, len(raw.vertices)), dtype=int)]
    b = mesh.vertices[np.linspace(0, len(mesh.vertices) - 1, min(5000, len(mesh.vertices)), dtype=int)]
    distances = np.concatenate((cKDTree(mesh.vertices).query(a)[0], cKDTree(raw.vertices).query(b)[0]))
    error = abs(float(mesh.volume) - mask_volume) / mask_volume
    return {"mask_volume_mm3": mask_volume, "mesh_volume_mm3": float(mesh.volume),
            "relative_volume_error": error, "volume_error_budget": budget,
            "volume_within_budget": error < budget,
            "surface_distance": {"status": "approximate", "method": "symmetric sampled vertex nearest-neighbour",
                                 "reference": "raw marching-cubes surface", "unit": "mm", "samples_per_mesh_max": 5000,
                                 "mean": float(distances.mean()), "max": float(distances.max()),
                                 "limitation": "不是连续表面距离或严格 Hausdorff 距离"}}


def run_reconstruction(mask_path, output_base, *, label_id=1, smoothing_iterations=0,
                       mid_faces=300000, low_faces=100000, case_info=None,
                       source_volume_mm3=None, source_version=None, purpose="preview",
                       volume_error_budget=0.02, base_name="model"):
    """One pipeline with directory delivery and the existing STL-base contract."""
    if Path(base_name).name != base_name or not base_name or base_name in {".", ".."}:
        raise ValueError("base_name must be a plain file stem")
    base = Path(output_base)
    kwargs = dict(label_id=label_id, smoothing_iterations=smoothing_iterations,
                  mid_faces=mid_faces, low_faces=low_faces, case_info=case_info,
                  source_volume_mm3=source_volume_mm3, source_version=source_version,
                  purpose=purpose, volume_error_budget=volume_error_budget)
    if base.suffix.lower() == ".stl":
        return _run_files(mask_path, base, **kwargs)
    target = base.resolve()
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise ValueError("输出任务目录必须不存在或为空；禁止覆盖旧成果")
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".reconstruction-", dir=target.parent) as tmp:
        stage = Path(tmp) / "result"
        manifest = _run_files(mask_path, stage / f"{base_name}.stl", **kwargs)
        if target.exists():
            target.rmdir()
        stage.rename(target)
    return {"output_dir": str(target), "manifest_path": str(target / f"{base_name}_manifest.json"),
            "manifest": manifest, "lods": {name: str(target / entry["file"]) for name, entry in manifest["lods"].items()}}


def _run_files(mask_path, output_base, *, label_id=1, smoothing_iterations=0,
                       mid_faces=300000, low_faces=100000, case_info=None,
                       source_volume_mm3=None, source_version=None, purpose="preview",
                       volume_error_budget=0.02):
    """Publish a complete STL/report set, without overwriting existing files."""
    _validate_parameters(label_id, smoothing_iterations)
    if not np.isfinite(volume_error_budget) or volume_error_budget <= 0:
        raise ValueError("volume_error_budget must be finite and positive")
    if source_volume_mm3 is not None and (not np.isfinite(source_volume_mm3) or source_volume_mm3 <= 0):
        raise ValueError("Source voxel volume must be finite and positive.")
    base = Path(output_base)
    if base.suffix.lower() != ".stl":
        raise ValueError("Output base must end in .stl, e.g. outputs/case/liver.stl.")
    names = [f"{base.stem}_{level}.stl" for level in ("high", "mid", "low")]
    names += [f"{base.stem}_raw.stl", f"{base.stem}_report.docx", f"{base.stem}_manifest.json"]
    for name in names:
        if (base.parent / name).exists():
            raise FileExistsError(f"Output already exists: {base.parent / name}")

    if str(mask_path) == "test":
        mesh = trimesh.creation.icosphere(subdivisions=4, radius=10)
        mesh.metadata["reconstruction"] = {"synthetic": True, "label_id": int(label_id)}
    else:
        mesh = _extract_surface(mask_path, label_id, smoothing_iterations=smoothing_iterations)
    quality = _require_quality(mesh, purpose)
    raw = mesh if str(mask_path) == "test" or not smoothing_iterations else _extract_surface(mask_path, label_id, smoothing_iterations=0)
    mask_volume = mesh.metadata["reconstruction"].get("source_voxel_volume_mm3", float(raw.volume))
    volume_mm3, area_mm2 = calculate_mesh_volume_area(mesh)
    base.parent.mkdir(parents=True, exist_ok=True)
    published = []
    # Computation/report failures leave no published STL or success manifest.
    with TemporaryDirectory(prefix=".mesh-stage-", dir=base.parent) as staging:
        stage = Path(staging)
        lods = generate_lods(mesh, stage / base.name, mid_faces=mid_faces, low_faces=low_faces)
        export_stl(raw, stage / names[-3])
        manifest = generate_mesh_manifest(
            mesh, str(mask_path), lods["high"], quality,
            label_id=label_id, lod_paths=lods, purpose=purpose,
        )
        manifest["processing"] = {
            **mesh.metadata["reconstruction"],
            "mid_faces": mid_faces, "low_faces": low_faces,
            "code": git_revision(),
            "versions": {name: version(name) for name in (
                "numpy", "scikit-image", "trimesh", "fast-simplification", "python-docx",
            )},
        }
        manifest["created_at_utc"] = datetime.now(timezone.utc).isoformat()
        manifest["source_version"] = source_version or (case_info or {}).get("source_task_id")
        manifest["source_sha256"] = mesh.metadata["reconstruction"].get("source_mask_sha256")
        manifest["raw_file"] = names[-3]
        manifest["source_voxel_volume_mm3"] = mask_volume
        manifest["processing"].update(raw_volume_mm3=float(raw.volume), smoothed_volume_mm3=float(mesh.volume),
                                       component_policy="retain_all", hole_filling="not_attempted")
        error_cache = {}
        for entry in manifest["lods"].values():
            digest = entry["sha256"]
            if digest not in error_cache:
                restored = trimesh.load_mesh(stage / entry["file"], process=True)
                error_cache[digest] = _error_metrics(raw, restored, mask_volume, volume_error_budget)
            entry["errors"] = deepcopy(error_cache[digest])
            if not entry["errors"]["volume_within_budget"]:
                entry["quality_check"]["warnings"].append("体积相对误差超预算")
                if purpose != "preview":
                    raise MeshQualityError("体积相对误差超预算")
        manifest["quality_check"] = manifest["lods"]["high"]["quality_check"]
        manifest["report_file"] = names[-2]
        if source_volume_mm3 is not None:
            manifest["source_voxel_volume_mm3"] = float(source_volume_mm3)
        report_case = {"anon_code": "SYNTHETIC" if str(mask_path) == "test" else Path(mask_path).parent.name,
                       "body_part": f"标签 {label_id}", "modality": "UNKNOWN",
                       "timestamp": manifest["created_at_utc"], **(case_info or {})}
        manifest["case_info"] = report_case
        volumes = {"重建体积": volume_mm3}
        if source_volume_mm3 is not None:
            volumes["分割体素体积"] = source_volume_mm3
        generate_report(
            case_info=report_case,
            output_path=str(stage / names[-2]),
            measurements={"表面积": f"{area_mm2:.2f} mm²", "误差统计": {k: v["errors"] for k, v in manifest["lods"].items()},
                          "源版本": manifest["source_version"]},
            volume_data=volumes,
            quality_report=quality,
            trace_info=report_trace(manifest),
        )
        save_manifest(manifest, stage / names[-1])
        try:
            # Manifest last: its presence marks a complete published run.
            for name in names:
                destination = base.parent / name
                with destination.open("xb") as output:
                    published.append(destination)
                    with (stage / name).open("rb") as source:
                        shutil.copyfileobj(source, output)
        except Exception:
            for path in published:
                path.unlink(missing_ok=True)
            raise
    return manifest


def report_trace(manifest):
    """Use the same immutable manifest for base and screenshot reports."""
    case = manifest.get("case_info", {})
    processing = manifest.get("processing", {})
    return {
        "源分割任务": case.get("source_task_id"),
        "重建任务": case.get("reconstruction_task_id"),
        "空间坐标与单位": f"{manifest['coordinate_system']} / {manifest['unit']}",
        "标签编号": manifest["label_id"],
        "源掩膜文件 SHA256": processing.get("source_mask_sha256"),
        "掩膜内容 SHA256": case.get("mask_volume_sha256"),
        "来源登记": case.get("provenance") or {"kind": "unverified"},
        "包含手动修正": case.get("manually_edited", False),
        "研究结果说明": "实验肿瘤候选，需人工确认；未通过稳定精度验证，不能作为临床诊断。" if case.get("research_only") else None,
        "研究标签范围": case.get("label_scope"),
        "研究模型溯源": case.get("research_model"),
        "重建参数": processing.get("parameters"),
        "代码版本": processing.get("code"),
        "各档模型基础检查": {key: {"passed": entry["quality_check"]["passed"],
                             "unchecked": entry["quality_check"].get("unchecked", [])}
                           for key, entry in manifest["lods"].items()},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Labelmap to STL in RAS millimetres")
    parser.add_argument("--mask", required=True, help="Labelmap path, or 'test' for an explicit synthetic sphere")
    parser.add_argument("--out", required=True, help="New output directory, or base filename such as outputs/case/liver.stl")
    parser.add_argument("--label", type=int, default=1)
    parser.add_argument("--smoothing-iterations", type=int, default=0, help="Taubin shrink/dilate pairs; 0 disables smoothing")
    parser.add_argument("--mid-faces", type=int, default=300000)
    parser.add_argument("--low-faces", type=int, default=100000)
    args = parser.parse_args(argv)
    try:
        result = run_reconstruction(
            args.mask, args.out, label_id=args.label, smoothing_iterations=args.smoothing_iterations,
            mid_faces=args.mid_faces, low_faces=args.low_faces,
        )
    except (ValueError, OSError, RuntimeError, ImportError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
