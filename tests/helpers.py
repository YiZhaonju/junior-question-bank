"""测试用样本文件生成器。"""
from __future__ import annotations

import io

import pymupdf
from PIL import Image

A4_WIDTH_PT = 595.0
A4_HEIGHT_PT = 842.0


def make_pdf(
    pages: int = 2,
    width: float = A4_WIDTH_PT,
    height: float = A4_HEIGHT_PT,
    watermark: bool = False,
    rotation: int = 0,
) -> bytes:
    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page(width=width, height=height)
        page.insert_text((72, 90), f"{i + 1}. Compute the value of question {i + 1}.", fontsize=11)
        page.insert_text((72, 120), "Body paragraph for layout testing.", fontsize=11)
        page.draw_rect(pymupdf.Rect(60, 150, 400, 300), color=(0, 0, 1), width=1.5)
        if watermark:
            page.insert_text(
                (120, 500), "SAMPLE WATERMARK", fontsize=44,
                color=(0.85, 0.85, 0.85), fill_opacity=0.25,
            )
        if rotation:
            page.set_rotation(rotation)
    buf = io.BytesIO()
    doc.save(buf)
    doc.close()
    return buf.getvalue()


def make_image(width: int = 600, height: int = 400, color: str = "white") -> bytes:
    img = Image.new("RGB", (width, height), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def make_questions_pdf(
    count: int = 3,
    numbered: bool = True,
    width: float = A4_WIDTH_PT,
    height: float = A4_HEIGHT_PT,
    section_header: str = "",
    page_title: str = "",
) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=width, height=height)
    top = 90.0
    if page_title:
        page.insert_text((72, 50), page_title, fontsize=16)
        top = max(top, 80.0)
    if section_header:
        page.insert_text((72, 60), section_header, fontsize=13)
        top = 110.0
    step = (height - top - 40) / max(count, 1)
    for i in range(count):
        y = top + i * step
        head = f"{i + 1}. Compute the value of x." if numbered else "Compute the value of x."
        page.insert_text((72, y), head, fontsize=12)
        page.insert_text((72, y + 20), "Show your work below.", fontsize=10)
    buf = io.BytesIO()
    doc.save(buf)
    doc.close()
    return buf.getvalue()


def make_pdf_with_blue_box(box: tuple[int, int, int, int] = (50, 50, 250, 150)) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    page.draw_rect(pymupdf.Rect(*box), color=(0, 0, 1), fill=(0, 0, 1))
    buf = io.BytesIO()
    doc.save(buf)
    doc.close()
    return buf.getvalue()


def pdf_page_count(data: bytes) -> int:
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        return doc.page_count
    finally:
        doc.close()


def pdf_text(data: bytes) -> str:
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        return "".join(doc[i].get_text("text") for i in range(doc.page_count))
    finally:
        doc.close()


def seed_question(name: str, text: str = "", difficulty: int = 3) -> tuple[str, str]:
    from app.database import init_database
    from app.repositories import question_repo
    from app.services import import_service

    init_database()
    imported = import_service.import_pdf(make_pdf(pages=1), name)
    assert imported.ok, imported.message
    source_id = imported.data["source_id"]
    question_id = question_repo.create_question(
        subject_id="math",
        question_type="choice",
        difficulty=difficulty,
        difficulty_set=1 if difficulty else 0,
        question_text=text,
        source_id=source_id,
    )
    return question_id, source_id
