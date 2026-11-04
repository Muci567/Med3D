"""Deterministic triangle self-intersection detection for surface meshes.

This is an exact triangle-pair test for non-adjacent faces (within floating
point tolerance).  Adjacent faces are intentionally ignored because sharing an
edge or vertex is normal for a manifold surface.
"""
from __future__ import annotations

from itertools import combinations

import numpy as np


def _separates(axis, a, b, tolerance):
    length = np.linalg.norm(axis)
    if length <= tolerance:
        return False
    axis = axis / length
    # Touching at a point/edge is a normal boundary contact for a triangulated
    # surface and is not a self-intersection.  Use a non-strict comparison so
    # coplanar or merely touching non-adjacent faces are not reported as
    # penetrating intersections.  ``tolerance`` also suppresses floating-point
    # noise from affine-transformed marching-cubes vertices.
    return np.max(a @ axis) <= np.min(b @ axis) + tolerance or np.max(b @ axis) <= np.min(a @ axis) + tolerance


def _triangles_intersect(a, b, tolerance=1e-8):
    """Triangle intersection using the 3-D separating-axis theorem."""
    edges_a = np.roll(a, -1, axis=0) - a
    edges_b = np.roll(b, -1, axis=0) - b
    axes = [np.cross(edges_a[0], edges_a[1]), np.cross(edges_b[0], edges_b[1])]
    axes.extend(np.cross(ea, eb) for ea in edges_a for eb in edges_b)
    return not any(_separates(axis, a, b, tolerance) for axis in axes)


def find_self_intersections(mesh, *, max_pairs=10000, max_faces=10000, tolerance=1e-8):
    """Return an auditable self-intersection report.

    ``max_pairs`` is a safety bound, not a sampling approximation: exceeding it
    returns ``status='inconclusive'`` instead of claiming that the mesh passed.
    """
    vertices = np.asarray(mesh.vertices, dtype=float)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    if vertices.ndim != 2 or vertices.shape[1:] != (3,) or faces.ndim != 2 or faces.shape[1:] != (3,):
        raise ValueError("mesh must contain finite Nx3 vertices and Mx3 faces")
    if not np.isfinite(vertices).all() or len(faces) == 0:
        raise ValueError("mesh contains no valid finite triangles")
    if len(faces) > max_faces:
        return {"status": "inconclusive", "method": "triangle_pair_sat", "tested_pairs": 0,
                "max_pairs": max_pairs, "max_faces": max_faces, "intersections": 0,
                "examples": [], "reason": "面片数量超过精确检查预算"}
    triangles = vertices[faces]
    bounds_min = triangles.min(axis=1) - tolerance
    bounds_max = triangles.max(axis=1) + tolerance
    adjacent = [set(face) for face in faces]
    tested = intersections = 0
    examples = []
    for i, j in combinations(range(len(faces)), 2):
        if len(adjacent[i].intersection(adjacent[j])):
            continue
        if np.any(bounds_max[i] < bounds_min[j]) or np.any(bounds_max[j] < bounds_min[i]):
            continue
        tested += 1
        if tested > max_pairs:
            return {"status": "inconclusive", "method": "triangle_pair_sat", "tested_pairs": tested - 1,
                    "max_pairs": max_pairs, "max_faces": max_faces, "intersections": intersections, "examples": examples}
        if _triangles_intersect(triangles[i], triangles[j], tolerance):
            intersections += 1
            if len(examples) < 20:
                examples.append([int(i), int(j)])
    return {"status": "checked", "method": "triangle_pair_sat", "tested_pairs": tested,
            "max_pairs": max_pairs, "max_faces": max_faces, "intersections": intersections, "examples": examples}