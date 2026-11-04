"""Plane/mesh section measurements in RAS/mm."""
import numpy as np


def section_measure(mesh, origin, normal, *, tolerance=1e-7):
    origin = np.asarray(origin, float); normal = np.asarray(normal, float)
    if origin.shape != (3,) or normal.shape != (3,) or not np.isfinite(np.r_[origin, normal]).all():
        raise ValueError("origin and normal must be finite 3D coordinates")
    norm = np.linalg.norm(normal)
    if norm == 0: raise ValueError("section normal cannot be zero")
    normal /= norm; points = []
    for tri in np.asarray(mesh.vertices)[np.asarray(mesh.faces)]:
        d = (tri - origin) @ normal
        for i, j in ((0, 1), (1, 2), (2, 0)):
            if d[i] * d[j] <= tolerance ** 2 and abs(d[i] - d[j]) > tolerance:
                t = d[i] / (d[i] - d[j]); points.append(tri[i] + t * (tri[j] - tri[i]))
            elif abs(d[i]) <= tolerance: points.append(tri[i])
    if not points: return {"area_mm2": 0.0, "diameter_mm": 0.0, "points_ras_mm": [], "unit": "mm"}
    points = np.unique(np.round(points, 10), axis=0)
    # A planar polygon area is obtained from its convex hull in a local basis.
    u = np.cross(normal, [1., 0., 0.])
    if np.linalg.norm(u) < .5: u = np.cross(normal, [0., 1., 0.])
    u /= np.linalg.norm(u); w = np.cross(normal, u); xy = np.c_[points @ u, points @ w]
    from scipy.spatial import ConvexHull
    area = float(ConvexHull(xy).volume) if len(points) >= 3 else 0.0
    diameter = float(np.max(np.linalg.norm(points[:, None] - points[None, :], axis=2)))
    return {"area_mm2": area, "diameter_mm": diameter, "points_ras_mm": points.tolist(), "unit": "mm", "method": "triangle_plane_intersection_convex_hull"}