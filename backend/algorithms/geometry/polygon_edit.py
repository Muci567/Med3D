"""Polygon editing on an xyz label volume."""
import numpy as np
from skimage.draw import polygon as raster_polygon

from backend.algorithms.volume import ImageVolume


def edit_polygon(volume: ImageVolume, *, slice_index: int, points_xy,
                 action: str, label_id: int = 1) -> ImageVolume:
    """Fill or erase a closed polygon on one z slice.

    ``points_xy`` are voxel coordinates in the displayed slice: x is the first
    volume axis and y is the second. The operation never overwrites another
    label when filling; erase only removes the requested label.
    """
    if volume.kind != "label":
        raise ValueError("Polygon editing requires a label volume")
    if action not in {"fill", "erase"}:
        raise ValueError("Polygon action must be fill or erase")
    if isinstance(label_id, (bool, np.bool_)) or not isinstance(label_id, (int, np.integer)) or not 1 <= int(label_id) <= 255:
        raise ValueError("label_id must be between 1 and 255")
    points = np.asarray(points_xy, dtype=float)
    if points.ndim != 2 or points.shape[1] != 2 or not 3 <= len(points) <= 1000 or not np.isfinite(points).all():
        raise ValueError("A polygon requires at least three finite [x, y] points")
    if np.array_equal(points[0], points[-1]):
        points = points[:-1]
    if len(np.unique(points, axis=0)) != len(points) or len(points) < 3:
        raise ValueError("Polygon vertices must be distinct")
    if np.any(points < 0) or np.any(points > np.asarray(volume.data.shape[:2]) - 1):
        raise ValueError("Polygon is outside the slice")
    def cross(a, b, c):
        u, v = b - a, c - a
        return float(u[0] * v[1] - u[1] * v[0])
    for i in range(len(points)):
        previous, current, following = points[i - 1], points[i], points[(i + 1) % len(points)]
        if abs(cross(previous, current, following)) < 1e-8 and np.dot(previous - current, following - current) > 0:
            raise ValueError("Adjacent polygon edges overlap")
    area = abs(np.sum(points[:, 0] * np.roll(points[:, 1], -1)
                      - points[:, 1] * np.roll(points[:, 0], -1))) / 2
    if area < 1e-8:
        raise ValueError("Polygon has zero area")
    # Reject crossing or touching non-adjacent edges; do not guess fill rules.
    def on_segment(a, b, c):
        return abs(cross(a, b, c)) < 1e-8 and np.all(c >= np.minimum(a, b) - 1e-8) and np.all(c <= np.maximum(a, b) + 1e-8)
    for i in range(len(points)):
        a, b = points[i], points[(i + 1) % len(points)]
        for j in range(i + 1, len(points)):
            if j == i + 1 or (i == 0 and j == len(points) - 1):
                continue
            c, d = points[j], points[(j + 1) % len(points)]
            if ((cross(a, b, c) * cross(a, b, d) < 0 and cross(c, d, a) * cross(c, d, b) < 0)
                    or any((on_segment(a, b, c), on_segment(a, b, d), on_segment(c, d, a), on_segment(c, d, b)))):
                raise ValueError("Self-intersecting polygon is not supported")
    if isinstance(slice_index, (bool, np.bool_)) or not isinstance(slice_index, (int, np.integer)) or not 0 <= slice_index < volume.data.shape[2]:
        raise ValueError("slice_index is outside the z range")
    rows, cols = raster_polygon(points[:, 0], points[:, 1], shape=volume.data.shape[:2])
    data = volume.data.copy()
    target = data[:, :, slice_index]
    before = target[(rows, cols)].copy()
    if action == "erase":
        target[(rows, cols)] = np.where(target[(rows, cols)] == label_id, 0, target[(rows, cols)])
    else:
        empty = target[(rows, cols)] == 0
        selected = (rows[empty], cols[empty])
        target[selected] = int(label_id)
    history = volume.history + ({"op": "polygon_edit", "params": {
        "slice_index": int(slice_index), "points_xy": points.tolist(),
        "action": action, "label_id": int(label_id),
        "changed_voxels": int(np.count_nonzero(before != target[(rows, cols)])),
    }},)
    return ImageVolume(data, volume.affine, volume.modality, volume.intensity_unit,
                       volume.kind, history)