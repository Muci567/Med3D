"""Each reduced mesh is derived independently from full-resolution High."""
from pathlib import Path
from hashlib import sha256

from backend.algorithms.quality.mesh_check import check_mesh_quality
from backend.io_formats.mesh.mesh_io import export_stl


def build_lod_meshes(mesh, *, mid_faces=300000, low_faces=100000):
    for value in (mid_faces, low_faces):
        if isinstance(value, bool) or not isinstance(value, int) or value < 4:
            raise ValueError("LOD face limits must be integers of at least 4.")
    if not 0 < low_faces <= mid_faces:
        raise ValueError("Require 0 < low_faces <= mid_faces")
    return {
        "high": mesh.copy(),
        "mid": mesh.simplify_quadric_decimation(face_count=mid_faces)
        if len(mesh.faces) > mid_faces else mesh.copy(),
        "low": mesh.simplify_quadric_decimation(face_count=low_faces)
        if len(mesh.faces) > low_faces else mesh.copy(),
    }


def generate_lods(mesh, base_output_path: Path, *, mid_faces=300000, low_faces=100000):
    """Compatibility helper. Use run_reconstruction for atomic delivery."""
    meshes = build_lod_meshes(mesh, mid_faces=mid_faces, low_faces=low_faces)
    checked = {}
    for name, candidate in meshes.items():
        candidate.fix_normals(multibody=False)
        key = (candidate.vertices.shape, candidate.faces.shape,
               sha256(candidate.vertices.tobytes() + candidate.faces.tobytes()).digest())
        if key not in checked:
            checked[key] = check_mesh_quality(candidate)
        quality = checked[key]
        if not quality["passed"]:
            raise ValueError(f"{name} 质检失败: {quality['issues']}")
    base = Path(base_output_path)
    base.parent.mkdir(parents=True, exist_ok=True)
    paths = {name: base.with_name(f"{base.stem}_{name}.stl") for name in meshes}
    for name, candidate in meshes.items():
        export_stl(candidate, paths[name])
    return paths
