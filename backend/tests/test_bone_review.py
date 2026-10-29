import numpy as np
import pytest

from backend.algorithms.segmentation_diagnostics import component_inventory, voxel_topology_review
from backend.algorithms.volume import ImageVolume


def test_ambiguous_face_is_located_in_physical_space_and_no_component_is_deleted():
    data = np.zeros((3, 3, 3), np.uint8)
    data[0, 0, 1] = data[1, 1, 1] = 1
    affine = np.diag([-2, 3, 5, 1])
    affine[:3, 3] = [10, 20, 30]
    volume = ImageVolume(data, affine, kind="label")
    review = voxel_topology_review(volume)
    assert review["alternating_face_counts"] == {"xy": 1, "xz": 0, "yz": 0}
    assert review["component_count_26"] == 1
    assert review["examples"][0]["face_center_ras_mm"] == [9, 21.5, 35]
    inventory = component_inventory(volume, limit=1)
    assert inventory["component_count"] == 2 and inventory["omitted_components"] == 1
    assert inventory["listed_components"][0]["volume_mm3"] == pytest.approx(30)
    assert np.count_nonzero(volume.data) == 2


def test_component_seeds_are_inside_each_actual_foreground_not_bbox_or_centroid():
    data = np.zeros((9, 9, 9), np.uint8)
    data[1:8, 1:8, 1:8] = 1
    data[2:7, 2:7, 2:7] = 0  # Concave shell: center is not foreground.
    data[0, 0, 0] = 1
    volume = ImageVolume(data, np.diag([1, 2, 4, 1]), kind="label")
    inventory = component_inventory(volume)
    assert inventory["component_count"] == 2
    for row in inventory["listed_components"]:
        assert data[tuple(row["seed_index_xyz"])] == 1
        np.testing.assert_allclose(volume.world_to_index(row["seed_ras_mm"]), row["seed_index_xyz"])


def test_empty_and_singleton_axes_have_no_fake_topology_or_seeds():
    volume = ImageVolume(np.zeros((1, 1, 1), np.uint8), np.eye(4), kind="label")
    assert component_inventory(volume)["listed_components"] == []
    assert voxel_topology_review(volume)["alternating_faces_total"] == 0


@pytest.mark.parametrize("function", [component_inventory, voxel_topology_review])
def test_diagnostics_reject_images_invalid_limits_and_background(function):
    volume = ImageVolume(np.zeros((3, 3, 3)), np.eye(4))
    with pytest.raises(ValueError):
        function(volume)
    label = ImageVolume(volume.data, volume.affine, kind="label")
    with pytest.raises(ValueError):
        function(label, limit=True)
    with pytest.raises(ValueError):
        function(label, label_id=0)
