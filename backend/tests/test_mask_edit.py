"""Physical brush/fill and immutable edit handoff, including failure protection."""
from copy import deepcopy
import json

import numpy as np
import pytest

from backend.algorithms.mask_edit import apply_mask_edits
from backend.algorithms.volume import ImageVolume, assert_same_grid
from backend.cli import main
from backend.io_formats.images import read_image, write_image
from backend.mask_edit import run_mask_edit
from backend.model_adapters import sha256_file
from backend.pipeline import run_segmentation, volume_digest


def labels(data=None, *, reflect=False):
    angle = np.deg2rad(31)
    affine = np.eye(4)
    affine[:3, :3] = np.array([[np.cos(angle), -np.sin(angle), 0],
                             [np.sin(angle), np.cos(angle), 0], [0, 0, 1]]) @ np.diag([-1 if reflect else 1, 2, 5])
    affine[:3, 3] = [30, -42, 16]
    return ImageVolume(np.zeros((13, 11, 7), np.uint8) if data is None else data, affine, kind="label")


def stroke(volume, indices=((6, 5, 3),), **kwargs):
    return {"op": "brush", "label_id": 1, "radius_mm": 2.1,
            "points_ras_mm": [volume.index_to_world(index).tolist() for index in indices], **kwargs}


@pytest.mark.parametrize("reflect", [False, True])
def test_brush_uses_physical_mm_on_oblique_anisotropic_reflected_grids(reflect):
    original = labels(reflect=reflect)
    edited = apply_mask_edits(original, [stroke(original)])
    # 2.1 mm covers +/-2 x voxels, +/-1 y voxel, no neighbouring z slice.
    expected = np.zeros(original.data.shape, np.uint8)
    expected[4:9, 5, 3] = expected[6, 4:7, 3] = 1
    np.testing.assert_array_equal(edited.data, expected)
    assert not original.data.any()
    assert_same_grid(original, edited)
    assert edited.history[-1]["changed_voxels"] == 7
    assert edited.history[-1]["changed_volume_mm3"] == pytest.approx(70)


def test_stroke_is_continuous_and_slice_axis_means_native_grid_not_world_axial():
    volume = labels()
    # Endpoints much farther apart than diameter; the middle must be painted.
    operation = stroke(volume, indices=((2, 5, 3), (10, 5, 3)), radius_mm=0.6, slice_axis=2)
    edited = apply_mask_edits(volume, [operation])
    assert np.count_nonzero(edited.data) == 9
    assert np.all(edited.data[2:11, 5, 3] == 1)
    large = stroke(volume, radius_mm=8, slice_axis=0)
    edited = apply_mask_edits(volume, [large])
    assert edited.data[6].any() and not edited.data[:6].any() and not edited.data[7:].any()


def test_brush_protects_other_labels_and_erase_only_removes_selected_label():
    data = labels().data.copy()
    data[6, 5, 3] = 2
    volume = labels(data)
    painted = apply_mask_edits(volume, [stroke(volume)])
    assert painted.data[6, 5, 3] == 2
    erased = apply_mask_edits(painted, [stroke(volume, op="erase")])
    np.testing.assert_array_equal(erased.data, volume.data)
    overwritten = apply_mask_edits(volume, [stroke(volume, overwrite=True)])
    assert overwritten.data[6, 5, 3] == 1
    with pytest.raises(ValueError, match="Erase only"):
        apply_mask_edits(volume, [stroke(volume, op="erase", overwrite=True)])


def test_closed_region_fill_in_2d_does_not_leak_into_adjacent_slices():
    data = labels().data.copy()
    data[3:10, 2:9, 3] = 1
    data[4:9, 3:8, 3] = 0
    data[6, 5, 3] = 2  # Another tissue inside the cavity stays protected.
    volume = labels(data)
    operation = {"op": "fill", "label_id": 1, "seed_ras_mm": volume.index_to_world([5, 5, 3]).tolist(),
                 "slice_axis": 2, "max_volume_mm3": 250}
    edited = apply_mask_edits(volume, [operation])
    assert np.count_nonzero(edited.data == 1) == 48
    assert edited.data[6, 5, 3] == 2
    assert not edited.data[:, :, 2].any()
    assert edited.history[-1]["changed_voxels"] == 24
    with pytest.raises(ValueError, match="boundary"):
        apply_mask_edits(volume, [{**operation, "slice_axis": None}])
    with pytest.raises(ValueError, match="max_volume"):
        apply_mask_edits(volume, [{**operation, "max_volume_mm3": 200}])


def test_3d_fill_and_other_tissue_replacement_require_explicit_permission():
    data = np.zeros((9, 9, 9), np.uint8)
    data[2:7, 2:7, 2:7] = 1
    data[3:6, 3:6, 3:6] = 0
    volume = labels(data)
    operation = {"op": "fill", "label_id": 1, "seed_ras_mm": volume.index_to_world([4, 4, 4]).tolist()}
    edited = apply_mask_edits(volume, [operation])
    assert np.count_nonzero(edited.data) == 125
    data[4, 4, 4] = 2
    volume = labels(data)
    with pytest.raises(ValueError, match="another label"):
        apply_mask_edits(volume, [operation])
    assert apply_mask_edits(volume, [{**operation, "overwrite": True}]).data[4, 4, 4] == 1


@pytest.mark.parametrize("bad", [
    {"radius_mm": 0}, {"radius_mm": float("nan")}, {"radius_mm": True},
    {"label_id": True}, {"label_id": 0}, {"label_id": 256}, {"slice_axis": True},
    {"slice_axis": 3}, {"overwrite": "yes"}, {"max_volume_mm3": -1},
    {"max_volume_mm3": True}, {"points_ras_mm": []}, {"points_ras_mm": [[1, 2]]},
    {"points_ras_mm": [[10000, 0, 0]]}, {"radius_m": 2}, {"op": "smooth"},
    {"op": []}, {"points_ras_mm": [{}]},
])
def test_invalid_operations_fail_without_mutating_the_input(bad):
    volume = labels()
    with pytest.raises(ValueError):
        apply_mask_edits(volume, [stroke(volume), stroke(volume, **bad)])
    assert not volume.data.any()
    assert volume.history == ()


def test_cross_slice_stroke_and_volume_limit_are_rejected_atomically():
    volume = labels()
    with pytest.raises(ValueError, match="one native slice"):
        apply_mask_edits(volume, [stroke(volume, indices=((6, 5, 2), (6, 5, 3)), slice_axis=2)])
    with pytest.raises(ValueError, match="max_volume"):
        apply_mask_edits(volume, [stroke(volume, max_volume_mm3=20)])
    assert not volume.data.any()


@pytest.fixture
def parent_run(tmp_path):
    data = np.zeros((13, 11, 7), np.float32)
    data[3:10, 3:8, 2:5] = 500
    geometry = labels()
    source = tmp_path / "source.nii.gz"
    write_image(ImageVolume(data, geometry.affine, "CT", "HU"), source)
    directory = tmp_path / "original"
    run_segmentation(source, directory, modality="CT", lower=300, upper=800, label_name="bone")
    return directory


def test_save_reopen_and_restore_create_children_without_changing_previous_versions(parent_run, tmp_path):
    parent_hashes = {p.name: sha256_file(p) for p in parent_run.iterdir()}
    parent = json.loads((parent_run / "run.json").read_text())
    volume = read_image(parent_run / "mask.nii.gz", kind="label")
    operations = [stroke(volume, op="erase", slice_axis=2)]
    original_operations = deepcopy(operations)
    output = tmp_path / "edited"
    report = run_mask_edit(parent_run, output, operations=operations)
    assert report["lineage"]["parent_run_id"] == parent["run_id"]
    assert report["lineage"]["root_run_id"] == parent["run_id"]
    assert report["changed_voxels"] == 7
    assert report["target"]["voxel_count"] == 105 - 7
    assert operations == original_operations
    saved = read_image(output / "mask.nii.gz", kind="label")
    assert_same_grid(volume, saved)
    assert saved.data[6, 5, 3] == 0
    assert volume_digest(saved) == report["mask_volume_sha256"]
    assert report["result"]["history"][-1]["op"] == "manual_erase"
    assert report["result"]["history"][:-1] == parent["result"]["history"]
    restored = run_mask_edit(output, tmp_path / "restored", restore_run_dir=parent_run)
    assert restored["lineage"]["parent_run_id"] == report["run_id"]
    assert restored["lineage"]["restored_from_run_id"] == parent["run_id"]
    assert restored["mask_volume_sha256"] == parent["mask_volume_sha256"]
    assert restored["target"]["voxel_count"] == 105
    assert parent_hashes == {p.name: sha256_file(p) for p in parent_run.iterdir()}
    assert report["file_sha256"] == {name: sha256_file(output / name) for name in report["file_sha256"]}
    with pytest.raises(FileExistsError):
        run_mask_edit(parent_run, output, operations=operations)
    repainted = run_mask_edit(output, tmp_path / "repainted", operations=[{**operations[0], "op": "brush"}])
    assert repainted["mask_volume_sha256"] == parent["mask_volume_sha256"]
    assert repainted["result"]["history"][-2]["op"] == "manual_erase"
    assert repainted["result"]["history"][-1]["op"] == "manual_brush"


def test_new_tissue_requires_dictionary_and_existing_tissues_survive(parent_run, tmp_path):
    volume = read_image(parent_run / "mask.nii.gz", kind="label")
    operation = stroke(volume, indices=((1, 1, 1),), label_id=2, radius_mm=.4)
    with pytest.raises(ValueError, match="missing IDs"):
        run_mask_edit(parent_run, tmp_path / "missing", operations=[operation])
    assert not (tmp_path / "missing").exists()
    dictionary = json.loads((parent_run / "label.json").read_text())
    dictionary["labels"]["2"] = {"name": "review_region", "color": [0, 255, 0, 255]}
    report = run_mask_edit(parent_run, tmp_path / "multi", operations=[operation], label_dictionary=dictionary)
    assert [(target["label_id"], target["voxel_count"]) for target in report["targets"]] == [(1, 105), (2, 1)]
    assert report["quality"]["2"]["voxel_count"] == 1


def test_empty_manual_version_is_saved_but_flagged_not_falsely_called_accurate(parent_run, tmp_path):
    volume = read_image(parent_run / "mask.nii.gz", kind="label")
    output = tmp_path / "empty"
    report = run_mask_edit(parent_run, output, operations=[stroke(volume, op="erase", radius_mm=100)])
    assert report["target"]["voxel_count"] == 0
    assert report["quality"]["1"]["review_flags"] == ["empty_target"]
    assert report["manually_edited"]
    assert "not performed" in report["accuracy_validation"]
    restored = run_mask_edit(output, tmp_path / "restored", restore_run_dir=parent_run)
    assert restored["target"]["voxel_count"] == 105


def test_modified_parent_mask_or_dictionary_rejected(parent_run, tmp_path):
    volume = read_image(parent_run / "mask.nii.gz", kind="label")
    dictionary_path = parent_run / "label.json"
    previous = dictionary_path.read_bytes()
    dictionary_path.write_text("{}")
    with pytest.raises(ValueError, match="file hash"):
        run_mask_edit(parent_run, tmp_path / "bad", operations=[stroke(volume)])
    dictionary_path.write_bytes(previous)
    write_image(ImageVolume(volume.data * 0, volume.affine, kind="label"), parent_run / "mask.nii.gz")
    with pytest.raises(ValueError, match="mask hash"):
        run_mask_edit(parent_run, tmp_path / "bad", operations=[stroke(volume)])
    assert not (tmp_path / "bad").exists()


def test_different_version_root_cannot_be_restored(parent_run, tmp_path):
    volume = read_image(parent_run / "mask.nii.gz", kind="label")
    # Same source and grid, but an unrelated root run is still not an ancestor.
    other = tmp_path / "unrelated"
    other.mkdir()
    for name in ("mask.nii.gz", "label.json", "quality.json", "run.json"):
        (other / name).write_bytes((parent_run / name).read_bytes())
    report = json.loads((other / "run.json").read_text())
    report["run_id"] = "unrelated"
    (other / "run.json").write_text(json.dumps(report))
    with pytest.raises(ValueError, match="same source and version root"):
        run_mask_edit(parent_run, tmp_path / "bad", restore_run_dir=other)
    with pytest.raises(ValueError, match="cannot be combined"):
        run_mask_edit(parent_run, tmp_path / "bad", operations=[stroke(volume)], restore_run_dir=parent_run)
    assert not (tmp_path / "bad").exists()


def test_inconsistent_source_grid_is_not_silently_accepted(parent_run, tmp_path):
    report_path = parent_run / "run.json"
    report = json.loads(report_path.read_text())
    report["source"]["affine"][0][3] += 5
    report_path.write_text(json.dumps(report))
    volume = read_image(parent_run / "mask.nii.gz", kind="label")
    with pytest.raises(ValueError, match="source/result"):
        run_mask_edit(parent_run, tmp_path / "bad", operations=[stroke(volume)])
    assert not (tmp_path / "bad").exists()


def test_write_failure_leaves_no_success_or_partial_output(parent_run, tmp_path, monkeypatch):
    import backend.mask_edit as module
    original_write = type(parent_run).open

    def fail_on_quality(self, mode="r", *args, **kwargs):
        if self == tmp_path / "failed" / "quality.json" and mode == "xb":
            raise OSError("simulated disk full")
        return original_write(self, mode, *args, **kwargs)

    monkeypatch.setattr(type(parent_run), "open", fail_on_quality)
    volume = read_image(parent_run / "mask.nii.gz", kind="label")
    with pytest.raises(OSError, match="disk full"):
        module.run_mask_edit(parent_run, tmp_path / "failed", operations=[stroke(volume, op="erase")])
    assert not (tmp_path / "failed").exists()
    assert (parent_run / "run.json").exists()


def test_cli_edit_json_bom_restore_and_invalid_request(parent_run, tmp_path):
    volume = read_image(parent_run / "mask.nii.gz", kind="label")
    operations = tmp_path / "operations.json"
    operations.write_text(json.dumps([stroke(volume, op="erase")]), encoding="utf-8-sig")
    output = tmp_path / "cli-edit"
    command = ["edit-mask", str(parent_run), "--operations", str(operations), "--output", str(output)]
    assert main(command) == 0
    assert main(command) == 2
    assert main(["edit-mask", str(output), "--restore-run", str(parent_run),
                 "--output", str(tmp_path / "cli-restore")]) == 0
    operations.write_text('{"op":"erase"}')
    assert main(["edit-mask", str(parent_run), "--operations", str(operations),
                 "--output", str(tmp_path / "bad")]) == 2
