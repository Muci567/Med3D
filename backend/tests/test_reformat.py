import numpy as np
import pytest

from backend.algorithms.reformat import maximum_intensity_projection, reslice_plane
from backend.algorithms.volume import ImageVolume


def test_oblique_mpr_uses_ras_coordinates_and_linear_sampling():
    data = np.arange(5 * 5 * 5, dtype=np.float32).reshape(5, 5, 5)
    volume = ImageVolume(data, np.diag([2.0, 3.0, 4.0, 1.0]), "CT", "HU")
    plane = reslice_plane(volume, origin_ras_mm=[0, 0, 0],
                          row_direction_ras=[0, 0, 1], column_direction_ras=[1, 0, 0],
                          shape=(3, 3), spacing_mm=(2, 4))
    assert plane.method == "mpr"
    assert plane.data.shape == (3, 3)
    np.testing.assert_array_equal(plane.data, data[:3, 0, :3].T)
    assert plane.metadata()["coordinate_system"] == "RAS"


def test_label_mpr_defaults_to_nearest_neighbour():
    data = np.zeros((4, 4, 4), dtype=np.uint8)
    data[1:3, 1:3, 1:3] = 2
    volume = ImageVolume(data, np.eye(4), kind="label")
    plane = reslice_plane(volume, origin_ras_mm=[0, 0, 0],
                          row_direction_ras=[0, 1, 0], column_direction_ras=[1, 0, 0],
                          shape=(4, 4), spacing_mm=(1, 1))
    assert set(np.unique(plane.data)) <= {0, 2}


def test_mip_records_axis_and_rejects_invalid_bounds():
    data = np.zeros((3, 4, 5), dtype=np.float32)
    data[1, 2, 3] = 99
    volume = ImageVolume(data, np.diag([0.5, 0.75, 2.0, 1.0]), "CT", "HU")
    projection = maximum_intensity_projection(volume, axis=2, start=1, stop=5)
    assert projection.method == "mip"
    assert projection.data.shape == (3, 4)
    assert projection.data[1, 2] == 99
    with pytest.raises(ValueError, match="nonempty range"):
        maximum_intensity_projection(volume, axis=2, start=4, stop=4)
