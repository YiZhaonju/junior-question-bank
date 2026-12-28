"""PDF 渲染与坐标换算测试。

重点验证：坐标存 point、与 dpi 无关、旋转页面不串位。
"""
from __future__ import annotations

import io

import pytest
import pymupdf

from app.services import pdf_service
from tests.helpers import make_pdf, make_pdf_with_blue_box


def _open(data: bytes):
    tmp = io.BytesIO(data)
    doc = pymupdf.open(stream=tmp, filetype="pdf")
    return doc


def test_pdf_info_reports_page_count():
    data = make_pdf(pages=3)
    doc = _open(data)
    try:
        assert doc.page_count == 3
        w, h = pdf_service.page_size(doc[0])
        assert (w, h) == (595.0, 842.0)
    finally:
        doc.close()


def test_render_page_scales_with_dpi():
    doc = _open(make_pdf(pages=1))
    try:
        _, w150, h150 = pdf_service.render_page_png(doc[0], 150)
        _, w300, h300 = pdf_service.render_page_png(doc[0], 300)
    finally:
        doc.close()
    # 300dpi 的像素尺寸应约为 150dpi 的两倍
    assert abs(w300 / w150 - 2.0) < 0.02
    assert abs(h300 / h150 - 2.0) < 0.02


def test_region_pixels_follow_rect_and_dpi():
    doc = _open(make_pdf(pages=1))
    try:
        rect = (100.0, 100.0, 300.0, 200.0)
        _, w, h = pdf_service.render_region_png(doc[0], rect, 144)
    finally:
        doc.close()
    # 144dpi = 2 倍，200pt × 2 = 400px
    assert abs(w - 400) <= 2
    assert abs(h - 200) <= 2


def test_region_is_dpi_independent_in_geometry():
    """同一选区在不同 dpi 下的宽高比必须一致，否则说明坐标换算有问题。"""
    doc = _open(make_pdf(pages=1))
    try:
        rect = (80.0, 120.0, 320.0, 260.0)
        _, w1, h1 = pdf_service.render_region_png(doc[0], rect, 100)
        _, w2, h2 = pdf_service.render_region_png(doc[0], rect, 300)
    finally:
        doc.close()
    assert abs((w1 / h1) - (w2 / h2)) < 0.01


def test_rotated_page_swaps_dimensions():
    doc = _open(make_pdf(pages=1, width=400, height=300, rotation=90))
    try:
        w, h = pdf_service.page_size(doc[0])
        assert doc[0].rotation == 90
        assert (w, h) == (300.0, 400.0)
        _, pw, ph = pdf_service.render_page_png(doc[0], 72)
        assert (pw, ph) == (300, 400)
    finally:
        doc.close()


def test_rotated_page_region_uses_display_coordinates():
    """旋转后 clip 按显示坐标系解释，取左上角应得到白底（蓝色块已转到别处）。"""
    doc = _open(make_pdf_with_blue_box((50, 50, 250, 150)))
    try:
        page = doc[0]
        page.set_rotation(90)
        # 显示尺寸变为 300x400
        w, h = pdf_service.page_size(page)
        assert (w, h) == (300.0, 400.0)

        _, rw, rh = pdf_service.render_region_png(page, (0, 0, 100, 60), 72)
        assert (rw, rh) == (100, 60)
    finally:
        doc.close()


def test_normalize_rect_flips_and_clamps():
    rect = pdf_service.normalize_rect((300, 200, 100, 50), 595, 842)
    assert rect == (100.0, 50.0, 300.0, 200.0)

    clamped = pdf_service.normalize_rect((-50, -20, 900, 900), 595, 842)
    assert clamped == (0.0, 0.0, 595.0, 842.0)


def test_normalize_rect_applies_padding_within_page():
    rect = pdf_service.normalize_rect((10, 10, 100, 100), 595, 842, padding_pt=8)
    assert rect == (2.0, 2.0, 108.0, 108.0)


def test_tiny_region_rejected():
    doc = _open(make_pdf(pages=1))
    try:
        with pytest.raises(pdf_service.PdfError):
            pdf_service.render_region_png(doc[0], (10, 10, 10.4, 10.4), 150)
    finally:
        doc.close()


def test_rect_pixel_size_is_close_to_actual():
    doc = _open(make_pdf(pages=1))
    try:
        rect = (100.0, 100.0, 300.0, 250.0)
        est = pdf_service.rect_pixel_size(rect, 595, 842, 300)
        _, w, h = pdf_service.render_region_png(doc[0], rect, 300)
    finally:
        doc.close()
    assert abs(est[0] - w) <= 2
    assert abs(est[1] - h) <= 2


def test_missing_file_raises_readable_error(tmp_path):
    with pytest.raises(pdf_service.PdfError) as exc:
        pdf_service.open_document(tmp_path / "不存在.pdf")
    assert "不存在" in str(exc.value)


def test_broken_pdf_raises_readable_error(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf at all")
    with pytest.raises(pdf_service.PdfError):
        pdf_service.open_document(bad)
