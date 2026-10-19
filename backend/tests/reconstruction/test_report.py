# backend/tests/reconstruction/test_report.py
from backend.io_formats.reports.report_gen import generate_report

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

if __name__ == "__main__":
    test_generate_word_report()