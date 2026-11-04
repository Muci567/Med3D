"""Physical-coordinate MPR and MIP primitives for member-three integration.

The input convention remains ``(x, y, z)`` with an affine to RAS/mm.  Results
are explicit 2-D plane objects; no caller-facing pixel index is silently
treated as a patient coordinate.
"""

from dataclasses import dataclass

import numpy as np
from scipy import ndimage

from backend.algorithms.volume import ImageVolume


@dataclass(frozen=True)
class PlaneImage:
    """A sampled 2-D image with a physical plane description."""

    data: np.ndarray
    origin_ras_mm: np.ndarray
    row_direction_ras: np.ndarray
    column_direction_ras: np.ndarray
    spacing_mm: tuple[float, float]
    source_affine: np.ndarray
    modality: str = "UNKNOWN"
    intensity_unit: str = "unknown"
    method: str = "mpr"

    def __post_init__(self):
        data = np.asarray(self.data)
        if data.ndim != 2 or min(data.shape) < 1 or not np.isfinite(data).all():
            raise ValueError("Plane data must be a finite nonempty 2-D array.")
        vectors = {
            "origin": self.origin_ras_mm,
            "row direction": self.row_direction_ras,
            "column direction": self.column_direction_ras,
        }
        for name, value in vectors.items():
            value = np.asarray(value, dtype=float)
            if value.shape != (3,) or not np.isfinite(value).all():
                raise ValueError(f"{name} must be three finite RAS/mm values.")
            object.__setattr__(self, name.replace(" ", "_") + "_ras_mm" if name == "origin" else name.replace(" ", "_") + "_ras", value.copy())
        row = np.asarray(self.row_direction_ras, dtype=float)
        column = np.asarray(self.column_direction_ras, dtype=float)
        if not np.isclose(np.linalg.norm(row), 1, atol=1e-5) or not np.isclose(np.linalg.norm(column), 1, atol=1e-5):
            raise ValueError("Plane directions must be unit vectors.")
        if not np.isclose(np.dot(row, column), 0, atol=1e-5):
            raise ValueError("Plane directions must be orthogonal.")
        spacing = np.asarray(self.spacing_mm, dtype=float)
        if spacing.shape != (2,) or not np.isfinite(spacing).all() or np.any(spacing <= 0):
            raise ValueError("Plane spacing must contain two finite positive millimetre values.")
        affine = np.asarray(self.source_affine, dtype=float)
        if affine.shape != (4, 4) or not np.isfinite(affine).all():
            raise ValueError("source_affine must be a finite 4x4 matrix.")
        data = np.array(data, copy=True)
        data.setflags(write=False)
        object.__setattr__(self, "data", data)
        object.__setattr__(self, "origin_ras_mm", np.asarray(self.origin_ras_mm, dtype=float).copy())
        object.__setattr__(self, "row_direction_ras", row.copy())
        object.__setattr__(self, "column_direction_ras", column.copy())
        object.__setattr__(self, "spacing_mm", (float(spacing[0]), float(spacing[1])))
        object.__setattr__(self, "source_affine", affine.copy())

    @property
    def affine(self):
        """A 3-D embedding of the 2-D plane in RAS/mm coordinates."""
        normal = np.cross(self.column_direction_ras, self.row_direction_ras)
        affine = np.eye(4)
        affine[:3, 0] = self.column_direction_ras * self.spacing_mm[0]
        affine[:3, 1] = self.row_direction_ras * self.spacing_mm[1]
        affine[:3, 2] = normal
        affine[:3, 3] = self.origin_ras_mm
        return affine

    def metadata(self):
        return {
            "shape": list(self.data.shape), "coordinate_system": "RAS", "length_unit": "mm",
            "origin": self.origin_ras_mm.tolist(),
            "row_direction_ras": self.row_direction_ras.tolist(),
            "column_direction_ras": self.column_direction_ras.tolist(),
            "spacing_mm": list(self.spacing_mm), "affine": self.affine.tolist(),
            "source_affine": self.source_affine.tolist(), "method": self.method,
            "modality": self.modality, "intensity_unit": self.intensity_unit,
        }


def _plane_grid(*, origin_ras_mm, row_direction_ras, column_direction_ras,
                shape, spacing_mm):
    rows, columns = shape
    row = np.arange(rows, dtype=float)[:, None] * spacing_mm[1]
    column = np.arange(columns, dtype=float)[None, :] * spacing_mm[0]
    points = (np.asarray(origin_ras_mm, dtype=float)[None, None, :]
              + row[..., None] * np.asarray(row_direction_ras, dtype=float)[None, None, :]
              + column[..., None] * np.asarray(column_direction_ras, dtype=float)[None, None, :])
    return points


def reslice_plane(volume: ImageVolume, *, origin_ras_mm, row_direction_ras,
                  column_direction_ras, shape, spacing_mm=None, order=None,
                  cval=None):
    """Sample an arbitrary orthogonal plane using the source affine.

    ``shape`` is ``(rows, columns)`` and ``spacing_mm`` is ``(column, row)``.
    Coordinates are sampled from the requested plane origin toward increasing
    row/column directions; no registration or extrapolation is performed.
    """
    if not isinstance(volume, ImageVolume):
        raise TypeError("volume must be an ImageVolume")
    if len(shape) != 2 or any(not isinstance(size, (int, np.integer)) or size < 1 for size in shape):
        raise ValueError("shape must contain two positive integer dimensions.")
    row = np.asarray(row_direction_ras, dtype=float)
    column = np.asarray(column_direction_ras, dtype=float)
    origin = np.asarray(origin_ras_mm, dtype=float)
    if row.shape != (3,) or column.shape != (3,) or origin.shape != (3,):
        raise ValueError("Plane origin and directions must be three-vectors.")
    if not np.isfinite(np.r_[origin, row, column]).all():
        raise ValueError("Plane origin and directions must be finite.")
    row_norm, column_norm = np.linalg.norm(row), np.linalg.norm(column)
    if not np.isclose(row_norm, 1, atol=1e-5) or not np.isclose(column_norm, 1, atol=1e-5):
        raise ValueError("Plane directions must be unit vectors.")
    if not np.isclose(np.dot(row, column), 0, atol=1e-5):
        raise ValueError("Plane directions must be orthogonal.")
    if spacing_mm is None:
        spacing_mm = (float(np.min(volume.spacing)), float(np.min(volume.spacing)))
    spacing = np.asarray(spacing_mm, dtype=float)
    if spacing.shape != (2,) or not np.isfinite(spacing).all() or np.any(spacing <= 0):
        raise ValueError("spacing_mm must contain two finite positive values.")
    if int(np.prod(shape)) > 16_000_000:
        raise ValueError("Requested plane exceeds 16 million pixels.")
    points = _plane_grid(origin_ras_mm=origin, row_direction_ras=row,
                         column_direction_ras=column, shape=shape,
                         spacing_mm=spacing)
    indices = np.linalg.solve(volume.affine[:3, :3],
                              (points - volume.affine[:3, 3]).reshape(-1, 3).T)
    if order is None:
        order = 0 if volume.kind == "label" else 1
    if order not in (0, 1, 3):
        raise ValueError("order must be 0 (nearest), 1 (linear), or 3 (cubic).")
    if cval is None:
        cval = 0 if volume.kind == "label" else (-1024 if volume.intensity_unit == "HU" else 0)
    sampled = ndimage.map_coordinates(volume.data, indices, order=order,
                                      mode="constant", cval=float(cval), prefilter=order > 1)
    return PlaneImage(sampled.reshape(tuple(shape)), origin, row, column,
                      (float(spacing[0]), float(spacing[1])), volume.affine,
                      volume.modality, volume.intensity_unit, "mpr")


def maximum_intensity_projection(volume: ImageVolume, *, axis, start=None, stop=None):
    """Return an axis-aligned MIP and its physical in-plane geometry."""
    if axis not in (0, 1, 2):
        raise ValueError("axis must be 0, 1 or 2.")
    begin, end = (0, volume.data.shape[axis]) if start is None and stop is None else (start, stop)
    if not isinstance(begin, (int, np.integer)) or not isinstance(end, (int, np.integer)):
        raise ValueError("start and stop must be integer voxel bounds.")
    if begin < 0 or end > volume.data.shape[axis] or begin >= end:
        raise ValueError("MIP bounds must be a nonempty range inside the source grid.")
    slab = np.take(volume.data, np.arange(begin, end), axis=axis)
    data = np.max(slab, axis=axis)
    other = [index for index in range(3) if index != axis]
    # np.max preserves the source-axis order of the remaining dimensions.
    first, second = other
    origin = volume.index_to_world([0, 0, 0]).astype(float)
    origin += volume.affine[:3, axis] * begin
    return PlaneImage(data, origin, volume.affine[:3, first] / volume.spacing[first],
                      volume.affine[:3, second] / volume.spacing[second],
                      (float(volume.spacing[second]), float(volume.spacing[first])),
                      volume.affine, volume.modality, volume.intensity_unit, "mip")
