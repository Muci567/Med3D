import json

import numpy as np
import pytest

from backend.algorithms.volume import ImageVolume, assert_same_grid
from backend.cli import main
from backend.io_formats.images import read_image, write_image
from backend.pipeline import run_segmentation, volume_digest


def test_cli_full_pipeline_and_no_overwrite(tmp_path):
    data = np.zeros((12, 12, 8), np.float32)
    data[2:10, 2:10, 2:6] = 800
    original = ImageVolume(data, np.diag([.7, .7, 5, 1]), "CT", "HU")
    source = tmp_path / "source.nii.gz"
    write_image(original, source)
    output = tmp_path / "run"
    command = ["segment", str(source), "--output", str(output), "--modality", "CT", "--lower", "300",
               "--upper", "1500", "--label-id", "2", "--label-name", "bone", "--spacing", ".7", ".7", "1"]
    assert main(command) == 0
    mask = read_image(output / "mask.nii.gz", kind="label")
    assert_same_grid(original, mask)
    assert set(np.unique(mask.data)) == {0, 2}
    report = json.loads((output / "run.json").read_text(encoding="utf-8"))
    assert report["source_grid_restored"]
    assert report["model"] is None
    assert report["target"]["volume_mm3"] == pytest.approx(256 * .7 * .7 * 5)
    quality = json.loads((output / "quality.json").read_text(encoding="utf-8"))
    assert quality == report["quality"]
    assert quality["2"]["component_count"] == 1
    assert quality["2"]["voxel_count"] == 256
    assert quality["2"]["volume_ml"] == pytest.approx(report["target"]["volume_ml"])
    assert main(command) == 2
    assert (output / "mask.nii.gz").exists()


def test_empty_result_has_no_success_artifact(tmp_path):
    source = tmp_path / "source.nii.gz"
    write_image(ImageVolume(np.zeros((3, 3, 3)), np.eye(4)), source)
    output = tmp_path / "empty_run"
    with pytest.raises(ValueError, match="EMPTY_RESULT"):
        run_segmentation(source, output, lower=300, upper=1000)
    assert not output.exists()


def test_preprocess_cli_preserves_normalization_history(tmp_path):
    source = tmp_path / "source.nii.gz"
    write_image(ImageVolume(np.arange(125).reshape(5, 5, 5), np.eye(4), "CT", "HU"), source)
    output = tmp_path / "prep"
    command = ["preprocess", str(source), "--output", str(output), "--modality", "CT", "--orient-ras",
               "--denoise", "median", "--normalize", "window", "--window", "0", "100"]
    assert main(command) == 0
    metadata = json.loads((output / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["intensity_unit"] == "normalized"
    assert metadata["history"][-1]["op"] == "normalize"
    assert main(command) == 2


def test_segmentation_records_roi_digest_and_parameters(tmp_path):
    image_data = np.zeros((5, 5, 5), dtype=np.float32)
    image_data[1:4, 1:4, 1:4] = 500
    image = ImageVolume(image_data, np.eye(4), "CT", "HU")
    source = tmp_path / "source.nii.gz"
    roi_path = tmp_path / "roi.nii.gz"
    write_image(image, source)
    roi_data = np.zeros((5, 5, 5), dtype=np.uint8)
    roi_data[1:4, 1:4, 1:4] = 1
    roi = ImageVolume(roi_data, np.eye(4), kind="label")
    write_image(roi, roi_path)
    report = run_segmentation(source, tmp_path / "run", modality="CT", lower=300, upper=800, roi_path=roi_path)
    assert report["segmentation_parameters"]["roi_applied"] is True
    assert report["segmentation_parameters"]["roi_volume_sha256"] == volume_digest(roi)
