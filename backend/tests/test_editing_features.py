"""Regression coverage for label separation, skeleton graphs and polygon edits."""
import io
import json

import numpy as np
import pytest

from backend.algorithms.volume import ImageVolume
from backend.algorithms.geometry.centerline import extract_centerline, save_centerline
from backend.algorithms.geometry.polygon_edit import edit_polygon
from backend.algorithms.reconstruction.multi_tissue import reconstruct_tissues
from backend.io_formats.images import read_image, write_image


def test_centerline_physical_graph_and_components(tmp_path):
    data = np.zeros((12, 12, 12), np.uint8)
    data[2, 2, 1:10] = 2
    data[9, 9, 2:5] = 2
    affine = np.array([[0, -3, 0, 10], [2, 0, 0, -4], [0, 0, 4, 7], [0, 0, 0, 1.]])
    volume = ImageVolume(data, affine, kind="label")
    result = extract_centerline(volume, label_id=2, keep_components=1)
    assert result["component_count"] == 1
    assert result["voxel_count"] == 9
    assert len(result["endpoints_ras_mm"]) == 2
    assert result["total_graph_length_mm"] == pytest.approx(32)
    assert len(result["branches"]) == 1
    assert result["branches"][0]["length_mm"] == pytest.approx(32)
    assert np.allclose(result["points_ras_mm"],
                       np.asarray(result["indices_xyz"]) @ affine[:3, :3].T + affine[:3, 3])
    assert np.allclose(result["radii_mm"], 2)
    assert extract_centerline(volume, label_id=2)["component_count"] == 2
    path = save_centerline(result, tmp_path / "centerline.json")
    assert json.loads(path.read_text(encoding="utf-8"))["unit"] == "mm"
    for invalid in (0, -1, True, 1.5):
        with pytest.raises(ValueError):
            extract_centerline(volume, label_id=2, keep_components=invalid)
    with pytest.raises(ValueError, match="empty"):
        extract_centerline(volume, label_id=1)


def test_polygon_preserves_other_labels_and_input():
    data = np.zeros((9, 10, 3), np.uint8)
    data[4, 4, 1] = 3
    volume = ImageVolume(data, np.diag([2., 3., 4., 1.]), kind="label")
    points = [[2, 2], [6, 2], [6, 6], [2, 6], [2, 2]]
    filled = edit_polygon(volume, slice_index=1, points_xy=points, action="fill", label_id=2)
    assert np.count_nonzero(filled.data == 2) == 24
    assert filled.data[4, 4, 1] == 3
    assert np.array_equal(volume.data, data)
    assert filled.history[-1]["params"]["changed_voxels"] == 24
    erased = edit_polygon(filled, slice_index=1, points_xy=points, action="erase", label_id=2)
    assert np.array_equal(erased.data, data)
    assert np.array_equal(erased.affine, volume.affine)


@pytest.mark.parametrize("coordinates, closed, isolated", [
    ([(2, 3, 2), (3, 4, 2), (4, 3, 2), (3, 2, 2)], True, 0),
    ([(3, 3, 3), (2, 2, 3), (1, 1, 3), (4, 2, 3), (5, 1, 3),
      (3, 4, 3), (3, 5, 3)], False, 0),
    ([(3, 3, 3)], False, 1),
])
def test_centerline_graph_traces_every_edge_once(monkeypatch, coordinates, closed, isolated):
    from backend.algorithms.geometry import centerline

    # Supply known skeletons to test graph tracing independently of Lee thinning.
    monkeypatch.setattr(centerline, "skeletonize_3d", None)
    monkeypatch.setattr(centerline, "skeletonize", lambda mask, **kwargs: mask)
    data = np.zeros((7, 7, 7), np.uint8)
    data[tuple(np.asarray(coordinates).T)] = 1
    result = extract_centerline(ImageVolume(data, np.diag([2., 3., 4., 1.]), kind="label"))
    traced = [tuple(sorted((a, b))) for branch in result["branches"]
              for a, b in zip(branch["point_indices"], branch["point_indices"][1:])]
    assert len(traced) == len(set(traced))
    assert set(traced) == {tuple(edge) for edge in result["edges"]}
    assert sum(b["length_mm"] for b in result["branches"]) == pytest.approx(result["total_graph_length_mm"])
    assert len(result["isolated_point_indices"]) == isolated
    assert any(branch["closed"] for branch in result["branches"]) == closed
    if closed:
        assert len(result["branches"]) == 1
        assert result["branches"][0]["point_indices"][0] == result["branches"][0]["point_indices"][-1]


@pytest.mark.parametrize("points", [
    [[1, 1], [2, 2], [3, 3]],
    [[1, 1], [5, 5], [1, 5], [5, 1]],
    [[1, 1], [5, 1], [3, 1], [3, 5]],
    [[-1, 1], [5, 1], [3, 5]],
    [[1, 1], [1, 1], [3, 5]],
    [[1, 1], [float("nan"), 1], [3, 5]],
])
def test_polygon_rejects_invalid_geometry(points):
    volume = ImageVolume(np.zeros((8, 8, 2), np.uint8), np.eye(4), kind="label")
    with pytest.raises(ValueError):
        edit_polygon(volume, slice_index=0, points_xy=points, action="fill")


def test_component_separation_preserves_parent_and_affine():
    from backend.algorithms.segmentation import separate_components
    data = np.zeros((12, 12, 12), np.uint8)
    data[1:5, 1:5, 1:5] = 1
    data[8:10, 8:10, 8:10] = 2
    affine = np.diag([2., 3., 4., 1.])
    volume = ImageVolume(data, affine, kind="label")
    largest = separate_components(volume, organ_type="vessels")
    assert np.count_nonzero(largest.data) == 64
    assert np.array_equal(largest.affine, affine)
    assert np.array_equal(volume.data, data)
    all_components = separate_components(volume, organ_type="muscles")
    assert set(np.unique(all_components.data)) == {0, 1, 2}
    selected = separate_components(volume, organ_type="ribs", label_ids=[2])
    assert np.count_nonzero(selected.data) == 8
    with pytest.raises(ValueError):
        separate_components(volume, organ_type="lung_lobes", min_volume_mm3=100000)


def test_tissue_delivery_and_failed_batch(tmp_path, monkeypatch):
    data = np.zeros((14, 14, 14), np.uint8)
    data[1:5, 1:5, 1:5] = 1
    data[8:12, 8:12, 8:12] = 2
    source = tmp_path / "mask.nii.gz"
    write_image(ImageVolume(data, np.diag([2., 3., 4., 1.]), kind="label"), source)
    output = tmp_path / "batch"
    manifest = reconstruct_tissues(source, output, source_version="original")
    assert [t["label_id"] for t in manifest["tissues"]] == [1, 2]
    for tissue in manifest["tissues"]:
        assert tissue["volume_mm3"] == pytest.approx(64 * 24)
        assert tissue["quality_check"]["passed"]
        separated = read_image(output / tissue["mask"], kind="label")
        assert set(np.unique(separated.data)) == {0, tissue["label_id"]}
        assert (output / tissue["model"]).is_file()
    with pytest.raises(ValueError, match="empty"):
        reconstruct_tissues(source, tmp_path / "missing", label_ids=[3])
    from backend.algorithms.reconstruction import multi_tissue
    original = multi_tissue.run_reconstruction

    def fail_second(*args, **kwargs):
        if kwargs["label_id"] == 2:
            raise ValueError("injected failure")
        return original(*args, **kwargs)

    monkeypatch.setattr(multi_tissue, "run_reconstruction", fail_second)
    with pytest.raises(ValueError, match="injected"):
        reconstruct_tissues(source, tmp_path / "failed")
    assert not (tmp_path / "failed").exists()
    assert (output / "tissues.json").is_file()


# HTTP coverage uses the same case/task/version contract as the application.
from backend.tests.platform.test_platform import client, upload, segment, wait_task


def test_feature_http_versions_and_downloads(client):
    case, affine = upload(client)
    parent = segment(client, case)
    prefix = f"/api/cases/{case['case_id']}"
    request = {"source_task_id": parent["task_id"]}
    centerline = wait_task(client, client.post(prefix + "/centerline", json={**request, "label_id": 1}))
    assert centerline["status"] == "SUCCESS", centerline
    assert client.get(centerline["result"]["downloads"]["centerline.json"]).json()["source_task_id"] == parent["task_id"]
    tissues = wait_task(client, client.post(prefix + "/tissues", json=request))
    assert tissues["status"] == "SUCCESS", tissues
    for url in tissues["result"]["downloads"].values():
        assert client.get(url).status_code == 200
    before = client.get(prefix).json()
    assert before["segmentation_task_id"] == parent["task_id"]
    assert client.post(prefix + "/tissues", json={**request, "label_ids": [2]}).status_code == 409
    points = [(affine @ [x, y, 0, 1])[:3].tolist() for x, y in [(1, 1), (5, 1), (5, 5), (1, 5)]]
    op = {"op": "polygon", "mode": "add", "label_id": 1, "slice_axis": 2, "vertices_ras_mm": points}
    edited = wait_task(client, client.post(prefix + "/mask-edits", json={**request, "operations": [op]}))
    assert edited["status"] == "SUCCESS", edited
    assert edited["result"]["changed_voxels"] == 25
    current = client.get(prefix).json()
    assert current["segmentation_task_id"] == edited["task_id"]
    assert current["centerline_task_id"] is None and current["tissues_task_id"] is None
    for feature in ("centerline", "tissues", "mask-edits"):
        params = {**request, "label_id": 1} if feature == "centerline" else {**request, "operations": [op]} if feature == "mask-edits" else request
        assert client.post(prefix + "/" + feature, json=params).status_code == 409
    invalid = {**op, "vertices_ras_mm": [points[i] for i in (0, 2, 3, 1)]}
    checked = client.post(prefix + "/mask-edits/validate", json={"source_task_id": edited["task_id"], "operations": [invalid]})
    assert checked.status_code == 422
    assert checked.json()["detail"]["operation_index"] == 0
    assert client.get(prefix).json()["segmentation_task_id"] == edited["task_id"]
    assert client.get(centerline["result"]["downloads"]["centerline.json"]).status_code == 200
    preview = client.get(prefix + "/preview", params={"z": 0, "run": edited["task_id"], "label_id": 1})
    assert preview.status_code == 200
    assert preview.content != client.get(prefix + "/preview", params={"z": 0, "overlay": False}).content


def test_tissue_http_keeps_source_mask_and_preserves_parent(client):
    case, _ = upload(client)
    parent = segment(client, case)
    prefix = f"/api/cases/{case['case_id']}"
    original = client.get(parent["result"]["downloads"]["mask.nii.gz"]).content
    result = wait_task(client, client.post(prefix + "/tissues", json={"source_task_id": parent["task_id"]}))
    assert result["status"] == "SUCCESS", result
    manifest = result["result"]["manifest"]
    assert manifest["method"] == "separate existing labels"
    assert manifest["source_task_id"] == parent["task_id"]
    assert client.get(prefix).json()["segmentation_task_id"] == parent["task_id"]
    assert client.get(parent["result"]["downloads"]["mask.nii.gz"]).content == original
    newer = segment(client, case)
    assert newer["status"] == "SUCCESS"
    assert client.post(prefix + "/tissues", json={"source_task_id": parent["task_id"]}).status_code == 409
