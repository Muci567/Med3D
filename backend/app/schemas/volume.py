from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SegmentationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    method: Literal["liver-ai", "organs-ai", "threshold", "region-grow"] = "liver-ai"
    ai_targets: list[str] | None = None
    lower: float | None = None
    upper: float | None = None
    seeds_ras_mm: list[tuple[float, float, float]] = Field(default_factory=list)
    exclude_seeds_ras_mm: list[tuple[float, float, float]] = Field(default_factory=list)
    connectivity: int = Field(default=1, ge=1, le=3, strict=True)
    max_volume_mm3: float | None = Field(default=None, gt=0, strict=True)
    label_id: int = Field(default=1, ge=1, le=255, strict=True)
    label_name: str = Field(default="target", min_length=1, max_length=80)
    device: Literal["cpu", "gpu", "mps"] = "cpu"
    keep_components: int | None = Field(default=None, ge=1, strict=True)
    fill_holes: bool = False

    @model_validator(mode="after")
    def check_method_parameters(self):
        if not self.label_name.strip():
            raise ValueError("标签名称不能为空。")
        if self.method in {"liver-ai", "organs-ai"}:
            if (self.lower is not None or self.upper is not None or self.seeds_ras_mm
                    or self.exclude_seeds_ras_mm or self.connectivity != 1
                    or self.max_volume_mm3 is not None or self.label_id != 1):
                raise ValueError("AI 使用固定标签，不接受阈值、区域增长参数和种子。")
            if self.method == "organs-ai":
                from backend.model_adapters import validate_ai_targets
                self.ai_targets = validate_ai_targets(self.ai_targets if self.ai_targets is not None else ["kidney_left", "kidney_right"])
                if self.keep_components is not None or self.fill_holes:
                    raise ValueError("多器官 AI 保留全部结构，不接受统一删域或填洞。")
        else:
            if self.lower is None or self.upper is None or self.lower > self.upper:
                raise ValueError("请提供有限的阈值下限和上限，且下限不大于上限。")
            if self.method == "region-grow" and not self.seeds_ras_mm:
                raise ValueError("区域增长需要至少一个 RAS 毫米坐标种子。")
            if self.method == "threshold" and (
                    self.seeds_ras_mm or self.exclude_seeds_ras_mm
                    or self.connectivity != 1 or self.max_volume_mm3 is not None):
                raise ValueError("阈值分割不接受区域增长参数。")
        if self.method != "organs-ai" and self.ai_targets is not None:
            raise ValueError("ai_targets 仅适用于多器官 AI。")
        return self


class ReconstructionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    smoothing_iterations: int = Field(default=0, ge=0, le=100, strict=True)
    source_task_id: UUID | None = None
    label_id: int | None = Field(default=None, ge=1, le=255, strict=True)
    mid_faces: int = Field(default=300000, ge=100, le=2000000, strict=True)
    low_faces: int = Field(default=100000, ge=100, le=2000000, strict=True)

    @model_validator(mode="after")
    def check_lods(self):
        if self.low_faces > self.mid_faces:
            raise ValueError("low 面数上限不能大于 mid。")
        return self


class EditOperation(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    op: Literal["brush", "erase", "fill", "polygon", "components"]
    label_id: int = Field(ge=1, le=255, strict=True)
    points_ras_mm: list[tuple[float, float, float]] | None = Field(default=None, min_length=1, max_length=2000)
    seed_ras_mm: tuple[float, float, float] | None = None
    vertices_ras_mm: list[tuple[float, float, float]] | None = Field(default=None, min_length=3, max_length=512)
    mode: Literal["add", "erase"] | None = None
    radius_mm: float | None = Field(default=None, gt=0, le=100)
    slice_axis: int | None = Field(default=2, ge=0, le=2, strict=True)
    overwrite: Literal[False] = False
    max_volume_mm3: float = Field(default=100000, gt=0, le=1000000)
    keep_components: int | None = Field(default=None, ge=1, strict=True)
    min_volume_mm3: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def check_operation(self):
        if self.op == "components":
            if any(v is not None for v in (self.vertices_ras_mm, self.points_ras_mm, self.seed_ras_mm, self.radius_mm, self.mode)):
                raise ValueError("连通域筛选不接受画笔或多边形参数。")
            return self
        if self.keep_components is not None or self.min_volume_mm3 is not None:
            raise ValueError("连通域参数仅适用于 components 操作。")
        if self.op == "polygon":
            if (self.vertices_ras_mm is None or self.slice_axis is None
                    or self.points_ras_mm is not None or self.seed_ras_mm is not None or self.radius_mm is not None):
                raise ValueError("多边形需要 vertices_ras_mm 和 slice_axis，不接受画笔或填充参数。")
            return self
        if self.vertices_ras_mm is not None or self.mode is not None:
            raise ValueError("vertices_ras_mm 和 mode 仅适用于多边形。")
        if self.op == "fill":
            if self.seed_ras_mm is None or self.points_ras_mm is not None or self.radius_mm is not None:
                raise ValueError("填充仅接受一个 seed_ras_mm。")
        elif self.points_ras_mm is None or self.radius_mm is None or self.seed_ras_mm is not None:
            raise ValueError("画笔和擦除需要 points_ras_mm 与 radius_mm。")
        return self


class MaskEditValidationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_task_id: UUID
    operations: list[EditOperation] = Field(min_length=1, max_length=50)


class MaskEditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_task_id: UUID
    operations: list[EditOperation] | None = Field(default=None, min_length=1, max_length=50)
    restore_task_id: UUID | None = None

    @model_validator(mode="after")
    def edit_or_restore(self):
        if (self.operations is None) == (self.restore_task_id is None):
            raise ValueError("编辑操作和恢复版本必须且只能选择一项。")
        return self


class ScreenshotReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    screenshot_base64: str = Field(min_length=1, max_length=8 * 1024 * 1024)


class CenterlineRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_task_id: UUID
    label_id: int = Field(ge=1, le=255, strict=True)
    keep_components: int | None = Field(default=None, ge=1, strict=True)


class TissueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_task_id: UUID
    label_ids: list[Annotated[int, Field(strict=True, ge=1, le=255)]] | None = Field(default=None, min_length=1, max_length=255)

    @model_validator(mode="after")
    def check_labels(self):
        if self.label_ids is not None and (len(set(self.label_ids)) != len(self.label_ids)
                                          or any(not 1 <= i <= 255 for i in self.label_ids)):
            raise ValueError("组织标签必须是互不重复的 1–255 整数。")
        return self


class MeshEditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    source_task_id: UUID
    source_model_task_id: UUID
    face_indices: list[Annotated[int, Field(strict=True, ge=0)]] = Field(default_factory=list, max_length=100000)
    remove_faces: bool = False
    merge_tolerance: float | None = Field(default=None, gt=0, le=1)
    vertex_indices: list[Annotated[int, Field(strict=True, ge=0)]] = Field(default_factory=list, max_length=100000)
    translation_ras_mm: tuple[float, float, float] = (0, 0, 0)

    @model_validator(mode="after")
    def require_change(self):
        if not ((self.remove_faces and self.face_indices) or self.merge_tolerance is not None
                or (self.vertex_indices and any(self.translation_ras_mm))):
            raise ValueError("请指定需要执行的模型编辑。")
        return self
