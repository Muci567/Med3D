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

from backend.app.services.pipeline_service import run_auto_segmentation, get_volume_stats, build_3d_model
from backend.io_formats.reports.report_gen import generate_report

router = APIRouter()

# 统一路径配置
BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent.parent
WORKSPACE = BASE_DIR / "workspace"
WORKSPACE.mkdir(exist_ok=True)

INPUT_FILE = WORKSPACE / "input.nii.gz"
DICOM_DIR = WORKSPACE / "dicom_series" # 新增：DICOM 文件夹路径
MASK_FILE = WORKSPACE / "mask.nii.gz"
STL_FILE = WORKSPACE / "model_mid.stl"
PREVIEW_FILE = WORKSPACE / "preview.png"

# 【核心修改】支持多文件接收与格式分流
@router.post("/upload")
async def upload_files(
    files: List[UploadFile] = File(...), 
    uploadType: str = Form("nifti")
):
    # 清空旧数据，防止干扰
    if INPUT_FILE.exists(): INPUT_FILE.unlink()
    if DICOM_DIR.exists(): shutil.rmtree(DICOM_DIR)

    if uploadType == "nifti":
        # NIfTI 模式，取第一个文件
        with open(INPUT_FILE, "wb") as buffer:
            shutil.copyfileobj(files[0].file, buffer)
        print(f"\n✅ [API] 收到 NIfTI 文件: {files[0].filename}")
        return {"status": "success", "filename": files[0].filename}
    else:
        # DICOM 模式，接收所有文件存入文件夹
        DICOM_DIR.mkdir(parents=True, exist_ok=True)
        for file in files:
            file_path = DICOM_DIR / file.filename
            with open(file_path, "wb") as buffer:
                shutil.copyfileobj(file.file, buffer)
        print(f"\n✅ [API] 收到 DICOM 文件夹，共 {len(files)} 张切片")
        return {"status": "success", "filename": f"DICOM ({len(files)} slices)"}

@router.post("/segment")
async def segment(algorithm: str = "nnunet"):
    # 智能识别输入来源
    if DICOM_DIR.exists() and any(DICOM_DIR.iterdir()):
        input_path = DICOM_DIR
    elif INPUT_FILE.exists():
        input_path = INPUT_FILE
    else:
        raise HTTPException(status_code=400, detail="未找到影像数据")
    
    print(f"\n🔥 [API] 开始执行分割, 算法: {algorithm}, 输入: {input_path}")
    if MASK_FILE.exists(): MASK_FILE.unlink()
    
    run_auto_segmentation(str(input_path), str(MASK_FILE), algorithm=algorithm)
    return {"status": "success"}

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
    if STL_FILE.exists(): STL_FILE.unlink()
    
    try:
        mesh_path = build_3d_model(str(MASK_FILE), str(WORKSPACE))
        mesh = trimesh.load(mesh_path)
        
        # 生成 Manifest.json 数据清单
        manifest = {
            "format": "STL",
            "coordinate_system": "RAS",
            "unit": "mm",
            "timestamp": datetime.datetime.now().isoformat(),
            "mesh_info": {"faces": len(mesh.faces), "is_watertight": bool(mesh.is_watertight)}
        }
        with open(WORKSPACE / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=4)

        print(f"🎉 [API] 重建完成，面片数: {len(mesh.faces)}")
        return {
            "status": "success", 
            "mesh_name": Path(mesh_path).name,
            "faces": len(mesh.faces),
            "is_watertight": bool(mesh.is_watertight)
        }
    except Exception as e:
        print(f"❌ [API 报错] {e}")
        raise HTTPException(status_code=500, detail=str(e))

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
async def create_report():
    stats = get_volume_stats(str(MASK_FILE))
    report_path = WORKSPACE / "report.docx"
    mock_case_info = {"anon_code": "CASE-001", "body_part": "靶区", "modality": "CT", "timestamp": datetime.datetime.now().strftime("%Y-%m-%d")}
    vol_dict = {"靶区体积": stats["volume_ml"] * 1000.0}
    generate_report(case_info=mock_case_info, output_path=str(report_path), volume_data=vol_dict)
    return {"status": "success"}

@router.get("/download_report")
async def download_report():
    file_path = WORKSPACE / "report.docx"
    if file_path.exists():
        return FileResponse(file_path, filename="MedRecon_Report.docx")
    raise HTTPException(status_code=404)