"""HTTP regression tests for centerline path publication and version safety."""

import numpy as np
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from backend.algorithms.volume import ImageVolume
from backend.io_formats.images import write_image


def _install_mask(endpoints, tmp_path, data, mask_id="mask-v1"):
    source = tmp_path / f"{mask_id}.nii.gz"
    write_image(ImageVolume(data, np.eye(4), kind="label"), source)
    endpoints.commit({
        "input": None,
        "mesh": None,
        "report": None,
        "mask": {"id": mask_id, "path": str(source), "provenance": {"kind": "synthetic"}},
    })
    return source


def _client_context(tmp_path, monkeypatch, data, mask_id="mask-v1"):
    from backend.app.api.v1 import endpoints
    from backend.app.main import app

    versions = tmp_path / "versions"
    versions.mkdir()
    monkeypatch.setattr(endpoints, "WORKSPACE", tmp_path)
    monkeypatch.setattr(endpoints, "VERSIONS", versions)
    monkeypatch.setattr(endpoints, "STATE_FILE", tmp_path / "platform_state.json")
    _install_mask(endpoints, tmp_path, data, mask_id)
    return endpoints, TestClient(app), versions


def test_path_api_publishes_json_csv_and_keeps_previous_version(tmp_path, monkeypatch):
    data = np.zeros((12, 12, 16), dtype=np.uint8)
    data[5, 5, 1:15] = 1
    endpoints, client, versions = _client_context(tmp_path, monkeypatch, data)
    with client:
        response = client.post("/api/centerline/path", json={"mask_version": "mask-v1"})
        assert response.status_code == 200, response.text
        payload = response.json()["data"]
        assert payload["mask_version"] == "mask-v1"
        assert client.get(payload["url"]).status_code == 200
        assert client.get(payload["csv_url"]).status_code == 200
        first_version = payload["version"]

        response = client.post("/api/centerline/path", json={"mask_version": "mask-v1"})
        assert response.status_code == 200, response.text
        second_version = response.json()["data"]["version"]
        assert second_version != first_version
        assert (versions / first_version / "centerline_path.json").is_file()
        assert endpoints.load_state()["centerline_path"]["id"] == second_version


def test_path_api_rejects_stale_mask_and_invalid_seed_without_version(tmp_path, monkeypatch):
    data = np.zeros((12, 12, 16), dtype=np.uint8)
    data[5, 5, 1:15] = 1
    _, client, versions = _client_context(tmp_path, monkeypatch, data)
    with client:
        before = {entry.name for entry in versions.iterdir()}
        stale = client.post("/api/centerline/path", json={"mask_version": "old-mask"})
        assert stale.status_code == 409
        invalid = client.post(
            "/api/centerline/path",
            json={
                "mask_version": "mask-v1",
                "seed_point_ras_mm": [1000, 1000, 1000],
                "target_point_ras_mm": [1001, 1001, 1001],
            },
        )
        assert invalid.status_code == 400
        assert {entry.name for entry in versions.iterdir()} == before


def test_path_api_rejects_disconnected_seed_points(tmp_path, monkeypatch):
    data = np.zeros((20, 20, 20), dtype=np.uint8)
    data[3, 3, 2:6] = 1
    data[15, 15, 12:16] = 1
    _, client, versions = _client_context(tmp_path, monkeypatch, data)
    with client:
        response = client.post(
            "/api/centerline/path",
            json={
                "mask_version": "mask-v1",
                "keep_components": 2,
                "seed_point_ras_mm": [3, 3, 2],
                "target_point_ras_mm": [15, 15, 12],
            },
        )
        assert response.status_code == 400, response.text
        assert not list(versions.iterdir())