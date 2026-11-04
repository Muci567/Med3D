# backend/io_formats/reports/report_gen.py
from docx import Document
from docx.shared import Inches, Pt
from docx.shared import RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from pathlib import Path
import os


def _display_value(value, *, boolean=False):
    """Convert quality values to short, human-readable report text."""
    if value is None:
        return "未提供"
    if boolean:
        return "是" if value is True else "否" if value is False else str(value)
    return str(value)


def add_quality_report(doc, quality_report: dict) -> None:
    """Append a compact, human-readable mesh quality report to ``doc``.

    Only the agreed quality fields are rendered.  In particular, the source
    dictionary is never stringified into the Word document, so nested details
    cannot produce a long machine-readable JSON block.
    """
    report = quality_report if isinstance(quality_report, dict) else {}
    details = report.get("details")
    details = details if isinstance(details, dict) else {}

    table = doc.add_table(rows=1, cols=2)
    table.style = "Table Grid"
    header = table.rows[0].cells
    header[0].text = "检查项"
    header[1].text = "结果"

    rows = [
        ("整体结论", "通过" if report.get("passed") is True else "未通过" if report.get("passed") is False else "未提供", report.get("passed") is False),
        ("水密性", _display_value(details.get("is_watertight"), boolean=True), False),
        ("流形性", _display_value(details.get("is_manifold"), boolean=True), False),
        ("退化面片数", _display_value(details.get("degenerate_faces")), False),
        ("连通块数", _display_value(details.get("connected_components")), False),
        ("自相交状态", _display_value(details.get("has_self_intersection")), False),
    ]
    for item, result, failed in rows:
        cells = table.add_row().cells
        cells[0].text = item
        cells[1].text = result
        if failed:
            for run in cells[1].paragraphs[0].runs:
                run.font.color.rgb = RGBColor(0xC0, 0x00, 0x00)

    warnings = report.get("warnings", [])
    if isinstance(warnings, (list, tuple)):
        warnings = [warning for warning in warnings if warning is not None]
    else:
        warnings = []
    if warnings:
        doc.add_paragraph("检查警告：")
        for warning in warnings:
            doc.add_paragraph(str(warning), style="List Bullet")

def generate_report(
    case_info: dict,
    output_path: str,
    screenshot_path: str = None,
    measurements: dict = None,
    volume_data: dict = None,
    quality_report: dict = None  # <--- 新增参数：接收质检数据
) -> None:
    """
    生成 Word 格式的规划报告
    """
    doc = Document()
    
    # ================= 1. 标题 =================
    title = doc.add_heading('MedRecon 三维重建规划报告', level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    
    # ================= 2. 病例信息 =================
    doc.add_heading('一、 病例基本信息', level=1)
    doc.add_paragraph(f"病例编号: {case_info.get('anon_code', '未知')}")
    doc.add_paragraph(f"检查部位: {case_info.get('body_part', '未知')}")
    doc.add_paragraph(f"模态类型: {case_info.get('modality', '未知')}")
    doc.add_paragraph(f"生成时间: {case_info.get('timestamp', '未知')}")
    
    # ================= 3. 三维截图 =================
    doc.add_heading('二、 三维重建视图', level=1)
    if screenshot_path and os.path.exists(screenshot_path):
        doc.add_picture(screenshot_path, width=Inches(5.0))
        doc.add_paragraph("图 1: 三维表面重建结果").alignment = WD_ALIGN_PARAGRAPH.CENTER
    else:
        doc.add_paragraph("（暂无三维截图）")
        
    # ================= 4. 测量数据 =================
    doc.add_heading('三、 几何测量数据', level=1)
    if measurements:
        for key, value in measurements.items():
            doc.add_paragraph(f"{key}: {value}")
    else:
        doc.add_paragraph("（暂无测量数据）")
        
    # ================= 5. 体积统计 =================
    doc.add_heading('四、 体积统计', level=1)
    if volume_data:
        for key, vol_mm3 in volume_data.items():
            # 将 mm³ 转换为 mL
            vol_ml = vol_mm3 / 1000.0
            doc.add_paragraph(f"{key}: {vol_mm3:.2f} mm³ ({vol_ml:.2f} mL)")
    else:
        doc.add_paragraph("（暂无体积数据）")

    # ================= 6. 网格质量检查报告 (新增任务二内容) =================
    doc.add_heading('五、 网格质量检查报告', level=1)
    if quality_report:
        add_quality_report(doc, quality_report)
    else:
        doc.add_paragraph("（暂无质量检查数据）")
        
    # ================= 7. 保存 =================
    # 确保目录存在
    out_dir = os.path.dirname(output_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        
    doc.save(output_path)
    print(f"报告已成功生成并保存至: {output_path}")