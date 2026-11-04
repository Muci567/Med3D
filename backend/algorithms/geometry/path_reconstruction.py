"""Ordered paths through the voxel-derived centerline graph."""
from __future__ import annotations

import heapq
import numpy as np

from backend.algorithms.geometry.centerline import extract_centerline
from backend.algorithms.volume import ImageVolume


_STRUCTURES = {"airway", "vessels", "bile_duct", "ureter"}


def _point(value, name):
    point = np.asarray(value, dtype=float)
    if point.shape != (3,) or not np.isfinite(point).all():
        raise ValueError(f"{name} must be three finite RAS/mm coordinates")
    return point


def _graph_path(result, start, target):
    adjacency = [[] for _ in result["points_ras_mm"]]
    for a, b in result["edges"]:
        distance = float(np.linalg.norm(np.asarray(result["points_ras_mm"])[a] - np.asarray(result["points_ras_mm"])[b]))
        adjacency[a].append((b, distance)); adjacency[b].append((a, distance))
    queue = [(0.0, start)]; distances = {start: 0.0}; previous = {}
    while queue:
        distance, node = heapq.heappop(queue)
        if node == target: break
        if distance != distances.get(node): continue
        for neighbor, weight in adjacency[node]:
            candidate = distance + weight
            if candidate < distances.get(neighbor, float("inf")):
                distances[neighbor] = candidate; previous[neighbor] = node
                heapq.heappush(queue, (candidate, neighbor))
    if target not in distances:
        raise ValueError("起点和终点不在同一条中心线连通分量")
    path = [target]
    while path[-1] != start: path.append(previous[path[-1]])
    return path[::-1], distances[target]


def _nearest_node(points, value, name, max_distance):
    """Map a RAS/mm seed to a nearby skeleton node, not an arbitrary node."""
    point = _point(value, name)
    distances = np.linalg.norm(points - point, axis=1)
    index = int(np.argmin(distances))
    if float(distances[index]) > max_distance:
        raise ValueError(f"{name} 不在中心线附近")
    return index


def reconstruct_path(volume: ImageVolume, *, label_id=1, structure_type="vessels",
                     seed_point_ras_mm=None, target_point_ras_mm=None, keep_components=1):
    """Extract a centerline and return a shortest ordered graph path.

    Without seeds, the longest shortest path between graph endpoints is used as
    a deterministic main-trunk approximation. It is not a clinical vessel
    centerline or lumen measurement.
    """
    if structure_type not in _STRUCTURES:
        raise ValueError(f"structure_type must be one of {sorted(_STRUCTURES)}")
    result = extract_centerline(volume, label_id=label_id, keep_components=keep_components)
    points = np.asarray(result["points_ras_mm"], dtype=float)
    endpoints = np.flatnonzero(np.asarray(result["node_degrees"]) == 1).tolist()
    if len(points) == 0: raise ValueError("中心线没有节点")
    if seed_point_ras_mm is None and target_point_ras_mm is None:
        if len(endpoints) >= 2:
            candidates = [_graph_path(result, a, b) for i, a in enumerate(endpoints) for b in endpoints[i + 1:]]
            selected_path, length = max(candidates, key=lambda item: item[1])
            path = selected_path
        else:
            path, length = [0], 0.0
    else:
        if seed_point_ras_mm is None or target_point_ras_mm is None:
            raise ValueError("seed_point_ras_mm and target_point_ras_mm must be provided together")
        # Snapping is intentionally limited to a small voxel-scale tolerance.
        # Without this check an invalid point could silently become a valid path
        # by snapping to the nearest, potentially distant, skeleton node.
        tolerance = 2.0 * float(np.max(volume.spacing))
        start = _nearest_node(points, seed_point_ras_mm, "seed_point_ras_mm", tolerance)
        target = _nearest_node(points, target_point_ras_mm, "target_point_ras_mm", tolerance)
        path, length = _graph_path(result, start, target)
    radii = np.asarray(result["radii_mm"])[path].tolist()
    ordered = points[path].tolist()
    edges = [[int(a), int(b)] for a, b in zip(path, path[1:])]
    return {"coordinate_system": "RAS", "unit": "mm", "structure_type": structure_type,
            "label_id": int(label_id), "centerline": result["points_ras_mm"],
            "ordered_path": ordered, "path_point_indices": [int(i) for i in path],
            "path_edges": edges, "length_mm": float(length), "radius_mm": radii,
            "branches": result["branches"], "endpoints": result["endpoints_ras_mm"],
            "warnings": result["warnings"] + ["路径为体素骨架图上的最短/主干近似，不是临床管腔中心线测量"],
            "source_grid": result["source_grid"]}