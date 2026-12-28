"""试卷导入页：仅保留三场景 PDF 导入与已导入试卷管理，上传后自动识别并直达框选校对。"""
from __future__ import annotations

import streamlit as st

from app.config.defaults import IMPORT_MODES
from app.modules.common import (
    badge,
    ensure_ready,
    flash,
    footer,
    human_size,
    page_header,
    render_flash,
)
from app.services import exam_lookup_service, import_service

STATE = "imp"


def _state() -> None:
    st.session_state.setdefault(f"{STATE}_swap_upload", False)


def render() -> None:
    ensure_ready()
    _state()
    page_header(
        "📥 试卷导入",
        "支持三种常见 PDF 试卷情况；导入时自动标记来源文件名并识别题号框，直达框选校对页微调确认。",
    )
    render_flash()

    _upload_panel()
    st.divider()
    _source_list_panel()
    footer()


def _show_pdf_precheck_warning(q_file) -> None:
    if q_file is None:
        return
    chk = exam_lookup_service.check_title_against_bank(q_file.name, file_bytes=q_file.getvalue())
    st_code = chk.get("status")
    ms = chk.get("matches") or []
    if st_code == "new" or not ms:
        return
    m0 = ms[0]
    if st_code == "exact_imported":
        st.warning(
            f"⚠️ 查重提醒：题库中已导入过同名/同文件试卷《{m0['name']}》"
            f"（{m0.get('source_id') or ''} · 已入库 {m0['question_count']} 题 / 含答案 {m0['answered_count']} 题）。"
        )
    elif st_code == "similar_imported":
        st.warning(
            f"⚠️ 查重提醒：题库中已有高度相似试卷《{m0['name']}》"
            f"（{m0.get('source_id') or ''} · 已入库 {m0['question_count']} 题 / 含答案 {m0['answered_count']} 题），请确认是否重复导入。"
        )
    elif st_code == "pending_review":
        st.warning(f"⚠️ 队列提醒：待审核/待框选队列中已有《{m0['name']}》，无需重复导入。")


def _upload_panel() -> None:
    mode_keys = ["single_qa", "pair_qa", "single_q"]
    mode = st.radio(
        "第一步：选择 PDF 文件情况",
        options=mode_keys,
        format_func=lambda k: IMPORT_MODES.get(k, k),
        horizontal=True,
        key=f"{STATE}_mode",
    )

    if mode == "single_qa":
        st.caption("适用于：一份 PDF 前半部分是试题、后半部分（或卷末）附参考答案与解析。")
        q_file = st.file_uploader(
            "选择「题目 + 答案」PDF 文件",
            type=["pdf"],
            key=f"{STATE}_file_single_qa",
        )
        if q_file is not None:
            st.caption(
                f"来源名称将自动记为：**{import_service.clean_source_name(q_file.name)}** "
                f"（{human_size(q_file.size)}）"
            )
            _show_pdf_precheck_warning(q_file)
            if st.button("🚀 导入并自动识别", type="primary", key=f"{STATE}_go_single_qa"):
                _run_import("single_qa", q_file, None)

    elif mode == "single_q":
        st.caption("适用于：只有试题没有答案的练习卷或空白考卷（答案可日后在题库里补录）。")
        q_file = st.file_uploader(
            "选择「仅题目」PDF 文件",
            type=["pdf"],
            key=f"{STATE}_file_single_q",
        )
        if q_file is not None:
            st.caption(
                f"来源名称将自动记为：**{import_service.clean_source_name(q_file.name)}** "
                f"（{human_size(q_file.size)}）"
            )
            _show_pdf_precheck_warning(q_file)
            if st.button("🚀 导入并自动识别", type="primary", key=f"{STATE}_go_single_q"):
                _run_import("single_q", q_file, None)

    else:
        st.caption("适用于：学生版（题目卷）和教师版/解析版（答案卷）分开在两个 PDF 文件。")
        col_q, col_swap, col_a = st.columns([5, 1.2, 5])
        swapped = bool(st.session_state.get(f"{STATE}_swap_upload"))
        with col_q:
            f1 = st.file_uploader(
                "文件 A（默认：题目 PDF）" if not swapped else "文件 A（已互换为：答案 PDF）",
                type=["pdf"],
                key=f"{STATE}_pair_f1",
            )
        with col_swap:
            st.write("")
            st.write("")
            if st.button("⇄ 互换", key=f"{STATE}_btn_swap", help="切换哪份作题目卷、哪份作答案卷"):
                st.session_state[f"{STATE}_swap_upload"] = not swapped
                st.rerun()
        with col_a:
            f2 = st.file_uploader(
                "文件 B（默认：答案 PDF）" if not swapped else "文件 B（已互换为：题目 PDF）",
                type=["pdf"],
                key=f"{STATE}_pair_f2",
            )

        q_actual, a_actual = (f2, f1) if swapped else (f1, f2)
        if q_actual is not None:
            _show_pdf_precheck_warning(q_actual)
        if q_actual is not None and a_actual is not None:
            st.caption(
                f"题目来源将记为：**{import_service.clean_source_name(q_actual.name)}** ｜ "
                f"配套答案卷：**{import_service.clean_source_name(a_actual.name)}**"
            )
            if st.button("🚀 导入双文件并自动识别配对", type="primary", key=f"{STATE}_go_pair"):
                _run_import("pair_qa", q_actual, a_actual)


def _run_import(mode: str, q_file, a_file) -> None:
    from app.navigation import goto_editor

    bar = st.progress(0.0, text="正在解析 PDF 页面与自动识别题号…")

    def _on_prog(cur: int, total: int) -> None:
        if total > 0:
            bar.progress(min(1.0, cur / total), text=f"正在渲染第 {cur}/{total} 页…")

    res = import_service.import_exam_pdf(
        mode,
        q_file.getvalue(),
        q_file.name,
        a_data=a_file.getvalue() if a_file is not None else None,
        a_filename=a_file.name if a_file is not None else "",
        progress_cb=_on_prog,
    )
    bar.empty()
    if not res.ok:
        st.error(res.message)
        return

    flash(res)
    goto_editor(source_id=res.data["source_id"])


def _source_list_panel() -> None:
    from app.navigation import PAGE_AI_IMPORT, PAGE_BROWSER, goto, goto_editor

    c_title, c_kw = st.columns([2.6, 2.4])
    c_title.markdown("##### 已导入试卷列表")
    kw = c_kw.text_input(
        "按文件名筛选",
        placeholder="多词/同义词查找，如：25-26 鼓楼 初二上 数学…",
        label_visibility="collapsed",
        key=f"{STATE}_kw",
    )

    all_rows = import_service.list_sources_with_stats(keyword="", limit=300)
    if kw.strip():
        matched_sids = {
            h["source_id"]
            for h in exam_lookup_service.search_all_exams(kw, limit=300)
            if h.get("source_id")
        }
        rows = [r for r in all_rows if r["source_id"] in matched_sids]
    else:
        rows = all_rows[:100]

    if not rows:
        if kw.strip():
            st.success("🟢 未搜到匹配的已导入试卷（该试卷尚未入库）。")
        else:
            st.caption("暂无已导入的 PDF 试卷。在上方选择 PDF 文件即可开始。")
        return

    for row in rows:
        sid = row["source_id"]
        mode = row.get("import_mode") or "single_qa"
        mode_text = {
            "single_q": "仅题目",
            "single_qa": "题答同卷",
            "pair_qa": "题答双文件",
            "ai_split": "AI拆解包",
        }.get(mode, "PDF")
        q_cnt = int(row.get("question_count") or 0)
        a_cnt = int(row.get("answered_count") or 0)
        has_draft = bool(row.get("has_draft"))

        with st.container(border=True):
            c_info, c_ren, c_act1, c_act2, c_act3 = st.columns([4.7, 1.1, 1.4, 1.4, 1.1])
            short_txt = (row.get("short_name") or "").strip()
            with c_info:
                tags_html = badge(mode_text, "purple" if mode == "ai_split" else "blue")
                if short_txt:
                    tags_html += " " + badge(f"简称：{short_txt}", "gray")
                if q_cnt > 0:
                    tags_html += " " + badge(f"已入库 {q_cnt} 题", "green")
                    tags_html += " " + (
                        badge(f"含答案 {a_cnt} 题", "blue")
                        if a_cnt > 0
                        else badge("缺答案", "orange")
                    )
                if has_draft:
                    tags_html += " " + badge("有待确认草稿", "orange")
                ans_note = (
                    f" ＋ 答案卷《{row['answer_source_name']}》（{row.get('answer_page_count') or 0} 页）"
                    if row.get("answer_source_name")
                    else ""
                )
                st.markdown(
                    f"**{row['name']}**{ans_note} &nbsp; {tags_html}",
                    unsafe_allow_html=True,
                )
                st.caption(
                    f"{row.get('page_count_actual') or 0} 页 · "
                    f"{human_size(row.get('file_size'))} · 导入于 {row.get('import_time') or ''}"
                )
            with c_ren:
                with st.popover("✏️ 改名", use_container_width=True):
                    nn = st.text_input("试卷名称", value=row["name"], key=f"{STATE}_rn_inp_{sid}")
                    ns = st.text_input(
                        "组卷来源简称（如：2025鼓楼期中）",
                        value=short_txt,
                        key=f"{STATE}_rn_short_{sid}",
                    )
                    if st.button("保存", type="primary", key=f"{STATE}_rn_btn_{sid}", use_container_width=True):
                        res = import_service.rename_source(sid, nn, short_name=ns)
                        flash(res)
                        st.rerun()
            with c_act1:
                if mode == "ai_split":
                    if st.button("🤖 补导答案", key=f"{STATE}_ai_{sid}", use_container_width=True):
                        st.session_state["ai_attach_src_id"] = sid
                        goto(PAGE_AI_IMPORT)
                else:
                    label = "✂️ 继续校对" if has_draft else "✂️ 框选校对"
                    if st.button(label, key=f"{STATE}_ed_{sid}", use_container_width=True):
                        goto_editor(source_id=sid)
            with c_act2:
                if st.button(
                    f"📚 看题({q_cnt})",
                    key=f"{STATE}_qb_{sid}",
                    disabled=(q_cnt == 0),
                    use_container_width=True,
                ):
                    st.session_state["qb_jump_source_id"] = sid
                    goto(PAGE_BROWSER)
            with c_act3:
                if st.button("🗑️ 删除", key=f"{STATE}_del_{sid}", use_container_width=True):
                    res = import_service.delete_source_files(sid)
                    flash(res)
                    st.rerun()
