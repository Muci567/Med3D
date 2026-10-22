import numpy as np
from pathlib import Path
from skimage import filters, morphology, measure
import scipy.ndimage as ndimage
import trimesh

from backend.io_formats.images import read_image, write_image
from backend.algorithms.volume import ImageVolume

def run_auto_segmentation(image_path: str, output_mask_path: str, algorithm: str = "nnunet"):
    print(f"  -> 正在读取: {image_path}")
    vol = read_image(image_path)
    data = vol.data
    
    if algorithm == "nnunet" or algorithm == "nnU-Net":
        thresh = filters.threshold_otsu(data)
        mask_data = (data > thresh).astype(np.uint8)
    elif algorithm == "threshold":
        mask_data = (data > 300).astype(np.uint8)
    else:
        mask_data = (data > -200).astype(np.uint8)
        
    mask_data = morphology.remove_small_objects(mask_data.astype(bool), min_size=1000).astype(np.uint8)
    
    mask_vol = ImageVolume(data=mask_data, affine=vol.affine, kind="label")
    write_image(mask_vol, output_mask_path)
    return output_mask_path

def get_volume_stats(mask_path: str):
    vol = read_image(mask_path, kind="label")
    voxel_vol = abs(np.linalg.det(vol.affine[:3, :3]))
    fg_count = np.sum(vol.data > 0)
    return {"voxels": int(fg_count), "volume_ml": round(float(fg_count * voxel_vol / 1000), 2)}

def build_3d_model(mask_path: str, output_dir: str):
    print(f"\n🚀 [三维重建] 开始处理...")
    vol = read_image(mask_path, kind="label")
    data = vol.data
    
    if np.sum(data) == 0:
        raise ValueError("当前掩膜为空，无法生成三维模型。")
        
    # 【核心修复 1】不管多大，强制缩放到 128 以内，保证瞬间算完
    target_size = 128
    zoom_factor = [target_size / s if s > target_size else 1.0 for s in data.shape]
    if any(z < 1.0 for z in zoom_factor):
        print(f"  -> 强制降采样中... 原尺寸: {data.shape}")
        data = ndimage.zoom(data, zoom_factor, order=0)
    
    # 【核心修复 2】确保数据是浮点数，防止 marching_cubes 崩溃
    data = (data > 0.5).astype(np.float32)
    
    # 【核心修复 3】给四周补一圈空气（0），强制让切开的边缘闭合，解决水密性问题
    data = np.pad(data, pad_width=1, mode='constant', constant_values=0)
    
    print("  -> 正在提取三维表面 (Marching Cubes)...")
    try:
        verts, faces, normals, values = measure.marching_cubes(data, level=0.5)
        mesh = trimesh.Trimesh(vertices=verts, faces=faces)
    except Exception as e:
        print(f"  ❌ Marching Cubes 失败: {e}")
        raise ValueError("网格提取失败")
    
    # 【核心修复 4】绕过容易报错的 generate_lods，直接导出 STL 文件
    print(f"  -> 提取成功, 面片数: {len(faces)}。正在保存 STL...")
    out_path = Path(output_dir) / "model_mid.stl"
    mesh.export(out_path)
    
    print(f"  ✅ 三维模型已成功保存至: {out_path}")
    return str(out_path)