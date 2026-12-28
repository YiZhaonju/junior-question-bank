"""题目区域出图。

统一处理两种来源：
    - PDF 页：拿原始坐标回原 PDF 按目标 dpi 重新渲染，清晰度不随预览缩放损失；
    - 图片页：在原图上按比例裁剪，不做放大插值，避免产生虚假细节。

对外只暴露 render_crop() / save_crop()，界面层不直接碰 PyMuPDF 或 PIL。
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image

from app.config.paths import QUESTION_ASSETS, from_rel, to_rel, unique_path
from app.services import pdf_service
from app.utils.images import open_image, rect_to_pixels


class CropError(Exception):
    """裁剪相关错误，message 直接面向用户。"""


def _resolve_file(source: dict) -> Path:
    """优先用处理副本（如水印已处理），否则用原始文件。"""
    for key in ("processed_path", "original_path"):
        rel = source.get(key)
        if rel:
            p = from_rel(rel)
            if p and p.exists():
                return p
    raise CropError("来源文件已丢失，无法生成题目图片")


def render_crop(
    source: dict,
    page: dict,
    rect: tuple[float, float, float, float],
    dpi: int,
    padding_pt: float = 0.0,
) -> tuple[bytes, int, int]:
    """按 point 坐标出图。返回 (PNG 字节, 宽px, 高px)。"""
    width_pt = float(page.get("width_pt") or 0)
    height_pt = float(page.get("height_pt") or 0)
    if width_pt <= 0 or height_pt <= 0:
        raise CropError("页面尺寸记录异常，无法裁剪")

    file_type = (source.get("file_type") or "").lower()
    path = _resolve_file(source)

    if file_type == "pdf":
        return _render_pdf_crop(path, page, rect, dpi, padding_pt)
    return _render_image_crop(path, page, rect, padding_pt)


def _render_pdf_crop(
    path: Path,
    page: dict,
    rect: tuple[float, float, float, float],
    dpi: int,
    padding_pt: float,
) -> tuple[bytes, int, int]:
    doc = pdf_service.open_document(path)
    try:
        index = int(page.get("page_number") or 1) - 1
        if index < 0 or index >= doc.page_count:
            raise CropError(f"页码超出范围：第 {index + 1} 页")
        target = doc[index]
        # 用户在界面上旋转过页面时，必须在同一旋转下出图，否则坐标错位。
        # set_rotation 只作用于内存中的 Page 对象，不写回文件。
        rotation = int(page.get("rotation") or 0) % 360
        if rotation:
            target.set_rotation(rotation)
        return pdf_service.render_region_png(target, rect, dpi, padding_pt)
    finally:
        doc.close()


def _render_image_crop(
    path: Path,
    page: dict,
    rect: tuple[float, float, float, float],
    padding_pt: float,
) -> tuple[bytes, int, int]:
    """图片源：1px 视作 1pt，按比例在原图上裁剪。"""
    try:
        img = open_image(path)
    except Exception as exc:
        raise CropError(f"图片读取失败：{exc}") from exc

    rotation = int(page.get("rotation") or 0) % 360
    if rotation:
        img = img.rotate(-rotation, expand=True)

    width_pt = float(page.get("width_pt") or img.width)
    height_pt = float(page.get("height_pt") or img.height)

    box = rect_to_pixels(
        rect, width_pt, height_pt, img.width, img.height, padding_pt=padding_pt
    )
    cropped = img.convert("RGB").crop(box)

    import io

    buf = io.BytesIO()
    cropped.save(buf, format="PNG", optimize=True)
    return buf.getvalue(), cropped.width, cropped.height


def save_crop(
    source: dict,
    page: dict,
    rect: tuple[float, float, float, float],
    dpi: int,
    prefix: str = "q",
    padding_pt: float = 0.0,
    base_dir: Path | None = None,
) -> dict:
    """出图并落到 assets 目录，返回入库所需信息。

    base_dir 用于把答案图与题目图分开放（ANSWER_ASSETS / QUESTION_ASSETS），
    两者走同一套出图逻辑，不复制粘贴。
    """
    data, w, h = render_crop(source, page, rect, dpi, padding_pt)
    path = unique_path(base_dir or QUESTION_ASSETS, prefix, ".png")
    path.write_bytes(data)
    return {
        "asset_path": to_rel(path),
        "width_px": w,
        "height_px": h,
        "render_dpi": int(dpi),
        "bytes": len(data),
    }


def _fill_white(png: bytes, page: dict, rects: list) -> bytes:
    """把指定矩形涂成白色，用于从整页图里抹掉答案区。

    坐标系与页面一致（显示坐标系，旋转已应用），所以直接按页面宽高换算比例。
    """
    import io

    from PIL import ImageDraw

    img = Image.open(io.BytesIO(png)).convert("RGB")
    width_pt = float(page.get("width_pt") or img.width)
    height_pt = float(page.get("height_pt") or img.height)
    draw = ImageDraw.Draw(img)
    for rect in rects:
        box = rect_to_pixels(tuple(rect), width_pt, height_pt, img.width, img.height)
        draw.rectangle(box, fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def save_fullpage(
    source: dict,
    page: dict,
    dpi: int,
    prefix: str = "fp",
    exclude_rects: list | None = None,
    base_dir: Path | None = None,
) -> dict:
    """整页保存：整页按高 dpi 渲染，不裁剪。

    exclude_rects 用于「答案和题目在同一页」的场景：用户把答案区标出来后，
    这里把答案区涂白再存，避免答案跟着题目图一起进学生版 PDF。
    """
    width_pt = float(page.get("width_pt") or 0)
    height_pt = float(page.get("height_pt") or 0)
    if width_pt <= 0 or height_pt <= 0:
        raise CropError("页面尺寸记录异常，无法整页保存")

    full = (0.0, 0.0, width_pt, height_pt)
    if not exclude_rects:
        return save_crop(
            source, page, full, dpi, prefix=prefix, base_dir=base_dir
        )

    data, w, h = render_crop(source, page, full, dpi)
    data = _fill_white(data, page, exclude_rects)
    path = unique_path(base_dir or QUESTION_ASSETS, prefix, ".png")
    path.write_bytes(data)
    return {
        "asset_path": to_rel(path),
        "width_px": w,
        "height_px": h,
        "render_dpi": int(dpi),
        "bytes": len(data),
    }


def estimate_size(
    page: dict, rect: tuple[float, float, float, float], dpi: int
) -> tuple[int, int]:
    """界面提示用：该选区在目标 dpi 下大约多大。"""
    return pdf_service.rect_pixel_size(
        rect,
        float(page.get("width_pt") or 0),
        float(page.get("height_pt") or 0),
        dpi,
    )


def preview_image_path(page: dict) -> Path | None:
    """预览图路径（导入时已生成，浏览时只读磁盘）。"""
    rel = page.get("render_path")
    return from_rel(rel) if rel else None


def open_preview(page: dict) -> Image.Image | None:
    path = preview_image_path(page)
    if not path or not path.exists():
        return None
    try:
        return Image.open(path)
    except Exception:
        return None
