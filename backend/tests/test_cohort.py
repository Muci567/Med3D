import json

import numpy as np
import pytest

from backend.algorithms.volume import ImageVolume
from backend.cohort import load_cohort, run_cohort
from backend.io_formats.images import write_image


def manifest(tmp_path):
    image = tmp_path / "image.nii.gz"
    truth = np.zeros((6, 6, 6), np.uint8)
    truth[1:4, 1:4, 1:4] = 1
    truth[2, 2, 2] = 2
    pred = np.where(truth > 0, 64, 0).astype(np.uint8)
    write_image(ImageVolume(truth, np.eye(4), kind="label"), tmp_path / "truth.nii.gz")
    write_image(ImageVolume(pred, np.eye(4), kind="label"), tmp_path / "prediction.nii.gz")
    write_image(ImageVolume(np.full(truth.shape, 20), np.eye(4)), image)
    doc = {"schema_version": "2.0", "dataset": {"source": "test-human-study", "license": "test",
           "annotation_origin": "human", "training_overlap": "unknown"},
           "targets": [{"name": "tumour", "prediction_labels": [64], "truth_labels": [2],
                        "anatomical_definition": "Only tumour label 2, exclude liver label 1"}],
           "cases": [{"case_id": "one", "patient_id": "patient_one", "image": str(image),
                      "prediction": "prediction.nii.gz", "truth": {"tumour": "truth.nii.gz"}}]}
    path = tmp_path / "cohort.json"
    path.write_text(json.dumps(doc))
    return path, doc


def test_tumour_metrics_do_not_count_normal_liver(tmp_path):
    path, _ = manifest(tmp_path)
    report = run_cohort(path, tmp_path / "report")
    row = report["rows"][0]
    assert report["status"] == "completed"
    assert row["metrics"]["dice"] == pytest.approx(2 / 28)
    assert row["metrics"]["truth_voxels"] == 1
    assert report["independence"]["training_overlap"] == "unknown"
    assert "not independently certified" in report["independence"]["verification"]
    with pytest.raises(FileExistsError):
        run_cohort(path, tmp_path / "report")


@pytest.mark.parametrize("mutation", ["duplicate_patient", "missing_overlap", "fake_reference", "self_reference", "unproven_split"])
def test_provenance_and_patient_guards(tmp_path, mutation):
    path, doc = manifest(tmp_path)
    if mutation == "duplicate_patient":
        doc["cases"].append({**doc["cases"][0], "case_id": "two"})
    elif mutation == "missing_overlap":
        del doc["dataset"]["training_overlap"]
    elif mutation == "fake_reference":
        doc["dataset"]["annotation_origin"] = "model_prediction"
    elif mutation == "self_reference":
        doc["cases"][0]["truth"]["tumour"] = "prediction.nii.gz"
    else:
        doc["dataset"]["training_overlap"] = "excluded_by_documented_split"
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        load_cohort(path)


def test_duplicate_image_content_not_counted_as_second_patient(tmp_path):
    path, doc = manifest(tmp_path)
    doc["cases"].append({**doc["cases"][0], "case_id": "two", "patient_id": "patient_two"})
    path.write_text(json.dumps(doc))
    report = run_cohort(path, tmp_path / "report")
    assert report["status"] == "completed_with_errors"
    assert report["summary_by_target"]["tumour"]["counts"]["error"] == 1
    assert "Duplicate image" in report["rows"][1]["error"]


def test_missing_prediction_is_an_auditable_failure(tmp_path):
    path, _ = manifest(tmp_path)
    (tmp_path / "prediction.nii.gz").unlink()
    report = run_cohort(path, tmp_path / "report")
    assert report["status"] == "completed_with_errors"
    assert report["rows"][0]["status"] == "error"
    assert report["summary_by_target"]["tumour"]["metrics"]["dice"]["count"] == 0
