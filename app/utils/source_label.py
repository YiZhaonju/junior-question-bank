"""试卷来源名称清洗与简短概括工具（供入库自动生成『2025鼓楼期中』式来源简称与组卷 PDF 小字标注使用）。"""
from __future__ import annotations

import re

_NOISE_PATTERNS = (
    re.compile(r"\.(?:zip|md|txt|markdown|pdf|png|jpe?g)$", re.IGNORECASE),
    re.compile(r"\s*[\(（]\d+[\)）]$"),
    re.compile(r"[\s_-]*(?:v|ver|version)\d+(?:\.\d+)*$", re.IGNORECASE),
    re.compile(
        r"[\s_-]*(?:题目包|拆解包|试题包|答案包|解析包|题目拆解包|题目拆解|题目与答案|答案解析"
        r"|questions?[_-]?pkg|questions?|answers?)$",
        re.IGNORECASE,
    ),
    re.compile(r"[\s_-]*副本$"),
)

_EXAM_TYPE_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"零模"), "零模"),
    (re.compile(r"(?:一模|第一次模拟)"), "一模"),
    (re.compile(r"(?:二模|第二次模拟)"), "二模"),
    (re.compile(r"(?:三模|第三次模拟)"), "三模"),
    (re.compile(r"中考"), "中考"),
    (re.compile(r"期中"), "期中"),
    (re.compile(r"期末"), "期末"),
    (re.compile(r"(?:第[一二三四1234]次)?月考"), "月考"),
    (re.compile(r"开学(?:考|测|检|调研)?"), "开学考"),
    (re.compile(r"寒假"), "寒假"),
    (re.compile(r"暑假"), "暑假"),
    (re.compile(r"联考"), "联考"),
    (re.compile(r"统考"), "统考"),
    (re.compile(r"调研"), "调研"),
    (re.compile(r"单元(?:测|考|检|练习)?"), "单元测"),
    (re.compile(r"(?:周测|周练)"), "周测"),
    (re.compile(r"复习"), "复习"),
)

_CUT_BEFORE_RE = re.compile(
    r"(?:"
    r"[七八九]\s*年级|[一二三四五六]\s*年级|"
    r"(?:初|高)[一二三](?:[上下]|年级)?|"
    r"[七八九][上下]|"
    r"[\(（][上下][\)）]|"
    r"第\s*[0-9一二三四五六七八九十]+\s*[章节讲课单元]|"
    r"零模|一模|二模|三模|第一次模拟|第二次模拟|第三次模拟|中考|期中|期末|"
    r"第[一二三四1234]次月考|月考|开学|寒假|暑假|联考|统考|调研|单元|周测|周练|"
    r"数学|物理|化学|英语|语文|生物|历史|道法|政治|科学"
    r")"
)


def clean_exam_title(raw_name: str) -> str:
    """剥离文件名或标题尾部常见的 `_题目包`、`-v2`、` (1)` 及外层书名号，保留干净完整试卷名。"""
    orig = (raw_name or "").strip().strip("《》").strip()
    if not orig:
        return ""
    s = orig
    for _ in range(6):
        prev = s
        for pat in _NOISE_PATTERNS:
            s = pat.sub("", s).strip().rstrip("_- ").strip()
        if s == prev:
            break
    return s or orig


def summarize_source_name(raw_name: str, max_len: int = 12) -> str:
    """将完整试卷名提炼为类似『2025鼓楼期中』的简短来源概括文字。"""
    s = clean_exam_title(raw_name)
    if not s:
        return ""

    # 剥离多卷子目录常见序号前缀，如 "01_..."、"1. ..."
    s = re.sub(r"^\d{1,2}[\s._-]+(?=\S)", "", s).strip()

    # 若本身已是人工写好的简短名称且不含省市/学年/年级/试卷套话，直接保留
    if len(s) <= 10 and not re.search(r"(?:学年|省|市|年级|试卷|试题)", s):
        return s

    # 1. 提取年份（学年取起始年，如 2025-2026学年 -> 2025）
    year = ""
    m_acad = re.search(r"(20\d{2})\s*[-—~～至/]\s*20\d{2}\s*(?:学年)?", s)
    if m_acad:
        year = m_acad.group(1)
    else:
        m_yr = re.search(r"(20\d{2})\s*(?:学年|届|年)?", s)
        if m_yr:
            year = m_yr.group(1)

    # 2. 提取考试类型（期中 / 期末 / 月考 / 一模 / 中考 等）
    exam_type = ""
    for pat, label in _EXAM_TYPE_RULES:
        if pat.search(s):
            exam_type = label
            break

    # 3. 提取区县 / 学校 / 联合体简称
    head = _CUT_BEFORE_RE.split(s, maxsplit=1)[0]
    head = re.sub(r"20\d{2}\s*[-—~～至/]\s*20\d{2}\s*(?:学年)?", "", head)
    head = re.sub(r"20\d{2}\s*(?:学年|届|年)?", "", head)
    head = head.strip(" _-·—()（）[]【】")

    # 剥离省份前缀（如 江苏省）
    head = re.sub(r"^[\u4e00-\u9fa5]{2,5}省", "", head).strip()
    # 剥离地级市前缀：若后面还有区县/学校/联合体则去掉「XX市」，若后面为空（如南京市中考）则保留「南京」
    m_city_rest = re.match(r"^[\u4e00-\u9fa5]{2,5}市(.+)$", head)
    if m_city_rest and m_city_rest.group(1).strip():
        head = m_city_rest.group(1).strip()
    else:
        m_city_only = re.match(r"^([\u4e00-\u9fa5]{2,5})市$", head)
        if m_city_only:
            head = m_city_only.group(1)

    # 区+校组合压缩（如「秦淮区钟英中学」->「秦淮钟英」）
    head = re.sub(r"^([\u4e00-\u9fa5]{2,3})[区县](?=[\u4e00-\u9fa5]{2,})", r"\1", head)
    # 剥离常见学校尾缀（保留「附中」「二十九中」等固有简称）
    stripped_school = re.sub(
        r"(?:初级中学|高级中学|完全中学|实验中学|实验学校|外国语学校|中学|学校)$",
        "",
        head,
    )
    if len(stripped_school) >= 2:
        head = stripped_school

    if head.endswith("新区") and len(head) >= 4:
        head = head[:-2]
    elif head.endswith(("区", "县")) and len(head) >= 3:
        head = head[:-1]

    head = head.strip(" _-·—()（）")

    if head and (year or exam_type):
        combined = f"{year}{head}{exam_type}"
        return combined[:max_len]
    if year and exam_type:
        return f"{year}{exam_type}"[:max_len]

    # 兜底：去掉尾部「数学试卷 / 物理试题 / 练习卷」等通用后缀后截断
    fallback = re.sub(
        r"(?:数学|物理|化学|英语|语文)?(?:拆解卷|测试卷|练习卷|模拟卷|真题卷|试卷|试题|练习|讲义)$",
        "",
        s,
    ).strip(" _-·—")
    res = fallback or s
    return res[:max_len]
