"""HTTP integration tests execute real image, segmentation and STL algorithms."""
from io import BytesIO
import hashlib
import json
from threading import Event
import time

from docx import Document
from fastapi.testclient import TestClient
import nibabel as nib
import numpy as np
from PIL import Image
import pytest
import trimesh

from backend.algorithms.volume import ImageVolume
from backend.app.main import create_app
from backend.app.tasks.manager import save_json
from backend.tests.test_dicom import make_series


def image_bytes(*, reflect=False):
    data = np.zeros((24, 20, 16), dtype=np.float32)
    data[5:15, 4:14, 3:12] = 500
    angle = np.deg2rad(30)
    affine = np.eye(4)
    affine[:3, :3] = np.array([[np.cos(angle), -np.sin(angle), 0], [np.sin(angle), np.cos(angle), 0], [0, 0, 1]]) @ np.diag([-2 if reflect else 2, 1.5, 3])
    affine[:3, 3] = [-30, 40, 12]
    image = nib.Nifti1Image(data, affine)
    image.header.set_xyzt_units("mm")
    return image.to_bytes(), affine


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "workspace", tmp_path / "models")) as test_client:
        yield test_client


def upload(client, *, reflect=False, modality="CT"):
    data, affine = image_bytes(reflect=reflect)
    response = client.post("/api/cases", files=[("files", ("中文影像.nii", data))], data={"modality": modality})
    assert response.status_code == 201, response.text
    return response.json(), affine


def wait_task(client, response):
    assert response.status_code == 202, response.text
    task_id = response.json()["task_id"]
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        task = client.get(f"/api/tasks/{task_id}").json()
        if task["status"] not in {"PENDING", "RUNNING"}:
            return task
        time.sleep(0.02)
    pytest.fail(f"Task {task_id} did not finish")


def segment(client, case, **parameters):
    return wait_task(client, client.post(f"/api/cases/{case['case_id']}/segment", json={"method": "threshold", "lower": 300, "upper": 800, **parameters}))


@pytest.mark.parametrize("reflect", [False, True])
def test_full_http_pipeline_preserves_geometry_and_downloads(client, tmp_path, reflect):
    case, affine = upload(client, reflect=reflect)
    case_id = case["case_id"]
    assert client.post(f"/api/cases/{case_id}/reconstruct", json={}).status_code == 409
    segmentation = segment(client, case, label_id=7)
    assert segmentation["status"] == "SUCCESS", segmentation
    result = segmentation["result"]
    assert result["target"]["label_id"] == 7
    assert result["target"]["voxel_count"] == 900
    assert result["preview_z"] == 7
    assert result["target"]["volume_ml"] == pytest.approx(8.1)
    mask_file = tmp_path / "mask.nii.gz"
    mask_file.write_bytes(client.get(result["downloads"]["mask.nii.gz"]).content)
    restored = nib.load(mask_file)
    np.testing.assert_allclose(restored.affine, affine, atol=1e-5)
    assert set(np.unique(restored.get_fdata())) == {0, 7}
    raw = client.get(f"/api/cases/{case_id}/preview?z=7&overlay=false")
    overlay = client.get(f"/api/cases/{case_id}/preview?z=7&overlay=true")
    assert raw.status_code == overlay.status_code == 200
    assert raw.content != overlay.content
    assert Image.open(BytesIO(overlay.content)).size == (48, 30)
    assert client.get(f"/api/cases/{case_id}/preview?z=16").status_code == 422
    reconstruction = wait_task(client, client.post(f"/api/cases/{case_id}/reconstruct", json={"smoothing_iterations": 10, "mid_faces": 400, "low_faces": 200}))
    assert reconstruction["status"] == "SUCCESS", reconstruction
    manifest = reconstruction["result"]["manifest"]
    assert (manifest["coordinate_system"], manifest["unit"], manifest["label_id"]) == ("RAS", "mm", 7)
    assert manifest["source_voxel_volume_mm3"] == pytest.approx(8100)
    assert manifest["lods"]["low"]["n_faces"] <= 200
    for level, info in manifest["lods"].items():
        response = client.get(reconstruction["result"]["downloads"][info["file"]])
        mesh = trimesh.load_mesh(BytesIO(response.content), file_type="stl", process=True)
        assert mesh.is_watertight and mesh.is_winding_consistent
        np.testing.assert_allclose(mesh.bounds, info["bounds_ras_mm"])
        assert mesh.volume == pytest.approx(info["volume_mm3"])
        assert info["quality_check"]["details"]["has_self_intersection"] is None
    report = client.get(reconstruction["result"]["downloads"][manifest["report_file"]])
    document = Document(BytesIO(report.content))
    text = "\n".join(p.text for p in document.paragraphs)
    assert case_id in text and "CT" in text and "分割体素体积" in text
    downloaded_manifest = client.get(reconstruction["result"]["downloads"]["model_manifest.json"])
    assert downloaded_manifest.json() == manifest
    assert client.get(f"/api/tasks/{reconstruction['task_id']}/files/task.json").status_code == 404
    # Re-running segmentation must detach the previous mesh, retaining its historical files.
    again = segment(client, case)
    assert again["status"] == "SUCCESS"
    current = client.get(f"/api/cases/{case_id}").json()
    assert current["reconstruction_task_id"] is None
    assert current["segmentation_task_id"] == again["task_id"]


def test_cases_are_isolated_and_persist_after_restart(tmp_path):
    root = tmp_path / "workspace"
    with TestClient(create_app(root)) as client:
        first, _ = upload(client)
        second, _ = upload(client)
        task = segment(client, first)
        assert task["status"] == "SUCCESS"
        assert client.get(f"/api/cases/{second['case_id']}").json()["segmentation_task_id"] is None
    with TestClient(create_app(root)) as client:
        assert len(client.get("/api/cases").json()["cases"]) == 2
        assert client.get(f"/api/cases/{first['case_id']}").json()["segmentation_task_id"] == task["task_id"]
        assert client.get(task["result"]["downloads"]["run.json"]).status_code == 200


def test_failed_tasks_release_case_and_do_not_publish_success(client):
    case, _ = upload(client)
    failed = segment(client, case, lower=900, upper=1000)
    assert failed["status"] == "FAILED" and "EMPTY_RESULT" in failed["error"]["message"]
    current = client.get(f"/api/cases/{case['case_id']}").json()
    assert current["active_task_id"] is None
    assert current["latest_task_id"] == failed["task_id"]
    assert current["segmentation_task_id"] is None
    assert client.get(f"/api/tasks/{failed['task_id']}/files/mask.nii.gz").status_code == 409
    assert segment(client, case)["status"] == "SUCCESS"


def test_failed_nonmanifold_surface_can_be_observed_but_not_exported(client):
    # Real marching-cubes ambiguity: no mocked mesh or quality result.
    binary = np.array([
        [[0, 0, 0], [1, 0, 0], [0, 0, 1]],
        [[0, 0, 0], [0, 1, 1], [1, 0, 1]],
        [[0, 1, 0], [1, 0, 1], [0, 0, 1]],
    ], dtype=np.float32)
    affine = np.diag([-2., 3., 4., 1.])
    affine[:3, 3] = [30, -40, 100]
    image = nib.Nifti1Image(binary * 500, affine)
    image.header.set_xyzt_units("mm")
    uploaded = client.post('/api/cases', files=[('files', ('ambiguous.nii', image.to_bytes()))], data={'modality': 'CT'})
    assert uploaded.status_code == 201
    case = uploaded.json()
    segmentation = segment(client, case)
    assert segmentation['status'] == 'SUCCESS'
    mask = client.app.state.tasks.task_dir(segmentation['task_id']) / 'result/mask.nii.gz'
    original_hash = hashlib.sha256(mask.read_bytes()).hexdigest()
    failed = wait_task(client, client.post(f"/api/cases/{case['case_id']}/reconstruct", json={'smoothing_iterations': 0}))
    assert failed['status'] == 'FAILED'
    assert failed['error']['code'] == 'MESH_QUALITY_FAILED'
    url = f"/api/tasks/{failed['task_id']}/surface-preview"
    response = client.get(url)
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview['preview_only'] and not preview['export_allowed']
    assert not preview['quality_check']['passed']
    assert not preview['quality_check']['details']['is_edge_manifold']
    assert preview['source_task_id'] == segmentation['task_id']
    assert preview['processing']['source_mask_sha256'] == original_hash
    assert (preview['coordinate_system'], preview['unit']) == ('RAS', 'mm')
    observed = trimesh.Trimesh(np.array(preview['positions']).reshape(-1, 3), np.array(preview['indices']).reshape(-1, 3), process=False)
    indices = observed.vertices @ np.linalg.inv(affine)[:3, :3].T + np.linalg.inv(affine)[:3, 3]
    np.testing.assert_allclose(indices.min(axis=0), [-.5, -.5, -.5])
    np.testing.assert_allclose(indices.max(axis=0), [2.5, 2.5, 2.5])
    for name in ['model_high.stl', 'model_manifest.json', 'model_report.docx']:
        assert client.get(f"/api/tasks/{failed['task_id']}/files/{name}").status_code == 409
    assert not (client.app.state.tasks.task_dir(failed['task_id']) / 'result/model_manifest.json').exists()
    assert hashlib.sha256(mask.read_bytes()).hexdigest() == original_hash
    assert client.get(f"/api/tasks/{segmentation['task_id']}/surface-preview").status_code == 409
    # A newer segmentation must not change the historical preview's source.
    again = segment(client, case)
    assert again['status'] == 'SUCCESS'
    assert client.get(url).json()['source_task_id'] == segmentation['task_id']
    other_case, _ = upload(client)
    other_segmentation = segment(client, other_case)
    store = client.app.state.tasks
    with store.lock:
        store.tasks[failed['task_id']]['source_task_id'] = other_segmentation['task_id']
    assert client.get(url).status_code == 409


def test_same_case_cannot_run_two_tasks(client, monkeypatch):
    from backend.app.tasks import manager
    original = manager.segment_case
    entered, release = Event(), Event()

    def blocked(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return original(*args, **kwargs)

    monkeypatch.setattr(manager, "segment_case", blocked)
    case, _ = upload(client)
    parameters = {"method": "threshold", "lower": 300, "upper": 800}
    first = client.post(f"/api/cases/{case['case_id']}/segment", json=parameters)
    try:
        assert entered.wait(10)
        assert client.post(f"/api/cases/{case['case_id']}/segment", json=parameters).status_code == 409
        assert client.get("/api/health").status_code == 200
    finally:
        release.set()
    assert wait_task(client, first)["status"] == "SUCCESS"


def test_ai_calls_member_one_adapter_without_threshold_fallback(client, monkeypatch):
    from backend import model_adapters
    calls = []

    def model(volume, **kwargs):
        calls.append(kwargs)
        return ImageVolume((volume.data == 500).astype(np.uint8), volume.affine, "CT", "label", "label"), {"adapter": "TEST_DOUBLE"}

    monkeypatch.setattr(model_adapters, "liver_ai", model)
    case, _ = upload(client)
    task = wait_task(client, client.post(f"/api/cases/{case['case_id']}/segment", json={"method": "liver-ai"}))
    assert task["status"] == "SUCCESS"
    assert calls and calls[0]["device"] == "cpu"
    assert task["result"]["method"] == "liver-ai"
    assert task["result"]["target"]["name"] == "liver"
    assert task["result"]["model"]["adapter"] == "TEST_DOUBLE"

    def missing(*args, **kwargs):
        raise RuntimeError("MODEL_NOT_AVAILABLE: test missing weights")

    monkeypatch.setattr(model_adapters, "liver_ai", missing)
    failed = wait_task(client, client.post(f"/api/cases/{case['case_id']}/segment", json={"method": "liver-ai"}))
    assert failed["status"] == "FAILED"
    assert failed["error"]["code"] == "MODEL_NOT_AVAILABLE"


def test_region_grow_uses_world_coordinate_seed(client):
    case, affine = upload(client)
    point = (affine @ [8, 8, 8, 1])[:3].tolist()
    task = wait_task(client, client.post(f"/api/cases/{case['case_id']}/segment", json={"method": "region-grow", "lower": 300, "upper": 800, "seeds_ras_mm": [point]}))
    assert task["status"] == "SUCCESS" and task["result"]["target"]["voxel_count"] == 900


def test_region_grow_http_contract_records_all_world_parameters(client):
    case, affine = upload(client)
    point = (affine @ [8, 8, 8, 1])[:3].tolist()
    parameters = {
        "method": "region-grow", "lower": 300, "upper": 800,
        "seeds_ras_mm": [point], "exclude_seeds_ras_mm": [],
        "connectivity": 3, "max_volume_mm3": 10000,
    }
    task = wait_task(client, client.post(f"/api/cases/{case['case_id']}/segment", json=parameters))
    assert task["status"] == "SUCCESS", task
    assert {key: task["parameters"][key] for key in parameters} == parameters
    run = client.get(task["result"]["downloads"]["run.json"])
    assert run.status_code == 200
    recorded = run.json()["segmentation_parameters"]
    assert recorded["exclude_seeds_ras_mm"] == []
    assert recorded["connectivity"] == 3
    assert recorded["max_volume_mm3"] == 10000


@pytest.mark.parametrize("parameters", [
    {"method": "nnunet"}, {"method": "threshold"},
    {"method": "threshold", "lower": 10, "upper": -1},
    {"method": "region-grow", "lower": 0, "upper": 1},
    {"method": "liver-ai", "lower": 1}, {"method": "liver-ai", "label_id": 2},
    {"method": "threshold", "lower": 0, "upper": 1, "connectivity": 2},
    {"method": "threshold", "lower": 0, "upper": 1, "max_volume_mm3": 10},
    {"method": "liver-ai", "exclude_seeds_ras_mm": [[0, 0, 0]]},
    {"method": "region-grow", "lower": 0, "upper": 1, "connectivity": 4},
])
def test_invalid_segmentation_parameters_rejected(client, parameters):
    case, _ = upload(client)
    assert client.post(f"/api/cases/{case['case_id']}/segment", json=parameters).status_code == 422


def test_malformed_upload_and_unknown_case(client, tmp_path):
    response = client.post("/api/cases", files=[("files", ("bad.nii", b"not an image"))])
    assert response.status_code == 422
    assert client.get("/api/cases").json()["cases"] == []
    assert client.get("/api/cases/not-a-case").status_code == 404
    assert client.post("/api/cases/not-a-case/segment", json={}).status_code == 404
    case, _ = upload(client, modality="MR")
    assert client.post(f"/api/cases/{case['case_id']}/segment", json={"method": "liver-ai"}).status_code == 409
    assert client.get(f"/api/cases/{case['case_id']}/preview?window_width=0").status_code == 422


def test_dicom_upload_uses_member_one_geometry_and_hu_reader(client, tmp_path):
    source = tmp_path / "dicom"
    make_series(source)
    files = [("files", (f"../../{path.name}", path.read_bytes())) for path in source.glob("*.dcm")]
    response = client.post("/api/cases", files=files, data={"upload_type": "dicom"})
    assert response.status_code == 201, response.text
    case = response.json()
    assert case["geometry"]["shape"] == [4, 3, 3]
    np.testing.assert_allclose(case["geometry"]["spacing"], [.8, .7, 5])
    assert case["geometry"]["origin"] == [-12, -23, 0]
    assert case["geometry"]["intensity_unit"] == "HU"
    assert "SECRET_PATIENT_ID" not in json.dumps(case)
    task = segment(client, case, lower=-810, upper=-790)
    assert task["status"] == "SUCCESS"


def test_interrupted_tasks_are_failed_on_restart(tmp_path):
    root = tmp_path / "workspace"
    with TestClient(create_app(root)) as client:
        case, _ = upload(client)
    case["active_task_id"] = case["latest_task_id"] = "interrupted"
    save_json(root / "cases" / case["case_id"] / "case.json", case)
    save_json(root / "tasks/interrupted/task.json", {"task_id": "interrupted", "case_id": case["case_id"], "status": "RUNNING", "result": None})
    with TestClient(create_app(root)) as client:
        task = client.get("/api/tasks/interrupted").json()
        assert task["status"] == "FAILED" and task["error"]["code"] == "WORKER_RESTARTED"
        assert client.get(f"/api/cases/{case['case_id']}").json()["active_task_id"] is None
        assert segment(client, case)["status"] == "SUCCESS"
