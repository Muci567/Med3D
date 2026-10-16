import sys
from types import ModuleType

import nibabel as nib
import numpy as np
import pytest

import backend.model_adapters as adapters
from backend.algorithms.volume import ImageVolume


def test_missing_ai_package_returns_explainable_error(monkeypatch):
    def missing(name):
        raise adapters.PackageNotFoundError(name)
    monkeypatch.setattr(adapters, "version", missing)
    with pytest.raises(RuntimeError, match="MODEL_NOT_AVAILABLE"):
        adapters.liver_ai(ImageVolume(np.zeros((3, 3, 3)), np.eye(4), "CT", "HU"))


@pytest.mark.parametrize("empty", [False, True])
def test_label_mapping_and_empty_prediction(monkeypatch, tmp_path, empty):
    config = ModuleType("totalsegmentator.config")
    config.setup_totalseg = lambda: None
    config.set_config_key = lambda *args: None
    api = ModuleType("totalsegmentator.python_api")
    mapping = ModuleType("totalsegmentator.map_to_binary")
    mapping.class_map = {"total": {5: "liver", 6: "stomach"}}
    def predict(source, **kwargs):
        assert kwargs["roi_subset"] == ["liver"]
        data = np.zeros(source.shape, np.uint8)
        data[0, 0, 0] = 6
        if not empty:
            data[1, 1, 1] = 5
        return nib.Nifti1Image(data, source.affine)
    api.totalsegmentator = predict
    parent = ModuleType("totalsegmentator")
    parent.__path__ = []
    for name, module in [("totalsegmentator", parent), ("totalsegmentator.config", config),
                         ("totalsegmentator.python_api", api), ("totalsegmentator.map_to_binary", mapping)]:
        monkeypatch.setitem(sys.modules, name, module)
    # Avoid importing actual torch or downloading checkpoints in unit tests.
    monkeypatch.setitem(sys.modules, "torch", ModuleType("torch"))
    monkeypatch.setattr(adapters, "version", lambda name: "2.18.0" if name == "TotalSegmentator" else "test")
    monkeypatch.setenv("TOTALSEG_HOME_DIR", str(tmp_path))
    monkeypatch.setenv("TOTALSEG_WEIGHTS_PATH", str(tmp_path / "nnunet" / "results"))
    for model_id in (297, 298):
        weights = tmp_path / "nnunet" / "results" / f"Dataset{model_id}_test" / "trainer" / "fold_0"
        weights.mkdir(parents=True)
        (weights / "checkpoint_final.pth").write_bytes(f"unit-test-only-{model_id}".encode())
    source = ImageVolume(np.zeros((3, 3, 3)), np.diag([.7, .7, 5, 1]), "CT", "HU")
    if empty:
        with pytest.raises(RuntimeError, match="EMPTY_RESULT"):
            adapters.liver_ai(source, cache_dir=tmp_path)
    else:
        result, provenance = adapters.liver_ai(source, cache_dir=tmp_path)
        assert result.data[1, 1, 1] == 1 and result.data[0, 0, 0] == 0
        assert len(provenance["weights"]) == 2
        assert all(len(w["sha256"]) == 64 for w in provenance["weights"])
