"""Auditable approximate comparison of two surface meshes."""
import numpy as np
from scipy.spatial import cKDTree


def compare_meshes(reference, candidate, *, max_samples=5000):
    if not isinstance(max_samples, int) or max_samples < 1:
        raise ValueError("max_samples must be a positive integer")
    a, b = np.asarray(reference.vertices, float), np.asarray(candidate.vertices, float)
    if a.ndim != 2 or b.ndim != 2 or a.shape[1:] != (3,) or b.shape[1:] != (3,):
        raise ValueError("meshes must contain finite Nx3 vertices")
    if not np.isfinite(a).all() or not np.isfinite(b).all() or not len(a) or not len(b):
        raise ValueError("meshes must contain finite non-empty vertices")
    def sample(points):
        return points[np.linspace(0, len(points) - 1, min(max_samples, len(points)), dtype=int)]
    ab = cKDTree(b).query(sample(a))[0]; ba = cKDTree(a).query(sample(b))[0]
    distances = np.concatenate((ab, ba))
    signed = np.asarray([1.0] * len(ab) + [-1.0] * len(ba))
    return {"status": "approximate", "method": "symmetric_sampled_vertex_nearest_neighbor",
            "unit": "mm", "directional": {"reference_to_candidate": {"mean": float(ab.mean()), "max": float(ab.max())},
            "candidate_to_reference": {"mean": float(ba.mean()), "max": float(ba.max())}},
            "hausdorff_approx_mm": float(distances.max()), "mean_distance_mm": float(distances.mean()),
            "rms_distance_mm": float(np.sqrt(np.mean(distances ** 2))),
            "signed_deviation_mm": (signed * distances).tolist(),
            "sample_count": int(len(distances)), "sample_limit": max_samples,
            "limitation": "不是连续表面距离或严格 Hausdorff 距离"}


def deviation_colors(distances, *, tolerance_mm=0.0):
    values = np.asarray(distances, dtype=float)
    if values.ndim != 1 or not np.isfinite(values).all() or tolerance_mm < 0:
        raise ValueError("distances must be finite 1-D values and tolerance must be nonnegative")
    scale = max(float(np.max(np.abs(values))), tolerance_mm, 1e-12)
    colors = []
    for value in values:
        x = float(value) / scale
        if abs(value) <= tolerance_mm: colors.append([1.0, 1.0, 1.0])
        elif x < 0: colors.append([1.0 + x, 1.0 + x, 1.0])
        else: colors.append([1.0, 1.0 - x, 1.0 - x])
    return np.asarray(colors).tolist()