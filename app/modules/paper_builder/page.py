"""组卷导出页：纯手动组卷，支持「练习模式」与「标准试卷模式」切换及紧凑版学生卷/答案解析卷 PDF 导出。"""
from __future__ import annotations

from pathlib import Path

import streamlit as st

from app.config.defaults import (
    HEADER_FOOTER_TOKENS,
    MAX_HEADER_FOOTER_LENGTH,
    PAPER_MODES,
    UNSET_CODE,
    UNSET_LABEL,
)
from app.config.paths import from_rel
from app.modules.common import (
    badge,
    dict_question_types,
    ensure_ready,
    flash,
    footer,
    page_header,
    render_flash,
    show_result,
)
from app.services import paper_pdf_service, paper_service

STATE = "paper"


def _state() -> None:
    st.session_state.setdefault(f"{STATE}_current", "")
    st.session_state.setdefault(f"{STATE}_show_imgs", True)


def render() -> None:
    ensure_ready()
    _state()
    page_header(
        "📄 组卷导出",
        "支持「练习模式（不限题型顺排）」与「标准试卷模式（按题型自动分大题）」，一键导出紧凑版学生卷与含原题+解析的答案卷。",
    )
    render_flash()

    papers = paper_service.list_all(limit=60)
    if not papers:
        _empty_paper_panel()
        footer()
        return

    pids = [p["paper_id"] for p in papers]
    by_id = {p["paper_id"]: p for p in papers}

    target_pid = st.session_state.get(f"{STATE}_current") or st.session_state.get("active_paper_id") or ""
    if st.session_state.pop(f"{STATE}_force_pick", False) and target_pid in by_id:
        st.session_state[f"{STATE}_pick"] = target_pid
    elif st.session_state.get(f"{STATE}_pick") not in by_id:
        st.session_state[f"{STATE}_pick"] = target_pid if target_pid in by_id else pids[0]

    # 顶栏：选择试卷 / 新建 / 改名 / 删除 / 去题库选题
    c_pick, c_new, c_ren, c_del, c_add = st.columns([4.2, 1.4, 1.4, 1.2, 1.8])
    picked_pid = c_pick.selectbox(
        "当前试卷",
        options=pids,
        format_func=lambda pid: f"{by_id[pid]['name']}（{by_id[pid]['item_count']} 题）",
        label_visibility="collapsed",
        key=f"{STATE}_pick",
    )
    st.session_state[f"{STATE}_current"] = picked_pid
    st.session_state["active_paper_id"] = picked_pid

    with c_new:
        with st.popover("➕ 新建试卷", use_container_width=True):
            n_name = st.text_input("试卷名称", value=paper_service.default_name(), key=f"{STATE}_new_name")
            if st.button("确认创建", type="primary", key=f"{STATE}_do_create"):
                r = paper_service.create(n_name)
                if r.ok:
                    st.session_state[f"{STATE}_current"] = r.data["paper_id"]
                    st.session_state[f"{STATE}_force_pick"] = True
                flash(r)
                st.rerun()

    detail = paper_service.detail(picked_pid)
    if not detail:
        st.error("试卷读取失败")
        return

    with c_ren:
        with st.popover("✏️ 改卷名", use_container_width=True):
            r_name = st.text_input("新名称", value=detail["name"], key=f"{STATE}_ren_{picked_pid}")
            if st.button("保存名称", type="primary", key=f"{STATE}_do_ren_{picked_pid}"):
                flash(paper_service.rename(picked_pid, r_name))
                st.rerun()

    if c_del.button("🗑️ 删除试卷", key=f"{STATE}_del_{picked_pid}", use_container_width=True):
        res = paper_service.remove(picked_pid)
        st.session_state[f"{STATE}_current"] = ""
        flash(res)
        st.rerun()

    from app.navigation import PAGE_BROWSER, goto

    if c_add.button("📚 去题库挑题加入", type="primary", key=f"{STATE}_go_qb", use_container_width=True):
        st.session_state["active_paper_id"] = picked_pid
        goto(PAGE_BROWSER)

    _mode_and_export_bar(detail)
    st.divider()
    _items_list(detail)
    footer()


def _empty_paper_panel() -> None:
    from app.navigation import PAGE_BROWSER, goto

    st.info("当前还没有任何试卷。你可以在下方新建空白试卷，或直接去「题库管理」勾选题目自动建卷。")
    c1, c2 = st.columns([3, 2])
    name = c1.text_input("试卷名称", value=paper_service.default_name(), key=f"{STATE}_init_name")
    b1, b2 = c2.columns(2)
    b1.write("")
    if b1.button("➕ 创建空白试卷", type="primary", key=f"{STATE}_init_create"):
        r = paper_service.create(name)
        if r.ok:
            st.session_state[f"{STATE}_current"] = r.data["paper_id"]
            st.session_state["active_paper_id"] = r.data["paper_id"]
        flash(r)
        st.rerun()
    b2.write("")
    if b2.button("📚 去题库选题", key=f"{STATE}_init_qb"):
        goto(PAGE_BROWSER)


def _mode_and_export_bar(detail: dict) -> None:
    pid = detail["paper_id"]
    items = detail.get("items") or []
    cur_mode = detail.get("paper_mode") or "practice"
    if cur_mode not in PAPER_MODES:
        cur_mode = "practice"

    with st.container(border=True):
        mc1, mc2 = st.columns([3.5, 2.5])
        mode_keys = ["practice", "exam"]
        picked_mode = mc1.radio(
            "出卷模式",
            options=mode_keys,
            index=mode_keys.index(cur_mode),
            format_func=lambda k: PAPER_MODES[k],
            horizontal=True,
            key=f"{STATE}_mode_{pid}",
        )
        if picked_mode != cur_mode:
            paper_service.set_paper_mode(pid, picked_mode)
            detail["paper_mode"] = picked_mode
            st.rerun()

        cur_show_qsrc = (
            int(detail.get("show_question_source") if detail.get("show_question_source") is not None else 1) == 1
        )
        mc2.write("")
        picked_show_qsrc = mc2.checkbox(
            "每题小字印出来源简称（如：2025鼓楼期中）",
            value=cur_show_qsrc,
            key=f"{STATE}_show_qsrc_{pid}",
        )
        if picked_show_qsrc != cur_show_qsrc:
            paper_service.set_show_question_source(pid, picked_show_qsrc)
            detail["show_question_source"] = 1 if picked_show_qsrc else 0
            st.rerun()

        if picked_mode == "exam" and items:
            unset_cnt = sum(
                1
                for it in items
                if ((it.get("question") or {}).get("question_type") or UNSET_CODE) == UNSET_CODE
            )
            if unset_cnt > 0:
                st.warning(
                    f"提示：当前卷内有 {unset_cnt} 道题尚未设置题型，导出标准试卷时会归在「其他题」；"
                    "可直接在下方每道题右侧下拉框指定题型。"
                )

        # 关联学生与卷首审题提醒框折叠设置（错题巩固卷联动）
        stu_label_tip = f"（当前关联学生：{detail['student_name']}）" if detail.get("student_name") else ""
        with st.expander(f"📌 关联学生与卷首「薄弱点与审题提醒框」{stu_label_tip}", expanded=bool((detail.get("intro_note") or "").strip())):
            from app.services import student_practice_service

            students = student_practice_service.list_students()
            stu_opts = [""] + [s["student_id"] for s in students]
            stu_map = {"": "不关联特定学生", **{s["student_id"]: s["name"] for s in students}}
            cur_sid = detail.get("student_id") or ""
            if cur_sid not in stu_map:
                cur_sid = ""
            sc1, sc2 = st.columns([2.2, 3.8])
            picked_sid = sc1.selectbox(
                "关联学生（生成 PDF 时自动记入该生已练题记录）",
                options=stu_opts,
                index=stu_opts.index(cur_sid),
                format_func=lambda k: stu_map.get(k, k),
                key=f"{STATE}_stu_{pid}",
            )
            show_in = sc2.checkbox(
                "导出学生版 PDF 时在卷首顶部印出「薄弱点与审题提醒框」",
                value=(int(detail.get("show_intro_note") if detail.get("show_intro_note") is not None else 1) == 1),
                key=f"{STATE}_show_in_{pid}",
            )
            in_txt = st.text_area(
                "卷首提醒内容（不含答案，仅写审题避坑与方法提示）",
                value=detail.get("intro_note") or "",
                height=75,
                key=f"{STATE}_in_txt_{pid}",
            )
            if st.button("保存学生与卷首提醒设置", key=f"{STATE}_in_save_{pid}"):
                paper_service.set_paper_student(pid, picked_sid)
                show_result(paper_service.set_intro_note(pid, in_txt, show_in))
                st.rerun()

        # 页眉页脚折叠设置
        with st.expander("⚙️ 自定义页眉与页脚（选填，留空使用默认卷头与页码）", expanded=False):
            tokens_help = "可用占位符：" + "、".join(
                f"`{k}`（{v}）" for k, v in HEADER_FOOTER_TOKENS.items()
            )
            st.caption(tokens_help)
            hc1, hc2, hc3 = st.columns([4, 4, 1.5])
            h_val = hc1.text_input(
                "自定义页眉",
                value=detail.get("header_text") or "",
                max_chars=MAX_HEADER_FOOTER_LENGTH,
                placeholder="例如：{卷名} · 班级____ 姓名____",
                key=f"{STATE}_hf_h_{pid}",
            )
            f_val = hc2.text_input(
                "自定义页脚",
                value=detail.get("footer_text") or "",
                max_chars=MAX_HEADER_FOOTER_LENGTH,
                placeholder="留空默认居中印「第 N 页」",
                key=f"{STATE}_hf_f_{pid}",
            )
            hc3.write("")
            if hc3.button("保存页眉页脚", key=f"{STATE}_hf_save_{pid}", use_container_width=True):
                show_result(paper_service.set_header_footer(pid, h_val, f_val))

        # 导出与下载按钮行
        e1, e2, e3, e4 = st.columns([2.3, 2.5, 2.0, 2.0])
        if e1.button(
            "📄 生成学生版 PDF",
            type="primary",
            disabled=(len(items) == 0),
            key=f"{STATE}_gen_stu_{pid}",
            use_container_width=True,
        ):
            paper_service.set_header_footer(
                pid,
                st.session_state.get(f"{STATE}_hf_h_{pid}", detail.get("header_text") or ""),
                st.session_state.get(f"{STATE}_hf_f_{pid}", detail.get("footer_text") or ""),
            )
            res = paper_pdf_service.generate(pid, "student")
            flash(res)
            st.rerun()

        if e2.button(
            "📘 生成答案解析版 PDF",
            type="primary",
            disabled=(len(items) == 0),
            key=f"{STATE}_gen_ans_{pid}",
            use_container_width=True,
        ):
            paper_service.set_header_footer(
                pid,
                st.session_state.get(f"{STATE}_hf_h_{pid}", detail.get("header_text") or ""),
                st.session_state.get(f"{STATE}_hf_f_{pid}", detail.get("footer_text") or ""),
            )
            res = paper_pdf_service.generate(pid, "answer")
            flash(res)
            st.rerun()

        stu_path = Path(detail["student_pdf_path"]) if detail.get("student_pdf_path") else None
        if stu_path and stu_path.exists():
            e3.download_button(
                "⬇️ 下载学生版 PDF",
                data=stu_path.read_bytes(),
                file_name=f"{detail['name']}_学生版.pdf",
                mime="application/pdf",
                key=f"{STATE}_dl_stu_{pid}",
                use_container_width=True,
            )

        ans_path = Path(detail["answer_pdf_path"]) if detail.get("answer_pdf_path") else None
        if ans_path and ans_path.exists():
            e4.download_button(
                "⬇️ 下载答案解析版 PDF",
                data=ans_path.read_bytes(),
                file_name=f"{detail['name']}_答案解析.pdf",
                mime="application/pdf",
                key=f"{STATE}_dl_ans_{pid}",
                use_container_width=True,
            )


def _items_list(detail: dict) -> None:
    pid = detail["paper_id"]
    items = detail.get("items") or []
    if not items:
        st.info("本卷还没有题目。请点击右上角「去题库挑题加入」勾选题目。")
        return

    tc1, tc2, tc3, tc4 = st.columns([3.5, 2.0, 2.0, 1.5])
    tc1.markdown(f"##### 已选题目列表（共 {len(items)} 题）")
    tc2.checkbox("显示题图预览", key=f"{STATE}_show_imgs")
    if tc3.button("↕️ 按题型重排顺序", key=f"{STATE}_sort_type_{pid}", use_container_width=True):
        flash(paper_service.sort_items_by_type(pid))
        st.rerun()
    if tc4.button("🔄 同步题库最新答案", key=f"{STATE}_sync_{pid}", use_container_width=True):
        flash(paper_service.refresh_snapshot(pid))
        st.rerun()

    qtypes = dict_question_types()
    type_codes = [t["type_code"] for t in qtypes]
    type_names = {t["type_code"]: t["name"] for t in qtypes}
    show_imgs = bool(st.session_state.get(f"{STATE}_show_imgs"))

    from app.utils.source_label import summarize_source_name

    for idx, item in enumerate(items, start=1):
        item_id = item["item_id"]
        q = item.get("question") or {}
        ans = item.get("answer") or {}
        has_ans = bool((ans.get("answer_text") or "").strip()) or bool(ans.get("assets"))
        src_name = q.get("source_name") or ""
        src_short = (q.get("source_short_name") or "").strip() or summarize_source_name(src_name)
        src_qno = q.get("source_question_no")
        origin = f"{src_name}第{src_qno}题" if (src_name and src_qno) else (src_name or item["question_id"])
        cur_tcode = q.get("question_type") or UNSET_CODE
        if cur_tcode not in type_codes:
            cur_tcode = UNSET_CODE

        with st.container(border=True):
            c_no, c_type, c_up, c_dn, c_rm = st.columns([4.6, 2.0, 0.9, 0.9, 1.0])
            ans_pill = badge("有答案", "green") if has_ans else badge("无答案", "orange")
            short_pill = f" {badge(f'印小字：{src_short}', 'gray')}" if src_short else ""
            c_no.markdown(
                f"**第 {idx} 题** · {origin} &nbsp; {ans_pill}{short_pill}",
                unsafe_allow_html=True,
            )

            new_tcode = c_type.selectbox(
                "题型",
                options=type_codes,
                index=type_codes.index(cur_tcode),
                format_func=lambda k: type_names.get(k, UNSET_LABEL),
                label_visibility="collapsed",
                key=f"{STATE}_ittype_{item_id}",
            )
            if new_tcode != cur_tcode:
                paper_service.update_item_question_type(item_id, new_tcode)
                st.rerun()

            if c_up.button("↑", disabled=(idx == 1), key=f"{STATE}_up_{item_id}", use_container_width=True):
                paper_service.move_item(pid, item_id, -1)
                st.rerun()
            if c_dn.button("↓", disabled=(idx == len(items)), key=f"{STATE}_dn_{item_id}", use_container_width=True):
                paper_service.move_item(pid, item_id, 1)
                st.rerun()
            if c_rm.button("✕ 移除", key=f"{STATE}_rm_{item_id}", use_container_width=True):
                paper_service.remove_item(item_id)
                st.rerun()

            if show_imgs:
                for asset in item.get("assets") or []:
                    p = from_rel(asset.get("asset_path"))
                    if p and p.exists():
                        st.image(str(p), width=520)
