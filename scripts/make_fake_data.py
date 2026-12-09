import numpy as np
import nibabel as nib

# 随便造一个 128x128x128 的三维数组
data = np.random.rand(128, 128, 128) * 100
# 中间挖个球假装是骨头 (HU值 > 300)
x, y, z = np.ogrid[:128, :128, :128]
mask = (x - 64)**2 + (y - 64)**2 + (z - 64)**2 <= 30**2
data[mask] = 500 

# 设定 affine 矩阵
affine = np.eye(4)
affine[0,0] = 1.0  # 体素间距 1mm
affine[1,1] = 1.0
affine[2,2] = 1.0

# 保存为 nii.gz
img = nib.Nifti1Image(data, affine)
img.header.set_xyzt_units("mm")
nib.save(img, "fake_patient.nii.gz")
print("假数据生成成功：fake_patient.nii.gz")
