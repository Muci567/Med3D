"""Seed-assisted, centre-preferring paths inside one native-grid label.

This is not automatic vessel detection or a subvoxel medial-axis algorithm.
26-neighbour edges require their complete voxel supercover to be foreground,
so diagonal contacts cannot bridge distinct lumina. No resampling or smoothing.
"""
import heapq
from itertools import product

import numpy as np
from scipy import ndimage


def _seed(volume, point, label_id):
    continuous = volume.world_to_index(point)
    if np.any(continuous < -.5) or np.any(continuous >= np.asarray(volume.data.shape) - .5):
        raise ValueError("Centerline seed is outside the image grid (RAS mm required).")
    index = tuple(np.floor(continuous + .5).astype(int).tolist())
    if volume.data[index] != label_id:
        raise ValueError("Centerline seed must lie inside the selected label; no silent snapping.")
    return index


def _geometry(volume, indices, clearance):
    points = np.asarray(indices, dtype=int)
    world = points @ volume.affine[:3, :3].T + volume.affine[:3, 3]
    length = float(np.linalg.norm(np.diff(world, axis=0), axis=1).sum())
    return {"indices_xyz": points.tolist(), "points_ras_mm": world.tolist(), "length_mm": length,
            "wall_distance_mm": [float(clearance(tuple(index))) for index in points]}


def _branch_graph(volume, paths, start, ends, clearance):
    adjacent = {}
    for path in paths:
        for a, b in zip(path, path[1:]):
            adjacent.setdefault(a, set()).add(b)
            adjacent.setdefault(b, set()).add(a)
    keys = sorted(point for point, neighbours in adjacent.items()
                  if len(neighbours) != 2 or point == start or point in ends)
    identifiers = {point: index for index, point in enumerate(keys)}
    nodes = [{"id": identifiers[point], "index_xyz": list(point),
              "point_ras_mm": volume.index_to_world(point).tolist(), "degree": len(adjacent[point]),
              "role": "start" if point == start else "end" if point in ends else "junction"}
             for point in keys]
    seen, edges = set(), []
    for point in keys:
        for neighbour in sorted(adjacent[point]):
            if frozenset((point, neighbour)) in seen:
                continue
            route, previous, cursor = [point, neighbour], point, neighbour
            seen.add(frozenset((point, neighbour)))
            while cursor not in identifiers:
                following = next(item for item in adjacent[cursor] if item != previous)
                seen.add(frozenset((cursor, following)))
                route.append(following)
                previous, cursor = cursor, following
            edges.append({"source": identifiers[point], "target": identifiers[cursor],
                          **_geometry(volume, route, clearance)})
    return {"nodes": nodes, "edges": edges,
            "total_length_mm": float(sum(edge["length_mm"] for edge in edges))}


def extract_centerline(labels, *, label_id, start_ras_mm, ends_ras_mm,
                       center_weight=2., max_nodes=200000):
    """Trace a positive-cost shortest-path tree to 1..32 user-picked endpoints.

    Point positions are voxel centres; endpoint quantisation is recorded. The
    EDT is a distance to background voxel centres, not a clinical lumen radius.
    One endpoint traces a path; multiple endpoints provide a seed-defined tree,
    without claiming to discover unselected branches or anatomical identities.
    """
    if labels.kind != "label" or type(label_id) is not int or not 1 <= label_id <= 255:
        raise ValueError("Centerline requires a label volume and label_id 1..255.")
    if (isinstance(center_weight, bool) or not isinstance(center_weight, (float, int))
            or not np.isfinite(center_weight) or not 0 <= center_weight <= 4):
        raise ValueError("center_weight must be finite and in 0..4.")
    if type(max_nodes) is not int or not 1 <= max_nodes <= 2000000:
        raise ValueError("max_nodes must be an integer in 1..2000000.")
    if not isinstance(ends_ras_mm, (list, tuple)) or not 1 <= len(ends_ras_mm) <= 32:
        raise ValueError("Choose 1..32 end seeds in RAS mm.")
    binary = labels.data == label_id
    count = int(np.count_nonzero(binary))
    if not count:
        raise ValueError("Selected centerline label is empty.")
    if count > max_nodes:
        raise ValueError("Selected label exceeds max_nodes; select a reviewed ROI or raise the explicit limit.")
    start = _seed(labels, start_ras_mm, label_id)
    ends = [_seed(labels, point, label_id) for point in ends_ras_mm]
    if start in ends or len(set(ends)) != len(ends):
        raise ValueError("Start and end seeds must map to distinct voxels.")
    # Pad even labels touching the source boundary. This changes only the EDT
    # boundary condition; original masks and coordinates remain unchanged.
    coordinates = np.argwhere(binary)
    lower, upper = coordinates.min(axis=0), coordinates.max(axis=0) + 1
    crop = binary[tuple(slice(int(lo), int(hi)) for lo, hi in zip(lower, upper))]
    if crop.size > 32000000:
        raise ValueError("Centerline bounding box exceeds 32 million voxels; select a reviewed ROI.")
    field = ndimage.distance_transform_edt(np.pad(crop, 1), sampling=labels.spacing)[1:-1, 1:-1, 1:-1]

    def clearance(point):
        return field[tuple(point[axis] - lower[axis] for axis in range(3))]

    reference = float(field.max())
    offsets = []
    for delta in product((-1, 0, 1), repeat=3):
        if delta == (0, 0, 0):
            continue
        cover = [p for p in product(*[(0, d) if d else (0,) for d in delta])
                 if p != (0, 0, 0)]
        offsets.append((delta, cover, float(np.linalg.norm(np.asarray(delta) * labels.spacing))))
    distances, previous, queue = {start: 0.}, {}, [(0., start)]
    remaining = set(ends)
    while queue and remaining:
        distance, point = heapq.heappop(queue)
        if distance != distances[point]:
            continue
        remaining.discard(point)
        for delta, cover, length in offsets:
            neighbour = tuple(point[axis] + delta[axis] for axis in range(3))
            if any(neighbour[axis] < 0 or neighbour[axis] >= binary.shape[axis] for axis in range(3)):
                continue
            if not all(binary[tuple(point[axis] + step[axis] for axis in range(3))] for step in cover):
                continue
            radius = .5 * (clearance(point) + clearance(neighbour))
            cost = length * (reference / radius) ** center_weight
            candidate = distance + cost
            if candidate < distances.get(neighbour, float("inf")):
                distances[neighbour] = candidate
                previous[neighbour] = point
                heapq.heappush(queue, (candidate, neighbour))
    if remaining:
        raise ValueError("No foreground-supported path to every end seed; review gaps or diagonal-only contacts.")
    routes = []
    for end in ends:
        route = [end]
        while route[-1] != start:
            route.append(previous[route[-1]])
        routes.append(list(reversed(route)))
    return {
        "schema_version": "1.0", "method": "seeded_clearance_dijkstra", "label_id": label_id,
        "coordinate_system": "RAS", "length_unit": "mm", "axis_order": "xyz",
        "parameters": {"center_weight": center_weight, "max_nodes": max_nodes,
                       "connectivity": 26, "diagonal_policy": "foreground_supercover",
                       "start_ras_mm": np.asarray(start_ras_mm, float).tolist(),
                       "ends_ras_mm": np.asarray(ends_ras_mm, float).tolist()},
        "quantized_seeds": {"start_index_xyz": list(start), "end_indices_xyz": [list(end) for end in ends]},
        "paths": [{"id": index, **_geometry(labels, route, clearance)} for index, route in enumerate(routes)],
        "graph": _branch_graph(labels, routes, start, set(ends), clearance),
        "quality": {"all_points_inside_selected_label": True, "all_edges_foreground_supported": True,
                    "all_requested_ends_reached": True, "selected_voxels": count},
        "limitations": ["Seed-assisted voxel-centre path; not an automatic subvoxel medial axis.",
                        "Only selected paths/branches; unselected anatomy is not certified.",
                        "EDT distance is to background voxel centres, not measured lumen radius or diameter.",
                        "No anatomical naming, stenosis grading or clinical accuracy validation."],
    }
