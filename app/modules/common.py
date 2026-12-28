"""界面公共组件。

页面只负责展示与交互，业务规则一律放在 services/。
"""
from __future__ import annotations

import streamlit as st

from app.config.defaults import (
    APP_NAME,
    APP_VERSION,
    DIFFICULTY_LABELS,
    SOURCE_STATUS,
    UNSET_LABEL,
    difficulty_stars,
)
from app.database import init_database
from app.repositories import system_repo

SIDEBAR_WIDTH_PX = 168
CONTENT_MAX_WIDTH_PX = 0


def layout_css() -> str:
    max_width = f"{CONTENT_MAX_WIDTH_PX}px" if CONTENT_MAX_WIDTH_PX else "none"
    return f"""
    <style>
      .block-container {{
        padding-top: 1.0rem; padding-bottom: 1rem;
        padding-left: 1rem; padding-right: 1rem;
        max-width: {max_width};
      }}
      section[data-testid="stSidebar"] {{
        width: {SIDEBAR_WIDTH_PX}px !important;
        min-width: {SIDEBAR_WIDTH_PX}px !important;
        max-width: {SIDEBAR_WIDTH_PX}px !important;
      }}
      div[data-testid="stColumn"] {{
        padding-left: .25rem; padding-right: .25rem;
      }}
      h4 {{ margin-bottom: .25rem; }}
      .qb-hint {{ color: #5f6368; font-size: .85rem; }}
      div[data-testid="stCode"] pre,
      div[data-testid="stCode"] code,
      div[data-testid="stCodeBlock"] pre,
      div[data-testid="stCodeBlock"] code,
      div[data-testid="stTextArea"] textarea {{
        white-space: pre-wrap !important;
        word-break: break-word !important;
        overflow-wrap: anywhere !important;
        overflow-x: hidden !important;
      }}
    </style>
    """


@st.cache_resource(show_spinner="正在初始化数据库…")
def bootstrap() -> dict:
    return init_database()


def ensure_ready() -> dict:
    return bootstrap()


def page_header(title: str, subtitle: str = "") -> None:
    st.markdown(f"#### {title}")
    if subtitle:
        st.caption(subtitle)
    st.divider()


def _html_escape(text: str) -> str:
    return (
        str(text).replace("&", "&amp;").replace("<", "&lt;")
        .replace(">", "&gt;").replace('"', "&quot;").replace("'", "&#39;")
    )


def badge(text: str, color: str = "gray") -> str:
    palette = {
        "green": ("#e6f4ea", "#1e7e34"),
        "blue": ("#e8f0fe", "#1a56db"),
        "orange": ("#fff4e5", "#b25e00"),
        "red": ("#fdecea", "#b3261e"),
        "gray": ("#f1f3f4", "#5f6368"),
        "purple": ("#f3e8fd", "#7b1fa2"),
    }
    bg, fg = palette.get(color, palette["gray"])
    safe = _html_escape(text)
    return (
        f"<span style='background:{bg};color:{fg};padding:2px 8px;border-radius:10px;"
        f"font-size:12px;white-space:nowrap;'>{safe}</span>"
    )


def tag_badges(tags: list[dict] | None) -> str:
    if not tags:
        return ""
    return " ".join(
        badge(t.get("name") or "", t.get("color") or "gray") for t in tags
    )


def source_badge(status: str) -> str:
    color = {
        "imported": "blue", "processing": "orange", "processed": "green",
        "failed": "red", "archived": "gray",
    }.get(status, "gray")
    return badge(SOURCE_STATUS.get(status, status), color)


def difficulty_html(level: int | None, is_set: int | bool = True) -> str:
    if not is_set or not level:
        return badge(UNSET_LABEL, "gray")
    return f"<span style='color:#d97706;font-size:12.5px;'>{difficulty_stars(level, True)}</span>"


def difficulty_label(level: int) -> str:
    if level == 0:
        return UNSET_LABEL
    return f"{difficulty_stars(level, True)} {DIFFICULTY_LABELS.get(level, '')}"


def show_result(result) -> None:
    if result is None:
        return
    if result.get("ok"):
        st.success(result.get("message") or "操作成功")
    else:
        st.error(result.get("message") or "操作失败")


_FLASH_KEY = "_flash_result"


def flash(result) -> None:
    if result is None:
        return
    st.session_state[_FLASH_KEY] = {
        "ok": bool(result.get("ok")),
        "message": result.get("message") or "",
    }


def render_flash() -> None:
    payload = st.session_state.pop(_FLASH_KEY, None)
    if not payload:
        return
    message = payload.get("message") or ("操作成功" if payload.get("ok") else "操作失败")
    if payload.get("ok"):
        st.success(message)
    else:
        st.error(message)


def text_preview(text: str | None, length: int = 60) -> str:
    s = (text or "").replace("\n", " ").strip()
    if not s:
        return ""
    return s if len(s) <= length else s[:length] + "…"


def human_size(size: int | None) -> str:
    size = int(size or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{size} B"
        size /= 1024
    return f"{size:.1f} GB"


def footer() -> None:
    st.divider()
    st.caption(f"{APP_NAME} · v{APP_VERSION} · 本地运行，数据保存在本机")


@st.cache_data(show_spinner=False)
def dict_subjects() -> list[dict]:
    return system_repo.list_subjects()


@st.cache_data(show_spinner=False)
def dict_question_types() -> list[dict]:
    return system_repo.list_question_types()


def clear_dict_cache() -> None:
    dict_subjects.clear()
    dict_question_types.clear()


def subject_labels(include_all: bool = False, all_label: str = "全部学科") -> tuple[list[str], dict]:
    subjects = dict_subjects()
    labels = [s["name"] for s in subjects]
    mapping = {s["name"]: s["subject_id"] for s in subjects}
    if include_all:
        labels = [all_label] + labels
        mapping[all_label] = ""
    return labels, mapping
