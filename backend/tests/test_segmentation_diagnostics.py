import json

import numpy as np
import pytest

from backend.algorithms.segmentation_diagnostics import diagnose_segmentation, mask_quality
from backend.algorithms.volume import ImageVolume
from backend.io_formats.images import write_image
from backend.model_adapters import sha256_file
from scripts.analyze_liver_validation import analyze


def label(data, affine=None):
    return ImageVolume(data, np.diag([2, 3, 5, 1]) if affine is None else affine, kind="label")


def test_false_negative_positive_and_tumour_coverage_in_physical_units():
    truth = np.zeros((8, 8, 8), np.uint8)
    truth[2:4, 2:4, 2:4] = 1  # 8 target voxels.
    truth[3, 3, 3] = 2
    pred = truth > 0
    pred[3, 3, 3] = False
    pred[5, 5, 5] = True
    result = diagnose_segmentation(label(pred.astype(np.uint8)), label(truth), truth_labels=[1, 2])
    overlap = result["overlap"]
    assert overlap["tp_voxels"] == 7 and overlap["fp_voxels"] == overlap["fn_voxels"] == 1
    assert overlap["precision"] == overlap["recall"] == overlap["dice"] == 7 / 8
    assert overlap["false_negative_ml"] == overlap["false_positive_ml"] == pytest.approx(.03)
    assert overlap["relative_volume_error"] == 0
    assert result["reference_label_coverage"]["2"]["coverage_fraction"] == 0
    assert result["worst_fn_slices"]["z"][0]["index"] == 3
    assert result["worst_fn_slices"]["z"][0]["false_negative_ml"] == pytest.approx(.03)


def test_prediction_only_quality_uses_six_neighbours_and_reports_boundary():
    data = np.zeros((5, 5, 5), np.uint8)
    data[0, 0, 0] = data[1, 1, 1] = 1
    quality = mask_quality(label(data))
    assert quality["component_count"] == 2
    assert quality["largest_component_fraction"] == .5
    assert quality["outside_largest_component_ml"] == pytest.approx(.03)
    assert quality["boundary_faces"] == ["x_min", "y_min", "z_min"]
    assert quality["review_flags"] == ["multiple_components", "touches_image_boundary"]


def test_hole_filling_counterfactual_distinguishes_recovered_target_and_new_false_positives():
    pred = np.zeros((7, 7, 7), np.uint8)
    pred[1:6, 1:6, 1:6] = 1
    truth = pred.copy()
    pred[3, 3, 3] = 0
    result = diagnose_segmentation(label(pred), label(truth))
    filled = result["postprocessing_counterfactuals"]["fill_holes"]
    assert filled["dice"] == 1 and filled["fraction_of_fn_recovered"] == 1
    assert filled["recovered_fn_ml"] == pytest.approx(.03)
    assert filled["added_fp_ml"] == 0
    # The same hole can be real background; filling it then reduces Dice.
    result = diagnose_segmentation(label(pred), label(pred))
    filled = result["postprocessing_counterfactuals"]["fill_holes"]
    assert filled["dice"] < 1 and filled["added_fp_ml"] == pytest.approx(.03)
    assert pred[3, 3, 3] == 0


def test_keep_largest_can_remove_valid_disconnected_anatomy():
    data = np.zeros((8, 8, 8), np.uint8)
    data[1:3, 1:3, 1:3] = 1
    data[6, 6, 6] = 1
    result = diagnose_segmentation(label(data), label(data))
    largest = result["postprocessing_counterfactuals"]["keep_largest"]
    assert largest["removed_tp_ml"] == pytest.approx(.03)
    assert largest["removed_fp_ml"] == 0
    assert largest["dice"] == pytest.approx(16 / 17)


def test_empty_target_has_no_spurious_components_full_grid_or_perfect_score():
    empty = label(np.zeros((3, 3, 3), np.uint8))
    result = diagnose_segmentation(empty, empty)
    assert result["prediction_quality"]["review_flags"] == ["empty_target"]
    assert result["prediction_quality"]["component_count"] == 0
    assert result["overlap"]["dice"] is None
    assert result["postprocessing_counterfactuals"]["keep_largest"]["dice"] is None
    assert result["postprocessing_counterfactuals"]["fill_holes"]["dice"] is None
    assert result["slice_profiles"]["z"] == []


def test_diagnostics_reject_nonlabels_and_mismatched_grids():
    data = np.ones((3, 3, 3), np.uint8)
    with pytest.raises(ValueError, match="different grids"):
        diagnose_segmentation(label(data), label(data, np.eye(4)))
    with pytest.raises(ValueError, match="label"):
        mask_quality(ImageVolume(data, np.eye(4)))


def test_analysis_keeps_failures_rejects_changed_files_and_does_not_overwrite(tmp_path):
    data = np.ones((3, 3, 3), np.uint8)
    target = tmp_path / "target.nii.gz"
    changed = tmp_path / "changed.nii.gz"
    write_image(label(data), target)
    write_image(label(data), changed)
    digest = sha256_file(target)
    case = {"status": "ok", "prediction": str(target), "truth": str(target), "error": None,
            "input_sha256": {"prediction": digest, "truth": digest}}
    cases = [{**case, "case_id": "valid"},
             {**case, "case_id": "changed", "prediction": str(changed)},
             {"case_id": "failed", "status": "error", "error": "original inference failed"}]
    write_image(label(data * 0), changed)
    report = tmp_path / "report.json"
    report.write_text(json.dumps({"schema_version": "1.0", "status": "completed_with_errors",
                                 "prediction_labels": [1], "truth_labels": [1], "cases": cases}), encoding="utf-8")
    output = tmp_path / "analysis"
    result = analyze(report, output)
    assert [row["status"] for row in result["cases"]] == ["ok", "error", "source_error"]
    assert "hash differs" in result["cases"][1]["error"]
    assert result["summary"]["analyzed"] == 1 and result["summary"]["source_errors"] == 1
    assert result["summary"]["analysis_errors"] == 1
    assert result["status"] == "completed_with_errors"
    assert (output / "diagnostics.csv").exists()
    assert sha256_file(target) == digest
    with pytest.raises(FileExistsError):
        analyze(report, output)
    with pytest.raises(ValueError, match="absent"):
        analyze(report, tmp_path / "missing", preview_cases=["unknown"])
