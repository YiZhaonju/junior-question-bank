"""题目文字来源（text provider）。

**当前不做 OCR**：只读 PDF 自带的文字层。`source_pages.text_content` 存的是整页
文字（导入时由 `pdf_service.page_text()` 写入），按选区找题干需要坐标，所以这里
直接从原 PDF 取文本行 bbox 与选区求交。图片导入 / 纯扫描件没有文字层，返回空串，
这一路靠 `question_assets.dhash` 图片指纹兜底。

这是 V1.5 设计里预留的 provider 接口：将来要接本地 RapidOCR / 云端 OCR，
只换 `region_text()` 的实现即可，`duplicate_service` 与四个界面入口都不用改。

坐标遵循全项目约定：point、原点左上、已应用旋转。PyMuPDF 的 `get_text("dict")`
返回的是**未旋转**坐标，必须乘 `page.rotation_matrix` 才能和界面上的显示坐标
对齐（见 DEVELOPMENT.md 硬约定 3 与 layout_service 的踩坑记录）。
"""
from __future__ import annotations

from pathlib import Path

import pymupdf

from app.config.paths import from_rel
from app.repositories import source_repo
from app.services import pdf_service


def _source_file(source: dict) -> Path | None:
    """优先用处理副本（水印处理过的），否则用原始文件。"""
    for key in ("processed_path", "original_path"):
        rel = source.get(key)
        if rel:
            path = from_rel(rel)
            if path and path.exists():
                return path
    return None


def region_text(page: dict, rect: tuple[float, float, float, float]) -> str:
    """取选区内的题干文字；没有文字层、文件丢失或出错都返回空串。

    只读，不写盘，不建任何记录。失败一律静默：查重是提示功能，
    不能因为取不到文字就阻断老师建题。
    """
    source = source_repo.get_source(page.get("source_id") or "")
    if not source or (source.get("file_type") or "").lower() != "pdf":
        return ""
    path = _source_file(source)
    if not path:
        return ""
    try:
        doc = pdf_service.open_document(path)
    except Exception:
        return ""
    try:
        index = int(page.get("page_number") or 1) - 1
        if index < 0 or index >= doc.page_count:
            return ""
        target = doc[index]
        rotation = int(page.get("rotation") or 0) % 360
        if rotation:
            target.set_rotation(rotation)
        matrix = target.rotation_matrix
        x0, y0, x1, y1 = (float(v) for v in rect)
        clip = pymupdf.Rect(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        parts: list[str] = []
        data = target.get_text("dict") or {}
        for block in data.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                try:
                    line_rect = pymupdf.Rect(line["bbox"]) * matrix
                except (KeyError, TypeError, ValueError):
                    continue
                if not line_rect.intersects(clip):
                    continue
                text = "".join(
                    str(span.get("text") or "") for span in line.get("spans", [])
                ).strip()
                if text:
                    parts.append(text)
        return " ".join(parts)
    except Exception:
        return ""
    finally:
        doc.close()
