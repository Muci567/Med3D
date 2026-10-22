import pytest

docx = pytest.importorskip("docx")

from backend.io_formats.reports.report_gen import generate_report


def test_report_contains_supplied_measurements_and_volume(tmp_path):
    path = tmp_path / "report.docx"
    generate_report({"anon_code": "SYNTHETIC-001", "body_part": "目标标签"}, str(path),
                    measurements={"distance": "15.5 mm"}, volume_data={"volume": 1124820.5})
    text = "\n".join(paragraph.text for paragraph in docx.Document(path).paragraphs)
    assert "SYNTHETIC-001" in text
    assert "15.5 mm" in text
    assert "1124.82 mL" in text
