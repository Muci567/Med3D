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
        passed = quality_report.get("passed", False)
        doc.add_paragraph(f"整体质检结论: {'✅ 通过' if passed else '❌ 未通过'}")
        
        details = quality_report.get("details", {})
        
        # 水密性与流形性
        doc.add_paragraph(f"水密性 (Watertight): {'是' if details.get('is_watertight') else '否'}")
        doc.add_paragraph(f"流形性 (Manifold): {'是' if details.get('is_manifold') else '否'}")
        
        # 自相交状态 (明确展示未检查项)
        self_intersect = details.get("has_self_intersection")
        if self_intersect is None or self_intersect == "not_checked":
            doc.add_paragraph("自相交检测: 未检查（未知，不能认定无自相交）")
        else:
            doc.add_paragraph(f"自相交检测: {'未发现' if not self_intersect else '发现异常'}")
            doc.add_paragraph("专业打印/CAD 自相交验收: 未检查（几何检查结果不能替代第三方验收）")
            
        # 报告问题列表（如果有）
        issues = quality_report.get("issues", [])
        if issues:
            doc.add_paragraph("具体问题列表：")
            for issue in issues:
                doc.add_paragraph(f"- {issue}")
        doc.add_paragraph(f"适用用途: {quality_report.get('purpose', '未知')}")
        doc.add_paragraph("打印用途验证: " + ("已完成" if quality_report.get("print_verified") else "未完成"))
        for warning in quality_report.get("warnings", []):
            doc.add_paragraph(f"检查限制: {warning}")
    else:
        doc.add_paragraph("（暂无质量检查数据）")
        
    # ================= 7. 保存 =================
    # 确保目录存在
    out_dir = os.path.dirname(output_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        
    doc.save(output_path)
    print(f"报告已成功生成并保存至: {output_path}")