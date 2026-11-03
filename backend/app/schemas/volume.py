from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SegmentationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    method: Literal["liver-ai", "organs-ai", "threshold", "region-grow"] = "liver-ai"
    ai_targets: list[str] | None = None
    lower: float | None = None
    upper: float | None = None
    seeds_ras_mm: list[tuple[float, float, float]] = Field(default_factory=list)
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
            if self.lower is not None or self.upper is not None or self.seeds_ras_mm or self.label_id != 1:
                raise ValueError("AI 使用固定标签，不接受阈值和种子。")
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
            if self.method == "threshold" and self.seeds_ras_mm:
                raise ValueError("阈值分割不接受区域增长种子。")
        if self.method != "organs-ai" and self.ai_targets is not None:
            raise ValueError("ai_targets 仅适用于多器官 AI。")
        return self


class ReconstructionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    smoothing_iterations: int = Field(default=10, ge=0, le=100, strict=True)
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
    op: Literal["brush", "erase", "fill", "polygon"]
    label_id: int = Field(ge=1, le=255, strict=True)
    points_ras_mm: list[tuple[float, float, float]] | None = Field(default=None, min_length=1, max_length=2000)
    seed_ras_mm: tuple[float, float, float] | None = None
    vertices_ras_mm: list[tuple[float, float, float]] | None = Field(default=None, min_length=3, max_length=512)
    mode: Literal["add", "erase"] | None = None
    radius_mm: float | None = Field(default=None, gt=0, le=100)
    slice_axis: int | None = Field(default=2, ge=0, le=2, strict=True)
    overwrite: Literal[False] = False
    max_volume_mm3: float = Field(default=100000, gt=0, le=1000000)

    @model_validator(mode="after")
    def check_operation(self):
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
