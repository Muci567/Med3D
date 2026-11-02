import json

import numpy as np
import pytest
from scipy import ndimage

from backend.algorithms.centerline import extract_centerline
from backend.algorithms.volume import ImageVolume
from backend.centerline import run_centerline
from backend.cli import main
from backend.io_formats.images import write_image


def tube(reflect=False):
    data = np.zeros((11, 11, 17), np.uint8)
    data[3:8, 3:8, 1:16] = 20
    theta = .4
    rotation = np.array([[np.cos(theta), -np.sin(theta), 0], [np.sin(theta), np.cos(theta), 0], [0, 0, 1]])
    affine = np.eye(4)
    affine[:3, :3] = rotation @ np.diag([-1 if reflect else 1, 2, 3])
    affine[:3, 3] = [-90, 40, 12]
    return ImageVolume(data, affine, kind="label")


def trace(volume, start=(5, 5, 2), ends=((5, 5, 14),), **kwargs):
    return extract_centerline(volume, label_id=20, start_ras_mm=volume.index_to_world(start),
                              ends_ras_mm=[volume.index_to_world(end) for end in ends], **kwargs)


@pytest.mark.parametrize("reflect", [False, True])
def test_physical_path_on_oblique_reflected_anisotropic_tube(reflect):
    volume = tube(reflect)
    before = volume.data.copy()
    result = trace(volume)
    path = result["paths"][0]
    assert path["length_mm"] == pytest.approx(36)
    np.testing.assert_allclose(path["points_ras_mm"][0], volume.index_to_world([5, 5, 2]))
    assert np.all(np.array(path["indices_xyz"])[:, :2] == [5, 5])
    assert result["graph"]["total_length_mm"] == pytest.approx(36)
    assert len(result["graph"]["nodes"]) == 2 and len(result["graph"]["edges"]) == 1
    assert all(volume.data[tuple(point)] == 20 for point in path["indices_xyz"])
    np.testing.assert_array_equal(volume.data, before)


def test_multibranch_tree_shares_trunk_without_double_counting():
    data = np.zeros((19, 19, 19), bool)
    data[9, 9, 2:10] = True
    for step in range(7):
        data[9 - step, 9, 9 + step] = data[9 + step, 9, 9 + step] = True
    data = ndimage.binary_dilation(data, iterations=2).astype(np.uint8) * 20
    volume = ImageVolume(data, np.eye(4), kind="label")
    result = trace(volume, start=(9, 9, 2), ends=((3, 9, 15), (15, 9, 15)))
    graph = result["graph"]
    assert len(result["paths"]) == 2
    assert any(node["degree"] >= 3 for node in graph["nodes"])
    assert len(graph["edges"]) == len(graph["nodes"]) - 1
    assert graph["total_length_mm"] < sum(path["length_mm"] for path in result["paths"])


def test_diagonal_only_contact_cannot_bridge_separate_lumina():
    data = np.zeros((6, 6, 6), np.uint8)
    data[2, 2, 2] = data[3, 3, 2] = 20
    with pytest.raises(ValueError, match="No foreground-supported path"):
        trace(ImageVolume(data, np.eye(4), kind="label"), start=(2, 2, 2), ends=((3, 3, 2),))


def test_unselected_label_cannot_be_used_as_shortcut():
    data = np.zeros((8, 8, 8), np.uint8)
    data[3, 3, 1:7] = 20
    data[3, 3, 4] = 21
    with pytest.raises(ValueError, match="No foreground-supported path"):
        trace(ImageVolume(data, np.eye(4), kind="label"), start=(3, 3, 1), ends=((3, 3, 6),))


@pytest.mark.parametrize("kwargs", [{"center_weight": float("nan")}, {"center_weight": -1},
                                    {"center_weight": True}, {"max_nodes": 5}])
def test_invalid_parameters_and_memory_limits_are_explicit(kwargs):
    with pytest.raises(ValueError):
        trace(tube(), **kwargs)


def test_seed_errors_never_snap_or_fabricate_a_path():
    volume = tube()
    with pytest.raises(ValueError, match="inside the selected label"):
        trace(volume, start=(0, 0, 0))
    with pytest.raises(ValueError, match="distinct voxels"):
        trace(volume, ends=((5, 5, 2),))
    with pytest.raises(ValueError, match="outside the image grid"):
        trace(volume, start=(-2, 5, 2))
    with pytest.raises(ValueError, match="empty"):
        extract_centerline(volume, label_id=21, start_ras_mm=[0, 0, 0], ends_ras_mm=[[1, 1, 1]])


def test_file_cli_handoff_is_immutable_and_reproducible(tmp_path):
    volume = tube()
    mask = tmp_path / "mask.nii.gz"
    write_image(volume, mask)
    before = mask.read_bytes()
    output = tmp_path / "paths"
    args = ["centerline", str(mask), "--output", str(output), "--label-id", "20", "--start-ras",
            *map(str, volume.index_to_world([5, 5, 2])), "--end-ras", *map(str, volume.index_to_world([5, 5, 14]))]
    assert main(args) == 0
    report = json.loads((output / "run.json").read_text())
    assert report["status"] == "success" and report["paths"] == 1
    assert report["total_length_mm"] == pytest.approx(36)
    assert len((output / "points.csv").read_text().splitlines()) == 14
    assert mask.read_bytes() == before
    assert main(args) == 2
    with pytest.raises(ValueError):
        run_centerline(mask, tmp_path / "failed", label_id=20, start_ras_mm=volume.index_to_world([0, 0, 0]),
                       ends_ras_mm=[volume.index_to_world([5, 5, 14])])
    assert not (tmp_path / "failed").exists()
