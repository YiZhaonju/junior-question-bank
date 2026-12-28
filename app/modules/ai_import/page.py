"""🤖 AI 拆解导入页：客户端 Gemini 离线拆解题目包 / 答案解析文件分开或同时导入、预览核对与确认入库。

核心体验与合规保障：
1. 页面内置 GEMINI.md / AGENTS.md 规则文件一键下载 + 拆题/生解两段提示词一键复制，零 API Key、零联网费用。
2. 支持「新试卷导入（题目包 + 可选答案解析）」与「给已有试卷单独导入答案解析」两种工作流。
3. 严格执行 PROJECT_RULES.md 规则 2 & 3：
   - 所有解析结果只进持久待审核区（重启不丢），默认不预勾选任何题目；
   - 左右同屏对照「300 DPI 原卷题图」与「300 DPI 公式卡片 + SVG 几何辅助线/物理配图」；
   - 鲜明区分「🤖 AI生成解析」与「📄 原卷提取答案」；
   - 支持单题在线改公式/改 SVG 实时重绘、补传截图、明确勾选后一键正式入库。
"""
from __future__ import annotations

import hashlib

import streamlit as st

from app.config.defaults import UNSET_CODE
from app.config.paths import from_rel
from app.modules.common import (
    _html_escape,
    badge,
    difficulty_html,
    difficulty_label,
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
from app.repositories import ai_batch_repo, source_repo
from app.services import ai_split_service, exam_lookup_service
from app.services.ai_spec_templates import (
    GEMINI_AGENT_MD,
    PROMPT_GENERATE_ANSWERS,
    PROMPT_SPLIT_QUESTIONS,
)
from app.utils.source_label import summarize_source_name


def _render_spec_and_prompts_guide() -> None:
    with st.expander("📖 Gemini 客户端规则文件下载 & 聊天提示词一键复制（支持多份试卷合包一次导入）", expanded=False):
        st.markdown(
            "1. **无需任何付费 API Key，支持多卷一次打包**：您可以一次把 **多份试卷 PDF / 图片** 一起发给 Gemini，"
            "让它压缩成 **一个 `批量题目包.zip` ＋ 一个 `批量答案包.zip`（或 `批量答案.md`）**，上传后题库会自动识别每道题所属的原试卷并分卷入库；\n"
            "2. 请重新下载下方最新版 **`GEMINI.md`**（或 **`AGENTS.md`**）放入您的拆卷工作区文件夹（已升级支持多卷子目录规范与「2025鼓楼期中」式组卷来源简称）；\n"
            "3. **题目按 300 DPI 原卷截图保存**，**数学/物理公式与几何辅助线/物理画图自动离线渲染为 300 DPI 高清图**。"
        )
        c_dl1, c_dl2, c_tip = st.columns([1.6, 1.6, 3.2])
        c_dl1.download_button(
            "⬇️ 下载 GEMINI.md 规则文件",
            data=GEMINI_AGENT_MD.encode("utf-8"),
            file_name="GEMINI.md",
            mime="text/markdown",
            use_container_width=True,
            key="ai_dl_gemini_md",
        )
        c_dl2.download_button(
            "⬇️ 下载 AGENTS.md 规则文件",
            data=GEMINI_AGENT_MD.encode("utf-8"),
            file_name="AGENTS.md",
            mime="text/markdown",
            use_container_width=True,
            key="ai_dl_agents_md",
        )
        c_tip.caption(
            "提示：两份规则文件内容相同，适配不同客户端自动读取的文件名约定；完整离线说明亦见项目内 docs/GEMINI_SPLIT_SPEC.md。"
        )

        tab_p1, tab_p2 = st.tabs([
            "📋 提示词一：拆解试卷题目（裁切 300 DPI 截图打包或输出坐标）",
            "📋 提示词二：生成答案解析（含 LaTeX 公式 ＋ 几何辅助线/物理 SVG 画图）",
        ])
        with tab_p1:
            st.caption("点击代码块右上角复制图标，连同试卷 PDF / 图片一起发给 Gemini：")
            st.code(PROMPT_SPLIT_QUESTIONS, language="markdown", wrap_lines=True)
        with tab_p2:
            st.caption("可紧接着拆题对话发送，也可对题库里之前已导入过的旧试卷单独发送以补齐答案解析：")
            st.code(PROMPT_GENERATE_ANSWERS, language="markdown", wrap_lines=True)


def _format_collision_warning(check: dict) -> str:
    status = check.get("status") or "new"
    matches = check.get("matches") or []
    if status == "new" or not matches:
        return ""
    m0 = matches[0]
    q_cnt = int(m0.get("question_count") or 0)
    a_cnt = int(m0.get("answered_count") or 0)
    if status == "exact_imported":
        return (
            f"⚠️ 撞库提醒：题库中已导入过同名/同文件试卷《{m0['name']}》"
            f"（{m0.get('source_id') or ''} · 已入库 {q_cnt} 题 / 含答案 {a_cnt} 题），请核对避免重复入库！"
        )
    if status == "similar_imported":
        others = "；".join(
            f"《{m['name']}》（{m.get('source_id') or ''} · {int(m.get('question_count') or 0)} 题/{int(m.get('answered_count') or 0)} 答）"
            for m in matches[:2]
        )
        return f"⚠️ 撞库提醒：题库中已有高度相似试卷（疑似同卷异名）—— {others}，请确认是否重复导入！"
    if status == "pending_review":
        loc = f"待审批次 {m0['batch_id']}" if m0.get("batch_id") else f"草稿 {m0.get('source_id') or ''}"
        return f"⚠️ 队列提醒：待审核区中已有《{m0['name']}》（{loc} · {q_cnt} 题），尚未确认入库。"
    return ""


def _render_exam_lookup_and_precheck() -> None:
    """发给 Gemini 之前的试卷查找与批量文件预查重折叠面板。"""
    from app.navigation import PAGE_BROWSER, goto

    total_src_cnt = source_repo.count_sources()
    with st.expander(
        f"🔎 查重与试卷查找：不确定以前有没有导过？点此搜关键词 或 批量拖入 PDF 预查重（当前库内共 {total_src_cnt} 份试卷）",
        expanded=False,
    ):
        col_search, col_pre = st.columns([1.05, 1.15])

        with col_search:
            st.markdown("**① 关键词智能搜卷（含已入库 ＋ 待审核队列）**")
            c_kw, c_all = st.columns([3.2, 1.3])
            kw = c_kw.text_input(
                "输入多关键词查找试卷",
                placeholder="支持空格多词与同义词，如：25-26 鼓楼 初二上 数学 / 东外 12月",
                label_visibility="collapsed",
                key="ai_lookup_kw",
            )
            show_all = c_all.checkbox("显示最近导入", value=False, key="ai_lookup_show_all")

            if kw.strip() or show_all:
                hits = exam_lookup_service.search_all_exams(kw, limit=30)
                if not hits:
                    st.success("🟢 未搜到匹配的已导入或待审核试卷（说明该试卷大概率尚未导入过）。")
                else:
                    st.caption(f"共找到 **{len(hits)}** 份匹配试卷：")
                    for h in hits:
                        rk = h.get("record_kind")
                        q_cnt = int(h.get("question_count") or 0)
                        a_cnt = int(h.get("answered_count") or 0)
                        with st.container(border=True):
                            hc1, hc2 = st.columns([4.3, 1.2])
                            pills: list[str] = []
                            if rk == "confirmed_source":
                                pills.append(badge(f"已入库 {q_cnt} 题", "green"))
                                pills.append(
                                    badge(f"含答案 {a_cnt} 题", "blue")
                                    if a_cnt > 0
                                    else badge("缺答案", "orange")
                                )
                            elif rk == "pending_ai_batch":
                                pills.append(badge(f"AI待审核 ({q_cnt} 题)", "orange"))
                            else:
                                pills.append(badge("PDF待框选草稿", "orange"))
                            if h.get("short_name"):
                                pills.append(badge(h["short_name"], "gray"))
                            if h.get("subject_name"):
                                pills.append(badge(h["subject_name"], "purple"))

                            hc1.markdown(
                                f"**{_html_escape(h.get('name') or '')}** &nbsp; {' '.join(pills)}",
                                unsafe_allow_html=True,
                            )
                            id_lbl = h.get("source_id") or h.get("batch_id") or ""
                            hc1.caption(f"编号 {id_lbl} · 导入于 {h.get('import_time') or ''}")

                            if rk == "confirmed_source" and h.get("source_id"):
                                if hc2.button(
                                    "📚 看题",
                                    key=f"ai_lk_qb_{h['source_id']}",
                                    use_container_width=True,
                                ):
                                    st.session_state["qb_jump_source_id"] = h["source_id"]
                                    goto(PAGE_BROWSER)
                            elif rk == "pending_ai_batch" and h.get("batch_id"):
                                if hc2.button(
                                    "👁️ 去审核",
                                    key=f"ai_lk_ab_{h['batch_id']}_{h.get('exam_key', '')}",
                                    use_container_width=True,
                                ):
                                    st.session_state["ai_active_batch_id"] = h["batch_id"]
                                    st.rerun()
            else:
                st.caption("提示：支持跨写法搜索，例如库里存的是「2025-2026学年…八年级（上）」，搜 `25-26 初二上` 也能直接搜出。")

        with col_pre:
            st.markdown("**② 发给 Gemini 前：批量框选文件一键预查重**")
            pre_files = st.file_uploader(
                "框选准备发给 Gemini 的多份试卷 PDF/图片（仅本地秒级比对，不入库）",
                type=["pdf", "png", "jpg", "jpeg", "zip", "md"],
                accept_multiple_files=True,
                label_visibility="collapsed",
                key="ai_precheck_files",
            )
            if pre_files:
                pre_res = exam_lookup_service.precheck_candidate_exams(
                    [{"filename": f.name, "data": f.getvalue()} for f in pre_files]
                )
                cnt_new = sum(1 for r in pre_res if r["status"] == "new")
                cnt_exact = sum(1 for r in pre_res if r["status"] == "exact_imported")
                cnt_sim = sum(1 for r in pre_res if r["status"] == "similar_imported")
                cnt_pend = sum(1 for r in pre_res if r["status"] == "pending_review")

                sum_badges = [
                    badge(f"共检测 {len(pre_res)} 份", "gray"),
                    badge(f"🟢 全新可拆 {cnt_new} 份", "green"),
                ]
                if cnt_exact:
                    sum_badges.append(badge(f"🔴 已导入过 {cnt_exact} 份", "red"))
                if cnt_sim:
                    sum_badges.append(badge(f"🟠 疑似已导 {cnt_sim} 份", "orange"))
                if cnt_pend:
                    sum_badges.append(badge(f"🟡 待审核中 {cnt_pend} 份", "blue"))
                st.markdown(" ".join(sum_badges), unsafe_allow_html=True)

                for r in pre_res:
                    st_code = r["status"]
                    fname = _html_escape(r["filename"])
                    ms = r["matches"]
                    if st_code == "new":
                        st.markdown(
                            f"🟢 **{fname}** &nbsp; " + badge("全新未导入 · 可发给 Gemini", "green"),
                            unsafe_allow_html=True,
                        )
                    elif st_code == "exact_imported":
                        m0 = ms[0]
                        st.markdown(
                            f"🔴 **{fname}** &nbsp; "
                            + badge(f"已导入过（{m0['source_id']} · {m0['question_count']}题/{m0['answered_count']}答）", "red")
                            + f"<br/><span style='color:#64748b;font-size:12.5px;'>库中对应：《{_html_escape(m0['name'])}》</span>",
                            unsafe_allow_html=True,
                        )
                    elif st_code == "similar_imported":
                        m0 = ms[0]
                        st.markdown(
                            f"🟠 **{fname}** &nbsp; "
                            + badge(f"疑似已导入（{m0['source_id']} · {m0['question_count']}题/{m0['answered_count']}答）", "orange")
                            + f"<br/><span style='color:#64748b;font-size:12.5px;'>高度相似：《{_html_escape(m0['name'])}》</span>",
                            unsafe_allow_html=True,
                        )
                    else:
                        m0 = ms[0]
                        st.markdown(
                            f"🟡 **{fname}** &nbsp; "
                            + badge("已在待审核队列，无需重拆", "blue")
                            + f"<br/><span style='color:#64748b;font-size:12.5px;'>待审记录：《{_html_escape(m0['name'])}》</span>",
                            unsafe_allow_html=True,
                        )

                new_names = [r["filename"] for r in pre_res if r["status"] == "new"]
                if new_names and len(new_names) < len(pre_res):
                    st.caption("📋 过滤掉已导入/重复卷后，建议仅将以下全新试卷发给 Gemini：")
                    st.code("\n".join(new_names), language="text", wrap_lines=True)


def _render_upload_section() -> None:
    subjects = dict_subjects()
    sub_ids = [s["subject_id"] for s in subjects]
    sub_names = {s["subject_id"]: s["name"] for s in subjects}

    tab_new, tab_attach = st.tabs([
        "📦 方式一：导入新试卷（支持单卷 或 多份试卷合包，题目包＋答案包一次导入）",
        "🔗 方式二：给题库已有试卷单独导入答案解析（支持单卷 或 多卷合并答案自动配对）",
    ])

    with tab_new:
        st.session_state.setdefault("ai_auto_a_pkg", None)
        st.session_state.setdefault("ai_last_q_sig", None)
        st.session_state.setdefault("ai_a_up_ver", 0)
        st.session_state.setdefault("ai_hint_dirs", [])

        col_q, col_a, col_opt = st.columns([2.2, 2.2, 2.0])
        with col_q:
            q_file = st.file_uploader(
                "① 上传题目包（必填，支持单卷或多卷合包 .zip / .md / .txt）",
                type=["zip", "md", "txt"],
                key="ai_up_q_pkg",
                help="浏览选中题目包后，系统会自动带出同目录下的同名答案包（若无同名答案包则右侧保持空白）。",
            )

        # 监听题目包变化：自动在同目录下匹配同名答案包；若无同名答案包则清空保持空白
        if q_file is None:
            if st.session_state.get("ai_last_q_sig") is not None:
                st.session_state["ai_last_q_sig"] = None
                st.session_state["ai_auto_a_pkg"] = None
                st.session_state["ai_a_up_ver"] = int(st.session_state.get("ai_a_up_ver") or 0) + 1
        else:
            q_raw_bytes = q_file.getvalue()
            q_sig = f"{q_file.name}:{len(q_raw_bytes)}:{hashlib.sha256(q_raw_bytes).hexdigest()[:20]}"
            if q_sig != st.session_state.get("ai_last_q_sig"):
                if st.session_state.get("ai_last_q_sig") is not None:
                    # 切换了新的题目包时，重置手动答案上传框防止残留上一份卷子的答案
                    st.session_state["ai_a_up_ver"] = int(st.session_state.get("ai_a_up_ver") or 0) + 1
                st.session_state["ai_last_q_sig"] = q_sig

                hints = list(st.session_state.get("ai_hint_dirs") or [])
                q_disk = ai_split_service.locate_uploaded_file_on_disk(
                    q_file.name, q_raw_bytes, hint_dirs=hints
                )
                if q_disk is not None:
                    q_dir_str = str(q_disk.parent)
                    st.session_state["ai_hint_dirs"] = [
                        q_dir_str,
                        *[d for d in hints if d != q_dir_str],
                    ][:6]
                    sib = ai_split_service.find_sibling_answer_file(q_disk)
                    if sib is not None:
                        try:
                            sib_bytes = sib.read_bytes()
                        except OSError:
                            sib_bytes = b""
                        if sib_bytes:
                            st.session_state["ai_auto_a_pkg"] = {
                                "name": sib.name,
                                "path": str(sib),
                                "dir": q_dir_str,
                                "size": len(sib_bytes),
                                "bytes": sib_bytes,
                            }
                        else:
                            st.session_state["ai_auto_a_pkg"] = None
                    else:
                        st.session_state["ai_auto_a_pkg"] = None
                else:
                    st.session_state["ai_auto_a_pkg"] = None

        with col_a:
            a_ver = int(st.session_state.get("ai_a_up_ver") or 0)
            a_file = st.file_uploader(
                "② 上传答案包（选填，同目录同名答案包默认自动选中）",
                type=["md", "txt", "zip"],
                key=f"ai_up_a_pkg_{a_ver}",
                help="选中左侧题目包时会自动匹配同目录同名答案包；若无同名答案包则此处留空，您也可手动指定或事后补导。",
            )
            if a_file is not None:
                st.session_state["ai_auto_a_pkg"] = None
            elif st.session_state.get("ai_auto_a_pkg") is not None:
                auto_a = st.session_state["ai_auto_a_pkg"]
                ac_info, ac_rm = st.columns([5.2, 0.9])
                ac_info.markdown(
                    f"📄 **{_html_escape(auto_a['name'])}** "
                    f"<span style='color:#64748b;font-size:0.85em'>{human_size(auto_a['size'])}</span> "
                    + badge("已自动选中同目录答案包", "green"),
                    unsafe_allow_html=True,
                )
                if ac_rm.button("✕", key="ai_clr_auto_a", help="移除自动选中的答案包，保持空白"):
                    st.session_state["ai_auto_a_pkg"] = None
                    st.rerun()

        with col_opt:
            orig_file = st.file_uploader(
                "③ 原卷 PDF/图片（仅坐标模式需传）",
                type=["pdf", "png", "jpg", "jpeg"],
                key="ai_up_orig_doc",
                help="当 Gemini 未打包截图、仅在 questions.md 中给出 0~1000 坐标时上传，本机将自动裁切 300 DPI 题图。",
            )
            c_n, c_s = st.columns([1.4, 1.0])
            custom_name = c_n.text_input(
                "自定义试卷名称（选填）",
                placeholder="留空自动去除“_题目包/-v2”后缀",
                key="ai_new_custom_name",
            )
            picked_sub = c_s.selectbox(
                "默认学科",
                options=sub_ids,
                index=0,
                format_func=lambda k: sub_names.get(k, k),
                key="ai_new_sub",
            )

        if st.button(
            "🔍 解析拆解文件并送入待审核区",
            type="primary",
            disabled=(q_file is None),
            key="ai_btn_parse_new",
        ):
            auto_a_cur = st.session_state.get("ai_auto_a_pkg")
            eff_a_bytes = a_file.getvalue() if a_file else (auto_a_cur["bytes"] if auto_a_cur else None)
            eff_a_name = a_file.name if a_file else (auto_a_cur["name"] if auto_a_cur else "")
            with st.spinner("正在解析题目并离线渲染 300 DPI 公式与配图…"):
                res = ai_split_service.create_new_exam_batch(
                    q_file.getvalue(),
                    q_file.name,
                    a_bytes=eff_a_bytes,
                    a_filename=eff_a_name,
                    orig_bytes=orig_file.getvalue() if orig_file else None,
                    orig_filename=orig_file.name if orig_file else "",
                    override_source_name=custom_name,
                    override_subject_id=picked_sub,
                )
            if res.ok and res.data:
                st.session_state["ai_active_batch_id"] = res.data["batch_id"]
                flash(res)
                st.rerun()
            else:
                show_result(res)

    with tab_attach:
        sources = [
            s for s in source_repo.list_sources(limit=300)
            if int(s.get("question_count") or 0) > 0
        ]
        if not sources:
            st.info("当前题库中尚无已入库题目的试卷。请先通过「试卷导入」或左侧「方式一」导入试卷题目。")
        else:
            src_map = {
                ai_split_service.AUTO_MATCH_SOURCE: "✨ 自动按试卷名称匹配题库已有试卷（支持多卷合并答案包一次导入）",
                **{
                    s["source_id"]: f"《{s['name']}》 · 共 {int(s.get('question_count') or 0)} 题 ({s['source_id']})"
                    for s in sources
                },
            }
            c_src, c_ans = st.columns([2.2, 2.4])
            target_sid = c_src.selectbox(
                "① 选择匹配方式或指定单份已有试卷",
                options=list(src_map.keys()),
                format_func=lambda sid: src_map.get(sid, sid),
                key="ai_attach_src_id",
            )
            attach_a_file = c_ans.file_uploader(
                "② 上传 Gemini 生成的答案解析文件（.md / .txt / .zip）",
                type=["md", "txt", "zip"],
                key="ai_attach_a_file",
            )
            if st.button(
                "🔗 按原卷题号自动配对并送入待审核区",
                type="primary",
                disabled=(attach_a_file is None),
                key="ai_btn_parse_attach",
            ):
                with st.spinner("正在配对原卷题目并渲染 300 DPI 公式与配图…"):
                    res = ai_split_service.create_attach_answers_batch(
                        target_sid,
                        attach_a_file.getvalue(),
                        attach_a_file.name,
                    )
                if res.ok and res.data:
                    st.session_state["ai_active_batch_id"] = res.data["batch_id"]
                    flash(res)
                    st.rerun()
                else:
                    show_result(res)


def _sel_ver_key(batch_id: str) -> str:
    return f"ai_sel_ver_{batch_id}"


def _cur_sel_ver(batch_id: str) -> int:
    return int(st.session_state.get(_sel_ver_key(batch_id), 0) or 0)


def _item_sel_key(batch_id: str, idx: int, ver: int | None = None) -> str:
    v = _cur_sel_ver(batch_id) if ver is None else int(ver)
    return f"ai_sel_{batch_id}_{idx}" if v == 0 else f"ai_sel_{batch_id}_v{v}_{idx}"


def _selection_keys_for_batch(batch_id: str, items: list[dict]) -> list[tuple[int, str]]:
    ver = _cur_sel_ver(batch_id)
    return [
        (idx, _item_sel_key(batch_id, idx, ver))
        for idx, it in enumerate(items)
        if it.get("status") != "committed"
    ]


def _lock_commit_snapshot(batch_id: str, snap_indices: tuple[int, ...]) -> None:
    """在点击「确认入库」按钮的瞬间锁定按钮上所展示的精确勾选下标快照，不受任何后续组件状态抖动影响。"""
    st.session_state[f"ai_commit_snap_{batch_id}"] = list(snap_indices)


def _checked_set_key(batch_id: str) -> str:
    return f"ai_checked_set_{batch_id}"


def _on_ai_item_toggle(
    batch_id: str,
    idx: int,
    skey: str,
    item_ver: int | None = None,
) -> None:
    """单题复选框回调：严格校验复选框代数版本号，彻底阻断流式未渲染到底部时浏览器旧 DOM 回传 False 冲掉全选。"""
    cur_ver = _cur_sel_ver(batch_id)
    if item_ver is not None and int(item_ver) != cur_ver:
        return
    ckey = _checked_set_key(batch_id)
    cur = set(st.session_state.get(ckey) or set())
    if st.session_state.get(skey, False):
        cur.add(idx)
    else:
        cur.discard(idx)
    st.session_state[ckey] = cur


def _set_batch_checked_indices(
    batch_id: str,
    indices: list[int],
    all_pairs: list[tuple[int, str]] | None = None,
) -> None:
    """全选 / 清空 / 范围勾选：递增复选框版本号使浏览器残存旧 DOM 状态彻底失效，确保 100+ 题一次全量入库。"""
    target = set(indices)
    new_ver = _cur_sel_ver(batch_id) + 1
    st.session_state[_sel_ver_key(batch_id)] = new_ver
    st.session_state[_checked_set_key(batch_id)] = target
    all_indices = [idx for idx, _ in (all_pairs or [])] or list(target)
    for idx in all_indices:
        st.session_state[_item_sel_key(batch_id, idx, new_ver)] = idx in target


def _render_item_editor(batch_id: str, idx: int, item: dict, is_new_exam: bool) -> None:
    qtypes = dict_question_types()
    type_codes = [t["type_code"] for t in qtypes]
    type_names = {t["type_code"]: t["name"] for t in qtypes}
    cur_qt = item.get("question_type") or UNSET_CODE
    if cur_qt not in type_codes:
        cur_qt = UNSET_CODE

    cur_diff = int(item.get("difficulty") or 3) if item.get("difficulty_set") else 0
    diff_opts = [0, 1, 2, 3, 4, 5]

    with st.container(border=True):
        st.markdown("**✏️ 编辑本题属性 / LaTeX 公式解析 / SVG 辅助线配图 / 补传图片**")
        c1, c2, c3, c4 = st.columns([1.0, 1.3, 1.3, 1.5])
        ed_qno = c1.number_input(
            "题号",
            min_value=1,
            max_value=500,
            value=max(1, int(item.get("qno") or (idx + 1))),
            step=1,
            disabled=(not is_new_exam),
            key=f"ai_ed_qno_{batch_id}_{idx}",
        )
        ed_qt = c2.selectbox(
            "题型",
            options=type_codes,
            index=type_codes.index(cur_qt),
            format_func=lambda k: type_names.get(k, k),
            key=f"ai_ed_qt_{batch_id}_{idx}",
        )
        ed_diff = c3.selectbox(
            "难度",
            options=diff_opts,
            index=diff_opts.index(cur_diff if cur_diff in diff_opts else 0),
            format_func=difficulty_label,
            key=f"ai_ed_diff_{batch_id}_{idx}",
        )
        origin_opts = ["ai", "original"]
        cur_origin = item.get("answer_origin") if item.get("answer_origin") in origin_opts else "ai"
        ed_origin = c4.selectbox(
            "答案来源标注",
            options=origin_opts,
            index=origin_opts.index(cur_origin),
            format_func=lambda x: "🤖 AI生成解析" if x == "ai" else "📄 原卷提取答案",
            key=f"ai_ed_org_{batch_id}_{idx}",
        )

        ed_tags = st.text_input(
            "知识点/自由标签（逗号分隔，入库时不存在的标签自动新建）",
            value=", ".join(item.get("tags") or []),
            key=f"ai_ed_tags_{batch_id}_{idx}",
        )

        ed_ans = st.text_input(
            "最终答案（支持 $...$ LaTeX 公式，无需重抄题干）",
            value=item.get("raw_answer") or "",
            placeholder="例如：C  或  $8\\sqrt{3}\\text{ cm}^2$",
            key=f"ai_ed_ans_{batch_id}_{idx}",
        )

        # 将文字解析与已有 <svg> 合并在同一编辑框，方便直接微调辅助线坐标或解析步骤
        ana_base = (item.get("raw_analysis") or "").strip()
        svgs_existing = "\n".join(item.get("svg_blocks") or [])
        combined_ana = (f"{ana_base}\n{svgs_existing}" if svgs_existing else ana_base).strip()
        ed_ana = st.text_area(
            "分步解析与 <svg> 几何辅助线/物理配图源码（支持 $...$、$$...$$ 与 <svg>...</svg>）",
            value=combined_ana,
            height=150,
            key=f"ai_ed_ana_{batch_id}_{idx}",
        )

        u1, u2 = st.columns(2)
        up_q_img = None
        if is_new_exam:
            up_q_img = u1.file_uploader(
                "替换/补传本题题图截图（PNG/JPG）",
                type=["png", "jpg", "jpeg"],
                key=f"ai_ed_upq_{batch_id}_{idx}",
            )
        up_a_img = u2.file_uploader(
            "追加上传答案配图/手绘辅助线图（PNG/JPG）",
            type=["png", "jpg", "jpeg"],
            key=f"ai_ed_upa_{batch_id}_{idx}",
        )
        clear_extra = False
        if item.get("extra_a_image_paths"):
            clear_extra = u2.checkbox(
                "清空已附加的额外答案配图",
                value=False,
                key=f"ai_ed_clra_{batch_id}_{idx}",
            )

        b_save, b_rm = st.columns([3, 1.2])
        if b_save.button(
            "💾 保存修改并重绘 300 DPI 预览",
            type="primary",
            key=f"ai_ed_save_{batch_id}_{idx}",
            use_container_width=True,
        ):
            r = ai_split_service.update_batch_item(
                batch_id,
                idx,
                qno=int(ed_qno),
                question_type=ed_qt,
                difficulty=int(ed_diff),
                difficulty_set=1 if int(ed_diff) > 0 else 0,
                tags_raw=ed_tags,
                answer_origin=ed_origin,
                raw_answer=ed_ans,
                raw_analysis_with_svg=ed_ana,
                new_q_image_bytes=up_q_img.getvalue() if up_q_img else None,
                new_a_image_bytes=up_a_img.getvalue() if up_a_img else None,
                clear_extra_a_images=clear_extra,
            )
            st.session_state[f"ai_editing_{batch_id}"] = -1
            flash(r)
            st.rerun()

        if b_rm.button(
            "🗑️ 移除此题",
            key=f"ai_ed_del_{batch_id}_{idx}",
            use_container_width=True,
        ):
            st.session_state[f"ai_editing_{batch_id}"] = -1
            st.session_state[_checked_set_key(batch_id)] = set()
            r = ai_split_service.delete_batch_item(batch_id, idx)
            flash(r)
            st.rerun()


def _render_review_queue() -> None:
    batches = ai_batch_repo.list_batches(include_committed=False)
    st.divider()
    st.markdown("##### 🧐 待审核确认区（持久保存，人工核对勾选后正式入库）")

    if not batches:
        st.caption("当前没有待审核的 AI 拆解批次。上传题目包或答案文件解析后将在此处持久展示。")
        return

    batch_ids = [b["batch_id"] for b in batches]
    active_id = st.session_state.get("ai_active_batch_id")
    if active_id not in batch_ids:
        active_id = batch_ids[0]
        st.session_state["ai_active_batch_id"] = active_id

    def _batch_label(bid: str) -> str:
        b = next((x for x in batches if x["batch_id"] == bid), {})
        its = b.get("items") or []
        rem = sum(1 for x in its if x.get("status") != "committed")
        prefix = "📦 新卷导入" if b.get("batch_mode") == "new_exam" else "🔗 补导答案"
        return f"{prefix}｜《{b.get('source_name') or bid}》 · 待审核 {rem}/{len(its)} 题 ({bid})"

    c_pick, c_del = st.columns([4.8, 1.2])
    picked_bid = c_pick.selectbox(
        "当前待审核批次",
        options=batch_ids,
        index=batch_ids.index(active_id),
        format_func=_batch_label,
        key="ai_batch_selector",
    )
    st.session_state["ai_active_batch_id"] = picked_bid

    if c_del.button("🗑️ 删除本批次", key=f"ai_del_batch_{picked_bid}", use_container_width=True):
        r = ai_split_service.delete_batch(picked_bid)
        flash(r)
        st.rerun()

    batch = ai_batch_repo.get_batch(picked_bid)
    if not batch:
        return

    is_new_exam = (batch.get("batch_mode") or "new_exam") == "new_exam"
    items = batch.get("items") or []
    exams = ai_split_service._effective_exams_for_batch(batch)
    is_multi_exam = len(exams) > 1
    subjects = dict_subjects()
    sub_ids = [s["subject_id"] for s in subjects]
    sub_names = {s["subject_id"]: s["name"] for s in subjects}
    type_names = {t["type_code"]: t["name"] for t in dict_question_types()}

    # 试卷级元信息与补传工具栏（兼容单卷编辑与多卷合包分卷属性编辑）
    b_name: str | None = None
    b_short: str | None = None
    b_sub: str | None = None
    multi_exam_inputs: list[tuple[str, str, str, str]] = []

    if is_new_exam and not is_multi_exam:
        em0 = exams[0]
        m1, m_sh, m2, m3, m4 = st.columns([2.3, 1.25, 0.95, 0.95, 1.35])
        cur_sub = em0.get("subject_id") or batch.get("subject_id") or UNSET_CODE
        if cur_sub not in sub_ids:
            cur_sub = UNSET_CODE
        b_name = m1.text_input(
            "入库试卷完整名称（确认入库自动生效）",
            value=em0.get("source_name") or batch.get("source_name") or "",
            key=f"ai_bname_{picked_bid}",
        )
        b_short = m_sh.text_input(
            "来源简称（组卷印小字）",
            value=em0.get("short_name") or summarize_source_name(b_name or ""),
            placeholder="如：2025鼓楼期中",
            key=f"ai_bshort_{picked_bid}",
        )
        b_sub = m2.selectbox(
            "整卷学科",
            options=sub_ids,
            index=sub_ids.index(cur_sub),
            format_func=lambda k: sub_names.get(k, k),
            key=f"ai_bsub_{picked_bid}",
        )
        m3.write("")
        if m3.button("💾 保存卷信息", key=f"ai_bsave_{picked_bid}", use_container_width=True):
            r = ai_split_service.update_batch_meta(
                picked_bid, source_name=b_name, short_name=b_short, subject_id=b_sub
            )
            flash(r)
            st.rerun()

        m4.write("")
        with m4.popover("➕ 补传答案 / 原卷", use_container_width=True):
            sup_a = st.file_uploader(
                "给本批次追加/更新答案文件 (.md/.txt/.zip)",
                type=["md", "txt", "zip"],
                key=f"ai_sup_a_{picked_bid}",
            )
            if sup_a is not None and st.button("配对并渲染答案", key=f"ai_sup_abtn_{picked_bid}"):
                r = ai_split_service.attach_answers_to_pending_batch(
                    picked_bid, sup_a.getvalue(), sup_a.name
                )
                flash(r)
                st.rerun()
            st.divider()
            sup_orig = st.file_uploader(
                "补传原卷 PDF/图片（按坐标自动裁 300 DPI 题图）",
                type=["pdf", "png", "jpg", "jpeg"],
                key=f"ai_sup_orig_{picked_bid}",
            )
            if sup_orig is not None and st.button("自动裁切题图", key=f"ai_sup_obtn_{picked_bid}"):
                r = ai_split_service.supply_original_file_to_batch(
                    picked_bid, sup_orig.getvalue(), sup_orig.name
                )
                flash(r)
                st.rerun()

        if not (em0.get("committed_source_id") or batch.get("committed_source_id")):
            single_col = exam_lookup_service.check_title_against_bank(
                b_name or batch.get("source_name") or "",
                short_name=b_short or "",
                subject_id=b_sub or "",
                exclude_batch_id=picked_bid,
            )
            warn_msg = _format_collision_warning(single_col)
            if warn_msg:
                st.warning(warn_msg)
    elif is_new_exam and is_multi_exam:
        with st.expander(
            f"📚 本次合包已识别出 {len(exams)} 份独立原试卷（确认入库时将自动拆分为 {len(exams)} 份独立试卷建档）",
            expanded=True,
        ):
            for e_i, em in enumerate(exams, 1):
                ekey = em["exam_key"]
                e_items = [x for x in items if (x.get("exam_key") or "exam_1") == ekey]
                e_ans = sum(1 for x in e_items if x.get("has_answer"))
                ec1, ec2, ec3, ec4 = st.columns([2.9, 1.35, 1.0, 1.15])
                en_val = ec1.text_input(
                    f"试卷 {e_i} 完整名称",
                    value=em.get("source_name") or "",
                    key=f"ai_em_name_{picked_bid}_{ekey}",
                )
                esh_val = ec2.text_input(
                    "来源简称（组卷小字）",
                    value=em.get("short_name") or summarize_source_name(en_val or ""),
                    key=f"ai_em_short_{picked_bid}_{ekey}",
                )
                esub_cur = em.get("subject_id") or UNSET_CODE
                if esub_cur not in sub_ids:
                    esub_cur = UNSET_CODE
                esub_val = ec3.selectbox(
                    "学科",
                    options=sub_ids,
                    index=sub_ids.index(esub_cur),
                    format_func=lambda k: sub_names.get(k, k),
                    key=f"ai_em_sub_{picked_bid}_{ekey}",
                )
                ec4.write("")
                ec4.markdown(
                    badge(f"共 {len(e_items)} 题 · {e_ans} 答", "green" if e_ans == len(e_items) else "blue"),
                    unsafe_allow_html=True,
                )
                if not em.get("committed_source_id"):
                    sub_col = exam_lookup_service.check_title_against_bank(
                        en_val,
                        short_name=esh_val,
                        subject_id=esub_val,
                        exclude_batch_id=picked_bid,
                    )
                    sub_warn = _format_collision_warning(sub_col)
                    if sub_warn:
                        st.warning(f"试卷 {e_i} {sub_warn}")
                multi_exam_inputs.append((ekey, en_val, esh_val, esub_val))

            tb1, tb2, _ = st.columns([1.6, 1.6, 2.8])
            if tb1.button("💾 保存各卷名称与简称", key=f"ai_em_saveall_{picked_bid}", use_container_width=True):
                for ekey, en_v, esh_v, esub_v in multi_exam_inputs:
                    ai_split_service.update_batch_exam_meta(
                        picked_bid, ekey, source_name=en_v, short_name=esh_v, subject_id=esub_v
                    )
                flash(ai_split_service.ServiceResult(True, f"已保存全部 {len(exams)} 份试卷的名称与简称"))
                st.rerun()
            with tb2.popover("➕ 补传多卷答案包", use_container_width=True):
                sup_ma = st.file_uploader(
                    "上传合并答案包 (.zip/.md/.txt)",
                    type=["md", "txt", "zip"],
                    key=f"ai_sup_ma_{picked_bid}",
                )
                if sup_ma is not None and st.button("按卷名自动配对并渲染", key=f"ai_sup_mabtn_{picked_bid}"):
                    r = ai_split_service.attach_answers_to_pending_batch(
                        picked_bid, sup_ma.getvalue(), sup_ma.name
                    )
                    flash(r)
                    st.rerun()

    # 明确勾选与确认入库操作栏（严格遵循规则 2.7：默认 0 勾选，必须主动勾选确认）
    # 核心防丢机制：选中下标保存在非 widget 键 `ai_checked_set_<batch_id>` 中，
    # 即使整卷 28+ 题尚未流式渲染到页面底部时用户就点击了顶部「确认入库」触发 fastReruns 中断，
    # 也不会被 Streamlit 回收未渲染到尾部的 checkbox 状态，确保点击一次 100% 全量入库。
    sel_pairs = _selection_keys_for_batch(picked_bid, items)
    valid_pending_indices = {idx for idx, _ in sel_pairs}
    ckey = _checked_set_key(picked_bid)
    checked_set = {
        idx for idx in (st.session_state.get(ckey) or set()) if idx in valid_pending_indices
    }
    st.session_state[ckey] = checked_set

    s1, s2, s3, s4 = st.columns([1.2, 1.0, 1.3, 2.5])
    s1.button(
        f"☑️ 全选待审 ({len(sel_pairs)})",
        disabled=(len(sel_pairs) == 0),
        key=f"ai_sel_all_{picked_bid}",
        on_click=_set_batch_checked_indices,
        args=(picked_bid, [idx for idx, _ in sel_pairs], sel_pairs),
        use_container_width=True,
    )

    s2.button(
        "🧹 清空勾选",
        disabled=(len(checked_set) == 0),
        key=f"ai_sel_clr_{picked_bid}",
        on_click=_set_batch_checked_indices,
        args=(picked_bid, [], sel_pairs),
        use_container_width=True,
    )

    with s3.popover("🔢 按题号勾选", use_container_width=True):
        rc1, rc2 = st.columns(2)
        r_from = rc1.number_input("起始题号", min_value=1, max_value=500, value=1, key=f"ai_rf_{picked_bid}")
        r_to = rc2.number_input("结束题号", min_value=1, max_value=500, value=max(1, len(items)), key=f"ai_rt_{picked_bid}")
        if st.button("勾选该范围", key=f"ai_rapply_{picked_bid}", use_container_width=True):
            lo, hi = min(int(r_from), int(r_to)), max(int(r_from), int(r_to))
            new_checked = set(checked_set)
            for idx, _ in sel_pairs:
                qno_v = int(items[idx].get("qno") or (idx + 1))
                if lo <= qno_v <= hi:
                    new_checked.add(idx)
            _set_batch_checked_indices(picked_bid, sorted(new_checked), sel_pairs)
            st.rerun()

    selected_indices = sorted(checked_set)
    overwrite_ans = True
    if not is_new_exam:
        overwrite_ans = st.checkbox(
            "若原题已有答案，用本次确认的新答案覆盖更新",
            value=True,
            key=f"ai_ovw_{picked_bid}",
        )

    btn_label = (
        (
            f"✅ 确认将已勾选的 {len(selected_indices)} 道题按原卷分别入库"
            if is_multi_exam
            else f"✅ 确认将已勾选的 {len(selected_indices)} 道题正式入库"
        )
        if is_new_exam
        else f"✅ 确认将已勾选的 {len(selected_indices)} 道答案写入题库"
    )
    if s4.button(
        btn_label,
        type="primary",
        disabled=(len(selected_indices) == 0),
        key=f"ai_commit_{picked_bid}",
        on_click=_lock_commit_snapshot,
        args=(picked_bid, tuple(selected_indices)),
        use_container_width=True,
    ):
        commit_targets = st.session_state.pop(f"ai_commit_snap_{picked_bid}", None) or selected_indices
        with st.spinner("正在按原试卷写入正式题库并保存 300 DPI 资源…"):
            if is_new_exam and not is_multi_exam and (b_name is not None or b_short is not None or b_sub is not None):
                ai_split_service.update_batch_meta(
                    picked_bid, source_name=b_name, short_name=b_short, subject_id=b_sub
                )
            elif is_new_exam and is_multi_exam and multi_exam_inputs:
                for ekey, en_v, esh_v, esub_v in multi_exam_inputs:
                    ai_split_service.update_batch_exam_meta(
                        picked_bid, ekey, source_name=en_v, short_name=esh_v, subject_id=esub_v
                    )
            res = ai_split_service.commit_selected_items(
                picked_bid,
                commit_targets,
                overwrite_existing_answers=overwrite_ans,
            )
        if res.ok:
            st.session_state[ckey] = checked_set - set(commit_targets)
            flash(res)
            st.rerun()
        else:
            show_result(res)

    if not selected_indices and sel_pairs:
        st.caption("提示：请逐题对照核对原卷题图与右侧公式/配图渲染效果，勾选无误的题目（或点击「全选待审」）后再点击确认入库。")

    # 多卷批次支持按单份试卷筛选下方预览卡片（勾选集合仍全局保留，不会因切换预览筛选丢失勾选）
    filter_ekey = "__ALL__"
    if is_multi_exam:
        f_opts = ["__ALL__"] + [e["exam_key"] for e in exams]
        f_labels = {
            "__ALL__": f"全部 {len(exams)} 份试卷（共 {len(items)} 题）",
            **{
                e["exam_key"]: f"《{e.get('short_name') or e.get('source_name')}》"
                for e in exams
            },
        }
        fc1, fc2 = st.columns([4.4, 1.6])
        filter_ekey = fc1.selectbox(
            "按原试卷筛选下方预览卡片",
            options=f_opts,
            format_func=lambda k: f_labels.get(k, k),
            key=f"ai_filter_exam_{picked_bid}",
        )
        if filter_ekey != "__ALL__":
            fc2.write("")
            sub_indices = [
                idx for idx, _ in sel_pairs if (items[idx].get("exam_key") or "exam_1") == filter_ekey
            ]
            if fc2.button(
                f"☑️ 勾选本卷待审 ({len(sub_indices)})",
                disabled=(not sub_indices),
                key=f"ai_sel_subexam_{picked_bid}_{filter_ekey}",
                use_container_width=True,
            ):
                merged_chk = set(checked_set) | set(sub_indices)
                _set_batch_checked_indices(picked_bid, sorted(merged_chk), sel_pairs)
                st.rerun()

    # 快捷跳转栏
    from app.navigation import PAGE_BROWSER, PAGE_PAPER, goto

    nav_c1, nav_c2, _ = st.columns([1.4, 1.4, 3.2])
    if nav_c1.button("📚 前往题库管理查看已入库题目", key=f"ai_go_qb_{picked_bid}"):
        goto(PAGE_BROWSER)
    if nav_c2.button("📄 前往组卷导出测试 PDF", key=f"ai_go_pb_{picked_bid}"):
        goto(PAGE_PAPER)

    # 逐题左右同屏审核卡片（默认按每页 30 题分页渲染，避免多卷 150+ 题一次流式加载数百张 300 DPI 大图卡慢）
    editing_idx = int(st.session_state.get(f"ai_editing_{picked_bid}", -1))
    live_exam_by_key = {
        ekey: (en_v.strip().strip("《》").strip(), esh_v.strip())
        for ekey, en_v, esh_v, _ in multi_exam_inputs
    }
    single_live_name = (
        (b_name if (is_new_exam and not is_multi_exam and b_name is not None) else (batch.get("source_name") or ""))
        .strip()
        .strip("《》")
        .strip()
    )
    single_live_short = (
        (b_short if (is_new_exam and not is_multi_exam and b_short is not None) else (exams[0].get("short_name") or ""))
        .strip()
    )

    has_partial_committed = 0 < len(sel_pairs) < len(items)
    only_pending = False
    if has_partial_committed:
        only_pending = st.checkbox(
            f"🎯 仅显示尚未入库的待审题目（共 {len(sel_pairs)} 题；取消勾选可查看本批全部 {len(items)} 题）",
            value=True,
            key=f"ai_only_pending_{picked_bid}",
        )

    visible_indices = [
        idx
        for idx, item in enumerate(items)
        if (filter_ekey == "__ALL__" or (item.get("exam_key") or "exam_1") == filter_ekey)
        and (not only_pending or item.get("status") != "committed")
    ]
    total_vis = len(visible_indices)
    ps_key = f"ai_page_size_{picked_bid}"
    pg_key = f"ai_page_no_{picked_bid}"
    page_size = int(st.session_state.get(ps_key, 30))
    if page_size not in (30, 60, 0):
        page_size = 30

    if total_vis > 30:
        eff_ps = total_vis if page_size == 0 else page_size
        total_pages = max(1, (total_vis + eff_ps - 1) // eff_ps)
        cur_page = max(1, min(int(st.session_state.get(pg_key, 1) or 1), total_pages))
        st.session_state[pg_key] = cur_page

        pc1, pc2, pc3, pc4 = st.columns([1.0, 2.5, 1.0, 1.5])
        if pc1.button(
            "⬅️ 上一页",
            disabled=(cur_page <= 1),
            key=f"ai_pg_prev_{picked_bid}",
            use_container_width=True,
        ):
            st.session_state[pg_key] = cur_page - 1
            st.rerun()
        start_i = (cur_page - 1) * eff_ps
        end_i = min(total_vis, start_i + eff_ps)
        pc2.markdown(
            f"<div style='text-align:center;padding-top:6px;color:#475569;font-size:13.5px;'>"
            f"预览第 <b>{cur_page} / {total_pages}</b> 页（当前展示 {start_i + 1}–{end_i} / 共 {total_vis} 题 · "
            f"全局已勾选 <b>{len(selected_indices)}</b> 题）</div>",
            unsafe_allow_html=True,
        )
        if pc3.button(
            "下一页 ➡️",
            disabled=(cur_page >= total_pages),
            key=f"ai_pg_next_{picked_bid}",
            use_container_width=True,
        ):
            st.session_state[pg_key] = cur_page + 1
            st.rerun()
        ps_opts = [30, 60, 0]
        picked_ps = pc4.selectbox(
            "每页预览题数",
            options=ps_opts,
            index=ps_opts.index(page_size),
            format_func=lambda v: "显示全部题目" if v == 0 else f"每页 {v} 题（流畅）",
            label_visibility="collapsed",
            key=f"ai_ps_sel_{picked_bid}",
        )
        if picked_ps != page_size:
            st.session_state[ps_key] = picked_ps
            st.session_state[pg_key] = 1
            st.rerun()
        page_slice = visible_indices[start_i:end_i]
    else:
        page_slice = visible_indices

    cur_ver = _cur_sel_ver(picked_bid)
    for idx in page_slice:
        item = items[idx]
        it_ekey = item.get("exam_key") or "exam_1"
        qno = int(item.get("qno") or (idx + 1))
        committed = item.get("status") == "committed"
        if is_multi_exam:
            live_pair = live_exam_by_key.get(it_ekey)
            item_exam_name = (live_pair[0] if live_pair else "") or item.get("exam_source_name") or ""
            item_short_name = (live_pair[1] if live_pair else "") or item.get("exam_short_name") or summarize_source_name(item_exam_name)
        else:
            item_exam_name = single_live_name or item.get("exam_source_name") or ""
            item_short_name = single_live_short or item.get("exam_short_name") or summarize_source_name(item_exam_name)

        full_q_title = f"{item_exam_name}第{qno}题" if item_exam_name else f"第{qno}题"
        skey = _item_sel_key(picked_bid, idx, cur_ver)
        with st.container(border=True):
            top_chk, top_badges, top_act = st.columns([0.45, 4.75, 0.9])
            if committed:
                top_chk.markdown("✅")
            else:
                # 实例化前按非 widget 集合同步勾选态（遵守 DEVELOPMENT.md §9.1）
                st.session_state[skey] = idx in checked_set
                top_chk.checkbox(
                    f"选{full_q_title}",
                    key=skey,
                    label_visibility="collapsed",
                    on_change=_on_ai_item_toggle,
                    args=(picked_bid, idx, skey, cur_ver),
                )
                is_ed = editing_idx == idx
                if top_act.button(
                    "收起编辑" if is_ed else "✏️ 编辑",
                    key=f"ai_edbtn_{picked_bid}_{idx}",
                    use_container_width=True,
                ):
                    st.session_state[f"ai_editing_{picked_bid}"] = -1 if is_ed else idx
                    st.rerun()

            b_parts: list[str] = [f"<b>{_html_escape(full_q_title)}</b>"]
            if item_short_name:
                b_parts.append(badge(f"来源小字：{item_short_name}", "gray"))
            if item.get("question_id"):
                b_parts.append(badge(f"关联题目 {item['question_id']}", "blue"))
            if committed:
                b_parts.append(
                    badge(f"已确认入库 ({item.get('committed_question_id') or ''})", "green")
                )
            else:
                if item.get("has_answer"):
                    if item.get("answer_origin") == "original":
                        b_parts.append(badge("📄 原卷提取答案 · 待人工核对", "blue"))
                    else:
                        b_parts.append(badge("🤖 AI生成解析 · 待人工核对", "orange"))
                else:
                    b_parts.append(badge("暂无答案（仅入库题目截图）", "gray"))

            if not is_new_exam and item.get("already_has_answer") and not committed:
                b_parts.append(badge("原题已有旧答案", "purple"))

            qt_code = item.get("question_type") or UNSET_CODE
            if qt_code != UNSET_CODE:
                b_parts.append(badge(type_names.get(qt_code, qt_code), "green"))
            if item.get("difficulty_set"):
                b_parts.append(difficulty_html(item.get("difficulty"), True))
            for tname in item.get("tags") or []:
                b_parts.append(badge(tname, "blue"))

            top_badges.markdown(" ".join(b_parts), unsafe_allow_html=True)

            col_left, col_right = st.columns([5.1, 4.9])
            with col_left:
                st.caption("📸 原卷题目截图（300 DPI）")
                q_paths = item.get("q_image_paths") or []
                shown_q = 0
                for q_rel in q_paths:
                    qp = from_rel(q_rel)
                    if qp and qp.exists():
                        st.image(str(qp), use_container_width=True)
                        shown_q += 1
                if shown_q == 0:
                    st.warning("缺少题图截图：请点击上方「➕ 补传答案 / 原卷」自动裁切，或在下方展开上传本题截图。")

            with col_right:
                st.caption("📐 答案与解析渲染预览（300 DPI 公式卡片 ＋ 辅助线/物理配图）")
                a_paths = item.get("a_preview_paths") or []
                shown_a = 0
                for a_rel in a_paths:
                    ap = from_rel(a_rel)
                    if ap and ap.exists():
                        st.image(str(ap), use_container_width=True)
                        shown_a += 1
                if shown_a == 0:
                    st.caption("（本题暂未附带答案解析，可先入库题目，日后随时单独补导答案）")

            if not committed and editing_idx == idx:
                _render_item_editor(picked_bid, idx, item, is_new_exam)


def render() -> None:
    ensure_ready()
    page_header(
        "🤖 AI 拆解导入",
        "客户端 Gemini 离线拆解题目截图包与 LaTeX/SVG 答案解析 · 支持题答分开或同时导入 · 人工核对确认后入库",
    )
    render_flash()
    _render_spec_and_prompts_guide()
    _render_exam_lookup_and_precheck()
    _render_upload_section()
    _render_review_queue()
    footer()
