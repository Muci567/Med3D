import hashlib
import json

import nibabel as nib
import numpy as np
import pytest

trimesh = pytest.importorskip("trimesh")
pytest.importorskip("skimage")
pytest.importorskip("fast_simplification")
pytest.importorskip("docx")

from backend.algorithms.reconstruction import pipeline
from backend.algorithms.volume import ImageVolume
from backend.io_formats.images import write_image


@pytest.fixture
def labelmap(tmp_path):
    data = np.zeros((20, 24, 16), np.uint8)
    data[0:8, 5:17, 3:12] = 7  # Touches the array boundary.
    data[14:18, 1:5, 1:4] = 1  # A different label must not enter this surface.
    theta = np.deg2rad(35)
    rotation = np.array([[np.cos(theta), -np.sin(theta), 0],
                         [np.sin(theta), np.cos(theta), 0], [0, 0, -1]])
    affine = np.eye(4)
    affine[:3, :3] = rotation @ np.diag([0.7, 1.3, 2.5])
    affine[:3, 3] = [34, -26, 85]
    volume = ImageVolume(data, affine, kind="label")
    path = tmp_path / "病例" / "标签.nii.gz"
    write_image(volume, path)
    return path, volume


def test_surface_preserves_oblique_affine_and_selected_label(labelmap):
    path, volume = labelmap
    mesh = pipeline.mask_to_mesh(path, 7, smoothing_iterations=0)
    inverse = np.linalg.inv(volume.affine)
    indices = mesh.vertices @ inverse[:3, :3].T + inverse[:3, 3]
    np.testing.assert_allclose(indices.min(axis=0), [-0.5, 4.5, 2.5], atol=1e-5)
    np.testing.assert_allclose(indices.max(axis=0), [7.5, 16.5, 11.5], atol=1e-5)
    np.testing.assert_allclose(mesh.center_mass, volume.index_to_world([3.5, 10.5, 7]), atol=1e-5)
    assert mesh.is_watertight and mesh.volume > 0
    assert mesh.metadata["reconstruction"]["source_geometry"]["coordinate_system"] == "RAS"


def test_nifti_meter_units_are_applied_to_surface(tmp_path):
    data = np.zeros((12, 12, 12), np.uint8)
    data[2:10, 2:10, 2:10] = 1
    image = nib.Nifti1Image(data, np.diag([0.001, 0.002, 0.003, 1]))
    image.header.set_xyzt_units("meter")
    path = tmp_path / "meters.nii.gz"
    nib.save(image, path)
    mesh = pipeline.mask_to_mesh(path, smoothing_iterations=0)
    np.testing.assert_allclose(mesh.extents, [8, 16, 24], atol=1e-4)


@pytest.mark.parametrize("z_sign", [1, -1])
def test_enclosed_cavity_is_subtracted_not_added(tmp_path, z_sign):
    data = np.zeros((20, 20, 20), np.uint8)
    data[2:18, 2:18, 2:18] = 1
    data[6:14, 6:14, 6:14] = 0
    path = tmp_path / "hollow.nii.gz"
    write_image(ImageVolume(data, np.diag([1, 1, z_sign, 1]), kind="label"), path)
    mesh = pipeline.mask_to_mesh(path, smoothing_iterations=0)
    assert mesh.volume == pytest.approx(3572.0)
    assert mesh.volume == pytest.approx(float(data.sum()), rel=0.01)
    assert any(shell.volume < 0 for shell in mesh.split())


def test_sitk_backed_format_matches_nifti_ras_surface(labelmap, tmp_path):
    path, volume = labelmap
    nrrd = tmp_path / "labels.nrrd"
    write_image(volume, nrrd)
    first = pipeline.mask_to_mesh(path, 7, smoothing_iterations=0)
    second = pipeline.mask_to_mesh(nrrd, 7, smoothing_iterations=0)
    np.testing.assert_allclose(first.bounds, second.bounds, atol=1e-5)
    np.testing.assert_allclose(first.center_mass, second.center_mass, atol=1e-5)


def test_real_labelmap_pipeline_writes_readable_lods_and_correct_manifest(labelmap, tmp_path):
    path, volume = labelmap
    original_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    base = tmp_path / "重建" / "liver.stl"
    result = pipeline.run_reconstruction(path, base, label_id=7, smoothing_iterations=3,
                                         mid_faces=1000, low_faces=400)
    saved = json.loads((base.parent / "liver_manifest.json").read_text(encoding="utf-8"))
    assert result == saved
    assert saved["default_lod"] == "mid"
    assert (base.parent / saved["output_file"]).is_file()
    assert (base.parent / saved["report_file"]).is_file()
    assert not base.exists()
    assert saved["processing"]["source_mask_sha256"] == original_hash
    assert hashlib.sha256(path.read_bytes()).hexdigest() == original_hash
    np.testing.assert_allclose(saved["processing"]["source_geometry"]["affine"], volume.affine, atol=1e-5)
    full = pipeline.mask_to_mesh(path, 7, smoothing_iterations=3)
    for level, details in saved["lods"].items():
        mesh = trimesh.load_mesh(base.parent / details["file"])
        assert mesh.is_watertight and mesh.volume > 0
        assert details["quality_check"]["passed"]
        assert len(mesh.faces) == details["n_faces"]
        np.testing.assert_allclose(mesh.center_mass, volume.index_to_world([3.5, 10.5, 7]), atol=0.5)
        if level == "high":
            assert len(mesh.faces) == len(full.faces)
            np.testing.assert_allclose(mesh.bounds, full.bounds, atol=1e-4)
    assert saved["lods"]["low"]["n_faces"] <= 400
    assert saved["lods"]["mid"]["n_faces"] <= 1000
    before = {p.name: p.read_bytes() for p in base.parent.iterdir()}
    with pytest.raises(FileExistsError):
        pipeline.run_reconstruction(path, base, label_id=7)
    assert {p.name: p.read_bytes() for p in base.parent.iterdir()} == before


@pytest.mark.parametrize("label_id", [0, -1, 256, 1.5, True, 42])
def test_invalid_or_absent_labels_publish_nothing(labelmap, tmp_path, label_id):
    path, _ = labelmap
    base = tmp_path / "failed" / "liver.stl"
    with pytest.raises(ValueError):
        pipeline.run_reconstruction(path, base, label_id=label_id)
    assert not base.parent.exists()


def test_report_failure_does_not_publish_models(labelmap, tmp_path, monkeypatch):
    path, _ = labelmap
    base = tmp_path / "failed" / "liver.stl"

    def fail_report(**kwargs):
        raise OSError("report write failed")

    monkeypatch.setattr(pipeline, "generate_report", fail_report)
    with pytest.raises(OSError, match="report write failed"):
        pipeline.run_reconstruction(path, base, label_id=7)
    assert list(base.parent.iterdir()) == []


def test_cli_error_is_nonzero_and_does_not_claim_success(labelmap, tmp_path, capsys):
    path, _ = labelmap
    result = pipeline.main(["--mask", str(path), "--out", str(tmp_path / "bad.stl"), "--label", "42"])
    captured = capsys.readouterr()
    assert result == 2
    assert "absent" in captured.err
    assert not list(tmp_path.glob("*.stl"))
