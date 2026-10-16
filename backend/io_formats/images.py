from pathlib import Path
import warnings

import nibabel as nib
import numpy as np
import SimpleITK as sitk

from backend.algorithms.volume import ImageVolume, from_sitk, to_sitk


def read_image(path, *, modality="UNKNOWN", kind="image", series_uid=None):
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(path)
    if path.is_dir():
        from backend.io_formats.dicom import read_dicom_series
        return read_dicom_series(path, series_uid=series_uid, kind=kind)
    unit = "label" if kind == "label" else "HU" if modality == "CT" else "arbitrary"
    name = path.name.lower()
    if name.endswith((".nii", ".nii.gz")):
        nii = nib.load(path)
        affine = nii.affine.copy()
        spatial_unit = nii.header.get_xyzt_units()[0]
        if spatial_unit == "unknown":
            warnings.warn("NIfTI has no spatial unit; assuming millimetres.", stacklevel=2)
        factor = {"unknown": 1, "mm": 1, "meter": 1000, "micron": 0.001}[spatial_unit]
        affine[:3, :] *= factor
        history = ({"op": "read_nifti", "params": {
            "header_spatial_unit": spatial_unit, "assumed_mm": spatial_unit == "unknown",
            "spatial_scale_to_mm": factor, "modality_declared_by_caller": modality,
        }},)
        return ImageVolume(nii.get_fdata(dtype=np.float32), affine, modality, unit, kind, history)
    if name.endswith((".nrrd", ".nhdr", ".mha", ".mhd")):
        return from_sitk(sitk.ReadImage(str(path)), modality=modality, intensity_unit=unit, kind=kind)
    raise ValueError("Supported inputs: NIfTI, NRRD, MetaImage, or a DICOM directory.")


def write_image(volume: ImageVolume, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    name = path.name.lower()
    data = volume.data.astype(np.uint8 if volume.kind == "label" else np.float32)
    if name.endswith((".nii", ".nii.gz")):
        image = nib.Nifti1Image(data, volume.affine)
        image.header.set_xyzt_units("mm")
        image.set_qform(volume.affine, code=1)
        image.set_sform(volume.affine, code=1)
        nib.save(image, path)
    elif name.endswith((".nrrd", ".mha")):
        typed = ImageVolume(data, volume.affine, volume.modality, volume.intensity_unit, volume.kind)
        sitk.WriteImage(to_sitk(typed), str(path), True)
    else:
        raise ValueError("Supported outputs: .nii, .nii.gz, .nrrd, .mha")
