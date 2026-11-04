"""Explicit physical-space registration primitives owned by member one.

The first supported transform is rigid 3-D registration.  SimpleITK performs
the optimizer in LPS space; the returned transform is converted to the
project-wide RAS/mm convention before it is exposed to callers.
"""

from dataclasses import dataclass

import numpy as np
import SimpleITK as sitk

from backend.algorithms.volume import ImageVolume, LPS_TO_RAS, from_sitk, to_sitk


def _normalized_mse(first, second):
    left = np.asarray(first, dtype=np.float64)
    right = np.asarray(second, dtype=np.float64)
    left = (left - left.mean()) / max(float(left.std()), 1e-12)
    right = (right - right.mean()) / max(float(right.std()), 1e-12)
    return float(np.mean((left - right) ** 2))


def _lps_to_ras_affine(transform):
    if isinstance(transform, sitk.CompositeTransform):
        if transform.GetNumberOfTransforms() != 1:
            raise TypeError("Rigid registration returned a transform stack with multiple transforms.")
        transform = transform.GetNthTransform(0)
    if not isinstance(transform, sitk.Euler3DTransform):
        raise TypeError("Only Euler3DTransform is supported by the rigid adapter.")
    rotation = np.asarray(transform.GetMatrix(), dtype=float).reshape(3, 3)
    center = np.asarray(transform.GetCenter(), dtype=float)
    translation = np.asarray(transform.GetTranslation(), dtype=float)
    offset = center - rotation @ center + translation
    lps = np.eye(4)
    lps[:3, :3] = rotation
    lps[:3, 3] = offset
    return LPS_TO_RAS @ lps @ LPS_TO_RAS


@dataclass(frozen=True)
class RegistrationResult:
    transform_type: str
    transform_matrix_ras: np.ndarray
    metric_before: float
    metric_after: float
    moving_resampled: ImageVolume
    reference_geometry: dict
    resampling: dict
    optimizer: dict

    def __post_init__(self):
        matrix = np.asarray(self.transform_matrix_ras, dtype=float)
        if matrix.shape != (4, 4) or not np.isfinite(matrix).all():
            raise ValueError("Registration transform must be a finite 4x4 matrix.")
        if not np.allclose(matrix[3], [0, 0, 0, 1], atol=1e-6, rtol=0):
            raise ValueError("Registration transform must be homogeneous.")
        object.__setattr__(self, "transform_matrix_ras", matrix.copy())
        object.__setattr__(self, "metric_before", float(self.metric_before))
        object.__setattr__(self, "metric_after", float(self.metric_after))

    def manifest(self):
        return {
            "transform_type": self.transform_type,
            "transform_matrix": self.transform_matrix_ras.tolist(),
            "metric_before": self.metric_before,
            "metric_after": self.metric_after,
            "reference_volume": self.reference_geometry,
            "resampling": self.resampling,
            "optimizer": self.optimizer,
            "moving_geometry": self.moving_resampled.metadata(),
        }


def register_rigid(reference: ImageVolume, moving: ImageVolume, *,
                   max_iterations=100, sampling_percentage=0.2, seed=17):
    """Rigidly align ``moving`` to ``reference`` and resample on its grid.

    The result is a member-one algorithm artifact.  It does not overwrite the
    source volume and does not claim anatomical accuracy; callers must retain
    the returned manifest with the derived volume.
    """
    for name, volume in (("reference", reference), ("moving", moving)):
        if not isinstance(volume, ImageVolume) or volume.kind != "image":
            raise ValueError(f"{name} must be an ImageVolume image.")
        if volume.data.size < 8 or not np.isfinite(volume.data).all():
            raise ValueError(f"{name} must contain a finite nonempty 3-D image.")
    if not isinstance(max_iterations, (int, np.integer)) or not 1 <= max_iterations <= 2000:
        raise ValueError("max_iterations must be an integer from 1 to 2000.")
    if not np.isfinite(sampling_percentage) or not 0 < sampling_percentage <= 1:
        raise ValueError("sampling_percentage must be finite and in (0, 1].")
    if float(reference.data.std()) == 0 or float(moving.data.std()) == 0:
        raise ValueError("REGISTRATION_FAILED: constant images have no spatial signal.")

    fixed = to_sitk(reference)
    moving_image = to_sitk(moving)
    initial = sitk.CenteredTransformInitializer(
        fixed, moving_image, sitk.Euler3DTransform(),
        sitk.CenteredTransformInitializerFilter.GEOMETRY,
    )
    registration = sitk.ImageRegistrationMethod()
    registration.SetMetricAsMattesMutualInformation(numberOfHistogramBins=32)
    registration.SetMetricSamplingStrategy(registration.RANDOM)
    registration.SetMetricSamplingPercentage(float(sampling_percentage), seed=int(seed))
    registration.SetInterpolator(sitk.sitkLinear)
    registration.SetOptimizerAsGradientDescent(
        learningRate=1.0, numberOfIterations=int(max_iterations),
        convergenceMinimumValue=1e-6, convergenceWindowSize=10,
    )
    registration.SetOptimizerScalesFromPhysicalShift()
    registration.SetInitialTransform(initial, inPlace=False)
    try:
        before_image = sitk.Resample(moving_image, fixed, initial, sitk.sitkLinear, 0.0, sitk.sitkFloat32)
        final = registration.Execute(fixed, moving_image)
        after_image = sitk.Resample(moving_image, fixed, final, sitk.sitkLinear, 0.0, sitk.sitkFloat32)
    except RuntimeError as exc:
        raise RuntimeError(f"REGISTRATION_FAILED: {exc}") from exc
    before = from_sitk(before_image, modality=reference.modality,
                       intensity_unit=reference.intensity_unit)
    after = from_sitk(after_image, modality=reference.modality,
                      intensity_unit=reference.intensity_unit)
    metric_before = _normalized_mse(reference.data, before.data)
    metric_after = _normalized_mse(reference.data, after.data)
    fallback = metric_after > metric_before
    if fallback:
        # Never publish a registration that worsens this deterministic image
        # agreement check; the caller can inspect the optimizer diagnostics.
        final = initial
        after = before
        metric_after = metric_before
    matrix = _lps_to_ras_affine(final)
    optimizer = {
        "type": "gradient_descent",
        "max_iterations": int(max_iterations),
        "sampling_percentage": float(sampling_percentage),
        "seed": int(seed),
        "iterations": int(registration.GetOptimizerIteration()),
        "stop_condition": str(registration.GetOptimizerStopConditionDescription()),
        "fallback_to_initial": fallback,
    }
    return RegistrationResult(
        transform_type="rigid",
        transform_matrix_ras=matrix,
        metric_before=metric_before,
        metric_after=metric_after,
        moving_resampled=after,
        reference_geometry=reference.metadata(),
        resampling={"interpolator": "linear", "reference_grid": reference.metadata(),
                    "fill_value": 0.0, "coordinate_system": "RAS", "unit": "mm"},
        optimizer=optimizer,
    )
