"""Registered AI semantics use explicit test predictions, never downloaded models."""
import json
import sys
from types import ModuleType

import nibabel as nib
import numpy as np
import pytest

from backend.algorithms.volume import ImageVolume, assert_same_grid
from backend.io_formats.images import read_image, write_image
import backend.model_adapters as adapters
from backend.pipeline import run_segmentation
from backend.mask_edit import run_mask_edit


@pytest.fixture
def fake_total(monkeypatch, tmp_path):
    config = ModuleType("totalsegmentator.config")
    config.setup_totalseg = lambda: None
    config.set_config_key = lambda *args: None
    api = ModuleType("totalsegmentator.python_api")
    mapping = ModuleType("totalsegmentator.map_to_binary")
    # Deliberately use IDs unlike the real upstream IDs to test semantic mapping.
    mapping.class_map = {"total": {41: "kidney_left", 17: "kidney_right", 8: "hip_left", 9: "liver"}}
    calls = []

    def predict(source, **kwargs):
        calls.append(kwargs)
        data = np.zeros(source.shape, np.uint8)
        data[1:3, 1:3, 1:3] = 41
        data[5:7, 5:7, 1:3] = 17
        data[1, 5, 2] = 8
        return nib.Nifti1Image(data, source.affine)

    api.totalsegmentator = predict
    parent = ModuleType("totalsegmentator")
    parent.__path__ = []
    for name, module in [("totalsegmentator", parent), ("totalsegmentator.config", config),
                         ("totalsegmentator.python_api", api), ("totalsegmentator.map_to_binary", mapping),
                         ("torch", ModuleType("torch"))]:
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(adapters, "version", lambda name: "2.18.0" if name == "TotalSegmentator" else "unit-test")
    monkeypatch.setenv("TOTALSEG_HOME_DIR", str(tmp_path))
    monkeypatch.setenv("TOTALSEG_WEIGHTS_PATH", str(tmp_path / "nnunet" / "results"))
    for model_id in (297, 298):
        folder = tmp_path / "nnunet" / "results" / f"Dataset{model_id}_test"
        folder.mkdir(parents=True)
        (folder / "checkpoint_final.pth").write_bytes(b"test-only")
    return calls


def ct():
    affine = np.array([[0, -2, 0, 40], [-1, 0, 0, 20], [0, 0, 4, -30], [0, 0, 0, 1.]])
    return ImageVolume(np.zeros((8, 8, 5)), affine, "CT", "HU")


def test_kidneys_are_independent_semantically_mapped_and_no_other_tissue_leaks(fake_total, tmp_path):
    result, provenance = adapters.organs_ai(ct(), cache_dir=tmp_path)
    assert_same_grid(ct(), result)
    assert set(np.unique(result.data)) == {0, 2, 3}
    assert result.data[1, 1, 1] == 2 and result.data[5, 5, 1] == 3
    assert result.data[1, 5, 2] == 0
    assert provenance["label_mapping"]["kidney_left"]["upstream_label"] == 41
    assert provenance["missing_targets"] == []
    assert fake_total[0]["roi_subset"] == ["kidney_left", "kidney_right"]
    assert fake_total[0]["ml"] and fake_total[0]["task"] == "total"


def test_missing_structure_is_recorded_not_fabricated(fake_total, tmp_path):
    result, provenance = adapters.organs_ai(ct(), targets=["liver", "kidney_left"], cache_dir=tmp_path)
    assert not np.any(result.data == 1)
    assert provenance["missing_targets"] == ["liver"]


@pytest.mark.parametrize("targets", [[], ["kidney_left", "kidney_left"], ["nerve"], "kidney_left", [True], [{}]])
def test_unknown_or_ambiguous_targets_rejected_before_inference(targets):
    with pytest.raises(ValueError, match="AI targets"):
        adapters.organs_ai(ct(), targets=targets)


def test_multi_label_pipeline_has_all_stats_and_dictionaries(fake_total, tmp_path):
    source = tmp_path / "source.nii.gz"
    write_image(ct(), source)
    output = tmp_path / "run"
    report = run_segmentation(source, output, modality="CT", method="organs-ai", model_cache=tmp_path)
    assert [(target["label_id"], target["voxel_count"]) for target in report["targets"]] == [(2, 8), (3, 8)]
    assert report["targets"][0]["volume_mm3"] == pytest.approx(64)
    dictionary = json.loads((output / "label.json").read_text())
    assert dictionary["labels"]["2"]["name"] == "kidney_left"
    assert dictionary["labels"]["3"]["name"] == "kidney_right"
    assert set(report["quality"]) == {"2", "3"}
    assert report["segmentation_parameters"]["ai_targets"] == ["kidney_left", "kidney_right"]
    assert_same_grid(ct(), read_image(output / "mask.nii.gz", kind="label"))
    with pytest.raises(FileExistsError):
        run_segmentation(source, output, modality="CT", method="organs-ai", model_cache=tmp_path)


def test_registered_mask_can_be_manually_edited_without_erasing_the_other_kidney(fake_total, tmp_path):
    source = tmp_path / "source.nii.gz"
    write_image(ct(), source)
    parent = tmp_path / "parent"
    original = run_segmentation(source, parent, modality="CT", method="organs-ai", model_cache=tmp_path)
    operation = {"op": "erase", "label_id": 2, "points_ras_mm": [ct().index_to_world([1, 1, 1]).tolist()],
                 "radius_mm": .4, "slice_axis": 2}
    edited = run_mask_edit(parent, tmp_path / "edited", operations=[operation])
    assert edited["targets"][0]["voxel_count"] == 7
    assert edited["targets"][1] == original["targets"][1]
    assert edited["lineage"]["parent_run_id"] == original["run_id"]
    dictionary = json.loads((tmp_path / "edited/label.json").read_text())
    assert dictionary["labels"]["2"]["name"] == "kidney_left"
    assert dictionary["labels"]["3"]["name"] == "kidney_right"


@pytest.mark.parametrize("parameters", [{"keep_components": 1}, {"fill_holes": True}, {"spacing": [1, 1, 1]},
                                        {"lower": 300}, {"max_volume_mm3": 10}, {"min_volume_mm3": 10}])
def test_multi_ai_rejects_custom_processing_instead_of_silently_dropping_tissues(fake_total, tmp_path, parameters):
    source = tmp_path / "source.nii.gz"
    write_image(ct(), source)
    output = tmp_path / "bad"
    with pytest.raises(ValueError):
        run_segmentation(source, output, modality="CT", method="organs-ai", model_cache=tmp_path, **parameters)
    assert not output.exists()
    assert not fake_total


def test_registered_ai_still_requires_ct_hu_and_correct_upstream_task(fake_total, tmp_path):
    with pytest.raises(ValueError, match="INPUT_NOT_SUPPORTED"):
        adapters.organs_ai(ImageVolume(ct().data, ct().affine, "MR", "arbitrary"), cache_dir=tmp_path)
    with pytest.raises(RuntimeError, match="label map"):
        adapters.organs_ai(ct(), targets=["femur_right"], cache_dir=tmp_path)


def test_new_lung_vessel_muscle_rib_labels_follow_semantics_not_upstream_numbers(fake_total, tmp_path, monkeypatch):
    mapping = sys.modules["totalsegmentator.map_to_binary"].class_map["total"]
    names = ["lung_lower_lobe_left", "aorta", "iliopsoas_left", "rib_right_12"]
    mapping.update({210 + index: name for index, name in enumerate(names)})

    def predict(source, **kwargs):
        data = np.zeros(source.shape, np.uint8)
        for index in range(4):
            data[index + 1, 2, 2] = 210 + index
        data[6, 6, 2] = 41  # Unrequested kidney must not leak into this output.
        return nib.Nifti1Image(data, source.affine)

    monkeypatch.setattr(sys.modules["totalsegmentator.python_api"], "totalsegmentator", predict)
    result, provenance = adapters.organs_ai(ct(), targets=names, cache_dir=tmp_path)
    assert set(np.unique(result.data)) == {0, 9, 20, 25, 58}
    assert result.data[6, 6, 2] == 0
    assert provenance["requested_targets"] == names and not provenance["missing_targets"]


def test_catalog_preserves_published_label_ids_and_names():
    from backend.ai_catalog import AI_TARGETS, target_catalog
    original = ["liver", "kidney_left", "kidney_right", "hip_left", "hip_right", "femur_left", "femur_right"]
    assert [AI_TARGETS[name]["label_id"] for name in original] == list(range(1, 8))
    assert len({entry["label_id"] for entry in AI_TARGETS.values()}) == len(AI_TARGETS) == 58
    catalog = target_catalog()
    assert not catalog["registration_is_accuracy_validation"]
    assert "tumour" in catalog["unavailable"] and "bile_duct" in catalog["unavailable"]


def test_full_resolution_provenance_includes_every_selected_model_family(fake_total, tmp_path):
    mapping = sys.modules["totalsegmentator.map_to_binary"]
    mapping.class_map_5_parts = {f"part_{i}": {} for i in range(291, 296)}
    mapping.class_map_5_parts["part_291"] = {1: "kidney_left"}
    mapping.class_map_5_parts["part_294"] = {1: "hip_left"}
    mapping.map_taskid_to_partname_ct = {i: f"part_{i}" for i in range(291, 296)}
    for model_id in (291, 294):
        folder = tmp_path / "nnunet/results" / f"Dataset{model_id}_test"
        folder.mkdir(parents=True)
        (folder / "checkpoint_final.pth").write_bytes(b"family-specific-test-only")
    _, provenance = adapters.organs_ai(ct(), targets=["kidney_left", "hip_left"], cache_dir=tmp_path, fast=False)
    assert provenance["weight_model_ids"] == [291, 294, 298]
    assert len(provenance["weights"]) == 3
