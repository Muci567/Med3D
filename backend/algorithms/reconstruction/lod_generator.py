"""Export the full surface and two independently checked decimated levels."""

from pathlib import Path

from backend.algorithms.quality.mesh_check import check_mesh_quality
from backend.io_formats.mesh.mesh_io import export_stl


def generate_lods(mesh, base_output_path, *, mid_faces=300000, low_faces=100000):
    for value in (mid_faces, low_faces):
        if isinstance(value, bool) or not isinstance(value, int) or value < 4:
            raise ValueError("LOD face limits must be integers of at least 4.")
    if low_faces > mid_faces:
        raise ValueError("low_faces must not exceed mid_faces.")
    base = Path(base_output_path)
    levels = {"high": mesh.copy()}
    for level, limit in (("mid", mid_faces), ("low", low_faces)):
        levels[level] = (mesh.simplify_quadric_decimation(face_count=limit)
                         if len(mesh.faces) > limit else mesh.copy())
    # Validate every level before exporting any of them.
    for level, surface in levels.items():
        surface.fix_normals(multibody=False)
        quality = check_mesh_quality(surface)
        if not quality["passed"]:
            raise ValueError(f"{level} LOD failed quality check: " + "; ".join(quality["issues"]))
    base.parent.mkdir(parents=True, exist_ok=True)
    paths = {}
    for level, surface in levels.items():
        path = base.with_name(f"{base.stem}_{level}.stl")
        export_stl(surface, path)
        paths[level] = path
    return paths
