"""题库管理页：按来源试卷/学科/题型/难度/自由标签筛选、按题号范围快捷勾选、批量打标、单屏编辑、加入组卷与回收站。"""
from __future__ import annotations

import re

import streamlit as st

from app.config.defaults import (
    MAX_TAG_NAME_LENGTH,
    RECYCLE_BIN_DAYS,
    TAG_COLORS,
    UNSET_CODE,
    UNSET_LABEL,
)
from app.config.paths import from_rel
from app.modules.common import (
    badge,
    dict_question_types,
    dict_subjects,
    difficulty_html,
    difficulty_label,
    ensure_ready,
    flash,
    footer,
    page_header,
    render_flash,
    show_result,
    tag_badges,
)
from app.modules.question_browser.editor import _ensure_new_tags, render_editor
from app.repositories import answer_repo, question_repo, source_repo
from app.services import answer_service, paper_service, question_service, tag_service

STATE = "qb"
PAGE_SIZE = 25


def _parse_range_spec(spec: str) -> set[int]:
    """解析类似 `1-10, 13, 15-18` 的题号范围字符串。"""
    nums: set[int] = set()
    for part in re.split(r"[,，;；\s]+", (spec or "").strip()):
        if not part:
            continue
        m = re.match(r"^(\d+)\s*[-~—–至]\s*(\d+)$", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a > b:
                a, b = b, a
            nums.update(range(a, min(b, a + 300) + 1))
        elif part.isdigit():
            nums.add(int(part))
    return nums


def _on_qb_check_toggle(qid: str) -> None:
    """单题勾选回调：同步到非 widget 集合 qb_checked_set，防止跨页或中断重跑丢失其它页勾选。"""
    cur = set(st.session_state.get(f"{STATE}_checked_set") or set())
    if st.session_state.get(f"{STATE}_sel_{qid}", False):
        cur.add(qid)
    else:
        cur.discard(qid)
    st.session_state[f"{STATE}_checked_set"] = cur


def _selected_ids() -> list[str]:
    return list(st.session_state.get(f"{STATE}_checked_set") or set())


def _clear_selection_flags() -> None:
    st.session_state[f"{STATE}_checked_set"] = set()
    prefix = f"{STATE}_sel_"
    for k in [k for k in st.session_state if k.startswith(prefix)]:
        st.session_state.pop(k, None)


def _ensure_active_paper() -> str:
    """获取当前正在选购题目的目标试卷；若系统尚无试卷则自动新建一份默认练习卷。"""
    papers = paper_service.list_all(limit=50)
    by_id = {p["paper_id"]: p for p in papers}
    cur = st.session_state.get("active_paper_id") or ""
    if cur in by_id:
        return cur
    if papers:
        st.session_state["active_paper_id"] = papers[0]["paper_id"]
        return papers[0]["paper_id"]
    res = paper_service.create(paper_service.default_name())
    pid = res.data["paper_id"]
    st.session_state["active_paper_id"] = pid
    return pid


def render() -> None:
    ensure_ready()
    st.session_state.setdefault(f"{STATE}_page", 1)
    st.session_state.setdefault(f"{STATE}_editing", "")
    st.session_state.setdefault(f"{STATE}_show_ans", False)

    st.session_state.setdefault(f"{STATE}_checked_set", set())
    # 在任何 checkbox 实例化之前处理批量清理勾选标记（遵守 DEVELOPMENT.md §9.1/9.2）
    if st.session_state.pop(f"{STATE}_clear_sel_pending", False):
        _clear_selection_flags()
    pending_check_ids = st.session_state.pop(f"{STATE}_set_sel_ids", None)
    if isinstance(pending_check_ids, list):
        _clear_selection_flags()
        st.session_state[f"{STATE}_checked_set"] = set(pending_check_ids)

    # 处理跨页跳转指定来源试卷
    jump_sid = st.session_state.pop("qb_jump_source_id", "")
    if jump_sid:
        st.session_state[f"{STATE}_src"] = jump_sid
        st.session_state[f"{STATE}_page"] = 1

    page_header(
        "📚 题库管理",
        "按来源试卷、分类或自由标签查找题目，支持按题号范围勾选批量打标签/设题型，或勾选加入组卷。",
    )
    render_flash()

    _active_paper_bar()
    filters = _filter_bar()

    total = question_repo.count_questions(**filters)
    max_page = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page_no = max(1, min(int(st.session_state.get(f"{STATE}_page") or 1), max_page))
    st.session_state[f"{STATE}_page"] = page_no

    rows = question_repo.list_questions(
        **filters, limit=PAGE_SIZE, offset=(page_no - 1) * PAGE_SIZE
    )

    if filters.get("source_id"):
        _source_tools_bar(filters["source_id"], total)

    _selection_and_batch_bar(
        rows, total, page_no, max_page, filters
    )

    if not rows:
        st.info("当前筛选条件下没有题目。可放宽上方筛选条件，或前往「试卷导入」导入新试卷。")
    else:
        _question_cards(rows)

    st.divider()
    _tag_manager_expander()
    _recycle_bin_expander()
    footer()


def _active_paper_bar() -> None:
    from app.navigation import PAGE_PAPER, goto

    papers = paper_service.list_all(limit=50)
    with st.container(border=True):
        if not papers:
            c1, c2 = st.columns([6, 2])
            c1.caption("📄 **当前组卷篮**：尚未创建试卷（勾选题目点「加入组卷」将自动新建练习卷）")
            if c2.button("➕ 新建空白试卷", key=f"{STATE}_new_paper_quick", use_container_width=True):
                r = paper_service.create(paper_service.default_name())
                if r.ok:
                    st.session_state["active_paper_id"] = r.data["paper_id"]
                flash(r)
                st.rerun()
            return

        pids = [p["paper_id"] for p in papers]
        by_id = {p["paper_id"]: p for p in papers}
        cur = st.session_state.get("active_paper_id")
        if cur not in by_id:
            cur = pids[0]
            st.session_state["active_paper_id"] = cur

        c_lbl, c_pick, c_new, c_go = st.columns([1.5, 4.5, 1.8, 2.2])
        c_lbl.markdown("📄 **当前组卷篮**")
        picked = c_pick.selectbox(
            "当前目标试卷",
            options=pids,
            index=pids.index(cur),
            format_func=lambda pid: f"{by_id[pid]['name']}（已选 {by_id[pid]['item_count']} 题）",
            label_visibility="collapsed",
            key=f"{STATE}_active_paper_sel",
        )
        st.session_state["active_paper_id"] = picked

        with c_new:
            with st.popover("➕ 新建试卷", use_container_width=True):
                new_name = st.text_input("新试卷名称", value=paper_service.default_name(), key=f"{STATE}_np_name")
                if st.button("创建并切换", type="primary", key=f"{STATE}_np_ok"):
                    r = paper_service.create(new_name)
                    if r.ok:
                        st.session_state["active_paper_id"] = r.data["paper_id"]
                    flash(r)
                    st.rerun()

        cnt = int(by_id[picked]["item_count"] or 0)
        if c_go.button(
            f"➡️ 去组卷导出（{cnt} 题）",
            type="primary" if cnt > 0 else "secondary",
            key=f"{STATE}_goto_paper",
            use_container_width=True,
        ):
            st.session_state["paper_current"] = picked
            st.session_state["paper_force_pick"] = True
            goto(PAGE_PAPER)


def _filter_bar() -> dict:
    sources = source_repo.list_sources(file_type="", include_companions=False, limit=300)
    src_opts = [""] + [s["source_id"] for s in sources]
    src_names = {"": "全部来源试卷", **{s["source_id"]: f"{s['name']}（{s.get('question_count') or 0}题）" for s in sources}}
    if st.session_state.get(f"{STATE}_src") not in src_names:
        st.session_state[f"{STATE}_src"] = ""

    subjects = dict_subjects()
    sub_opts = [""] + [s["subject_id"] for s in subjects]
    sub_names = {"": "全部学科", **{s["subject_id"]: s["name"] for s in subjects}}

    qtypes = dict_question_types()
    type_opts = [""] + [t["type_code"] for t in qtypes]
    type_names = {"": "全部题型", **{t["type_code"]: t["name"] for t in qtypes}}

    diff_opts = ["", 0, 1, 2, 3, 4, 5]
    diff_names = {
        "": "全部难度",
        0: "未设难度",
        1: difficulty_label(1),
        2: difficulty_label(2),
        3: difficulty_label(3),
        4: difficulty_label(4),
        5: difficulty_label(5),
    }

    ans_opts = ["", "yes", "no"]
    ans_names = {"": "全部答案状态", "yes": "已有答案", "no": "暂无答案"}

    r1c1, r1c2, r1c3, r1c4, r1c5 = st.columns([2.8, 1.4, 1.5, 1.5, 1.5])
    source_id = r1c1.selectbox(
        "来源试卷", src_opts, format_func=lambda k: src_names.get(k, k), key=f"{STATE}_src"
    )
    subject_id = r1c2.selectbox(
        "学科", sub_opts, format_func=lambda k: sub_names.get(k, k), key=f"{STATE}_sub"
    )
    question_type = r1c3.selectbox(
        "题型", type_opts, format_func=lambda k: type_names.get(k, k), key=f"{STATE}_type"
    )
    difficulty = r1c4.selectbox(
        "难度", diff_opts, format_func=lambda k: diff_names.get(k, str(k)), key=f"{STATE}_diff"
    )
    has_answer = r1c5.selectbox(
        "答案", ans_opts, format_func=lambda k: ans_names.get(k, k), key=f"{STATE}_ans"
    )

    all_tags = tag_service.list_tags()
    tag_map = {t["tag_id"]: f"{t['name']} ({t['question_count']})" for t in all_tags}
    r2c1, r2c2, r2c3, r2c4 = st.columns([3.5, 1.2, 2.8, 1.4])
    picked_tags = r2c1.multiselect(
        "自由标签筛选",
        options=list(tag_map.keys()),
        format_func=lambda tid: tag_map.get(tid, tid),
        placeholder="选择标签筛选…",
        key=f"{STATE}_tags",
    )
    tag_all = r2c2.checkbox("同时满足", key=f"{STATE}_tag_all", help="勾选后须同时包含所选全部标签")
    keyword = r2c3.text_input(
        "关键词",
        placeholder="搜题目标题（如：鼓楼期末数学第1题）/ 题干 / 备注…",
        key=f"{STATE}_kw",
    )
    r2c4.write("")
    r2c4.checkbox("展开显示答案", key=f"{STATE}_show_ans")

    return {
        "source_id": source_id,
        "subject_id": subject_id,
        "question_type": question_type,
        "difficulty": None if difficulty == "" else int(difficulty),
        "has_answer": has_answer,
        "tag_ids": picked_tags,
        "tag_mode": "all" if tag_all else "any",
        "keyword": keyword,
    }


def _source_tools_bar(source_id: str, total: int) -> None:
    from app.services import import_service
    from app.utils.source_label import summarize_source_name

    src = source_repo.get_source(source_id) or {}
    cur_name = str(src.get("name") or "")
    cur_short = str(src.get("short_name") or summarize_source_name(cur_name))
    c_ren, c_bulk = st.columns([1.8, 5.2])
    with c_ren.popover(f"✏️ 改卷名/简称（{cur_short}）" if cur_short else "✏️ 修改当前试卷名称", use_container_width=True):
        new_src_name = st.text_input(
            "试卷显示名称",
            value=cur_name,
            key=f"{STATE}_ren_src_{source_id}",
        )
        new_src_short = st.text_input(
            "组卷来源简称（印在每题旁的小字，如：2025鼓楼期中）",
            value=cur_short,
            key=f"{STATE}_ren_short_{source_id}",
        )
        if st.button("保存新名称", type="primary", key=f"{STATE}_ren_ok_{source_id}", use_container_width=True):
            res = import_service.rename_source(source_id, new_src_name, short_name=new_src_short)
            flash(res)
            st.rerun()

    if total > 0:
        with c_bulk.expander("🔤 按题号批量补录本卷文字答案（适用于事后补选择题/填空题纯文字答案）", expanded=False):
            st.caption("支持常见粘贴格式，例如：`1-5 BCADB  6-10 ACDBC` 或 `1. B  2. C  3. x=2`")
            c_txt, c_opt = st.columns([5, 2])
            raw = c_txt.text_area(
                "粘贴答案内容",
                height=80,
                label_visibility="collapsed",
                placeholder="例如：1-5 BCADB 6. 12 7. y=2x+1",
                key=f"{STATE}_bulk_ans_{source_id}",
            )
            overwrite = c_opt.checkbox("覆盖已有文字答案", value=True, key=f"{STATE}_bulk_ow_{source_id}")
            if c_opt.button("写入本卷答案", type="primary", key=f"{STATE}_bulk_apply_{source_id}"):
                res = answer_service.apply_fill_for_source(source_id, raw, overwrite=overwrite)
                flash(res)
                st.rerun()


def _selection_and_batch_bar(
    rows: list[dict], total: int, page_no: int, max_page: int, filters: dict
) -> None:
    has_source_filter = bool(filters.get("source_id"))
    checked = _selected_ids()
    c_stat, c_all_filter, c_all, c_none, c_range, c_prev, c_next = st.columns(
        [2.1, 1.25, 0.95, 0.95, 2.8, 0.85, 0.85]
    )
    c_stat.markdown(
        f"共 **{total}** 题（{page_no}/{max_page} 页）· 已选 **{len(checked)}** 题"
    )
    if c_all_filter.button(
        f"全选全部({total})",
        disabled=(total == 0),
        key=f"{STATE}_btn_all_filtered",
        help="跨页全选当前筛选条件下的全部题目（如整份试卷全部题目）",
        use_container_width=True,
    ):
        all_rows = question_repo.list_questions(**filters, limit=2000, offset=0)
        st.session_state[f"{STATE}_set_sel_ids"] = [r["question_id"] for r in all_rows]
        st.rerun()
    if c_all.button("选本页", disabled=(not rows), key=f"{STATE}_btn_all", use_container_width=True):
        st.session_state[f"{STATE}_set_sel_ids"] = [r["question_id"] for r in rows]
        st.rerun()
    if c_none.button("清空", disabled=(not checked), key=f"{STATE}_btn_none", use_container_width=True):
        st.session_state[f"{STATE}_clear_sel_pending"] = True
        st.rerun()

    with c_range:
        if has_source_filter and rows:
            rc1, rc2 = st.columns([2.1, 1.2])
            rng_text = rc1.text_input(
                "按题号范围勾选",
                placeholder="题号 如 1-15",
                label_visibility="collapsed",
                key=f"{STATE}_rng_inp",
            )
            if rc2.button("范围勾选", key=f"{STATE}_rng_btn", use_container_width=True):
                wanted = _parse_range_spec(rng_text)
                if not wanted:
                    st.warning("请输入有效题号范围，如 1-10 或 1,3,5")
                else:
                    all_src_rows = question_repo.list_source_questions_ordered(
                        st.session_state.get(f"{STATE}_src") or ""
                    )
                    matched_ids = [
                        r["question_id"]
                        for idx, r in enumerate(all_src_rows, start=1)
                        if int(r.get("source_question_no") or idx) in wanted
                    ]
                    st.session_state[f"{STATE}_set_sel_ids"] = matched_ids
                    st.rerun()

    if c_prev.button("◀ 上页", disabled=(page_no <= 1), key=f"{STATE}_prev", use_container_width=True):
        st.session_state[f"{STATE}_page"] = page_no - 1
        st.rerun()
    if c_next.button("下页 ▶", disabled=(page_no >= max_page), key=f"{STATE}_next", use_container_width=True):
        st.session_state[f"{STATE}_page"] = page_no + 1
        st.rerun()

    # 勾选后出现的批量操作面板
    if not checked:
        return

    with st.container(border=True):
        b1, b2, b3, b4 = st.columns([2.0, 4.3, 2.4, 1.3])

        with b1:
            if st.button(
                f"➕ 加入组卷（{len(checked)}题）",
                type="primary",
                key=f"{STATE}_batch_paper",
                use_container_width=True,
            ):
                pid = _ensure_active_paper()
                res = paper_service.add_questions(pid, checked)
                st.session_state[f"{STATE}_clear_sel_pending"] = True
                flash(res)
                st.rerun()

        with b2:
            with st.popover(
                f"🏷️ 批量设学科 / 题型 / 难度 / 加标签（已选 {len(checked)} 题）",
                use_container_width=True,
            ):
                st.caption("可一次同时设置学科、题型、难度，并打上年级/知识点等任意标签（留空项保持原样不改）：")
                subjects = dict_subjects()
                sub_opts = [""] + [s["subject_id"] for s in subjects]
                sub_names = {"": "— 不修改学科 —", **{s["subject_id"]: s["name"] for s in subjects}}

                qtypes = dict_question_types()
                t_opts = [""] + [t["type_code"] for t in qtypes]
                t_names = {"": "— 不修改题型 —", **{t["type_code"]: t["name"] for t in qtypes}}

                d_opts = ["", 0, 1, 2, 3, 4, 5]
                d_names = {
                    "": "— 不修改难度 —",
                    0: "设为：未设置",
                    **{i: difficulty_label(i) for i in range(1, 6)},
                }

                mc1, mc2, mc3 = st.columns(3)
                b_sub = mc1.selectbox("学科", sub_opts, format_func=lambda k: sub_names[k], key=f"{STATE}_b_sub")
                b_type = mc2.selectbox("题型", t_opts, format_func=lambda k: t_names[k], key=f"{STATE}_b_type")
                b_diff = mc3.selectbox("难度", d_opts, format_func=lambda k: d_names[k], key=f"{STATE}_b_diff")

                all_tags = tag_service.list_tags()
                tmap = {t["tag_id"]: t["name"] for t in all_tags}
                pick_tids = st.multiselect(
                    "选择已有标签（如年级、知识点、专题）",
                    options=list(tmap.keys()),
                    format_func=lambda tid: tmap.get(tid, tid),
                    key=f"{STATE}_b_tids",
                )
                new_tnames = st.text_input(
                    "直接输入新标签（多个用逗号分隔，不存在会自动创建）",
                    placeholder="例如：初二, 平面直角坐标系",
                    key=f"{STATE}_b_newtags",
                )

                if st.button(
                    "✅ 一键应用到所选题目",
                    type="primary",
                    key=f"{STATE}_b_apply_meta",
                    use_container_width=True,
                ):
                    payload: dict = {}
                    if b_sub:
                        payload["subject_id"] = b_sub
                    if b_type:
                        payload["question_type"] = b_type
                    if b_diff != "":
                        payload["difficulty"] = int(b_diff)

                    created = _ensure_new_tags(new_tnames)
                    final_tids = list(dict.fromkeys([*pick_tids, *created]))

                    msgs: list[str] = []
                    any_err = False
                    if payload:
                        r_meta = question_service.batch_update(checked, payload)
                        if r_meta.ok:
                            msgs.append(r_meta.message)
                        else:
                            any_err = True
                            msgs.append(r_meta.message)
                    if final_tids:
                        r_tag = tag_service.add_tags(checked, final_tids)
                        if r_tag.ok:
                            msgs.append(r_tag.message)
                        else:
                            any_err = True
                            msgs.append(r_tag.message)

                    if not payload and not final_tids:
                        st.warning("请至少选择一项要修改的属性，或选择/输入要添加的标签")
                    else:
                        if not any_err:
                            st.session_state[f"{STATE}_clear_sel_pending"] = True
                        from app.services.result import fail as _fail, ok as _ok

                        flash(_fail("；".join(msgs)) if any_err else _ok("；".join(msgs)))
                        st.rerun()

        with b3:
            with st.popover(f"➖ 批量移除标签（{len(checked)}题）", use_container_width=True):
                all_tags = tag_service.list_tags()
                tmap = {t["tag_id"]: t["name"] for t in all_tags}
                rm_tids = st.multiselect(
                    "选择要从所选题目上移除的标签",
                    options=list(tmap.keys()),
                    format_func=lambda tid: tmap.get(tid, tid),
                    key=f"{STATE}_b_rm_tids",
                )
                if st.button("确认移除所选标签", key=f"{STATE}_b_tag_rm", use_container_width=True):
                    res = tag_service.remove_tags(checked, rm_tids)
                    if res.ok:
                        st.session_state[f"{STATE}_clear_sel_pending"] = True
                    flash(res)
                    st.rerun()

        with b4:
            if st.button("🗑️ 批量删除", key=f"{STATE}_b_del", use_container_width=True):
                res = question_service.batch_delete(checked)
                st.session_state[f"{STATE}_clear_sel_pending"] = True
                flash(res)
                st.rerun()


def _question_cards(rows: list[dict]) -> None:
    qids = [r["question_id"] for r in rows]
    assets_by_q = question_repo.asset_map(qids)
    ans_state = answer_repo.answer_state_map(qids)
    tags_by_q = tag_service.tags_for_questions(qids)
    show_ans = bool(st.session_state.get(f"{STATE}_show_ans"))
    editing_qid = st.session_state.get(f"{STATE}_editing") or ""

    active_pid = st.session_state.get("active_paper_id") or ""
    in_paper_ids: set[str] = set()
    if active_pid:
        detail = paper_service.detail(active_pid)
        if detail:
            in_paper_ids = {it["question_id"] for it in detail.get("items") or []}

    for row in rows:
        qid = row["question_id"]
        src_name = (row.get("source_name") or "").strip()
        qno = row.get("source_question_no")
        if src_name and qno:
            full_title = f"{src_name}第{qno}题"
        elif src_name:
            full_title = f"{src_name} · {qid}"
        elif qno:
            full_title = f"第{qno}题"
        else:
            full_title = qid

        sub_code = row.get("subject_id") or UNSET_CODE
        type_code = row.get("question_type") or UNSET_CODE
        sub_name = row.get("subject_name") or UNSET_LABEL
        type_name = row.get("type_name") or UNSET_LABEL

        ans_info = ans_state.get(qid) or {}
        has_ans = bool((ans_info.get("answer_text") or "").strip()) or int(ans_info.get("asset_count") or 0) > 0
        in_paper = qid in in_paper_ids

        with st.container(border=True):
            c_chk, c_head, c_pbtn, c_ebtn, c_dbtn = st.columns([0.45, 6.2, 1.35, 1.0, 1.0])
            checked_set = st.session_state.get(f"{STATE}_checked_set") or set()
            st.session_state[f"{STATE}_sel_{qid}"] = qid in checked_set
            c_chk.checkbox(
                f"选 {qid}",
                label_visibility="collapsed",
                key=f"{STATE}_sel_{qid}",
                on_change=_on_qb_check_toggle,
                args=(qid,),
            )

            pills = []
            if sub_code != UNSET_CODE:
                pills.append(badge(sub_name, "blue"))
            if type_code != UNSET_CODE:
                pills.append(badge(type_name, "purple"))
            if row.get("difficulty_set"):
                pills.append(difficulty_html(row.get("difficulty"), True))
            pills.append(badge("有答案", "green") if has_ans else badge("无答案", "gray"))
            if in_paper:
                pills.append(badge("✓ 已在卷中", "green"))
            t_html = tag_badges(tags_by_q.get(qid))
            if t_html:
                pills.append(t_html)

            c_head.markdown(
                f"**{full_title}** <span style='color:#94a3b8;font-size:12px;'>({qid})</span> "
                f"&nbsp; {' '.join(pills)}",
                unsafe_allow_html=True,
            )

            if in_paper:
                c_pbtn.button("✓ 已加入", key=f"{STATE}_inp_{qid}", disabled=True, use_container_width=True)
            else:
                if c_pbtn.button("➕ 加组卷", key=f"{STATE}_addp_{qid}", use_container_width=True):
                    pid = _ensure_active_paper()
                    res = paper_service.add_questions(pid, [qid])
                    flash(res)
                    st.rerun()

            is_editing = editing_qid == qid
            if c_ebtn.button(
                "收起" if is_editing else "✏️ 编辑",
                key=f"{STATE}_edbtn_{qid}",
                use_container_width=True,
            ):
                st.session_state[f"{STATE}_editing"] = "" if is_editing else qid
                st.rerun()

            if c_dbtn.button("🗑️ 删除", key=f"{STATE}_del_{qid}", use_container_width=True):
                res = question_service.delete_question(qid)
                st.session_state.pop(f"{STATE}_sel_{qid}", None)
                flash(res)
                st.rerun()

            if is_editing:
                st.divider()
                render_editor(qid)
                continue

            # 题图与答案展示
            q_assets = assets_by_q.get(qid) or []
            if show_ans and has_ans:
                col_q, col_a = st.columns([5.5, 4.5])
                with col_q:
                    for a in q_assets:
                        p = from_rel(a.get("asset_path"))
                        if p and p.exists():
                            st.image(str(p), width=520)
                with col_a:
                    full_ans = answer_service.get(qid)
                    if (full_ans.get("answer_text") or "").strip():
                        st.markdown(f"**答案：** {full_ans['answer_text']}")
                    for aa in full_ans.get("assets") or []:
                        ap = from_rel(aa.get("asset_path"))
                        if ap and ap.exists():
                            st.image(str(ap), width=440)
            else:
                for a in q_assets:
                    p = from_rel(a.get("asset_path"))
                    if p and p.exists():
                        st.image(str(p), width=560)
            if row.get("notes"):
                st.caption(f"备注：{row['notes']}")


def _tag_manager_expander() -> None:
    tags = tag_service.list_tags()
    with st.expander(f"🏷️ 自由标签字典管理（共 {len(tags)} 个标签）", expanded=False):
        nc1, nc2, nc3 = st.columns([3, 1.5, 1.2])
        n_name = nc1.text_input(
            "新建标签名",
            max_chars=MAX_TAG_NAME_LENGTH,
            placeholder="输入标签名，如：二次函数、易错题…",
            label_visibility="collapsed",
            key=f"{STATE}_tm_newname",
        )
        color_keys = list(TAG_COLORS.keys())
        n_color = nc2.selectbox(
            "颜色",
            options=color_keys,
            format_func=lambda k: TAG_COLORS[k],
            label_visibility="collapsed",
            key=f"{STATE}_tm_newcolor",
        )
        if nc3.button("➕ 新建标签", key=f"{STATE}_tm_create", use_container_width=True):
            res = tag_service.create_tag(n_name, n_color)
            flash(res)
            st.rerun()

        for t in tags:
            tid = t["tag_id"]
            c1, c2, c3, c4 = st.columns([2.2, 2.5, 1.5, 1.0])
            c1.markdown(
                f"{badge(t['name'], t['color'])} &nbsp; <span style='color:#64748b;font-size:12px;'>({t['question_count']} 题)</span>",
                unsafe_allow_html=True,
            )
            rename_val = c2.text_input(
                "改名", value=t["name"], label_visibility="collapsed", key=f"{STATE}_tm_rn_{tid}"
            )
            recolor_val = c3.selectbox(
                "改色",
                options=color_keys,
                index=color_keys.index(t["color"]) if t["color"] in color_keys else 0,
                format_func=lambda k: TAG_COLORS[k],
                label_visibility="collapsed",
                key=f"{STATE}_tm_rc_{tid}",
            )
            b_save, b_del = c4.columns(2)
            if b_save.button("存", key=f"{STATE}_tm_sv_{tid}"):
                show_result(tag_service.update_tag(tid, rename_val, recolor_val))
                st.rerun()
            if b_del.button("删", key=f"{STATE}_tm_dl_{tid}"):
                res = tag_service.delete_tag(tid)
                flash(res)
                st.rerun()


def _recycle_bin_expander() -> None:
    deleted = question_service.list_recycle_bin()
    with st.expander(f"🗑️ 回收站（{len(deleted)} 道题，删除后保留 {RECYCLE_BIN_DAYS} 天）", expanded=False):
        if not deleted:
            st.caption("回收站是空的。")
            return
        if st.button("🔥 立即清空回收站", key=f"{STATE}_rb_clear"):
            res = question_service.clear_recycle_bin()
            flash(res)
            st.rerun()
        for r in deleted:
            qid = r["question_id"]
            c1, c2, c3 = st.columns([6, 1.3, 1.3])
            qno_txt = f"第 {r['source_question_no']} 题" if r.get("source_question_no") else qid
            c1.caption(
                f"《{r.get('source_name') or '未知'}》 · {qno_txt} ({qid}) · "
                f"删除于 {r['deleted_at']} · 剩余 {r['days_left']} 天"
            )
            if c2.button("还原", key=f"{STATE}_rb_res_{qid}", use_container_width=True):
                flash(question_service.restore_question(qid))
                st.rerun()
            if c3.button("彻底删除", key=f"{STATE}_rb_prg_{qid}", use_container_width=True):
                flash(question_service.purge_question(qid))
                st.rerun()
