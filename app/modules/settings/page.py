"""备份与设置页（合并原「数据备份」与「系统设置」，删除无用的年级/学期/章节/165知识点树维护）。"""
from __future__ import annotations

from pathlib import Path
import re

import streamlit as st

from app.config.defaults import DEFAULT_TYPE_ANSWER_SPACE_MM, UNSET_CODE
from app.config.settings import get_settings, save_settings
from app.models.settings import ImportSettings, PdfSettings, validation_error_text
from app.modules.common import (
    badge,
    clear_dict_cache,
    dict_question_types,
    dict_subjects,
    ensure_ready,
    flash,
    footer,
    human_size,
    page_header,
    render_flash,
    show_result,
)
from app.repositories import system_repo
from app.services import backup_service


def _slug(prefix: str, name: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]+", "", name).lower()[:12]
    if clean:
        return f"{prefix}_{clean}"
    import hashlib
    h = hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
    return f"{prefix}_{h}"


def render() -> None:
    ensure_ready()
    page_header(
        "⚙️ 备份与设置",
        "管理题库一键备份/恢复、清空重置、基础学科/题型字典与清晰度参数。",
    )
    render_flash()

    tab_bk, tab_dict, tab_cfg = st.tabs(["💾 数据备份与恢复", "📚 学科与题型字典", "⚙️ 清晰度与版面参数"])

    with tab_bk:
        _backup_tab()
    with tab_dict:
        _dict_tab()
    with tab_cfg:
        _config_tab()

    footer()


def _backup_tab() -> None:
    c1, c2 = st.columns([2, 2])
    if c1.button("💾 立即创建完整备份", type="primary", key="set_bk_now", use_container_width=True):
        res = backup_service.create_backup("manual")
        flash(res)
        st.rerun()

    if c2.button("🩺 运行数据与文件完整性自检", key="set_bk_check", use_container_width=True):
        env = backup_service.check_environment()
        if env["db_ok"] and not env["foreign_keys"] and not env["missing_files"]:
            st.success(
                f"自检全部通过！数据库完整（{human_size(env['db_size'])}），"
                f"外键 0 异常，图片文件 0 缺失，可用磁盘空间 {human_size(env['free_disk'])}。"
            )
        else:
            st.warning(
                f"数据库状态：{env['db_message']} ｜ 外键异常：{len(env['foreign_keys'])} ｜ "
                f"缺失文件：{len(env['missing_files'])}"
            )

    st.markdown("##### 历史备份列表")
    backups = backup_service.list_backups(limit=20)
    if not backups:
        st.caption("暂无备份记录。建议在整理完一批重要试卷后点击上方「立即创建完整备份」。")
    else:
        for row in backups:
            bid = row["backup_id"]
            p = Path(str(row.get("file_path") or ""))
            exists = p.exists()
            with st.container(border=True):
                bc1, bc2, bc3 = st.columns([5.5, 1.5, 1.5])
                status_pill = badge("文件在盘", "green") if exists else badge("文件已移走", "gray")
                bc1.markdown(
                    f"**{p.name}** &nbsp; {status_pill}",
                    unsafe_allow_html=True,
                )
                bc1.caption(
                    f"创建于 {row['created_at']} · 大小 {human_size(row.get('size_bytes'))}"
                )
                if exists:
                    bc2.download_button(
                        "⬇️ 下载",
                        data=p.read_bytes(),
                        file_name=p.name,
                        mime="application/zip",
                        key=f"set_bk_dl_{bid}",
                        use_container_width=True,
                    )
                    if bc3.button("⏪ 恢复此备份", key=f"set_bk_res_{bid}", use_container_width=True):
                        res = backup_service.restore_backup(p)
                        clear_dict_cache()
                        flash(res)
                        st.rerun()

    st.divider()
    with st.expander("⚠️ 危险操作：清空并重置整个题库", expanded=False):
        st.warning("此操作将清空所有已导入试卷、题目、答案、草稿、自定义标签与组卷（执行前系统会自动先创建一份完整备份包以防误删）。")
        confirm = st.checkbox("我确认要清空当前题库全部业务数据", key="set_reset_confirm")
        if st.button("🔥 确认清空重置题库", disabled=not confirm, key="set_reset_do"):
            res = backup_service.reset_question_bank(create_pre_backup=True)
            st.session_state.clear()
            clear_dict_cache()
            flash(res)
            st.rerun()


def _dict_tab() -> None:
    col_s, col_t = st.columns(2)

    with col_s:
        st.markdown("##### 学科列表")
        sc1, sc2 = st.columns([3, 1.3])
        new_sub = sc1.text_input(
            "新增学科名称",
            placeholder="例如：生物、历史…",
            label_visibility="collapsed",
            key="set_new_sub",
        )
        if sc2.button("➕ 添加学科", key="set_add_sub", use_container_width=True):
            name = new_sub.strip()
            if not name:
                st.warning("请输入学科名称")
            else:
                try:
                    system_repo.add_subject(_slug("sub", name), name)
                    clear_dict_cache()
                    st.success(f"已添加学科：{name}")
                    st.rerun()
                except Exception as exc:
                    st.error(f"添加失败（可能名称已存在）：{exc}")

        for s in dict_subjects():
            sid = s["subject_id"]
            r1, r2 = st.columns([4, 1.2])
            r1.write(f"• **{s['name']}**")
            if sid != UNSET_CODE:
                if r2.button("删除", key=f"set_del_sub_{sid}", use_container_width=True):
                    system_repo.delete_subject(sid)
                    clear_dict_cache()
                    st.rerun()

    with col_t:
        st.markdown("##### 题型列表")
        tc1, tc2 = st.columns([3, 1.3])
        new_type = tc1.text_input(
            "新增题型名称",
            placeholder="例如：阅读理解、简答题…",
            label_visibility="collapsed",
            key="set_new_type",
        )
        if tc2.button("➕ 添加题型", key="set_add_type", use_container_width=True):
            name = new_type.strip()
            if not name:
                st.warning("请输入题型名称")
            else:
                try:
                    system_repo.add_question_type(_slug("qt", name), name)
                    clear_dict_cache()
                    st.success(f"已添加题型：{name}")
                    st.rerun()
                except Exception as exc:
                    st.error(f"添加失败（可能名称已存在）：{exc}")

        for t in dict_question_types():
            tcode = t["type_code"]
            r1, r2 = st.columns([4, 1.2])
            r1.write(f"• **{t['name']}**")
            if tcode != UNSET_CODE:
                if r2.button("删除", key=f"set_del_type_{tcode}", use_container_width=True):
                    system_repo.delete_question_type(tcode)
                    clear_dict_cache()
                    st.rerun()


def _config_tab() -> None:
    cfg = get_settings()
    imp = cfg.get("import") or {}
    pdf_cfg = cfg.get("pdf") or {}

    c1, c2, c3 = st.columns(3)
    render_dpi = c1.number_input(
        "画布页面预览 DPI（老机器建议 130~150）",
        min_value=96, max_value=300,
        value=int(imp.get("render_dpi", 150) or 150),
        step=10,
        key="set_cfg_rdpi",
    )
    crop_dpi = c2.number_input(
        "题目与答案入库裁剪 DPI（建议 300）",
        min_value=150, max_value=600,
        value=int(imp.get("crop_dpi", 300) or 300),
        step=50,
        key="set_cfg_cdpi",
    )
    margin_mm = c3.number_input(
        "导出试卷页边距（mm，默认 15 紧凑版）",
        min_value=10, max_value=30,
        value=int(pdf_cfg.get("margin_mm", 15) or 15),
        step=1,
        key="set_cfg_margin",
    )

    st.divider()
    st.markdown("##### 📝 学生版 PDF 分题型作答留空设置（单位：mm）")
    st.caption(
        "不同题型自动匹配不同作答空白：数学解答题、物理计算题与综合题留足书写过程空间；"
        "物理实验题（多为填空）、作图题（直接在原图画）与选择/填空题保持紧凑，不浪费纸张。"
    )
    enable_space = st.checkbox(
        "启用分题型自动留作答空白（取消勾选则所有题型均按紧凑省纸排版）",
        value=bool(pdf_cfg.get("enable_answer_space", True)),
        key="set_cfg_en_space",
    )

    cur_space_map = dict(DEFAULT_TYPE_ANSWER_SPACE_MM)
    if isinstance(pdf_cfg.get("type_answer_space_mm"), dict):
        cur_space_map.update(pdf_cfg["type_answer_space_mm"])

    r1_specs = [
        ("answer", "解答题（数学证明/函数等）"),
        ("calculation", "计算题（物理公式推导计算）"),
        ("comprehensive", "综合题（多小问大题）"),
        ("experiment", "实验题（物理实验多为填空）"),
    ]
    r2_specs = [
        ("drawing", "作图题（原图上作图）"),
        ("choice", "选择题"),
        ("fill", "填空题"),
        ("judge", "判断题"),
    ]
    new_space_map = dict(cur_space_map)
    row1 = st.columns(4)
    for col, (tcode, label) in zip(row1, r1_specs):
        new_space_map[tcode] = int(
            col.number_input(
                label,
                min_value=0,
                max_value=150,
                value=int(cur_space_map.get(tcode, DEFAULT_TYPE_ANSWER_SPACE_MM[tcode])),
                step=5,
                disabled=(not enable_space),
                key=f"set_cfg_sp_{tcode}",
            )
        )
    row2 = st.columns(4)
    for col, (tcode, label) in zip(row2, r2_specs):
        new_space_map[tcode] = int(
            col.number_input(
                label,
                min_value=0,
                max_value=150,
                value=int(cur_space_map.get(tcode, DEFAULT_TYPE_ANSWER_SPACE_MM[tcode])),
                step=2,
                disabled=(not enable_space),
                key=f"set_cfg_sp_{tcode}",
            )
        )

    b_save, b_reset, _ = st.columns([1.6, 1.8, 3.6])
    if b_save.button("💾 保存参数设置", type="primary", key="set_cfg_save", use_container_width=True):
        try:
            imp_valid = ImportSettings(
                render_dpi=int(render_dpi),
                thumb_dpi=min(60, int(render_dpi)),
                crop_dpi=int(crop_dpi),
                max_pdf_mb=int(imp.get("max_pdf_mb", 300) or 300),
                max_image_mb=int(imp.get("max_image_mb", 40) or 40),
            )
            pdf_valid = PdfSettings(
                font_path=str(pdf_cfg.get("font_path") or ""),
                page_size="A4",
                margin_mm=int(margin_mm),
                answer_space_mm=int(new_space_map.get("choice", 4)),
                enable_answer_space=bool(enable_space),
                type_answer_space_mm=new_space_map,
                title_size=15,
                body_size=10,
            )
        except Exception as exc:
            st.error(f"参数不合法：{validation_error_text(exc)}")
        else:
            cfg["import"] = imp_valid.model_dump()
            cfg["pdf"] = pdf_valid.model_dump()
            save_settings(cfg)
            st.success("已保存清晰度与分题型作答留空设置（下次导出学生版 PDF 立即生效）")

    if b_reset.button("↺ 恢复推荐默认留空", key="set_cfg_sp_reset", use_container_width=True):
        cfg.setdefault("pdf", {})
        cfg["pdf"]["enable_answer_space"] = True
        cfg["pdf"]["type_answer_space_mm"] = dict(DEFAULT_TYPE_ANSWER_SPACE_MM)
        save_settings(cfg)
        for k in DEFAULT_TYPE_ANSWER_SPACE_MM:
            st.session_state.pop(f"set_cfg_sp_{k}", None)
        st.session_state.pop("set_cfg_en_space", None)
        st.success("已恢复推荐默认留空设置")
        st.rerun()
