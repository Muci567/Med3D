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
from backend.app.schemas.volume import CenterlineRequest, TissueRequest, MeshEditRequest, MaskEditRequest, MaskEditValidationRequest, ReconstructionRequest, ScreenshotReportRequest, SegmentationRequest
from backend.app.services.report_service import screenshot_report
from backend.app.tasks.manager import utc_now
from backend.io_formats.images import read_image, write_image
from backend.model_adapters import AI_TARGETS, sha256_file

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
        totalsegmentator_version = version("TotalSegmentator")
    except PackageNotFoundError:
        totalsegmentator_version = None
    try:
        torch_version = version("torch")
        import torch
        cpu_available = True
        cuda_available = bool(torch.cuda.is_available())
    except (PackageNotFoundError, ImportError):
        torch_version = None
        cpu_available = False
        cuda_available = False
    expected_version = "2.18.0"
    package_ready = totalsegmentator_version == expected_version and cpu_available
    weight_status = {
        str(identifier): bool(any((cache / "nnunet/results").glob(
            f"Dataset{identifier}_*/**/checkpoint_final.pth")))
        for identifier in (297, 298)
    }
    weights_ready = all(weight_status.values())
    if not package_ready:
        if totalsegmentator_version is None:
            readiness_message = "未安装 TotalSegmentator 或 PyTorch CPU 运行时。"
        elif totalsegmentator_version != expected_version:
            readiness_message = f"TotalSegmentator 版本不匹配：需要 {expected_version}，当前 {totalsegmentator_version}。"
        else:
            readiness_message = "未检测到 PyTorch CPU 运行时。"
    elif not weights_ready:
        missing = ", ".join(f"Dataset{identifier}" for identifier, ready in weight_status.items() if not ready)
        readiness_message = f"依赖已就绪，但缺少模型权重：{missing}。"
    else:
        readiness_message = "CPU 推理依赖和 Dataset297/298 权重均已就绪。"
    return {
        "methods": ["liver-ai", "organs-ai", "threshold", "region-grow"],
        "ai_targets": [{"name": name, **definition} for name, definition in AI_TARGETS.items()],
        "organs_ai_ready": package_ready and weights_ready,
        "liver_ai_ready": package_ready and weights_ready,
        "liver_ai_message": "TotalSegmentator 2.18.0，肝脏，3 mm fast，CPU 可运行。" if package_ready and weights_ready else readiness_message,
        "ai_runtime": {
            "package": "TotalSegmentator",
            "required_version": expected_version,
            "installed_version": totalsegmentator_version,
            "torch_version": torch_version,
            "cpu_available": cpu_available,
            "cuda_available": cuda_available,
            "package_ready": package_ready,
            "weights": weight_status,
            "weights_ready": weights_ready,
            "model_cache": str(cache),
            "ready": package_ready and weights_ready,
            "message": readiness_message,
        },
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
    source_kind: Literal["unverified", "public", "synthetic"] = Form("unverified"),
    source_name: str = Form("", max_length=160),
    source_url: str = Form("", max_length=1000),
    source_license: str = Form("", max_length=256),
):
    from urllib.parse import urlparse
    if source_url and (urlparse(source_url).scheme not in {"http", "https"} or not urlparse(source_url).netloc):
        raise HTTPException(422, "来源地址须为 HTTP/HTTPS 链接。")
    if source_kind == "public" and (not source_name.strip() or not source_url):
        raise HTTPException(422, "公开数据须登记来源名称和链接；未经核验的影像请选择来源待核实。")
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
            "provenance": {"kind": source_kind, "name": source_name.strip(), "url": source_url,
                           "license": source_license.strip(), "verification": "user_declared" if source_kind != "unverified" else "not_verified",
                           "source_file_sha256": sha256_file(folder / "source.nii.gz")},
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
    return submit(request, case_id, "segmentation", parameters.model_dump(mode="json", exclude_none=True))


@router.post("/cases/{case_id}/reconstruct", status_code=202)
def reconstruct(request: Request, case_id: str, parameters: ReconstructionRequest):
    return submit(request, case_id, "reconstruction", parameters.model_dump(mode="json", exclude_none=True))


@router.post("/cases/{case_id}/centerline", status_code=202)
def centerline(request: Request, case_id: str, parameters: CenterlineRequest):
    return submit(request, case_id, "centerline", parameters.model_dump(mode="json", exclude_none=True))


@router.post("/cases/{case_id}/tissues", status_code=202)
def tissues(request: Request, case_id: str, parameters: TissueRequest):
    return submit(request, case_id, "tissues", parameters.model_dump(mode="json", exclude_none=True))


@router.post("/cases/{case_id}/mesh-edits", status_code=202)
def mesh_edit(request: Request, case_id: str, parameters: MeshEditRequest):
    return submit(request, case_id, "mesh-edit", parameters.model_dump(mode="json", exclude_none=True))


@router.get("/tasks/{task_id}/topology")
def mesh_topology(request: Request, task_id: str):
    import trimesh
    task = task_or_404(request, task_id)
    if task["kind"] not in {"reconstruction", "mesh-edit"} or task["status"] != "SUCCESS":
        raise HTTPException(409, "仅成功模型可读取拓扑。")
    manifest = task["result"]["manifest"]
    path = manager(request).task_dir(task_id) / "result" / manifest["lods"][manifest["default_lod"]]["file"]
    mesh = trimesh.load_mesh(path, process=True)
    return {"model_task_id": task_id, "source_task_id": task["source_task_id"], "coordinate_system": "RAS", "unit": "mm",
            "vertices_ras_mm": mesh.vertices.tolist(), "faces": mesh.faces.tolist()}


@router.get("/cases/{case_id}/versions")
def mask_versions(request: Request, case_id: str):
    case_or_404(request, case_id)
    return {"versions": manager(request).versions(case_id)}


@router.post("/cases/{case_id}/mask-edits", status_code=202)
def mask_edit(request: Request, case_id: str, parameters: MaskEditRequest):
    return submit(request, case_id, "mask-edit", parameters.model_dump(mode="json", exclude_none=True))


@router.post("/cases/{case_id}/mask-edits/validate")
def validate_edit(request: Request, case_id: str, parameters: MaskEditValidationRequest):
    from backend.mask_edit import validate_mask_edit

    store = manager(request)
    source_id = str(parameters.source_task_id)

    def check_source():
        case = case_or_404(request, case_id)
        if case.get("active_task_id") or case.get("segmentation_task_id") != source_id:
            raise HTTPException(409, "病例忙碌或分割版本已变化，请刷新病例后重试。")

    with store.lock:
        check_source()
    # Published runs are immutable. Do the expensive dry run outside the queue
    # lock, then check again in case another request advanced the case meanwhile.
    try:
        result = validate_mask_edit(store.task_dir(source_id) / "result", [
            operation.model_dump(mode="json", exclude_none=True) for operation in parameters.operations
        ])
    except ValueError as exc:
        index = getattr(exc, "operation_index", None)
        raise HTTPException(422, {"message": str(exc), "operation_index": index}) from exc
    with store.lock:
        check_source()
    return {**result, "source_task_id": source_id}


@router.post("/tasks/{task_id}/report")
def captured_report(request: Request, task_id: str, parameters: ScreenshotReportRequest):
    store = manager(request)
    with store.lock:
        task = task_or_404(request, task_id)
        case = case_or_404(request, task["case_id"])
        if (task["kind"] not in {"reconstruction", "mesh-edit"} or task["status"] != "SUCCESS"
                or case.get("reconstruction_task_id") != task_id
                or case.get("segmentation_task_id") != task["source_task_id"]
                or case.get("active_task_id")):
            raise HTTPException(409, "仅当前分割对应的成功模型可生成截图报告，请刷新病例。")
        try:
            data = screenshot_report(task, parameters.screenshot_base64)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f'attachment; filename="MedRecon-{task_id[:8]}-report.docx"',
                             "Cache-Control": "no-store"})


@router.get("/tasks/{task_id}")
def get_task(request: Request, task_id: str):
    return task_or_404(request, task_id)


@router.get("/tasks/{task_id}/files/{filename:path}")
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
    if (source["case_id"] != task["case_id"] or source["kind"] not in {"segmentation", "mask-edit"}
            or source["status"] != "SUCCESS"):
        raise HTTPException(409, "重建任务的源分割记录不一致。")
    try:
        result = surface_preview(
            manager(request).task_dir(source["task_id"]) / "result/mask.nii.gz",
            task.get("target_label_id") or source["result"]["target"]["label_id"],
            smoothing_iterations=task["parameters"]["smoothing_iterations"],
        )
    except (ValueError, OSError) as exc:
        raise HTTPException(422, f"观察预览生成失败：{exc}") from exc
    result.update(task_id=task_id, source_task_id=source["task_id"], case_id=task["case_id"])
    return result


@router.get("/cases/{case_id}/mpr")
def mpr_preview(
    request: Request, case_id: str,
    plane: Literal["axial", "coronal", "sagittal"] = Query("axial"),
    index: int | None = Query(None, ge=0),
    overlay: bool = True, window_center: float = Query(40, allow_inf_nan=False),
    window_width: float = Query(400, gt=0, allow_inf_nan=False),
    label_id: int | None = Query(None, ge=1, le=255),
    run: str | None = Query(None, max_length=36),
):
    """Render a physical-axis MPR preview from the current source grid."""
    case = case_or_404(request, case_id)
    if run is not None and run != (case.get("segmentation_task_id") or ""):
        raise HTTPException(409, "病例分割版本已变化，请刷新病例后再查看或编辑。")
    store = manager(request)
    volume = read_image(store.case_dir(case_id) / "source.nii.gz", modality=case["geometry"]["modality"])
    axis = {"sagittal": 0, "coronal": 1, "axial": 2}[plane]
    axis_size = volume.data.shape[axis]
    selected_index = axis_size // 2 if index is None else index
    if selected_index >= axis_size:
        raise HTTPException(422, "MPR 层号超出源影像范围。")
    if plane == "axial":
        plane_data = volume.data[:, :, selected_index].T[::-1]
        width_mm, height_mm = volume.data.shape[0] * volume.spacing[0], volume.data.shape[1] * volume.spacing[1]
    elif plane == "coronal":
        plane_data = volume.data[:, selected_index, :].T[::-1]
        width_mm, height_mm = volume.data.shape[0] * volume.spacing[0], volume.data.shape[2] * volume.spacing[2]
    else:
        plane_data = volume.data[selected_index, :, :].T[::-1]
        width_mm, height_mm = volume.data.shape[1] * volume.spacing[1], volume.data.shape[2] * volume.spacing[2]
    gray = np.clip((plane_data - (window_center - window_width / 2)) / window_width, 0, 1)
    rgb = np.repeat((gray * 255).astype(np.uint8)[:, :, None], 3, axis=2)
    if overlay and case.get("segmentation_task_id"):
        task = store.get_task(case["segmentation_task_id"])
        targets = task["result"].get("targets", [task["result"]["target"]])
        selected_id = label_id or task["result"]["target"]["label_id"]
        if selected_id not in {target["label_id"] for target in targets}:
            raise HTTPException(422, "该标签不在当前分割字典中。")
        mask = read_image(store.task_dir(task["task_id"]) / "result/mask.nii.gz", kind="label")
        assert_same_grid(volume, mask)
        if plane == "axial":
            selected = mask.data[:, :, selected_index].T[::-1] == selected_id
        elif plane == "coronal":
            selected = mask.data[:, selected_index, :].T[::-1] == selected_id
        else:
            selected = mask.data[selected_index, :, :].T[::-1] == selected_id
        rgb[selected] = (0.6 * rgb[selected] + 0.4 * np.array([220, 65, 65])).astype(np.uint8)
    image = Image.fromarray(rgb)
    scale = min(768 / max(width_mm, 1), 768 / max(height_mm, 1), 1)
    image = image.resize((max(1, round(width_mm * scale)), max(1, round(height_mm * scale))))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return Response(buffer.getvalue(), media_type="image/png", headers={"Cache-Control": "no-store"})


@router.get("/cases/{case_id}/preview")
def preview(
    request: Request, case_id: str, z: int = Query(0, ge=0),
    overlay: bool = True, window_center: float = Query(40, allow_inf_nan=False),
    window_width: float = Query(400, gt=0, allow_inf_nan=False),
    label_id: int | None = Query(None, ge=1, le=255),
    run: str | None = Query(None, max_length=36),
):
    case = case_or_404(request, case_id)
    if run is not None and run != (case.get("segmentation_task_id") or ""):
        raise HTTPException(409, "病例分割版本已变化，请刷新病例后再查看或编辑。")
    store = manager(request)
    volume = read_image(store.case_dir(case_id) / "source.nii.gz", modality=case["geometry"]["modality"])
    if z >= volume.data.shape[2]:
        raise HTTPException(422, "Z 层号超出源影像范围。")
    plane = volume.data[:, :, z].T[::-1]
    gray = np.clip((plane - (window_center - window_width / 2)) / window_width, 0, 1)
    rgb = np.repeat((gray * 255).astype(np.uint8)[:, :, None], 3, axis=2)
    if overlay and case.get("segmentation_task_id"):
        task = store.get_task(case["segmentation_task_id"])
        targets = task["result"].get("targets", [task["result"]["target"]])
        selected_id = label_id or task["result"]["target"]["label_id"]
        if selected_id not in {target["label_id"] for target in targets}:
            raise HTTPException(422, "该标签不在当前分割字典中。")
        mask = read_image(store.task_dir(task["task_id"]) / "result/mask.nii.gz", kind="label")
        assert_same_grid(volume, mask)
        selected = mask.data[:, :, z].T[::-1] == selected_id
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
