"""平台编排；不实现 AI、网格光顺或 STEP/IGS 转换算法。"""

import base64
import binascii
import copy
import datetime
import io
import json
import os
import re
import shutil
import inspect
import threading
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Literal

import numpy as np
from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from backend.app.services.pipeline_service import (
    build_3d_model,
    get_volume_stats,
    run_auto_segmentation,
)
from backend.io_formats.images import read_image, write_image
from backend.io_formats.reports.report_gen import generate_report

router = APIRouter()

BASE_DIR = Path(__file__).resolve().parents[4]
WORKSPACE = Path(
    os.environ.get(
        "MED3D_WORKSPACE",
        str(BASE_DIR / "workspace"),
    )
).resolve()

VERSIONS = WORKSPACE / "versions"
VERSIONS.mkdir(parents=True, exist_ok=True)

STATE_FILE = WORKSPACE / "platform_state.json"

# 本地单进程联调锁。
# 生产多 worker 应改用数据库事务或分布式锁。
LOCK = threading.RLock()
TASKS = {}
TASK_LOCK = threading.RLock()


def create_task(kind):
    task_id = uuid.uuid4().hex
    with TASK_LOCK:
        TASKS[task_id] = {"task_id": task_id, "kind": kind,
                          "status": "PENDING", "message": "任务已排队"}
    return task_id


def update_task(task_id, **values):
    with TASK_LOCK:
        if task_id in TASKS:
            TASKS[task_id].update(values)


def task_view(task_id):
    with TASK_LOCK:
        task = TASKS.get(task_id)
        if task is None:
            raise HTTPException(404, "任务不存在或已过期")
        return copy.deepcopy(task)


def ok(data=None):
    return {
        "code": 0,
        "message": "ok",
        "data": {} if data is None else data,
    }


def new_version():
    version = uuid.uuid4().hex
    directory = VERSIONS / version
    directory.mkdir()
    return version, directory


def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))

    # 兼容旧工作区，不删除、不移动已有文件。
    state = {
        "input": None,
        "mask": None,
        "mesh": None,
        "report": None,
    }

    source = WORKSPACE / "input.nii.gz"
    dicom = WORKSPACE / "dicom_series"

    if dicom.is_dir() and any(dicom.iterdir()):
        source = dicom

    if source.exists():
        state["input"] = {
            "id": "legacy",
            "path": str(source),
            "filename": source.name,
            "provenance": {
                "kind": "unknown",
                "basis": "旧成果来源未核验",
            },
        }

    mask = WORKSPACE / "mask.nii.gz"
    if mask.exists():
        state["mask"] = {
            "id": "legacy",
            "path": str(mask),
            "input_id": "legacy",
            "provenance": {
                "kind": "unknown",
                "basis": "旧掩膜来源未核验",
            },
        }

    mesh = WORKSPACE / "model_mid.stl"
    if mesh.exists():
        state["mesh"] = {
            "id": "legacy",
            "path": str(mesh),
            "mask_id": "legacy",
            "faces": None,
            "is_watertight": None,
            "coordinate_system": "unverified",
            "unit": "unverified",
        }

    report = WORKSPACE / "report.docx"
    if report.exists():
        state["report"] = {
            "id": "legacy",
            "path": str(report),
            "mask_id": "legacy",
        }

    return state


def commit(state):
    """所有成果写入成功后，原子切换当前状态引用。"""
    temporary = WORKSPACE / (uuid.uuid4().hex + ".json.tmp")

    try:
        temporary.write_text(
            json.dumps(state, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temporary, STATE_FILE)
    finally:
        temporary.unlink(missing_ok=True)


def require(state, key):
    entry = state.get(key)

    if not entry or not Path(entry["path"]).exists():
        raise HTTPException(400, f"尚无可用的 {key} 成果")

    return entry


def public_state(state):
    result = copy.deepcopy(state)

    # 不向前端暴露服务器绝对路径。
    for entry in result.values():
        if isinstance(entry, dict):
            entry.pop("path", None)
            entry.pop("manifest_path", None)

    mask = state.get("mask")
    source = state.get("input")
    mesh = state.get("mesh")

    result["mask_from_previous_input"] = bool(
        mask
        and source
        and mask.get("input_id") != source["id"]
    )

    result["mesh_stale"] = bool(
        mesh
        and (
            not mask
            or mesh["mask_id"] != mask["id"]
        )
    )

    if mesh:
        result["mesh"]["manifest_url"] = (
            f"/api/artifacts/{mesh['id']}/model_manifest.json"
            if mesh.get("manifest_path") else "/api/download_manifest"
        )
        result["mesh"]["url"] = (
            f"/api/artifacts/{mesh['id']}/model_mid.stl"
            if mesh["id"] != "legacy"
            else "/api/download_stl/model_mid.stl"
        )

    if mask:
        result["mask"]["metadata"] = read_image(
            mask["path"],
            kind="label",
        ).metadata()

    for key in ("tissues", "centerline"):
        entry = state.get(key)
        if entry:
            result[f"{key}_stale"] = not mask or entry["mask_id"] != mask["id"]

    return result


def provenance(names, declared):
    if declared != "unknown":
        return {
            "kind": declared,
            "basis": "用户声明，未经独立核验",
        }

    combined_names = " ".join(names).lower()

    if any(
        token in combined_names
        for token in ("fake", "synthetic", "demo")
    ):
        return {
            "kind": "synthetic",
            "basis": "文件名启发式识别，未经独立核验",
        }

    return {
        "kind": "unknown",
        "basis": "不能仅凭文件名或 DICOM 格式认定真实来源",
    }


class EditRequest(BaseModel):
    # RAS 物理坐标，单位毫米。
    x: float = Field(allow_inf_nan=False)
    y: float = Field(allow_inf_nan=False)
    z: float = Field(allow_inf_nan=False)

    # 球形画笔半径，单位毫米。
    radius: float = Field(
        gt=0,
        le=50,
        allow_inf_nan=False,
    )

    action: Literal["brush", "erase", "fill"]

    # 防止客户端在过期掩膜上提交编辑。
    mask_version: str


class ReportRequest(BaseModel):
    screenshot_base64: str | None = None


class PolygonRequest(BaseModel):
    mask_version: str
    slice_index: int = Field(ge=0, strict=True)
    points_xy: list[list[float]] | None = Field(default=None, min_length=3, max_length=1000)
    points_ras_mm: list[list[float]] | None = Field(default=None, min_length=3, max_length=1000)
    action: Literal["fill", "erase"] = "fill"
    label_id: int = Field(default=1, ge=1, le=255, strict=True)


class TissueRequest(BaseModel):
    mask_version: str
    label_ids: list[int] | None = Field(default=None, min_length=1, max_length=255)
    organ_type: Literal["lung_lobes", "vessels", "muscles", "ribs", "bone", "cartilage", "nerves", "tumor",
                        "liver", "liver_couinaud", "kidneys", "kidney_left", "kidney_right", "prostate",
                        "肺叶", "血管", "肌肉", "肋骨", "骨", "软骨", "神经", "肿瘤", "肝脏", "Couinaud肝段",
                        "肾脏", "左肾", "右肾", "前列腺"] | None = None
    # 默认仅提取已有标签；不得因器官数量预设静默丢弃前景。
    allow_components: bool = False
    keep_components: int | None = Field(default=None, ge=1, le=255, strict=True)
    min_volume_mm3: float = Field(default=0, ge=0, allow_inf_nan=False)


class CenterlineRequest(BaseModel):
    mask_version: str
    label_id: int = Field(default=1, ge=1, le=255, strict=True)
    keep_components: int | None = Field(default=None, ge=1, strict=True)


class CenterlinePathRequest(CenterlineRequest):
    structure_type: Literal["airway", "vessels", "bile_duct", "ureter"] = "vessels"
    seed_point_ras_mm: list[float] | None = Field(default=None, min_length=3, max_length=3)
    target_point_ras_mm: list[float] | None = Field(default=None, min_length=3, max_length=3)


class SolidExportRequest(BaseModel):
    mesh_version: str
    format: Literal["step", "igs"] = "step"


class SegmentRequest(BaseModel):
    algorithm: Literal["nnunet", "threshold", "region"] = "nnunet"
    lower: float | None = Field(default=None, allow_inf_nan=False)
    upper: float | None = Field(default=None, allow_inf_nan=False)
    seeds_ras_mm: list[list[float]] = Field(default_factory=list, max_length=10000)


def _run_segment_task(task_id, request):
    update_task(task_id, status="RUNNING", message="正在执行分割")
    try:
        with LOCK:
            state = load_state()
            source = require(state, "input")
            version, directory = new_version()
            target = directory / "mask.nii.gz"
        parameters = inspect.signature(run_auto_segmentation).parameters
        kwargs = {"algorithm": request.algorithm}
        for name in ("lower", "upper", "seeds_ras_mm"):
            if name in parameters:
                kwargs[name] = getattr(request, name)
        if request.algorithm == "region" and not all(
            name in parameters for name in ("lower", "upper", "seeds_ras_mm")
        ):
            raise HTTPException(400, "当前区域生长服务未暴露 lower/upper/seeds_ras_mm 参数，未发布掩膜")
        run_auto_segmentation(source["path"], str(target), **kwargs)
        labels = read_image(target, kind="label")
        if not np.any(labels.data):
            raise ValueError("分割结果为空，已保留旧掩膜")
        with LOCK:
            state = load_state()
            state["mask"] = {
                "id": version, "path": str(target), "input_id": source["id"],
                "provenance": source["provenance"], "algorithm": request.algorithm,
                "lower": request.lower, "upper": request.upper,
                "seeds_ras_mm": request.seeds_ras_mm,
                "implementation": "现有服务：nnunet=Otsu；threshold=HU>300；region=区域生长",
            }
            commit(state)
            result = public_state(state)
        update_task(task_id, status="SUCCESS", message="分割完成", result=result)
    except Exception as exc:
        update_task(task_id, status="FAILURE", message=str(exc), error=str(exc))


def _run_reconstruct_task(task_id, label_id):
    update_task(task_id, status="RUNNING", message="正在生成三维模型")
    try:
        with LOCK:
            state = load_state()
            mask = require(state, "mask")
            version, directory = new_version()
        import trimesh
        result = build_3d_model(mask["path"], str(directory), label_id=label_id,
                                source_version=mask["id"], return_result=True)
        target = Path(result["lods"]["mid"])
        if not target.is_file():
            raise ValueError("重建服务未在指定版本目录生成 model_mid.stl")
        mesh = trimesh.load(str(target), force="mesh")
        if len(mesh.faces) == 0 or not np.isfinite(mesh.vertices).all():
            raise ValueError("重建服务返回无效网格")
        manifest = result["manifest"]
        entry = {"id": version, "path": str(target), "mask_id": mask["id"],
                 "provenance": mask["provenance"], "faces": int(len(mesh.faces)),
                 "is_watertight": bool(mesh.is_watertight),
                 "coordinate_system": manifest["coordinate_system"], "unit": manifest["unit"],
                 "label_id": label_id, "manifest_path": result["manifest_path"],
                 "quality_check": manifest["lods"]["mid"]["quality_check"],
                 "warning": "预览检查通过不代表打印已验证；详见清单中的检查限制和误差统计"}
        with LOCK:
            state = load_state()
            state["mesh"] = entry
            commit(state)
            public = public_state(state)
        update_task(task_id, status="SUCCESS", message="三维重建完成", result=public)
    except Exception as exc:
        update_task(task_id, status="FAILURE", message=str(exc), error=str(exc))


@router.get("/tasks/{task_id}")
def get_task(task_id: str):
    return ok(task_view(task_id))


@router.post("/centerline/path")
def centerline_path(req: CenterlinePathRequest):
    from backend.algorithms.geometry.centerline import extract_centerline, save_centerline
    with LOCK:
        state = load_state(); mask = require(state, "mask")
        if req.mask_version != mask["id"]: raise HTTPException(409, "掩膜版本已变化")
        result = extract_centerline(read_image(mask["path"], kind="label"), label_id=req.label_id,
                                    keep_components=req.keep_components)
        result["structure_type"] = req.structure_type; result["source_version"] = mask["id"]
        version, directory = new_version()
        try:
            save_centerline(result, directory / "centerline_path.json")
            state["centerline"] = {"id": version, "path": str(directory / "centerline_path.json"),
                "mask_id": mask["id"], "url": f"/api/artifacts/{version}/centerline_path.json"}
            commit(state)
        except Exception:
            shutil.rmtree(directory); raise
        return ok({"version": version, "mask_version": mask["id"],
                   "url": state["centerline"]["url"], "result": result})


@router.post("/export/step")
def export_step(req: SolidExportRequest):
    """Export the current surface through an optional real CAD adapter.

    The route is kept at ``/export/step`` for backward compatibility even when
    ``format='igs'`` is requested.  Missing CAD support is reported as 501,
    rather than 400 (the request itself is valid), and no fake file is made.
    """
    with LOCK:
        mesh = require(load_state(), "mesh")
        if req.mesh_version != mesh["id"]:
            raise HTTPException(409, "模型版本已变化")
        from backend.io_formats.cad import CadAdapterUnavailable, export_solid
        version, directory = new_version()
        target = directory / f"model.{req.format}"
        try:
            export_solid(mesh["path"], target, format=req.format)
            if not target.is_file() or target.stat().st_size == 0:
                raise ValueError("CAD 适配器未生成有效文件")
            return FileResponse(target, filename=target.name, media_type="application/octet-stream")
        except CadAdapterUnavailable as exc:
            shutil.rmtree(directory, ignore_errors=True)
            raise HTTPException(501, str(exc)) from exc
        except Exception:
            # A failed conversion is never a published version.
            shutil.rmtree(directory, ignore_errors=True)
            raise


class MeshEditRequest(BaseModel):
    mesh_version: str
    face_indices: list[int] = Field(default_factory=list, max_length=100000)
    remove_faces: bool = False
    vertex_indices: list[int] = Field(default_factory=list, max_length=100000)
    translation_ras_mm: list[float] = Field(default=[0, 0, 0], min_length=3, max_length=3)
    merge_tolerance: float | None = Field(default=None, gt=0, le=1, allow_inf_nan=False)


@router.post("/mask/polygon")
def polygon_edit(req: PolygonRequest):
    from backend.algorithms.geometry.polygon_edit import edit_polygon
    with LOCK:
        state = load_state()
        mask = require(state, "mask")
        if req.mask_version != mask["id"]:
            raise HTTPException(409, "掩膜版本已变化")
        volume = read_image(mask["path"], kind="label")
        if (req.points_xy is None) == (req.points_ras_mm is None):
            raise ValueError("必须且只能提供 points_xy 或 points_ras_mm")
        points = req.points_xy
        if req.points_ras_mm is not None:
            indices = np.asarray([volume.world_to_index(p) for p in req.points_ras_mm])
            if not np.allclose(indices[:, 2], req.slice_index, atol=1e-5, rtol=0):
                raise ValueError("物理坐标多边形必须位于指定的网格 Z 切片上")
            # 消除 affine 往返在边界处的浮点噪声，不裁剪真正越界的点。
            indices = np.where(np.abs(indices - np.rint(indices)) < 1e-8, np.rint(indices), indices)
            points = indices[:, :2].tolist()
        edited = edit_polygon(volume,
                              slice_index=req.slice_index, points_xy=points,
                              action=req.action, label_id=req.label_id)
        version, directory = new_version()
        target = directory / "mask.nii.gz"
        try:
            write_image(edited, target)
            operation = {**edited.history[-1], "parent_id": mask["id"], "version": version}
            (directory / "polygon_edit.json").write_text(
                json.dumps(operation, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf-8")
            labels = Path(mask["path"]).with_name("label.json")
            if labels.is_file():
                shutil.copy2(labels, directory / "label.json")
            state["mask"] = {**mask, "id": version, "path": str(target),
                             "parent_id": mask["id"], "operation": operation}
            commit(state)
        except Exception:
            shutil.rmtree(directory)
            raise
        return ok(public_state(state))


@router.get("/state")
def get_state():
    with LOCK:
        return ok(public_state(load_state()))


@router.post("/upload")
def upload_files(
    files: list[UploadFile] = File(...),
    uploadType: Literal["nifti", "dicom"] = Form("nifti"),
    dataSource: Literal["real", "synthetic", "unknown"] = Form("unknown"),
):
    with LOCK:
        if not files or (
            uploadType == "nifti"
            and len(files) != 1
        ):
            raise HTTPException(
                400,
                "NIfTI 必须上传一个文件；DICOM 必须上传完整序列",
            )

        names = [file.filename or "" for file in files]

        if (
            uploadType == "nifti"
            and not names[0].lower().endswith((".nii", ".nii.gz"))
        ):
            raise HTTPException(
                400,
                "仅支持 .nii 或 .nii.gz",
            )

        version, directory = new_version()

        if uploadType == "dicom":
            target = directory / "dicom_series"
            target.mkdir()
        else:
            target = directory / (
                "input.nii.gz"
                if names[0].lower().endswith(".gz")
                else "input.nii"
            )

        for index, file in enumerate(files):
            # 不把客户端路径用于本地路径，避免穿越与同名覆盖。
            destination = (
                target / f"{index:06d}.dcm"
                if uploadType == "dicom"
                else target
            )

            with destination.open("wb") as output:
                shutil.copyfileobj(
                    file.file,
                    output,
                    length=1024 * 1024,
                )

            if destination.stat().st_size == 0:
                raise HTTPException(
                    400,
                    "不能上传空文件",
                )

        # 上传完整且影像读取校验成功后，才切换输入引用。
        # 失败不会删除旧输入、旧掩膜或旧模型。
        read_image(target)

        state = load_state()
        state["input"] = {
            "id": version,
            "path": str(target),
            "filename": (
                names[0]
                if uploadType == "nifti"
                else f"DICOM ({len(files)} slices)"
            ),
            "provenance": provenance(names, dataSource),
        }

        commit(state)

        return ok(public_state(state))


@router.post("/segment")
def segment(request: SegmentRequest, background_tasks: BackgroundTasks):
    with LOCK:
        require(load_state(), "input")
    task_id = create_task("segment")
    background_tasks.add_task(_run_segment_task, task_id, request)
    return ok({"task_id": task_id, "status": "PENDING", "message": "任务已排队"})


@router.get("/volume")
def get_volume():
    with LOCK:
        mask = require(
            load_state(),
            "mask",
        )

        return ok(
            {
                **get_volume_stats(mask["path"]),
                "mask_version": mask["id"],
            }
        )


@router.post("/mask/edit")
def edit_mask(req: EditRequest):
    with LOCK:
        state = load_state()
        mask = require(state, "mask")

        if req.mask_version != mask["id"]:
            raise HTTPException(
                409,
                "掩膜版本已变化，请刷新后重试",
            )

        volume = read_image(
            mask["path"],
            kind="label",
        )

        # 复用成员1提供的空间转换方法。
        center = volume.world_to_index(
            [req.x, req.y, req.z]
        )
        shape = np.asarray(volume.data.shape)

        if np.any(center < 0) or np.any(center > shape - 1):
            raise HTTPException(
                400,
                "RAS 毫米坐标位于掩膜范围外",
            )

        # M3 局部球形画笔：半径为毫米。
        # 这里只做交互编辑赋值，不做 AI、区域生长或网格算法。
        reach = req.radius / volume.spacing

        low = np.maximum(
            0,
            np.floor(center - reach).astype(int),
        )
        high = np.minimum(
            shape,
            np.ceil(center + reach).astype(int) + 1,
        )

        grid = np.ogrid[
            tuple(
                slice(int(a), int(b))
                for a, b in zip(low, high)
            )
        ]

        inside = sum(
            (
                (grid[i] - center[i])
                * volume.spacing[i]
            ) ** 2
            for i in range(3)
        ) <= req.radius ** 2

        data = volume.data.astype(
            np.uint8,
            copy=True,
        )

        region = data[
            tuple(
                slice(int(a), int(b))
                for a, b in zip(low, high)
            )
        ]

        region[inside] = (
            0
            if req.action == "erase"
            else 1
        )

        version, directory = new_version()
        target = directory / "mask.nii.gz"

        # 新版本写出失败，不触碰旧掩膜。
        write_image(
            replace(volume, data=data),
            target,
        )

        state["mask"] = {
            **mask,
            "id": version,
            "path": str(target),
            "parent_id": mask["id"],
        }

        commit(state)

        return ok(public_state(state))


@router.get("/preview")
def get_preview(z: int = Query(-1), hidden_labels: str = Query(""), v: str | None = Query(None)):
    from matplotlib.colors import hsv_to_rgb
    from matplotlib.image import imsave

    with LOCK:
        mask = require(
            load_state(),
            "mask",
        )

        if v is not None and v != mask["id"]:
            raise HTTPException(409, "切片掩膜版本已变化，请刷新状态")
        hidden = []
        if hidden_labels:
            parts = hidden_labels.split(",")
            if len(parts) > 255 or any(not p.isdigit() or not 1 <= int(p) <= 255 for p in parts):
                raise HTTPException(400, "隐藏标签必须是 1–255 的整数列表")
            hidden = [int(p) for p in parts]

        volume = read_image(
            mask["path"],
            kind="label",
        )

        index = (
            volume.data.shape[2] // 2
            if z == -1
            else z
        )

        if not 0 <= index < volume.data.shape[2]:
            raise HTTPException(
                400,
                "切片索引越界",
            )

        buffer = io.BytesIO()

        # 固定离散配色：同一标签跨切片保持同色，背景黑色；标签 1 保留白色。
        # 不能使用 vmin=0/vmax=1 的灰度映射，否则所有组织都会被裁剪成白色。
        labels = np.arange(256)
        hsv = np.column_stack(((labels * 0.618033988749895) % 1,
                               np.full(256, 0.7), np.full(256, 0.95)))
        palette = hsv_to_rgb(hsv)
        palette[0] = 0
        palette[1] = 1
        palette[hidden] = 0
        pixels = palette[volume.data[:, :, index].T.astype(np.uint8)]
        # 横轴 x、纵轴 y 向上，与前端点击换算保持一致。
        imsave(
            buffer,
            pixels,
            origin="lower",
            format="png",
        )

        return Response(
            buffer.getvalue(),
            media_type="image/png",
            headers={"Cache-Control": "no-store"},
        )


@router.post("/reconstruct")
def reconstruct(background_tasks: BackgroundTasks,
                 label_id: int = Query(1, ge=1, le=255)):
    with LOCK:
        require(load_state(), "mask")
    task_id = create_task("reconstruct")
    background_tasks.add_task(_run_reconstruct_task, task_id, label_id)
    return ok({"task_id": task_id, "status": "PENDING", "message": "任务已排队"})


@router.post("/multi-organ")
def multi_organ(req: TissueRequest):
    from backend.algorithms.reconstruction.multi_tissue import reconstruct_tissues
    from backend.algorithms.segmentation import separate_components
    with LOCK:
        state = load_state()
        mask = require(state, "mask")
        if req.mask_version != mask["id"]:
            raise HTTPException(409, "掩膜版本已变化")
        label_ids = req.label_ids
        volume = read_image(mask["path"], kind="label")
        selected_volume = None
        component_mode = False
        label_path = Path(mask["path"]).with_name("label.json")
        if req.organ_type is not None:
            aliases = {
                "肺叶": "lung_lobes", "血管": "vessels", "肌肉": "muscles", "肋骨": "ribs",
                "骨": "bone", "软骨": "cartilage", "神经": "nerves", "肿瘤": "tumor",
                "肝脏": "liver", "Couinaud肝段": "liver_couinaud", "肾脏": "kidneys",
                "左肾": "kidney_left", "右肾": "kidney_right", "前列腺": "prostate",
            }
            organ = aliases.get(req.organ_type, req.organ_type)
            tokens = {
                "lung_lobes": ("lung_lobe", "lung_upper_lobe", "lung_middle_lobe", "lung_lower_lobe", "肺叶", "肺上叶", "肺中叶", "肺下叶"),
                "vessels": ("vessel", "artery", "vein", "aorta", "血管", "动脉", "静脉"),
                "muscles": ("muscle", "iliopsoas", "autochthon", "gluteus", "肌肉", "腰大肌", "臀肌"),
                "ribs": ("rib_", "rib", "肋骨"),
                "bone": ("bone", "vertebra", "femur", "pelvis", "骨"),
                "cartilage": ("cartilage", "软骨"),
                "nerves": ("nerve", "神经"),
                "tumor": ("tumor", "tumour", "neoplasm", "肿瘤"),
                "liver": ("liver", "肝脏", "肝段"),
                "liver_couinaud": ("couinaud", "liver_segment", "肝段"),
                "kidneys": ("kidney", "肾脏", "左肾", "右肾"),
                "kidney_left": ("kidney_left", "left_kidney", "左肾"),
                "kidney_right": ("kidney_right", "right_kidney", "右肾"),
                "prostate": ("prostate", "前列腺"),
            }
            labels = json.loads(label_path.read_text(encoding="utf-8")).get("labels", {}) if label_path.is_file() else {}
            semantic_ids = []
            for key, value in labels.items():
                if not isinstance(value, dict):
                    continue
                name = str(value.get("name", "")).lower().replace("-", "_").replace(" ", "_")
                category = value.get("organ_type", value.get("category"))
                # 明确类别优先，避免“软骨”因包含“骨”而被误归入骨组织。
                category = aliases.get(str(category), str(category)) if category is not None else None
                category_matches = (
                    category == organ
                    or (organ == "kidneys" and category in {"kidney_left", "kidney_right"})
                    or (organ == "liver" and category == "liver_couinaud")
                )
                name_matches = any(token in name for token in tokens[organ])
                matched = category_matches or name_matches
                if organ == "bone" and ("cartilage" in name or "软骨" in name):
                    matched = False
                if matched:
                    if str(key).isdigit() and 1 <= int(key) <= 255:
                        semantic_ids.append(int(key))
            # 显式 ID 是人工确认的已有标签，不按器官名称重新编号或猜测身份。
            label_ids = list(req.label_ids) if req.label_ids is not None else sorted(set(semantic_ids))
            if not label_ids:
                if not req.allow_components:
                    raise HTTPException(400, "当前掩膜缺少该组织的语义标签，请指定已有 Label ID 或启用连通域分离")
                if organ not in {"lung_lobes", "vessels", "muscles", "ribs"}:
                    raise HTTPException(400, "该组织没有可用的连通域适配，请指定已有 Label ID")
                selected_volume = separate_components(
                    volume, organ_type=organ, label_ids=req.label_ids,
                    keep_components=req.keep_components, min_volume_mm3=req.min_volume_mm3)
                component_mode = True
                label_ids = [int(i) for i in np.unique(selected_volume.data) if i]
            present = set(np.unique(selected_volume.data if component_mode else volume.data))
            if any(type(i) is not int or not 1 <= i <= 255 for i in label_ids) or len(set(label_ids)) != len(label_ids):
                raise ValueError("Label ID 必须是 1–255 的不重复整数")
            if any(i not in present for i in label_ids):
                raise ValueError("指定标签在当前掩膜中不存在；未发布任何新成果")
            label_ids = [i for i in label_ids if i in present]
            if not label_ids:
                raise ValueError("选定组织在当前掩膜中为空")
        version, directory = new_version()
        try:
            if component_mode:
                target = directory / "mask.nii.gz"
                write_image(selected_volume, target)
                dictionary = {"labels": {str(i): {"name": f"连通域 {i}", "category": "connected_component"} for i in label_ids}}
                (directory / "label.json").write_text(json.dumps(dictionary, ensure_ascii=False, indent=2), encoding="utf-8")
                operation = {**selected_volume.history[-1],
                    "parent_id": mask["id"], "version": version}
                (directory / "operation.json").write_text(json.dumps(operation, ensure_ascii=False, indent=2), encoding="utf-8")
                # 重建使用新掩膜；先在本次版本内部暂存，绝不改写父版本。
                stage = directory / "surfaces"
                manifest = reconstruct_tissues(target, stage, label_ids=label_ids, source_version=version)
                for artifact in stage.iterdir():
                    artifact.rename(directory / artifact.name)
                stage.rmdir()
                manifest["method"] = operation["op"]
                manifest["warning"] = operation.get("warning", "按已有语义标签分离，不是自动 AI 识别")
                (directory / "tissues.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
                state["mask"] = {**mask, "id": version, "path": str(target),
                                 "parent_id": mask["id"], "operation": operation}
            else:
                manifest = reconstruct_tissues(mask["path"], directory, label_ids=label_ids,
                                               source_version=mask["id"])
            from matplotlib.colors import hsv_to_rgb, to_hex
            models = [{**t, "color": "#ffffff" if t["label_id"] == 1 else to_hex(hsv_to_rgb([(t["label_id"] * 0.618033988749895) % 1, 0.7, 0.95])),
                       "url": f"/api/tissues/{version}/{t['label_id']}/model_mid.stl",
                       "mask_url": f"/api/tissues/{version}/{t['label_id']}/mask.nii.gz",
                       "manifest_url": f"/api/tissues/{version}/{t['label_id']}/model_manifest.json"}
                      for t in manifest["tissues"]]
            state["tissues"] = {"id": version, "path": str(directory / "tissues.json"),
                                "mask_id": state["mask"]["id"], "parent_id": mask["id"],
                                "models": models, "url": f"/api/artifacts/{version}/tissues.json"}
            response_state = public_state(state)
            commit(state)
        except Exception:
            shutil.rmtree(directory)
            raise
        return ok({"version": version, "manifest": manifest, "state": response_state,
                   "url": f"/api/artifacts/{version}/tissues.json",
                   "models": models})


@router.post("/centerline")
def centerline(req: CenterlineRequest):
    from backend.algorithms.geometry.centerline import extract_centerline, save_centerline
    with LOCK:
        state = load_state()
        mask = require(state, "mask")
        if req.mask_version != mask["id"]:
            raise HTTPException(409, "掩膜版本已变化")
        result = extract_centerline(read_image(mask["path"], kind="label"), label_id=req.label_id,
                                    keep_components=req.keep_components)
        result["source_version"] = mask["id"]
        version, directory = new_version()
        try:
            save_centerline(result, directory / "centerline.json")
            state["centerline"] = {"id": version, "path": str(directory / "centerline.json"),
                                   "mask_id": mask["id"], "url": f"/api/artifacts/{version}/centerline.json"}
            commit(state)
        except Exception:
            shutil.rmtree(directory)
            raise
        return ok({"version": version, "mask_version": mask["id"],
                   "url": f"/api/artifacts/{version}/centerline.json", "result": result})


@router.get("/tissues/{version}/{label_id}/{filename}")
def tissue_file(version: str, label_id: int, filename: str):
    if (not re.fullmatch(r"[0-9a-f]{32}", version) or not 1 <= label_id <= 255
            or filename not in {"model_high.stl", "model_mid.stl", "model_low.stl", "model_manifest.json", "mask.nii.gz"}):
        raise HTTPException(404, "文件不存在")
    return file_response(VERSIONS / version / f"label_{label_id}" / filename, filename)


@router.get("/mesh/topology")
def mesh_topology():
    import trimesh
    with LOCK:
        entry = require(load_state(), "mesh")
        mesh = trimesh.load_mesh(entry["path"], process=True)
        return ok({"mesh_version": entry["id"], "vertices_ras_mm": mesh.vertices.tolist(),
                   "faces": mesh.faces.tolist(), "coordinate_system": "RAS", "unit": "mm"})


@router.post("/mesh/edit")
def edit_surface(req: MeshEditRequest):
    import trimesh
    from backend.algorithms.reconstruction.mesh_edit import edit_mesh
    from backend.algorithms.quality.mesh_check import check_mesh_quality
    from backend.io_formats.mesh.mesh_io import export_stl
    with LOCK:
        state = load_state()
        entry = require(state, "mesh")
        if req.mesh_version != entry["id"]:
            raise HTTPException(409, "模型版本已变化")
        if entry.get("coordinate_system") != "RAS" or entry.get("unit") != "mm":
            raise ValueError("不能编辑空间未经验证的旧模型")
        mesh = edit_mesh(trimesh.load_mesh(entry["path"], process=True),
                         face_indices=req.face_indices, remove_faces=req.remove_faces,
                         merge_tolerance=req.merge_tolerance, vertex_indices=req.vertex_indices,
                         translation_ras_mm=req.translation_ras_mm)
        quality = check_mesh_quality(mesh)
        if not quality["passed"]:
            raise ValueError(f"编辑后质检失败，保留原模型: {quality['issues']}")
        version, directory = new_version()
        target = directory / "model_mid.stl"
        try:
            export_stl(mesh, target)
            if not check_mesh_quality(trimesh.load_mesh(target, process=True))["passed"]:
                raise ValueError("编辑模型读回质检失败")
            manifest = {"version": "1.2", "coordinate_system": "RAS", "unit": "mm",
                        "source_version": entry["id"], "source_mask_version": entry["mask_id"],
                        "operation": req.model_dump(), "quality_check": quality,
                        "output_file": "model_mid.stl", "geometry_type": "edited_surface_mesh"}
            manifest_path = directory / "model_manifest.json"
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, allow_nan=False), encoding="utf-8")
            state["mesh"] = {**entry, "id": version, "path": str(target),
                             "manifest_path": str(manifest_path), "parent_id": entry["id"],
                             "faces": len(mesh.faces), "is_watertight": True,
                             "quality_check": quality, "edited": True}
            commit(state)
        except Exception:
            shutil.rmtree(directory)
            raise
        return ok(public_state(state))


def file_response(
    path,
    filename,
    media_type="application/octet-stream",
):
    path = Path(path)

    if not path.is_file():
        raise HTTPException(
            404,
            "文件尚未生成",
        )

    return FileResponse(
        path,
        media_type=media_type,
        filename=filename,
        headers={"Cache-Control": "no-store"},
    )


@router.get("/artifacts/{version}/{filename}")
def download_artifact(
    version: str,
    filename: str,
):
    if (
        not re.fullmatch(r"[0-9a-f]{32}", version)
        or filename not in {
            "model_mid.stl",
            "centerline.json",
            "centerline_path.json",
            "mask.nii.gz",
            "label.json",
            "operation.json",
            "tissues.json",
            "model_high.stl",
            "model_low.stl",
            "model_raw.stl",
            "model_manifest.json",
            "model_report.docx",
            "manifest.json",
            "report.docx",
        }
    ):
        raise HTTPException(
            404,
            "文件不存在",
        )

    return file_response(
        VERSIONS / version / filename,
        filename,
    )


@router.get("/download_stl/{filename}")
def download_stl(filename: str):
    with LOCK:
        mesh = require(
            load_state(),
            "mesh",
        )

        return file_response(
            mesh["path"],
            "model_mid.stl",
        )


@router.get("/download_manifest")
def download_manifest():
    with LOCK:
        mesh = require(
            load_state(),
            "mesh",
        )

        return file_response(
            mesh.get("manifest_path", Path(mesh["path"]).with_name("manifest.json")),
            "manifest.json",
            "application/json",
        )


@router.post("/report")
def create_report(req: ReportRequest):
    with LOCK:
        state = load_state()
        mask = require(state, "mask")

        version, directory = new_version()
        screenshot = None

        if req.screenshot_base64:
            if len(req.screenshot_base64) > 14_000_000:
                raise HTTPException(
                    413,
                    "截图过大",
                )

            prefix, separator, encoded = (
                req.screenshot_base64.partition(",")
            )

            if (
                not separator
                or prefix != "data:image/png;base64"
            ):
                raise HTTPException(
                    400,
                    "截图必须是 PNG base64",
                )

            try:
                content = base64.b64decode(
                    encoded,
                    validate=True,
                )
            except (ValueError, binascii.Error) as exc:
                raise HTTPException(
                    400,
                    "截图 base64 无效",
                ) from exc

            if not content.startswith(b"\x89PNG\r\n\x1a\n"):
                raise HTTPException(
                    400,
                    "截图不是有效的 PNG 数据",
                )

            screenshot = directory / "screenshot.png"
            screenshot.write_bytes(content)

        stats = get_volume_stats(mask["path"])
        target = directory / "report.docx"
        mesh_entry = state.get("mesh")
        mesh_manifest = None
        if (mesh_entry and mesh_entry.get("mask_id") == mask["id"]
                and mesh_entry.get("manifest_path")):
            mesh_manifest = json.loads(Path(mesh_entry["manifest_path"]).read_text(encoding="utf-8"))

        # 仅调用成员2现有报告导出接口。
        generate_report(
            case_info={
                "anon_code": mask["id"],
                "body_part": "靶区（演示，非临床报告）",
                "modality": "UNKNOWN",
                "timestamp": datetime.datetime.now().isoformat(),
            },
            output_path=str(target),
            screenshot_path=(
                str(screenshot)
                if screenshot
                else None
            ),
            measurements={
                "数据来源": json.dumps(
                    mask["provenance"],
                    ensure_ascii=False,
                ),
                "掩膜版本": mask["id"],
                "模型说明": (
                    "截图仅供演示，"
                    "不代表完整网格质检通过"
                ),
                "重建误差与处理记录": json.dumps(
                    {"lods": mesh_manifest.get("lods", {}), "processing": mesh_manifest.get("processing", {}),
                     "operation": mesh_manifest.get("operation")}
                    if mesh_manifest else {"status": "未检查，当前掩膜无匹配重建清单"},
                    ensure_ascii=False,
                ),
            },
            volume_data={
                "靶区体积": stats["volume_ml"] * 1000,
            },
            quality_report=mesh_manifest["quality_check"] if mesh_manifest else None,
        )

        if not target.is_file():
            raise ValueError(
                "报告服务未生成文件"
            )

        state["report"] = {
            "id": version,
            "path": str(target),
            "mask_id": mask["id"],
        }

        commit(state)

        return ok(
            {
                "url": f"/api/artifacts/{version}/report.docx",
                "mask_version": mask["id"],
            }
        )


@router.get("/download_report")
def download_report():
    with LOCK:
        report = require(
            load_state(),
            "report",
        )

        return file_response(
            report["path"],
            "MedRecon_Report.docx",
        )
