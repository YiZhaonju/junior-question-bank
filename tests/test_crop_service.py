"""裁剪出图测试：几何正确、dpi 无关、图片源不插值。"""
from __future__ import annotations

import io

from PIL import Image

from app.config.paths import from_rel
from app.repositories import page_repo, source_repo
from app.services import crop_service, import_service
from tests.helpers import make_image, make_pdf, make_pdf_with_blue_box


def _import(data: bytes, name: str) -> tuple[dict, dict]:
    result = import_service.import_pdf(data, name)
    assert result.ok, result.message
    source = source_repo.get_source(result.data["source_id"])
    page = page_repo.list_pages(source["source_id"])[0]
    return source, page


def _png(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data)).convert("RGB")


def test_crop_size_follows_rect_and_dpi(db):
    source, page = _import(make_pdf(pages=1), "裁剪尺寸.pdf")
    data, w, h = crop_service.render_crop(source, page, (100, 100, 300, 200), 144)
    # 200pt × 200pt，144dpi = 2 倍
    assert abs(w - 400) <= 2
    assert abs(h - 200) <= 2
    assert _png(data).size == (w, h)


def test_crop_hits_the_right_area(db):
    """精确校验：框在蓝色块上取到蓝，框在空白处取到白。"""
    source, page = _import(make_pdf_with_blue_box((50, 50, 250, 150)), "定位.pdf")

    inside, _, _ = crop_service.render_crop(source, page, (60, 60, 240, 140), 72)
    img = _png(inside)
    r, g, b = img.getpixel((img.width // 2, img.height // 2))
    assert b > 150 and r < 100, f"应取到蓝色块，实际 RGB=({r},{g},{b})"

    outside, _, _ = crop_service.render_crop(source, page, (300, 200, 380, 280), 72)
    img2 = _png(outside)
    r2, g2, b2 = img2.getpixel((img2.width // 2, img2.height // 2))
    assert min(r2, g2, b2) > 240, f"应取到白色背景，实际 RGB=({r2},{g2},{b2})"


def test_crop_on_rotated_page_is_consistent(db):
    source, page = _import(make_pdf(pages=1, rotation=90), "旋转页.pdf")
    # 旋转 90° 后页面尺寸互换
    assert page["width_pt"] == 842.0
    assert page["height_pt"] == 595.0
    data, w, h = crop_service.render_crop(source, page, (100, 100, 400, 300), 72)
    assert (w, h) == (300, 200)


def test_image_crop_keeps_native_resolution(db):
    from app.config.paths import TEMP_DIR, to_rel

    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    img_path = TEMP_DIR / "native_crop.png"
    img_path.write_bytes(make_image(800, 600))
    source = {"file_type": "png", "original_path": to_rel(img_path)}
    page = {"page_number": 1, "width_pt": 800.0, "height_pt": 600.0, "rotation": 0}
    try:
        data, w, h = crop_service.render_crop(source, page, (100, 100, 500, 400), 300)
    finally:
        img_path.unlink(missing_ok=True)
    assert (w, h) == (400, 300)
    assert _png(data).size == (400, 300)


def test_save_crop_writes_file_and_returns_rel_path(db):
    source, page = _import(make_pdf(pages=1), "落盘.pdf")
    info = crop_service.save_crop(source, page, (60, 60, 300, 200), 200)
    path = from_rel(info["asset_path"])
    assert path.exists()
    assert path.suffix == ".png"
    assert info["width_px"] > 0 and info["height_px"] > 0
    assert info["render_dpi"] == 200


def test_save_fullpage_covers_whole_page(db):
    source, page = _import(make_pdf(pages=1), "整页.pdf")
    info = crop_service.save_fullpage(source, page, 100)
    # A4 595×842pt @100dpi ≈ 826×1169
    assert abs(info["width_px"] - 826) <= 3
    assert abs(info["height_px"] - 1169) <= 3


def test_crop_fails_when_source_file_missing(db):
    source, page = _import(make_pdf(pages=1), "丢失.pdf")
    from_rel(source["original_path"]).unlink()
    try:
        crop_service.render_crop(source, page, (50, 50, 200, 200), 150)
    except crop_service.CropError as exc:
        assert "丢失" in str(exc) or "无法" in str(exc)
    else:
        raise AssertionError("原始文件缺失时应报错")
