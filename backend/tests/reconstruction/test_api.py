"""HTTP integration: same artifacts/quality as the public reconstruction entry."""
import json

import numpy as np
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from backend.algorithms.volume import ImageVolume
from backend.io_formats.images import write_image


def test_reconstruct_http_and_rejection(tmp_path, monkeypatch):
    from backend.app.api.v1 import endpoints
    from backend.app.main import app
    versions = tmp_path / "versions"
    versions.mkdir()
    monkeypatch.setattr(endpoints, "WORKSPACE", tmp_path)
    monkeypatch.setattr(endpoints, "VERSIONS", versions)
    monkeypatch.setattr(endpoints, "STATE_FILE", tmp_path / "platform_state.json")
    source = tmp_path / "mask.nii.gz"
    data = np.zeros((16, 20, 24), dtype=np.uint8)
    data[2:14, 3:18, 5:21] = 2
    write_image(ImageVolume(data, np.diag([2., 3., 1., 1.]), kind="label"), source)
    state = {"input": None, "mesh": None, "report": None,
             "mask": {"id": "v-mask", "path": str(source), "provenance": {"kind": "synthetic"}}}
    endpoints.commit(state)
    with TestClient(app) as client:
        response = client.post("/api/reconstruct?label_id=2")
        assert response.status_code == 200, response.text
        state = endpoints.load_state()
        assert state["mesh"]["coordinate_system"] == "RAS"
        public_mesh = response.json()["data"]["mesh"]
        assert "manifest_path" not in public_mesh
        assert client.get(public_mesh["manifest_url"]).status_code == 200
        high_url = public_mesh["url"].replace("model_mid.stl", "model_high.stl")
        assert client.get(high_url).status_code == 200
        manifest_response = client.get("/api/download_manifest")
        assert manifest_response.status_code == 200
        manifest = manifest_response.json()
        assert manifest["source_version"] == "v-mask"
        assert manifest["label_id"] == 2
        assert manifest["lods"]["mid"]["quality_check"]["passed"]
        report = client.post("/api/report", json={})
        assert report.status_code == 200, report.text
        from docx import Document
        text = "\n".join(p.text for p in Document(endpoints.load_state()["report"]["path"]).paragraphs)
        assert "未检查" in text and "重建误差与处理记录" in text
        previous_mesh = state["mesh"]
        rejected = client.post("/api/reconstruct?label_id=1")
        assert rejected.status_code == 400
        assert endpoints.load_state()["mesh"] == previous_mesh