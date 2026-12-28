"""试卷查找、同义词多关键词搜索与发给 Gemini 前的批量试卷预查重服务。

解决核心痛点：
1. 多关键词乱序＋年级/学年/名校简称同义词检索（例如搜 `25-26 鼓楼 初二上` 命中 `2025-2026学年…鼓楼区八年级（上）…`；搜 `东外` 命中 `东山外国语`），同时覆盖正式题库与待审核区队列；
2. 发给 Gemini 拆解前一次性拖入多份 PDF / 图片做本地秒级预查重（SHA-256 文件哈希 + PDF 首页标题嗅探 + 年份/区校/年级学期/考试类型/学科五维防误报比对）；
3. AI 拆解待审核区自动撞库提醒，避免重复入库同一套试卷。
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from app.config.defaults import UNSET_CODE
from app.repositories import ai_batch_repo, source_repo, system_repo
from app.utils.source_label import clean_exam_title, summarize_source_name

# 常见学校/联考简称等价组（每组第 1 项为标准归一词，其余为常见全称/简称变体）
_SCHOOL_ALIAS_GROUPS: tuple[tuple[str, ...], ...] = (
    ("东外", "东山外国语学校", "东山外国语"),
    ("南外", "南京外国语学校", "南京外国语"),
    ("郑外", "郑和外国语学校", "郑和外国语"),
    ("秦外", "秦淮外国语学校", "秦淮外国语"),
    ("河外", "河西外国语学校", "河西外国语"),
    ("树人", "南京师大附中树人学校", "南师附中树人学校", "南师大附中树人", "师大附中树人", "南师附中树人", "树人学校", "树人中学"),
    ("新城", "南京师大附中新城初级中学", "师大附中新城", "南师附中新城", "新城初中", "新城中学"),
    ("汇文", "金陵汇文学校", "金陵汇文", "汇文中学"),
    ("金中河西", "金陵中学河西分校", "金陵河西"),
    ("金中仙林", "金陵中学仙林分校", "金陵仙林"),
    ("二十九中", "南京二十九中", "第二十九中学", "29中"),
    ("十三中", "南京十三中", "第十三中学", "13中"),
    ("二十七中", "南京二十七中", "第二十七中学", "27中"),
    ("三十九中", "南京三十九中", "第三十九中学", "39中"),
    ("五十中", "南京五十中", "第五十中学", "50中"),
    ("钟英", "钟英中学"),
    ("求真", "求真中学", "求真教辅"),
    ("科利华", "科利华中学"),
    ("鼓楼实验", "鼓楼实验中学", "鼓实"),
    ("东南实验", "东南实验学校"),
    ("玄外", "玄武外国语学校", "玄武外国语"),
    ("育英二外", "育英第二外国语学校", "二外"),
    ("联合体", "多校联合体", "区联合体"),
)

_KNOWN_DISTRICTS: tuple[str, ...] = (
    "江北新区",
    "雨花台",
    "鼓楼",
    "玄武",
    "建邺",
    "秦淮",
    "江宁",
    "栖霞",
    "浦口",
    "六合",
    "溧水",
    "高淳",
    "工业园区",
    "姑苏",
    "吴中",
    "相城",
    "虎丘",
    "锡山",
    "惠山",
    "滨湖",
    "梁溪",
    "新吴",
)

_SUBJECT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"数学"), "math"),
    (re.compile(r"物理"), "physics"),
    (re.compile(r"化学"), "chemistry"),
    (re.compile(r"英语"), "english"),
    (re.compile(r"语文"), "chinese"),
)

_EXAM_TYPE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"零模"), "零模"),
    (re.compile(r"(?:一模|第一次模拟)"), "一模"),
    (re.compile(r"(?:二模|第二次模拟)"), "二模"),
    (re.compile(r"(?:三模|第三次模拟)"), "三模"),
    (re.compile(r"中考"), "中考"),
    (re.compile(r"期中"), "期中"),
    (re.compile(r"期末"), "期末"),
    (re.compile(r"月考"), "月考"),
    (re.compile(r"开学(?:考|测|检|调研)?"), "开学考"),
    (re.compile(r"(?:周测|周练)"), "周测"),
    (re.compile(r"单元(?:测|考|检|练习)?"), "单元测"),
    (re.compile(r"调研"), "调研"),
    (re.compile(r"联考"), "联考"),
)

_STRIP_FOR_EXACT_RE = re.compile(
    r"(?:[\s_\-—·()（）\[\]【】《》]|学生版|教师版|解析版|原卷版|原卷|空白卷|真题卷|真题|精品|word版|pdf版)+",
    re.IGNORECASE,
)


def _normalize_exact_title(raw: str) -> str:
    s = clean_exam_title(Path(raw or "").stem if (raw or "").lower().endswith(".pdf") else (raw or ""))
    s = re.sub(r"^\d{1,2}[\s._-]+(?=\S)", "", s).strip()
    return _STRIP_FOR_EXACT_RE.sub("", s).lower()


def extract_exam_features(
    name: str,
    *,
    short_name: str = "",
    subject_id: str = "",
) -> dict[str, Any]:
    """从试卷名称与简称中提取结构化五维特征（学年、年级学期、学科、考试类型/月份、区县 vs 学校）。"""
    clean = clean_exam_title(name or "")
    combined = f"{clean} {short_name or ''}".strip()

    # 1. 学年/年份归一（2025-2026 / 25-26 -> "2025"）
    acad_year = ""
    m_range4 = re.search(r"(20\d{2})\s*[-—~～至/]\s*(20\d{2})", combined)
    if m_range4:
        acad_year = m_range4.group(1)
    else:
        m_range2 = re.search(r"(?<!\d)(2\d)\s*[-—~～/]\s*(2\d)(?!\d)", combined)
        if m_range2 and int(m_range2.group(2)) in (int(m_range2.group(1)) + 1, int(m_range2.group(1))):
            acad_year = f"20{m_range2.group(1)}"
        else:
            m_single4 = re.search(r"(20\d{2})", combined)
            if m_single4:
                acad_year = m_single4.group(1)
            else:
                m_head2 = re.match(r"^(2[3-9])(?=[\u4e00-\u9fa5])", clean)
                if m_head2:
                    acad_year = f"20{m_head2.group(1)}"

    # 2. 年级与上下学期归一
    grade = ""
    if re.search(r"(?:七\s*年级|初一|七[上下]|(?<!\d)7\s*年级)", combined):
        grade = "7"
    elif re.search(r"(?:八\s*年级|初二|八[上下]|(?<!\d)8\s*年级)", combined):
        grade = "8"
    elif re.search(r"(?:九\s*年级|初三|九[上下]|(?<!\d)9\s*年级)", combined):
        grade = "9"

    sem = ""
    if re.search(r"(?:[七八九]上|初[一二三]上|[\(（]上[\)）]|上学期|上册|第一学期)", combined):
        sem = "A"
    elif re.search(r"(?:[七八九]下|初[一二三]下|[\(（]下[\)）]|下学期|下册|第二学期)", combined):
        sem = "B"

    # 3. 学科归一
    subj = subject_id if (subject_id and subject_id != UNSET_CODE) else ""
    if not subj:
        for pat, code in _SUBJECT_PATTERNS:
            if pat.search(combined):
                subj = code
                break

    # 4. 考试类型与月考月份/次序
    exam_type = ""
    for pat, label in _EXAM_TYPE_PATTERNS:
        if pat.search(combined):
            exam_type = label
            break

    exam_month = ""
    m_mon = re.search(r"(1[0-2]|[1-9])\s*月(?:份|考)?", combined)
    if m_mon:
        exam_month = m_mon.group(1)

    exam_seq = ""
    m_seq = re.search(r"第([一二三四1234])次(?:月考|调研|联考)", combined)
    if m_seq:
        seq_map = {"一": "1", "二": "2", "三": "3", "四": "4"}
        exam_seq = seq_map.get(m_seq.group(1), m_seq.group(1))

    # 5. 区分「具体学校 / 联合体」与「行政区县」
    school_core = ""
    school_aliases: list[str] = []
    for grp in _SCHOOL_ALIAS_GROUPS:
        if any(alias in combined for alias in grp):
            school_core = grp[0]
            school_aliases = list(grp)
            break

    district = ""
    for dist in _KNOWN_DISTRICTS:
        # 注意防止「鼓楼实验中学」在没有写「鼓楼区」时被误当成纯「鼓楼区统考」
        if f"{dist}区" in combined or f"{dist}县" in combined or dist == "江北新区" and "江北新区" in combined:
            district = "江北" if dist == "江北新区" else ("雨花" if dist == "雨花台" else dist)
            break
        if dist in combined and school_core != f"{dist}实验":
            district = "江北" if dist == "江北新区" else ("雨花" if dist == "雨花台" else dist)
            break

    if not district:
        m_dist = re.search(r"(?:省|市)([\u4e00-\u9fa5]{2,3})[区县]", combined)
        if m_dist:
            district = m_dist.group(1)

    # 若未命中预设名校表，通用提取「XX中学 / XX学校 / XX附中」专名作为 school_core
    if not school_core:
        tail_part = clean
        if district:
            tail_part = re.sub(rf"^.*?{re.escape(district)}[区县]?", "", tail_part, count=1)
        tail_part = re.sub(r"^.*?(?:省|市)", "", tail_part)
        m_sch = re.search(
            r"([\u4e00-\u9fa5A-Za-z0-9]{2,10}?)(?:初级中学|高级中学|完全中学|实验中学|实验学校|外国语学校|附属中学|附中|中学|学校)",
            tail_part,
        )
        if m_sch:
            cand_sch = re.sub(r"^\d{2,4}[-—~～]?\d{0,4}(?:学年|年|届)?", "", m_sch.group(1)).strip()
            if len(cand_sch) >= 2:
                school_core = cand_sch
                school_aliases = [cand_sch]

    return {
        "clean_title": clean,
        "exact_key": _normalize_exact_title(clean),
        "short_summary": short_name.strip() or summarize_source_name(clean),
        "acad_year": acad_year,
        "grade": grade,
        "sem": sem,
        "subject": subj,
        "exam_type": exam_type,
        "exam_month": exam_month,
        "exam_seq": exam_seq,
        "district": district,
        "school_core": school_core,
        "school_aliases": school_aliases,
    }


def _build_search_corpus(record: dict, feat: dict[str, Any], subj_names: dict[str, str]) -> str:
    """构建带学年/年级/学校简称同义词扩展的检索文本串。"""
    parts: list[str] = [
        str(record.get("name") or ""),
        str(record.get("short_name") or ""),
        str(record.get("source_id") or ""),
        str(record.get("batch_id") or ""),
        feat.get("short_summary") or "",
    ]
    subj = feat.get("subject") or ""
    if subj and subj in subj_names:
        parts.append(subj_names[subj])

    yr = feat.get("acad_year") or ""
    if yr and len(yr) == 4 and yr.isdigit():
        nxt = str(int(yr) + 1)
        parts.extend([yr, f"{yr}-{nxt}", f"{yr[2:]}-{nxt[2:]}"])

    g = feat.get("grade") or ""
    sem = feat.get("sem") or ""
    if g == "7":
        parts.extend(["七年级", "初一", "7年级"])
        if sem == "A":
            parts.extend(["七上", "初一上", "七年级上"])
        elif sem == "B":
            parts.extend(["七下", "初一下", "七年级下"])
    elif g == "8":
        parts.extend(["八年级", "初二", "8年级"])
        if sem == "A":
            parts.extend(["八上", "初二上", "八年级上"])
        elif sem == "B":
            parts.extend(["八下", "初二下", "八年级下"])
    elif g == "9":
        parts.extend(["九年级", "初三", "9年级"])
        if sem == "A":
            parts.extend(["九上", "初三上", "九年级上"])
        elif sem == "B":
            parts.extend(["九下", "初三下", "九年级下"])

    if feat.get("school_aliases"):
        parts.extend(feat["school_aliases"])
    if feat.get("district"):
        parts.append(feat["district"])
    if feat.get("exam_month"):
        parts.append(f"{feat['exam_month']}月")

    return " ".join(parts).lower()


def exam_similarity_score(cand_feat: dict[str, Any], exist_feat: dict[str, Any]) -> float:
    """计算两份试卷是否为『同一套考卷的不同命名』（含严格的跨年/跨科/跨校/跨年级防误报校验）。"""
    if cand_feat["exact_key"] and cand_feat["exact_key"] == exist_feat["exact_key"]:
        return 1.0

    # 1. 硬冲突一票否决（杜绝把去年同区卷、同区不同科、区统考与区属某中学混为一谈）
    if cand_feat["acad_year"] and exist_feat["acad_year"] and cand_feat["acad_year"] != exist_feat["acad_year"]:
        return 0.0
    if cand_feat["subject"] and exist_feat["subject"] and cand_feat["subject"] != exist_feat["subject"]:
        return 0.0
    if cand_feat["grade"] and exist_feat["grade"] and cand_feat["grade"] != exist_feat["grade"]:
        return 0.0
    if cand_feat["sem"] and exist_feat["sem"] and cand_feat["sem"] != exist_feat["sem"]:
        return 0.0
    if cand_feat["exam_type"] and exist_feat["exam_type"] and cand_feat["exam_type"] != exist_feat["exam_type"]:
        return 0.0
    if cand_feat["exam_type"] == "月考" and exist_feat["exam_type"] == "月考":
        if cand_feat["exam_month"] and exist_feat["exam_month"] and cand_feat["exam_month"] != exist_feat["exam_month"]:
            return 0.0
        if cand_feat["exam_seq"] and exist_feat["exam_seq"] and cand_feat["exam_seq"] != exist_feat["exam_seq"]:
            return 0.0

    # 2. 学校 vs 区县主体一致性校验
    c_sch, e_sch = cand_feat["school_core"], exist_feat["school_core"]
    c_dist, e_dist = cand_feat["district"], exist_feat["district"]

    if bool(c_sch) != bool(e_sch):
        # 一方明确是某所学校（如鼓楼区求真中学），另一方是纯区统考（如鼓楼区期末） -> 绝不混同
        return 0.0

    entity_matched = False
    if c_sch and e_sch:
        if c_sch == e_sch or c_sch in e_sch or e_sch in c_sch:
            entity_matched = True
        else:
            return 0.0
    elif c_dist and e_dist:
        if c_dist == e_dist:
            entity_matched = True
        else:
            return 0.0

    if not entity_matched:
        return 0.0

    # 3. 主体一致且无任何维度冲突时，累加确认维度得分
    score = 0.45  # 区/校主体完全吻合基础分
    if cand_feat["exam_type"] and cand_feat["exam_type"] == exist_feat["exam_type"]:
        score += 0.22
    if cand_feat["acad_year"] and cand_feat["acad_year"] == exist_feat["acad_year"]:
        score += 0.15
    if cand_feat["grade"] and cand_feat["grade"] == exist_feat["grade"]:
        score += 0.10
    if cand_feat["sem"] and cand_feat["sem"] == exist_feat["sem"]:
        score += 0.04
    if cand_feat["subject"] and cand_feat["subject"] == exist_feat["subject"]:
        score += 0.04

    return round(min(0.98, score), 3)


def _collect_all_bank_exam_records() -> list[dict[str, Any]]:
    """汇总正式题库（含草稿 PDF）与 AI 待审核区尚未入库的全部试卷记录。"""
    subj_names = {s["subject_id"]: s["name"] for s in system_repo.list_subjects()}
    records: list[dict[str, Any]] = []

    # 1. sources 表中的全部非归档试卷
    for s in source_repo.list_sources(limit=1000):
        q_cnt = int(s.get("question_count") or 0)
        a_cnt = int(s.get("answered_count") or 0)
        dom_sub = s.get("dominant_subject_id") or ""
        feat = extract_exam_features(
            s.get("name") or "",
            short_name=s.get("short_name") or "",
            subject_id=dom_sub,
        )
        eff_sub = feat["subject"] or dom_sub or UNSET_CODE
        rec = {
            "record_kind": "confirmed_source" if q_cnt > 0 else "draft_source",
            "source_id": s["source_id"],
            "batch_id": "",
            "name": s.get("name") or "",
            "short_name": s.get("short_name") or feat["short_summary"],
            "subject_id": eff_sub,
            "subject_name": subj_names.get(eff_sub, ""),
            "import_mode": s.get("import_mode") or "single_qa",
            "question_count": q_cnt,
            "answered_count": a_cnt,
            "has_draft": bool(s.get("has_draft")),
            "file_hash": s.get("file_hash") or "",
            "import_time": s.get("import_time") or "",
            "_features": feat,
        }
        rec["_corpus"] = _build_search_corpus(rec, feat, subj_names)
        records.append(rec)

    # 2. ai_import_batches 表中处于 pending 状态的新试卷批次
    for b in ai_batch_repo.list_batches(include_committed=False, include_archived=False, limit=200):
        if b.get("batch_mode") != "new_exam":
            continue
        items = b.get("items") or []
        exams = b.get("exams") or [
            {
                "exam_key": "exam_1",
                "source_name": b.get("source_name") or "",
                "short_name": summarize_source_name(b.get("source_name") or ""),
                "subject_id": b.get("subject_id") or UNSET_CODE,
            }
        ]
        for em in exams:
            # 若该子卷已部分或全部入库生成了正式 source_id，上面 sources 已收录，不重复展示
            if em.get("committed_source_id"):
                continue
            ekey = em.get("exam_key") or "exam_1"
            e_items = [it for it in items if (it.get("exam_key") or "exam_1") == ekey]
            if not e_items and len(exams) > 1:
                continue
            ename = em.get("source_name") or b.get("source_name") or ""
            eshort = em.get("short_name") or summarize_source_name(ename)
            esub = em.get("subject_id") or b.get("subject_id") or UNSET_CODE
            feat = extract_exam_features(ename, short_name=eshort, subject_id=esub)
            eff_sub = feat["subject"] or (esub if esub != UNSET_CODE else UNSET_CODE)
            ans_cnt = sum(1 for it in e_items if it.get("has_answer"))
            rec = {
                "record_kind": "pending_ai_batch",
                "source_id": "",
                "batch_id": b["batch_id"],
                "exam_key": ekey,
                "name": ename,
                "short_name": eshort,
                "subject_id": eff_sub,
                "subject_name": subj_names.get(eff_sub, ""),
                "import_mode": "ai_pending",
                "question_count": len(e_items),
                "answered_count": ans_cnt,
                "has_draft": True,
                "file_hash": "",
                "import_time": b.get("created_at") or "",
                "_features": feat,
            }
            rec["_corpus"] = _build_search_corpus(rec, feat, subj_names)
            records.append(rec)

    return records


def _strip_private(rec: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in rec.items() if not k.startswith("_")}


def search_all_exams(
    query: str = "",
    *,
    subject_id: str = "",
    limit: int = 100,
) -> list[dict[str, Any]]:
    """支持空格多关键词乱序与同义词（如 `25-26 鼓楼 初二上`、`东外 12月`）检索全部已导入与待审核试卷。"""
    records = _collect_all_bank_exam_records()
    tokens = [
        t.strip().lower()
        for t in re.split(r"[\s,，、;/｜|]+", (query or "").strip())
        if t.strip()
    ]
    subj_filter = subject_id if (subject_id and subject_id != UNSET_CODE) else ""

    matched: list[dict[str, Any]] = []
    for rec in records:
        if subj_filter and rec.get("subject_id") not in (subj_filter, UNSET_CODE, ""):
            continue
        if tokens and not all(tok in rec["_corpus"] for tok in tokens):
            continue
        matched.append(_strip_private(rec))
        if len(matched) >= limit:
            break
    return matched


def _peek_pdf_header_title(pdf_bytes: bytes) -> str:
    """对文件名不含有效信息的扫描/转发 PDF（如 `扫描件01.pdf`），尝试读取首页前 6 行文字嗅探真实卷头。"""
    if not pdf_bytes or not pdf_bytes.startswith(b"%PDF"):
        return ""
    try:
        import pymupdf

        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
            if doc.page_count == 0:
                return ""
            txt = doc[0].get_text("text") or ""
    except Exception:
        return ""

    for line in txt.splitlines()[:8]:
        s = line.strip()
        if len(s) >= 8 and any(k in s for k in ("试卷", "试题", "期中", "期末", "月考", "调研", "模拟", "联考")):
            return s[:120]
    return ""


def check_title_against_bank(
    exam_name: str,
    *,
    short_name: str = "",
    subject_id: str = "",
    file_bytes: bytes | None = None,
    exclude_source_id: str = "",
    exclude_batch_id: str = "",
) -> dict[str, Any]:
    """检查单份候选试卷在当前题库与待审核区中的撞库状态。

    返回 status 取值：
      - `exact_imported`：题库已正式入库过（同文件 SHA-256 或完全同名）
      - `similar_imported`：题库已有高度吻合的同卷异名试卷
      - `pending_review`：已在待审核区/框选草稿中，尚未确认入库
      - `new`：全新未导入
    """
    records = _collect_all_bank_exam_records()
    cand_hash = hashlib.sha256(file_bytes).hexdigest() if file_bytes else ""

    cand_feat = extract_exam_features(exam_name, short_name=short_name, subject_id=subject_id)
    # 若文件名极度模糊（既无区县也无学校），且提供了 PDF 字节，尝试用首页标题增强识别
    if file_bytes and not cand_feat["district"] and not cand_feat["school_core"]:
        header_title = _peek_pdf_header_title(file_bytes)
        if header_title:
            header_feat = extract_exam_features(header_title, subject_id=subject_id)
            if header_feat["district"] or header_feat["school_core"]:
                cand_feat = header_feat

    exact_confirmed: list[dict[str, Any]] = []
    similar_confirmed: list[dict[str, Any]] = []
    pending_hits: list[dict[str, Any]] = []

    for rec in records:
        if exclude_source_id and rec.get("source_id") == exclude_source_id:
            continue
        if exclude_batch_id and rec.get("batch_id") == exclude_batch_id:
            continue

        is_hash_match = bool(cand_hash and rec.get("file_hash") and cand_hash == rec["file_hash"])
        sim = 1.0 if is_hash_match else exam_similarity_score(cand_feat, rec["_features"])

        if sim < 0.72:
            continue

        item_out = {
            **_strip_private(rec),
            "similarity": sim,
            "match_type": "hash" if is_hash_match else ("exact_name" if sim >= 0.999 else "semantic"),
        }
        if rec["record_kind"] == "confirmed_source":
            if sim >= 0.999:
                exact_confirmed.append(item_out)
            else:
                similar_confirmed.append(item_out)
        else:
            pending_hits.append(item_out)

    exact_confirmed.sort(key=lambda x: (-float(x["similarity"]), -int(x["question_count"])))
    similar_confirmed.sort(key=lambda x: (-float(x["similarity"]), -int(x["question_count"])))
    pending_hits.sort(key=lambda x: (-float(x["similarity"]), -int(x["question_count"])))

    if exact_confirmed:
        return {
            "status": "exact_imported",
            "matches": exact_confirmed + similar_confirmed[:2],
        }
    if similar_confirmed:
        return {
            "status": "similar_imported",
            "matches": similar_confirmed[:3],
        }
    if pending_hits:
        return {
            "status": "pending_review",
            "matches": pending_hits[:3],
        }
    return {
        "status": "new",
        "matches": [],
    }


def precheck_candidate_exams(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """对准备发给 Gemini 的一批文件（`[{"filename": ..., "data": ...}]`）批量预查重。"""
    results: list[dict[str, Any]] = []
    for cand in candidates or []:
        fname = str(cand.get("filename") or cand.get("name") or "").strip()
        if not fname:
            continue
        raw_bytes = cand.get("data")
        check = check_title_against_bank(
            fname,
            file_bytes=raw_bytes if isinstance(raw_bytes, (bytes, bytearray)) else None,
        )
        results.append({
            "filename": fname,
            "clean_title": clean_exam_title(fname),
            "status": check["status"],
            "matches": check["matches"],
        })
    return results
