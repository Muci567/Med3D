import json

import numpy as np
import pydicom
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import CTImageStorage, ExplicitVRLittleEndian, generate_uid
import pytest

from backend.io_formats.dicom import list_dicom_series, read_dicom_series


def make_series(path, *, positions=(0, 5, 10), uid=None, slope=2, intercept=-1000):
    path.mkdir(parents=True, exist_ok=True)
    uid, study = uid or generate_uid(), generate_uid()
    for i, z in enumerate(positions):
        meta = FileMetaDataset()
        meta.MediaStorageSOPClassUID = CTImageStorage
        meta.MediaStorageSOPInstanceUID = generate_uid()
        meta.TransferSyntaxUID = ExplicitVRLittleEndian
        ds = FileDataset(None, {}, file_meta=meta, preamble=b"\0" * 128)
        ds.SOPClassUID = CTImageStorage
        ds.SOPInstanceUID = meta.MediaStorageSOPInstanceUID
        ds.StudyInstanceUID, ds.SeriesInstanceUID = study, uid
        ds.PatientName, ds.PatientID = "DO_NOT_EXPORT", "SECRET_PATIENT_ID"
        ds.Modality = "CT"
        ds.Rows, ds.Columns = 3, 4
        ds.ImageOrientationPatient = [1, 0, 0, 0, 1, 0]
        ds.ImagePositionPatient = [12, 23, z]
        ds.PixelSpacing, ds.SliceThickness = [.7, .8], 5
        ds.InstanceNumber = 100 - i  # deliberately inconsistent with spatial ordering
        ds.SamplesPerPixel = 1
        ds.PhotometricInterpretation = "MONOCHROME2"
        ds.BitsAllocated = ds.BitsStored = 16
        ds.HighBit, ds.PixelRepresentation = 15, 1
        ds.RescaleSlope, ds.RescaleIntercept = slope, intercept
        ds.PixelData = np.full((3, 4), 100 + i, dtype=np.int16).tobytes()
        ds.save_as(path / f"slice_{len(positions)-i}.dcm", enforce_file_format=True)
    return uid


def test_dicom_physical_order_hu_and_no_patient_export(tmp_path):
    make_series(tmp_path)
    volume = read_dicom_series(tmp_path)
    assert volume.data.shape == (4, 3, 3)
    np.testing.assert_allclose(volume.spacing, [.8, .7, 5])
    np.testing.assert_allclose(volume.data[0, 0], [-800, -798, -796])
    np.testing.assert_allclose(volume.index_to_world([0, 0, 0]), [-12, -23, 0])
    metadata = json.dumps(volume.metadata()) + json.dumps(list_dicom_series(tmp_path))
    assert "DO_NOT_EXPORT" not in metadata and "SECRET_PATIENT_ID" not in metadata


@pytest.mark.parametrize("positions", [(0, 0, 5), (0, 5, 15)])
def test_duplicate_and_missing_slices_rejected(tmp_path, positions):
    make_series(tmp_path, positions=positions)
    with pytest.raises(ValueError):
        read_dicom_series(tmp_path)


def test_multiple_series_require_selection(tmp_path):
    selected = make_series(tmp_path / "first")
    make_series(tmp_path / "second")
    with pytest.raises(ValueError, match="Multiple"):
        read_dicom_series(tmp_path)
    assert len(list_dicom_series(tmp_path)["series"]) == 2
    result = read_dicom_series(tmp_path, series_uid=selected)
    assert result.data.shape == (4, 3, 3)


def test_per_slice_rescale_applied_once(tmp_path):
    make_series(tmp_path)
    path = tmp_path / "slice_2.dcm"
    ds = pydicom.dcmread(path)
    ds.RescaleSlope, ds.RescaleIntercept = 3, -900
    ds.save_as(path, enforce_file_format=True)
    volume = read_dicom_series(tmp_path)
    assert volume.data[0, 0, 1] == 101 * 3 - 900


def test_missing_hu_calibration_rejected(tmp_path):
    make_series(tmp_path)
    path = tmp_path / "slice_2.dcm"
    ds = pydicom.dcmread(path)
    del ds.RescaleSlope
    ds.save_as(path, enforce_file_format=True)
    with pytest.raises(ValueError, match="HU calibration"):
        read_dicom_series(tmp_path)
