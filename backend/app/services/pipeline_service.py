"""Platform orchestration delegates algorithms to their existing owners."""
from pathlib import Path

import numpy as np

from backend.pipeline import run_segmentation
from backend.mask_edit import run_mask_edit
from backend.io_formats.images import read_image


def segment_case(source, output_dir, request, *, modality, model_cache):
    report = run_segmentation(
        source, output_dir, modality=modality, model_cache=str(model_cache), **request,
    )
    return mask_result(report, output_dir)


def mask_result(report, output_dir):
    mask = read_image(Path(output_dir) / "mask.nii.gz", kind="label")
    counts = np.count_nonzero(mask.data == report["target"]["label_id"], axis=(0, 1))
    candidates = np.flatnonzero(counts == counts.max())
    return {
        "method": report["method"], "target": report["target"],
        "original_method": report.get("original_method", report["method"]),
        "geometry": report["result"], "model": report["model"],
        "targets": report.get("targets", [report["target"]]),
        "run_id": report["run_id"], "lineage": report.get("lineage", {}),
        "manually_edited": report.get("manually_edited", False),
        **{key: report[key] for key in ("research_only", "manual_review_required", "label_scope", "inference_provenance") if key in report},
        "changed_voxels": report.get("changed_voxels", 0),
        "source_volume_sha256": report["source_volume_sha256"],
        "mask_volume_sha256": report["mask_volume_sha256"],
        "quality": report.get("quality", {}),
        "preview_z_by_label": {
            str(target["label_id"]): int(np.argmax(np.count_nonzero(mask.data == target["label_id"], axis=(0, 1))))
            for target in report.get("targets", [report["target"]]) if target["voxel_count"]
        },
        "files": report["files"],
        "preview_z": int(candidates[len(candidates) // 2]),
    }


def edit_case(parent_dir, output_dir, request, *, restore_dir=None):
    report = run_mask_edit(parent_dir, output_dir, operations=request.get("operations"),
                           restore_run_dir=restore_dir)
    return mask_result(report, output_dir)


def reconstruct_case(mask_path, output_dir, request, *, label_id, case_info, source_volume_mm3):
    from backend.algorithms.reconstruction.pipeline import run_reconstruction

    manifest = run_reconstruction(
        mask_path, Path(output_dir) / "model.stl", label_id=label_id,
        case_info=case_info, source_volume_mm3=source_volume_mm3, **request,
    )
    return {
        "manifest": manifest,
        "files": [entry["file"] for entry in manifest["lods"].values()]
        + [manifest["report_file"], manifest["raw_file"], "model_manifest.json"],
    }


def build_3d_model(mask_path, output_dir, *, label_id=1, source_version=None,
                   return_result=False, purpose="preview"):
    from backend.algorithms.reconstruction.pipeline import run_reconstruction
    result = run_reconstruction(mask_path, output_dir, label_id=label_id,
                                source_version=source_version, purpose=purpose)
    return result if return_result else result["lods"]["mid"]


def analyze_case(mask_dir, output_dir, kind, parameters, *, case_id, source_result, case_info=None):
    import json
    mask_dir, output_dir = Path(mask_dir), Path(output_dir)
    source_id = parameters["source_task_id"]
    research = {k: source_result[k] for k in ("research_only", "manual_review_required", "label_scope", "inference_provenance") if k in source_result}
    if kind == "centerline":
        from backend.algorithms.geometry.centerline import extract_centerline, save_centerline
        result = extract_centerline(read_image(mask_dir / "mask.nii.gz", kind="label"),
                                    label_id=parameters["label_id"], keep_components=parameters.get("keep_components"))
        result.update(case_id=case_id, source_task_id=source_id, source_version=source_id,
                      source_mask_volume_sha256=source_result.get("mask_volume_sha256"),
                      case_info=case_info or {}, **research)
        output_dir.mkdir(parents=True, exist_ok=False)
        save_centerline(result, output_dir / "centerline.json")
        return {"analysis": result, "files": ["centerline.json"], **research}
    from backend.algorithms.reconstruction.multi_tissue import reconstruct_tissues
    manifest = reconstruct_tissues(mask_dir / "mask.nii.gz", output_dir,
                                  label_ids=parameters.get("label_ids"), source_version=source_id,
                                  case_info={**(case_info or {}), "anon_code": case_id, "source_task_id": source_id, **research})
    manifest.update(case_id=case_id, source_task_id=source_id, case_info=case_info or {},
                    source_mask_volume_sha256=source_result.get("mask_volume_sha256"), **research)
    for tissue in manifest["tissues"]:
        target = next(t for t in source_result.get("targets", [source_result["target"]]) if t["label_id"] == tissue["label_id"])
        tissue["name"] = target.get("display_name", target["name"])
    (output_dir / "tissues.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    files = [p.relative_to(output_dir).as_posix() for p in output_dir.rglob("*") if p.is_file()]
    return {"manifest": manifest, "files": files, **research}


def edit_model_case(model_dir, output_dir, parameters, *, parent, task_id):
    from copy import deepcopy
    import json
    import trimesh
    from backend.algorithms.reconstruction.mesh_edit import edit_mesh
    from backend.algorithms.reconstruction.pipeline import MeshQualityError, report_trace
    from backend.algorithms.quality.mesh_check import check_mesh_quality
    from backend.io_formats.mesh.manifest import generate_mesh_manifest, save_manifest
    from backend.io_formats.mesh.mesh_io import export_stl
    from backend.io_formats.reports.report_gen import generate_report
    from backend.model_adapters import sha256_file

    original = parent["result"]["manifest"]
    source_file = original["lods"][original["default_lod"]]["file"]
    mesh = trimesh.load_mesh(Path(model_dir) / source_file, process=True)
    edited = edit_mesh(mesh, **{k: v for k, v in parameters.items() if k not in {"source_task_id", "source_model_task_id"}})
    quality = check_mesh_quality(edited)
    if not quality["passed"]:
        raise MeshQualityError(f"模型编辑后质检失败，保留原模型: {quality['issues']}")
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    path = output_dir / "model_mid.stl"
    export_stl(edited, path)
    manifest = generate_mesh_manifest(edited, original["source_mask"], path, quality,
                                      label_id=original["label_id"], lod_paths={"mid": path})
    manifest.update(geometry_type="edited_surface_mesh", source_version=parent["source_task_id"],
                    source_model_task_id=parent["task_id"], source_model_sha256=sha256_file(Path(model_dir) / source_file),
                    operation=deepcopy(parameters), mask_unchanged=True,
                    case_info={**deepcopy(original.get("case_info", {})), "reconstruction_task_id": task_id},
                    processing=deepcopy(original.get("processing", {})), report_file="model_report.docx")
    manifest["processing"]["surface_edit"] = deepcopy(parameters)
    manifest["quality_check"] = manifest["lods"]["mid"]["quality_check"]
    manifest["quality_check"]["warnings"].append("仅编辑三维表面，未修改分割掩膜；不能将网格变化视为分割修正。")
    reference = original.get("source_voxel_volume_mm3")
    if reference:
        manifest["source_voxel_volume_mm3"] = reference
        manifest["relative_volume_error"] = abs(manifest["volume_mm3"] - reference) / reference
    generate_report(manifest["case_info"], str(output_dir / manifest["report_file"]),
                    volume_data={"编辑后网格体积": manifest["volume_mm3"]},
                    quality_report=manifest["quality_check"], trace_info=report_trace(manifest),
                    measurements={"表面编辑": parameters, "掩膜状态": "未修改，编辑后网格不再等同于原分割边界"})
    save_manifest(manifest, output_dir / "model_manifest.json")
    return {"manifest": manifest, "files": ["model_mid.stl", "model_manifest.json", "model_report.docx"]}
