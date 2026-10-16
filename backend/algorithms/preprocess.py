import warnings

import nibabel as nib
import numpy as np
from scipy import ndimage
import SimpleITK as sitk

from backend.algorithms.volume import ImageVolume, from_sitk, to_sitk


def _new(volume, data, op, params, *, affine=None, unit=None):
    return ImageVolume(
        data, volume.affine if affine is None else affine, volume.modality,
        volume.intensity_unit if unit is None else unit, volume.kind,
        volume.history + ({"op": op, "params": params, "input_affine": volume.affine.tolist()},),
    )


def orient_ras(volume):
    # Array reorientation does not change the RAS physical coordinate basis.
    current = nib.orientations.io_orientation(volume.affine)
    transform = nib.orientations.ornt_transform(current, nib.orientations.axcodes2ornt(("R", "A", "S")))
    data = nib.orientations.apply_orientation(volume.data, transform)
    affine = volume.affine @ nib.orientations.inv_ornt_aff(transform, volume.data.shape)
    return _new(volume, data, "orient", {"target": "RAS"}, affine=affine)


def resample_to_reference(volume, reference):
    interpolator = sitk.sitkNearestNeighbor if volume.kind == "label" else sitk.sitkLinear
    source = to_sitk(volume)
    if volume.kind == "image":
        source = sitk.Cast(source, sitk.sitkFloat32)
    fill = -1024.0 if volume.intensity_unit == "HU" else 0.0
    result = sitk.Resample(source, to_sitk(reference), sitk.Transform(), interpolator, fill)
    output = from_sitk(result)
    params = {"interpolation": "nearest" if volume.kind == "label" else "linear", "reference_shape": list(reference.data.shape)}
    if volume.kind == "label":
        old = set(np.unique(volume.data).tolist())
        new = set(np.unique(output.data).tolist())
        if not new <= old | {0}:
            raise RuntimeError("Resampling introduced unexpected labels.")
        lost = sorted((old - new) - {0})
        params["lost_labels"] = lost
        if lost:
            warnings.warn(f"Small structures disappeared during resampling: {lost}", stacklevel=2)
    return _new(volume, output.data, "resample", params, affine=output.affine)


def resample_spacing(volume, spacing=(1, 1, 1)):
    spacing = np.asarray(spacing, float)
    if spacing.shape != (3,) or not np.isfinite(spacing).all() or np.any(spacing <= 0):
        raise ValueError("Target spacing must be three finite positive millimetre values.")
    target_size = np.ceil((np.array(volume.data.shape) - 1) * volume.spacing / spacing) + 1
    if not np.isfinite(target_size).all() or np.prod(target_size) > 256_000_000:
        raise ValueError("Resampled grid exceeds 256 million voxels; choose larger spacing.")
    size = target_size.astype(int)
    affine = volume.affine.copy()
    affine[:3, :3] = affine[:3, :3] / volume.spacing * spacing
    reference = ImageVolume(np.zeros(tuple(size), np.uint8), affine)
    return resample_to_reference(volume, reference)


def denoise(volume, *, method="gaussian", sigma_mm=0.8, radius=1):
    if volume.kind != "image":
        raise ValueError("Denoising discrete labels is forbidden.")
    if method == "gaussian":
        if not np.isfinite(sigma_mm) or sigma_mm < 0:
            raise ValueError("Gaussian sigma must be finite and nonnegative.")
        data = ndimage.gaussian_filter(volume.data.astype(np.float32), sigma=sigma_mm / volume.spacing)
        params = {"method": method, "sigma_mm": sigma_mm}
    elif method == "median":
        if not isinstance(radius, int) or radius < 0:
            raise ValueError("Median radius must be a nonnegative integer.")
        data = ndimage.median_filter(volume.data, size=2 * radius + 1)
        params = {"method": method, "radius_voxels": radius}
    else:
        raise ValueError("Supported denoisers: gaussian, median.")
    return _new(volume, data, "denoise", params)


def normalize(volume, *, method="window", lower=-160, upper=240):
    if volume.kind != "image":
        raise ValueError("Labels cannot be normalized.")
    data = volume.data.astype(np.float32)
    if method == "window":
        if not np.isfinite([lower, upper]).all() or lower >= upper:
            raise ValueError("Window lower must be smaller than upper.")
        data = (np.clip(data, lower, upper) - lower) / (upper - lower)
        params = {"method": method, "lower": lower, "upper": upper}
    elif method == "zscore":
        std = float(data.std())
        if std == 0:
            raise ValueError("Cannot z-score a constant volume.")
        params = {"method": method, "mean": float(data.mean()), "std": std}
        data = (data - params["mean"]) / std
    else:
        raise ValueError("Supported normalization: window, zscore.")
    return _new(volume, data, "normalize", params, unit="normalized")
