"""HTTP contract tests for the optional STEP/IGES export adapter."""

import pytest
import trimesh

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

def _client(tmp_path, monkeypatch):
    from backend.app.api.v1 import endpoints
    from backend.app.main import app

    versions = tmp_path / "versions"
    versions.mkdir()
    monkeypatch.setattr(endpoints, "WORKSPACE", tmp_path)
    monkeypatch.setattr(endpoints, "VERSIONS", versions)
    monkeypatch.setattr(endpoints, "STATE_FILE", tmp_path / "state.json")
    mesh_path = tmp_path / "model_mid.stl"
    mesh_path.write_bytes(b"solid placeholder")
    endpoints.commit({
        "input": None,
        "mask": None,
        "report": None,
        "mesh": {"id": "mesh-v1", "path": str(mesh_path)},
    })
    return endpoints, TestClient(app), versions


def test_solid_export_uses_installed_freecad(tmp_path, monkeypatch):
    endpoints, client, versions = _client(tmp_path, monkeypatch)
    # The test environment has FreeCAD 1.1 installed.  Use a real mesh rather
    # than the old placeholder bytes so the adapter cannot publish an empty CAD
    # document.
    mesh_path = tmp_path / "model_mid.stl"
    trimesh.creation.box(extents=[10, 20, 30]).export(mesh_path)
    endpoints.commit({
        "input": None, "mask": None, "report": None,
        "mesh": {"id": "mesh-v1", "path": str(mesh_path)},
    })
    with client:
        response = client.post("/api/export/step", json={"mesh_version": "mesh-v1", "format": "step"})
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"ISO-10303-21")
    assert response.headers["content-disposition"].endswith('filename="model.step"')
    assert list(versions.iterdir())
    assert endpoints.load_state()["mesh"]["id"] == "mesh-v1"


def test_solid_export_rejects_stale_version_and_invalid_format(tmp_path, monkeypatch):
    _, client, versions = _client(tmp_path, monkeypatch)
    with client:
        stale = client.post("/api/export/step", json={"mesh_version": "old", "format": "step"})
        assert stale.status_code == 409
        invalid = client.post("/api/export/step", json={"mesh_version": "mesh-v1", "format": "obj"})
        assert invalid.status_code == 422
    assert not list(versions.iterdir())