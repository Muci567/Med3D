# backend/tests/reconstruction/test_lod.py
import trimesh
from pathlib import Path
from backend.algorithms.reconstruction.lod_generator import generate_lods

def test_generate_lods():
    print("--- 测试 LOD 生成 ---")
    # 造一个面片数很多的球体
    sphere = trimesh.creation.icosphere(subdivisions=5) # 这大概有 20 万面
    print(f"原始球体面片数: {len(sphere.faces)}")
    
    base_path = Path("outputs/test_sphere_lod.stl")
    lods = generate_lods(sphere, base_path)
    
    print("✅ LOD 生成测试完成！请去 outputs 目录查看 _high, _mid, _low 三个文件。")

if __name__ == "__main__":
    test_generate_lods()