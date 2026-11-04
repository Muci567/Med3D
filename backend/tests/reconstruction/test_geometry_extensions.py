import numpy as np
import pytest
import trimesh

from backend.algorithms.geometry.annotation import make_annotation
from backend.algorithms.geometry.model_compare import compare_meshes
from backend.algorithms.geometry.section_measure import section_measure
from backend.algorithms.quality.self_intersection import find_self_intersections
from backend.io_formats.mesh.mesh_io import export_stl, import_mesh


def test_geometry_extensions_and_declared_limits(tmp_path):
    mesh = trimesh.creation.box(extents=[10, 20, 30])
    assert find_self_intersections(mesh)["intersections"] == 0
    assert section_measure(mesh, [0, 0, 0], [1, 0, 0])["area_mm2"] == pytest.approx(600)
    comparison = compare_meshes(mesh, mesh)
    assert comparison["status"] == "approximate"
    assert comparison["hausdorff_approx_mm"] == pytest.approx(0)
    assert make_annotation("line", [[0, 0, 0], [1, 2, 3]])["coordinate_system"] == "RAS"
    export_stl(mesh, tmp_path / "model.stl")
    assert import_mesh(tmp_path / "model.stl").metadata["unit"] == "mm"
    with pytest.raises(ValueError, match="STEP/IGES"):
        import_mesh(tmp_path / "model.step")


def test_large_mesh_intersection_check_is_explicitly_inconclusive():
    mesh = trimesh.creation.icosphere(subdivisions=5)
    result = find_self_intersections(mesh, max_faces=100)
    assert result["status"] == "inconclusive"