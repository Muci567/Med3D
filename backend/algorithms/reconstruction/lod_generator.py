# backend/algorithms/reconstruction/lod_generator.py
import trimesh
from pathlib import Path
from typing import Dict

def generate_lods(mesh: trimesh.Trimesh, base_output_path: Path) -> Dict[str, Path]:
    """
    根据原始网格，生成高、中、低三档 LOD 模型。
    返回一个字典，记录每档模型的保存路径。
    """
    lods = {}
    
    # 1. High (全量模型)
    high_path = base_output_path.with_name(f"{base_output_path.stem}_high.stl")
    mesh.export(high_path)
    lods["high"] = high_path
    print(f"生成 High LOD ({len(mesh.faces)} 面): {high_path}")
    
    # 2. Mid (约 30 万面)
    if len(mesh.faces) > 300000:
        mid_mesh = mesh.simplify_quadric_decimation(face_count=300000)
    else:
        mid_mesh = mesh.copy()
    mid_path = base_output_path.with_name(f"{base_output_path.stem}_mid.stl")
    mid_mesh.export(mid_path)
    lods["mid"] = mid_path
    print(f"生成 Mid LOD ({len(mid_mesh.faces)} 面): {mid_path}")
    
    # 3. Low (约 10 万面)
    if len(mesh.faces) > 100000:
        low_mesh = mesh.simplify_quadric_decimation(face_count=100000)
    else:
        low_mesh = mid_mesh.copy()
    low_path = base_output_path.with_name(f"{base_output_path.stem}_low.stl")
    low_mesh.export(low_path)
    lods["low"] = low_path
    print(f"生成 Low LOD ({len(low_mesh.faces)} 面): {low_path}")
    
    return lods