"""框选校对页：100% 全宽双栏 PDF 画布，纯鼠标+键盘调整题框与序号，一键确认入库。"""
from __future__ import annotations

from uuid import uuid4

import streamlit as st

from app.components import workbench_canvas
from app.config.defaults import IMPORT_MODES
from app.modules.common import badge, ensure_ready, flash, render_flash, show_result
from app.repositories import page_repo, source_repo
from app.services import import_service, workbench_service

STATE = "editor"


def _init_state() -> None:
    st.session_state.setdefault("editor_source_id", "")
    st.session_state.setdefault("editor_handled_seq", {})


def render() -> None:
    ensure_ready()
    _init_state()
    render_flash()

    sources = import_service.list_sources_with_stats(limit=200, pdf_only=True)
    if not sources:
        from app.navigation import PAGE_IMPORT, goto

        st.markdown("#### ✂️ 框选校对")
        st.info("当前还没有导入任何 PDF 试卷。请先导入一份 PDF 试卷。")
        if st.button("📥 前往试卷导入", type="primary", key="ed_goto_import"):
            goto(PAGE_IMPORT)
        return

    src_ids = [s["source_id"] for s in sources]
    by_id = {s["source_id"]: s for s in sources}

    # 处理跨页跳转强制指定试卷（默认优先选中尚未入库或有未完成草稿的试卷）
    target_sid = st.session_state.get("editor_source_id") or ""
    if st.session_state.pop("editor_force_source_pick", False) and target_sid in by_id:
        st.session_state["ed_src_select"] = target_sid
    elif st.session_state.get("ed_src_select") not in by_id:
        pending_sids = [
            s["source_id"]
            for s in sources
            if int(s.get("question_count") or 0) == 0 or bool(s.get("has_draft"))
        ]
        default_sid = (
            target_sid
            if target_sid in by_id
            else (pending_sids[0] if pending_sids else src_ids[0])
        )
        st.session_state["ed_src_select"] = default_sid

    # 紧凑单行顶栏：选试卷 + 重新识别 / 互换角色 / 跳转题库
    c_sel, c_info, c_re, c_extra = st.columns([3.5, 3.8, 1.5, 1.4])
    with c_sel:
        picked_sid = st.selectbox(
            "当前校对试卷",
            options=src_ids,
            format_func=lambda sid: (
                f"{by_id[sid]['name']}（{by_id[sid].get('page_count_actual') or 0}页）"
            ),
            label_visibility="collapsed",
            key="ed_src_select",
        )
    st.session_state["editor_source_id"] = picked_sid
    source = source_repo.get_source(picked_sid) or by_id[picked_sid]
    q_in_bank = int(by_id[picked_sid].get("question_count") or 0)

    plan_res = workbench_service.load_or_analyze(picked_sid)
    if not plan_res.ok:
        st.error(plan_res.message)
        return
    plan = plan_res.data

    with c_info:
        mode = plan.get("mode") or source.get("import_mode") or "single_qa"
        pills = badge(IMPORT_MODES.get(mode, mode), "blue")
        if q_in_bank > 0:
            pills += " " + badge(f"题库已有本卷 {q_in_bank} 题", "green")
        if plan.get("split_reason"):
            pills += f" <span style='color:#64748b;font-size:12px;'>{plan['split_reason']}</span>"
        st.markdown(pills, unsafe_allow_html=True)

    with c_re:
        with st.popover("🔄 重新自动识别", use_container_width=True):
            st.caption("重新运行题号识别会覆盖画布上未入库的微调：")
            re_mode = st.radio(
                "识别模式",
                options=["single_qa", "single_q"]
                if not source.get("answer_source_id")
                else ["pair_qa"],
                format_func=lambda k: IMPORT_MODES.get(k, k),
                index=0
                if (plan.get("mode") != "single_q")
                else (1 if not source.get("answer_source_id") else 0),
                key=f"ed_remode_{picked_sid}",
            )
            if st.button("确认重新识别", type="primary", key=f"ed_do_re_{picked_sid}"):
                r = workbench_service.reanalyze(picked_sid, mode=re_mode)
                flash(r)
                st.rerun()

    with c_extra:
        if source.get("import_mode") == "pair_qa" and source.get("answer_source_id") and q_in_bank == 0:
            if st.button("⇄ 互换题/答卷", key=f"ed_swap_{picked_sid}", use_container_width=True):
                r = import_service.swap_pair_roles(picked_sid)
                if r.ok:
                    st.session_state["editor_source_id"] = r.data["new_source_id"]
                    st.session_state["editor_force_source_pick"] = True
                flash(r)
                st.rerun()
        elif q_in_bank > 0:
            from app.navigation import PAGE_BROWSER, goto

            if st.button(f"📚 去题库({q_in_bank})", key=f"ed_go_qb_{picked_sid}", use_container_width=True):
                st.session_state["qb_jump_source_id"] = picked_sid
                goto(PAGE_BROWSER)

    warnings = plan.get("warnings") or []
    if warnings:
        with st.expander(f"ℹ️ 自动识别提示（{len(warnings)} 条，仅供复核参考）", expanded=False):
            for w in warnings:
                st.caption(f"• {w}")

    # 若当前选中的 PDF 试卷此前已全部确认入库且无活跃草稿，明确提示已入库并避免误点重复入库
    if plan.get("already_committed"):
        from app.navigation import PAGE_BROWSER, PAGE_IMPORT, goto

        st.success(
            f"✅ 《{source['name']}》此前已完成确认入库（正式题库中已有 **{q_in_bank}** 道题），"
            "当前没有未入库的待审题目，无需再次确认入库。"
        )
        ac1, ac2, _ = st.columns([1.8, 1.8, 3.0])
        if ac1.button(
            f"📚 去题库查看这 {q_in_bank} 道题",
            type="primary",
            key=f"ed_done_qb_{picked_sid}",
            use_container_width=True,
        ):
            st.session_state["qb_jump_source_id"] = picked_sid
            goto(PAGE_BROWSER)
        if ac2.button(
            "📥 去导入新 PDF 试卷",
            key=f"ed_done_imp_{picked_sid}",
            use_container_width=True,
        ):
            goto(PAGE_IMPORT)
        return

    # 准备左右栏页面列表
    q_pages = page_repo.list_pages(picked_sid)
    ans_sid = str(source.get("answer_source_id") or "")
    if mode == "pair_qa" and ans_sid:
        a_pages = page_repo.list_pages(ans_sid)
        q_title = f"题目卷：{source['name']}（共 {len(q_pages)} 页）"
        a_title = f"答案卷：{source.get('answer_source_name') or ''}（共 {len(a_pages)} 页）"
    else:
        a_pages = q_pages
        q_title = f"题目栏：{source['name']}（共 {len(q_pages)} 页）"
        a_title = f"答案栏：{source['name']}（同卷对照）"

    token = f"{picked_sid}_{plan.get('token') or 'init'}"
    event = workbench_canvas(
        token=token,
        mode=mode,
        q_title=q_title,
        a_title=a_title,
        q_pages=q_pages,
        a_pages=a_pages,
        boxes=plan.get("boxes") or [],
        split_page=plan.get("split_page"),
        key=f"wb_canvas_{picked_sid}",
    )

    seq = int(event.get("seq") or 0)
    handled_map: dict = st.session_state.setdefault("editor_handled_seq", {})
    if seq > int(handled_map.get(token, 0)) and event.get("action"):
        handled_map[token] = seq
        action = event["action"]
        boxes = event.get("boxes") or []

        if action == "save_draft":
            res = workbench_service.save_draft_boxes(picked_sid, boxes)
            show_result(res)
        elif action == "commit":
            res = workbench_service.commit_plan(
                picked_sid,
                boxes,
                ignore_orphan_answers=bool(event.get("ignore_orphan")),
            )
            if res.ok:
                from app.navigation import PAGE_BROWSER, goto

                # 换新 token 防回退时旧缓存复现
                plan["token"] = uuid4().hex[:10]
                st.session_state["qb_jump_source_id"] = picked_sid
                flash(res)
                goto(PAGE_BROWSER)
            else:
                # 若入库校验被拒，先把用户当前微调框存进草稿以免丢失
                workbench_service.save_draft_boxes(picked_sid, boxes)
                st.error(res.message)
