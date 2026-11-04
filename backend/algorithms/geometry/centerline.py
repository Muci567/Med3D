"""Voxel skeleton centerline extraction with explicit RAS/mm output."""
import json
from itertools import product
from pathlib import Path

import numpy as np
from scipy import ndimage
from skimage.morphology import skeletonize
try:
    from skimage.morphology import skeletonize_3d
except ImportError:
    # 新版 scikit-image 已移除 skeletonize_3d；Lee 三维算法是对应替代。
    skeletonize_3d = None

from backend.algorithms.volume import ImageVolume


def extract_centerline(volume: ImageVolume, *, label_id: int = 1,
                       keep_components: int | None = None):
    if volume.kind != "label":
        raise ValueError("Centerline extraction requires a label volume")
    if isinstance(label_id, (bool, np.bool_)) or not isinstance(label_id, (int, np.integer)) or not 1 <= int(label_id) <= 255:
        raise ValueError("label_id must be between 1 and 255")
    mask = volume.data == int(label_id)
    if not mask.any():
        raise ValueError("Selected centerline label is empty")
    structure = ndimage.generate_binary_structure(3, 3)
    components, count = ndimage.label(mask, structure)
    sizes = np.bincount(components.ravel())
    ids = sorted(range(1, count + 1), key=lambda i: sizes[i], reverse=True)
    if keep_components is not None:
        if isinstance(keep_components, (bool, np.bool_)) or not isinstance(keep_components, (int, np.integer)) or keep_components < 1:
            raise ValueError("keep_components must be positive or None")
        ids = ids[:keep_components]
    selected = np.isin(components, ids)
    # skimage's Lee method operates in 3D for a 3D boolean volume.
    padded = np.pad(selected, 1)
    thinned = skeletonize_3d(padded) if skeletonize_3d is not None else skeletonize(padded, method="lee")
    skeleton = np.asarray(thinned, dtype=bool)[1:-1, 1:-1, 1:-1]
    indices = np.argwhere(skeleton)  # xyz because ImageVolume is xyz
    if len(indices) == 0:
        raise ValueError("Skeletonization produced no centerline voxels")
    points = indices @ volume.affine[:3, :3].T + volume.affine[:3, 3]
    neighbors = ndimage.convolve(skeleton.astype(np.int16), structure.astype(np.int16), mode="constant") - skeleton
    degree = neighbors[skeleton]
    endpoints = points[degree == 1]
    branchpoints = points[degree >= 3]
    lookup = {tuple(p): i for i, p in enumerate(indices)}
    edges = []
    for i, point in enumerate(indices):
        for offset in product((-1, 0, 1), repeat=3):
            j = lookup.get(tuple(point + offset))
            if j is not None and j > i:
                edges.append([i, j])
    lengths = [float(np.linalg.norm(points[a] - points[b])) for a, b in edges]
    adjacency = [[] for _ in indices]
    for a, b in edges:
        adjacency[a].append(b)
        adjacency[b].append(a)
    # Trace each edge once into maximal paths between endpoints/junctions.
    # A remaining degree-two component is a closed loop.
    visited = set()
    branches = []

    def trace(start, neighbor):
        path = [start, neighbor]
        visited.add(tuple(sorted((start, neighbor))))
        while len(adjacency[path[-1]]) == 2 and path[-1] != start:
            candidates = [n for n in adjacency[path[-1]]
                          if tuple(sorted((path[-1], n))) not in visited]
            if not candidates:
                break
            following = candidates[0]
            visited.add(tuple(sorted((path[-1], following))))
            path.append(following)
        branches.append({"point_indices": path, "closed": path[0] == path[-1],
                         "length_mm": float(np.linalg.norm(np.diff(points[path], axis=0), axis=1).sum())})

    for i, neighbors_i in enumerate(adjacency):
        if len(neighbors_i) != 2:
            for j in neighbors_i:
                if tuple(sorted((i, j))) not in visited:
                    trace(i, j)
    for a, b in edges:
        if (a, b) not in visited:
            trace(a, b)
    distance = ndimage.distance_transform_edt(np.pad(selected, 1), sampling=volume.spacing)
    radii = distance[tuple((indices + 1).T)]
    return {
        "coordinate_system": "RAS", "unit": "mm", "label_id": int(label_id),
        "method": "skimage.skeletonize_3d" if skeletonize_3d is not None else "skimage.skeletonize(method=lee)",
        "voxel_count": int(len(indices)), "component_count": len(ids),
        "points_ras_mm": points.tolist(), "endpoints_ras_mm": endpoints.tolist(),
        "branchpoints_ras_mm": branchpoints.tolist(),
        "indices_xyz": indices.tolist(), "edges": edges, "edge_lengths_mm": lengths,
        "node_degrees": degree.tolist(), "branches": branches,
        "radii_mm": radii.tolist(), "isolated_point_indices": np.flatnonzero(degree == 0).tolist(),
        "total_graph_length_mm": sum(lengths),
        "warnings": ["体素骨架不是经过临床验证的亚体素中心线；26邻域分支节点可能成簇；各向异性会影响骨架形状"],
        "source_grid": volume.metadata(),
    }


def save_centerline(result, path: Path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def save_centerline_csv(result, path: Path):
    """Save an ordered path when available, otherwise the centerline nodes."""
    import csv
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    points = result.get("ordered_path") or result.get("points_ras_mm", [])
    radii = result.get("radius_mm") or result.get("radii_mm", [])
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream); writer.writerow(["index", "x_mm", "y_mm", "z_mm", "radius_mm"])
        for index, point in enumerate(points):
            writer.writerow([index, *point, radii[index] if index < len(radii) else ""])
    return path