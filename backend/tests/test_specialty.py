import json

import nibabel as nib
import numpy as np
import pytest

from backend.algorithms.volume import ImageVolume
from backend.io_formats.images import write_image
from backend.mask_edit import validate_mask_edit
from backend.specialty import SPECIALTY_TARGETS, run_specialty, specialty_ai, validate_targets


@pytest.mark.parametrize("task,targets", [("total", None), ("liver_vessels", ["optic_nerve_left"]),
                                          ("head_glands_cavities", []),
                                          ("head_glands_cavities", ["optic_nerve_left"] * 2)])
def test_rejects_cross_task_or_ambiguous_targets(task, targets):
    with pytest.raises(ValueError):
        validate_targets(task, targets)


def test_specialty_requires_ct_hu_before_importing_model():
    mr = ImageVolume(np.ones((3, 3, 3)), np.eye(4), "MR", "arbitrary", "image")
    with pytest.raises(ValueError, match="CT in HU"):
        specialty_ai(mr, task="head_glands_cavities")


def test_specialty_uses_task_mapping_and_native_geometry(tmp_path, monkeypatch):
    # Upstream optic nerves are 5/6, NOT total IDs or fixed project IDs 59/60.
    import totalsegmentator.python_api
    source = ImageVolume(np.zeros((5, 4, 3)), np.diag([.7, .9, 2., 1]), "CT", "HU", "image")
    prediction = np.zeros(source.data.shape, np.uint8)
    prediction[1, 1, 1], prediction[2, 2, 1], prediction[3, 2, 1] = 5, 6, 7
    calls = []

    def fake(image, **kwargs):
        calls.append(kwargs)
        return nib.Nifti1Image(prediction, image.affine)

    monkeypatch.setattr(totalsegmentator.python_api, "totalsegmentator", fake)
    for identifier in (775, 298):
        weight = tmp_path / f"nnunet/results/Dataset{identifier}_test/fold_0/checkpoint_final.pth"
        weight.parent.mkdir(parents=True)
        weight.write_bytes(b"test-checkpoint")
    mask, provenance = specialty_ai(source, task="head_glands_cavities",
                                     targets=["optic_nerve_left", "optic_nerve_right"], cache_dir=tmp_path)
    assert mask.data[1, 1, 1] == 59 and mask.data[2, 2, 1] == 60
    assert mask.data[3, 2, 1] == 0
    assert provenance["weight_model_ids"] == [775, 298]
    assert calls[0]["task"] == "head_glands_cavities" and calls[0]["fast"] is False
    np.testing.assert_array_equal(mask.affine, source.affine)


def test_negative_tumour_prediction_preserved_and_editable(tmp_path, monkeypatch):
    from backend import specialty
    image = ImageVolume(np.full((5, 5, 5), 20), np.eye(4), "CT", "HU", "image")
    source = tmp_path / "source.nii.gz"
    write_image(image, source)
    monkeypatch.setattr(specialty, "specialty_ai", lambda volume, **kwargs: (
        ImageVolume(np.zeros(volume.data.shape), volume.affine, "CT", "label", "label"), {"task": "liver_vessels"}))
    output = tmp_path / "run"
    report = run_specialty(source, output, task="liver_vessels", targets=["liver_tumor"])
    assert report["status"] == "success" and report["empty_result"] is True
    assert json.loads((output / "label.json").read_text(encoding="utf-8"))["labels"]["64"]["name"] == "liver_tumor"
    # Same manual edit handoff as the earlier total-model outputs.
    result = validate_mask_edit(output, [{"op": "brush", "label_id": 64, "points_ras_mm": [[2, 2, 2]], "radius_mm": 1}])
    assert result["changed_voxels"] > 0
    with pytest.raises(FileExistsError):
        run_specialty(source, output, task="liver_vessels")


def test_specialty_ids_do_not_collide_with_total():
    from backend.ai_catalog import AI_TARGETS
    assert not {t["label_id"] for t in SPECIALTY_TARGETS.values()} & {t["label_id"] for t in AI_TARGETS.values()}
