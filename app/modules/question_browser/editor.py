"""单题一屏编辑卡片：题图预览 + 答案图文编辑 + 学科/题型/难度/自由标签/备注修改。

已移除冗余的多解法、答案历史字符级对比、预设知识点树与单题查重标签页。
"""
from __future__ import annotations

import streamlit as st

from app.config.defaults import TAG_COLORS, UNSET_CODE
from app.config.paths import from_rel
from app.modules.common import (
    dict_question_types,
    dict_subjects,
    difficulty_label,
    flash,
    show_result,
)
from app.services import answer_service, question_service, tag_service


def _ensure_new_tags(raw_names: str) -> list[str]:
    """支持输入逗号/空格分隔的新标签名，不存在则自动创建并返回 tag_id 列表。"""
    parts = [
        p.strip()
        for p in (raw_names or "").replace("，", ",").replace("；", ",").split(",")
        if p.strip()
    ]
    if not parts:
        return []
    existing_by_name = {t["name"].lower(): t["tag_id"] for t in tag_service.list_tags()}
    palette = list(TAG_COLORS.keys())
    created_ids: list[str] = []
    for idx, name in enumerate(parts):
        found = existing_by_name.get(name.lower())
        if found:
            created_ids.append(found)
            continue
        color = palette[idx % len(palette)]
        res = tag_service.create_tag(name, color=color)
        if res.ok and res.data:
            tid = res.data["tag_id"]
            existing_by_name[name.lower()] = tid
            created_ids.append(tid)
    return created_ids


def render_editor(question_id: str) -> None:
    detail = question_service.get_detail(question_id)
    if not detail:
        st.warning("该题目不存在或已被删除")
        return

    answer = answer_service.get(question_id)
    col_media, col_meta = st.columns([5.8, 4.2])

    with col_media:
        st.markdown("**题目图片**")
        q_assets = detail.get("assets") or []
        for idx, asset in enumerate(q_assets, start=1):
            p = from_rel(asset.get("asset_path"))
            if p and p.exists():
                st.image(str(p), width=520)
            if len(q_assets) > 1:
                if st.button(f"删除第 {idx} 张题目子图", key=f"ed_del_qa_{asset['asset_id']}"):
                    r = question_service.remove_region(asset["asset_id"])
                    flash(r)
                    st.rerun()

        st.markdown("**答案与解析**")
        a_assets = answer.get("assets") or []
        if a_assets:
            for a_idx, a_item in enumerate(a_assets, start=1):
                ap = from_rel(a_item.get("asset_path"))
                c_img, c_rm = st.columns([5, 1.3])
                if ap and ap.exists():
                    c_img.image(str(ap), width=460)
                if c_rm.button("删图", key=f"ed_del_aa_{a_item['asset_id']}"):
                    r = answer_service.remove_image(a_item["asset_id"])
                    flash(r)
                    st.rerun()

        up = st.file_uploader(
            "补充/上传答案图片（PNG / JPG）",
            type=["png", "jpg", "jpeg"],
            key=f"ed_up_ans_{question_id}",
        )
        if up is not None:
            if st.button("📎 保存上传的答案图", key=f"ed_save_up_{question_id}"):
                r = answer_service.upload_image(question_id, up.getvalue(), up.name)
                flash(r)
                st.rerun()

        ans_text = st.text_area(
            "文字答案 / 解析补充（选填）",
            value=answer.get("answer_text") or "",
            height=90,
            placeholder="例如：B  或  x = 3，解析：……",
            key=f"ed_ans_txt_{question_id}",
        )

        raw_md_val = (answer.get("raw_markdown") or "").strip()
        with st.expander("📐 LaTeX 公式 / SVG 辅助线源码编辑并重绘（300 DPI）", expanded=bool(raw_md_val)):
            src_desc = answer.get("source_description") or ""
            if src_desc:
                st.caption(f"当前答案来源：{src_desc}")
            md_input = st.text_area(
                "公式与图形源码（支持 `答案：...`、`解析：...`、`$...$` 公式与 `<svg>...</svg>` 配图）",
                value=raw_md_val,
                height=130,
                placeholder="答案：$8\\sqrt{3}$\n解析：\n如图，过点 $A$ 作 $AD \\perp BC$...",
                key=f"ed_raw_md_{question_id}",
            )
            if st.button("🔄 根据源码重绘 300 DPI 答案与配图", key=f"ed_rerender_md_{question_id}"):
                from app.services import ai_split_service

                r_md = ai_split_service.rerender_formal_question_markdown_answer(
                    question_id, md_input
                )
                flash(r_md)
                st.rerun()

    with col_meta:
        st.markdown(
            f"**分类与标签**（来源：《{detail.get('source_name') or '未知'}》）"
        )
        subjects = dict_subjects()
        sub_ids = [s["subject_id"] for s in subjects]
        sub_names = {s["subject_id"]: s["name"] for s in subjects}
        cur_sub = detail.get("subject_id") or UNSET_CODE
        if cur_sub not in sub_ids:
            cur_sub = UNSET_CODE

        qtypes = dict_question_types()
        type_codes = [t["type_code"] for t in qtypes]
        type_names = {t["type_code"]: t["name"] for t in qtypes}
        cur_type = detail.get("question_type") or UNSET_CODE
        if cur_type not in type_codes:
            cur_type = UNSET_CODE

        c1, c2 = st.columns(2)
        picked_sub = c1.selectbox(
            "学科",
            options=sub_ids,
            index=sub_ids.index(cur_sub),
            format_func=lambda k: sub_names.get(k, k),
            key=f"ed_sub_{question_id}",
        )
        picked_type = c2.selectbox(
            "题型",
            options=type_codes,
            index=type_codes.index(cur_type),
            format_func=lambda k: type_names.get(k, k),
            key=f"ed_type_{question_id}",
        )

        diff_opts = [0, 1, 2, 3, 4, 5]
        cur_diff = int(detail.get("difficulty") or 3) if detail.get("difficulty_set") else 0
        c3, c4 = st.columns(2)
        picked_diff = c3.selectbox(
            "难度",
            options=diff_opts,
            index=diff_opts.index(cur_diff if cur_diff in diff_opts else 0),
            format_func=difficulty_label,
            key=f"ed_diff_{question_id}",
        )
        picked_qno = c4.number_input(
            "原卷题号",
            min_value=0,
            max_value=500,
            value=int(detail.get("source_question_no") or 0),
            step=1,
            key=f"ed_qno_{question_id}",
        )

        all_tags = tag_service.list_tags()
        tag_map = {t["tag_id"]: t["name"] for t in all_tags}
        cur_tids = [
            tid for tid in tag_service.tag_ids_for_question(question_id) if tid in tag_map
        ]
        picked_tids = st.multiselect(
            "已有自由标签",
            options=list(tag_map.keys()),
            default=cur_tids,
            format_func=lambda tid: tag_map.get(tid, tid),
            key=f"ed_tags_{question_id}",
        )
        new_tag_input = st.text_input(
            "快速新增标签（多个用逗号分隔，保存时自动新建并绑定）",
            placeholder="例如：八上, 一次函数, 易错",
            key=f"ed_newtags_{question_id}",
        )

        notes = st.text_input(
            "备注（选填）",
            value=detail.get("notes") or "",
            key=f"ed_notes_{question_id}",
        )

        if st.button("💾 保存本题全部修改", type="primary", key=f"ed_save_all_{question_id}", use_container_width=True):
            r_q = question_service.update_question(
                question_id,
                {
                    "subject_id": picked_sub,
                    "question_type": picked_type,
                    "difficulty": picked_diff if picked_diff > 0 else None,
                    "difficulty_set": 1 if picked_diff > 0 else 0,
                    "source_question_no": int(picked_qno) if picked_qno > 0 else None,
                    "notes": notes,
                },
            )
            if not r_q.ok:
                show_result(r_q)
                return

            r_a = answer_service.save_text(question_id, ans_text)
            if not r_a.ok:
                show_result(r_a)
                return

            extra_tids = _ensure_new_tags(new_tag_input)
            merged_tids = list(dict.fromkeys([*picked_tids, *extra_tids]))
            r_t = tag_service.set_question_tags(question_id, merged_tids)
            if not r_t.ok:
                show_result(r_t)
                return

            st.session_state["qb_editing"] = ""
            flash(r_q)
            st.rerun()
