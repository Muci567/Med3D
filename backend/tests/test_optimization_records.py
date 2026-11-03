import copy
import json

import pytest

from backend.experiment_log import ExperimentLog
from scripts.compare_liver_models import compare_reports


def test_experiment_keeps_code_plan_journal_and_write_once_result(tmp_path):
    source = tmp_path / "source"
    (source / "backend").mkdir(parents=True)
    (source / "backend/example.py").write_bytes(b"VERSION = 1\n")
    output = tmp_path / "attempt"
    log = ExperimentLog.create(output, {"id": "test", "purpose": "record negative results"}, source_root=source)
    (source / "backend/example.py").write_bytes(b"VERSION = 2\n")
    assert (output / "code/backend/example.py").read_bytes() == b"VERSION = 1\n"
    log.event("inference_failed", error="GPU unavailable")
    log.finish({"status": "failed", "error": "GPU unavailable"})
    events = [json.loads(line) for line in (output / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [e["event"] for e in events] == ["registered", "inference_failed", "finishing", "finished"]
    assert json.loads((output / "result.json").read_text(encoding="utf-8"))["status"] == "failed"
    with pytest.raises(RuntimeError, match="finished"):
        log.finish({"status": "completed"})
    with pytest.raises(FileExistsError):
        ExperimentLog.create(output, {"id": "replacement"}, source_root=source)


def test_changed_registered_plan_blocks_new_results(tmp_path):
    log = ExperimentLog.create(tmp_path / "attempt", {"id": "first"}, source_root=tmp_path)
    (log.directory / "plan.json").write_text('{"id":"changed after looking at scores"}', encoding="utf-8")
    with pytest.raises(ValueError, match="plan was changed"):
        log.finish({"status": "completed"})
    assert not (log.directory / "result.json").exists()


def reports():
    data = {}
    for variant, scores in (("baseline-008", [.6, .1]), ("candidate-591", [.7, .3])):
        rows = [{"case_id": patient, "status": "ok", "error": None,
                 "input_sha256": {"image": patient + "-ct", "truth": patient + "-human"},
                 "metrics": {"prediction_labels": [1], "truth_labels": [2], "dice": score,
                             "iou": score / (2 - score), "assd_mm": 2., "hd95_mm": 5.}}
                for patient, score in zip(("liver_0", "liver_45"), scores)]
        data[variant] = {"rows": rows}
    return data


def test_comparison_reports_paired_gains_and_distance_tradeoffs():
    data = reports()
    data["candidate-591"]["rows"][0]["metrics"]["hd95_mm"] = 8.
    result = compare_reports(data, ["liver_0", "liver_45"])
    assert result["mean_dice_delta"] == pytest.approx(.15)
    assert result["descriptive_improvement"] is True
    assert result["distance_worsened"]["hd95_mm"] == ["liver_0"]
    assert result["automatic_production_promotion"] is False


@pytest.mark.parametrize("mutation", ["drop_case", "changed_truth", "duplicate_patient"])
def test_comparison_rejects_unpaired_or_mismatched_data(mutation):
    data = reports()
    if mutation == "drop_case":
        data["candidate-591"]["rows"].pop()
    elif mutation == "changed_truth":
        data["candidate-591"]["rows"][0]["input_sha256"]["truth"] = "different human annotation"
    else:
        data["candidate-591"]["rows"].append(copy.deepcopy(data["candidate-591"]["rows"][0]))
    with pytest.raises(ValueError):
        compare_reports(data, ["liver_0", "liver_45"])


def test_failed_case_is_retained_and_prevents_claiming_improvement():
    data = reports()
    data["candidate-591"]["rows"][1].update(status="error", metrics=None, error="missing prediction")
    result = compare_reports(data, ["liver_0", "liver_45"])
    assert len(result["pairs"]) == 2
    assert result["mean_dice_delta"] is None
    assert result["descriptive_improvement"] is False
    assert result["pairs"][1]["errors"] == ["missing prediction"]


def test_average_gain_does_not_hide_an_individual_dice_regression():
    data = reports()
    data["candidate-591"]["rows"][0]["metrics"]["dice"] = .59
    result = compare_reports(data, ["liver_0", "liver_45"])
    assert result["mean_dice_delta"] > 0
    assert result["dice_regressions"] == ["liver_0"]
    assert result["descriptive_improvement"] is False


def test_wrong_truth_label_is_not_accepted_as_tumour_improvement():
    data = reports()
    data["candidate-591"]["rows"][0]["metrics"]["truth_labels"] = [1, 2]
    result = compare_reports(data, ["liver_0", "liver_45"])
    assert result["paired_complete"] is False
    assert result["descriptive_improvement"] is False


@pytest.mark.parametrize("variant", ["baseline-008", "candidate-591"])
def test_experimental_predictions_preserve_native_grid_and_separate_lesion_labels(tmp_path, monkeypatch, variant):
    import nibabel as nib
    import numpy as np
    import totalsegmentator.python_api
    from backend.algorithms.volume import ImageVolume
    from backend.io_formats.images import read_image, write_image
    from scripts.infer_liver_candidate import VARIANTS, infer

    monkeypatch.setenv("TOTALSEG_HOME_DIR", str(tmp_path))
    monkeypatch.setenv("TOTALSEG_WEIGHTS_PATH", str(tmp_path))
    spec = VARIANTS[variant]
    affine = np.diag([.7, .9, 2., 1.])
    image = tmp_path / "ct.nii.gz"
    write_image(ImageVolume(np.full((5, 4, 3), 20), affine, "CT", "HU", "image"), image)
    for identifier in (spec["model_id"], spec["crop_model_id"]):
        weight = tmp_path / f"cache/nnunet/results/Dataset{identifier:03d}_test/fold_0/checkpoint_final.pth"
        weight.parent.mkdir(parents=True)
        weight.write_bytes(b"test-checkpoint")
    raw = np.zeros((5, 4, 3), np.uint8)
    raw[1, 1, 1] = spec["upstream_label"]
    if variant == "baseline-008":
        raw[2, 2, 1] = 1  # Upstream vessel must not become a tumour prediction.

    def fake(source, **kwargs):
        assert kwargs["task"] == spec["task"] and kwargs["fast"] is False
        return nib.Nifti1Image(raw, source.affine)

    monkeypatch.setattr(totalsegmentator.python_api, "totalsegmentator", fake)
    infer(image, tmp_path / "prediction", tmp_path / "cache", variant, device="cpu")
    prediction = read_image(tmp_path / "prediction/mask.nii.gz", kind="label")
    assert int(prediction.data.sum()) == 1
    np.testing.assert_allclose(prediction.affine, affine)
    dictionary = json.loads((tmp_path / "prediction/label.json").read_text(encoding="utf-8"))
    assert dictionary["labels"]["1"]["name"] == spec["upstream_target"]
    assert "64" not in dictionary["labels"]
