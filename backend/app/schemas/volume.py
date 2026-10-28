from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SegmentationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    method: Literal["liver-ai", "threshold", "region-grow"] = "liver-ai"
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
        if self.method == "liver-ai":
            if self.lower is not None or self.upper is not None or self.seeds_ras_mm or self.label_id != 1:
                raise ValueError("肝脏 AI 固定使用标签 1，不接受阈值和种子。")
        else:
            if self.lower is None or self.upper is None or self.lower > self.upper:
                raise ValueError("请提供有限的阈值下限和上限，且下限不大于上限。")
            if self.method == "region-grow" and not self.seeds_ras_mm:
                raise ValueError("区域增长需要至少一个 RAS 毫米坐标种子。")
            if self.method == "threshold" and self.seeds_ras_mm:
                raise ValueError("阈值分割不接受区域增长种子。")
        return self


class ReconstructionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    smoothing_iterations: int = Field(default=10, ge=0, le=100, strict=True)
    mid_faces: int = Field(default=300000, ge=100, le=2000000, strict=True)
    low_faces: int = Field(default=100000, ge=100, le=2000000, strict=True)

    @model_validator(mode="after")
    def check_lods(self):
        if self.low_faces > self.mid_faces:
            raise ValueError("low 面数上限不能大于 mid。")
        return self
