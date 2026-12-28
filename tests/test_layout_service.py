"""版面切分测试：行首题号锚点、大题分节标题剥离、小数点防误判、旋转页坐标映射。"""
from __future__ import annotations

import io

import pymupdf
from PIL import Image

from app.config.paths import TEMP_DIR, to_rel
from app.repositories import page_repo
from app.services import import_service, layout_service
from tests.helpers import make_pdf, make_questions_pdf


def _page(width: float = 595.0, height: float = 842.0, rotation: int = 0) -> dict:
    return {
        "page_number": 1,
        "width_pt": width,
        "height_pt": height,
        "rotation": rotation,
    }


def _analyze_pdf(data: bytes, page: dict, name: str = "layout.pdf") -> dict:
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    path = TEMP_DIR / name
    path.write_bytes(data)
    try:
        source = {"file_type": "pdf", "original_path": to_rel(path)}
        return layout_service.analyze(source, page)
    finally:
        path.unlink(missing_ok=True)


def _rotated_realistic_pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=600)
    for i in range(3):
        page.insert_text(
            (60 + i * 150, 550), f"{i + 1}. Compute the value.", fontsize=12, rotate=90
        )
    page.set_rotation(90)
    buf = io.BytesIO()
    doc.save(buf)
    doc.close()
    return buf.getvalue()


def test_numbered_questions_split_by_anchors():
    result = _analyze_pdf(make_questions_pdf(count=4), _page())
    assert result["method"] == "题号"
    assert result["anchors"] == 4
    assert len(result["regions"]) == 4


def test_regions_are_ordered_and_inside_page():
    page = _page()
    result = _analyze_pdf(make_questions_pdf(count=5), page)
    regions = result["regions"]
    assert regions
    for region in regions:
        assert 0 <= region[0] < region[2] <= page["width_pt"]
        assert 0 <= region[1] < region[3] <= page["height_pt"]
    tops = [r[1] for r in regions]
    assert tops == sorted(tops)


def test_section_header_and_paper_title_excluded_from_question_crops():
    """大标题和「一、选择题」「二、填空题」分节标题都不应粘进单题裁图中。"""
    doc = pymupdf.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((180, 45), "Grade 8 Math Test", fontsize=16)
    p.insert_text((60, 75), "一、选择题（本大题共2小题）", fontsize=12, fontname="china-s")
    p.insert_text((60, 120), "1. First choice question.", fontsize=11)
    p.insert_text((60, 220), "2. Second choice question.", fontsize=11)
    p.insert_text((60, 310), "二、填空题（每题3分）", fontsize=12, fontname="china-s")
    p.insert_text((60, 360), "3. First fill question.", fontsize=11)
    raw = doc.tobytes()
    doc.close()

    res = _analyze_pdf(raw, _page(), "sec_strip.pdf")
    assert len(res["regions"]) == 3
    # 第 1 题顶边在 y≈105 附近，不包含 y=75 的「一、选择题」
    assert res["regions"][0][1] > 95
    # 第 2 题底边在 y≈235 附近，不包含 y=310 的「二、填空题」
    assert res["regions"][1][3] < 290


def test_fallback_to_whitespace_without_numbers():
    result = _analyze_pdf(make_questions_pdf(count=3, numbered=False), _page())
    assert result["method"] == "空白带"
    assert result["anchors"] == 0
    assert len(result["regions"]) == 3


def test_decimal_numbers_are_not_anchors():
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 100), "3.5 meters in total.", fontsize=11)
    page.insert_text((72, 300), "2.0 times faster than before.", fontsize=11)
    buf = io.BytesIO()
    doc.save(buf)
    doc.close()

    result = _analyze_pdf(buf.getvalue(), _page())
    assert result["anchors"] == 0
    assert result["method"] == "空白带"


def test_rotated_page_anchor_detection_works():
    page = _page(width=600.0, height=400.0, rotation=90)
    result = _analyze_pdf(_rotated_realistic_pdf(), page, "rot90.pdf")
    assert result["method"] == "题号"
    assert result["anchors"] == 3
    assert len(result["regions"]) == 3
    for region in result["regions"]:
        assert 0 <= region[1] < region[3] <= 400.0
        assert region[2] <= 600.0


def test_light_watermark_text_is_ignored():
    clean = _analyze_pdf(make_pdf(pages=1, watermark=False), _page(), "clean.pdf")
    marked = _analyze_pdf(make_pdf(pages=1, watermark=True), _page(), "marked.pdf")
    for region in marked["regions"]:
        assert region[3] < 400
    assert len(marked["regions"]) == len(clean["regions"])


def test_empty_page_returns_no_regions():
    doc = pymupdf.open()
    doc.new_page(width=595, height=842)
    raw = doc.tobytes()
    doc.close()
    result = _analyze_pdf(raw, _page())
    assert result["regions"] == []
    assert result["method"] == "none"


def test_suggest_regions_on_imported_source(db):
    imported = import_service.import_pdf(make_questions_pdf(count=3), "切分样本.pdf")
    assert imported.ok, imported.message
    page = page_repo.list_pages(imported.data["source_id"])[0]
    result = layout_service.suggest_regions(page["page_id"])
    assert result.ok, result.message
    assert len(result.data["regions"]) == 3
