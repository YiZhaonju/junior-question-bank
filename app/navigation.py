"""页面注册与跨页跳转（V2 精简为 5 个核心页面）。

流程顺序：试卷导入 → 框选校对 → 题库管理 → 组卷导出 → 备份与设置
"""
from __future__ import annotations

import streamlit as st

from app.modules.ai_import.page import render as ai_import_page
from app.modules.import_manager.page import render as import_page
from app.modules.mistake_archive.page import render as mistake_archive_page
from app.modules.page_editor.page import render as editor_page
from app.modules.paper_builder.page import render as paper_page
from app.modules.question_browser.page import render as browser_page
from app.modules.settings.page import render as settings_page
from app.modules.targeted_practice.page import render as targeted_page

PAGE_IMPORT = st.Page(
    import_page, title="试卷导入", icon="📥", url_path="import", default=True
)
PAGE_AI_IMPORT = st.Page(
    ai_import_page, title="AI拆解导入", icon="🤖", url_path="ai-import"
)
PAGE_EDITOR = st.Page(editor_page, title="框选校对", icon="✂️", url_path="page-editor")
PAGE_BROWSER = st.Page(browser_page, title="题库管理", icon="📚", url_path="question-browser")
PAGE_PAPER = st.Page(paper_page, title="组卷导出", icon="📄", url_path="paper-builder")
PAGE_MISTAKE_ARCHIVE = st.Page(
    mistake_archive_page, title="错题档案", icon="📒", url_path="mistake-archive"
)
PAGE_TARGETED = st.Page(
    targeted_page, title="错题巩固", icon="🎯", url_path="targeted-practice"
)
PAGE_SETTINGS = st.Page(settings_page, title="备份与设置", icon="⚙️", url_path="settings")

PAGES = {
    "核心流程": [
        PAGE_IMPORT,
        PAGE_AI_IMPORT,
        PAGE_EDITOR,
        PAGE_BROWSER,
        PAGE_PAPER,
        PAGE_MISTAKE_ARCHIVE,
        PAGE_TARGETED,
    ],
    "系统维护": [
        PAGE_SETTINGS,
    ],
}


def goto(page) -> None:
    st.switch_page(page)


def goto_editor(source_id: str = "", page_id: str = "") -> None:
    del page_id
    if source_id:
        st.session_state["editor_source_id"] = source_id
        st.session_state["editor_force_source_pick"] = True
    st.switch_page(PAGE_EDITOR)
