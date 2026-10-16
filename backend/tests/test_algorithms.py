import numpy as np
import pytest

from backend.algorithms.metrics import evaluate
from backend.algorithms.preprocess import denoise, normalize
from backend.algorithms.segmentation import postprocess, region_grow, threshold
from backend.algorithms.volume import ImageVolume
from backend.model_adapters import liver_ai


def phantom():
    data = np.zeros((12, 12, 12), np.float32)
    data[1:4, 1:4, 1:4] = 500
    data[7:10, 7:10, 7:10] = 500
    return ImageVolume(data, np.diag([.7, .7, 5, 1]), "CT", "HU")


def test_threshold_and_default_postprocessing_keep_multiple_bones():
    labels = threshold(phantom(), lower=300, upper=1000, label_id=2)
    result = postprocess(labels, label_id=2)
    assert (result.data == 2).sum() == 54
    assert result.voxel_volume_mm3 == pytest.approx(2.45)


def test_connected_region_uses_ras_mm_and_volume_limit():
    volume = phantom()
    point = volume.index_to_world([2, 2, 2]).tolist()
    result = region_grow(volume, seeds_ras_mm=[point], lower=300, upper=1000)
    assert result.data.sum() == 27
    with pytest.raises(ValueError, match="maximum volume"):
        region_grow(volume, seeds_ras_mm=[point], lower=300, upper=1000, max_volume_mm3=50)


@pytest.mark.parametrize("seeds,message", [([], "At least one"), ([[1000, 0, 0]], "outside"), ([[0, 0, 0]], "intensity")])
def test_invalid_seeds(seeds, message):
    with pytest.raises(ValueError, match=message):
        region_grow(phantom(), seeds_ras_mm=seeds, lower=300, upper=1000)


def test_conflicting_seeds_rejected():
    volume = phantom()
    point = volume.index_to_world([2, 2, 2]).tolist()
    with pytest.raises(ValueError, match="same connected region"):
        region_grow(volume, seeds_ras_mm=[point], exclude_seeds_ras_mm=[point], lower=300, upper=1000)


def test_hole_filling_never_erases_other_tissues():
    data = np.ones((7, 7, 7), np.uint8)
    data[2:5, 2:5, 2:5] = 0
    data[3, 3, 3] = 2
    result = postprocess(ImageVolume(data, np.eye(4), kind="label"), fill_holes=True)
    assert result.data[3, 3, 3] == 2
    assert result.data[2, 2, 2] == 1


def test_roi_is_respected_and_empty_roi_rejected():
    volume = phantom()
    roi = np.zeros(volume.data.shape, np.uint8)
    roi[:6] = 1
    result = threshold(volume, lower=300, upper=1000, roi=ImageVolume(roi, volume.affine, kind="label"))
    assert result.data.sum() == 27
    with pytest.raises(ValueError, match="nonempty"):
        threshold(volume, lower=300, upper=1000, roi=ImageVolume(roi * 0, volume.affine, kind="label"))


def test_normalized_intensities_are_not_accepted_by_hu_model():
    normalized = normalize(phantom())
    assert normalized.intensity_unit == "normalized"
    with pytest.raises(ValueError, match="INPUT_NOT_SUPPORTED"):
        liver_ai(normalized)
    with pytest.raises(ValueError, match="constant"):
        normalize(ImageVolume(np.ones((3, 3, 3)), np.eye(4)), method="zscore")


def test_denoising_does_not_mutate_input_and_labels_rejected():
    volume = phantom()
    result = denoise(volume)
    assert volume.data.max() == 500
    assert result.data[0, 1, 1] > 0
    with pytest.raises(ValueError, match="forbidden"):
        denoise(threshold(volume, lower=300, upper=1000))


def test_surface_distance_is_in_mm():
    a = np.zeros((8, 8, 8), np.uint8)
    b = a.copy()
    a[2, 2, 2] = b[2, 2, 3] = 1
    affine = np.diag([.7, .7, 5, 1])
    result = evaluate(ImageVolume(a, affine, kind="label"), ImageVolume(b, affine, kind="label"))
    assert result["dice"] == 0
    assert result["assd_mm"] == result["hd95_mm"] == 5


def test_absent_labels_are_not_reported_as_perfect_accuracy():
    empty = ImageVolume(np.zeros((3, 3, 3), np.uint8), np.eye(4), kind="label")
    result = evaluate(empty, empty)
    assert result["status"] == "both_empty"
    assert result["dice"] is result["assd_mm"] is None


def test_identical_masks_have_perfect_overlap_and_zero_distance():
    labels = threshold(phantom(), lower=300, upper=1000)
    result = evaluate(labels, labels)
    assert result["dice"] == result["iou"] == 1
    assert result["assd_mm"] == result["hd95_mm"] == 0
