import json

import numpy as np
import pytest

from backend.algorithms.volume import ImageVolume, assert_same_grid
from backend.cli import main
from backend.io_formats.images import read_image, write_image
from backend.pipeline import run_segmentation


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
