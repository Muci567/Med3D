"""Generate a screenshot supplement without changing a published result set."""
import base64
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, UnidentifiedImageError

from backend.algorithms.reconstruction.pipeline import report_trace
from backend.io_formats.reports.report_gen import generate_report


def screenshot_report(task, encoded):
    if not encoded.startswith("data:image/png;base64,"):
        raise ValueError("截图必须是 PNG data URL。")
    try:
        raw = base64.b64decode(encoded.split(",", 1)[1], validate=True)
        if len(raw) > 6 * 1024 * 1024:
            raise ValueError("截图不能超过 6 MiB。")
        image = Image.open(BytesIO(raw))
        if image.format != "PNG" or max(image.size) > 4096 or min(image.size) < 1:
            raise ValueError("截图必须是尺寸不超过 4096 的 PNG。")
        image.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("截图文件无法读取。") from exc
    manifest = task["result"]["manifest"]
    volumes = {"重建体积": manifest["volume_mm3"]}
    if manifest.get("source_voxel_volume_mm3") is not None:
        volumes["分割体素体积"] = manifest["source_voxel_volume_mm3"]
    with TemporaryDirectory(prefix="med3d-report-") as temporary:
        directory = Path(temporary)
        picture, report = directory / "view.png", directory / "report.docx"
        image.save(picture, format="PNG")
        case_info = manifest.get("case_info") or {"anon_code": task["case_id"], "body_part": f"标签 {manifest['label_id']}"}
        trace = report_trace(manifest)
        trace.update({"源分割任务": task["source_task_id"], "重建任务": task["task_id"],
                      "截图说明": "浏览器当前模型视图，仅用于结果展示"})
        if manifest.get("mask_unchanged"):
            trace["表面编辑说明"] = "仅修改三维表面，掩膜未改变；当前网格不等同于原分割边界。"
        generate_report(case_info, str(report), screenshot_path=str(picture),
                        volume_data=volumes, measurements={"表面积": f"{manifest['area_mm2']:.2f} mm²",
                            "误差统计": {k: v.get("errors", {"status": "not_recorded"}) for k, v in manifest["lods"].items()}},
                        quality_report=manifest["quality_check"], trace_info=trace)
        return report.read_bytes()
