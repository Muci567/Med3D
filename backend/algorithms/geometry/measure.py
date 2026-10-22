# backend/algorithms/geometry/measure.py
import numpy as np
import trimesh
from typing import List, Tuple

def distance_between_points(p1: List[float], p2: List[float]) -> float:
    """
    计算两点之间的物理距离 (mm)
    输入: p1, p2 格式为 [x, y, z]
    """
    pt1 = np.array(p1)
    pt2 = np.array(p2)
    return float(np.linalg.norm(pt1 - pt2))

def angle_between_vectors(v1: List[float], v2: List[float]) -> float:
    """
    计算两个向量之间的夹角 (角度制)
    """
    vec1 = np.array(v1)
    vec2 = np.array(v2)
    # 计算点积和模长
    cos_theta = np.dot(vec1, vec2) / (np.linalg.norm(vec1) * np.linalg.norm(vec2))
    # 防止浮点数精度问题导致超出 [-1, 1]
    cos_theta = np.clip(cos_theta, -1.0, 1.0)
    return float(np.degrees(np.arccos(cos_theta)))

def calculate_mesh_volume_area(mesh: trimesh.Trimesh) -> Tuple[float, float]:
    """
    计算网格的体积 (mm³) 和表面积 (mm²)
    """
    volume = float(mesh.volume) if mesh.is_watertight else 0.0
    area = float(mesh.area)
    return volume, area

def calculate_curve_length(points: List[List[float]]) -> float:
    """
    计算由多个点组成的折线/曲线长度 (mm)
    """
    if len(points) < 2:
        return 0.0
    
    pts = np.array(points)
    # 计算相邻两点的距离并求和
    diffs = np.diff(pts, axis=0)
    lengths = np.linalg.norm(diffs, axis=1)
    return float(np.sum(lengths))