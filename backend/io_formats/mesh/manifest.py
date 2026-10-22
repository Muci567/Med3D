"""The manifest uses filenames relative to its own directory."""

import json
from pathlib import Path

import trimesh

from backend.algorithms.quality.mesh_check import check_mesh_quality


def generate_mesh_manifest(mesh, source_mask_path, output_stl_path, quality_report,
                           *, label_id=1, lod_paths=None):
    paths = lod_paths or {"high": Path(output_stl_path)}
    lods = {}
    for level, path in paths.items():
        # Stats refer to the bytes actually available to a viewer, not a
        # pre-export mesh which may differ after decimation/STL rounding.
        restored = trimesh.load_mesh(Path(path), process=True)
        quality = check_mesh_quality(restored)
        if not quality["passed"]:
            raise ValueError(f"Exported {level} LOD failed quality check: {quality['issues']}")
        lods[level] = {
            "file": Path(path).name, "n_vertices": len(restored.vertices),
            "n_faces": len(restored.faces), "volume_mm3": float(restored.volume),
            "bounds_ras_mm": restored.bounds.tolist(), "quality_check": quality,
        }
    return {
        "version": "1.1", "geometry_type": "surface_mesh",
        "coordinate_system": "RAS", "unit": "mm",
        "source_mask": str(source_mask_path), "label_id": int(label_id),
        "output_file": Path(output_stl_path).name,
        "default_lod": "mid" if "mid" in lods else "high", "lods": lods,
        "n_vertices": int(len(mesh.vertices)), "n_faces": int(len(mesh.faces)),
        "volume_mm3": float(mesh.volume) if mesh.is_watertight else None,
        "area_mm2": float(mesh.area), "bbox_mm": mesh.extents.tolist(),
        "bounds_ras_mm": mesh.bounds.tolist(), "quality_check": quality_report,
    }


def save_manifest(manifest_data, output_json_path):
    path = Path(output_json_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest_data, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
