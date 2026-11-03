# backend/algorithms/geometry/measure.py
import numpy as np
import trimesh
from typing import List, Tuple


def _point(value):
    point = np.asarray(value, dtype=float)
    if point.shape != (3,) or not np.isfinite(point).all():
        raise ValueError("Expected three finite RAS/mm coordinates")
    return point

def distance_between_points(p1: List[float], p2: List[float]) -> float:
    """
    计算两点之间的物理距离 (mm)
    输入: p1, p2 格式为 [x, y, z]
    """
    pt1 = _point(p1)
    pt2 = _point(p2)
    return float(np.linalg.norm(pt1 - pt2))

def angle_between_vectors(v1: List[float], v2: List[float]) -> float:
    """
    计算两个向量之间的夹角 (角度制)
    """
    vec1 = _point(v1)
    vec2 = _point(v2)
    if np.linalg.norm(vec1) == 0 or np.linalg.norm(vec2) == 0:
        raise ValueError("Zero vectors have no defined angle")
    # 计算点积和模长
    cos_theta = np.dot(vec1, vec2) / (np.linalg.norm(vec1) * np.linalg.norm(vec2))
    # 防止浮点数精度问题导致超出 [-1, 1]
    cos_theta = np.clip(cos_theta, -1.0, 1.0)
    return float(np.degrees(np.arccos(cos_theta)))

def calculate_mesh_volume_area(mesh: trimesh.Trimesh) -> Tuple[float, float]:
    """
    计算网格的体积 (mm³) 和表面积 (mm²)
    """
    if (not mesh.is_watertight or not mesh.is_winding_consistent
            or not np.isfinite(mesh.vertices).all()):
        raise ValueError("Volume requires a finite, watertight, consistently wound mesh")
    volume = float(mesh.volume)
    area = float(mesh.area)
    if not np.isfinite([volume, area]).all() or volume <= 0:
        raise ValueError("Invalid area or nonpositive signed volume")
    return volume, area

def calculate_curve_length(points: List[List[float]]) -> float:
    """
    计算由多个点组成的折线/曲线长度 (mm)
    """
    pts = np.asarray(points, dtype=float)
    if pts.size == 0:
        return 0.0
    if pts.ndim != 2 or pts.shape[1] != 3 or not np.isfinite(pts).all():
        raise ValueError("Expected finite Nx3 curve coordinates")
    # 计算相邻两点的距离并求和
    diffs = np.diff(pts, axis=0)
    lengths = np.linalg.norm(diffs, axis=1)
    return float(np.sum(lengths))