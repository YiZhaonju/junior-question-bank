"""版面切分：基于 PDF 文字层、矢量图形与图片外框的确定性几何切题引擎（无本地 OCR / AI）。

核心能力：
1. 识别行首题号（1. / 1．/ 1、/ 1) / 1） / 【1】 / 第1题 / 例1 / 变1）及讲义彩色胶囊题号徽章；
2. 跨页重复页眉页脚几何指纹自动剥离（消除页眉机构 Logo、广告横幅、双行页脚电话与微缩水印）；
3. 自动剥离大题标题、讲义【模块/考点/课后巩固】分节栏及双虚线围合的知识梳理框；
4. 支持同页 y 区间裁剪与答案区「【答案】」起点精修（避免重印题干导致答案卷题干重复）；
5. 旋转页统一乘以 page.rotation_matrix，保证与显示坐标系（PDF point）严格一致。
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from app.config.paths import from_rel
from app.repositories import page_repo, source_repo
from app.services import pdf_service
from app.services.result import ServiceResult, fail, ok
from app.utils.images import open_image

# 标准行首题号：支持 1. / 1．/ 1、/ 1) / 1） / 【1】 / 第1题
# 半角句点后紧跟数字（如 3.5）按小数排除；全角点（如 14．2024年）正常识别为题号。
QUESTION_NO_RE = re.compile(
    r"^(?:"
    r"(?P<no>\d{1,3})\s*(?:[．、）]|(?:\.|[)])(?!\d))"
    r"|【\s*(?P<no2>\d{1,3})\s*】"
    r"|第\s*(?P<no3>\d{1,3})\s*题"
    r")"
)

# 讲义前缀题号：支持 例1 / 例 1 / 变1 / 变式 2 / 练1 / 练习 2
PREFIX_QUESTION_NO_RE = re.compile(
    r"^(?:例题?|变式|变|练习|练)\s*(?P<no>\d{1,3})(?:\s*[.．、:：)）]|\s+|$)"
)

# 中文大题分节标题：一、选择题 / 二．填空题 / 一 例题精讲 / 二 课后巩固 / 第一部分
CN_SECTION_RE = re.compile(
    r"^(?:[一二三四五六七八九十]{1,3}\s*[、.．]\s*"
    r"|[一二三四五六七八九十]{1,3}\s+(?:例题|课后|基础|综合|实验|选择|填空|解答|计算|作图|探究|阅读|应用)"
    r"|[(（][一二三四五六七八九十]{1,3}[)）]\s*"
    r"|第[一二三四五六七八九十]{1,3}(?:部分|卷|节))"
)

# 讲义模块/考点/巩固分节标题
MODULE_SECTION_RE = re.compile(
    r"^(?:"
    r"【\s*(?:模块|考点|专题|题型|类型|知识点?|课后巩固|课后练习|课后作业|随堂练习|基础过关|能力提升|巩固练习|例题精讲|典型例题|课堂练习|当堂检测)[^】]*】"
    r"|(?:考点|模块|专题)\s*[0-9０-９一二三四五六七八九十]+"
    r"|(?:例题精讲|课后巩固|课后练习|课后作业|随堂检测|当堂检测|知识梳理|知识点梳理)$"
    r")"
)

SECTION_NOTE_RE = re.compile(
    r"^(?:[(（]?\s*(?:本大题|本题共|每小题|共\s*\d+\s*小题)"
    r"|(?:总分|满分|时间|考试时间)\s*[:：])"
)

DASH_DIVIDER_RE = re.compile(r"^[-—_─═=]{5,}$")

RESTART_HEADER_RE = re.compile(
    r"^(?:"
    r"【\s*(?:模块|考点|专题|题型|课后巩固|课后练习|课后作业|随堂练习|基础过关|能力提升|巩固练习|例题精讲|当堂检测)[^】]*】"
    r"|(?:考点|模块|专题)\s*[0-9０-９一二三四五六七八九十]+"
    r"|(?:[一二三四五六七八九十]{1,3}\s*[、.．\s]\s*)?(?:例题精讲|课后巩固|课后练习|课后作业|随堂练习|巩固练习)$"
    r"|第[一二三四五六七八九十]{1,3}卷"
    r")"
)

# 答案区大标题与单题答案起点标记
ANSWER_TITLE_RE = re.compile(
    r"参考答案与试题解析|参考答案及解析|试题解析|答案与解析|参考答案|标准答案"
)
ANSWER_MARKER_RE = re.compile(r"^【\s*(?:答案|解答)\s*】")

# 页眉页脚常见噪声文字
HEADER_NOISE_RE = re.compile(
    r"(?:第\s*\d+\s*页|共\s*\d+\s*页|姓名\s*[:：_]|班级\s*[:：_]|考号\s*[:：_]|"
    r"座位号|准考证号|密封线内不要答题|装订线|公众号|微信|咨询电话|客服热线|"
    r"资料分享|升学政策|学科网|版权所有)"
)
FOOTER_NOISE_RE = re.compile(
    r"^(?:第\s*\d+\s*页(?:\s*[/／·共]\s*[第共]?\s*\d+\s*页)?|"
    r"[-—–.]\s*\d{1,3}\s*[-—–.]|"
    r"\d{1,3}\s*/\s*\d{1,3}|"
    r"Page\s*\d+|"
    r"\d{1,3})$",
    re.IGNORECASE,
)

# 讲义页面是否含真实题目的特征词（用于区分纯知识梳理表与练习题页）
QUESTION_CUE_RE = re.compile(
    r"(?:[A-D]\s*[.．、]|[(（]\s*[)）]|_{2,}|[？?]|"
    r"求证|求\s*[a-zA-Z0-9\u4e00-\u9fff]|如图|已知|选填|填空|取值范围|解[:：]|【答案】|【解答】)"
)

LEFT_RATIO = 0.22
HEADER_ZONE_RATIO = 0.095
FOOTER_ZONE_RATIO = 0.905
REPEAT_TOP_RATIO = 0.13
REPEAT_BOTTOM_RATIO = 0.89
PAD_PT = 4.5
X_PAD_PT = 8.0
MIN_GAP_PT = 14.0
GAP_RATIO = 0.018
MIN_QUESTION_PT = 16.0
MIN_LEADING_PT = 8.0
MIN_ANCHORS = 2
MAX_REGIONS = 80
LIGHT_TEXT = 210
MIN_FONT_PT = 3.5
BACKGROUND_AREA = 0.85
INK_DARK = 240
INK_MERGE_PX = 6

_MARGIN_SIG_CACHE: dict[tuple[str, int], set[tuple]] = {}


class LayoutError(Exception):
    """版面分析错误，message 直接面向用户。"""


@dataclass(frozen=True)
class ContentBox:
    x0: float
    y0: float
    x1: float
    y1: float
    kind: str          # text / draw / image / ink
    text: str = ""
    size: float = 0.0
    filled: bool = False

    @property
    def center_y(self) -> float:
        return (self.y0 + self.y1) / 2


@dataclass(frozen=True)
class AnchorPoint:
    y: float
    number: int
    kind: str = "std"          # std / badge
    section_reset: bool = False


def match_anchor_token(text: str) -> tuple[int, str] | None:
    s = (text or "").strip()
    if not s:
        return None
    m = QUESTION_NO_RE.match(s)
    if m:
        raw = m.group("no") or m.group("no2") or m.group("no3")
        if raw:
            val = int(raw)
            if 1 <= val <= 300:
                return val, "std"
    pm = PREFIX_QUESTION_NO_RE.match(s)
    if pm:
        val = int(pm.group("no"))
        if 1 <= val <= 300:
            return val, "badge"
    return None


def match_question_no(text: str) -> int | None:
    tok = match_anchor_token(text)
    return tok[0] if tok else None


def is_section_header(text: str) -> bool:
    s = (text or "").strip()
    if not s:
        return False
    return bool(
        CN_SECTION_RE.match(s)
        or MODULE_SECTION_RE.match(s)
        or SECTION_NOTE_RE.match(s)
        or DASH_DIVIDER_RE.match(s)
    )


def is_restart_section_header(text: str) -> bool:
    s = (text or "").strip()
    if not s:
        return False
    return bool(RESTART_HEADER_RE.match(s))


def page_has_question_cues(text: str) -> bool:
    return bool(QUESTION_CUE_RE.search(text or ""))


def _resolve_file(source: dict) -> Path:
    for key in ("processed_path", "original_path"):
        rel = source.get(key)
        if rel:
            p = from_rel(rel)
            if p and p.exists():
                return p
    raise LayoutError("来源文件已丢失，无法分析版面")


def _clip(
    x0: float, y0: float, x1: float, y1: float, width: float, height: float
) -> tuple[float, float, float, float] | None:
    x0 = max(0.0, min(width, float(x0)))
    x1 = max(0.0, min(width, float(x1)))
    y0 = max(0.0, min(height, float(y0)))
    y1 = max(0.0, min(height, float(y1)))
    if x1 - x0 < 1.2 or y1 - y0 < 1.2:
        return None
    return x0, y0, x1, y1


def _clip_draw(
    x0: float, y0: float, x1: float, y1: float, width: float, height: float
) -> tuple[float, float, float, float] | None:
    x0 = max(0.0, min(width, float(x0)))
    x1 = max(0.0, min(width, float(x1)))
    y0 = max(0.0, min(height, float(y0)))
    y1 = max(0.0, min(height, float(y1)))
    # 允许水平/垂直细线段保留，过滤极小噪点
    if x1 - x0 < 1.2 and y1 - y0 < 1.2:
        return None
    if y1 - y0 < 0.8:
        y1 = min(height, y0 + 1.0)
    if x1 - x0 < 0.8:
        x1 = min(width, x0 + 1.0)
    return x0, y0, x1, y1


def _is_light_span(span: dict) -> bool:
    try:
        color = int(span.get("color", 0))
    except (TypeError, ValueError):
        return False
    r = (color >> 16) & 0xFF
    g = (color >> 8) & 0xFF
    b = color & 0xFF
    return r > LIGHT_TEXT and g > LIGHT_TEXT and b > LIGHT_TEXT


def _is_nonwhite_fill(fill) -> bool:
    if not fill or not isinstance(fill, (tuple, list)) or len(fill) < 3:
        return False
    try:
        return not (float(fill[0]) > 0.94 and float(fill[1]) > 0.94 and float(fill[2]) > 0.94)
    except (TypeError, ValueError):
        return False


def _text_boxes(page: pymupdf.Page, matrix, width: float, height: float) -> list[ContentBox]:
    try:
        data = page.get_text("dict")
    except Exception:
        return []
    boxes: list[ContentBox] = []
    for block in data.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            text = "".join(str(s.get("text", "")) for s in spans).strip()
            if not text or not spans:
                continue
            size = max(float(s.get("size") or 0) for s in spans)
            if size > 0 and size < MIN_FONT_PT:
                continue
            if all(_is_light_span(s) for s in spans):
                continue
            try:
                rect = pymupdf.Rect(line["bbox"]) * matrix
            except Exception:
                continue
            clipped = _clip(rect.x0, rect.y0, rect.x1, rect.y1, width, height)
            if clipped:
                boxes.append(ContentBox(*clipped, kind="text", text=text, size=size))
    return boxes


def _draw_boxes(page: pymupdf.Page, matrix, width: float, height: float) -> list[ContentBox]:
    try:
        drawings = page.get_drawings()
    except Exception:
        return []
    page_area = width * height
    boxes: list[ContentBox] = []
    for item in drawings:
        raw = item.get("rect")
        if raw is None:
            continue
        try:
            rect = pymupdf.Rect(raw) * matrix
        except Exception:
            continue
        clipped = _clip_draw(rect.x0, rect.y0, rect.x1, rect.y1, width, height)
        if not clipped:
            continue
        area = (clipped[2] - clipped[0]) * (clipped[3] - clipped[1])
        if page_area > 0 and area > page_area * BACKGROUND_AREA:
            continue
        filled = _is_nonwhite_fill(item.get("fill"))
        # 白色底框（用于覆盖背景的纯白矩形且无描边）不计入有效笔迹
        if item.get("fill") is not None and not filled and item.get("color") is None:
            continue
        boxes.append(ContentBox(*clipped, kind="draw", filled=filled))
    return boxes


def _image_boxes(page: pymupdf.Page, matrix, width: float, height: float) -> list[ContentBox]:
    try:
        infos = page.get_image_info()
    except Exception:
        return []
    page_area = width * height
    boxes: list[ContentBox] = []
    for info in infos:
        raw = info.get("bbox")
        if not raw:
            continue
        try:
            rect = pymupdf.Rect(raw) * matrix
        except Exception:
            continue
        clipped = _clip(rect.x0, rect.y0, rect.x1, rect.y1, width, height)
        if not clipped:
            continue
        area = (clipped[2] - clipped[0]) * (clipped[3] - clipped[1])
        if page_area > 0 and area > page_area * BACKGROUND_AREA:
            continue
        boxes.append(ContentBox(*clipped, kind="image"))
    return boxes


def _margin_sig(b: ContentBox, height: float) -> tuple | None:
    in_top = b.y1 <= height * REPEAT_TOP_RATIO
    in_bottom = b.y0 >= height * REPEAT_BOTTOM_RATIO
    if not (in_top or in_bottom):
        return None
    zone = "T" if in_top else "B"
    if b.kind == "image":
        if (b.y1 - b.y0) > height * 0.12:
            return None
        return (zone, "img", round(b.x0 / 6), round(b.y0 / 6), round(b.x1 / 6), round(b.y1 / 6))
    if b.kind == "draw":
        bw, bh = b.x1 - b.x0, b.y1 - b.y0
        if bh > height * 0.08:
            return None
        # 左侧彩色胶囊例题/变式题号徽章不视为重复页眉装饰
        if b.filled and 18.0 <= bw <= 46.0 and 10.0 <= bh <= 24.0 and b.x0 <= 90.0:
            return None
        return (zone, "draw", round(b.x0 / 6), round(b.y0 / 6), round(b.x1 / 6), round(b.y1 / 6))
    if b.kind == "text":
        if match_question_no(b.text) is not None or ANSWER_TITLE_RE.search(b.text):
            return None
        if is_section_header(b.text):
            return None
        norm = re.sub(r"\d+", "#", re.sub(r"\s+", "", b.text.strip()))[:24]
        if not norm:
            return None
        if zone == "T" and norm == "#" and b.y0 > height * 0.06:
            return None
        return (zone, "text", round(b.y0 / 6), round(b.y1 / 6), norm)
    return None


def _repeated_margin_signatures(path: Path) -> set[tuple]:
    """跨页扫描重复出现的页眉/页脚元素（机构 Logo、页眉横幅、电话与页码），按文件指纹缓存。"""
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        mtime = 0
    cache_key = (str(path), mtime)
    if cache_key in _MARGIN_SIG_CACHE:
        return _MARGIN_SIG_CACHE[cache_key]

    repeated: set[tuple] = set()
    doc = pdf_service.open_document(path)
    try:
        total = doc.page_count
        if total >= 3:
            counts: Counter[tuple] = Counter()
            for idx in range(total):
                p = doc[idx]
                w, h = pdf_service.page_size(p)
                mat = p.rotation_matrix
                p_boxes = (
                    _text_boxes(p, mat, w, h)
                    + _draw_boxes(p, mat, w, h)
                    + _image_boxes(p, mat, w, h)
                )
                seen_on_page: set[tuple] = set()
                for b in p_boxes:
                    sig = _margin_sig(b, h)
                    if sig is not None:
                        seen_on_page.add(sig)
                for sig in seen_on_page:
                    counts[sig] += 1
            min_hits = max(3, min(5, (total + 1) // 2))
            repeated = {sig for sig, cnt in counts.items() if cnt >= min_hits}
    finally:
        doc.close()

    if len(_MARGIN_SIG_CACHE) >= 32:
        _MARGIN_SIG_CACHE.clear()
    _MARGIN_SIG_CACHE[cache_key] = repeated
    return repeated


def _pdf_boxes(path: Path, page_row: dict) -> list[ContentBox]:
    width = float(page_row.get("width_pt") or 0)
    height = float(page_row.get("height_pt") or 0)
    doc = pdf_service.open_document(path)
    try:
        index = int(page_row.get("page_number") or 1) - 1
        if index < 0 or index >= doc.page_count:
            raise LayoutError(f"页码超出范围：第 {index + 1} 页")
        target = doc[index]
        rotation = int(page_row.get("rotation") or 0) % 360
        if rotation:
            target.set_rotation(rotation)
        matrix = target.rotation_matrix
        return (
            _text_boxes(target, matrix, width, height)
            + _draw_boxes(target, matrix, width, height)
            + _image_boxes(target, matrix, width, height)
        )
    finally:
        doc.close()


def _filter_header_footer(
    boxes: list[ContentBox],
    width: float,
    height: float,
    repeated_sigs: set[tuple] | None = None,
) -> list[ContentBox]:
    """精准剥离跨页重复页眉页脚、页码与装订线提示，不误伤靠近边缘的正常题干。"""
    header_y = height * HEADER_ZONE_RATIO
    footer_y = height * FOOTER_ZONE_RATIO
    reps = repeated_sigs or set()
    kept: list[ContentBox] = []

    for b in boxes:
        if reps:
            sig = _margin_sig(b, height)
            if sig is not None and sig in reps:
                continue

        # 左侧/右侧竖排密封线或装订线（窄且纵跨大半页）
        if (b.x1 <= width * 0.08 or b.x0 >= width * 0.94) and (b.y1 - b.y0) > height * 0.35:
            continue

        # 顶部页眉带
        if b.y1 <= header_y:
            if b.kind == "text":
                if match_question_no(b.text) is not None or ANSWER_TITLE_RE.search(b.text):
                    kept.append(b)
                    continue
                if is_section_header(b.text):
                    kept.append(b)
                    continue
                if HEADER_NOISE_RE.search(b.text) or b.size <= 9.5:
                    continue
            elif b.kind == "draw" and (b.y1 - b.y0) <= 4.0 and (b.x1 - b.x0) >= width * 0.4:
                continue

        # 底部页脚带
        if b.y0 >= footer_y:
            if b.kind == "text":
                if match_question_no(b.text) is not None:
                    kept.append(b)
                    continue
                if FOOTER_NOISE_RE.match(b.text.strip()) or HEADER_NOISE_RE.search(b.text):
                    continue
            elif b.kind == "draw" and (b.y1 - b.y0) <= 4.0 and (b.x1 - b.x0) >= width * 0.4:
                continue

        kept.append(b)
    return kept


def _strip_module_knowledge_box(boxes: list[ContentBox]) -> tuple[list[ContentBox], list[float]]:
    """剥离讲义中「【模块X】 + 上虚线 + 知识梳理要点 + 下虚线」围合的非题目知识框。"""
    mod_headers = [
        b for b in boxes
        if b.kind == "text" and MODULE_SECTION_RE.match(b.text.strip())
    ]
    dashes = sorted(
        (b for b in boxes if b.kind == "text" and DASH_DIVIDER_RE.match(b.text.strip())),
        key=lambda item: item.y0,
    )
    if not mod_headers or len(dashes) < 2:
        return boxes, []

    extra_restarts: list[float] = []
    drop_intervals: list[tuple[float, float]] = []
    for mh in mod_headers:
        sub_dashes = [d for d in dashes if d.y0 >= mh.y0 - 4.0]
        if len(sub_dashes) < 2:
            continue
        d1, d2 = sub_dashes[0], sub_dashes[1]
        if d2.y0 - d1.y1 < 36.0:
            continue
        mid_texts = [
            b.text for b in boxes
            if b.kind == "text" and d1.y1 < b.center_y < d2.y0
        ]
        if any(ANSWER_MARKER_RE.search(t) or "【解析】" in t for t in mid_texts):
            continue
        drop_intervals.append((mh.y0 - 3.0, d2.y1 + 2.0))
        extra_restarts.append(float(d2.y1))

    if not drop_intervals:
        return boxes, []

    kept = [
        b for b in boxes
        if not any(lo <= b.center_y <= hi for lo, hi in drop_intervals)
    ]
    return kept, extra_restarts


def find_answer_title_split(source: dict, page_row: dict) -> float | None:
    """若本页出现明确的「参考答案」类分界标题，返回其顶部 y0 坐标（PDF point）。"""
    try:
        path = _resolve_file(source)
        boxes = _pdf_boxes(path, page_row)
    except Exception:
        return None
    for b in sorted(boxes, key=lambda item: (item.y0, item.x0)):
        if b.kind != "text":
            continue
        txt = b.text.strip()
        if len(txt) <= 28 and ANSWER_TITLE_RE.search(txt):
            return float(b.y0)
    return None


def trim_region_to_answer_marker(
    source: dict,
    page_row: dict,
    rect: dict,
    *,
    require_below_top: bool = True,
) -> tuple[dict | None, bool]:
    """若答案框内存在独立行首「【答案】」，将框顶精修至「【答案】」所在行，剔除重印的原题干。

    返回 (trimmed_rect, found_marker)。
    """
    try:
        path = _resolve_file(source)
        reps = _repeated_margin_signatures(path)
        width = float(page_row.get("width_pt") or 0)
        height = float(page_row.get("height_pt") or 0)
        boxes = _filter_header_footer(_pdf_boxes(path, page_row), width, height, reps)
    except Exception:
        return rect, False

    ry0 = float(rect["y0"])
    ry1 = float(rect["y1"])
    min_marker_y = ry0 + 10.0 if require_below_top else ry0 - 4.0

    markers = [
        b for b in boxes
        if b.kind == "text"
        and b.x0 <= width * LEFT_RATIO
        and min_marker_y <= b.y0 <= ry1 - 2.0
        and ANSWER_MARKER_RE.match(b.text.strip())
    ]
    if not markers:
        return rect, False

    first_marker = min(markers, key=lambda b: b.y0)
    line_top = min(
        b.y0 for b in boxes
        if b.kind == "text" and abs(b.center_y - first_marker.center_y) <= 6.0
    )
    inner = [b for b in boxes if line_top - 1.5 <= b.center_y <= ry1 + 0.5]
    new_y0 = max(0.0, (min(b.y0 for b in inner) if inner else line_top) - PAD_PT)
    if ry1 - new_y0 < 8.0:
        return rect, False

    updated = dict(rect)
    updated["y0"] = round(new_y0, 3)
    return updated, True


def _image_ink_spans(path: Path, rotation: int, height: float) -> list[tuple[float, float]]:
    try:
        img = open_image(path)
    except Exception as exc:
        raise LayoutError(f"图片读取失败：{exc}") from exc

    if rotation:
        img = img.rotate(-rotation, expand=True)
    img = img.convert("L")
    src_w, src_h = img.size
    if src_w <= 0 or src_h <= 0:
        raise LayoutError("图片尺寸异常，无法分析版面")

    scan_h = min(src_h, 2600)
    small = img.resize((160, scan_h))
    px = small.load()
    scale = src_h / scan_h

    spans: list[list[float]] = []
    inked = False
    start = 0
    for y in range(scan_h):
        darkest = min(px[x, y] for x in range(160))
        if darkest < INK_DARK:
            if not inked:
                inked = True
                start = y
        elif inked:
            spans.append([start * scale, y * scale])
            inked = False
    if inked:
        spans.append([start * scale, scan_h * scale])

    merged: list[list[float]] = []
    for y0, y1 in spans:
        if merged and y0 - merged[-1][1] <= INK_MERGE_PX:
            merged[-1][1] = max(merged[-1][1], y1)
        else:
            merged.append([y0, y1])
    return [(y0, min(y1, height)) for y0, y1 in merged]


def _line_top_y(boxes: list[ContentBox], ref_cy: float, fallback_y0: float) -> float:
    same_line = [
        b.y0 for b in boxes
        if b.kind == "text" and abs(b.center_y - ref_cy) <= 6.0
    ]
    return min(same_line + [fallback_y0])


def _find_pill_badge_anchors(
    boxes: list[ContentBox], width: float
) -> tuple[list[tuple[float, float, int, str]], list[float]]:
    """识别讲义左侧彩色胶囊徽章（如蓝底[例1]、绿底[变1]）及其同行数字起点。"""
    wide_bars = [
        b for b in boxes
        if b.kind == "draw"
        and b.filled
        and (b.x1 - b.x0) > 48.0
        and 8.0 <= (b.y1 - b.y0) <= 32.0
    ]
    sec_cys = [
        b.center_y for b in boxes
        if b.kind == "text" and is_section_header(b.text)
    ]
    badges: list[ContentBox] = []
    for b in boxes:
        if b.kind != "draw" or not b.filled:
            continue
        bw, bh = b.x1 - b.x0, b.y1 - b.y0
        if b.x0 > width * 0.14 or not (18.0 <= bw <= 46.0 and 10.0 <= bh <= 24.0):
            continue
        if any(abs(wb.center_y - b.center_y) <= 5.5 for wb in wide_bars):
            continue
        if any(abs(scy - b.center_y) <= 5.5 for scy in sec_cys):
            continue
        badges.append(b)

    found: list[tuple[float, float, int, str]] = []
    used_cys: list[float] = []
    for badge in sorted(badges, key=lambda item: item.y0):
        near_texts = [
            tb for tb in boxes
            if tb.kind == "text"
            and abs(tb.center_y - badge.center_y) <= 6.0
            and badge.x0 - 3.0 <= tb.x0 <= badge.x1 + 14.0
        ]
        for tb in sorted(near_texts, key=lambda item: item.x0):
            m = re.match(r"^(?P<n>\d{1,3})(?!\.\d)", tb.text.strip())
            if m:
                val = int(m.group("n"))
                if 1 <= val <= 300:
                    top_y = min(badge.y0, _line_top_y(boxes, tb.center_y, tb.y0))
                    found.append((top_y, badge.x0, val, "badge"))
                    used_cys.append(tb.center_y)
                    break
    return found, used_cys


def _find_anchors(
    boxes: list[ContentBox],
    width: float,
    extra_restart_ys: list[float] | None = None,
) -> list[AnchorPoint]:
    """找行首题号与胶囊徽章起点，支持同页【模块/考点】分节后题号从 1 重启。"""
    badge_cands, badge_cys = _find_pill_badge_anchors(boxes, width)
    candidates: list[tuple[float, float, int, str]] = list(badge_cands)

    for box in boxes:
        if box.kind != "text" or box.x0 > width * LEFT_RATIO:
            continue
        if any(abs(box.center_y - cy) <= 6.0 for cy in badge_cys):
            continue
        # 行首题号必须是该视觉行的最左侧文字（防止公式内拆出的「3)」「7)」被误判为题号）
        if any(
            other.kind == "text"
            and abs(other.center_y - box.center_y) <= 6.0
            and other.x0 < box.x0 - 3.0
            for other in boxes
        ):
            continue
        # 排除孤立右括号坐标尾段（如 "(4, 3k - 7)" 断行或拆块产生的纯 "7)"）
        if re.fullmatch(r"\d{1,3}\s*[)）][，,。.;；:：]*", box.text.strip()):
            has_right_body = any(
                other.kind == "text"
                and abs(other.center_y - box.center_y) <= 6.0
                and other.x0 > box.x1 + 2.0
                for other in boxes
            )
            if not has_right_body:
                continue
        tok = match_anchor_token(box.text)
        if tok is None:
            continue
        top_y = _line_top_y(boxes, box.center_y, box.y0)
        candidates.append((top_y, box.x0, tok[0], tok[1]))

    candidates.sort(key=lambda item: (item[0], item[1]))
    deduped: list[tuple[float, float, int, str]] = []
    for cand in candidates:
        if deduped and abs(cand[0] - deduped[-1][0]) <= 5.0:
            continue
        deduped.append(cand)

    restart_ys = sorted(
        list(extra_restart_ys or [])
        + [
            b.y0 for b in boxes
            if b.kind == "text" and is_restart_section_header(b.text)
        ]
    )

    picked: list[AnchorPoint] = []
    last_std = 0
    last_y = -1.0
    for y, _x, number, kind in deduped:
        sec_reset = any(last_y < ry < y + 1.0 for ry in restart_ys)
        if sec_reset and kind == "std" and number == 1:
            last_std = 0

        if kind == "badge":
            picked.append(AnchorPoint(y=y, number=number, kind="badge", section_reset=sec_reset))
            last_y = y
        elif number > last_std:
            picked.append(AnchorPoint(y=y, number=number, kind="std", section_reset=sec_reset))
            last_std = number
            last_y = y

    return picked


def _content_x_bounds(boxes: list[ContentBox], width: float) -> tuple[float, float]:
    """取本页版心左右边界，裁去两侧过多留白但保持整页题框宽度整齐统一。"""
    valid = [b for b in boxes if (b.x1 - b.x0) > 2]
    if not valid:
        return 0.0, width
    min_x = max(0.0, min(b.x0 for b in valid) - X_PAD_PT)
    max_x = min(width, max(b.x1 for b in valid) + X_PAD_PT)
    if max_x - min_x < width * 0.45:
        if 8.0 <= min_x <= width * 0.22:
            max_x = min(width, max(max_x, width - min_x))
        else:
            return 0.0, width
    return round(min_x, 2), round(max_x, 2)


def _section_center_ys(boxes: list[ContentBox]) -> list[float]:
    return [b.center_y for b in boxes if b.kind == "text" and is_section_header(b.text)]


def _is_section_artifact(b: ContentBox, sec_cys: list[float]) -> bool:
    if b.kind == "text" and is_section_header(b.text):
        return True
    if b.kind == "draw" and (b.y1 - b.y0) <= 28.0:
        if any(abs(b.center_y - cy) <= 5.5 for cy in sec_cys):
            return True
    return False


def _regions_from_anchors(
    boxes: list[ContentBox],
    anchors: list[AnchorPoint],
    width: float,
    height: float,
    *,
    strip_section_headers: bool = True,
) -> list[list[float]]:
    cuts = [a.y for a in anchors]
    x_left, x_right = _content_x_bounds(boxes, width)
    sec_cys = _section_center_ys(boxes) if strip_section_headers else []
    regions: list[list[float]] = []

    for i, top in enumerate(cuts):
        bottom = cuts[i + 1] if i + 1 < len(cuts) else height
        inner = [b for b in boxes if top - 1.5 <= b.center_y < bottom - 0.5]
        if strip_section_headers:
            while inner and _is_section_artifact(inner[-1], sec_cys):
                inner.pop()
            inner = [
                b for b in inner
                if not (b.y0 > top + 8.0 and _is_section_artifact(b, sec_cys))
            ]
        if not inner:
            continue
        y0 = min(b.y0 for b in inner) - PAD_PT
        y1 = max(b.y1 for b in inner) + PAD_PT
        if i + 1 < len(cuts):
            y1 = min(y1, cuts[i + 1] - 0.5)
        if y1 - y0 < 4.0:
            y1 = min(height, y0 + 16.0)
        regions.append([x_left, max(0.0, y0), x_right, min(height, y1)])

    return regions


def _regions_from_gaps(
    boxes: list[ContentBox], width: float, height: float
) -> list[list[float]]:
    if not boxes:
        return []
    x_left, x_right = _content_x_bounds(boxes, width)
    spans = sorted((b.y0, b.y1) for b in boxes)
    merged = [list(spans[0])]
    for y0, y1 in spans[1:]:
        if y0 <= merged[-1][1] + 0.5:
            merged[-1][1] = max(merged[-1][1], y1)
        else:
            merged.append([y0, y1])

    gap_min = max(MIN_GAP_PT, height * GAP_RATIO)
    regions: list[list[float]] = []
    start = merged[0][0]
    for prev, nxt in zip(merged, merged[1:]):
        if nxt[0] - prev[1] >= gap_min:
            regions.append([x_left, max(0.0, start - PAD_PT), x_right, min(height, prev[1] + PAD_PT)])
            start = nxt[0]
    regions.append([x_left, max(0.0, start - PAD_PT), x_right, min(height, merged[-1][1] + PAD_PT)])
    return regions


def _merge_small(regions: list[list[float]], min_height: float) -> list[list[float]]:
    merged: list[list[float]] = []
    for region in regions:
        if merged and (region[3] - region[1]) < min_height:
            merged[-1][3] = max(merged[-1][3], region[3])
        else:
            merged.append(list(region))
    return merged


def _clamp_regions(
    regions: list[list[float]], width: float, height: float
) -> list[list[float]]:
    fixed: list[list[float]] = []
    for region in sorted(regions, key=lambda r: r[1]):
        clipped = _clip(region[0], region[1], region[2], region[3], width, height)
        if clipped:
            fixed.append([clipped[0], clipped[1], clipped[2], clipped[3]])
    return fixed


def _looks_two_column(boxes: list[ContentBox], width: float) -> bool:
    texts = [b for b in boxes if b.kind == "text"]
    if len(texts) < 8:
        return False
    left = sum(1 for b in texts if b.x1 < width * 0.55)
    right = sum(1 for b in texts if b.x0 > width * 0.45)
    return left / len(texts) > 0.3 and right / len(texts) > 0.3


def analyze(
    source: dict,
    page_row: dict,
    whole_paper: bool = False,
    *,
    y_min: float | None = None,
    y_max: float | None = None,
    skip_answer_title: bool = False,
    has_prior_question: bool = False,
) -> dict:
    """分析一页版面，返回候选区域。不写库、不落盘。"""
    width = float(page_row.get("width_pt") or 0)
    height = float(page_row.get("height_pt") or 0)
    if width <= 0 or height <= 0:
        raise LayoutError("页面尺寸记录异常，无法分析版面")

    file_type = (source.get("file_type") or "").lower()
    notes: list[str] = []
    path = _resolve_file(source)

    extra_restart_ys: list[float] = []
    if file_type == "pdf":
        raw_boxes = _pdf_boxes(path, page_row)
        reps = _repeated_margin_signatures(path)
        boxes = _filter_header_footer(raw_boxes, width, height, reps)
        boxes, extra_restart_ys = _strip_module_knowledge_box(boxes)
    else:
        spans = _image_ink_spans(path, int(page_row.get("rotation") or 0), height)
        boxes = [ContentBox(0.0, y0, width, y1, kind="ink") for y0, y1 in spans]
        notes.append("图片资料读不到题号，只能按空白带切分")

    if y_min is not None:
        boxes = [b for b in boxes if b.center_y >= float(y_min)]
    if y_max is not None:
        boxes = [b for b in boxes if b.center_y < float(y_max)]
    if skip_answer_title:
        boxes = [
            b for b in boxes
            if not (b.kind == "text" and len(b.text.strip()) <= 28 and ANSWER_TITLE_RE.search(b.text))
        ]

    if not boxes:
        return {
            "regions": [], "method": "none",
            "notes": ["本页没有检测到内容"], "anchors": 0,
            "anchor_numbers": [], "anchor_points": [], "anchor_meta": [],
            "leading": False, "has_question_cues": False,
        }

    page_text = "\n".join(b.text for b in boxes if b.kind == "text" and b.text)
    has_cues = page_has_question_cues(page_text)

    if _looks_two_column(boxes, width):
        notes.append("检测到疑似左右分栏排版，建议在画布上快速检查框选范围")

    anchors = _find_anchors(boxes, width, extra_restart_ys) if file_type == "pdf" else []
    sec_cys = _section_center_ys(boxes)
    min_needed = 1 if whole_paper else MIN_ANCHORS

    if len(anchors) >= min_needed:
        regions = _regions_from_anchors(
            boxes, anchors, width, height, strip_section_headers=True
        )
        method = "题号"
        notes.insert(0, f"按行首题号找到 {len(anchors)} 个起点")
    else:
        non_section = [b for b in boxes if not _is_section_artifact(b, sec_cys)]
        if whole_paper and has_prior_question:
            # 整卷跨页续段页（整页均为上一道解答题/证明题的续写）：合并为单个整洁续接框
            if non_section:
                x_left, x_right = _content_x_bounds(non_section, width)
                ry0 = max(0.0, min(b.y0 for b in non_section) - PAD_PT)
                ry1 = min(height, max(b.y1 for b in non_section) + PAD_PT)
                regions = [[x_left, ry0, x_right, ry1]] if ry1 - ry0 >= MIN_LEADING_PT else []
            else:
                regions = []
            method = "续页"
        else:
            regions = _regions_from_gaps(non_section, width, height)
            method = "空白带"
            if file_type == "pdf":
                notes.insert(0, "未找到行首题号，已按横向空白带切分")

    regions = _merge_small(regions, MIN_QUESTION_PT)
    regions = _clamp_regions(regions, width, height)

    # 整卷模式：若首个题号上方存在跨页残段（且位于本页任何试卷主标题/模块分节栏之上），单独切出供接到上一题
    leading = False
    if whole_paper and anchors:
        first_y = anchors[0].y
        x_left, x_right = _content_x_bounds(boxes, width)
        body_sizes = sorted(
            b.size for b in boxes
            if b.kind == "text" and b.size > 0 and b.center_y >= first_y - 0.5
        )
        median_size = body_sizes[len(body_sizes) // 2] if body_sizes else 10.5

        # 若首题上方出现试卷大标题或新大题/新模块标题，跨页残段只能位于该标题上方
        header_blocks = [
            b for b in boxes
            if b.center_y < first_y - 1.5
            and (
                _is_section_artifact(b, sec_cys)
                or (b.kind == "text" and ANSWER_TITLE_RE.search(b.text))
                or (b.kind == "text" and b.size > median_size * 1.24)
            )
        ]
        if extra_restart_ys:
            # 本页首题上方刚剥离过模块知识框，说明上方绝不是上一题续段
            ceiling_y = -1.0
        elif header_blocks:
            ceiling_y = min(b.y0 for b in header_blocks) - 6.0
        else:
            ceiling_y = first_y - 1.5

        above = [
            b for b in boxes
            if b.center_y < ceiling_y
            and not _is_section_artifact(b, sec_cys)
        ]
        if above:
            ly0 = max(0.0, min(b.y0 for b in above) - PAD_PT)
            ly1 = min(first_y - 1.0, max(b.y1 for b in above) + PAD_PT)
            if ly1 - ly0 >= MIN_LEADING_PT:
                regions.insert(0, [x_left, ly0, x_right, ly1])
                leading = True
                notes.append("页首残段已单独切出，供整卷编排接到上一题")

    if len(regions) > MAX_REGIONS:
        regions = regions[:MAX_REGIONS]
        notes.append(f"区域过多，只保留前 {MAX_REGIONS} 个")

    return {
        "regions": regions,
        "method": method,
        "notes": notes,
        "anchors": len(anchors),
        "anchor_numbers": [a.number for a in anchors],
        "anchor_points": [[float(a.y), int(a.number)] for a in anchors],
        "anchor_meta": [
            {
                "y": float(a.y),
                "number": int(a.number),
                "kind": a.kind,
                "section_reset": bool(a.section_reset),
            }
            for a in anchors
        ],
        "leading": leading,
        "has_question_cues": has_cues,
    }


def suggest_regions(page_id: str) -> ServiceResult:
    page_row = page_repo.get_page(page_id)
    if not page_row:
        return fail("页面不存在，可能已被删除")
    source = source_repo.get_source(page_row["source_id"])
    if not source:
        return fail("来源资料不存在，可能已被删除")

    try:
        result = analyze(source, page_row)
    except LayoutError as exc:
        return fail(str(exc))
    except Exception as exc:
        return fail(f"版面分析失败：{exc}")

    regions = result["regions"]
    if not regions:
        return fail("本页没有可切分的内容，请手动框选")
    message = f"按{result['method']}切出 {len(regions)} 个候选区域"
    return ok(message, result)
