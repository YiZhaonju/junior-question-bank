"""Streamlit 自定义组件封装：全屏双栏框选校对工作台 (workbench_canvas) 与单图框选器 (crop_selector)。"""
from __future__ import annotations

import base64
import io
from functools import lru_cache
from pathlib import Path

from PIL import Image
import streamlit.components.v1 as components

from app.config.paths import from_rel

_CROP_DIR = Path(__file__).resolve().parent / "crop_selector"
_WORKBENCH_DIR = Path(__file__).resolve().parent / "workbench_canvas"

_crop_selector = components.declare_component("qb_crop_selector", path=str(_CROP_DIR))
_workbench_canvas = components.declare_component("qb_workbench_canvas", path=str(_WORKBENCH_DIR))

TYPE_QUESTION = "q"
TYPE_ANSWER = "a"

EMPTY_CROP_VALUE = {
    "rects": [],
    "types": [],
    "seq": 0,
    "owners": [],
    "selected_owner": None,
}

EMPTY_WORKBENCH_VALUE = {
    "action": "",
    "boxes": [],
    "ignore_orphan": False,
    "seq": 0,
}


def image_data_url(png_bytes: bytes | None) -> str:
    if not png_bytes:
        return ""
    return "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")


@lru_cache(maxsize=256)
def _cached_preview_data_url(abs_path_str: str, mtime_ns: int) -> str:
    """把页面预览 PNG 转成高清晰度轻量 JPEG DataURL，体积缩减约 75%，老机器局域网秒开。
    注意：这只用于画布背景展示；确认入库裁剪始终回原矢量 PDF 按 300 DPI 无损出图。
    """
    del mtime_ns
    path = Path(abs_path_str)
    if not path.exists():
        return ""
    try:
        with Image.open(path) as img:
            rgb = img.convert("RGB")
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=85, optimize=True)
            return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        raw = path.read_bytes()
        return image_data_url(raw)


def page_preview_data_url(render_rel_path: str | None) -> str:
    if not render_rel_path:
        return ""
    p = from_rel(render_rel_path)
    if not p or not p.exists():
        return ""
    try:
        mtime = p.stat().st_mtime_ns
    except OSError:
        mtime = 0
    return _cached_preview_data_url(str(p), mtime)


def workbench_canvas(
    *,
    token: str,
    mode: str,
    q_title: str,
    a_title: str,
    q_pages: list[dict],
    a_pages: list[dict],
    boxes: list[dict],
    split_page: int | None = None,
    key: str = "wb_main",
) -> dict:
    """全卷双栏鼠标+键盘框选校对工作台。仅在用户点击保存草稿或确认入库时回传一次数据。"""
    page_images: dict[str, str] = {}
    for p in [*q_pages, *a_pages]:
        pid = str(p.get("page_id") or "")
        if pid and pid not in page_images:
            page_images[pid] = page_preview_data_url(p.get("render_path"))

    def _slim_pages(pages: list[dict]) -> list[dict]:
        return [
            {
                "page_id": str(p["page_id"]),
                "page_number": int(p["page_number"]),
                "width_pt": float(p.get("width_pt") or 595.0),
                "height_pt": float(p.get("height_pt") or 842.0),
            }
            for p in pages
        ]

    val = _workbench_canvas(
        token=str(token),
        mode=str(mode or "single_qa"),
        q_title=str(q_title or "题目栏"),
        a_title=str(a_title or "答案栏"),
        q_pages=_slim_pages(q_pages),
        a_pages=_slim_pages(a_pages),
        page_images=page_images,
        boxes=list(boxes or []),
        split_page=int(split_page or 1),
        key=key,
        default=dict(EMPTY_WORKBENCH_VALUE),
    )
    if not isinstance(val, dict):
        return dict(EMPTY_WORKBENCH_VALUE)
    return {
        "action": str(val.get("action") or ""),
        "boxes": list(val.get("boxes") or []),
        "ignore_orphan": bool(val.get("ignore_orphan")),
        "seq": int(val.get("seq") or 0),
    }


def crop_selector(
    image_bytes: bytes | None,
    width_pt: float,
    height_pt: float,
    rects: list[list[float]] | None = None,
    rect_types: list[str] | None = None,
    key: str | None = None,
    min_size: float = 4.0,
) -> dict:
    out_rects = [list(map(float, r)) for r in (rects or [])]
    raw_types = list(rect_types or [])
    types_padded = [
        raw_types[i] if i < len(raw_types) else TYPE_QUESTION
        for i in range(len(out_rects))
    ]
    value = _crop_selector(
        image=image_data_url(image_bytes),
        width_pt=float(width_pt or 1),
        height_pt=float(height_pt or 1),
        rects=out_rects,
        rect_types=types_padded,
        owners=[None] * len(out_rects),
        labels=[""] * len(out_rects),
        readonly=False,
        highlight_owner=None,
        scroll_token="",
        scroll_owner=None,
        min_size=float(min_size),
        key=key,
        default=dict(EMPTY_CROP_VALUE),
    )
    if not isinstance(value, dict):
        return dict(EMPTY_CROP_VALUE)
    return {
        "rects": [list(map(float, r)) for r in (value.get("rects") or [])],
        "types": [
            TYPE_ANSWER if str(t) == TYPE_ANSWER else TYPE_QUESTION
            for t in (value.get("types") or [])
        ],
        "seq": int(value.get("seq") or 0),
    }


def is_available() -> bool:
    return (_WORKBENCH_DIR / "index.html").exists()
