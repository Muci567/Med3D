# backend/tests/reconstruction/test_report.py
from backend.io_formats.reports.report_gen import generate_report
from docx import Document

def test_generate_word_report():
    print("--- 测试报告生成 ---")
    
    # 造点假数据
    case_info = {
        "anon_code": "TEST-2026-001",
        "body_part": "肝脏",
        "modality": "CT",
        "timestamp": "2026-10-19 10:00:00"
    }
    
    measurements = {
        "两点距离": "15.5 mm",
        "最大角度": "90.0 度"
    }
    
    volume_data = {
        "肝脏整体体积": 1124820.5 # 单位 mm³
    }
    
    output_file = "outputs/test_report.docx"
    
    # 调用生成函数
    generate_report(
        case_info=case_info,
        output_path=output_file,
        measurements=measurements,
        volume_data=volume_data
    )
    
    print("✅ 报告生成测试完成！请去 outputs 目录查看 test_report.docx")


def test_quality_report_is_rendered_as_table_without_json(tmp_path):
    output_file = tmp_path / "quality_report.docx"
    quality_report = {
        "passed": False,
        "details": {
            "is_watertight": True,
            "is_manifold": False,
            "degenerate_faces": 3,
            "connected_components": 2,
            "has_self_intersection": "not_checked",
        },
        "warnings": ["自相交检查达到安全上限"],
    }

    generate_report(case_info={}, output_path=str(output_file), quality_report=quality_report)
    document = Document(str(output_file))

    table_text = "\n".join(
        " | ".join(cell.text for cell in row.cells)
        for table in document.tables
        for row in table.rows
    )
    paragraph_text = "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert "整体结论 | 未通过" in table_text
    assert "水密性 | 是" in table_text
    assert "流形性 | 否" in table_text
    assert "退化面片数 | 3" in table_text
    assert "连通块数 | 2" in table_text
    assert "自相交状态 | not_checked" in table_text
    assert "自相交检查达到安全上限" in paragraph_text
    assert '"details"' not in table_text + paragraph_text

    result_cell = document.tables[-1].rows[1].cells[1]
    assert result_cell.paragraphs[0].runs[0].font.color.rgb is not None
    assert str(result_cell.paragraphs[0].runs[0].font.color.rgb) == "C00000"

if __name__ == "__main__":
    test_generate_word_report()