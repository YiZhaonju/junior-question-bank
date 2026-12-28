"""📒 错题档案页（极简双轨版）：按「学生 × 学科」严格分离两类结论：

1. 🔄 滚动累计结论（唯一主档）：永远只呈现最新 1 份，系统自动识别尚未累计的新单次考试、
   自动拼好唯一一份发给 Gemini 的提示词，粘贴保存即原地滚动升级（旧版自动折叠备查，无需手动勾选）。
2. 📝 单次考试结论（纯流水账）：每次考完存一条，清晰标出「✅ 已累计 / 🆕 待加入滚动结论」，
   随时可单条去出巩固卷、复制、编辑或删除。
"""
from __future__ import annotations

import streamlit as st

from app.config.defaults import (
    DEFAULT_STUDENT_ABILITY_LEVEL,
    STUDENT_ABILITY_LEVELS,
    UNSET_CODE,
)
from app.modules.common import (
    _html_escape,
    badge,
    dict_subjects,
    ensure_ready,
    flash,
    footer,
    page_header,
    render_flash,
)
from app.modules.targeted_practice.page import (
    _format_student_subject_summary,
    _ordered_subject_ids,
    stage_recalled_matching,
)
from app.services import student_practice_service
from app.services.ai_spec_templates import PROMPT_DIAGNOSE_MISTAKES
from app.services.result import ok
from app.utils.ids import today_text

STATE = "ma"
SHARED_STU_KEY = "tp_active_stu"


def _apply_staged_states() -> None:
    """在任何 widget 实例化前统一应用跨动作暂存值，避免 Streamlit widget key 冲突。"""
    staged = st.session_state.pop(f"{STATE}_staged", None)
    if isinstance(staged, dict):
        for k, v in staged.items():
            st.session_state[k] = v

    if st.session_state.pop(f"{STATE}_clear_single_form", False):
        st.session_state[f"{STATE}_s_title"] = ""
        st.session_state[f"{STATE}_s_weak"] = ""
        st.session_state[f"{STATE}_s_text"] = ""

    if st.session_state.pop(f"{STATE}_clear_cont_form", False):
        st.session_state[f"{STATE}_c_title"] = ""
        st.session_state[f"{STATE}_c_weak"] = ""
        st.session_state[f"{STATE}_c_text"] = ""


def _on_stu_change() -> None:
    st.session_state[SHARED_STU_KEY] = st.session_state.get(f"{STATE}_stu_pick", "")


def _jump_to_targeted_paper(note_ids: list[str]) -> None:
    """将指定结论带入「🎯 错题巩固」页自动匹配巩固题目。"""
    from app.navigation import PAGE_TARGETED, goto

    res = student_practice_service.combine_diagnosis_notes_for_matching(note_ids)
    if res.ok and res.data:
        stage_recalled_matching(res.data)
        flash(ok(res.message + "（已为您自动切换到「🎯 错题巩固」核对原题并导出 PDF）", res.data))
        goto(PAGE_TARGETED)
    else:
        flash(res)
        st.rerun()


def _render_guide_expander() -> None:
    with st.expander("📖 3 步固定用法 & 首次单次考试《错题诊断提示词》一键复制", expanded=False):
        st.markdown(
            "1. **考完试先录单次结论**：在 **「📝 单次考试结论」** 粘贴保存本次考试的 Gemini 分析（系统自动标为 `🆕 待加入滚动结论`）；\n"
            "2. **一键滚动累计**：切回 **「🔄 滚动累计结论」**，系统会自动把「当前滚动累计结论 ＋ 最新未加入的那次考试」拼成**唯一 1 份提示词**（不用手动勾选）→ 复制发给 Win10 Gemini 客户端（按「学生-学科」独立开对话）；\n"
            "3. **原地覆盖更新**：把 Gemini 返回的新滚动结论粘贴保存，即自动成为最新唯一主档（旧版自动收进底部折叠区），点 **「🎯 去出巩固卷」** 即可挑题导出 PDF。"
        )
        st.code(PROMPT_DIAGNOSE_MISTAKES, language="markdown", wrap_lines=True)


def _render_student_bar(students: list[dict], sub_names: dict[str, str]) -> tuple[str, dict | None]:
    stu_ids = [s["student_id"] for s in students]
    by_id = {s["student_id"]: s for s in students}
    cur_stu = st.session_state.get(SHARED_STU_KEY, "")
    if cur_stu not in by_id:
        cur_stu = stu_ids[0] if stu_ids else ""
        st.session_state[SHARED_STU_KEY] = cur_stu

    ability_codes = list(STUDENT_ABILITY_LEVELS.keys())
    c_sel, c_edit, c_add, c_go = st.columns([3.8, 1.15, 1.15, 1.15])
    if stu_ids:
        st.session_state[f"{STATE}_stu_pick"] = cur_stu
        picked = c_sel.selectbox(
            "① 选择学生",
            options=stu_ids,
            format_func=lambda sid: (
                f"👤 {by_id[sid]['name']}"
                + (f"（{by_id[sid]['grade_note']}）" if by_id[sid].get("grade_note") else "")
                + f" · {by_id[sid].get('ability_icon') or '📘'}{by_id[sid].get('ability_short') or '常规均衡'}"
                + f" · {_format_student_subject_summary(by_id[sid], sub_names)}"
                + f" · 已出 {int(by_id[sid].get('paper_count') or 0)} 卷"
            ),
            key=f"{STATE}_stu_pick",
            on_change=_on_stu_change,
        )
    else:
        c_sel.info("当前尚未建立学生档案，请点右侧「➕ 添加学生」，或在下方直接填姓名保存。")
        picked = ""

    stu_obj = by_id.get(picked)
    with c_edit:
        if stu_ids:
            st.write("")
        if stu_obj:
            with st.popover("✏️ 修改学生", use_container_width=True):
                ed_n = st.text_input("学生姓名", value=stu_obj["name"], key=f"{STATE}_ed_sn_{picked}")
                ed_g = st.text_input(
                    "年级 / 备注", value=stu_obj.get("grade_note") or "", key=f"{STATE}_ed_sg_{picked}"
                )
                cur_lv = stu_obj.get("ability_level") or DEFAULT_STUDENT_ABILITY_LEVEL
                if cur_lv not in ability_codes:
                    cur_lv = DEFAULT_STUDENT_ABILITY_LEVEL
                ed_lv = st.selectbox(
                    "平时水平档位（影响出题难度下限与压轴倾向）",
                    options=ability_codes,
                    index=ability_codes.index(cur_lv),
                    format_func=lambda k: STUDENT_ABILITY_LEVELS[k]["label"],
                    key=f"{STATE}_ed_slv_{picked}",
                )
                if st.button("保存修改", type="primary", key=f"{STATE}_ed_sok_{picked}", use_container_width=True):
                    flash(student_practice_service.update_student(picked, ed_n, ed_g, ability_level=ed_lv))
                    st.rerun()
        else:
            st.button("✏️ 修改学生", disabled=True, key=f"{STATE}_ed_s_dis", use_container_width=True)

    with c_add:
        if stu_ids:
            st.write("")
        with st.popover("➕ 添加学生", use_container_width=True):
            n_name = st.text_input("学生姓名（必填）", placeholder="例如：张子轩", key=f"{STATE}_new_sname")
            n_note = st.text_input("年级 / 备注（选填）", placeholder="例如：初二（3）班", key=f"{STATE}_new_snote")
            n_lv = st.selectbox(
                "平时水平档位",
                options=ability_codes,
                index=ability_codes.index(DEFAULT_STUDENT_ABILITY_LEVEL),
                format_func=lambda k: STUDENT_ABILITY_LEVELS[k]["label"],
                key=f"{STATE}_new_slv",
            )
            if st.button("保存并选中", type="primary", key=f"{STATE}_save_stu", use_container_width=True):
                res = student_practice_service.create_or_get_student(n_name, n_note, ability_level=n_lv)
                if res.ok and res.data and res.data.get("student"):
                    new_sid = res.data["student"]["student_id"]
                    st.session_state[f"{STATE}_staged"] = {
                        SHARED_STU_KEY: new_sid,
                        f"{STATE}_stu_pick": new_sid,
                    }
                flash(res)
                st.rerun()

    with c_go:
        if stu_ids:
            st.write("")
        if st.button("🎯 去错题巩固", key=f"{STATE}_go_tp_top", use_container_width=True):
            from app.navigation import PAGE_TARGETED, goto

            goto(PAGE_TARGETED)

    return picked, stu_obj


def _render_source_badges_html(meta_list: list[dict]) -> str:
    if not meta_list:
        return ""
    parts = [
        f"{(m.get('recorded_date') or '')[5:] or ''} {m.get('title') or m['note_id']}".strip()
        for m in meta_list
    ]
    return badge(f"🔗 已累计（{len(meta_list)} 次）：{' ＋ '.join(parts)}", "blue")


def _render_note_card(
    n: dict,
    *,
    picked_stu: str,
    active_subj: str,
    sub_ids: list[str],
    edit_sub_labels: dict[str, str],
    is_continuous: bool = False,
    status_badge_html: str = "",
    highlight_latest: bool = False,
) -> None:
    nid = n["note_id"]
    rdate = n.get("recorded_date") or (n.get("created_at") or "")[:10]
    with st.container(border=True):
        c_head, c_act1, c_act2, c_act3, c_act4 = st.columns([3.85, 1.35, 0.95, 0.85, 0.8])

        pills: list[str] = []
        if highlight_latest:
            pills.append(badge("📌 当前最新滚动累计结论", "green"))
        elif is_continuous:
            pills.append(badge("🕒 历史旧版", "gray"))
        if status_badge_html:
            pills.append(status_badge_html)
        pills.append(badge(f"📅 {rdate}", "blue"))
        pills.append(f"<b>{_html_escape(n.get('title') or nid)}</b>")
        if n.get("subject_id") and n.get("subject_id") != UNSET_CODE and n.get("subject_name"):
            pills.append(badge(n["subject_name"], "purple"))
        else:
            pills.append(badge("待补标学科", "gray"))
        for wp in n.get("weak_points") or []:
            pills.append(badge(wp, "orange"))
        if n.get("paper_id"):
            pname = n.get("paper_name") or n["paper_id"]
            pills.append(badge(f"📄 已出卷：{pname}", "green"))
        c_head.markdown(" ".join(pills), unsafe_allow_html=True)

        if is_continuous:
            src_html = _render_source_badges_html(n.get("source_notes_meta") or [])
            if src_html:
                c_head.markdown(src_html, unsafe_allow_html=True)

        if c_act1.button(
            "🎯 去出巩固卷",
            type="primary" if highlight_latest else "secondary",
            key=f"{STATE}_recall_{nid}",
            use_container_width=True,
            help="带该结论的薄弱点与提醒跳转到「🎯 错题巩固」立即匹配未做过的巩固题",
        ):
            _jump_to_targeted_paper([nid])

        with c_act2:
            with st.popover("📋 复制", use_container_width=True):
                st.caption("点击代码块右上角一键复制全文：")
                st.code(n.get("conclusion_text") or "", language="markdown", wrap_lines=True)

        with c_act3:
            with st.popover("✏️ 编辑", use_container_width=True):
                ed_t = st.text_input("分析主题", value=n.get("title") or "", key=f"{STATE}_ed_t_{nid}")
                ed_d = st.text_input("记录日期", value=rdate, key=f"{STATE}_ed_d_{nid}")
                cur_ns = n.get("subject_id") if n.get("subject_id") in sub_ids else UNSET_CODE
                ed_s = st.selectbox(
                    "学科（数学、物理排前）",
                    options=sub_ids,
                    index=sub_ids.index(cur_ns),
                    format_func=lambda k: edit_sub_labels.get(k, k),
                    key=f"{STATE}_ed_s_{nid}",
                )
                ed_w = st.text_input(
                    "薄弱知识点（逗号分隔）",
                    value=", ".join(n.get("weak_points") or []),
                    key=f"{STATE}_ed_w_{nid}",
                )
                ed_txt = st.text_area(
                    "结论与建议正文",
                    value=n.get("conclusion_text") or "",
                    height=150,
                    key=f"{STATE}_ed_txt_{nid}",
                )
                if st.button("保存修改", type="primary", key=f"{STATE}_ed_ok_{nid}", use_container_width=True):
                    upd_res = student_practice_service.update_diagnosis_note(
                        nid,
                        title=ed_t,
                        conclusion_text=ed_txt,
                        subject_id=ed_s,
                        weak_points=ed_w,
                        recorded_date=ed_d,
                    )
                    if upd_res.ok and ed_s and ed_s != active_subj:
                        st.session_state[f"{STATE}_staged"] = {
                            f"{STATE}_active_subj_{picked_stu}": ed_s,
                        }
                    flash(upd_res)
                    st.rerun()

        if c_act4.button("删除", key=f"{STATE}_del_{nid}", use_container_width=True):
            flash(student_practice_service.delete_diagnosis_note(nid))
            st.rerun()

        if active_subj == UNSET_CODE:
            qc1, qc2, qc3 = st.columns([1.4, 1.4, 4.2])
            if qc1.button("📐 一键归入数学", key=f"{STATE}_qmath_{nid}", use_container_width=True):
                flash(
                    student_practice_service.update_diagnosis_note(
                        nid,
                        title=n.get("title") or "",
                        conclusion_text=n.get("conclusion_text") or "",
                        subject_id="math",
                        weak_points=n.get("weak_points") or [],
                        recorded_date=rdate,
                    )
                )
                st.rerun()
            if qc2.button("⚡ 一键归入物理", key=f"{STATE}_qphys_{nid}", use_container_width=True):
                flash(
                    student_practice_service.update_diagnosis_note(
                        nid,
                        title=n.get("title") or "",
                        conclusion_text=n.get("conclusion_text") or "",
                        subject_id="physics",
                        weak_points=n.get("weak_points") or [],
                        recorded_date=rdate,
                    )
                )
                st.rerun()
            qc3.caption("提示：归入后该条记录将立即移到对应学科分舱。")

        bg = "#f0fdf4" if highlight_latest else "#f8fafc"
        border_c = "#16a34a" if highlight_latest else ("#94a3b8" if is_continuous else "#3b82f6")
        st.markdown(
            f"<div style='background:{bg};border-left:3px solid {border_c};padding:8px 12px;"
            f"border-radius:4px;white-space:pre-wrap;word-break:break-word;overflow-wrap:anywhere;"
            f"overflow-x:hidden;max-width:100%;font-size:13.5px;line-height:1.6;color:#1e293b;'>"
            f"{_html_escape(n.get('conclusion_text') or '')}</div>",
            unsafe_allow_html=True,
        )


def _render_rolling_tab(
    *,
    picked_stu: str,
    stu_obj: dict | None,
    active_subj: str,
    active_tab_icon: str,
    active_tab_name: str,
    sub_ids: list[str],
    add_sub_labels: dict[str, str],
    edit_sub_labels: dict[str, str],
    rolling_state: dict,
) -> None:
    if not picked_stu or not stu_obj:
        st.info("请先在上方添加或选择一位学生，并在「📝 单次考试结论」录入考试记录。")
        return

    latest_rolling = rolling_state["latest_rolling"]
    older_rolling = rolling_state["older_rolling"]
    pending_singles = rolling_state["pending_single_notes"]
    all_covered_ids = rolling_state["all_covered_single_ids"]
    action_mode = rolling_state["action_mode"]
    scope_title = (
        f"「{stu_obj['name']} · {active_tab_icon} {active_tab_name}」"
        if active_subj != UNSET_CODE
        else f"「{stu_obj['name']}」"
    )

    # 1. 唯一最新「滚动累计结论」主卡片
    if latest_rolling:
        _render_note_card(
            latest_rolling,
            picked_stu=picked_stu,
            active_subj=active_subj,
            sub_ids=sub_ids,
            edit_sub_labels=edit_sub_labels,
            is_continuous=True,
            highlight_latest=True,
        )
    else:
        st.info(
            f"{scope_title} 尚未建立「🔄 滚动累计结论」。"
            + (
                f"当前已有 {len(rolling_state['single_notes'])} 次单次考试结论，直接复制下方自动拼好的提示词发给 Gemini，再把结果粘回保存即可！"
                if len(rolling_state["single_notes"]) >= 2
                else "先在右侧「📝 单次考试结论」录入 2 次考试记录后，这里会自动帮你拼好合并提示词。"
            )
        )

    # 2. 一键滚动更新流水线（步骤① 自动唯一提示词 + 步骤② 粘贴覆盖更新）
    if active_subj != UNSET_CODE:
        with st.container(border=True):
            if action_mode == "empty":
                st.markdown("##### 📭 暂无单次考试记录")
                st.caption("请先切到右侧 **「📝 单次考试结论」** 录入该生第一次单次考试的分析结论。")
            else:
                st.markdown(f"##### 第 1 步：{rolling_state['auto_prompt_title']}")
                if pending_singles and action_mode in ("roll_update", "first_roll"):
                    pending_pills = " ".join(
                        badge(
                            f"🆕 {(p.get('recorded_date') or '')[5:] or ''} {p.get('title') or p['note_id']}".strip(),
                            "orange",
                        )
                        for p in pending_singles
                    )
                    st.markdown(f"本次自动纳入：{pending_pills}", unsafe_allow_html=True)
                st.caption(
                    f"{rolling_state['auto_prompt_hint']}（建议在 Win10 Gemini 客户端为「{stu_obj['name']}-{active_tab_name}」单独开对话发送）"
                )
                st.code(rolling_state["auto_prompt"], language="markdown", wrap_lines=True)

            st.divider()
            save_verb = "更新为最新「滚动累计结论」" if latest_rolling else "保存为首份「滚动累计结论」"
            st.markdown(f"##### 第 2 步：把 Gemini 返回的滚动总结粘贴进来 → {save_verb}")
            if all_covered_ids:
                st.caption(
                    f"保存后将自动把当前全部 **{len(all_covered_ids)}** 次{active_tab_name}单次考试标记为「✅ 已累计」，旧版自动收进底部折叠区（无需手动勾选来源）。"
                )

            f1, f2 = st.columns([3.2, 1.5])
            c_title = f1.text_input(
                "滚动结论标题（留空自动生成）",
                placeholder=f"例如：{stu_obj['name']}-{active_tab_name}滚动累计分析（截至{today_text()[5:]}）",
                key=f"{STATE}_c_title",
            )
            st.session_state.setdefault(f"{STATE}_c_date", today_text())
            c_date = f2.text_input("更新日期", placeholder="YYYY-MM-DD", key=f"{STATE}_c_date")
            c_weak = st.text_input(
                "核心顽固薄弱知识点（选填，逗号分隔；留空自动从正文提取）",
                placeholder="例如：一次函数含参分类, 垂直平分线作图" if active_subj == "math" else "例如：凸透镜成像, 串并联电路",
                key=f"{STATE}_c_weak",
            )
            c_text = st.text_area(
                "粘贴 Gemini 输出的最新「滚动累计结论」全文",
                height=150,
                placeholder="直接粘贴 Gemini 结合最新一次考试更新后的综合结论与建议全文…",
                key=f"{STATE}_c_text",
            )
            if st.button(
                f"💾 {save_verb}",
                type="primary",
                key=f"{STATE}_c_save_btn",
            ):
                res = student_practice_service.save_diagnosis_note(
                    student_id=picked_stu,
                    title=c_title,
                    recorded_date=c_date,
                    subject_id=active_subj,
                    default_subject_id=active_subj,
                    note_kind=student_practice_service.NOTE_KIND_CONTINUOUS,
                    source_note_ids=all_covered_ids,
                    weak_points=c_weak if c_weak.strip() else None,
                    conclusion_text=c_text,
                )
                if res.ok:
                    st.session_state[f"{STATE}_clear_cont_form"] = True
                flash(res)
                st.rerun()

    # 3. 旧版滚动结论默认折叠归档，保持主界面永远只有最新 1 份
    if older_rolling:
        with st.expander(f"🕒 查看历史旧版滚动结论（共 {len(older_rolling)} 份，已由上方最新版替代，仅作备查）", expanded=False):
            for old_n in older_rolling:
                _render_note_card(
                    old_n,
                    picked_stu=picked_stu,
                    active_subj=active_subj,
                    sub_ids=sub_ids,
                    edit_sub_labels=edit_sub_labels,
                    is_continuous=True,
                    highlight_latest=False,
                )


def _render_single_exam_tab(
    *,
    picked_stu: str,
    stu_obj: dict | None,
    active_subj: str,
    active_tab_icon: str,
    active_tab_name: str,
    sub_ids: list[str],
    add_sub_labels: dict[str, str],
    edit_sub_labels: dict[str, str],
    single_notes: list[dict],
    merged_single_ids: set[str],
) -> None:
    scope_title = (
        f"「{stu_obj['name']} · {active_tab_icon} {active_tab_name}」"
        if (stu_obj and active_subj != UNSET_CODE)
        else (f"「{stu_obj['name']}」" if stu_obj else "指定学生")
    )

    with st.container(border=True):
        st.markdown(f"##### ➕ 记录单次考试结论到 {scope_title}")
        manual_sname = (
            st.text_input(
                "学生姓名（必填，系统会自动建档）",
                placeholder="例如：张子轩",
                key=f"{STATE}_s_new_stu",
            )
            if not stu_obj
            else ""
        )
        f1, f2, f3 = st.columns([2.6, 1.5, 1.9])
        s_title = f1.text_input(
            "考试名称（留空自动提炼）",
            placeholder=f"例如：第16周{active_tab_name if active_subj != UNSET_CODE else ''}周测 / 第5章单元测",
            key=f"{STATE}_s_title",
        )
        st.session_state.setdefault(f"{STATE}_s_date", today_text())
        s_date = f2.text_input("考试日期", placeholder="YYYY-MM-DD", key=f"{STATE}_s_date")
        s_subj = f3.selectbox(
            "归属学科（数学、物理排前）",
            options=sub_ids,
            format_func=lambda k: add_sub_labels.get(k, k),
            key=f"{STATE}_s_subj",
        )
        s_weak = st.text_input(
            "薄弱知识点标签（选填，逗号分隔；留空自动从正文提取）",
            placeholder="例如：一次函数平移, 等腰三角形分类讨论" if active_subj == "math" else "例如：凸透镜成像, 平面镜作图",
            key=f"{STATE}_s_weak",
        )
        s_text = st.text_area(
            "粘贴 Gemini 对本次单份试卷的分析结论",
            height=130,
            placeholder="粘贴本次考试的 Gemini 错题分析结论全文…",
            key=f"{STATE}_s_text",
        )
        if st.button(
            f"💾 保存单次考试结论到{scope_title}",
            type="primary",
            key=f"{STATE}_s_save_btn",
        ):
            res = student_practice_service.save_diagnosis_note(
                student_id=picked_stu,
                student_name=manual_sname,
                title=s_title,
                recorded_date=s_date,
                subject_id=s_subj,
                default_subject_id=(active_subj if (picked_stu and active_subj != UNSET_CODE) else ""),
                note_kind=student_practice_service.NOTE_KIND_SINGLE,
                weak_points=s_weak if s_weak.strip() else None,
                conclusion_text=s_text,
            )
            if res.ok and res.data:
                saved_stu = res.data.get("student") or {}
                saved_sid = saved_stu.get("student_id") or picked_stu
                saved_note = res.data.get("note") or {}
                saved_subj = saved_note.get("subject_id") or (active_subj if active_subj != UNSET_CODE else UNSET_CODE)
                st.session_state[f"{STATE}_staged"] = {
                    SHARED_STU_KEY: saved_sid,
                    f"{STATE}_stu_pick": saved_sid,
                    f"{STATE}_active_subj_{saved_sid}": saved_subj,
                }
                st.session_state[f"{STATE}_clear_single_form"] = True
                res = ok(
                    res.message + "（已标为「🆕 待加入滚动结论」，切回左侧「🔄 滚动累计结论」即可一键拼入更新）",
                    res.data,
                )
            flash(res)
            st.rerun()

    if not picked_stu or not stu_obj:
        return

    if not single_notes:
        st.info(
            f"{scope_title} 暂无单次考试结论。在上方保存每次考试的分析后，即可在左侧一键加入「🔄 滚动累计结论」。"
        )
        return

    st.markdown(
        f"##### 🕒 {scope_title} 历次单次考试结论（共 {len(single_notes)} 次，按日期倒序）"
    )
    for n in single_notes:
        is_merged = n["note_id"] in merged_single_ids
        st_badge = (
            badge("✅ 已累计", "green")
            if is_merged
            else badge("🆕 待加入滚动结论", "orange")
        )
        _render_note_card(
            n,
            picked_stu=picked_stu,
            active_subj=active_subj,
            sub_ids=sub_ids,
            edit_sub_labels=edit_sub_labels,
            is_continuous=False,
            status_badge_html=(st_badge if active_subj != UNSET_CODE else ""),
        )


def render() -> None:
    ensure_ready()
    _apply_staged_states()
    page_header(
        "📒 错题档案",
        "按「学生 × 学科」极简双轨管理：单次考试结论（流水记录）＋ 滚动累计结论（唯一主档自动追更）",
    )
    render_flash()
    _render_guide_expander()

    subjects = dict_subjects()
    sub_ids = _ordered_subject_ids(subjects, include_unset_first=True)
    sub_names = {s["subject_id"]: s["name"] for s in subjects}

    students = student_practice_service.list_students()
    picked_stu, stu_obj = _render_student_bar(students, sub_names)

    # 学科分舱切换栏（数学、物理固定排最前）
    active_subj = "math"
    active_tab_name = "数学"
    active_tab_icon = student_practice_service.SUBJECT_ICONS.get("math", "📐")
    if picked_stu and stu_obj:
        tabs_info = student_practice_service.get_student_subject_tabs(
            picked_stu, include_empty_primary=True
        )
        tabs = tabs_info["tabs"]
        tab_ids = [t["subject_id"] for t in tabs]
        tab_by_id = {t["subject_id"]: t for t in tabs}
        active_subj_key = f"{STATE}_active_subj_{picked_stu}"
        if st.session_state.get(active_subj_key) not in tab_ids:
            st.session_state[active_subj_key] = tabs_info["default_subject_id"]
        active_subj = st.radio(
            f"② 选择「{stu_obj['name']}」的学科分舱（数学、物理独立追踪，互不混入同一个 Gemini 对话）",
            options=tab_ids,
            format_func=lambda sid: tab_by_id[sid]["label"],
            horizontal=True,
            key=active_subj_key,
        )
        active_tab = tab_by_id[active_subj]
        active_tab_name = active_tab["name"]
        active_tab_icon = active_tab["icon"]

    auto_subj_label = (
        f"自动识别（默认归入当前分舱：{active_tab_icon} {active_tab_name}）"
        if (picked_stu and stu_obj and active_subj != UNSET_CODE)
        else "自动识别（按正文自动判断学科）"
    )
    add_sub_labels = {
        UNSET_CODE: auto_subj_label,
        **{
            sid: f"{student_practice_service.SUBJECT_ICONS.get(sid, '📘')} {sub_names.get(sid, sid)}"
            for sid in sub_ids
            if sid != UNSET_CODE
        },
    }
    edit_sub_labels = {
        UNSET_CODE: "未设置学科",
        **{
            sid: f"{student_practice_service.SUBJECT_ICONS.get(sid, '📘')} {sub_names.get(sid, sid)}"
            for sid in sub_ids
            if sid != UNSET_CODE
        },
    }

    rolling_state = (
        student_practice_service.get_rolling_archive_state(picked_stu, subject_id=active_subj)
        if (picked_stu and stu_obj)
        else {
            "action_mode": "empty",
            "single_notes": [],
            "continuous_notes": [],
            "latest_rolling": None,
            "older_rolling": [],
            "merged_single_ids": set(),
            "pending_single_notes": [],
            "all_covered_single_ids": [],
            "auto_prompt": "",
            "auto_prompt_title": "",
            "auto_prompt_hint": "",
        }
    )

    # 顶部 1 行状态横幅：一眼看清是否已有新单考待加入滚动累计结论
    if picked_stu and stu_obj:
        if active_subj == UNSET_CODE:
            st.info(
                f"当前正在查看 **{stu_obj['name']}** 名下尚未标记学科的遗留记录。点击卡片下方 **「📐 一键归入数学 / ⚡ 一键归入物理」** 即可快速归档。"
            )
        else:
            mode = rolling_state["action_mode"]
            pending = rolling_state["pending_single_notes"]
            if mode == "roll_update":
                names = "、".join(
                    f"《{p.get('title') or p['note_id']}》" for p in pending
                )
                st.warning(
                    f"🔔 「**{stu_obj['name']} · {active_tab_icon} {active_tab_name}**」有 **{len(pending)}** 次新考试（{names}）尚未加入「滚动累计结论」—— 在下方「🔄 滚动累计结论」一键复制提示词发给 Gemini 后粘贴更新即可。"
                )
            elif mode == "first_roll":
                st.info(
                    f"✨ 「**{stu_obj['name']} · {active_tab_icon} {active_tab_name}**」已有 **{len(pending)}** 次单次考试结论，可在下方「🔄 滚动累计结论」一键合并生成首份滚动累计主档。"
                )
            elif mode == "ready_for_next_exam":
                st.success(
                    f"✅ 「**{stu_obj['name']} · {active_tab_icon} {active_tab_name}**」全部 **{len(rolling_state['single_notes'])}** 次单次考试均已同步到最新「滚动累计结论」。"
                )

    pending_cnt = len(rolling_state["pending_single_notes"])
    rolling_badge = (
        f" · 待加入 {pending_cnt} 次"
        if rolling_state["action_mode"] == "roll_update"
        else (" · 已有主档" if rolling_state["latest_rolling"] else " · 待建立")
    )
    t_rolling, t_single = st.tabs([
        f"🔄 滚动累计结论（{rolling_badge.lstrip(' · ')}）",
        f"📝 单次考试结论（{len(rolling_state['single_notes'])} 次）",
    ])
    with t_rolling:
        _render_rolling_tab(
            picked_stu=picked_stu,
            stu_obj=stu_obj,
            active_subj=active_subj,
            active_tab_icon=active_tab_icon,
            active_tab_name=active_tab_name,
            sub_ids=sub_ids,
            add_sub_labels=add_sub_labels,
            edit_sub_labels=edit_sub_labels,
            rolling_state=rolling_state,
        )
    with t_single:
        _render_single_exam_tab(
            picked_stu=picked_stu,
            stu_obj=stu_obj,
            active_subj=active_subj,
            active_tab_icon=active_tab_icon,
            active_tab_name=active_tab_name,
            sub_ids=sub_ids,
            add_sub_labels=add_sub_labels,
            edit_sub_labels=edit_sub_labels,
            single_notes=rolling_state["single_notes"],
            merged_single_ids=rolling_state["merged_single_ids"],
        )
    footer()
