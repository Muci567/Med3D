# backend/io_formats/mesh/manifest.py
import json
from pathlib import Path
import trimesh
from typing import Dict, Any

def generate_mesh_manifest(
    mesh: trimesh.Trimesh, 
    source_mask_path: str, 
    output_stl_path: Path,
    quality_report: Dict[str, Any]
) -> Dict[str, Any]:
    """
    生成模型输出的清单（Manifest）。
    记录文件格式、几何类型、坐标系、单位、源版本及质量结果。
    """
    manifest = {
        "version": "1.0",
        "geometry_type": "surface_mesh",
        "coordinate_system": "RAS",
        "unit": "mm",
        "source_mask": str(source_mask_path),
        "output_file": str(output_stl_path),
        "n_vertices": int(len(mesh.vertices)),
        "n_faces": int(len(mesh.faces)),
        "volume_mm3": float(mesh.volume) if mesh.is_watertight else None,
        "bbox_mm": mesh.bounding_box.extents.tolist(),
        "quality_check": {
            "passed": quality_report.get("passed", False),
            "details": quality_report.get("details", {})
        }
    }
    return manifest

def save_manifest(manifest_data: Dict[str, Any], output_json_path: Path) -> None:
    """
    将清单保存为 JSON 文件。
    """
    with open(output_json_path, 'w', encoding='utf-8') as f:
        json.dump(manifest_data, f, indent=4, ensure_ascii=False)
    print(f"已生成清单文件: {output_json_path}")