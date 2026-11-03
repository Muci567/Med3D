import json

import numpy as np
import pytest

from backend.algorithms.mask_edit import apply_mask_edits
from backend.algorithms.volume import ImageVolume
from backend.cli import main
from backend.io_formats.images import read_image, write_image
from backend.mask_edit import run_mask_edit, validate_mask_edit
from backend.pipeline import run_segmentation


def volume():
    data = np.zeros((12, 12, 7), np.uint8)
    data[5, 5, 3] = 2
    affine = np.array([[0, -2, 0, 30], [-1, 0, 0, 40], [0, 0, 5, -20], [0, 0, 0, 1.]])
    return ImageVolume(data, affine, kind="label")


def polygon(v, vertices=((3, 3, 3), (7, 3, 3), (7, 7, 3), (3, 7, 3)), **kwargs):
    return {"op": "polygon", "label_id": 1, "slice_axis": 2,
            "vertices_ras_mm": [v.index_to_world(point).tolist() for point in vertices], **kwargs}


def test_polygon_uses_native_plane_and_preserves_other_tissue():
    v = volume()
    result = apply_mask_edits(v, [polygon(v)])
    assert np.count_nonzero(result.data == 1) == 24 and result.data[5, 5, 3] == 2
    assert not result.data[:, :, :3].any() and not result.data[:, :, 4:].any()
    assert np.count_nonzero(v.data) == 1
    erased = apply_mask_edits(result, [polygon(v, mode="erase")])
    np.testing.assert_array_equal(erased.data, v.data)


def test_concave_contour_fills_only_its_interior():
    v = volume()
    op = polygon(v, vertices=((2, 2, 3), (8, 2, 3), (8, 4, 3), (4, 4, 3), (4, 8, 3), (2, 8, 3)))
    result = apply_mask_edits(v, [op])
    assert result.data[3, 7, 3] == 1 and result.data[7, 3, 3] == 1
    assert result.data[7, 7, 3] == 0 and result.data[5, 5, 3] == 2


def test_subvoxel_vertices_are_not_rounded_to_voxel_centres():
    v = volume()
    op = polygon(v, vertices=((3.1, 3.1, 3), (6.9, 3.1, 3), (6.9, 6.9, 3), (3.1, 6.9, 3)))
    result = apply_mask_edits(v, [op])
    assert np.count_nonzero(result.data == 1) == 8
    assert result.data[3, 3, 3] == 0 and result.data[7, 7, 3] == 0


@pytest.mark.parametrize("kwargs", [{"slice_axis": None}, {"mode": "unknown"}, {"mode": "erase", "overwrite": True},
                                    {"max_volume_mm3": 20}])
def test_polygon_rejects_unsafe_options_without_modifying_input(kwargs):
    v = volume()
    with pytest.raises(ValueError):
        apply_mask_edits(v, [polygon(v, **kwargs)])
    assert np.count_nonzero(v.data) == 1


@pytest.mark.parametrize("vertices", [((3, 3, 2), (7, 3, 3), (7, 7, 3)),
                                      ((3, 3, 3), (7, 7, 3), (3, 7, 3), (7, 3, 3)),
                                      ((3, 3, 3), (4, 4, 3), (7, 7, 3))])
def test_nonplanar_self_crossing_and_zero_area_contours_fail(vertices):
    with pytest.raises(ValueError):
        apply_mask_edits(volume(), [polygon(volume(), vertices=vertices)])


def test_dry_run_identifies_bad_stroke_and_does_not_publish_or_change_parent(tmp_path):
    v = volume()
    data = np.zeros(v.data.shape)
    data[3:8, 3:8, 3] = 500
    source = tmp_path / "source.nii.gz"
    write_image(ImageVolume(data, v.affine, "CT", "HU"), source)
    parent = tmp_path / "parent"
    run_segmentation(source, parent, modality="CT", lower=300, upper=800)
    before = {path.name: path.read_bytes() for path in parent.iterdir()}
    operations = [polygon(v, mode="erase"), {"op": "fill", "label_id": 1, "slice_axis": 2,
                  "seed_ras_mm": v.index_to_world([0, 0, 3]).tolist()}]
    with pytest.raises(ValueError, match="Operation 2 failed") as info:
        validate_mask_edit(parent, operations)
    assert info.value.operation_index == 1
    assert before == {path.name: path.read_bytes() for path in parent.iterdir()}
    validated = validate_mask_edit(parent, operations[:1])
    assert validated["changed_voxels"] == 25 and not validated["files_published"]
    output = tmp_path / "saved"
    report = run_mask_edit(parent, output, operations=operations[:1])
    assert report["changed_voxels"] == validated["changed_voxels"]
    assert not read_image(output / "mask.nii.gz", kind="label").data.any()
    path = tmp_path / "ops.json"
    path.write_text(json.dumps(operations[:1]), encoding="utf-8")
    assert main(["validate-edits", str(parent), "--operations", str(path)]) == 0
