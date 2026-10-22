"""Basic surface checks, with unimplemented checks reported explicitly."""

import numpy as np


def check_mesh_quality(mesh):
    issues = []
    details = {"has_self_intersection": None, "is_manifold": None}
    result = {"passed": False, "scope": "basic_surface",
              "unchecked": ["self_intersection", "vertex_manifold"],
              "issues": issues, "details": details}
    if len(mesh.vertices) == 0 or len(mesh.faces) == 0:
        issues.append("Mesh is empty.")
        return result
    if (not np.isfinite(mesh.vertices).all()
            or np.any(mesh.faces < 0) or np.any(mesh.faces >= len(mesh.vertices))):
        issues.append("Mesh has nonfinite vertices or invalid face indices.")
        return result

    details["is_watertight"] = bool(mesh.is_watertight)
    edge_counts = np.bincount(mesh.edges_unique_inverse)
    details["is_edge_manifold"] = bool(np.all(edge_counts == 2))
    if not details["is_watertight"]:
        issues.append("Mesh is not watertight.")
    if not details["is_edge_manifold"]:
        details["is_manifold"] = False
        issues.append("Each edge must have exactly two incident faces.")
    # Edge incidence alone cannot certify vertex manifoldness. Trimesh also
    # has no is_self_intersecting API; do not invent a successful check.
    details["is_winding_consistent"] = bool(mesh.is_winding_consistent)
    if not details["is_winding_consistent"]:
        issues.append("Face winding is inconsistent.")
    details["volume_mm3"] = float(mesh.volume) if mesh.is_watertight else None
    if details["volume_mm3"] is not None and details["volume_mm3"] <= 0:
        issues.append("Mesh volume must be positive.")
    details["degenerate_faces"] = int(np.count_nonzero(mesh.area_faces < 1e-8))
    if details["degenerate_faces"]:
        issues.append("Mesh contains degenerate faces.")
    details["bbox_extents_mm"] = mesh.extents.tolist()
    result["passed"] = not issues
    return result
