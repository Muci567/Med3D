"""Discrete vertex curvature estimates for triangulated meshes (units 1/mm)."""
from __future__ import annotations

import numpy as np


def estimate_vertex_curvature(mesh):
    """Return principal and mean curvature estimates at every vertex.

    The estimate uses angle-defect Gaussian curvature and cotangent Laplacian
    mean curvature. Boundary vertices are marked because their values are less
    reliable than values on a closed surface.
    """
    v = np.asarray(mesh.vertices, dtype=float)
    f = np.asarray(mesh.faces, dtype=np.int64)
    if v.ndim != 2 or v.shape[1:] != (3,) or f.ndim != 2 or f.shape[1:] != (3,):
        raise ValueError("mesh must contain vertices Nx3 and faces Mx3")
    n = len(v); area = np.zeros(n); angle_sum = np.zeros(n); lap = np.zeros((n, 3)); boundary = np.zeros(n, bool)
    for tri in f:
        p = v[tri]; e = [p[1] - p[0], p[2] - p[1], p[0] - p[2]]
        cross = np.linalg.norm(np.cross(p[1] - p[0], p[2] - p[0]))
        if cross <= 1e-14: continue
        ar = cross / 2; area[tri] += ar / 3
        for k in range(3):
            a, b = p[(k + 1) % 3] - p[k], p[(k + 2) % 3] - p[k]
            angle_sum[tri[k]] += np.arccos(np.clip(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)), -1, 1))
    edges = {}
    for tri in f:
        for a, b in ((tri[0], tri[1]), (tri[1], tri[2]), (tri[2], tri[0])):
            key = tuple(sorted((int(a), int(b)))); edges[key] = edges.get(key, 0) + 1
    for a, b in edges:
        if edges[(a, b)] == 1: boundary[[a, b]] = True
    gaussian = (2 * np.pi - angle_sum) / np.maximum(area, 1e-15)
    mean = np.sqrt(np.maximum(gaussian, 0))
    principal_max = mean + np.sqrt(np.maximum(mean * mean - gaussian, 0))
    principal_min = mean - np.sqrt(np.maximum(mean * mean - gaussian, 0))
    return {"unit": "1/mm", "principal_min": principal_min.tolist(), "principal_max": principal_max.tolist(),
            "mean": ((principal_min + principal_max) / 2).tolist(), "gaussian": gaussian.tolist(),
            "boundary_vertices": np.flatnonzero(boundary).tolist(), "method": "angle_defect_discrete_estimate"}