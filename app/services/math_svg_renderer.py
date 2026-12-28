"""本地离线数学/物理公式与 SVG 几何辅助线/物理作图渲染器（300 DPI PNG）。

设计目标：
1. 零外网依赖、零新增 pip 包：仅使用项目已安装的 PyMuPDF (pymupdf) 与 Pillow (PIL)。
2. 方案 A（300 DPI 静态高清图）：将客户端 Gemini 输出的 LaTeX 数学/物理公式与内嵌 <svg> 配图
   离线渲染为 300 DPI PNG 图片存入 answer_assets，使普通浏览器、Win7 Chrome 109 局域网访问、
   以及 ReportLab 导出的答案版 PDF 100% 呈现一致且无原始 LaTeX 代码泄漏。
3. 针对 MuPDF SVG 引擎忽略 stroke-dasharray 的问题，内置几何虚线展开预处理器，
   将 <line> / <polyline> / <rect> 的虚线自动拆解为显式短线段 <path>，确保几何辅助线与法线清晰呈现虚线。
"""
from __future__ import annotations

import html as _html
import io
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pymupdf
from PIL import Image, ImageChops

from app.utils.logging_setup import get_logger

logger = get_logger("service.math_svg_renderer")

# 常用 LaTeX 数学与物理符号映射表（覆盖初中/高中数理化核心符号）
_LATEX_SYMBOLS: dict[str, str] = {
    r"\triangle": "△",
    r"\bigtriangleup": "△",
    r"\Rt": "Rt",
    r"\angle": "∠",
    r"\perp": "⊥",
    r"\parallel": "∥",
    r"\cong": "≌",
    r"\sim": "∽",
    r"\approx": "≈",
    r"\neq": "≠",
    r"\ne": "≠",
    r"\leq": "≤",
    r"\le": "≤",
    r"\geq": "≥",
    r"\ge": "≥",
    r"\pm": "±",
    r"\mp": "∓",
    r"\times": "×",
    r"\div": "÷",
    r"\cdot": "·",
    r"\cdots": "⋯",
    r"\ldots": "…",
    r"\dots": "…",
    r"\because": "∵",
    r"\therefore": "∴",
    r"\infty": "∞",
    r"\circ": "°",
    r"\degree": "°",
    r"\pi": "π",
    r"\alpha": "α",
    r"\beta": "β",
    r"\gamma": "γ",
    r"\theta": "θ",
    r"\lambda": "λ",
    r"\mu": "μ",
    r"\rho": "ρ",
    r"\sigma": "σ",
    r"\omega": "ω",
    r"\Omega": "Ω",
    r"\Delta": "Δ",
    r"\in": "∈",
    r"\notin": "∉",
    r"\subset": "⊂",
    r"\subseteq": "⊆",
    r"\cup": "∪",
    r"\cap": "∩",
    r"\emptyset": "∅",
    r"\rightarrow": "→",
    r"\to": "→",
    r"\leftarrow": "←",
    r"\Rightarrow": "⇒",
    r"\Leftarrow": "⇐",
    r"\Leftrightarrow": "⇔",
    r"\uparrow": "↑",
    r"\downarrow": "↓",
    r"\prime": "′",
    r"\quad": "&#160;&#160;&#160;",
    r"\qquad": "&#160;&#160;&#160;&#160;&#160;&#160;",
    r"\,": "&#160;",
    r"\;": "&#160;",
    r"\:": "&#160;",
    r"\ ": "&#160;",
    r"\%": "%",
    r"\{": "{",
    r"\}": "}",
}

# 按长度降序排列，避免 \le 提前截断 \leq / \leftarrow
_SORTED_SYMBOL_KEYS = sorted(_LATEX_SYMBOLS.keys(), key=len, reverse=True)

_FENCED_SVG_RE = re.compile(
    r"```(?:svg|xml|html)?\s*(<svg\b[\s\S]*?</svg>)\s*```",
    re.IGNORECASE,
)
_RAW_SVG_RE = re.compile(r"<svg\b[\s\S]*?</svg>", re.IGNORECASE)


def extract_svg_blocks(text: str) -> tuple[str, list[str]]:
    """从答案/解析文本中提取全部 <svg>...</svg> 代码块并返回 (剔除SVG后的纯文本, SVG列表)。"""
    if not text:
        return "", []
    svgs: list[str] = []

    def _collect_fenced(m: re.Match) -> str:
        svgs.append(m.group(1).strip())
        return "\n"

    cleaned = _FENCED_SVG_RE.sub(_collect_fenced, text)

    def _collect_raw(m: re.Match) -> str:
        svgs.append(m.group(0).strip())
        return "\n"

    cleaned = _RAW_SVG_RE.sub(_collect_raw, cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned, svgs


# ------------------------------------------------------------------ LaTeX -> HTML 转换
def _read_braced(s: str, pos: int) -> tuple[str, int] | None:
    """从 pos 处读取配对的 {...} 内容，返回 (内部文本, 结束位置后一位)。"""
    n = len(s)
    while pos < n and s[pos] == " ":
        pos += 1
    if pos >= n or s[pos] != "{":
        return None
    depth = 0
    start = pos + 1
    i = pos
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return s[start:i], i + 1
        i += 1
    return s[start:], n


def _read_bracket(s: str, pos: int) -> tuple[str, int] | None:
    """读取可选参数 [...]，如 \\sqrt[3]{8}。"""
    n = len(s)
    while pos < n and s[pos] == " ":
        pos += 1
    if pos >= n or s[pos] != "[":
        return None
    end = s.find("]", pos + 1)
    if end == -1:
        return None
    return s[pos + 1 : end], end + 1


def _read_atom(s: str, pos: int) -> tuple[str, int]:
    """读取 ^ 或 _ 后的单个原子（花括号组、反斜杠命令或单字符）。"""
    braced = _read_braced(s, pos)
    if braced is not None:
        return braced
    n = len(s)
    while pos < n and s[pos] == " ":
        pos += 1
    if pos >= n:
        return "", n
    if s[pos] == "\\":
        j = pos + 1
        while j < n and s[j].isalpha():
            j += 1
        if j == pos + 1 and j < n:
            j += 1
        return s[pos:j], j
    return s[pos], pos + 1


def _italicize_latin_vars(escaped_text: str) -> str:
    """将数学模式下的拉丁字母斜体化（保留数字、括号与运算符正体）。"""
    return re.sub(r"([A-Za-z]+)", r"<i>\1</i>", escaped_text)


def _convert_math_expr(expr: str, *, display: bool = False) -> str:
    """将单段 LaTeX 数学表达式递归转为 MuPDF HTML 片段。"""
    s = expr.strip()
    if not s:
        return ""

    # 去除 \left / \right 修饰符
    s = re.sub(r"\\left\s*([()\[\]|.])", lambda m: "" if m.group(1) == "." else m.group(1), s)
    s = re.sub(r"\\right\s*([()\[\]|.])", lambda m: "" if m.group(1) == "." else m.group(1), s)
    s = re.sub(r"\\left\s*\\\{", "{", s)
    s = re.sub(r"\\right\s*\\\}", "}", s)

    # 处理方程组 \begin{cases} ... \end{cases}
    cases_re = re.compile(r"\\begin\{cases\}([\s\S]*?)\\end\{cases\}")
    while True:
        m = cases_re.search(s)
        if not m:
            break
        body = m.group(1).strip()
        rows = [r.strip() for r in re.split(r"\\\\", body) if r.strip()]
        rendered_rows: list[str] = []
        for idx, row in enumerate(rows, 1):
            cols = [c.strip() for c in row.split("&")]
            row_html = "&#160;&#160;".join(_convert_math_expr(c, display=False) for c in cols)
            prefix = "⎧ " if idx == 1 and len(rows) > 1 else (
                "⎩ " if idx == len(rows) and len(rows) > 1 else (
                    "⎨ " if len(rows) > 2 else "{ "
                )
            )
            rendered_rows.append(f"{prefix}{row_html}")
        block = (
            '<div style="margin:2pt 0 2pt 14pt; line-height:1.45;">'
            + "<br/>".join(rendered_rows)
            + "</div>"
        )
        res_cases = (
            _convert_math_expr(s[: m.start()], display=False)
            + block
            + _convert_math_expr(s[m.end() :], display=False)
        )
        return f'<div style="margin:3pt 0 3pt 10pt;">{res_cases}</div>' if display else res_cases

    out: list[str] = []
    i = 0
    n = len(s)

    while i < n:
        # 换行 \\
        if s[i : i + 2] == "\\\\":
            out.append("<br/>")
            i += 2
            continue

        # 分式 \frac{a}{b}, \dfrac{a}{b}, \tfrac{a}{b}
        frac_m = re.match(r"\\(?:d|t)?frac\b", s[i:])
        if frac_m:
            pos = i + frac_m.end()
            num_res = _read_braced(s, pos)
            if num_res is not None:
                num_raw, pos2 = num_res
                den_res = _read_braced(s, pos2)
                if den_res is not None:
                    den_raw, pos3 = den_res
                    num_h = _convert_math_expr(num_raw, display=False)
                    den_h = _convert_math_expr(den_raw, display=False)
                    # 使用上标/分数斜杠/下标紧凑排版，MuPDF Story 原生支持且行高永远不崩
                    need_num_paren = any(op in num_raw for op in ("+", "-")) and len(num_raw.strip()) > 2
                    need_den_paren = any(op in den_raw for op in ("+", "-")) and len(den_raw.strip()) > 2
                    n_disp = f"({num_h})" if need_num_paren else num_h
                    d_disp = f"({den_h})" if need_den_paren else den_h
                    out.append(
                        f'<span style="white-space:nowrap;">'
                        f"<sup>{n_disp}</sup>&#8260;<sub>{d_disp}</sub>"
                        f"</span>"
                    )
                    i = pos3
                    continue

        # 根式 \sqrt[n]{x} 或 \sqrt{x}
        if s.startswith(r"\sqrt", i) and (i + 5 == n or not s[i + 5].isalpha()):
            pos = i + 5
            idx_res = _read_bracket(s, pos)
            root_prefix = "√"
            if idx_res is not None:
                idx_raw, pos = idx_res
                root_prefix = f"<sup>{_convert_math_expr(idx_raw)}</sup>√"
            rad_res = _read_braced(s, pos)
            if rad_res is not None:
                rad_raw, pos2 = rad_res
                rad_h = _convert_math_expr(rad_raw, display=False)
                # 多字符被开方数加括号或上划线提示边界，防止 √3+1 与 √(3+1) 混淆
                clean_rad = rad_raw.strip()
                if len(clean_rad) <= 2 and clean_rad.isalnum():
                    out.append(f"{root_prefix}{rad_h}")
                else:
                    out.append(f"{root_prefix}({rad_h})")
                i = pos2
                continue

        # 正体文本 \text{...} / \mathrm{...} / \textbf{...}
        txt_m = re.match(r"\\(?:text|mathrm|textbf|operatorname)\b", s[i:])
        if txt_m:
            cmd = txt_m.group(0)
            br = _read_braced(s, i + txt_m.end())
            if br is not None:
                inner, pos2 = br
                esc = _html.escape(inner)
                out.append(f"<b>{esc}</b>" if "bf" in cmd else esc)
                i = pos2
                continue

        # 向量/上划线 \vec{a} / \overline{AB} / \widehat{ABC}
        acc_m = re.match(r"\\(vec|overrightarrow|overline|bar|hat|widehat)\b", s[i:])
        if acc_m:
            kind = acc_m.group(1)
            br = _read_braced(s, i + acc_m.end())
            if br is not None:
                inner, pos2 = br
                inner_h = _convert_math_expr(inner, display=False)
                if kind in ("vec", "overrightarrow"):
                    out.append(f"{inner_h}&#8407;")
                elif kind in ("hat", "widehat"):
                    out.append(f"{inner_h}&#770;")
                else:
                    out.append(f'<span style="text-decoration:overline;">{inner_h}</span>')
                i = pos2
                continue

        # 正弦/余弦等三角与对数函数正体
        fn_m = re.match(r"\\(sin|cos|tan|cot|sec|csc|lg|ln|log|max|min|Rt)\b", s[i:])
        if fn_m:
            out.append(fn_m.group(1))
            i += fn_m.end()
            continue

        # 符号表匹配
        matched_sym = False
        if s[i] == "\\":
            for key in _SORTED_SYMBOL_KEYS:
                if s.startswith(key, i):
                    end_k = i + len(key)
                    if key[-1].isalpha() and end_k < n and s[end_k].isalpha():
                        continue
                    out.append(_LATEX_SYMBOLS[key])
                    i = end_k
                    if i < n and s[i] == " ":
                        i += 1
                    matched_sym = True
                    break
            if matched_sym:
                continue
            # 未收录的未知命令：\cmd{x} 保留内部内容，\cmd 保留去反斜杠名
            unk_m = re.match(r"\\([A-Za-z]+)", s[i:])
            if unk_m:
                pos = i + unk_m.end()
                br = _read_braced(s, pos)
                if br is not None:
                    inner, pos2 = br
                    out.append(_convert_math_expr(inner, display=False))
                    i = pos2
                else:
                    out.append(_html.escape(unk_m.group(1)))
                    i = pos
                continue

        # 上标 ^ 与下标 _
        if s[i] in ("^", "_"):
            tag = "sup" if s[i] == "^" else "sub"
            atom, pos2 = _read_atom(s, i + 1)
            out.append(f"<{tag}>{_convert_math_expr(atom, display=False)}</{tag}>")
            i = pos2
            continue

        # 花括号分组
        if s[i] == "{":
            br = _read_braced(s, i)
            if br is not None:
                inner, pos2 = br
                out.append(_convert_math_expr(inner, display=False))
                i = pos2
                continue

        # 连续普通字符段
        ch = s[i]
        if ch.isascii() and ch.isalpha():
            j = i + 1
            while j < n and s[j].isascii() and s[j].isalpha():
                j += 1
            word = s[i:j]
            if word == "Rt":
                out.append("Rt")
            else:
                out.append(_italicize_latin_vars(_html.escape(word)))
            i = j
            continue

        if ch == "'":
            out.append("′")
        elif ch == "-":
            out.append("−")
        else:
            out.append(_html.escape(ch))
        i += 1

    res = "".join(out)
    if display:
        return f'<div style="margin:4pt 0 4pt 12pt;">{res}</div>'
    return res


def _format_prose_segment(seg: str) -> str:
    """处理公式外的普通文本（保留换行、支持 **加粗**，并兜底转换裸露的常见 LaTeX 符号）。"""
    if not seg:
        return ""
    # 若含有裸露的 \frac / \sqrt / \triangle 等常见命令，先保护性转义并替换符号
    escaped = _html.escape(seg)
    for key in _SORTED_SYMBOL_KEYS:
        if key in escaped and len(key) > 2:
            escaped = escaped.replace(key, _LATEX_SYMBOLS[key])
    # Markdown **加粗**
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped)
    escaped = escaped.replace("\r\n", "\n").replace("\r", "\n")
    escaped = escaped.replace("\n", "<br/>")
    return escaped


_MATH_TOKEN_RE = re.compile(
    r"\$\$([\s\S]+?)\$\$"
    r"|\\\[([\s\S]+?)\\\]"
    r"|\$([^\$\n]+?)\$"
    r"|\\\(([\s\S]+?)\\\)"
)


def latex_to_html(text: str) -> str:
    """将含 Markdown 与 LaTeX ($...$, $$...$$) 的文本转换为 MuPDF 可排版的 HTML。"""
    if not text or not text.strip():
        return ""
    parts: list[str] = []
    last = 0
    for m in _MATH_TOKEN_RE.finditer(text):
        if m.start() > last:
            parts.append(_format_prose_segment(text[last : m.start()]))
        if m.group(1) is not None:
            parts.append(_convert_math_expr(m.group(1), display=True))
        elif m.group(2) is not None:
            parts.append(_convert_math_expr(m.group(2), display=True))
        elif m.group(3) is not None:
            parts.append(_convert_math_expr(m.group(3), display=False))
        elif m.group(4) is not None:
            parts.append(_convert_math_expr(m.group(4), display=False))
        last = m.end()
    if last < len(text):
        parts.append(_format_prose_segment(text[last:]))
    return "".join(parts)


def latex_to_plain_search_text(text: str) -> str:
    """将含 LaTeX/SVG 的源码压缩为便于题库关键词检索的可读纯文本。"""
    cleaned, _ = extract_svg_blocks(text or "")
    for key in _SORTED_SYMBOL_KEYS:
        if len(key) > 2 and key in cleaned:
            cleaned = cleaned.replace(key, _LATEX_SYMBOLS[key])
    cleaned = re.sub(r"\$\$?|\*\*|\\text\b|\\mathrm\b", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


# ------------------------------------------------------------------ 300 DPI 公式解析卡片渲染
def _trim_white_border(img: Image.Image, pad_px: int = 16, trim_sides: bool = False) -> Image.Image:
    """裁掉底部（或四周）多余纯白留白，保留整洁呼吸边距。"""
    rgb = img.convert("RGB")
    bg = Image.new("RGB", rgb.size, (255, 255, 255))
    diff = ImageChops.difference(rgb, bg)
    bbox = diff.getbbox()
    if not bbox:
        return rgb
    if trim_sides:
        x0 = max(0, bbox[0] - pad_px)
        y0 = max(0, bbox[1] - pad_px)
        x1 = min(rgb.width, bbox[2] + pad_px)
        y1 = min(rgb.height, bbox[3] + pad_px)
        return rgb.crop((x0, y0, x1, y1))
    # 公式卡片保持固定左边距与宽度，使导出 PDF 时多题字号比例完全统一，仅裁顶部/底部多余空白
    y0 = max(0, bbox[1] - pad_px)
    y1 = min(rgb.height, bbox[3] + pad_px)
    return rgb.crop((0, y0, rgb.width, y1))


def render_answer_card_png(
    answer_str: str,
    analysis_str: str,
    out_path: str | Path,
    *,
    dpi: int = 300,
    width_pt: float = 480.0,
) -> Path | None:
    """将【答案】+【解析】LaTeX 文本离线渲染为 300 DPI 高清 PNG 卡片。

    宽度 480pt 恰好匹配 A4 试卷版芯宽度（595 - 2*42.5 = 510pt），
    以 render_dpi=300 存入 answer_assets 后，ReportLab 按 72/300 原尺寸嵌入时字号与正文完全一致。
    """
    ans_clean, _ = extract_svg_blocks(answer_str or "")
    ana_clean, _ = extract_svg_blocks(analysis_str or "")
    ans_clean = ans_clean.strip()
    ana_clean = ana_clean.strip()
    if not ans_clean and not ana_clean:
        return None

    sections: list[str] = []
    if ans_clean:
        ans_html = latex_to_html(ans_clean)
        sections.append(
            f'<div style="margin:0 0 5pt 0;">'
            f'<b style="color:#15803d;">【答案】</b>&#160;{ans_html}'
            f"</div>"
        )
    if ana_clean:
        ana_html = latex_to_html(ana_clean)
        sections.append(
            f'<div style="margin:0;">'
            f'<b style="color:#1d4ed8;">【解析】</b>&#160;{ana_html}'
            f"</div>"
        )

    full_html = (
        '<div style="font-family: sans-serif; font-size: 10.5pt; '
        'line-height: 1.62; color: #0f172a;">'
        + "".join(sections)
        + "</div>"
    )

    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    # 动态高度尝试：若长解答题超过单盒高度则自动扩容，防止文字被缩小或截断
    for page_h in (600.0, 1400.0, 2800.0):
        doc = pymupdf.open()
        try:
            page = doc.new_page(width=width_pt, height=page_h)
            rect = pymupdf.Rect(6.0, 6.0, width_pt - 6.0, page_h - 6.0)
            spare, scale = page.insert_htmlbox(rect, full_html, scale_low=0.85)
            if scale >= 0.99 or page_h >= 2800.0:
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                cropped = _trim_white_border(img, pad_px=max(10, int(dpi * 0.04)), trim_sides=False)
                cropped.save(out_p, format="PNG")
                return out_p
        finally:
            doc.close()
    return None


# ------------------------------------------------------------------ SVG 虚线展开与 300 DPI 渲染
def _parse_dash_pattern(raw: str) -> list[float]:
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", raw or "") if float(x) > 0]
    if not nums:
        return []
    if len(nums) % 2 == 1:
        nums = nums * 2
    return nums


def _segment_to_dash_subpaths(
    x1: float, y1: float, x2: float, y2: float, pattern: list[float]
) -> list[str]:
    dx = x2 - x1
    dy = y2 - y1
    length = math.hypot(dx, dy)
    if length < 1e-3 or not pattern:
        return [f"M {x1:.2f} {y1:.2f} L {x2:.2f} {y2:.2f}"]
    ux = dx / length
    uy = dy / length
    pos = 0.0
    idx = 0
    cmds: list[str] = []
    while pos < length - 1e-3:
        seg_len = pattern[idx % len(pattern)]
        end_pos = min(length, pos + seg_len)
        if idx % 2 == 0:  # 实线段
            sx, sy = x1 + ux * pos, y1 + uy * pos
            ex, ey = x1 + ux * end_pos, y1 + uy * end_pos
            cmds.append(f"M {sx:.2f} {sy:.2f} L {ex:.2f} {ey:.2f}")
        pos = end_pos
        idx += 1
    return cmds


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if "}" in tag else tag.lower()


def _expand_svg_dashed_elements(svg_xml: str) -> str:
    """将带 stroke-dasharray 的 <line> / <polyline> / <polygon> / <rect> 展开为分段 <path>。"""
    text = svg_xml.strip()
    if 'xmlns=' not in text[:200]:
        text = re.sub(r"^<svg\b", '<svg xmlns="http://www.w3.org/2000/svg"', text, count=1)

    try:
        ET.register_namespace("", "http://www.w3.org/2000/svg")
        root = ET.fromstring(text)
    except ET.ParseError:
        return text

    ns_prefix = "{http://www.w3.org/2000/svg}" if root.tag.startswith("{") else ""

    for elem in root.iter():
        tag = _local_tag(elem.tag)
        dash_raw = elem.attrib.get("stroke-dasharray", "").strip()
        if not dash_raw or dash_raw.lower() == "none":
            continue
        pattern = _parse_dash_pattern(dash_raw)
        if not pattern:
            continue

        segments: list[tuple[float, float, float, float]] = []
        try:
            if tag == "line":
                x1 = float(elem.attrib.get("x1", "0"))
                y1 = float(elem.attrib.get("y1", "0"))
                x2 = float(elem.attrib.get("x2", "0"))
                y2 = float(elem.attrib.get("y2", "0"))
                segments.append((x1, y1, x2, y2))
            elif tag in ("polyline", "polygon"):
                nums = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", elem.attrib.get("points", ""))]
                pts = [(nums[k], nums[k + 1]) for k in range(0, len(nums) - 1, 2)]
                for k in range(len(pts) - 1):
                    segments.append((pts[k][0], pts[k][1], pts[k + 1][0], pts[k + 1][1]))
                if tag == "polygon" and len(pts) >= 3:
                    segments.append((pts[-1][0], pts[-1][1], pts[0][0], pts[0][1]))
            elif tag == "rect":
                rx = float(elem.attrib.get("x", "0"))
                ry = float(elem.attrib.get("y", "0"))
                rw = float(elem.attrib.get("width", "0"))
                rh = float(elem.attrib.get("height", "0"))
                if rw > 0 and rh > 0:
                    segments.extend([
                        (rx, ry, rx + rw, ry),
                        (rx + rw, ry, rx + rw, ry + rh),
                        (rx + rw, ry + rh, rx, ry + rh),
                        (rx, ry + rh, rx, ry),
                    ])
        except ValueError:
            continue

        if not segments:
            continue

        cmds: list[str] = []
        for sx, sy, ex, ey in segments:
            cmds.extend(_segment_to_dash_subpaths(sx, sy, ex, ey, pattern))
        if not cmds:
            continue

        # 原地改写节点为 <path d="...">，保留 stroke / stroke-width / opacity 等样式
        keep_attrs = {
            k: v
            for k, v in elem.attrib.items()
            if k not in {
                "x1", "y1", "x2", "y2", "points", "x", "y", "width", "height",
                "rx", "ry", "stroke-dasharray", "stroke-dashoffset",
            }
        }
        keep_attrs["d"] = " ".join(cmds)
        if tag != "rect":
            keep_attrs.setdefault("fill", "none")
        elem.tag = f"{ns_prefix}path"
        elem.attrib.clear()
        elem.attrib.update(keep_attrs)

    return ET.tostring(root, encoding="unicode")


def render_svg_to_png(
    svg_xml: str,
    out_path: str | Path,
    *,
    dpi: int = 300,
) -> Path | None:
    """将单段 <svg>...</svg>（含中文标注、红色虚线辅助线、物理光路/受力图）渲染为 300 DPI 白底 PNG。"""
    if not svg_xml or "<svg" not in svg_xml.lower():
        return None
    expanded_svg = _expand_svg_dashed_elements(svg_xml)
    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    try:
        doc = pymupdf.open(stream=expanded_svg.encode("utf-8"), filetype="svg")
    except Exception as exc:
        logger.warning("SVG 解析失败：%s", exc)
        return None

    try:
        if len(doc) == 0:
            return None
        page = doc[0]
        pix = page.get_pixmap(dpi=dpi, alpha=True)
        rgba = Image.frombytes("RGBA", (pix.width, pix.height), pix.samples)
        white_bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        composited = Image.alpha_composite(white_bg, rgba).convert("RGB")
        trimmed = _trim_white_border(
            composited,
            pad_px=max(14, int(dpi * 0.05)),
            trim_sides=True,
        )
        trimmed.save(out_p, format="PNG")
        return out_p
    except Exception as exc:
        logger.warning("SVG 渲染失败：%s", exc)
        return None
    finally:
        doc.close()
