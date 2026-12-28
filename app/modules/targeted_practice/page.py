"""🎯 错题巩固页：多学生做题防重档案 + 历次 Gemini 分析结论独立保存与连续追踪 + 针对性抽题巩固卷导出。"""
from __future__ import annotations

from pathlib import Path

import streamlit as st

from app.config.defaults import (
    DEFAULT_STUDENT_ABILITY_LEVEL,
    PAPER_MODES,
    STUDENT_ABILITY_LEVELS,
    UNSET_CODE,
)
from app.config.paths import from_rel
from app.modules.common import (
    _html_escape,
    badge,
    dict_question_types,
    dict_subjects,
    difficulty_html,
    ensure_ready,
    flash,
    footer,
    page_header,
    render_flash,
    show_result,
    tag_badges,
)
from app.repositories import paper_repo, question_repo
from app.services import ai_split_service, paper_pdf_service, student_practice_service
from app.services.ai_spec_templates import PROMPT_DIAGNOSE_MISTAKES

STATE = "tp"
GRADE_FILTER_OPTIONS = {
    0: "全部年级不限",
    7: "仅七年级（初一）",
    8: "仅八年级（初二）",
    9: "仅九年级（初三）",
}


def _apply_staged_states() -> None:
    """在任何表单 widget 实例化前统一应用跨标签页/跨页同步的暂存值，避免 Streamlit widget key 冲突报错。"""
    staged = st.session_state.pop(f"{STATE}_staged_form", None)
    if isinstance(staged, dict):
        for k, v in staged.items():
            st.session_state[k] = v


def _build_filter_staged_fields(parsed: dict, matched: dict) -> dict:
    policy = matched.get("policy") or {}
    lo_d = int(policy.get("min_difficulty") or parsed.get("min_difficulty") or 1)
    hi_d = int(policy.get("max_difficulty") or parsed.get("max_difficulty") or 5)
    lo_d, hi_d = max(1, min(lo_d, hi_d)), min(5, max(lo_d, hi_d))
    t_cnt = int(parsed.get("target_count") or max(1, len(matched.get("recommended") or [])) or 8)
    t_cnt = max(1, min(30, t_cnt))
    qtypes = [t for t in (parsed.get("question_types") or []) if t and t != UNSET_CODE]
    wp_str = ", ".join(parsed.get("weak_points") or [])
    eff_grade = int(matched.get("effective_grade") or 0)
    if eff_grade not in GRADE_FILTER_OPTIONS:
        eff_grade = 0
    return {
        f"{STATE}_flt_diff": (lo_d, hi_d),
        f"{STATE}_flt_cnt": t_cnt,
        f"{STATE}_flt_types": qtypes,
        f"{STATE}_flt_weak": wp_str,
        f"{STATE}_flt_grade": eff_grade,
        f"{STATE}_flt_prefer_harder": bool(policy.get("prefer_harder", lo_d >= 3)),
        f"{STATE}_flt_strict": bool(policy.get("strict_difficulty", True)),
    }


def _stage_recalled_matching(data: dict) -> None:
    matched = data["matched"]
    parsed = data.get("parsed") or {}
    rec_ids = [r["question_id"] for r in (matched.get("recommended") or [])]
    alt_ids = [a["question_id"] for a in (matched.get("alternates") or [])]

    staged: dict = {
        f"{STATE}_active_stu": data.get("student_id") or "",
        f"{STATE}_stu_pick_build": data.get("student_id") or "",
        f"{STATE}_parsed": parsed,
        f"{STATE}_matched": matched,
        f"{STATE}_checked_set": set(rec_ids),
        f"{STATE}_paper_title": data.get("paper_title") or "",
        f"{STATE}_intro_note": data.get("intro_note") or "",
        f"{STATE}_subj": data.get("subject_id") or UNSET_CODE,
        f"{STATE}_diag_input": data.get("combined_text") or "",
        **_build_filter_staged_fields(parsed, matched),
    }
    for qid in rec_ids:
        staged[f"{STATE}_sel_{qid}"] = True
    for qid in alt_ids:
        staged[f"{STATE}_sel_{qid}"] = False
    st.session_state[f"{STATE}_staged_form"] = staged


stage_recalled_matching = _stage_recalled_matching


def _on_tp_cand_toggle(qid: str) -> None:
    cur = set(st.session_state.get(f"{STATE}_checked_set") or set())
    if st.session_state.get(f"{STATE}_sel_{qid}", False):
        cur.add(qid)
    else:
        cur.discard(qid)
    st.session_state[f"{STATE}_checked_set"] = cur


def _set_tp_all(qids: list[str], all_qids: list[str]) -> None:
    target = set(qids)
    st.session_state[f"{STATE}_checked_set"] = target
    for qid in all_qids:
        st.session_state[f"{STATE}_sel_{qid}"] = qid in target


def _ordered_subject_ids(subjects: list[dict], *, include_unset_first: bool = True) -> list[str]:
    """将数学、物理固定排在最前，其余学科依次排后。"""
    avail = {s["subject_id"] for s in subjects}
    out: list[str] = []
    if include_unset_first and UNSET_CODE in avail:
        out.append(UNSET_CODE)
    for sid in student_practice_service.SUBJECT_PRIORITY_ORDER:
        if sid in avail and sid not in out:
            out.append(sid)
    for s in subjects:
        sid = s["subject_id"]
        if sid != UNSET_CODE and sid not in out:
            out.append(sid)
    return out


def _format_student_subject_summary(stu: dict, sub_names: dict[str, str]) -> str:
    counts = stu.get("subject_note_counts") or {}
    total = int(stu.get("note_count") or 0)
    if not total or not counts:
        return f"分析档案 {total} 条"
    parts: list[str] = []
    for sid in student_practice_service.SUBJECT_PRIORITY_ORDER:
        c = int(counts.get(sid) or 0)
        if c > 0:
            parts.append(f"{sub_names.get(sid, sid)}{c}")
    for sid, c in counts.items():
        if sid != UNSET_CODE and sid not in student_practice_service.SUBJECT_PRIORITY_ORDER and int(c or 0) > 0:
            parts.append(f"{sub_names.get(sid, sid)}{int(c)}")
    if int(counts.get(UNSET_CODE) or 0) > 0:
        parts.append(f"待补标{int(counts[UNSET_CODE])}")
    return f"档案：{' / '.join(parts)}" if parts else f"分析档案 {total} 条"


def _on_stu_select_change(widget_key: str) -> None:
    st.session_state[f"{STATE}_active_stu"] = st.session_state.get(widget_key, "")


def _render_guide_expander() -> None:
    with st.expander("📖 Win10 Gemini 客户端《错题诊断提示词》一键复制 & 组卷说明", expanded=False):
        st.markdown(
            "1. **将单份试卷错题发给 Win10 Gemini 客户端**：复制下方提示词，连同该生**单一学科**错题图片/试卷发送，生成《错题诊断报告》。\n"
            "2. **在本页一键挑题出卷**：把报告粘贴到下方，点击 **「🔍 解析诊断并智能匹配题库题目」** → 看原题截图微调勾选 → 一键导出 **《学生版 PDF》（含卷首审题提醒框）＋《答案解析版 PDF》**，并自动避开该生已做旧题。\n"
            "3. **管理单次/连续分析档案**：请前往左侧导航栏的 **「📒 错题档案」**，按「学生 × 学科」独立沉淀单次考试分析与多次合并连续分析结论，也可从那里一键带参数跳回本页出卷。"
        )
        st.code(PROMPT_DIAGNOSE_MISTAKES, language="markdown", wrap_lines=True)


def _student_selector_bar(
    students: list[dict],
    key_suffix: str,
    *,
    allow_empty: bool = True,
) -> str:
    sub_names = {s["subject_id"]: s["name"] for s in dict_subjects()}
    ability_codes = list(STUDENT_ABILITY_LEVELS.keys())
    by_id = {s["student_id"]: s for s in students}
    stu_opts = ([""] if allow_empty else []) + [s["student_id"] for s in students]
    stu_labels = {
        "": "👤 不指定学生（通用巩固卷，不记个人档案）",
        **{
            s["student_id"]: (
                f"👤 {s['name']}"
                + (f"（{s['grade_note']}）" if s.get("grade_note") else "")
                + f" · {s.get('ability_icon') or '📘'}{s.get('ability_short') or '常规均衡'}"
                + f" · {_format_student_subject_summary(s, sub_names)}"
                + f" · 已避重 {int(s.get('blocked_count') or 0)} 题 / 已出 {int(s.get('paper_count') or 0)} 卷"
            )
            for s in students
        },
    }
    cur_stu = st.session_state.get(f"{STATE}_active_stu", "")
    if not stu_opts:
        cur_stu = ""
    elif cur_stu not in stu_opts:
        cur_stu = students[0]["student_id"] if students else ""
        st.session_state[f"{STATE}_active_stu"] = cur_stu

    c_sel, c_edit, c_add = st.columns([3.8, 1.15, 1.15])
    widget_key = f"{STATE}_stu_pick_{key_suffix}"
    if stu_opts:
        st.session_state[widget_key] = cur_stu
        picked_stu = c_sel.selectbox(
            "当前学生",
            options=stu_opts,
            format_func=lambda k: stu_labels.get(k, k),
            key=widget_key,
            on_change=_on_stu_select_change,
            args=(widget_key,),
        )
    else:
        c_sel.info("当前尚未建立学生档案，请点击右侧「➕ 添加新学生」或直接在下方填写学生姓名保存。")
        picked_stu = ""

    stu_cur = by_id.get(picked_stu)
    with c_edit:
        if stu_opts:
            st.write("")
        if stu_cur:
            with st.popover("✏️ 水平档位", use_container_width=True):
                ed_n = st.text_input("学生姓名", value=stu_cur["name"], key=f"{STATE}_bar_sn_{key_suffix}_{picked_stu}")
                ed_g = st.text_input("年级 / 备注", value=stu_cur.get("grade_note") or "", key=f"{STATE}_bar_sg_{key_suffix}_{picked_stu}")
                cur_lv = stu_cur.get("ability_level") or DEFAULT_STUDENT_ABILITY_LEVEL
                if cur_lv not in ability_codes:
                    cur_lv = DEFAULT_STUDENT_ABILITY_LEVEL
                ed_lv = st.selectbox(
                    "平时水平档位",
                    options=ability_codes,
                    index=ability_codes.index(cur_lv),
                    format_func=lambda k: STUDENT_ABILITY_LEVELS[k]["label"],
                    key=f"{STATE}_bar_slv_{key_suffix}_{picked_stu}",
                )
                if st.button("保存档位", type="primary", key=f"{STATE}_bar_sok_{key_suffix}_{picked_stu}", use_container_width=True):
                    flash(student_practice_service.update_student(picked_stu, ed_n, ed_g, ability_level=ed_lv))
                    st.rerun()
        else:
            st.button("✏️ 水平档位", disabled=True, key=f"{STATE}_bar_sdis_{key_suffix}", use_container_width=True)

    with c_add:
        if stu_opts:
            st.write("")
        with st.popover("➕ 添加新学生", use_container_width=True):
            n_name = st.text_input("学生姓名（必填）", placeholder="例如：张子轩", key=f"{STATE}_new_sname_{key_suffix}")
            n_note = st.text_input("年级 / 备注（选填）", placeholder="例如：初二（3）班", key=f"{STATE}_new_snote_{key_suffix}")
            n_lv = st.selectbox(
                "平时水平档位",
                options=ability_codes,
                index=ability_codes.index(DEFAULT_STUDENT_ABILITY_LEVEL),
                format_func=lambda k: STUDENT_ABILITY_LEVELS[k]["label"],
                key=f"{STATE}_new_slv_{key_suffix}",
            )
            if st.button("保存并选中", type="primary", key=f"{STATE}_save_stu_{key_suffix}", use_container_width=True):
                res = student_practice_service.create_or_get_student(n_name, n_note, ability_level=n_lv)
                if res.ok and res.data and res.data.get("student"):
                    new_sid = res.data["student"]["student_id"]
                    st.session_state[f"{STATE}_staged_form"] = {
                        f"{STATE}_active_stu": new_sid,
                        f"{STATE}_stu_pick_build": new_sid,
                        f"{STATE}_stu_pick_archive": new_sid,
                    }
                flash(res)
                st.rerun()
    return picked_stu


def _render_diagnosis_and_build_tab(students: list[dict]) -> None:
    picked_stu = _student_selector_bar(students, "build", allow_empty=True)
    subjects = dict_subjects()
    sub_ids = _ordered_subject_ids(subjects, include_unset_first=True)
    sub_names = {s["subject_id"]: s["name"] for s in subjects}
    type_names = {t["type_code"]: t["name"] for t in dict_question_types()}

    # 若当前选中学生已有历史分析档案，在顶部提供按学科隔离的快捷调取与连续诊断提示词折叠栏
    if picked_stu:
        stu_obj_cur = next((s for s in students if s["student_id"] == picked_stu), None)
        q_tabs_info = student_practice_service.get_student_subject_tabs(
            picked_stu, include_empty_primary=False
        )
        q_tabs = q_tabs_info["tabs"]
        if q_tabs and stu_obj_cur:
            total_stu_notes = sum(t["count"] for t in q_tabs)
            q_tab_ids = [t["subject_id"] for t in q_tabs]
            q_tab_by_id = {t["subject_id"]: t for t in q_tabs}
            with st.expander(
                f"📒 「{stu_obj_cur['name']}」已有 {total_stu_notes} 条历史分析档案（按学科独立）—— 点此按单科调取旧记录或复制连续追踪提示词",
                expanded=False,
            ):
                quick_subj_key = f"{STATE}_quick_subj_{picked_stu}"
                if st.session_state.get(quick_subj_key) not in q_tab_ids:
                    st.session_state[quick_subj_key] = q_tabs_info["default_subject_id"]
                quick_subj = st.radio(
                    "选择学科（不同学科独立生成提示词，避免数学与物理混进同一个 Gemini 对话）",
                    options=q_tab_ids,
                    format_func=lambda sid: q_tab_by_id[sid]["label"],
                    horizontal=True,
                    key=quick_subj_key,
                )
                stu_notes = student_practice_service.list_diagnosis_notes(
                    picked_stu, subject_id=quick_subj, limit=30
                )
                if stu_notes:
                    q_c1, q_c2, q_c3 = st.columns([3.6, 1.4, 1.4])
                    note_lbls = {
                        n["note_id"]: (
                            f"{'📈 连续' if n.get('note_kind') == 'continuous' else '📝 单次'} · "
                            f"{n.get('recorded_date') or ''} · {n.get('title') or n['note_id']}"
                            + (f"（{'、'.join((n.get('weak_points') or [])[:3])}）" if n.get("weak_points") else "")
                        )
                        for n in stu_notes
                    }
                    pick_nid = q_c1.selectbox(
                        f"从「📒 错题档案」选择一条「{q_tab_by_id[quick_subj]['name']}」单次/连续结论直接调入匹配",
                        options=[n["note_id"] for n in stu_notes],
                        format_func=lambda k: note_lbls.get(k, k),
                        key=f"{STATE}_quick_pick_note_{picked_stu}_{quick_subj}",
                    )
                    q_c2.write("")
                    if q_c2.button(
                        "📥 调入并匹配题目",
                        key=f"{STATE}_quick_load_btn_{picked_stu}_{quick_subj}",
                        use_container_width=True,
                    ):
                        r_rec = student_practice_service.combine_diagnosis_notes_for_matching([pick_nid])
                        if r_rec.ok and r_rec.data:
                            _stage_recalled_matching(r_rec.data)
                        flash(r_rec)
                        st.rerun()
                    q_c3.write("")
                    if q_c3.button(
                        "📒 打开错题档案",
                        key=f"{STATE}_go_ma_{picked_stu}_{quick_subj}",
                        use_container_width=True,
                    ):
                        from app.navigation import PAGE_MISTAKE_ARCHIVE, goto

                        st.session_state[f"ma_active_subj_{picked_stu}"] = quick_subj
                        goto(PAGE_MISTAKE_ARCHIVE)

                    quick_bundle = student_practice_service.build_snowball_followup_prompt(
                        picked_stu, subject_id=quick_subj
                    )
                    if quick_bundle.get("followup_prompt"):
                        subj_disp = q_tab_by_id[quick_subj]["name"]
                        st.caption(
                            f"📋 点击右上角一键复制（仅汇总「{stu_obj_cur['name']} · {subj_disp}」前期档案；"
                            f"请在 Gemini 客户端为「{stu_obj_cur['name']}-{subj_disp}」单独开对话发送）："
                        )
                        st.code(quick_bundle["followup_prompt"], language="markdown", wrap_lines=True)

    diag_raw = st.text_area(
        "① 粘贴 Gemini 生成的《错题诊断报告》或阶段分析结论",
        height=155,
        placeholder="粘贴 === 错题诊断报告 === ... === 结束 === 全文，或 Gemini 分析完试卷后的结论与建议文字…",
        key=f"{STATE}_diag_input",
    )

    c_btn1, c_btn2, c_btn3 = st.columns([2.1, 1.9, 2.4])
    if c_btn1.button(
        "🔍 解析诊断并智能匹配题库题目",
        type="primary",
        use_container_width=True,
        key=f"{STATE}_btn_match",
    ):
        parsed = student_practice_service.parse_diagnosis_report(diag_raw)
        active_sid = picked_stu
        if parsed["student_name"]:
            s_res = student_practice_service.create_or_get_student(parsed["student_name"])
            if s_res.ok and s_res.data and s_res.data.get("student"):
                active_sid = s_res.data["student"]["student_id"]

        matched = student_practice_service.recommend_questions(
            student_id=active_sid,
            subject_id=parsed["subject_id"],
            weak_points=parsed["weak_points"],
            question_types=parsed["question_types"],
            min_difficulty=parsed["min_difficulty"],
            max_difficulty=parsed["max_difficulty"],
            target_count=parsed["target_count"],
            explicit_qids=parsed["explicit_qids"],
            exclude_practiced=True,
            context_text=diag_raw,
            has_explicit_difficulty=bool(parsed.get("has_explicit_difficulty")),
            strict_difficulty=True,
            respect_ability_level=True,
        )
        rec_ids = [r["question_id"] for r in matched["recommended"]]
        stu_obj = next((x for x in student_practice_service.list_students() if x["student_id"] == active_sid), None)
        stu_prefix = f"{stu_obj['name']}-" if stu_obj else ""
        staged = {
            f"{STATE}_active_stu": active_sid,
            f"{STATE}_stu_pick_build": active_sid,
            f"{STATE}_parsed": parsed,
            f"{STATE}_matched": matched,
            f"{STATE}_checked_set": set(rec_ids),
            f"{STATE}_paper_title": (
                parsed["paper_title"]
                or (f"{stu_prefix}{'、'.join(parsed['weak_points'][:2])}巩固练习" if parsed["weak_points"] else f"{stu_prefix}错题巩固练习")
            ),
            f"{STATE}_intro_note": parsed["intro_note"],
            f"{STATE}_subj": parsed["subject_id"] if parsed["subject_id"] in sub_ids else UNSET_CODE,
            **_build_filter_staged_fields(parsed, matched),
        }
        for qid in rec_ids:
            staged[f"{STATE}_sel_{qid}"] = True
        for alt in matched["alternates"]:
            staged[f"{STATE}_sel_{alt['question_id']}"] = False
        st.session_state[f"{STATE}_staged_form"] = staged
        st.rerun()

    if c_btn2.button(
        "💾 保存结论到错题档案",
        use_container_width=True,
        key=f"{STATE}_btn_save_note",
    ):
        # 若粘贴的报告中明确写了学生姓名，优先对齐到该学生，防止误存到其他学生名下
        parsed_for_save = student_practice_service.parse_diagnosis_report(diag_raw)
        target_sid = "" if parsed_for_save.get("student_name") else picked_stu
        save_res = student_practice_service.save_diagnosis_note(
            student_id=target_sid,
            student_name=parsed_for_save.get("student_name") or "",
            conclusion_text=diag_raw,
        )
        if save_res.ok and save_res.data and save_res.data.get("student"):
            saved_sid = save_res.data["student"]["student_id"]
            saved_note = save_res.data.get("note") or {}
            saved_subj = saved_note.get("subject_id") or ""
            staged_after_save = {
                f"{STATE}_active_stu": saved_sid,
                f"{STATE}_stu_pick_build": saved_sid,
            }
            if saved_subj:
                staged_after_save[f"ma_active_subj_{saved_sid}"] = saved_subj
            st.session_state[f"{STATE}_staged_form"] = staged_after_save
        flash(save_res)
        st.rerun()

    c_btn3.caption(
        "提示：出巩固卷时会自动把结论存入左侧「📒 错题档案」并避开已练旧题；如需对比多次考试并生成连续分析结论，请前往「📒 错题档案」。"
    )

    matched = st.session_state.get(f"{STATE}_matched")
    parsed = st.session_state.get(f"{STATE}_parsed") or {}
    if not matched:
        return

    rec_list = matched.get("recommended") or []
    alt_list = matched.get("alternates") or []
    all_cands = [*rec_list, *alt_list]
    skipped_cnt = int(matched.get("skipped_practiced_count") or 0)
    skipped_diff_cnt = int(matched.get("skipped_difficulty_count") or 0)
    skipped_grade_cnt = int(matched.get("skipped_grade_count") or 0)
    eff_grade_cur = int(matched.get("effective_grade") or 0)
    policy = matched.get("policy") or {}

    st.divider()
    info_badges: list[str] = []
    if policy:
        ab_icon = policy.get("ability_icon") or "📘"
        ab_short = policy.get("ability_short") or "常规均衡"
        lo_p = int(policy.get("min_difficulty") or 1)
        hi_p = int(policy.get("max_difficulty") or 5)
        lock_txt = "硬锁" if policy.get("strict_difficulty", True) else "优先"
        info_badges.append(badge(f"{ab_icon} {ab_short} · {lock_txt} D{lo_p}–D{hi_p}", "blue"))
    if eff_grade_cur in (7, 8, 9):
        g_lbl = GRADE_FILTER_OPTIONS[eff_grade_cur]
        g_extra = f"（已拦其他年级 {skipped_grade_cnt} 题）" if skipped_grade_cnt > 0 else ""
        info_badges.append(badge(f"🎓 {g_lbl}{g_extra}", "blue"))
    for wp in parsed.get("weak_points") or []:
        info_badges.append(badge(f"薄弱点：{wp}", "orange"))
    info_badges.append(badge(f"推荐入选 {len(rec_list)} 题", "green"))
    if alt_list:
        info_badges.append(badge(f"备选池 {len(alt_list)} 题", "blue"))
    if skipped_diff_cnt > 0:
        info_badges.append(badge(f"🎯 已拦截 {skipped_diff_cnt} 道不符难度的题目", "purple"))
    if skipped_cnt > 0:
        info_badges.append(badge(f"🛡️ 已自动避开该生做过的 {skipped_cnt} 道旧题", "purple"))
    st.markdown(" ".join(info_badges), unsafe_allow_html=True)

    # 即时筛选微调条：无需修改诊断报告文本，直接拉难度下限/切题型/选年级/增减薄弱词即可 1 秒重筛
    valid_qtype_codes = [t["type_code"] for t in dict_question_types() if t["type_code"] != UNSET_CODE]
    if f"{STATE}_flt_diff" not in st.session_state or f"{STATE}_flt_grade" not in st.session_state:
        for k, v in _build_filter_staged_fields(parsed, matched).items():
            st.session_state.setdefault(k, v)
    if isinstance(st.session_state.get(f"{STATE}_flt_types"), list):
        st.session_state[f"{STATE}_flt_types"] = [
            t for t in st.session_state[f"{STATE}_flt_types"] if t in valid_qtype_codes
        ]

    with st.container(border=True):
        st.caption("🎛️ **针对性筛选微调**（觉得偏简单或想调整年级/题型时，直接改下方条件点「🔄 按新条件重筛」）")
        f1, f2, f_grd, f3 = st.columns([1.6, 1.9, 1.3, 0.95])
        flt_diff = f1.slider(
            "难度区间（1基础 ～ 5压轴）",
            min_value=1,
            max_value=5,
            key=f"{STATE}_flt_diff",
        )
        flt_types = f2.multiselect(
            "题型偏好（留空不限）",
            options=valid_qtype_codes,
            format_func=lambda k: type_names.get(k, k),
            key=f"{STATE}_flt_types",
        )
        flt_grade = f_grd.selectbox(
            "年级范围",
            options=list(GRADE_FILTER_OPTIONS.keys()),
            format_func=lambda g: GRADE_FILTER_OPTIONS[g],
            key=f"{STATE}_flt_grade",
        )
        flt_cnt = f3.number_input(
            "推荐题量",
            min_value=1,
            max_value=30,
            step=1,
            key=f"{STATE}_flt_cnt",
        )
        f4, f5, f6, f7 = st.columns([2.6, 1.35, 1.35, 1.2])
        flt_weak_str = f4.text_input(
            "薄弱知识点（逗号分隔，可微调精准词）",
            key=f"{STATE}_flt_weak",
        )
        flt_prefer_harder = f5.checkbox(
            "🚀 高档/压轴优先",
            key=f"{STATE}_flt_prefer_harder",
        )
        flt_strict = f6.checkbox(
            "🔒 严格拦截超难度题",
            key=f"{STATE}_flt_strict",
        )
        f7.write("")
        if f7.button("🔄 按新条件重筛", type="primary", key=f"{STATE}_btn_rematch", use_container_width=True):
            new_wp = ai_split_service.parse_tags_list(flt_weak_str)
            cur_subj = st.session_state.get(f"{STATE}_subj", parsed.get("subject_id") or UNSET_CODE)
            re_matched = student_practice_service.recommend_questions(
                student_id=picked_stu,
                subject_id=cur_subj,
                weak_points=new_wp,
                question_types=list(flt_types),
                min_difficulty=int(flt_diff[0]),
                max_difficulty=int(flt_diff[1]),
                target_count=int(flt_cnt),
                explicit_qids=parsed.get("explicit_qids") or [],
                exclude_practiced=True,
                context_text=diag_raw,
                has_explicit_difficulty=True,
                strict_difficulty=bool(flt_strict),
                prefer_harder=bool(flt_prefer_harder),
                respect_ability_level=False,
                grade_filter=int(flt_grade),
            )
            re_rec_ids = [r["question_id"] for r in re_matched["recommended"]]
            new_parsed = dict(parsed)
            new_parsed["weak_points"] = new_wp
            new_parsed["question_types"] = list(flt_types)
            new_parsed["min_difficulty"] = int(flt_diff[0])
            new_parsed["max_difficulty"] = int(flt_diff[1])
            new_parsed["target_count"] = int(flt_cnt)
            staged_re = {
                f"{STATE}_parsed": new_parsed,
                f"{STATE}_matched": re_matched,
                f"{STATE}_checked_set": set(re_rec_ids),
            }
            for qid in re_rec_ids:
                staged_re[f"{STATE}_sel_{qid}"] = True
            for alt in re_matched["alternates"]:
                staged_re[f"{STATE}_sel_{alt['question_id']}"] = False
            st.session_state[f"{STATE}_staged_form"] = staged_re
            st.rerun()

    if not all_cands:
        st.warning("当前筛选条件下未找到匹配题目（可能被严格难度门槛或已做题避重过滤）。可尝试放宽上方难度区间、关闭「严格拦截超难度题」或精简薄弱词后点「🔄 按新条件重筛」。")
        return

    with st.container(border=True):
        m1, m2, m3 = st.columns([2.8, 1.3, 1.9])
        p_title = m1.text_input("巩固卷名称", key=f"{STATE}_paper_title")
        cur_s = st.session_state.get(f"{STATE}_subj", UNSET_CODE)
        if cur_s not in sub_ids:
            cur_s = UNSET_CODE
            st.session_state[f"{STATE}_subj"] = cur_s
        p_sub = m2.selectbox(
            "所属学科",
            options=sub_ids,
            format_func=lambda k: sub_names.get(k, k),
            key=f"{STATE}_subj",
        )
        p_mode = m3.selectbox(
            "排版模式",
            options=list(PAPER_MODES.keys()),
            format_func=lambda k: PAPER_MODES[k],
            key=f"{STATE}_pmode",
        )

        c_opt1, c_opt2 = st.columns([3.1, 2.9])
        show_intro = c_opt1.checkbox(
            "📌 在《学生练习版 PDF》卷首印出「薄弱点与审题提醒框」",
            value=True,
            key=f"{STATE}_show_intro",
        )
        auto_save_note = c_opt2.checkbox(
            "📒 同步将上方 Gemini 分析结论存入该生个人档案（防重复）",
            value=True,
            key=f"{STATE}_auto_save_note",
        )
        intro_val = st.text_area(
            "卷首「薄弱点与审题提醒」内容（直接印在学生卷标题下方，请勿包含具体题答案）",
            height=85,
            key=f"{STATE}_intro_note",
        )

        all_cand_ids = [c["question_id"] for c in all_cands]
        valid_set = set(all_cand_ids)
        checked_set = {
            q for q in (st.session_state.get(f"{STATE}_checked_set") or set()) if q in valid_set
        }
        st.session_state[f"{STATE}_checked_set"] = checked_set

        b1, b2, b3 = st.columns([1.2, 1.0, 3.2])
        b1.button(
            f"☑️ 选全部推荐 ({len(rec_list)})",
            on_click=_set_tp_all,
            args=([r["question_id"] for r in rec_list], all_cand_ids),
            key=f"{STATE}_sel_rec",
            use_container_width=True,
        )
        b2.button(
            "🧹 清空勾选",
            on_click=_set_tp_all,
            args=([], all_cand_ids),
            key=f"{STATE}_sel_none",
            use_container_width=True,
        )

        ordered_selected_qids = [qid for qid in all_cand_ids if qid in checked_set]
        if b3.button(
            f"🚀 一键生成巩固卷 PDF（已选 {len(ordered_selected_qids)} 题，含学生版＋答案解析版）",
            type="primary",
            disabled=(len(ordered_selected_qids) == 0),
            key=f"{STATE}_btn_create_paper",
            use_container_width=True,
        ):
            with st.spinner("正在创建巩固卷、排版卷首提醒框并导出双份高清 PDF…"):
                res = student_practice_service.create_targeted_paper(
                    paper_name=p_title,
                    question_ids=ordered_selected_qids,
                    student_id=picked_stu,
                    subject_id=p_sub,
                    paper_mode=p_mode,
                    intro_note=intro_val,
                    show_intro_note=show_intro,
                    diagnosis_raw=diag_raw,
                    save_to_student_notes=bool(auto_save_note),
                    generate_pdfs=True,
                )
            if res.ok and res.data:
                st.session_state[f"{STATE}_last_created_pid"] = res.data["paper_id"]
                flash(res)
                st.rerun()
            else:
                show_result(res)

    last_pid = st.session_state.get(f"{STATE}_last_created_pid") or ""
    if last_pid:
        lp = paper_repo.get_paper(last_pid)
        if lp:
            _render_paper_download_card(lp, prefix="just_built")

    asset_map = question_repo.asset_map([c["question_id"] for c in all_cands])
    st.markdown(f"##### 📋 推荐入选题目（{len(rec_list)} 题，默认已勾选）")
    for c in rec_list:
        _render_candidate_card(c, asset_map.get(c["question_id"]) or [], checked_set, type_names)

    if alt_list:
        with st.expander(f"➕ 备选替补题目池（{len(alt_list)} 题，勾选即可一并加入本卷）", expanded=False):
            for c in alt_list:
                _render_candidate_card(c, asset_map.get(c["question_id"]) or [], checked_set, type_names)


def _render_candidate_card(
    cand: dict, assets: list[dict], checked_set: set[str], type_names: dict[str, str]
) -> None:
    qid = cand["question_id"]
    with st.container(border=True):
        c_chk, c_info = st.columns([0.45, 5.55])
        st.session_state[f"{STATE}_sel_{qid}"] = qid in checked_set
        c_chk.checkbox(
            f"选{qid}",
            key=f"{STATE}_sel_{qid}",
            label_visibility="collapsed",
            on_change=_on_tp_cand_toggle,
            args=(qid,),
        )
        pills: list[str] = [f"<b>{_html_escape(cand.get('display_title') or qid)}</b>"]
        pills.append(f"<span style='color:#94a3b8;font-size:12px;'>({qid})</span>")
        for reason in cand.get("match_reasons") or []:
            pills.append(badge(reason, "orange"))
        qt = cand.get("question_type") or UNSET_CODE
        if qt != UNSET_CODE:
            pills.append(badge(type_names.get(qt, qt), "purple"))
        if cand.get("difficulty_set"):
            pills.append(difficulty_html(cand.get("difficulty"), True))
        pills.append(badge("有答案", "green") if cand.get("has_answer") else badge("无答案", "gray"))
        t_html = tag_badges(cand.get("tags"))
        if t_html:
            pills.append(t_html)
        c_info.markdown(" ".join(pills), unsafe_allow_html=True)

        for a in assets:
            p = from_rel(a.get("asset_path"))
            if p and p.exists():
                st.image(str(p), width=520)


def _render_paper_download_card(paper: dict, prefix: str = "list") -> None:
    from app.navigation import PAGE_PAPER, goto

    pid = paper["paper_id"]
    stu_name = paper.get("student_name") or ""
    stu_path = Path(paper["student_pdf_path"]) if paper.get("student_pdf_path") else None
    ans_path = Path(paper["answer_pdf_path"]) if paper.get("answer_pdf_path") else None

    with st.container(border=True):
        c_info, c_d1, c_d2, c_ed = st.columns([3.4, 1.5, 1.5, 1.4])
        tags_h = badge(f"👤 {stu_name}", "blue") if stu_name else badge("通用练习卷", "gray")
        if (paper.get("intro_note") or "").strip() and int(paper.get("show_intro_note") or 0) == 1:
            tags_h += " " + badge("📌 含卷首提醒框", "orange")
        c_info.markdown(
            f"**《{_html_escape(paper['name'])}》** &nbsp; {tags_h}",
            unsafe_allow_html=True,
        )
        c_info.caption(f"编号 {pid} · 创建于 {paper.get('created_at') or ''}")

        if stu_path and stu_path.exists():
            c_d1.download_button(
                "⬇️ 下载学生版 PDF",
                data=stu_path.read_bytes(),
                file_name=f"{paper['name']}_学生版.pdf",
                mime="application/pdf",
                key=f"{STATE}_dl_s_{prefix}_{pid}",
                use_container_width=True,
            )
        else:
            if c_d1.button("📄 生成学生版", key=f"{STATE}_gen_s_{prefix}_{pid}", use_container_width=True):
                flash(paper_pdf_service.generate(pid, "student"))
                st.rerun()

        if ans_path and ans_path.exists():
            c_d2.download_button(
                "⬇️ 下载答案解析 PDF",
                data=ans_path.read_bytes(),
                file_name=f"{paper['name']}_答案解析.pdf",
                mime="application/pdf",
                key=f"{STATE}_dl_a_{prefix}_{pid}",
                use_container_width=True,
            )
        else:
            if c_d2.button("📘 生成答案版", key=f"{STATE}_gen_a_{prefix}_{pid}", use_container_width=True):
                flash(paper_pdf_service.generate(pid, "answer"))
                st.rerun()

        if c_ed.button("✏️ 去组卷页微调", key=f"{STATE}_go_pb_{prefix}_{pid}", use_container_width=True):
            st.session_state["paper_current"] = pid
            st.session_state["paper_force_pick"] = True
            goto(PAGE_PAPER)


def _render_generated_papers_tab(students: list[dict]) -> None:
    f_opts = [""] + [s["student_id"] for s in students]
    f_names = {"": "全部巩固卷 / 练习卷", **{s["student_id"]: f"👤 仅看：{s['name']}" for s in students}}
    picked_f = st.selectbox(
        "按学生筛选已生成的巩固卷",
        options=f_opts,
        format_func=lambda k: f_names.get(k, k),
        key=f"{STATE}_filter_paper_stu",
    )
    papers = paper_repo.list_papers(limit=80, student_id=picked_f)
    if not papers:
        st.info("暂无对应巩固卷记录。您可以在左侧标签页生成，或把《错题诊断报告》发给本地 AI 助手直接为您创建。")
        return
    for p in papers:
        _render_paper_download_card(p, prefix="tab2")


def _render_student_history_tab(students: list[dict]) -> None:
    if not students:
        st.info("当前尚未添加任何学生。在前两个标签页点击「➕ 添加新学生」，或保存带学生姓名的分析结论时会自动建档。")
        return

    s_ids = [s["student_id"] for s in students]
    by_id = {s["student_id"]: s for s in students}
    cur_sid = st.session_state.get(f"{STATE}_active_stu")
    if cur_sid not in by_id:
        cur_sid = s_ids[0]

    c_pick, c_edit, c_del = st.columns([3.8, 1.4, 1.2])
    picked_sid = c_pick.selectbox(
        "选择要管理做题记录的学生",
        options=s_ids,
        index=s_ids.index(cur_sid),
        format_func=lambda sid: (
            f"👤 {by_id[sid]['name']}"
            + (f"（{by_id[sid]['grade_note']}）" if by_id[sid].get("grade_note") else "")
            + f" · 防重避开 {int(by_id[sid].get('blocked_count') or 0)} 题 / 共练过 {int(by_id[sid].get('total_practiced_count') or 0)} 题"
        ),
        key=f"{STATE}_hist_stu_pick",
    )
    stu = by_id[picked_sid]

    with c_edit:
        st.write("")
        ability_codes = list(STUDENT_ABILITY_LEVELS.keys())
        with st.popover("✏️ 修改学生信息", use_container_width=True):
            ed_n = st.text_input("姓名", value=stu["name"], key=f"{STATE}_ed_sn_{picked_sid}")
            ed_g = st.text_input("年级/备注", value=stu.get("grade_note") or "", key=f"{STATE}_ed_sg_{picked_sid}")
            cur_lv = stu.get("ability_level") or DEFAULT_STUDENT_ABILITY_LEVEL
            if cur_lv not in ability_codes:
                cur_lv = DEFAULT_STUDENT_ABILITY_LEVEL
            ed_lv = st.selectbox(
                "平时水平档位",
                options=ability_codes,
                index=ability_codes.index(cur_lv),
                format_func=lambda k: STUDENT_ABILITY_LEVELS[k]["label"],
                key=f"{STATE}_ed_slv_{picked_sid}",
            )
            if st.button("保存", type="primary", key=f"{STATE}_ed_sok_{picked_sid}", use_container_width=True):
                flash(student_practice_service.update_student(picked_sid, ed_n, ed_g, ability_level=ed_lv))
                st.rerun()

    with c_del:
        st.write("")
        if st.button("🗑️ 删除该生", key=f"{STATE}_del_stu_{picked_sid}", use_container_width=True):
            flash(student_practice_service.remove_student(picked_sid))
            st.rerun()

    history = student_practice_service.list_student_history(picked_sid, limit=300)
    if not history:
        st.caption(f"「{stu['name']}」目前还没有已出卷的做题记录。为该生生成巩固卷 PDF 后会自动记录在此。")
        return

    st.caption(
        "说明：处于 **🛡️ 自动避重中** 的题目在下次给该生组卷时会自动排除；若某道题学生做完仍错、希望下次二刷重考，点击右侧 **「🔄 允许重抽」** 即可放行。"
    )
    for h in history:
        hid = h["history_id"]
        allow_re = int(h.get("allow_repractice") or 0) == 1
        with st.container(border=True):
            c_hinfo, c_hact, c_hrm = st.columns([4.6, 1.4, 0.9])
            state_badge = (
                badge("🔄 已放行（允许二刷重抽）", "orange")
                if allow_re
                else badge("🛡️ 自动避重中", "green")
            )
            c_hinfo.markdown(
                f"**{_html_escape(h['display_title'])}** <span style='color:#94a3b8;font-size:12px;'>({h['question_id']})</span> "
                f"&nbsp; {state_badge}",
                unsafe_allow_html=True,
            )
            c_hinfo.caption(
                f"最近出卷：《{h.get('paper_name') or '未知试卷'}》 · 累计入卷 {int(h.get('practice_count') or 1)} 次 · {h.get('practiced_at') or ''}"
            )
            if allow_re:
                if c_hact.button("🛡️ 恢复避重", key=f"{STATE}_h_blk_{hid}", use_container_width=True):
                    flash(student_practice_service.set_question_repractice(hid, False))
                    st.rerun()
            else:
                if c_hact.button("🔄 允许重抽", key=f"{STATE}_h_rel_{hid}", use_container_width=True):
                    flash(student_practice_service.set_question_repractice(hid, True))
                    st.rerun()
            if c_hrm.button("移除", key=f"{STATE}_h_del_{hid}", use_container_width=True):
                flash(student_practice_service.remove_history_record(hid))
                st.rerun()


def render() -> None:
    ensure_ready()
    _apply_staged_states()
    page_header(
        "🎯 错题巩固",
        "粘贴诊断报告或从「📒 错题档案」一键调入 · 智能避重抽题 · 导出带卷首审题提醒框双份 PDF",
    )
    render_flash()
    _render_guide_expander()

    students = student_practice_service.list_students()
    t1, t2, t3 = st.tabs([
        "🎯 诊断智能组卷",
        "📂 已生成的巩固卷",
        "👤 学生做题记录（二刷放行）",
    ])
    with t1:
        _render_diagnosis_and_build_tab(students)
    with t2:
        _render_generated_papers_tab(students)
    with t3:
        _render_student_history_tab(students)
    footer()
