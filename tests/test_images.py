"""坐标换算与裁剪测试。

坐标是「框选」能否正确复现的关键，必须覆盖缩放、边界、翻转、旋转页面。
"""
from __future__ import annotations

import pytest

from app.utils.images import rect_to_pixels


def test_basic_scaling():
    # 页面 595x842 pt（A4），渲染图 1240x1754 px（150dpi）
    box = rect_to_pixels((100, 100, 200, 200), 595, 842, 1240, 1754)
    left, top, right, bottom = box
    assert left == round(100 * 1240 / 595)
    assert top == round(100 * 1754 / 842)
    assert right == round(200 * 1240 / 595)
    assert bottom == round(200 * 1754 / 842)
    assert right > left and bottom > top


def test_dpi_independence():
    """同一组 point 坐标，在不同 dpi 渲染图上应得到等比例像素框。"""
    a = rect_to_pixels((50, 60, 150, 160), 595, 842, 1240, 1754)
    b = rect_to_pixels((50, 60, 150, 160), 595, 842, 2480, 3508)
    assert b[2] - b[0] == pytest.approx((a[2] - a[0]) * 2, abs=2)


def test_clamped_to_bounds():
    box = rect_to_pixels((-50, -50, 9999, 9999), 595, 842, 1240, 1754)
    assert box == (0, 0, 1240, 1754)


def test_flipped_rect_is_normalized():
    box = rect_to_pixels((200, 200, 100, 100), 595, 842, 1240, 1754)
    normal = rect_to_pixels((100, 100, 200, 200), 595, 842, 1240, 1754)
    assert box == normal


def test_degenerate_rect_gives_at_least_one_pixel():
    box = rect_to_pixels((100, 100, 100, 100), 595, 842, 1240, 1754)
    left, top, right, bottom = box
    assert right > left and bottom > top


def test_padding_expands():
    base = rect_to_pixels((100, 100, 200, 200), 595, 842, 1240, 1754)
    padded = rect_to_pixels((100, 100, 200, 200), 595, 842, 1240, 1754, padding_pt=5)
    assert padded[0] < base[0] and padded[1] < base[1]
    assert padded[2] > base[2] and padded[3] > base[3]


def test_rotated_page_uses_swapped_dimensions():
    """旋转 90° 后，页面宽高互换，坐标仍按显示方向解释。"""
    # 原始 A4 纵向 595x842；旋转后显示为 842x595
    box = rect_to_pixels((0, 0, 421, 297.5), 842, 595, 1754, 1240)
    assert box == (0, 0, round(421 * 1754 / 842), round(297.5 * 1240 / 595))


def test_invalid_page_size_raises():
    with pytest.raises(ValueError):
        rect_to_pixels((0, 0, 10, 10), 0, 842, 1240, 1754)


def test_crop_image_real_file(tmp_path):
    """真实裁剪：在 100x100 图上取左上 50x50 区域，结果应为纯红。"""
    from PIL import Image

    from app.utils.images import crop_image

    img = Image.new("RGB", (100, 100), (255, 255, 255))
    for x in range(50):
        for y in range(50):
            img.putpixel((x, y), (255, 0, 0))
    src = tmp_path / "page.png"
    img.save(src)

    out = tmp_path / "crop.png"
    crop_image(src, (0, 0, 50, 50), 100, 100, out)
    with Image.open(out) as cropped:
        assert cropped.size == (50, 50)
        assert cropped.getpixel((10, 10)) == (255, 0, 0)
        assert cropped.getpixel((40, 40)) == (255, 0, 0)
