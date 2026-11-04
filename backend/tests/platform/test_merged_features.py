"""Cross-member regression: immutable masks/models and scoped analysis."""
from io import BytesIO

import numpy as np
import pytest
import trimesh

from backend.algorithms.mask_edit import apply_mask_edits
from backend.algorithms.volume import ImageVolume
from backend.tests.platform.test_platform import client, upload, segment, wait_task


def test_component_filter_retains_anatomical_ids_and_other_tissues():
    data = np.zeros((12, 12, 12), np.uint8)
    data[1:5, 1:5, 1:5] = 7
    data[9, 9, 9] = 7
    data[8, 8, 8] = 2
    parent = ImageVolume(data, np.diag([2., 3., 4., 1.]), kind="label")
    child = apply_mask_edits(parent, [{"op": "components", "label_id": 7, "keep_components": 1}])
    assert np.count_nonzero(child.data == 7) == 64
    assert child.data[9, 9, 9] == 0 and child.data[8, 8, 8] == 2
    assert np.array_equal(parent.data, data)
    assert child.history[-1]["changed_voxels"] == 1


def test_polygon_rejects_adjacent_backtracking():
    parent = ImageVolume(np.zeros((9, 9, 2), np.uint8), np.eye(4), kind="label")
    with pytest.raises(ValueError, match="overlap"):
        apply_mask_edits(parent, [{"op": "polygon", "label_id": 1, "slice_axis": 2,
                                  "vertices_ras_mm": [[1, 1, 0], [6, 1, 0], [3, 1, 0], [3, 6, 0]]}])


def test_analysis_rejects_cross_case_and_bad_labels(client):
    case, _ = upload(client)
    other, _ = upload(client)
    parent = segment(client, case)
    another = segment(client, other)
    prefix = f"/api/cases/{case['case_id']}"
    assert client.post(prefix + "/centerline", json={"source_task_id": another["task_id"], "label_id": 1}).status_code == 409
    for ids in ([True], [1.5], [1, 1], [0], [256]):
        assert client.post(prefix + "/tissues", json={"source_task_id": parent["task_id"], "label_ids": ids}).status_code == 422
    assert client.get(f"/api/tasks/{parent['task_id']}/files/label_1/not_registered.json").status_code == 404


def test_analysis_failure_preserves_models_and_research_identity(client, monkeypatch):
    case, _ = upload(client)
    parent = segment(client, case)
    prefix = f"/api/cases/{case['case_id']}"
    model = wait_task(client, client.post(prefix + "/reconstruct", json={"source_task_id": parent["task_id"]}))
    store = client.app.state.tasks
    store.tasks[parent["task_id"]]["result"].update(research_only=True, label_scope="test-research", manual_review_required=True)
    centerline = wait_task(client, client.post(prefix + "/centerline", json={"source_task_id": parent["task_id"], "label_id": 1}))
    assert centerline["status"] == "SUCCESS", centerline
    record = client.get(centerline["result"]["downloads"]["centerline.json"]).json()
    assert record["research_only"] and record["label_scope"] == "test-research"
    from backend.algorithms.reconstruction import multi_tissue
    def fail(*args, **kwargs):
        raise RuntimeError("injected tissue failure")
    monkeypatch.setattr(multi_tissue, "run_reconstruction", fail)
    failed = wait_task(client, client.post(prefix + "/tissues", json={"source_task_id": parent["task_id"]}))
    assert failed["status"] == "FAILED"
    current = client.get(prefix).json()
    assert current["segmentation_task_id"] == parent["task_id"]
    assert current["reconstruction_task_id"] == model["task_id"]
    assert not current.get("tissues_task_id")
    assert client.get(f"/api/tasks/{failed['task_id']}/files/tissues.json").status_code == 409


def test_mesh_edit_versions_recheck_and_preserve_mask(client):
    case, _ = upload(client)
    parent = segment(client, case)
    prefix = f"/api/cases/{case['case_id']}"
    model = wait_task(client, client.post(prefix + "/reconstruct", json={"source_task_id": parent["task_id"]}))
    original_mask = client.get(parent["result"]["downloads"]["mask.nii.gz"]).content
    original_stl = client.get(model["result"]["downloads"]["model_mid.stl"]).content
    topology = client.get(f"/api/tasks/{model['task_id']}/topology").json()
    request = {"source_task_id": parent["task_id"], "source_model_task_id": model["task_id"],
               "vertex_indices": list(range(len(topology["vertices_ras_mm"]))), "translation_ras_mm": [1, 2, 3]}
    child = wait_task(client, client.post(prefix + "/mesh-edits", json=request))
    assert child["status"] == "SUCCESS", child
    assert child["result"]["manifest"]["mask_unchanged"]
    assert child["result"]["manifest"]["source_model_task_id"] == model["task_id"]
    edited_stl = client.get(child["result"]["downloads"]["model_mid.stl"]).content
    a = trimesh.load_mesh(BytesIO(original_stl), file_type="stl")
    b = trimesh.load_mesh(BytesIO(edited_stl), file_type="stl")
    np.testing.assert_allclose(b.bounds, a.bounds + [1, 2, 3], atol=1e-4)
    assert client.get(parent["result"]["downloads"]["mask.nii.gz"]).content == original_mask
    assert client.get(model["result"]["downloads"]["model_mid.stl"]).content == original_stl
    assert client.post(prefix + "/mesh-edits", json=request).status_code == 409
    broken = wait_task(client, client.post(prefix + "/mesh-edits", json={
        "source_task_id": parent["task_id"], "source_model_task_id": child["task_id"], "face_indices": [0], "remove_faces": True}))
    assert broken["status"] == "FAILED" and broken["error"]["code"] == "MESH_QUALITY_FAILED"
    assert client.get(prefix).json()["reconstruction_task_id"] == child["task_id"]
    assert client.get(f"/api/tasks/{broken['task_id']}/files/model_mid.stl").status_code == 409
