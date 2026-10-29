from fastapi import APIRouter, File, UploadFile, HTTPException, Form
from fastapi.responses import FileResponse
from typing import List
import shutil
from pathlib import Path
import matplotlib.pyplot as plt
import numpy as np
import trimesh
import datetime
import json
import base64
from pydantic import BaseModel

from backend.app.services.pipeline_service import run_auto_segmentation, get_volume_stats, build_3d_model
from backend.io_formats.reports.report_gen import generate_report

router = APIRouter()

BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent.parent
WORKSPACE = BASE_DIR / "workspace"
WORKSPACE.mkdir(exist_ok=True)

INPUT_FILE = WORKSPACE / "input.nii.gz"
DICOM_DIR = WORKSPACE / "dicom_series"
MASK_FILE = WORKSPACE / "mask.nii.gz"
STL_FILE = WORKSPACE / "model_mid.stl"
BACKUP_STL = WORKSPACE / "model_backup.stl"
PREVIEW_FILE = WORKSPACE / "preview.png"

# --- 数据模型定义 ---
class EditRequest(BaseModel):
    x: int
    y: int
    z: int
    radius: int
    action: str # fill 或 erase

class ReportRequest(BaseModel):
    screenshot_base64: str = None

# --- 原有接口 ---
@router.post("/upload")
async def upload_files(
    files: List[UploadFile] = File(...), 
    uploadType: str = Form("nifti")
):
    if INPUT_FILE.exists(): INPUT_FILE.unlink()
    if DICOM_DIR.exists(): shutil.rmtree(DICOM_DIR)

    if uploadType == "nifti":
        with open(INPUT_FILE, "wb") as buffer:
            shutil.copyfileobj(files[0].file, buffer)
        return {"status": "success", "filename": files[0].filename}
    else:
        DICOM_DIR.mkdir(parents=True, exist_ok=True)
        for file in files:
            file_path = DICOM_DIR / file.filename
            with open(file_path, "wb") as buffer:
                shutil.copyfileobj(file.file, buffer)
        return {"status": "success", "filename": f"DICOM ({len(files)} slices)"}

@router.post("/segment")
async def segment(algorithm: str = "nnunet"):
    if DICOM_DIR.exists() and any(DICOM_DIR.iterdir()):
        input_path = DICOM_DIR
    elif INPUT_FILE.exists():
        input_path = INPUT_FILE
    else:
        raise HTTPException(status_code=400, detail="未找到影像数据")
    
    print(f"\n🔥 [API] 开始执行分割, 算法: {algorithm}")
    
    temp_mask = WORKSPACE / "mask_temp.nii.gz"
    try:
        run_auto_segmentation(str(input_path), str(temp_mask), algorithm=algorithm)
        if temp_mask.exists():
            if MASK_FILE.exists(): MASK_FILE.unlink()
            temp_mask.rename(MASK_FILE)
        return {"status": "success"}
    except Exception as e:
        if temp_mask.exists(): temp_mask.unlink()
        raise HTTPException(status_code=500, detail=f"算法执行失败: {str(e)}")

@router.get("/volume")
async def get_volume():
    if not MASK_FILE.exists():
        raise HTTPException(status_code=400, detail="尚未生成掩膜")
    stats = get_volume_stats(str(MASK_FILE))
    return {"status": "success", "data": stats}

@router.post("/reconstruct")
async def reconstruct():
    if not MASK_FILE.exists():
        raise HTTPException(status_code=400, detail="尚未生成掩膜")
    
    print(f"\n🚀 [API] 开始三维重建")
    
    if STL_FILE.exists():
        shutil.copy(STL_FILE, BACKUP_STL)
        
    try:
        mesh_path = build_3d_model(str(MASK_FILE), str(WORKSPACE))
        
        if not Path(mesh_path).exists():
            raise ValueError("算法未生成 STL 文件")
            
        mesh = trimesh.load(mesh_path)
        
        manifest = {
            "format": "STL",
            "coordinate_system": "RAS",
            "unit": "mm",
            "timestamp": datetime.datetime.now().isoformat(),
            "mesh_info": {"faces": len(mesh.faces), "is_watertight": bool(mesh.is_watertight)}
        }
        with open(WORKSPACE / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=4)

        if BACKUP_STL.exists(): BACKUP_STL.unlink()

        return {
            "status": "success", 
            "mesh_name": Path(mesh_path).name,
            "faces": len(mesh.faces),
            "is_watertight": bool(mesh.is_watertight)
        }
    except Exception as e:
        if BACKUP_STL.exists():
            shutil.copy(BACKUP_STL, STL_FILE)
            BACKUP_STL.unlink()
            
        print(f"❌ [API 报错] 重建失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# --- 新增：手动编辑掩膜接口 (精准防越界版) ---
@router.post("/mask/edit")
async def edit_mask(req: EditRequest):
    from backend.io_formats.images import read_image, write_image
    from backend.algorithms.volume import ImageVolume
    
    if not MASK_FILE.exists():
        raise HTTPException(status_code=400, detail="尚未生成掩膜")
        
    try:
        vol = read_image(str(MASK_FILE), kind="label")
        data = np.array(vol.data, dtype=np.uint8)
        
        # 【核心修复】坐标严格限制在 (X, Y, Z) 的维度内
        x = min(max(0, req.x), data.shape[0] - 1)
        y = min(max(0, req.y), data.shape[1] - 1)
        z = min(max(0, req.z), data.shape[2] - 1)
        r = req.radius
        
        # 计算边界
        x_min, x_max = max(0, x-r), min(data.shape[0], x+r+1)
        y_min, y_max = max(0, y-r), min(data.shape[1], y+r+1)
        z_min, z_max = max(0, z-r), min(data.shape[2], z+r+1)
        
        # 【核心修复】严格按照 (X, Y, Z) 生成网格
        xx, yy, zz = np.ogrid[x_min:x_max, y_min:y_max, z_min:z_max]
        mask_bool = (xx - x)**2 + (yy - y)**2 + (zz - z)**2 <= r**2
        
        # 【核心修复】严格按照 (X, Y, Z) 进行赋值
        if req.action == "fill":
            data[x_min:x_max, y_min:y_max, z_min:z_max][mask_bool] = 1
        else:
            data[x_min:x_max, y_min:y_max, z_min:z_max][mask_bool] = 0
            
        new_vol = ImageVolume(data=data, affine=vol.affine, kind="label")
        write_image(new_vol, str(MASK_FILE))
        return {"status": "success", "message": "修改成功"}
    except Exception as e:
        print(f"❌ [编辑报错] {e}")
        raise HTTPException(status_code=500, detail=f"修改失败: {str(e)}")

@router.get("/download_stl/{filename}")
async def download_stl(filename: str):
    if STL_FILE.exists():
        return FileResponse(STL_FILE, media_type="application/octet-stream", filename=filename)
    raise HTTPException(status_code=404)

@router.get("/download_manifest")
async def download_manifest():
    manifest_path = WORKSPACE / "manifest.json"
    if manifest_path.exists():
        return FileResponse(manifest_path, media_type="application/json", filename="manifest.json")
    raise HTTPException(status_code=404)

@router.get("/preview")
async def get_preview(z: int = -1):
    if not MASK_FILE.exists():
        raise HTTPException(status_code=400)
    
    from backend.io_formats.images import read_image
    vol = read_image(str(MASK_FILE), kind="label")
    data = vol.data
    mid_z = data.shape[2] // 2 if (z < 0 or z >= data.shape[2]) else z
    
    fig = plt.figure(figsize=(6, 6), facecolor='white')
    ax = fig.add_axes([0, 0, 1, 1]) 
    ax.imshow(data[:, :, mid_z], cmap='bone')
    ax.axis('off')
    fig.savefig(PREVIEW_FILE, dpi=150, bbox_inches='tight', pad_inches=0)
    plt.close()
    return FileResponse(PREVIEW_FILE, media_type="image/png")

@router.post("/report")
async def create_report(req: ReportRequest = None):
    stats = get_volume_stats(str(MASK_FILE))
    report_path = WORKSPACE / "report.docx"
    
    screenshot_path = None
    if req and req.screenshot_base64:
        img_data = req.screenshot_base64.split(",")[1]
        screenshot_path = WORKSPACE / "3d_screenshot.png"
        with open(screenshot_path, "wb") as f:
            f.write(base64.b64decode(img_data))

    mock_case_info = {"anon_code": "CASE-001", "body_part": "靶区", "modality": "CT", "timestamp": datetime.datetime.now().strftime("%Y-%m-%d")}
    vol_dict = {"靶区体积": stats["volume_ml"] * 1000.0}
    
    generate_report(
        case_info=mock_case_info, 
        output_path=str(report_path), 
        screenshot_path=str(screenshot_path) if screenshot_path else None,
        volume_data=vol_dict
    )
    return {"status": "success"}

@router.get("/download_report")
async def download_report():
    file_path = WORKSPACE / "report.docx"
    if file_path.exists():
        return FileResponse(file_path, filename="MedRecon_Report.docx")
    raise HTTPException(status_code=404)