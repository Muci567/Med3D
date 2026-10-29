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


def apply_mask_edits(labels, operations):
    """Apply brush/erase/fill operations atomically and return a new ImageVolume.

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
            raise ValueError("Edit op must be brush, erase or fill.")
        common = {"label_id", "slice_axis", "overwrite", "max_volume_mm3"}
        allowed = common | ({"seed_ras_mm"} if name == "fill" else {"points_ras_mm", "radius_mm"})
        if name not in {"brush", "erase", "fill"} or parameters.keys() - allowed:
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
        if name == "fill":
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
