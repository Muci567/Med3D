import csv

import numpy as np
import pytest
import trimesh

from backend.algorithms.geometry.centerline import save_centerline_csv
from backend.algorithms.geometry.path_reconstruction import reconstruct_path
from backend.algorithms.quality.repair import repair_mesh
from backend.algorithms.volume import ImageVolume


def _line_volume():
    data = np.zeros((9, 9, 12), dtype=np.uint8)
    data[4, 4, 1:11] = 1
    return ImageVolume(data, np.diag([2.0, 2.0, 3.0, 1.0]), kind="label")


def test_reconstruct_path_is_ordered_and_exports_csv(tmp_path):
    result = reconstruct_path(_line_volume(), structure_type="vessels")
    assert result["coordinate_system"] == "RAS"
    assert result["unit"] == "mm"
    assert result["length_mm"] == pytest.approx(27.0)
    assert len(result["ordered_path"]) >= 2
    assert len(result["path_edges"]) == len(result["ordered_path"]) - 1
    path = save_centerline_csv(result, tmp_path / "path.csv")
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream))
    assert rows[0] == ["index", "x_mm", "y_mm", "z_mm", "radius_mm"]
    assert len(rows) == len(result["ordered_path"]) + 1


def test_reconstruct_path_seed_points_and_validation():
    result = reconstruct_path(_line_volume(), seed_point_ras_mm=[8, 8, 9],
                              target_point_ras_mm=[8, 8, 36])
    assert result["length_mm"] > 0
    with pytest.raises(ValueError, match="together"):
        reconstruct_path(_line_volume(), seed_point_ras_mm=[8, 8, 9])
    with pytest.raises(ValueError, match="structure_type"):
        reconstruct_path(_line_volume(), structure_type="bone")


def test_repair_is_explicit_and_does_not_merge_components():
    mesh = trimesh.creation.box()
    broken = mesh.copy()
    broken.update_faces(np.arange(len(broken.faces)) != 0)
    repaired, log = repair_mesh(broken, fill_holes=True)
    assert "before_quality" in log and "after_quality" in log
    assert any(action["action"] == "fix_normals_multibody" for action in log["repair_actions"])
    with pytest.raises(ValueError, match="自相交"):
        repair_mesh(mesh, remove_self_intersections=True)
    with pytest.raises(ValueError, match="连通组件"):
        repair_mesh(mesh, merge_components=True)