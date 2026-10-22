import numpy as np
import pytest

trimesh = pytest.importorskip("trimesh")
pytest.importorskip("fast_simplification")

from backend.algorithms.reconstruction.lod_generator import generate_lods
from backend.io_formats.mesh.mesh_io import export_stl


def test_decimated_lods_are_closed_and_high_is_full_resolution(tmp_path):
    mesh = trimesh.creation.icosphere(subdivisions=3, radius=10)
    mesh.apply_translation([35, -80, 120])
    paths = generate_lods(mesh, tmp_path / "sphere.stl", mid_faces=600, low_faces=200)
    loaded = {key: trimesh.load_mesh(path) for key, path in paths.items()}
    assert len(loaded["high"].faces) == len(mesh.faces)
    assert len(loaded["mid"].faces) <= 600
    assert len(loaded["low"].faces) <= 200
    for surface in loaded.values():
        assert surface.is_watertight and surface.volume > 0
        np.testing.assert_allclose(surface.center_mass, mesh.center_mass, atol=0.2)


@pytest.mark.parametrize("binary", [True, False])
def test_stl_writer_roundtrip(tmp_path, binary):
    mesh = trimesh.creation.box(extents=[10, 20, 30])
    mesh.apply_translation([120, -60, 85])
    path = tmp_path / "nested" / "box.stl"
    export_stl(mesh, path, binary=binary)
    restored = trimesh.load_mesh(path)
    np.testing.assert_allclose(restored.bounds, mesh.bounds, atol=1e-4)
    assert restored.volume == pytest.approx(mesh.volume, rel=1e-5)


def test_invalid_lod_limits_create_no_files(tmp_path):
    with pytest.raises(ValueError, match="low_faces"):
        generate_lods(trimesh.creation.box(), tmp_path / "box.stl", mid_faces=100, low_faces=200)
    assert list(tmp_path.iterdir()) == []
