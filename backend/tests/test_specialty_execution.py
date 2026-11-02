import json

import pytest

from scripts import execute_member1_specialty as study


def test_failed_preparation_never_starts_inference_and_keeps_failure(tmp_path, monkeypatch):
    calls = []

    def fail(*args, **kwargs):
        raise OSError("incomplete checkpoint")

    monkeypatch.setattr(study, "prepare", fail)
    monkeypatch.setattr(study, "run", lambda *a, **k: calls.append("inference"))
    output = tmp_path / "results/study"
    with pytest.raises(OSError, match="incomplete checkpoint"):
        study.execute(tmp_path, output, 0)
    assert not calls
    assert not output.exists()
    record = json.loads((tmp_path / "results/study-execution.json").read_text(encoding="utf-8"))
    assert record["status"] == "failed"
    assert "incomplete checkpoint" in record["error"]
    assert record["finished_at_utc"]
    with pytest.raises(FileExistsError):
        study.execute(tmp_path, output, 0)


def test_selected_tracks_prepare_their_dependencies_before_gpu_runner(tmp_path, monkeypatch):
    events = []

    def prepare(workspace, **kwargs):
        events.append(("prepared", kwargs["assets"]))

    def run(workspace, output, gpu, **kwargs):
        assert events[0] == ("prepared", ["model-298", "han-data", "model-775", "model-776"])
        assert kwargs["tracks"] == ("head-glands", "cartilage")
        assert gpu == 1
        events.append("inference")
        return {"status": "completed_with_errors"}

    monkeypatch.setattr(study, "prepare", prepare)
    monkeypatch.setattr(study, "run", run)
    result = study.execute(tmp_path, tmp_path / "results/study", 1)
    assert events[-1] == "inference"
    assert result["status"] == "completed_with_errors"
    assert "finished_at_utc" in result
