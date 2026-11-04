import json

import numpy as np

from backend.algorithms.volume import ImageVolume
from backend.cli import main
from backend.io_formats.images import write_image


def test_register_rigid_cli_writes_resampled_volume_and_manifest(tmp_path):
    data = np.zeros((12, 10, 8), dtype=np.float32)
    data[2:8, 2:7, 1:5] = 500
    source = ImageVolume(data, np.diag([1.2, 1.0, 2.0, 1.0]), "CT", "HU")
    reference_path, moving_path = tmp_path / "reference.nii.gz", tmp_path / "moving.nii.gz"
    write_image(source, reference_path)
    write_image(source, moving_path)
    output = tmp_path / "registration"
    assert main(["register-rigid", str(reference_path), str(moving_path), "--output", str(output),
                 "--reference-modality", "CT", "--moving-modality", "CT",
                 "--max-iterations", "10", "--sampling-percentage", "1"]) == 0
    assert (output / "moving_resampled.nii.gz").exists()
    manifest = json.loads((output / "registration.json").read_text(encoding="utf-8"))
    assert manifest["transform_type"] == "rigid"
    assert manifest["resampling"]["coordinate_system"] == "RAS"
