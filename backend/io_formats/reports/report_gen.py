# backend/io_formats/reports/report_gen.py
from docx import Document
from docx.shared import Inches, Pt
from docx.enum.text import WD_ALIGN_PARAGRAPH
from pathlib import Path
import os

def generate_report(
    case_info: dict,
    output_path: str,
    screenshot_path: str = None,
    measurements: dict = None,
    volume_data: dict = None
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
        
    # ================= 6. 保存 =================
    # 确保目录存在
    out_dir = os.path.dirname(output_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        
    doc.save(output_path)
    print(f"报告已成功生成并保存至: {output_path}")