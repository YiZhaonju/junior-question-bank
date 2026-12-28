"""PDF 读取与渲染。

坐标契约（与 app/utils/images.py 一致，全项目统一）：
    单位   = PDF point（1/72 英寸）
    原点   = 页面左上角
    基准   = page.rect，即「已应用页面旋转后用户看到的样子」
    矩形   = (x0, y0, x1, y1)，x0 < x1、y0 < y1

实测结论（见 tests/test_pdf_service.py）：
    - 页面旋转 90/270 时 page.rect 的宽高自动互换；
    - get_pixmap(clip=...) 的 clip 也按 page.rect 解释，无需自行做旋转变换。
因此只要把 rect 和 page.rect 的宽高一起存下来，任何 dpi 都能复现同一区域。

关键设计：裁剪**不从已渲染的低 dpi 页面图上截**，而是拿原始坐标回原 PDF
按高 dpi 重新渲染该区域。这样 150dpi 预览、300dpi 出图都清晰。
"""
from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pymupdf

from app.utils.images import rect_to_pixels

# 单页渲染像素上限，防止超大页面（A0 图纸）撑爆内存
MAX_PIXELS = 40_000_000
MIN_DPI = 36
MAX_DPI = 600


class PdfError(Exception):
    """PDF 相关错误，message 直接面向用户。"""


def _clamp_dpi(dpi: int) -> int:
    return max(MIN_DPI, min(MAX_DPI, int(dpi)))


def open_document(path: str | Path) -> pymupdf.Document:
    p = Path(path)
    if not p.exists():
        raise PdfError(f"文件不存在：{p.name}")
    try:
        doc = pymupdf.open(str(p))
    except Exception as exc:
        raise PdfError(f"无法打开 PDF（文件可能损坏或加密）：{exc}") from exc
    if doc.needs_pass:
        doc.close()
        raise PdfError("该 PDF 需要密码，暂不支持加密文件")
    if doc.page_count <= 0:
        doc.close()
        raise PdfError("该 PDF 没有任何页面")
    return doc


def pdf_info(path: str | Path) -> dict:
    """读取页数与基本信息，导入前校验用。"""
    doc = open_document(path)
    try:
        first = doc[0]
        return {
            "page_count": doc.page_count,
            "title": (doc.metadata or {}).get("title", "") or "",
            "first_page_size": (round(first.rect.width, 2), round(first.rect.height, 2)),
        }
    finally:
        doc.close()


def info_from_bytes(data: bytes) -> dict:
    """直接对字节做体检，不落盘。

    导入流程先调这个，确认是合法 PDF 再写文件，
    避免「写进去又删不掉」的孤儿文件和 Windows 文件占用问题。
    """
    if not data:
        raise PdfError("文件内容为空")
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise PdfError(f"无法解析 PDF（文件可能损坏或不是 PDF）：{exc}") from exc
    try:
        if doc.needs_pass:
            raise PdfError("该 PDF 需要密码，暂不支持加密文件")
        if doc.page_count <= 0:
            raise PdfError("该 PDF 没有任何页面")
        first = doc[0]
        return {
            "page_count": doc.page_count,
            "title": (doc.metadata or {}).get("title", "") or "",
            "first_page_size": (round(first.rect.width, 2), round(first.rect.height, 2)),
        }
    finally:
        doc.close()


def page_size(page: pymupdf.Page) -> tuple[float, float]:
    """返回 (宽, 高)，单位 point，已应用旋转。"""
    r = page.rect
    return round(float(r.width), 3), round(float(r.height), 3)


def page_text(page: pymupdf.Page) -> str:
    """提取可复制文字。不用于 OCR；提取失败返回空串。"""
    try:
        return page.get_text("text") or ""
    except Exception:
        return ""


def _check_pixels(width_pt: float, height_pt: float, dpi: int) -> None:
    scale = dpi / 72.0
    if width_pt * scale * height_pt * scale > MAX_PIXELS:
        raise PdfError(
            f"页面过大（{width_pt:.0f}×{height_pt:.0f}pt），{dpi}dpi 渲染会超出内存限制，"
            "请降低渲染精度"
        )


def render_page_png(page: pymupdf.Page, dpi: int) -> tuple[bytes, int, int]:
    """整页渲染为 PNG 字节。返回 (字节, 宽px, 高px)。"""
    dpi = _clamp_dpi(dpi)
    w_pt, h_pt = page_size(page)
    _check_pixels(w_pt, h_pt, dpi)
    try:
        pix = page.get_pixmap(dpi=dpi, alpha=False)
    except Exception as exc:
        raise PdfError(f"页面渲染失败：{exc}") from exc
    return pix.tobytes("png"), pix.width, pix.height


def render_region_png(
    page: pymupdf.Page,
    rect: tuple[float, float, float, float],
    dpi: int,
    padding_pt: float = 0.0,
) -> tuple[bytes, int, int]:
    """按 point 坐标直接高 dpi 渲染指定区域。

    与「先渲染整页再裁剪」相比，公式、细线条在放大后依然锐利。
    """
    dpi = _clamp_dpi(dpi)
    w_pt, h_pt = page_size(page)
    x0, y0, x1, y1 = _normalize_rect(rect, w_pt, h_pt, padding_pt)
    if x1 - x0 < 1 or y1 - y0 < 1:
        raise PdfError("选区太小，请重新框选")
    _check_pixels(x1 - x0, y1 - y0, dpi)
    try:
        pix = page.get_pixmap(clip=pymupdf.Rect(x0, y0, x1, y1), dpi=dpi, alpha=False)
    except Exception as exc:
        raise PdfError(f"区域渲染失败：{exc}") from exc
    return pix.tobytes("png"), pix.width, pix.height


def _normalize_rect(
    rect: tuple[float, float, float, float],
    width_pt: float,
    height_pt: float,
    padding_pt: float = 0.0,
) -> tuple[float, float, float, float]:
    """翻转修正 + 外扩 + 夹紧到页面内。"""
    x0, y0, x1, y1 = (float(v) for v in rect)
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    x0 = max(0.0, x0 - padding_pt)
    y0 = max(0.0, y0 - padding_pt)
    x1 = min(width_pt, x1 + padding_pt)
    y1 = min(height_pt, y1 + padding_pt)
    return x0, y0, x1, y1


def normalize_rect(
    rect: tuple[float, float, float, float],
    width_pt: float,
    height_pt: float,
    padding_pt: float = 0.0,
) -> tuple[float, float, float, float]:
    """对外暴露的坐标归一化，供服务和测试复用。"""
    return _normalize_rect(rect, width_pt, height_pt, padding_pt)


def rect_pixel_size(
    rect: tuple[float, float, float, float],
    width_pt: float,
    height_pt: float,
    dpi: int,
) -> tuple[int, int]:
    """预估某区域在指定 dpi 下的像素尺寸，用于界面提示。"""
    x0, y0, x1, y1 = _normalize_rect(rect, width_pt, height_pt)
    scale = _clamp_dpi(dpi) / 72.0
    return max(1, int(round((x1 - x0) * scale))), max(1, int(round((y1 - y0) * scale)))


def rect_pixels(
    rect: tuple[float, float, float, float],
    width_pt: float,
    height_pt: float,
    image_width_px: int,
    image_height_px: int,
) -> tuple[int, int, int, int]:
    """把 point 选区换算成「某张已渲染页面图」上的像素框。

    界面叠框用：预览图按 display dpi 渲染，但选区仍是 point，
    靠这个函数把框画到预览图的正确位置。
    """
    return rect_to_pixels(rect, width_pt, height_pt, image_width_px, image_height_px)


def text_length_ratio(before: str, after: str) -> float:
    """水印处理后的正文文字保留率，用于校验是否误删正文。"""
    b = len((before or "").strip())
    a = len((after or "").strip())
    if b == 0:
        return 1.0
    return a / b


def png_size(data: bytes) -> tuple[int, int]:
    from PIL import Image

    with Image.open(io.BytesIO(data)) as img:
        return img.width, img.height


def document_summary(path: str | Path) -> dict[str, Any]:
    """导入前的体检信息，界面展示用。"""
    doc = open_document(path)
    try:
        pages = []
        for i in range(min(doc.page_count, 3)):
            w, h = page_size(doc[i])
            pages.append({"page_number": i + 1, "width_pt": w, "height_pt": h})
        return {
            "page_count": doc.page_count,
            "metadata": doc.metadata or {},
            "sample_pages": pages,
        }
    finally:
        doc.close()
