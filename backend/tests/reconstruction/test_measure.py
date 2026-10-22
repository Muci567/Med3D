# backend/tests/reconstruction/test_measure.py
import pytest

trimesh = pytest.importorskip("trimesh")
from backend.algorithms.geometry.measure import (
    distance_between_points,
    angle_between_vectors,
    calculate_mesh_volume_area,
    calculate_curve_length
)

def test_measurements():
    print("--- 测试几何测量 ---")
    
    # 1. 测两点距离: (0,0,0) 到 (3,4,0) 应该是 5
    d = distance_between_points([0, 0, 0], [3, 4, 0])
    print(f"两点距离 (应为5.0): {d}")
    assert abs(d - 5.0) < 1e-6
    
    # 2. 测角度: X轴 (1,0,0) 和 Y轴 (0,1,0) 应该是 90度
    a = angle_between_vectors([1, 0, 0], [0, 1, 0])
    print(f"向量夹角 (应为90.0): {a}")
    assert abs(a - 90.0) < 1e-6
    
    # 3. 测体积和面积: 造一个边长 10mm 的立方体，体积1000，面积600
    box = trimesh.creation.box(extents=[10, 10, 10])
    vol, area = calculate_mesh_volume_area(box)
    print(f"立方体体积 (应为1000.0): {vol:.2f}")
    print(f"立方体面积 (应为600.0): {area:.2f}")
    assert abs(vol - 1000.0) < 1e-3
    assert abs(area - 600.0) < 1e-3
    
    # 4. 测曲线长度: (0,0,0) -> (1,0,0) -> (1,1,0) 总长应为 2
    length = calculate_curve_length([[0,0,0], [1,0,0], [1,1,0]])
    print(f"曲线长度 (应为2.0): {length}")
    assert abs(length - 2.0) < 1e-6
    
    print("✅ 所有几何测量测试通过！")

if __name__ == "__main__":
    test_measurements()
