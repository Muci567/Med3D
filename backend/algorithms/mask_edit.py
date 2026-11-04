"""Pure label editing on native xyz grids; all input points/radii use RAS mm.

These functions never modify the input. A slice_axis is an array axis, not an
anatomical MPR plane. Other labels are protected unless overwrite=True.
"""
from copy import deepcopy

import numpy as np
from scipy import ndimage

from backend.algorithms.volume import ImageVolume


def _point(volume, point):
    try:
        continuous = volume.world_to_index(point)
    except (TypeError, ValueError) as exc:
        raise ValueError("Edit point must contain three finite RAS coordinates in mm.") from exc
    if np.any(continuous < -0.5) or np.any(continuous >= np.asarray(volume.data.shape) - 0.5):
        raise ValueError("Edit point is outside the image grid (expected RAS mm).")
    return continuous, np.floor(continuous + 0.5).astype(int)


def _axis(value):
    if value is not None and (type(value) is not int or value not in (0, 1, 2)):
        raise ValueError("slice_axis must be null or a native xyz axis: 0, 1, 2.")
    return value


def _stroke(volume, data, *, points_ras_mm, radius_mm, label_id, erase=False,
            slice_axis=None, overwrite=False):
    if (isinstance(radius_mm, bool) or not isinstance(radius_mm, (int, float))
            or not np.isfinite(radius_mm) or radius_mm <= 0):
        raise ValueError("Brush radius_mm must be finite and positive.")
    if not isinstance(points_ras_mm, list) or not points_ras_mm:
        raise ValueError("Brush requires a nonempty points_ras_mm list.")
    parsed = [_point(volume, point) for point in points_ras_mm]
    points = [point.copy() for point, _ in parsed]
    if slice_axis is not None:
        indices = {int(index[slice_axis]) for _, index in parsed}
        if len(indices) != 1:
            raise ValueError("A slice stroke must stay on one native slice.")
        index = indices.pop()
        for point in points:
            point[slice_axis] = index
    # A continuous polyline of capsules prevents gaps between pointer events.
    # Orthogonal ImageVolume axes let index*spacing express physical distances,
    # including oblique and reflected grids, without allocating a world grid.
    for start, end in zip(points, points[1:] or points):
        lower = np.floor(np.clip(np.minimum(start, end) - radius_mm / volume.spacing,
                                 0, np.asarray(data.shape) - 1)).astype(int)
        upper = np.ceil(np.clip(np.maximum(start, end) + radius_mm / volume.spacing,
                                0, np.asarray(data.shape) - 1)).astype(int) + 1
        if slice_axis is not None:
            lower[slice_axis], upper[slice_axis] = index, index + 1
        bounds = tuple(slice(int(lo), int(hi)) for lo, hi in zip(lower, upper))
        coordinates = np.ogrid[tuple(slice(int(lo), int(hi)) for lo, hi in zip(lower, upper))]
        delta = [(coordinate - start[axis]) * volume.spacing[axis]
                 for axis, coordinate in enumerate(coordinates)]
        direction = (end - start) * volume.spacing
        length_squared = float(direction @ direction)
        t = (np.clip(sum(delta[axis] * direction[axis] for axis in range(3)) / length_squared, 0, 1)
             if length_squared else 0)
        within = sum(((delta[axis] - t * direction[axis]) / radius_mm) ** 2
                     for axis in range(3)) <= 1 + 1e-12
        region = data[bounds]
        eligible = region == label_id if erase else np.ones(region.shape, bool) if overwrite else (
            (region == 0) | (region == label_id))
        region[within & eligible] = 0 if erase else label_id


def _fill(volume, data, *, seed_ras_mm, label_id, slice_axis=None, overwrite=False,
          max_volume_mm3=None):
    _, index = _point(volume, seed_ras_mm)
    bounds = [slice(None)] * 3
    local_index = index.tolist()
    if slice_axis is not None:
        bounds[slice_axis] = int(index[slice_axis])
        local_index.pop(slice_axis)
    region = data[tuple(bounds)]
    source_label = int(region[tuple(local_index)])
    if source_label == label_id:
        raise ValueError("Fill seed already belongs to the target label.")
    if source_label and not overwrite:
        raise ValueError("Fill would replace another label; explicit overwrite=True is required.")
    components, _ = ndimage.label(region == source_label)  # 4/6 neighbours.
    selected = components == components[tuple(local_index)]
    # A bucket click in exterior background must not silently label the body/grid.
    if source_label == 0 and any(np.take(selected, side, axis=axis).any()
                                 for axis in range(selected.ndim) for side in (0, -1)):
        raise ValueError("Fill reaches the slice/image boundary; close the contour or use a brush.")
    if max_volume_mm3 is not None and selected.sum() * volume.voxel_volume_mm3 > max_volume_mm3:
        raise ValueError("Fill exceeds max_volume_mm3; use a smaller region or a slice fill.")
    region[selected] = label_id


def _polygon(volume, data, *, vertices_ras_mm, label_id, slice_axis, mode="add", overwrite=False):
    if slice_axis is None:
        raise ValueError("Polygon requires a native slice_axis 0/1/2.")
    if not isinstance(mode, str) or mode not in {"add", "erase"}:
        raise ValueError("Polygon mode must be add or erase.")
    if mode == "erase" and overwrite:
        raise ValueError("Polygon erase only removes the target label.")
    if not isinstance(vertices_ras_mm, list) or not 3 <= len(vertices_ras_mm) <= 512:
        raise ValueError("Polygon requires 3..512 RAS-mm vertices.")
    parsed = [_point(volume, point) for point in vertices_ras_mm]
    slices = {int(index[slice_axis]) for _, index in parsed}
    # Do not flatten a slanted 3-D contour onto an unrelated native slice.
    if len(slices) != 1 or np.ptp([point[slice_axis] for point, _ in parsed]) > 1e-5:
        raise ValueError("Polygon vertices must lie on one native slice plane.")
    axes = [axis for axis in range(3) if axis != slice_axis]
    vertices = np.array([point[axes] for point, _ in parsed])
    # NIfTI stores affine entries as float32. Coordinates picked before a
    # save/read round trip can therefore miss exact voxel centres by ~1e-7.
    # Snap only this numerical neighbourhood, preserving subvoxel contours.
    rounded = np.rint(vertices)
    vertices = np.where(np.abs(vertices - rounded) <= 1e-5, rounded, vertices)
    if np.allclose(vertices[0], vertices[-1], atol=1e-8, rtol=0):
        vertices = vertices[:-1]
    if len(vertices) < 3 or len(np.unique(vertices, axis=0)) != len(vertices):
        raise ValueError("Polygon requires distinct vertices.")

    def cross(a, b):
        return float(a[0] * b[1] - a[1] * b[0])

    for i, current in enumerate(vertices):
        previous, following = vertices[i - 1], vertices[(i + 1) % len(vertices)]
        if abs(cross(previous - current, following - current)) < 1e-8 and np.dot(previous - current, following - current) > 0:
            raise ValueError("Adjacent polygon edges overlap.")

    edges = list(zip(vertices, np.roll(vertices, -1, axis=0)))
    area = abs(sum(cross(a, b) for a, b in edges)) / 2
    if area < 1e-8:
        raise ValueError("Polygon area must be nonzero and contour must not self-intersect.")
    for i, (a, b) in enumerate(edges):
        for j in range(i + 1, len(edges)):
            if j == i + 1 or (i == 0 and j == len(edges) - 1):
                continue
            c, d = edges[j]
            if np.any(np.maximum(np.minimum(a, b), np.minimum(c, d)) >
                      np.minimum(np.maximum(a, b), np.maximum(c, d)) + 1e-8):
                continue
            orientations = [cross(b - a, c - a), cross(b - a, d - a),
                            cross(d - c, a - c), cross(d - c, b - c)]
            if orientations[0] * orientations[1] <= 1e-12 and orientations[2] * orientations[3] <= 1e-12:
                raise ValueError("Polygon contour must not self-intersect.")
    lower = np.maximum(0, np.ceil(vertices.min(axis=0) - 1e-8).astype(int))
    upper = np.minimum(np.array(data.shape)[axes] - 1, np.floor(vertices.max(axis=0) + 1e-8).astype(int))
    x, y = np.ogrid[lower[0]:upper[0] + 1, lower[1]:upper[1] + 1]
    inside = np.zeros((max(0, upper[0] - lower[0] + 1), max(0, upper[1] - lower[1] + 1)), bool)
    boundary = np.zeros_like(inside)
    for a, b in edges:
        collinear = np.abs((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])) <= 1e-8
        boundary |= (collinear & (x >= min(a[0], b[0]) - 1e-8) & (x <= max(a[0], b[0]) + 1e-8)
                     & (y >= min(a[1], b[1]) - 1e-8) & (y <= max(a[1], b[1]) + 1e-8))
        if abs(b[1] - a[1]) > 1e-12:
            inside ^= ((a[1] > y) != (b[1] > y)) & (x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0])
    bounds = [slice(None)] * 3
    bounds[slice_axis] = slices.pop()
    for axis, lo, hi in zip(axes, lower, upper):
        bounds[axis] = slice(int(lo), int(hi) + 1)
    region = data[tuple(bounds)]
    eligible = region == label_id if mode == "erase" else np.ones(region.shape, bool) if overwrite else (
        (region == 0) | (region == label_id))
    region[(inside | boundary) & eligible] = 0 if mode == "erase" else label_id


def apply_mask_edits(labels, operations):
    """Apply brush/erase/fill/polygon operations and return a new ImageVolume.

    Empty masks are valid saved edits (and reported by diagnostics); callers must
    block reconstruction for absent labels. Undo/redo and current-version pointers
    belong to the platform. Unknown parameters are errors, never silently ignored.
    """
    if labels.kind != "label":
        raise ValueError("Mask editing requires a label volume.")
    if not isinstance(operations, list) or not operations:
        raise ValueError("operations must be a nonempty list.")
    data = labels.data.astype(np.uint8, copy=True)
    history = list(deepcopy(labels.history))
    for operation in operations:
        if not isinstance(operation, dict):
            raise ValueError("Each edit operation must be an object.")
        parameters = deepcopy(operation)
        name = parameters.pop("op", None)
        if not isinstance(name, str):
            raise ValueError("Edit op must be brush, erase, fill or polygon.")
        common = {"label_id", "slice_axis", "overwrite", "max_volume_mm3"}
        special = {"fill": {"seed_ras_mm"}, "polygon": {"vertices_ras_mm", "mode"},
                   "components": {"keep_components", "min_volume_mm3"}}
        allowed = common | special.get(name, {"points_ras_mm", "radius_mm"})
        if name not in {"brush", "erase", "fill", "polygon", "components"} or parameters.keys() - allowed:
            raise ValueError("Unknown edit operation or parameters.")
        label_id = parameters.get("label_id")
        if type(label_id) is not int or not 1 <= label_id <= 255:
            raise ValueError("Edit label_id must be an integer 1..255.")
        _axis(parameters.get("slice_axis"))
        if type(parameters.get("overwrite", False)) is not bool:
            raise ValueError("overwrite must be a boolean.")
        if name == "erase" and parameters.get("overwrite", False):
            raise ValueError("Erase only removes the target label; overwrite is not supported.")
        maximum = parameters.pop("max_volume_mm3", None)
        if maximum is not None and (isinstance(maximum, bool) or not isinstance(maximum, (int, float))
                                    or not np.isfinite(maximum) or maximum <= 0):
            raise ValueError("max_volume_mm3 must be finite and positive.")
        before = data.copy()
        if name == "components":
            from backend.algorithms.segmentation import separate_components
            # Separate only the selected label; keep anatomical IDs and other tissues.
            current = ImageVolume(data, labels.affine, labels.modality, "label", "label")
            selected = separate_components(current, organ_type="muscles", label_ids=[label_id],
                                           keep_components=parameters.get("keep_components"),
                                           min_volume_mm3=parameters.get("min_volume_mm3", 0))
            data[(data == label_id) & (selected.data == 0)] = 0
        elif name == "polygon":
            if not {"vertices_ras_mm", "slice_axis"} <= parameters.keys():
                raise ValueError("Polygon requires vertices_ras_mm and slice_axis.")
            _polygon(labels, data, **parameters)
        elif name == "fill":
            if "seed_ras_mm" not in parameters:
                raise ValueError("Fill requires seed_ras_mm.")
            _fill(labels, data, max_volume_mm3=maximum, **parameters)
        else:
            if not {"points_ras_mm", "radius_mm"} <= parameters.keys():
                raise ValueError("Brush/erase require points_ras_mm and radius_mm.")
            _stroke(labels, data, erase=name == "erase", **parameters)
        changed = int(np.count_nonzero(data != before))
        if maximum is not None and changed * labels.voxel_volume_mm3 > maximum:
            raise ValueError("Edit exceeds max_volume_mm3; reduce the brush or stroke.")
        history.append({"op": f"manual_{name}", "params": deepcopy(operation),
                        "changed_voxels": changed, "changed_volume_mm3": changed * labels.voxel_volume_mm3})
    return ImageVolume(data, labels.affine, labels.modality, "label", "label", tuple(history))
