import csv
import json

import numpy as np
import pytest
from scipy import ndimage

from backend import batch
from backend.algorithms.metrics import evaluate
from backend.algorithms.volume import ImageVolume
from backend.cli import main
from backend.io_formats.images import read_image, write_image


def label(data, affine=None):
    return ImageVolume(data, np.diag([.7, .7, 5, 1]) if affine is None else affine, kind="label")


def save_manifest(path, cases, **kwargs):
    path.write_text(json.dumps({"schema_version": "1.0", "cases": cases, **kwargs}), encoding="utf-8")
    return path


def test_liver_union_includes_tumour_without_mutating_truth():
    truth = np.zeros((8, 8, 8), np.uint8)
    truth[2:4, 2:4, 2:4] = 1
    truth[4:6, 2:4, 2:4] = 2
    prediction = label((truth > 0).astype(np.uint8))
    annotation = label(truth)
    result = evaluate(prediction, annotation, prediction_labels=[1], truth_labels=[1, 2])
    assert result["dice"] == result["iou"] == 1
    assert result["assd_mm"] == result["hd95_mm"] == 0
    assert result["truth_voxels"] == 16
    assert result["truth_labels"] == [1, 2]
    assert evaluate(prediction, annotation)["dice"] == pytest.approx(2 / 3)
    np.testing.assert_array_equal(annotation.data, truth)


@pytest.mark.parametrize("ids", [[], [0], [True], [1, 1], [256], [1.5], "1"])
def test_invalid_label_mapping_rejected(ids):
    empty = label(np.zeros((3, 3, 3)))
    with pytest.raises(ValueError, match="Target labels"):
        evaluate(empty, empty, truth_labels=ids)


@pytest.mark.parametrize("at_border", [False, True])
def test_cropped_distances_match_full_grid_with_anisotropy(at_border):
    a = np.zeros((40, 35, 25), np.uint8)
    b = a.copy()
    start = 0 if at_border else 8
    a[start:start+4, 12:18, 9:15] = 1
    b[start+2:start+8, 12:18, 10:16] = 1
    # A disconnected, distant point must also be included in the crop.
    b[35, 30, 20] = 1
    first, second = label(a), label(b)
    result = evaluate(first, second)
    structure = ndimage.generate_binary_structure(3, 1)
    sa = a.astype(bool) & ~ndimage.binary_erosion(a, structure, border_value=0)
    sb = b.astype(bool) & ~ndimage.binary_erosion(b, structure, border_value=0)
    distances = np.concatenate([ndimage.distance_transform_edt(~sb, sampling=first.spacing)[sa],
                                ndimage.distance_transform_edt(~sa, sampling=first.spacing)[sb]])
    assert result["assd_mm"] == pytest.approx(distances.mean())
    assert result["hd95_mm"] == pytest.approx(np.percentile(distances, 95))


def test_batch_reports_errors_empty_cases_and_macro_denominators(tmp_path, monkeypatch):
    source = tmp_path / "inputs"
    source.mkdir()
    filled = np.ones((3, 3, 3), np.uint8)
    write_image(label(filled), source / "target.nii.gz")
    write_image(label(filled * 0), source / "empty.nii.gz")
    write_image(label(filled, np.eye(4)), source / "wrong_grid.nii.gz")
    cases = [
        {"case_id": "perfect", "prediction": "target.nii.gz", "truth": "target.nii.gz"},
        {"case_id": "absent", "prediction": "empty.nii.gz", "truth": "empty.nii.gz"},
        {"case_id": "missed", "prediction": "empty.nii.gz", "truth": "target.nii.gz"},
        {"case_id": "missing_file", "prediction": "missing.nii.gz", "truth": "target.nii.gz"},
        {"case_id": "grid_mismatch", "prediction": "wrong_grid.nii.gz", "truth": "target.nii.gz"},
    ]
    manifest = save_manifest(source / "cases.json", cases)
    # Paths are relative to the manifest, not the shell's working directory.
    monkeypatch.chdir(tmp_path)
    output = tmp_path / "report"
    report = batch.run_batch(manifest, output)
    assert report["status"] == "completed_with_errors"
    assert report["summary"]["counts"] == {"ok": 1, "one_empty": 1, "both_empty": 1, "error": 2}
    overlap = report["summary"]["metrics"]["dice"]
    assert overlap["count"] == 2
    assert overlap["mean"] == overlap["std"] == .5
    assert overlap["worst_case_id"] == "missed"
    assert report["summary"]["metrics"]["hd95_mm"]["count"] == 1
    assert len(report["cases"][0]["input_sha256"]["truth"]) == 64
    assert "different grids" in report["cases"][-1]["error"]
    saved = json.loads((output / "report.json").read_text(encoding="utf-8"))
    assert saved == report
    with (output / "cases.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 5
    assert rows[1]["dice"] == "" and rows[2]["dice"] == "0.0"
    assert rows[3]["error"].startswith("FileNotFoundError:")
    assert all(row["total_seconds"] >= 0 for row in report["cases"])
    with pytest.raises(FileExistsError):
        batch.run_batch(manifest, output)


@pytest.mark.parametrize("ids", [["same", "SAME"], ["../escape"], ["NUL"], ["a/b"]])
def test_unsafe_or_duplicate_ids_fail_before_output_creation(tmp_path, ids):
    manifest = save_manifest(tmp_path / "cases.json", [
        {"case_id": case_id, "prediction": "p.nii.gz", "truth": "t.nii.gz"} for case_id in ids
    ])
    with pytest.raises(ValueError, match="case_id"):
        batch.run_batch(manifest, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_batch_inference_export_evaluation_and_failure_continuation(tmp_path, monkeypatch):
    truth = np.ones((3, 3, 3), np.uint8)
    truth[1] = 2
    write_image(label(truth), tmp_path / "truth.nii.gz")
    write_image(ImageVolume(truth * 100, np.diag([.7, .7, 5, 1]), "CT", "HU"), tmp_path / "image.nii.gz")
    calls = []

    def fake_inference(image, output, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise RuntimeError("MODEL_NOT_AVAILABLE: test failure")
        output.mkdir(parents=True)
        write_image(label((read_image(image).data > 0).astype(np.uint8)), output / "mask.nii.gz")
        (output / "run.json").write_text('{}')

    monkeypatch.setattr(batch, "run_segmentation", fake_inference)
    manifest = save_manifest(tmp_path / "cases.json", [
        {"case_id": name, "image": "image.nii.gz", "truth": "truth.nii.gz"} for name in ("fails", "succeeds")
    ], truth_labels=[1, 2])
    report = batch.run_batch(manifest, tmp_path / "out", infer_liver=True)
    assert [row["status"] for row in report["cases"]] == ["error", "ok"]
    assert report["cases"][1]["metrics"]["dice"] == 1
    assert report["cases"][0]["inference_seconds"] >= 0
    assert report["cases"][1]["evaluation_seconds"] >= 0
    assert calls[1]["modality"] == "CT" and calls[1]["method"] == "liver-ai"


def test_all_failures_have_null_aggregates_and_cli_nonzero_exit(tmp_path, capsys):
    manifest = save_manifest(tmp_path / "cases.json", [
        {"case_id": "missing", "prediction": "p.nii.gz", "truth": "t.nii.gz"}
    ])
    assert main(["batch-evaluate", str(manifest), "--output", str(tmp_path / "out")]) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["summary"]["evaluated"] == 0
    assert result["summary"]["metrics"]["dice"]["mean"] is None
    assert result["summary"]["metrics"]["dice"]["worst_case_id"] is None


def test_interrupted_batch_keeps_completed_cases(tmp_path, monkeypatch):
    write_image(label(np.ones((3, 3, 3), np.uint8)), tmp_path / "truth.nii.gz")
    manifest = save_manifest(tmp_path / "cases.json", [
        {"case_id": name, "image": "truth.nii.gz", "truth": "truth.nii.gz"} for name in ("first", "second")
    ])
    calls = []

    def interrupted(image, output, **kwargs):
        calls.append(image)
        if len(calls) == 2:
            raise KeyboardInterrupt()
        output.mkdir(parents=True)
        write_image(read_image(image, kind="label"), output / "mask.nii.gz")

    monkeypatch.setattr(batch, "run_segmentation", interrupted)
    with pytest.raises(KeyboardInterrupt):
        batch.run_batch(manifest, tmp_path / "out", infer_liver=True)
    saved = json.loads((tmp_path / "out" / "report.json").read_text(encoding="utf-8"))
    assert saved["status"] == "running"
    assert saved["planned_cases"] == 2 and len(saved["cases"]) == 1
