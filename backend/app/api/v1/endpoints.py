"""Case-scoped HTTP contracts for the three project modules."""
from importlib.metadata import PackageNotFoundError, version
from io import BytesIO
from pathlib import Path
import shutil
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
import numpy as np
from nibabel.filebasedimages import ImageFileError
from PIL import Image

from backend.algorithms.volume import assert_same_grid
from backend.algorithms.reconstruction.pipeline import surface_preview
from backend.app.schemas.volume import ReconstructionRequest, SegmentationRequest
from backend.app.tasks.manager import utc_now
from backend.io_formats.images import read_image, write_image

router = APIRouter()


def manager(request):
    return request.app.state.tasks


def case_or_404(request, case_id):
    try:
        return manager(request).get_case(case_id)
    except KeyError:
        raise HTTPException(404, "病例不存在。") from None


def task_or_404(request, task_id):
    try:
        return manager(request).get_task(task_id)
    except KeyError:
        raise HTTPException(404, "任务不存在。") from None


@router.get("/capabilities")
def capabilities(request: Request):
    cache = manager(request).model_cache
    try:
        installed = version("TotalSegmentator") == "2.18.0"
    except PackageNotFoundError:
        installed = False
    weights = all(any((cache / "nnunet/results").glob(f"Dataset{identifier}_*/**/checkpoint_final.pth")) for identifier in (297, 298))
    return {
        "methods": ["liver-ai", "threshold", "region-grow"],
        "liver_ai_ready": installed and weights,
        "liver_ai_message": "TotalSegmentator 2.18.0，肝脏，3 mm fast" if installed and weights else "请安装 ai 依赖并下载 Dataset297/298 权重，详见平台联调说明。",
        "execution": "single_process_local_queue",
    }


@router.get("/cases")
def list_cases(request: Request):
    return {"cases": manager(request).list_cases()}


@router.post("/cases", status_code=201)
def upload_case(
    request: Request,
    files: list[UploadFile] = File(...),
    upload_type: Literal["nifti", "dicom"] = Form("nifti"),
    modality: Literal["CT", "MR", "UNKNOWN"] = Form("CT"),
    series_uid: str | None = Form(None),
):
    if not files or (upload_type == "nifti" and len(files) != 1):
        raise HTTPException(422, "NIfTI 模式请选择一个 .nii 或 .nii.gz 文件。")
    name = files[0].filename or ""
    if upload_type == "nifti" and not name.lower().endswith((".nii", ".nii.gz")):
        raise HTTPException(422, "仅接受 .nii 或 .nii.gz 文件。")
    store = manager(request)
    case_id = str(uuid4())
    folder = store.case_dir(case_id)
    raw = folder / "input"
    raw.mkdir(parents=True, exist_ok=False)
    total = 0
    try:
        for index, upload in enumerate(files):
            # Never use client-supplied paths as server filenames.
            filename = ("volume.nii.gz" if name.lower().endswith(".gz") else "volume.nii") if upload_type == "nifti" else f"{index:06d}.dcm"
            with (raw / filename).open("xb") as target:
                while chunk := upload.file.read(1024 * 1024):
                    total += len(chunk)
                    if total > 2 * 1024**3:
                        raise HTTPException(413, "单个病例上传总量不能超过 2 GiB。")
                    target.write(chunk)
        input_path = raw / filename if upload_type == "nifti" else raw
        try:
            volume = read_image(input_path, modality=modality, series_uid=series_uid)
        except (ValueError, RuntimeError, OSError, ImageFileError, EOFError) as exc:
            raise HTTPException(422, f"影像读取失败：{exc}") from exc
        write_image(volume, folder / "source.nii.gz")
        case = {
            "case_id": case_id, "created_at": utc_now(),
            "display_name": Path(name.replace("\\", "/")).name[:160] if upload_type == "nifti" else f"DICOM · {len(files)} 层",
            "upload_type": upload_type, "geometry": volume.metadata(),
            "segmentation_task_id": None, "reconstruction_task_id": None,
            "active_task_id": None, "latest_task_id": None,
        }
        store.add_case(case)
        return case
    except Exception:
        shutil.rmtree(folder)
        raise
    finally:
        for upload in files:
            upload.file.close()


@router.get("/cases/{case_id}")
def get_case(request: Request, case_id: str):
    return case_or_404(request, case_id)


def submit(request, case_id, kind, parameters):
    case_or_404(request, case_id)
    try:
        return manager(request).submit(case_id, kind, parameters)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/cases/{case_id}/segment", status_code=202)
def segment(request: Request, case_id: str, parameters: SegmentationRequest):
    return submit(request, case_id, "segmentation", parameters.model_dump())


@router.post("/cases/{case_id}/reconstruct", status_code=202)
def reconstruct(request: Request, case_id: str, parameters: ReconstructionRequest):
    return submit(request, case_id, "reconstruction", parameters.model_dump())


@router.get("/tasks/{task_id}")
def get_task(request: Request, task_id: str):
    return task_or_404(request, task_id)


@router.get("/tasks/{task_id}/files/{filename}")
def download(request: Request, task_id: str, filename: str):
    task = task_or_404(request, task_id)
    if task["status"] != "SUCCESS":
        raise HTTPException(409, "任务尚未成功完成。")
    if filename not in task["result"]["files"]:
        raise HTTPException(404, "该文件不在任务结果清单中。")
    path = manager(request).task_dir(task_id) / "result" / filename
    if not path.is_file():
        raise HTTPException(404, "结果文件不存在。")
    media = "application/json" if filename.endswith(".json") else "application/vnd.openxmlformats-officedocument.wordprocessingml.document" if filename.endswith(".docx") else "application/octet-stream"
    return FileResponse(path, media_type=media, filename=filename)


@router.get("/tasks/{task_id}/surface-preview")
def failed_surface_preview(request: Request, task_id: str):
    """Task-bound observation only; failed jobs retain blocked file downloads."""
    task = task_or_404(request, task_id)
    error = task.get("error") or {}
    quality_failure = error.get("code") == "MESH_QUALITY_FAILED" or (
        error.get("code") == "INVALID_INPUT"
        and error.get("message", "").startswith("Mesh quality check failed:")
    )
    if task["kind"] != "reconstruction" or task["status"] != "FAILED" or not quality_failure:
        raise HTTPException(409, "仅质检失败的重建任务可使用观察预览。")
    source = task_or_404(request, task["source_task_id"])
    if (source["case_id"] != task["case_id"] or source["kind"] != "segmentation"
            or source["status"] != "SUCCESS"):
        raise HTTPException(409, "重建任务的源分割记录不一致。")
    try:
        result = surface_preview(
            manager(request).task_dir(source["task_id"]) / "result/mask.nii.gz",
            source["result"]["target"]["label_id"],
            smoothing_iterations=task["parameters"]["smoothing_iterations"],
        )
    except (ValueError, OSError) as exc:
        raise HTTPException(422, f"观察预览生成失败：{exc}") from exc
    result.update(task_id=task_id, source_task_id=source["task_id"], case_id=task["case_id"])
    return result


@router.get("/cases/{case_id}/preview")
def preview(
    request: Request, case_id: str, z: int = Query(0, ge=0),
    overlay: bool = True, window_center: float = Query(40, allow_inf_nan=False),
    window_width: float = Query(400, gt=0, allow_inf_nan=False),
):
    case = case_or_404(request, case_id)
    store = manager(request)
    volume = read_image(store.case_dir(case_id) / "source.nii.gz", modality=case["geometry"]["modality"])
    if z >= volume.data.shape[2]:
        raise HTTPException(422, "Z 层号超出源影像范围。")
    plane = volume.data[:, :, z].T[::-1]
    gray = np.clip((plane - (window_center - window_width / 2)) / window_width, 0, 1)
    rgb = np.repeat((gray * 255).astype(np.uint8)[:, :, None], 3, axis=2)
    if overlay and case.get("segmentation_task_id"):
        task = store.get_task(case["segmentation_task_id"])
        mask = read_image(store.task_dir(task["task_id"]) / "result/mask.nii.gz", kind="label")
        assert_same_grid(volume, mask)
        selected = mask.data[:, :, z].T[::-1] == task["result"]["target"]["label_id"]
        rgb[selected] = (0.6 * rgb[selected] + 0.4 * np.array([220, 65, 65])).astype(np.uint8)
    image = Image.fromarray(rgb)
    # Preserve physical aspect ratio without changing the source grid or mesh.
    width = max(1, round(volume.data.shape[0] * volume.spacing[0]))
    height = max(1, round(volume.data.shape[1] * volume.spacing[1]))
    scale = min(768 / width, 768 / height, 1)
    image = image.resize((max(1, round(width * scale)), max(1, round(height * scale))))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return Response(buffer.getvalue(), media_type="image/png", headers={"Cache-Control": "no-store"})
