import copy
import json
import os
from pathlib import Path

import numpy as np
import pytest

from backend.liver_refinement import crop_to_ai_liver, constrain_to_liver, retain_liver_components, paired_scores, choose_development, accept_confirmation


def test_native_liver_crop_preserves_physical_origin_and_uses_mm_padding():
    from backend.algorithms.volume import ImageVolume
    affine = np.diag([1., 2., 5., 1.])
    affine[:3, 3] = [10., 20., 30.]
    data = np.arange(20 ** 3).reshape((20, 20, 20))
    roi = np.zeros_like(data, np.uint8)
    roi[10, 10, 10] = 1
    crop, slices = crop_to_ai_liver(ImageVolume(data, affine), ImageVolume(roi, affine, kind="label"), margin_mm=3)
    assert slices == (slice(7, 14), slice(8, 13), slice(9, 12))
    np.testing.assert_array_equal(crop.data, data[slices])
    np.testing.assert_allclose(crop.affine[:3, 3], [17, 36, 75])


def test_boundary_recovery_respects_anisotropic_mm_and_preserves_edge_structure():
    from backend.liver_refinement import physical_mask_boundary
    mask = np.zeros((9, 9, 9), bool)
    mask[4, 4, 4] = True
    dilated = physical_mask_boundary(mask, [1, 1, 5], operation="dilate", radius_mm=1)
    assert dilated.sum() == 5 and not dilated[:, :, 3].any() and not dilated[:, :, 5].any()
    mask[0, 0, 0] = True
    closed = physical_mask_boundary(mask, [1, 1, 5], operation="close", radius_mm=1)
    assert np.all(closed[mask])
    assert not physical_mask_boundary(np.zeros_like(mask), [1, 1, 5], operation="dilate").any()
    with pytest.raises(ValueError):
        physical_mask_boundary(mask, [0, 1, 5], operation="dilate")


def test_confidence_filter_keeps_small_confident_structure_without_size_cutoff():
    from backend.liver_refinement import retain_confident_components
    foreground = np.full((9, 9, 9), .01, np.float32)
    foreground[1, 1, 1] = .98
    foreground[5:8, 5:8, 5:8] = .7
    probabilities = np.stack([1-foreground, foreground])
    raw = retain_confident_components(probabilities, .5, 0)
    filtered = retain_confident_components(probabilities, .5, .9)
    assert raw.sum() == 28 and filtered.sum() == 1 and filtered[1, 1, 1] == 1
    with pytest.raises(ValueError):
        retain_confident_components(probabilities, .5, float('nan'))


def report(scores):
    return {"rows": [{"case_id": str(i), "status": "ok", "input_sha256": {"image": str(i), "truth": "gt" + str(i)},
                      "metrics": {"dice": score, "prediction_labels": [1], "truth_labels": [2]}}
                     for i, score in enumerate(scores)]}


def test_liver_constraint_uses_physical_spacing_and_does_not_mutate_masks():
    liver = np.zeros((9, 9, 9), bool)
    liver[4, 4, 4] = True
    prediction = np.ones_like(liver)
    result = constrain_to_liver(prediction, liver, [1, 1, 5], margin_mm=3)
    assert result[7, 4, 4] and not result[4, 4, 5]
    assert not result[7, 7, 4]  # Euclidean diagonal exceeds 3 mm.
    assert prediction.all() and liver.sum() == 1
    with pytest.raises(ValueError, match="empty"):
        constrain_to_liver(prediction, np.zeros_like(liver), [1, 1, 1])


def test_component_constraint_keeps_whole_touching_structure_without_size_filter():
    liver, prediction = np.zeros((9, 9, 9), bool), np.zeros((9, 9, 9), bool)
    liver[1, 1, 1] = True
    prediction[1:8, 1, 1] = True
    prediction[7, 7, 7] = True
    result = retain_liver_components(prediction, liver, [1, 1, 5])
    assert result[7, 1, 1] and result.sum() == 7
    assert not result[7, 7, 7] and prediction.sum() == 8


def test_gpu_checks_wait_for_settling_but_remain_bounded(monkeypatch):
    import scripts.run_liver_refinement as runner
    states = iter([RuntimeError("busy"), RuntimeError("busy"), {"uuid": "idle"}])
    waits, events = [], []

    def gpu(_):
        value = next(states)
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(runner, "_gpu", gpu)
    monkeypatch.setattr(runner.time, "sleep", waits.append)
    assert runner.available_gpu(0, lambda name, **kw: events.append(name)) == {"uuid": "idle"}
    assert waits == [2, 2] and events == ["waiting_for_idle_gpu"] * 2
    monkeypatch.setattr(runner, "_gpu", lambda _: (_ for _ in ()).throw(RuntimeError("still busy")))
    with pytest.raises(RuntimeError, match="still busy"):
        runner.available_gpu(0, lambda *a, **kw: None, attempts=2)


def test_development_chooses_worst_case_gain_and_rejects_average_only_gain():
    base = report([.6, .1])
    comparisons = {"average_only": paired_scores(base, report([.9, .09]), ["0", "1"]),
                   "higher_mean": paired_scores(base, report([.95, .2]), ["0", "1"]),
                   "better_worst": paired_scores(base, report([.65, .3]), ["0", "1"])}
    assert choose_development(comparisons) == "better_worst"
    assert choose_development({"only": comparisons["average_only"]}) is None


def test_confirmation_keeps_all_eight_and_rejects_large_individual_drop():
    base = report([.5] * 8)
    comparison = paired_scores(base, report([.6] * 7 + [.41]), list(map(str, range(8))))
    assert accept_confirmation(comparison)
    bad = paired_scores(base, report([.6] * 7 + [.39]), list(map(str, range(8))))
    assert not accept_confirmation(bad)
    failed = report([.6] * 8)
    failed["rows"][7].update(status="error", metrics=None, error="inference failed")
    incomplete = paired_scores(base, failed, list(map(str, range(8))))
    assert not accept_confirmation(incomplete)
    assert incomplete["pairs"][7]["errors"] == ["inference failed"]


def test_empty_prediction_counts_as_zero_dice_instead_of_disappearing():
    after = report([.7, 0])
    after["rows"][1]["status"] = "one_empty"
    comparison = paired_scores(report([.5, .2]), after, ["0", "1"])
    assert comparison["complete"]
    assert comparison["pairs"][1]["dice_delta"] == -.2
    assert choose_development({"negative": comparison}) is None


@pytest.mark.parametrize("mutation", ["truth", "duplicate", "missing"])
def test_pairing_does_not_accept_different_or_missing_patients(mutation):
    base, after = report([.5, .2]), report([.6, .3])
    if mutation == "truth":
        after["rows"][0]["input_sha256"]["truth"] = "other"
    elif mutation == "duplicate":
        after["rows"].append(copy.deepcopy(after["rows"][0]))
    else:
        after["rows"].pop()
    with pytest.raises(ValueError):
        paired_scores(base, after, ["0", "1"])


@pytest.mark.parametrize("mode", ["tta", "tta-logits"])
def test_tta_affects_only_final_model_and_restores_upstream_api(tmp_path, monkeypatch, mode):
    import nibabel as nib
    import totalsegmentator.python_api as api
    import totalsegmentator.nnunet as upstream_nn
    from backend.algorithms.volume import ImageVolume
    from backend.io_formats.images import write_image
    from scripts.infer_liver_candidate import infer

    monkeypatch.setenv("TOTALSEG_HOME_DIR", str(tmp_path))
    image = tmp_path / "ct.nii.gz"
    write_image(ImageVolume(np.full((5, 4, 3), 20), np.eye(4), "CT", "HU", "image"), image)
    for identifier in (8, 298):
        weight = tmp_path / f"cache/nnunet/results/Dataset{identifier:03d}_test/fold_0/checkpoint_final.pth"
        weight.parent.mkdir(parents=True)
        weight.write_bytes(b"test")
    calls = []

    def fake_predict(source, output, identifier, **kwargs):
        calls.append((identifier, kwargs["tta"]))
        raw = np.zeros(source.shape, np.uint8)
        raw[1, 1, 1] = 2
        return nib.Nifti1Image(raw, source.affine)

    def fake_totalseg(source, **kwargs):
        assert kwargs.get("higher_order_resampling", False) == (mode == "tta-logits")
        upstream_nn.nnUNet_predict_image(source, None, 298, tta=False)
        return upstream_nn.nnUNet_predict_image(source, None, 8, tta=False)

    monkeypatch.setattr(upstream_nn, "nnUNet_predict_image", fake_predict)
    monkeypatch.setattr(api, "totalsegmentator", fake_totalseg)
    infer(image, tmp_path / "pred", tmp_path / "cache", "baseline-008", mode=mode, device="cpu")
    assert calls == [(298, False), (8, True)]
    assert upstream_nn.nnUNet_predict_image is fake_predict
    meta = json.loads((tmp_path / "pred/run.json").read_text(encoding="utf-8"))
    assert meta["mode"] == mode and meta["project_label_64_modified"] is False


@pytest.mark.skipif(os.name != "posix", reason="The experiment driver intentionally runs on Linux servers.")
def test_experiment_driver_creates_manifests_and_finishes_without_eligible_candidate(tmp_path, monkeypatch):
    from backend.algorithms.volume import ImageVolume
    from backend.io_formats.images import read_image, write_image
    from backend.model_adapters import sha256_file
    import scripts.run_liver_refinement as runner

    members = []
    for patient in (0, 45):
        for folder in ("imagesTr", "labelsTr"):
            name = f"Task03_Liver/{folder}/liver_{patient}.nii.gz"
            path = tmp_path / "data/msd_liver" / name
            data = np.full((5, 5, 5), patient, np.float32) if folder == "imagesTr" else np.zeros((5, 5, 5), np.uint8)
            if folder == "labelsTr":
                data[2, 2, 2] = 2
            write_image(ImageVolume(data, np.eye(4), "CT", "HU" if folder == "imagesTr" else "label",
                                    "image" if folder == "imagesTr" else "label"), path)
            members.append({"name": name, "sha256": sha256_file(path)})
    source = tmp_path / "sources.json"
    source.write_text(json.dumps({"members": members, "upstream": "public fixture", "license": "test"}))
    monkeypatch.setattr(runner, "SOURCES", source)
    monkeypatch.setattr(runner, "_gpu", lambda _: {"uuid": "test-device"})

    def child(command, root, environment, log):
        roi = "--roi-output" in command
        destination = Path(command[command.index("--roi-output" if roi else "--output") + 1])
        image = Path(command[command.index("--roi-image" if roi else "--image") + 1])
        volume = read_image(image, modality="CT")
        mask = np.ones(volume.data.shape, np.uint8) if roi else np.zeros(volume.data.shape, np.uint8)
        mask[2, 2, 2] = 1
        destination.mkdir(parents=True)
        write_image(ImageVolume(mask, volume.affine, "CT", "label", "label"), destination / "mask.nii.gz")
        (destination / "run.json").write_text('{}')
        log.write_text("mock inference")
        return 0

    monkeypatch.setattr(runner, "_run_child", child)
    plan = Path(runner.__file__).parents[1] / "docs/experiments/optimization/OPT-LIVER-002-plan.json"
    output = tmp_path / "results/attempt"
    result = runner.run(tmp_path, output, plan, 0)
    assert result["status"] == "completed" and result["selected"] is None
    assert not result["course_demonstration_criterion_met"]
    assert len(list((output / "manifests").glob("*.json"))) == 20
    events = [json.loads(line) for line in (output / "events.jsonl").read_text().splitlines()]
    assert events[-1]["event"] == "finished"
    assert not (output / "evaluation/confirmation").exists()


def test_foreground_threshold_native_grid_monotonic_and_invalid():
    from backend.liver_refinement import threshold_foreground
    foreground = np.array([.1, .5, .6, .9], dtype=np.float32).reshape(1, 2, 2)
    probabilities = np.stack([1 - foreground, foreground])
    low = threshold_foreground(probabilities, .25)
    half = threshold_foreground(probabilities, .5)
    high = threshold_foreground(probabilities, .75)
    assert low.shape == foreground.shape and low.dtype == np.uint8
    assert half.ravel().tolist() == [0, 0, 1, 1]
    assert np.all(high <= half) and np.all(half <= low)
    for invalid in (0, 1, float('nan')):
        with pytest.raises(ValueError):
            threshold_foreground(probabilities, invalid)
    bad = probabilities.copy()
    bad[0, 0, 0, 0] = float('nan')
    with pytest.raises(ValueError):
        threshold_foreground(bad, .5)
