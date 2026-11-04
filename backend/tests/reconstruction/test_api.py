"""Member 2 delivery through the shared case-scoped task API."""
from io import BytesIO
from docx import Document
from backend.tests.platform.test_platform import client, upload, segment, wait_task


def test_reconstruct_http_and_rejection(client):
    case, _ = upload(client)
    parent = segment(client, case, label_id=2)
    url = f"/api/cases/{case['case_id']}/reconstruct"
    model = wait_task(client, client.post(url, json={"source_task_id": parent["task_id"], "label_id": 2}))
    assert model["status"] == "SUCCESS", model
    result = model["result"]
    manifest = client.get(result["downloads"]["model_manifest.json"]).json()
    assert manifest == result["manifest"]
    assert manifest["source_version"] == parent["task_id"]
    assert manifest["label_id"] == 2 and manifest["coordinate_system"] == "RAS"
    assert manifest["lods"]["mid"]["quality_check"]["passed"]
    for name in ("model_high.stl", "model_mid.stl", "model_low.stl", "model_raw.stl"):
        assert client.get(result["downloads"][name]).status_code == 200
    report = client.get(result["downloads"]["model_report.docx"])
    text = "\n".join(p.text for p in Document(BytesIO(report.content)).paragraphs)
    assert "未检查" in text and "误差统计" in text
    assert client.post(url, json={"label_id": 1}).status_code == 409
    assert client.get(f"/api/cases/{case['case_id']}").json()["reconstruction_task_id"] == model["task_id"]
