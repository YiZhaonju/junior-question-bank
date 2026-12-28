"""前端自定义组件注册与默认返回结构测试。"""
from __future__ import annotations

from app.components import (
    EMPTY_CROP_VALUE,
    EMPTY_WORKBENCH_VALUE,
    crop_selector,
    image_data_url,
    is_available,
    workbench_canvas,
)


def test_component_files_present():
    assert is_available()


def test_image_data_url_encoding():
    assert image_data_url(None) == ""
    url = image_data_url(b"\x89PNG\r\n\x1a\n")
    assert url.startswith("data:image/png;base64,")


def test_workbench_canvas_returns_default_without_browser():
    val = workbench_canvas(
        token="t1",
        mode="single_qa",
        q_title="题目栏",
        a_title="答案栏",
        q_pages=[],
        a_pages=[],
        boxes=[],
        key="ut_wb_1",
    )
    assert val == EMPTY_WORKBENCH_VALUE


def test_crop_selector_returns_default_without_browser():
    first = crop_selector(b"", 595.0, 842.0, rects=[], key="ut_crop_1")
    assert {"rects", "types", "seq"} <= set(first)
    assert first["rects"] == EMPTY_CROP_VALUE["rects"]
    first["rects"].append([0, 0, 1, 1])
    second = crop_selector(b"", 595.0, 842.0, rects=[], key="ut_crop_1")
    assert second["rects"] == []
