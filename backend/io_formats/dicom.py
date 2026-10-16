# DICOM reader adapted from SimpleITK's DicomSeriesReader example.
# Copyright NumFOCUS. Licensed under the Apache License, Version 2.0.
# Modified for Med3D: explicit series selection, geometry checks, safe metadata,
# physical slice ordering, and RAS/xyz conversion. See THIRD_PARTY_NOTICES.md.
from collections import defaultdict
from pathlib import Path

import numpy as np
import pydicom
from pydicom.errors import InvalidDicomError
import SimpleITK as sitk

from backend.algorithms.volume import from_sitk


def _scan(directory):
    groups = defaultdict(list)
    skipped = 0
    for path in sorted(Path(directory).rglob("*")):
        if not path.is_file():
            continue
        try:
            ds = pydicom.dcmread(path, stop_before_pixels=True)
        except InvalidDicomError:
            skipped += 1
            continue
        if not hasattr(ds, "SeriesInstanceUID") or not hasattr(ds, "Rows"):
            skipped += 1
            continue
        groups[str(ds.SeriesInstanceUID)].append((path, ds))
    return groups, skipped


def list_dicom_series(directory):
    groups, skipped = _scan(directory)
    return {"series": [
        {"series_uid": uid, "files": len(rows), "modality": str(rows[0][1].get("Modality", "UNKNOWN"))}
        for uid, rows in sorted(groups.items())
    ], "skipped_non_image_files": skipped}


def read_dicom_series(directory, *, series_uid=None, kind="image"):
    if kind == "label":
        raise ValueError("DICOM SEG/RTSTRUCT import is not implemented; use a NIfTI/NRRD labelmap.")
    groups, skipped = _scan(directory)
    if not groups:
        raise ValueError("No supported DICOM image series found.")
    if series_uid is None:
        if len(groups) != 1:
            raise ValueError("Multiple DICOM series found; list series and select --series-uid explicitly.")
        series_uid = next(iter(groups))
    if series_uid not in groups:
        raise ValueError("Requested DICOM series was not found.")
    rows = groups[series_uid]
    first = rows[0][1]
    required = ["ImageOrientationPatient", "ImagePositionPatient", "PixelSpacing", "Modality"]
    for _, ds in rows:
        if any(not hasattr(ds, tag) for tag in required):
            raise ValueError("DICOM spatial tags are missing; slice geometry cannot be verified.")
        if int(ds.get("NumberOfFrames", 1)) != 1:
            raise ValueError("Enhanced/multiframe DICOM needs a separate import adapter.")
        if ds.get("StudyInstanceUID") != first.get("StudyInstanceUID"):
            raise ValueError("Series contains multiple StudyInstanceUID values.")
        if ds.Rows != first.Rows or ds.Columns != first.Columns:
            raise ValueError("DICOM slice dimensions differ.")
        for tag in ["ImageOrientationPatient", "PixelSpacing"]:
            if not np.allclose(np.asarray(ds[tag].value, float), np.asarray(first[tag].value, float), atol=1e-5, rtol=0):
                raise ValueError(f"DICOM {tag} differs across slices.")
        if ds.Modality != first.Modality:
            raise ValueError("DICOM modality differs across slices.")
        if ds.Modality == "CT":
            if not all(hasattr(ds, tag) for tag in ["RescaleSlope", "RescaleIntercept"]):
                raise ValueError("CT rescale tags are missing; HU calibration cannot be verified.")
            if not np.isfinite([float(ds.RescaleSlope), float(ds.RescaleIntercept)]).all() or float(ds.RescaleSlope) <= 0:
                raise ValueError("Invalid CT rescale slope/intercept.")
    orientation = np.asarray(first.ImageOrientationPatient, float).reshape(2, 3)
    if not np.allclose(orientation @ orientation.T, np.eye(2), atol=1e-5, rtol=0):
        raise ValueError("DICOM slice orientation is not orthonormal.")
    normal = np.cross(*orientation)
    rows.sort(key=lambda row: float(np.dot(np.asarray(row[1].ImagePositionPatient, float), normal)))
    positions = np.asarray([ds.ImagePositionPatient for _, ds in rows], float)
    if len(rows) < 2:
        raise ValueError("At least two single-frame slices are required for a 3D DICOM volume.")
    gaps = np.diff(positions @ normal)
    median = float(np.median(gaps))
    if median <= 0 or np.any(gaps <= 1e-5):
        raise ValueError("Duplicate/reversed DICOM slice positions.")
    if np.std(gaps) / np.mean(gaps) >= 0.05 or np.max(gaps) / median > 1.5:
        raise ValueError("Irregular or missing slices; regular-grid import would misplace anatomy.")
    expected = positions[0] + np.arange(len(rows))[:, None] * median * normal
    if not np.allclose(positions, expected, atol=0.05, rtol=0):
        raise ValueError("Gantry tilt or nonuniform slice positions need explicit rectification.")
    thicknesses = [float(ds.SliceThickness) for _, ds in rows if hasattr(ds, "SliceThickness")]
    if thicknesses and not np.allclose(thicknesses, thicknesses[0], atol=1e-3, rtol=0):
        raise ValueError("SliceThickness differs across the selected series.")
    reader = sitk.ImageSeriesReader()
    reader.SetFileNames([str(path) for path, _ in rows])
    reader.SetOutputPixelType(sitk.sitkFloat32)
    # GDCM applies each CT slice's RescaleSlope/RescaleIntercept; do not apply twice.
    image = reader.Execute()
    modality = str(first.Modality)
    if modality not in {"CT", "MR"}:
        raise ValueError("Only scalar CT/MR DICOM series are supported in this version.")
    return from_sitk(image, modality=modality, intensity_unit="HU" if modality == "CT" else "arbitrary", history=({
        "op": "read_dicom", "slice_count": len(rows), "skipped_files": skipped,
        "patient_metadata": "not exported", "ct_rescale": "handled_by_GDCM" if modality == "CT" else None,
    },))
