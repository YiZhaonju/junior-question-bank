"""答案文本解析：把「答案页」上的连续答案拆成 {题号: 答案}。

支持三种常见写法：

    1-5 BCADB           区间式，答案长度必须与题号跨度一致
    1.B 2.C 3.A         同行连写
    1、A（换行）2、B     分号式

纯正则，不涉及 AI、不联网、不调 OCR。解析结果一律先给用户预览，
确认后才写库——切错了看得见，不会静默污染题库。

两个必须防住的误判（都有对应测试）：
    1. 「3.5 米」不是第 3 题 —— 点号紧跟数字时跳过。
    2. 「(1)(2)」可能是大题下的小问，不是题号 —— 只有整段完全不用「1.」写法时
       才把括号式当题号，否则括号一律视为小问，跟着上一题的答案走。
"""
from __future__ import annotations

import re

# 区间式：1-5 BCADB / 1~5: BCADB / 1至5 BCADB
_RANGE_RE = re.compile(
    r"(?<![\d.])(\d{1,3})\s*[-~～—至到]\s*(\d{1,3})\s*[:：=]?\s*"
    r"([A-Za-z√×✓✗对错]{2,})"
)

# 行内序号：1. / 1、/ 1) / 1: / 1． / （1）
# 注意：这里**不吞掉**分隔符后面的空白，否则无法区分「3.5」和「2. 12」。
_TOKEN_RE = re.compile(r"(?<![\d.])(\d{1,3})\s*([.、．)）:：])")

DOTTED_SEPS = ".、．:："
BRACKETED_SEPS = ")）"

# 单个答案最多保留多少字符。解答题的答案可能好几行，但不能无限吞下去
MAX_SEGMENT_CHARS = 600

# 题号上限。真实试卷不会超过这个数，超过的多半是页码或年份误命中
MAX_NUMBER = 300


def _clean(segment: str) -> str:
    text = segment.strip()
    if len(text) > MAX_SEGMENT_CHARS:
        text = text[:MAX_SEGMENT_CHARS].rstrip() + "…"
    return text


def _expand_ranges(text: str) -> tuple[dict[int, str], list[tuple[int, int]], list[str]]:
    """先处理区间式，返回 (映射, 已消费的字符区间, 告警)。"""
    mapping: dict[int, str] = {}
    consumed: list[tuple[int, int]] = []
    warnings: list[str] = []
    for match in _RANGE_RE.finditer(text):
        start, end = int(match.group(1)), int(match.group(2))
        letters = re.sub(r"\s+", "", match.group(3))
        span = end - start + 1
        if start <= 0 or end < start:
            continue
        if span != len(letters):
            warnings.append(
                f"「{match.group(0).strip()}」题号跨度是 {span} 个，"
                f"但只给了 {len(letters)} 个答案，已跳过这一段"
            )
            continue
        for offset, char in enumerate(letters):
            mapping[start + offset] = char
        consumed.append(match.span())
    return mapping, consumed, warnings


def _blank(text: str, spans: list[tuple[int, int]]) -> str:
    if not spans:
        return text
    chars = list(text)
    for start, end in spans:
        for i in range(start, min(end, len(chars))):
            chars[i] = " "
    return "".join(chars)


def _scan(text: str) -> tuple[list[tuple[int, int, int]], list[tuple[int, int, int]]]:
    """扫出两套序号：点号式（1. / 1、）与括号式（(1) / （1））。

    返回 (点号式, 括号式)，元素均为 (题号, 正文起点, 序号起点)。
    """
    dotted: list[tuple[int, int, int]] = []
    bracketed: list[tuple[int, int, int]] = []

    for match in _TOKEN_RE.finditer(text):
        number = int(match.group(1))
        sep = match.group(2)
        if number <= 0 or number > MAX_NUMBER:
            continue
        # 「3.5 米」不是第 3 题：点号后面**紧邻**数字就跳过。
        # 有空格的情况（「2. 12」）是合法答案，不能跳。
        if sep in ".．" and match.end() < len(text) and text[match.end()].isdigit():
            continue

        start = match.start()
        if sep in BRACKETED_SEPS:
            # 把前面的开括号也算进序号范围，否则上一题的答案会带上一个孤零零的「（」
            if start > 0 and text[start - 1] in "(（":
                start -= 1
            bracketed.append((number, match.end(), start))
        else:
            dotted.append((number, match.end(), start))

    return dotted, bracketed


def _tokens(text: str) -> list[tuple[int, int, int]]:
    """选出真正当作题号的那一套序号。

    整段只要出现过「1.」这种点号写法，括号式就一律视为大题下的小问，
    跟着上一题走——否则「(1)(2)」会把一道大题拆成好几道。
    """
    dotted, bracketed = _scan(text)
    chosen = dotted if dotted else bracketed

    chosen.sort(key=lambda item: item[2])
    deduped: list[tuple[int, int, int]] = []
    last_end = -1
    for item in chosen:
        if item[2] < last_end:
            continue
        deduped.append(item)
        last_end = item[1]
    return deduped


def parse_report(text: str) -> dict:
    """解析答案块，返回 {"items": [...], "warnings": [...]}，供界面预览。"""
    if not text or not text.strip():
        return {"items": [], "warnings": []}

    range_map, consumed, warnings = _expand_ranges(text)
    remainder = _blank(text, consumed)
    tokens = _tokens(remainder)

    items: list[dict] = []
    for index, (number, body_start, _) in enumerate(tokens):
        body_end = tokens[index + 1][2] if index + 1 < len(tokens) else len(remainder)
        items.append(
            {"number": number, "answer": _clean(remainder[body_start:body_end]), "source": "逐条"}
        )
    for number in sorted(range_map):
        items.append({"number": number, "answer": range_map[number], "source": "区间"})

    items.sort(key=lambda item: item["number"])
    seen: set[int] = set()
    result: list[dict] = []
    for item in items:
        duplicate = item["number"] in seen
        seen.add(item["number"])
        result.append({**item, "duplicate": duplicate})

    if not result and not warnings:
        warnings.append("没有识别出任何题号。请确认答案是否写成「1. B」或「1-5 BCADB」这种形式。")
    return {"items": result, "warnings": warnings}


def parse_details(text: str) -> list[dict]:
    return parse_report(text)["items"]


def parse_answer_block(text: str) -> dict[int, str]:
    """解析成 {题号: 答案}。同一题号重复出现时保留第一次的结果。"""
    mapping: dict[int, str] = {}
    for item in parse_details(text):
        if item["duplicate"] or not item["answer"]:
            continue
        mapping[item["number"]] = item["answer"]
    return mapping
