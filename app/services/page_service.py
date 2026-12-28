"""页面级操作：预览渲染、旋转、重生成页面图。

预览一律按需渲染，不长期占内存；导入时生成的 render_path 只用于
缩略图与快速打开，真正放大查看时重新按 dpi 渲染。
"""
from __future__ import annotations

import io

from PIL import Image, ImageOps

from app.config.paths import from_rel, source_page_dir, to_rel
from app.repositories import page_repo, question_repo, source_repo, system_repo
from app.services import pdf_service
from app.services.result import ServiceResult, fail, ok

PREVIEW_MAX_WIDTH = 1400


def _resolve_file(source: dict):
    for key in ("processed_path", "original_path"):
        rel = source.get(key)
        if rel:
            p = from_rel(rel)
            if p and p.exists():
                return p
    return None


def render_preview(source: dict, page: dict, dpi: int = 110) -> bytes | None:
    """按指定 dpi 渲染预览 PNG。旋转按 page['rotation'] 应用。"""
    path = _resolve_file(source)
    if not path:
        return None
    rotation = int(page.get("rotation") or 0) % 360
    file_type = (source.get("file_type") or "").lower()

    if file_type == "pdf":
        try:
            doc = pdf_service.open_document(path)
        except pdf_service.PdfError:
            return None
        try:
            index = int(page.get("page_number") or 1) - 1
            if index < 0 or index >= doc.page_count:
                return None
            target = doc[index]
            if rotation:
                target.set_rotation(rotation)
            data, _, _ = pdf_service.render_page_png(target, dpi)
            return data
        except Exception:
            return None
        finally:
            doc.close()

    try:
        with Image.open(path) as img:
            img = ImageOps.exif_transpose(img).convert("RGB")
            if rotation:
                img = img.rotate(-rotation, expand=True)
            if img.width > PREVIEW_MAX_WIDTH:
                ratio = PREVIEW_MAX_WIDTH / img.width
                img = img.resize((PREVIEW_MAX_WIDTH, int(img.height * ratio)), Image.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="PNG", optimize=True)
            return buf.getvalue()
    except Exception:
        return None


def thumb_bytes(page: dict) -> bytes | None:
    rel = page.get("thumb_path")
    p = from_rel(rel) if rel else None
    if p and p.exists():
        try:
            return p.read_bytes()
        except OSError:
            return None
    return None


def rotate_page(page_id: str, delta: int = 90, dpi: int = 150) -> ServiceResult:
    """顺时针旋转页面。同步更新页面宽高，并重新生成页面图与缩略图。"""
    page = page_repo.get_page(page_id)
    if not page:
        return fail("页面不存在")
    source = source_repo.get_source(page["source_id"])
    if not source:
        return fail("来源资料不存在")

    new_rotation = (int(page.get("rotation") or 0) + int(delta)) % 360
    path = _resolve_file(source)
    if not path:
        return fail("来源文件已丢失")

    width_pt, height_pt = float(page["width_pt"]), float(page["height_pt"])
    render_path = page.get("render_path")
    thumb_path = page.get("thumb_path")

    if (source.get("file_type") or "").lower() == "pdf":
        try:
            doc = pdf_service.open_document(path)
        except pdf_service.PdfError as exc:
            return fail(str(exc))
        try:
            index = int(page["page_number"]) - 1
            target = doc[index]
            if new_rotation:
                target.set_rotation(new_rotation)
            width_pt, height_pt = pdf_service.page_size(target)
            data, _, _ = pdf_service.render_page_png(target, dpi)
            page_dir = source_page_dir(source["source_id"])
            out = page_dir / f"p{int(page['page_number']):04d}.png"
            out.write_bytes(data)
            render_path = to_rel(out)
            thumb = page_dir / f"t{int(page['page_number']):04d}.png"
            _write_thumb(data, thumb)
            thumb_path = to_rel(thumb)
        except Exception as exc:
            return fail(f"旋转失败：{exc}")
        finally:
            doc.close()
    else:
        # 图片源：宽高互换即可，渲染走原图 + 旋转参数
        width_pt, height_pt = height_pt, width_pt

    page_repo.update_page(
        page_id,
        rotation=new_rotation,
        width_pt=width_pt,
        height_pt=height_pt,
        render_path=render_path,
        thumb_path=thumb_path,
    )

    affected = question_repo.questions_on_page(page_id)
    message = f"已旋转到 {new_rotation}°"
    if affected:
        message += f"；注意：该页已有 {len(affected)} 道题，旋转后请检查原有选区是否需要重新框选"
    system_repo.log_action(
        "rotate_page", "page", page_id, {"rotation": new_rotation, "questions": len(affected)}
    )
    return ok(message, {"rotation": new_rotation, "affected": len(affected)})


def _write_thumb(png_bytes: bytes, out_path) -> None:
    from app.config.settings import get_settings

    width = int((get_settings().get("ui", {}) or {}).get("thumb_width", 120) or 120)
    with Image.open(io.BytesIO(png_bytes)) as img:
        img = img.convert("RGB")
        if img.width > width:
            ratio = width / img.width
            img = img.resize((width, max(1, int(img.height * ratio))), Image.LANCZOS)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(out_path, format="PNG", optimize=True)


def regenerate_page_images(page_id: str, dpi: int = 150) -> ServiceResult:
    """页面图丢失或损坏时，按原文件重新生成。"""
    page = page_repo.get_page(page_id)
    if not page:
        return fail("页面不存在")
    source = source_repo.get_source(page["source_id"])
    path = _resolve_file(source) if source else None
    if not path:
        return fail("来源文件已丢失，无法重新生成")

    data = render_preview(source, page, dpi)
    if not data:
        return fail("重新生成失败，请检查原始文件是否完好")

    page_dir = source_page_dir(source["source_id"])
    out = page_dir / f"p{int(page['page_number']):04d}.png"
    out.write_bytes(data)
    thumb = page_dir / f"t{int(page['page_number']):04d}.png"
    _write_thumb(data, thumb)
    page_repo.update_page(
        page_id, render_path=to_rel(out), thumb_path=to_rel(thumb), render_dpi=int(dpi)
    )
    return ok(f"已重新生成第 {page['page_number']} 页的页面图")


def next_page_number(source_id: str, current: int) -> int:
    pages = page_repo.list_pages(source_id)
    if not pages:
        return 1
    numbers = [int(p["page_number"]) for p in pages]
    idx = numbers.index(current) if current in numbers else 0
    return numbers[min(idx + 1, len(numbers) - 1)]


def prev_page_number(source_id: str, current: int) -> int:
    pages = page_repo.list_pages(source_id)
    if not pages:
        return 1
    numbers = [int(p["page_number"]) for p in pages]
    idx = numbers.index(current) if current in numbers else 0
    return numbers[max(idx - 1, 0)]
