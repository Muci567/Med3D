"""All arrays are (x, y, z); all affines map indices to RAS millimetres."""

from dataclasses import dataclass, field

import numpy as np
import SimpleITK as sitk

LPS_TO_RAS = np.diag([-1.0, -1.0, 1.0, 1.0])


@dataclass(frozen=True)
class ImageVolume:
    data: np.ndarray
    affine: np.ndarray
    modality: str = "UNKNOWN"
    intensity_unit: str = "unknown"
    kind: str = "image"
    history: tuple[dict, ...] = field(default_factory=tuple)

    def __post_init__(self):
        data = np.array(self.data, copy=True)
        affine = np.array(self.affine, dtype=np.float64, copy=True)
        if data.ndim != 3 or min(data.shape) < 1:
            raise ValueError("Expected a nonempty scalar 3D volume, not 2D/4D/vector data.")
        if not np.issubdtype(data.dtype, np.number) or not np.isfinite(data).all():
            raise ValueError("Volume must contain finite numeric values.")
        if affine.shape != (4, 4) or not np.isfinite(affine).all():
            raise ValueError("Expected a finite 4x4 affine.")
        if not np.allclose(affine[3], [0, 0, 0, 1], atol=1e-8, rtol=0):
            raise ValueError("Invalid affine homogeneous row.")
        spacing = np.linalg.norm(affine[:3, :3], axis=0)
        if np.any(spacing <= 0):
            raise ValueError("Voxel spacing must be positive.")
        direction = affine[:3, :3] / spacing
        if not np.allclose(direction.T @ direction, np.eye(3), atol=1e-5, rtol=0):
            raise ValueError("Sheared grids are not supported; explicitly rectify before import.")
        if self.kind not in {"image", "label"}:
            raise ValueError("kind must be image or label.")
        if self.kind == "label" and (
            not np.equal(data, np.floor(data)).all() or data.min() < 0 or data.max() > 255
        ):
            raise ValueError("Label values must be integers from 0 to 255.")
        data.setflags(write=False)
        affine.setflags(write=False)
        object.__setattr__(self, "data", data)
        object.__setattr__(self, "affine", affine)

    @property
    def spacing(self):
        return np.linalg.norm(self.affine[:3, :3], axis=0)

    @property
    def voxel_volume_mm3(self):
        return float(abs(np.linalg.det(self.affine[:3, :3])))

    def index_to_world(self, index_xyz):
        index = np.asarray(index_xyz, dtype=float)
        if index.shape != (3,) or not np.isfinite(index).all():
            raise ValueError("Expected three finite index coordinates (x,y,z).")
        return self.affine[:3, :3] @ index + self.affine[:3, 3]

    def world_to_index(self, point_ras_mm):
        point = np.asarray(point_ras_mm, dtype=float)
        if point.shape != (3,) or not np.isfinite(point).all():
            raise ValueError("Expected three finite RAS coordinates in mm.")
        return np.linalg.solve(self.affine[:3, :3], point - self.affine[:3, 3])

    def metadata(self):
        return {
            "shape": list(self.data.shape), "axis_order": "xyz",
            "coordinate_system": "RAS", "length_unit": "mm",
            "spacing": self.spacing.tolist(), "origin": self.affine[:3, 3].tolist(),
            "direction": (self.affine[:3, :3] / self.spacing).tolist(),
            "affine": self.affine.tolist(), "kind": self.kind,
            "modality": self.modality, "intensity_unit": self.intensity_unit,
            "history": list(self.history),
        }


def assert_same_grid(first: ImageVolume, second: ImageVolume):
    if first.data.shape != second.data.shape or not np.allclose(
        first.affine, second.affine, atol=1e-5, rtol=0
    ):
        raise ValueError("Volumes have different grids; explicitly resample to reference first.")


def to_sitk(volume: ImageVolume):
    image = sitk.GetImageFromArray(volume.data.transpose(2, 1, 0))
    lps = LPS_TO_RAS @ volume.affine
    image.SetSpacing(volume.spacing.tolist())
    image.SetOrigin(lps[:3, 3].tolist())
    image.SetDirection((lps[:3, :3] / volume.spacing).ravel().tolist())
    return image


def from_sitk(image, *, modality="UNKNOWN", intensity_unit="unknown", kind="image", history=()):
    if image.GetDimension() != 3 or image.GetNumberOfComponentsPerPixel() != 1:
        raise ValueError("Expected a scalar 3D SimpleITK image.")
    affine = np.eye(4)
    affine[:3, :3] = np.array(image.GetDirection()).reshape(3, 3) @ np.diag(image.GetSpacing())
    affine[:3, 3] = image.GetOrigin()
    return ImageVolume(
        sitk.GetArrayFromImage(image).transpose(2, 1, 0), LPS_TO_RAS @ affine,
        modality, intensity_unit, kind, history,
    )
