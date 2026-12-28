"""试卷 PDF 导出：紧凑版学生卷 + 紧凑版「原题 + 答案解析」教师/对答案卷。

核心版式规则：
1. 支持两种组卷模式：
   - practice（练习模式）：不按题型分大题，严格按卷内顺序连续排号 1..N；
   - exam（标准试卷模式）：按标准题型顺序自动分「一、选择题」「二、填空题」…大题并连续排号。
2. 紧凑排版：去掉冗余的多行空白答题区，充分利用纸张版面；
   图片按原始 PDF 物理字号比例（72 / render_dpi）等比排版，超宽自动缩至版心，窄框绝不拉伸变形。
3. 答案版包含「原题完整题图 + 文字答案/全部答案解析图」，且无需任何前置答案二次审核状态。
4. 全程使用 ReportLab 内置 `STSong-Light` 中文字体，跨机器零缺字。
"""
from __future__ import annotations

import re
from xml.sax.saxutils import escape as xml_escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import (
    HRFlowable,
    Image,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.config.defaults import (
    DEFAULT_TYPE_ANSWER_SPACE_MM,
    HF_BASE_FONT_SIZE,
    HF_MIN_FONT_SIZE,
    UNSET_CODE,
)
from app.config.paths import PAPERS_DIR, from_rel
from app.config.settings import get_settings
from app.repositories import paper_repo, question_repo, source_repo, student_repo, system_repo
from app.services import answer_service, paper_service
from app.services.result import ServiceResult, fail, ok
from app.utils.ids import today_text
from app.utils.source_label import summarize_source_name

FONT = "STSong-Light"
CN_NUMS = ["一", "二", "三", "四", "五", "六", "七", "八", "九", "十", "十一", "十二"]


def _margins() -> tuple[float, float, float]:
    pdf_cfg = (get_settings().get("pdf") or {})
    m_mm = max(10, min(30, int(pdf_cfg.get("margin_mm", 15) or 15)))
    mx = m_mm * mm
    mt = 14 * mm
    mb = 14 * mm
    return mx, mt, mb


def _ensure_font() -> None:
    try:
        pdfmetrics.getFont(FONT)
    except KeyError:
        pdfmetrics.registerFont(UnicodeCIDFont(FONT))


def _styles() -> dict:
    base = {"fontName": FONT, "wordWrap": "CJK"}
    return {
        "title": ParagraphStyle(
            "title", fontSize=15.5, leading=21, alignment=TA_CENTER, spaceAfter=2, **base
        ),
        "subtitle": ParagraphStyle(
            "subtitle", fontSize=9, leading=13, alignment=TA_CENTER,
            textColor=colors.HexColor("#555555"), spaceAfter=4, **base
        ),
        "section": ParagraphStyle(
            "section", fontSize=11.5, leading=17, spaceBefore=7, spaceAfter=3,
            textColor=colors.HexColor("#111827"), **base
        ),
        "qno": ParagraphStyle(
            "qno", fontSize=9.5, leading=13, spaceBefore=4, spaceAfter=1.5,
            textColor=colors.HexColor("#1e3a8a"), **base
        ),
        "body": ParagraphStyle(
            "body", fontSize=10, leading=15, alignment=TA_LEFT, **base
        ),
        "ans_label": ParagraphStyle(
            "ans_label", fontSize=9.5, leading=14, leftIndent=4, spaceBefore=2, spaceAfter=1,
            textColor=colors.HexColor("#15803d"), **base
        ),
        "hint": ParagraphStyle(
            "hint", fontSize=8.5, leading=12, leftIndent=4,
            textColor=colors.HexColor("#888888"), **base
        ),
        "intro_box": ParagraphStyle(
            "intro_box", fontSize=9.2, leading=14, alignment=TA_LEFT,
            textColor=colors.HexColor("#1e293b"), **base
        ),
    }


def _image_flowable(
    rel_path: str,
    max_width: float,
    max_height: float,
    render_dpi: int = 300,
):
    """按原始 PDF point 真实物理尺寸渲染，超出页面可用宽高时等比缩小，绝不把小窄框拉成巨字。"""
    path = from_rel(rel_path)
    if not path or not path.exists():
        return None
    try:
        from PIL import Image as PILImage

        with PILImage.open(path) as img:
            width_px, height_px = img.size
    except Exception:
        return None
    if not width_px or not height_px:
        return None

    dpi = max(72, int(render_dpi or 300))
    natural_w = width_px * 72.0 / dpi
    natural_h = height_px * 72.0 / dpi
    scale = min(1.0, max_width / natural_w, max_height / natural_h)
    img_flow = Image(str(path), width=natural_w * scale, height=natural_h * scale)
    img_flow.hAlign = "LEFT"
    return img_flow


def _expand_tokens(text: str, paper_name: str, stamp: str, kind: str, page: int) -> str:
    values = {
        "{卷名}": paper_name,
        "{日期}": stamp,
        "{版本}": "学生版" if kind == "student" else "答案解析版",
        "{页码}": str(page),
    }
    for token, value in values.items():
        text = text.replace(token, str(value))
    return text


def _draw_fitted(
    canvas, text: str, x: float, y: float, max_width: float, *, align: str = "center"
) -> None:
    text = (text or "").strip()
    if not text:
        return
    size = HF_BASE_FONT_SIZE
    width = pdfmetrics.stringWidth(text, FONT, size)
    if width > max_width:
        scaled = size * max_width / width
        if scaled >= HF_MIN_FONT_SIZE:
            size = scaled
        else:
            size = HF_MIN_FONT_SIZE
            while text and pdfmetrics.stringWidth(text + "…", FONT, size) > max_width:
                text = text[:-1]
            text += "…"
    canvas.setFont(FONT, size)
    if align == "right":
        canvas.drawRightString(x, y, text)
    elif align == "left":
        canvas.drawString(x, y, text)
    else:
        canvas.drawCentredString(x, y, text)
    canvas.setFont(FONT, HF_BASE_FONT_SIZE)


def _header_footer(paper: dict, kind: str, mx: float, mt: float):
    stamp = today_text()
    paper_name = paper["name"]
    header_text = (paper.get("header_text") or "").strip()
    footer_text = (paper.get("footer_text") or "").strip()
    label = "学生练习版" if kind == "student" else "答案与解析版"
    content_w = A4[0] - mx * 2

    def draw(canvas, doc):
        canvas.saveState()
        canvas.setFont(FONT, HF_BASE_FONT_SIZE)
        canvas.setFillColor(colors.HexColor("#666666"))
        if header_text:
            _draw_fitted(
                canvas,
                _expand_tokens(header_text, paper_name, stamp, kind, doc.page),
                A4[0] / 2, A4[1] - mt + 6, content_w,
            )
        else:
            canvas.drawString(mx, A4[1] - mt + 6, paper_name)
            canvas.drawRightString(A4[0] - mx, A4[1] - mt + 6, f"{label} · {stamp}")
        canvas.setStrokeColor(colors.HexColor("#e2e8f0"))
        canvas.line(mx, A4[1] - mt + 3, A4[0] - mx, A4[1] - mt + 3)

        if footer_text:
            _draw_fitted(
                canvas,
                _expand_tokens(footer_text, paper_name, stamp, kind, doc.page),
                A4[0] / 2, 9 * mm, content_w - 36 * mm,
            )
            if "{页码}" not in footer_text:
                canvas.drawRightString(A4[0] - mx, 9 * mm, f"第 {doc.page} 页")
        else:
            canvas.drawCentredString(A4[0] / 2, 9 * mm, f"第 {doc.page} 页")
        canvas.restoreState()

    return draw


def _prepare_sections(paper: dict, items: list[dict]) -> list[tuple[str | None, list[dict]]]:
    """根据练习模式 / 标准试卷模式组织卷面分段。"""
    mode = (paper.get("paper_mode") or "practice").strip()
    if mode != "exam":
        return [(None, items)]

    type_names = {
        r["type_code"]: r["name"]
        for r in system_repo.list_question_types(enabled_only=False)
    }
    buckets: dict[str, list[dict]] = {}
    for item in items:
        q = item.get("question") or {}
        tcode = q.get("question_type") or UNSET_CODE
        buckets.setdefault(tcode, []).append(item)

    ordered_codes = sorted(
        buckets.keys(),
        key=lambda c: (
            paper_service.TYPE_ORDER.index(c)
            if c in paper_service.TYPE_ORDER
            else len(paper_service.TYPE_ORDER)
        ),
    )

    sections: list[tuple[str | None, list[dict]]] = []
    for idx, code in enumerate(ordered_codes):
        cn = CN_NUMS[idx] if idx < len(CN_NUMS) else str(idx + 1)
        tname = "其他题" if code == UNSET_CODE else type_names.get(code, "其他题")
        group = buckets[code]
        sections.append((f"{cn}、{tname}（共 {len(group)} 题）", group))
    return sections


_BLANK_LINE_RE = re.compile(r"_{3,}|（\s*）|\(\s*\)")


def resolve_student_answer_space_mm(question: dict, pdf_cfg: dict | None = None) -> float:
    """按题型（并结合物理实验填空/作图特征兜底）返回学生版 PDF 题后作答留空高度（mm）。"""
    cfg = pdf_cfg if pdf_cfg is not None else (get_settings().get("pdf") or {})
    if not bool(cfg.get("enable_answer_space", True)):
        return 2.0

    space_map = dict(DEFAULT_TYPE_ANSWER_SPACE_MM)
    raw_map = cfg.get("type_answer_space_mm")
    if isinstance(raw_map, dict):
        for k, v in raw_map.items():
            try:
                space_map[str(k)] = max(0, min(180, int(v)))
            except (TypeError, ValueError):
                pass

    qtype = (question.get("question_type") or UNSET_CODE).strip() or UNSET_CODE
    subj = (question.get("subject_id") or "").strip().lower()
    text = (question.get("question_text") or "").strip()

    # 物理旧题防误留大空：部分历史导入的物理实验填空题或作图题标为 answer，自动回落为 experiment / drawing 留空
    if subj == "physics" and qtype == "answer" and text:
        has_calc_ask = any(k in text for k in ("计算", "求：", "求:", "是多少", "多长时间", "路程", "平均速度", "质量为", "密度为", "压强为", "浮力为"))
        if not has_calc_ask:
            if any(k in text for k in ("按要求作图", "画出光路", "作出", "光路图", "受力示意图")) and (
                "实验" not in text and "探究" not in text
            ):
                qtype = "drawing"
            elif _BLANK_LINE_RE.search(text) and any(
                k in text for k in ("实验", "探究", "选填", "填空", "观察", "装置", "表格")
            ):
                qtype = "experiment"

    if qtype in space_map:
        return float(space_map[qtype])
    return float(space_map.get("other", 15))


def _build_flow(
    paper: dict,
    items: list[dict],
    styles: dict,
    kind: str,
    content_w: float,
    content_h: float,
    pdf_cfg: dict | None = None,
) -> list:
    flow: list = []
    title_suffix = "" if kind == "student" else "（答案与解析）"
    flow.append(Paragraph(xml_escape(paper["name"] + title_suffix), styles["title"]))
    mode_label = "标准试卷" if paper.get("paper_mode") == "exam" else "练习卷"
    stu_name = (paper.get("student_name") or "").strip()
    stu_part = f"学生：{xml_escape(stu_name)} · " if stu_name else ""
    flow.append(
        Paragraph(
            f"{stu_part}{mode_label} · 共 {len(items)} 题 · {today_text()}",
            styles["subtitle"],
        )
    )

    # 卷首「薄弱点与审题提醒框」（支持开关控制是否在学生版印出）
    intro_raw = (paper.get("intro_note") or "").strip()
    show_intro = int(paper.get("show_intro_note") if paper.get("show_intro_note") is not None else 1) == 1
    if intro_raw and (show_intro or kind == "answer"):
        safe_intro = xml_escape(intro_raw).replace("\n", "<br/>")
        box_para = Paragraph(
            f"<b>【薄弱点与审题提醒】</b><br/>{safe_intro}",
            styles["intro_box"],
        )
        intro_tbl = Table([[box_para]], colWidths=[content_w])
        intro_tbl.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fffbeb")),
                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#f59e0b")),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ])
        )
        flow.append(Spacer(1, 2))
        flow.append(intro_tbl)
        flow.append(Spacer(1, 5))
    else:
        flow.append(Spacer(1, 3))

    max_img_h = content_h * 0.72
    sections = _prepare_sections(paper, items)
    show_q_src = (
        int(paper.get("show_question_source") if paper.get("show_question_source") is not None else 1) == 1
    )
    q_num = 0

    for sec_title, group in sections:
        if sec_title:
            flow.append(Paragraph(xml_escape(sec_title), styles["section"]))

        for item in group:
            q_num += 1
            q = item.get("question") or {}
            short_src = ""
            if show_q_src:
                short_src = (
                    (q.get("source_short_name") or "").strip()
                    or summarize_source_name(q.get("source_name") or "")
                )
            if short_src:
                qno_html = (
                    f"【第 {q_num} 题】"
                    f"&nbsp;&nbsp;<font size='8' color='#64748b'>（{xml_escape(short_src)}）</font>"
                )
            else:
                qno_html = f"【第 {q_num} 题】"
            blocks: list = [Paragraph(qno_html, styles["qno"])]

            drawn_q = 0
            drawn_h_pt = 0.0
            for asset in item.get("assets") or []:
                img = _image_flowable(
                    asset.get("asset_path") or "",
                    max_width=content_w,
                    max_height=max_img_h,
                    render_dpi=int(asset.get("render_dpi") or 300),
                )
                if img is not None:
                    blocks.append(img)
                    blocks.append(Spacer(1, 2))
                    drawn_h_pt += float(getattr(img, "drawHeight", 0.0) or 0.0) + 2.0
                    drawn_q += 1

            # 仅在没有题图时才回退打印纯文本题干，防止题图与文字层重复印两遍
            if drawn_q == 0:
                q_txt = (q.get("question_text") or "").strip()
                if q_txt:
                    safe_txt = xml_escape(q_txt).replace("\n", "<br/>")
                    blocks.append(Paragraph(safe_txt, styles["body"]))
                    drawn_h_pt += max(24.0, (len(q_txt) / 36.0 + 1) * 15.0)
                else:
                    blocks.append(Paragraph("（本题图片缺失）", styles["hint"]))
                    drawn_h_pt += 18.0

            trailing_space_flowable = None
            if kind == "answer":
                ans = item.get("answer") or {}
                a_text = (ans.get("answer_text") or "").strip()
                a_assets = ans.get("assets") or []

                if a_text:
                    safe_ans = xml_escape(a_text).replace("\n", "<br/>")
                    blocks.append(
                        Paragraph(f"【答案与解析】 {safe_ans}", styles["ans_label"])
                    )
                elif a_assets:
                    blocks.append(Paragraph("【答案与解析】", styles["ans_label"]))
                else:
                    blocks.append(Paragraph("【答案与解析】 暂无录入", styles["hint"]))

                for a_asset in a_assets:
                    a_img = _image_flowable(
                        a_asset.get("asset_path") or "",
                        max_width=content_w,
                        max_height=max_img_h,
                        render_dpi=int(a_asset.get("render_dpi") or 300),
                    )
                    if a_img is not None:
                        blocks.append(a_img)
                        blocks.append(Spacer(1, 2))

                blocks.append(
                    HRFlowable(
                        width="100%", thickness=0.4,
                        color=colors.HexColor("#e2e8f0"),
                        spaceBefore=3, spaceAfter=5,
                    )
                )
            else:
                # 学生版分题型自动作答留空：选填/物理实验/作图紧凑，解答/计算/综合留足书写区
                space_mm = resolve_student_answer_space_mm(q, pdf_cfg)
                space_pt = max(4.0, space_mm * mm)
                # 防止单题图片 + 留白超过单页版心引发 ReportLab LayoutError
                max_single_space = content_h * 0.48
                space_pt = min(space_pt, max_single_space)
                if drawn_h_pt + space_pt + 32.0 < content_h:
                    blocks.append(Spacer(1, space_pt))
                else:
                    # 题图本身已占大半页时，用透明无边框定高表格跟在题图后，跨页不丢空白且绝不溢出报错
                    blocks.append(Spacer(1, 4))
                    trailing_space_flowable = Table(
                        [[""]],
                        colWidths=[content_w],
                        rowHeights=[space_pt],
                    )
                    trailing_space_flowable.setStyle(
                        TableStyle([
                            ("LEFTPADDING", (0, 0), (-1, -1), 0),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                            ("TOPPADDING", (0, 0), (-1, -1), 0),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                        ])
                    )

            flow.append(KeepTogether(blocks))
            if trailing_space_flowable is not None:
                flow.append(trailing_space_flowable)

    return flow


def _hydrate_latest_meta(items: list[dict], include_answers: bool) -> None:
    """若条目入卷时题型/来源简称尚未设置或答案尚空，自动回填题库当前最新元数据与答案。"""
    src_cache: dict[str, dict | None] = {}
    for item in items:
        qid = item["question_id"]
        q_snap = item.get("question") or {}
        live_q = None
        if (q_snap.get("question_type") or UNSET_CODE) == UNSET_CODE or not (q_snap.get("subject_id") or "").strip():
            live_q = question_repo.get_question(qid)
            if live_q:
                if (q_snap.get("question_type") or UNSET_CODE) == UNSET_CODE and live_q.get("question_type"):
                    q_snap["question_type"] = live_q["question_type"]
                if not (q_snap.get("subject_id") or "").strip() and live_q.get("subject_id"):
                    q_snap["subject_id"] = live_q["subject_id"]
                if not (q_snap.get("question_text") or "").strip() and live_q.get("question_text"):
                    q_snap["question_text"] = live_q["question_text"]
                item["question"] = q_snap

        if not (q_snap.get("source_short_name") or "").strip():
            sid = str(q_snap.get("source_id") or "").strip()
            if sid:
                if sid not in src_cache:
                    src_cache[sid] = source_repo.get_source(sid)
                src_row = src_cache.get(sid) or {}
                short_v = (src_row.get("short_name") or "").strip() or summarize_source_name(
                    src_row.get("name") or q_snap.get("source_name") or ""
                )
                if short_v:
                    q_snap["source_short_name"] = short_v
                    item["question"] = q_snap
            elif (q_snap.get("source_name") or "").strip():
                q_snap["source_short_name"] = summarize_source_name(q_snap.get("source_name") or "")
                item["question"] = q_snap

        if include_answers:
            a_snap = item.get("answer") or {}
            if not (a_snap.get("answer_text") or "").strip() and not a_snap.get("assets"):
                cur = answer_service.get(qid)
                if (cur.get("answer_text") or "").strip() or cur.get("assets"):
                    item["answer"] = {
                        "answer_text": cur.get("answer_text") or "",
                        "assets": [
                            {
                                "asset_path": a["asset_path"],
                                "render_dpi": a.get("render_dpi") or 300,
                            }
                            for a in (cur.get("assets") or [])
                        ],
                    }


def generate(paper_id: str, kind: str = "student") -> ServiceResult:
    """导出学生版 (student) 或 答案解析版 (answer) PDF。"""
    if kind not in ("student", "answer"):
        return fail("输出类型只能是 student 或 answer")

    paper = paper_repo.get_paper(paper_id)
    if not paper:
        return fail("试卷不存在")
    items = paper_repo.list_items(paper_id)
    if not items:
        return fail("试卷里还没有题目，请先从题库勾选题目加入组卷")

    _hydrate_latest_meta(items, include_answers=(kind == "answer"))

    _ensure_font()
    styles = _styles()
    PAPERS_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "student" if kind == "student" else "answer"
    path = PAPERS_DIR / f"{paper_id}_{suffix}.pdf"

    mx, mt, mb = _margins()
    content_w = A4[0] - mx * 2
    content_h = A4[1] - mt - mb

    pdf_cfg = get_settings().get("pdf") or {}
    flow = _build_flow(paper, items, styles, kind, content_w, content_h, pdf_cfg=pdf_cfg)
    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=mx,
        rightMargin=mx,
        topMargin=mt,
        bottomMargin=mb,
        title=paper["name"],
        author="题库系统",
    )
    hf = _header_footer(paper, kind, mx, mt)
    try:
        doc.build(flow, onFirstPage=hf, onLaterPages=hf)
    except Exception as exc:
        path.unlink(missing_ok=True)
        return fail(f"生成 PDF 失败：{exc}")

    field = "student_pdf_path" if kind == "student" else "answer_pdf_path"
    paper_repo.update_paper(paper_id, **{field: str(path), "status": "generated"})

    # 若本试卷绑定了学生，生成 PDF 时自动将卷内题目记入该学生的做题历史（同一 paper_id 幂等不重复累加）
    stu_id = (paper.get("student_id") or "").strip()
    if stu_id:
        student_repo.record_paper_questions(
            stu_id,
            paper_id,
            str(paper.get("name") or ""),
            [str(it["question_id"]) for it in items if it.get("question_id")],
        )

    size_kb = path.stat().st_size / 1024
    label = "学生版" if kind == "student" else "答案解析版"
    return ok(
        f"已生成{label} PDF（{size_kb:.0f} KB，共 {len(items)} 题）",
        {"path": str(path), "items": len(items)},
    )
