import numpy as np
from pathlib import Path
from skimage import filters, morphology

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

def build_3d_model(mask_path: str, output_dir: str, *, label_id=1,
                   source_version=None, return_result=False, purpose="preview"):
    """Thin platform adapter; no second reconstruction or manifest implementation."""
    from backend.algorithms.reconstruction.pipeline import run_reconstruction

    result = run_reconstruction(mask_path, output_dir, label_id=label_id,
                                source_version=source_version, purpose=purpose)
    return result if return_result else result["lods"]["mid"]