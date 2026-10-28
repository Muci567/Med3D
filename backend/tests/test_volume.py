import numpy as np
import pytest
from backend.algorithms.volume import ImageVolume
# 模拟你的体积计算逻辑
def test_volume_calc():
    data = np.zeros((10, 10, 10), dtype=np.uint8)
    data[2:5, 2:5, 2:5] = 1 # 27个体素
    affine = np.eye(4) * 2.0 # 假设每个体素 2mm
    affine[3,3] = 1
    
    # 物理体积 = 27 * 8 = 216 mm³
    vol = ImageVolume(data=data, affine=affine, kind="label")
    voxel_vol = abs(np.linalg.det(vol.affine[:3, :3])) # 8
    assert np.sum(vol.data > 0) * voxel_vol == pytest.approx(216)
    print("测试通过！")
