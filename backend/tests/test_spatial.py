import nibabel as nib
import numpy as np
import pytest

from backend.algorithms.preprocess import orient_ras, resample_spacing, resample_to_reference
from backend.algorithms.volume import ImageVolume, assert_same_grid, from_sitk, to_sitk
from backend.io_formats.images import read_image, write_image


@pytest.fixture
def volume():
    affine = np.array([[0, -0.7, 0, 34], [0.7, 0, 0, -26], [0, 0, -5, 85], [0, 0, 0, 1]], float)
    return ImageVolume(np.arange(7 * 9 * 5, dtype=np.float32).reshape(7, 9, 5), affine, "CT", "HU")


def test_sitk_axes_basis_and_three_landmarks(volume):
    sitk_image = to_sitk(volume)
    restored = from_sitk(sitk_image)
    assert_same_grid(volume, restored)
    np.testing.assert_array_equal(restored.data, volume.data)
    for index in [(0, 0, 0), (3, 1, 2), (1, 6, 4)]:
        ras = volume.index_to_world(index)
        lps = sitk_image.TransformIndexToPhysicalPoint(index)
        np.testing.assert_allclose(ras, np.array(lps) * [-1, -1, 1])
        np.testing.assert_allclose(volume.world_to_index(ras), index)


@pytest.mark.parametrize("extension", [".nii.gz", ".nrrd", ".mha"])
def test_image_file_roundtrip_nontrivial_geometry(volume, tmp_path, extension):
    path = tmp_path / ("image" + extension)
    write_image(volume, path)
    result = read_image(path, modality="CT")
    assert_same_grid(volume, result)
    np.testing.assert_array_equal(volume.data, result.data)


def test_nifti_meters_are_converted_to_mm(tmp_path):
    nii = nib.Nifti1Image(np.zeros((3, 4, 5)), np.diag([0.001, 0.002, 0.003, 1]))
    nii.header.set_xyzt_units("meter")
    path = tmp_path / "meters.nii.gz"
    nib.save(nii, path)
    result = read_image(path)
    np.testing.assert_allclose(result.spacing, [1, 2, 3], atol=1e-5)


def test_reorientation_preserves_world_points(volume):
    result = orient_ras(volume)
    assert nib.aff2axcodes(result.affine) == ("R", "A", "S")
    for index in [(0, 0, 0), (3, 1, 2), (1, 6, 4)]:
        world = volume.index_to_world(index)
        new_index = np.rint(result.world_to_index(world)).astype(int)
        assert result.data[tuple(new_index)] == volume.data[index]


def test_anisotropic_labels_restore_without_new_labels(volume):
    data = np.zeros(volume.data.shape, np.uint8)
    data[1:6, 1:8, 1:4] = 7
    labels = ImageVolume(data, volume.affine, kind="label")
    dense = resample_spacing(labels, [0.7, 0.7, 1])
    assert set(np.unique(dense.data)) <= {0, 7}
    restored = resample_to_reference(dense, labels)
    assert_same_grid(labels, restored)
    np.testing.assert_array_equal(labels.data, restored.data)


def test_small_label_loss_warns():
    data = np.zeros((5, 5, 5), np.uint8)
    data[1, 1, 1] = 3
    labels = ImageVolume(data, np.eye(4), kind="label")
    reference = ImageVolume(np.zeros((2, 2, 2)), np.diag([4, 4, 4, 1]))
    with pytest.warns(UserWarning, match="disappeared"):
        result = resample_to_reference(labels, reference)
    assert result.history[-1]["params"]["lost_labels"] == [3]


@pytest.mark.parametrize("data,affine", [
    (np.zeros((2, 2)), np.eye(4)),
    (np.full((2, 2, 2), np.nan), np.eye(4)),
    (np.zeros((2, 2, 2)), np.zeros((4, 4))),
    (np.zeros((2, 2, 2)), np.array([[1, .1, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])),
])
def test_invalid_volumes_are_rejected(data, affine):
    with pytest.raises(ValueError):
        ImageVolume(data, affine)


def test_grid_mismatch_is_rejected(volume):
    shifted = volume.affine.copy()
    shifted[0, 3] += .1
    with pytest.raises(ValueError, match="different grids"):
        assert_same_grid(volume, ImageVolume(volume.data, shifted))


def test_unreasonably_fine_spacing_is_rejected_before_allocation(volume):
    with pytest.raises(ValueError, match="million voxels"):
        resample_spacing(volume, [1e-20, 1e-20, 1e-20])
