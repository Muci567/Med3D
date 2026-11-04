import numpy as np
import pytest

from backend.algorithms.registration import register_rigid
from backend.algorithms.volume import ImageVolume


def asymmetric_volume():
    data = np.zeros((20, 18, 16), dtype=np.float32)
    data[3:10, 4:12, 2:8] = 500
    data[12:17, 11:15, 9:14] = 1000
    return ImageVolume(data, np.diag([1.2, 1.0, 2.0, 1.0]), "CT", "HU")


def test_rigid_registration_returns_ras_manifest_and_reference_grid():
    reference = asymmetric_volume()
    result = register_rigid(reference, reference, max_iterations=20, sampling_percentage=1.0)
    manifest = result.manifest()
    assert result.transform_type == "rigid"
    assert result.moving_resampled.data.shape == reference.data.shape
    np.testing.assert_allclose(result.moving_resampled.affine, reference.affine, atol=1e-5)
    assert manifest["resampling"]["coordinate_system"] == "RAS"
    assert np.isfinite(result.metric_before) and np.isfinite(result.metric_after)
    assert result.metric_after <= result.metric_before + 1e-5


@pytest.mark.parametrize("kwargs", [
    {"max_iterations": 0}, {"max_iterations": 2001}, {"sampling_percentage": 0},
    {"sampling_percentage": 1.1},
])
def test_rigid_registration_rejects_invalid_controls(kwargs):
    volume = asymmetric_volume()
    with pytest.raises(ValueError):
        register_rigid(volume, volume, **kwargs)


def test_rigid_registration_rejects_constant_images():
    volume = ImageVolume(np.ones((4, 4, 4), dtype=np.float32), np.eye(4), "CT", "HU")
    with pytest.raises(ValueError, match="constant"):
        register_rigid(volume, volume)
