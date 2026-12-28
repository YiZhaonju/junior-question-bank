"""AI 拆解包（客户端 Gemini 离线生成的题目包 / 答案解析文件）解析、待审核管理与确认入库服务。

核心业务红线（严格遵守 PROJECT_RULES.md）：
1. 零在线 API 调用：本服务只解析用户在本地上传的 .zip / .md / .txt 及可选原始 PDF/图片。
2. 人工审核后入库（规则 2）：任何上传解析结果一律只写进 ai_import_batches 待审核区与 data/ai_batches/，
   绝不直接写 questions / question_answers；必须由人工逐题核对、明确勾选确认后才正式入库。
3. 答案来源诚实标注（规则 3）：清晰区分「AI生成解析」与「原卷提取答案」，写入 source_description。
4. 题目保持 300 DPI 原卷截图存储；公式与 SVG 辅助线/物理作图采用方案 A 离线渲染为 300 DPI PNG 存入 answer_assets。
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import string
import time
import zipfile
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image

from app.config.defaults import MAX_TAG_NAME_LENGTH, MAX_TAGS_PER_QUESTION, UNSET_CODE
from app.config.paths import (
    AI_BATCHES_DIR,
    ANSWER_ASSETS,
    PROJECT_ROOT,
    QUESTION_ASSETS,
    SOURCES_IMAGES,
    SOURCES_PDF,
    ensure_dirs,
    from_rel,
    to_rel,
    unique_path,
)
from app.database.connection import transaction
from app.repositories import (
    ai_batch_repo,
    answer_repo,
    question_repo,
    source_repo,
    system_repo,
    tag_repo,
)
from app.services import tag_service
from app.services.math_svg_renderer import (
    extract_svg_blocks,
    latex_to_plain_search_text,
    render_answer_card_png,
    render_svg_to_png,
)
from app.services.result import ServiceResult
from app.utils.ids import file_stamp
from app.utils.logging_setup import get_logger
from app.utils.source_label import clean_exam_title, summarize_source_name

logger = get_logger("service.ai_split")

AUTO_MATCH_SOURCE = "__AUTO__"

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
TEXT_EXTS = {".md", ".txt", ".markdown"}
ANSWER_UPLOAD_EXTS = {".zip", ".md", ".txt"}

_SCAN_SKIP_DIRS = {
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "$recycle.bin",
    "system volume information",
    "appdata",
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".cache",
    ".gemini",
    ".codex",
    "site-packages",
    "ai_batches",
    "backups",
}
_COPY_VER_TAIL_RE = re.compile(
    r"(\s*[\(（]\d+[\)）]|[\s_-]*(?:v|ver|version)\d+(?:\.\d+)*|[\s_-]*副本)$",
    re.IGNORECASE,
)
_Q_SUFFIX_RE = re.compile(
    r"[\s_-]*(?:题目拆解包|题目拆解|题目包|拆解包|试题包|题目卷|试题卷|学生版|学生卷|题目|questions?[_-]?pkg|questions?)$",
    re.IGNORECASE,
)
_Q_PREFIX_RE = re.compile(
    r"^(?:题目拆解包|题目包|拆解包|试题包|题目|试题|questions?[_-]?pkg|questions?)[\s_-]+",
    re.IGNORECASE,
)
_A_SUFFIX_RE = re.compile(
    r"[\s_-]*(?:答案与解析|答案解析包|答案解析|答案包|解析包|答案卷|解析卷|教师版|教师卷|答案版|解析版|参考答案|答案|解析|answers?[_-]?pkg|answers?)$",
    re.IGNORECASE,
)
_A_PREFIX_RE = re.compile(
    r"^(?:答案解析包|答案解析|答案包|解析包|参考答案|答案|解析|answers?[_-]?pkg|answers?)[\s_-]+",
    re.IGNORECASE,
)
_Q_ONLY_MARKER_RE = re.compile(
    r"(?:题目拆解包|题目包|试题包|拆解包|题目卷|试题卷|学生版|学生卷|questions?[_-]?pkg|questions?)",
    re.IGNORECASE,
)
_A_MARKER_RE = re.compile(
    r"(?:答案|解析|教师版|教师卷|answers?)",
    re.IGNORECASE,
)
_GENERIC_PKG_BASES = {"", "批量", "多卷", "合集", "合并", "合包", "batch", "all", "multi"}


def _norm_pkg_base(raw: str) -> str:
    return re.sub(r"[\s_\-—·()（）《》\[\]【】]", "", (raw or "")).lower()


def _loose_pkg_base(norm_base: str) -> str:
    return re.sub(r"(?:试卷|试题|练习卷|测试卷)$", "", norm_base)


def _extract_pkg_identity(filename: str) -> tuple[str, str, bool, bool]:
    """拆解包文件名，返回 (去除角色词后的基础卷名, 版本/副本后缀, 是否带题目角色词, 是否带答案角色词)。"""
    stem = Path(filename or "").stem.strip()
    ver_tag = ""
    m_ver = _COPY_VER_TAIL_RE.search(stem)
    if m_ver:
        ver_tag = re.sub(r"\s+", "", m_ver.group(1)).lower()
        core = stem[: m_ver.start()].strip()
    else:
        core = stem

    is_q_only = bool(_Q_ONLY_MARKER_RE.search(core)) or (
        "题目" in core and "答案" not in core and "解析" not in core
    )
    is_a_marked = bool(_A_MARKER_RE.search(core)) and not is_q_only

    base = core
    if is_a_marked:
        s2 = _A_SUFFIX_RE.sub("", base).strip()
        if s2 != base:
            base = s2
        else:
            base = _A_PREFIX_RE.sub("", base).strip()
    elif is_q_only or _Q_SUFFIX_RE.search(base) or _Q_PREFIX_RE.search(base):
        s2 = _Q_SUFFIX_RE.sub("", base).strip()
        if s2 != base:
            base = s2
        else:
            base = _Q_PREFIX_RE.sub("", base).strip()

    base = base.strip(" _-·—")
    return base, ver_tag, is_q_only, is_a_marked


def find_sibling_answer_file(q_path: str | Path) -> Path | None:
    """在题目包所在目录内查找对应的同名答案包（.zip / .md / .txt）；若不存在则返回 None。"""
    qp = Path(q_path)
    parent = qp.parent
    if not parent.is_dir():
        return None

    try:
        q_resolved = qp.resolve()
    except OSError:
        q_resolved = qp

    q_base, q_ver, _, _ = _extract_pkg_identity(qp.name)
    norm_q = _norm_pkg_base(q_base)
    loose_q = _loose_pkg_base(norm_q)
    is_generic_q = norm_q in _GENERIC_PKG_BASES
    q_ext = qp.suffix.lower()

    scored: list[tuple[int, float, Path]] = []
    try:
        entries = list(os.scandir(parent))
    except OSError:
        return None

    for entry in entries:
        try:
            if not entry.is_file(follow_symlinks=False):
                continue
        except OSError:
            continue
        cand = Path(entry.path)
        ext = cand.suffix.lower()
        if ext not in ANSWER_UPLOAD_EXTS:
            continue
        try:
            if cand.resolve() == q_resolved:
                continue
        except OSError:
            if cand.name == qp.name:
                continue

        a_base, a_ver, a_is_q_only, a_is_ans = _extract_pkg_identity(cand.name)
        if a_is_q_only or not a_is_ans:
            continue

        norm_a = _norm_pkg_base(a_base)
        loose_a = _loose_pkg_base(norm_a)

        if is_generic_q:
            # 通用包名（如「批量题目包.zip」「questions.md」）：要求基础名一致且副本序号一致，严防跨次下载误配
            if norm_a != norm_q or a_ver != q_ver:
                continue
            score = 100
        else:
            if norm_a == norm_q:
                score = 100
            elif loose_q and len(loose_q) >= 3 and loose_a == loose_q:
                score = 85
            else:
                continue
            if a_ver == q_ver:
                score += 20

        if q_ext == ".zip" and ext == ".zip":
            score += 5
        try:
            mtime = entry.stat().st_mtime
        except OSError:
            mtime = 0.0
        scored.append((score, mtime, cand))

    if not scored:
        return None
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return scored[0][2]


def _file_sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(chunk_size):
            h.update(chunk)
    return h.hexdigest()


def locate_uploaded_file_on_disk(
    filename: str,
    file_bytes: bytes,
    *,
    hint_dirs: list[str | Path] | None = None,
    max_scan_sec: float = 1.0,
) -> Path | None:
    """在本机磁盘定位用户刚在文件选择框选中的原文件真实路径（基于文件名 + 精确字节大小 + SHA-256 严格校验）。"""
    clean_name = Path(filename or "").name
    if not clean_name or not file_bytes:
        return None

    target_size = len(file_bytes)
    target_hash = hashlib.sha256(file_bytes).hexdigest()
    target_low = clean_name.lower()

    def _matches(p: Path, known_size: int | None = None) -> bool:
        try:
            sz = known_size if known_size is not None else p.stat().st_size
            if sz != target_size:
                return False
            return _file_sha256(p) == target_hash
        except OSError:
            return False

    home = Path.home()
    priority_dirs: list[Path] = []
    for raw_d in (hint_dirs or []):
        if raw_d:
            priority_dirs.append(Path(raw_d))
    priority_dirs.extend([
        home / "Downloads",
        home / "Desktop",
        home / "Documents",
        PROJECT_ROOT,
        PROJECT_ROOT.parent,
    ])

    # 1) 优先直查常用目录与记忆目录（< 2ms）
    for d in priority_dirs:
        try:
            cand = d / clean_name
            if cand.is_file() and _matches(cand):
                return cand
        except OSError:
            continue

    # 2) 受时限保护的广度优先扫描（自动跳过系统目录与开发依赖目录，绝不卡界面）
    deadline = time.monotonic() + max(0.1, float(max_scan_sec))
    roots: list[Path] = [*priority_dirs, home]
    for drv in string.ascii_uppercase:
        dp = Path(f"{drv}:\\")
        if os.path.exists(dp):
            roots.append(dp)

    queue: list[Path] = [r for r in roots if r.exists()]
    visited: set[str] = set()

    while queue and time.monotonic() < deadline:
        cur_dir = queue.pop(0)
        try:
            norm_dir = os.path.normcase(os.path.abspath(cur_dir))
        except OSError:
            continue
        if norm_dir in visited:
            continue
        visited.add(norm_dir)

        try:
            with os.scandir(cur_dir) as it:
                for entry in it:
                    try:
                        if entry.is_file(follow_symlinks=False):
                            if entry.name.lower() == target_low:
                                st_info = entry.stat(follow_symlinks=False)
                                cand_p = Path(entry.path)
                                if _matches(cand_p, st_info.st_size):
                                    return cand_p
                        elif entry.is_dir(follow_symlinks=False):
                            dlow = entry.name.lower()
                            if dlow not in _SCAN_SKIP_DIRS and not entry.name.startswith("."):
                                queue.append(Path(entry.path))
                    except OSError:
                        continue
        except OSError:
            continue

    return None


def auto_find_sibling_answer_package(
    q_filename: str,
    q_bytes: bytes,
    *,
    hint_dirs: list[str | Path] | None = None,
    max_scan_sec: float = 1.0,
) -> dict[str, Any] | None:
    """根据上传的题目包自动定位同目录同名答案包并读取内容；若不存在同名答案包则返回 None。"""
    q_disk_path = locate_uploaded_file_on_disk(
        q_filename,
        q_bytes,
        hint_dirs=hint_dirs,
        max_scan_sec=max_scan_sec,
    )
    if q_disk_path is None:
        return None
    sib = find_sibling_answer_file(q_disk_path)
    if sib is None:
        return None
    try:
        raw = sib.read_bytes()
    except OSError:
        return None
    if not raw:
        return None
    return {
        "name": sib.name,
        "path": str(sib),
        "dir": str(sib.parent),
        "size": len(raw),
        "bytes": raw,
    }

_SUBJECT_ALIASES = {
    "数学": "math",
    "初中数学": "math",
    "高中数学": "math",
    "math": "math",
    "物理": "physics",
    "初中物理": "physics",
    "高中物理": "physics",
    "physics": "physics",
    "化学": "chemistry",
    "初中化学": "chemistry",
    "chemistry": "chemistry",
    "英语": "english",
    "english": "english",
    "语文": "chinese",
    "chinese": "chinese",
}

_QTYPE_ALIASES = {
    "选择": "choice",
    "选择题": "choice",
    "单选": "choice",
    "单选题": "choice",
    "单项选择题": "choice",
    "多选": "choice",
    "多选题": "choice",
    "choice": "choice",
    "填空": "fill",
    "填空题": "fill",
    "fill": "fill",
    "判断": "judge",
    "判断题": "judge",
    "judge": "judge",
    "计算": "calculation",
    "计算题": "calculation",
    "化简求值": "calculation",
    "解方程": "calculation",
    "calculation": "calculation",
    "作图": "drawing",
    "作图题": "drawing",
    "画图": "drawing",
    "画图题": "drawing",
    "drawing": "drawing",
    "实验": "experiment",
    "实验题": "experiment",
    "实验探究": "experiment",
    "实验探究题": "experiment",
    "探究题": "experiment",
    "experiment": "experiment",
    "解答": "answer",
    "解答题": "answer",
    "证明": "answer",
    "证明题": "answer",
    "简答题": "answer",
    "应用题": "answer",
    "answer": "answer",
    "综合": "comprehensive",
    "综合题": "comprehensive",
    "压轴题": "comprehensive",
    "阅读理解题": "comprehensive",
    "comprehensive": "comprehensive",
    "其他": "other",
    "other": "other",
}

_DIFF_ALIASES = {
    "基础": 1,
    "简单": 1,
    "容易": 2,
    "较易": 2,
    "中等": 3,
    "适中": 3,
    "一般": 3,
    "较难": 4,
    "偏难": 4,
    "压轴": 5,
    "困难": 5,
    "很难": 5,
}

_BLOCK_HEADER_RE = re.compile(
    r"(?m)^\s*(?:===+\s*(?:([^\n=]*?)\s*)?第\s*(\d+)\s*题\s*===+|#{2,4}\s*(?:([^\n#]*?)\s*)?第\s*(\d+)\s*题\b[^\n]*)\s*$"
)
_BLOCK_END_RE = re.compile(r"(?m)^\s*===+\s*结束\s*===+\s*$")
_EXAM_DIVIDER_RE = re.compile(
    r"(?m)^\s*(?:===+\s*(?:试卷信息|试卷开始|新试卷|试卷\s*\d+[^=\n]*)\s*===+|#{1,2}\s*试卷[:：\s][^\n]*)\s*$"
)
_INLINE_EXAM_META_SPLIT_RE = re.compile(
    r"(?m)(?=^\s*(?:来源名称|试卷名称)\s*[:：]\s*\S+)"
)


# ------------------------------------------------------------------ 字段规整辅助
def map_subject_code(raw: str) -> str:
    val = (raw or "").strip()
    if not val:
        return UNSET_CODE
    low = val.lower()
    if low in _SUBJECT_ALIASES:
        return _SUBJECT_ALIASES[low]
    if val in _SUBJECT_ALIASES:
        return _SUBJECT_ALIASES[val]
    for s in system_repo.list_subjects():
        if val == s["subject_id"] or val == s["name"] or s["name"] in val:
            return str(s["subject_id"])
    return UNSET_CODE


def map_question_type(raw: str) -> str:
    val = (raw or "").strip()
    if not val:
        return UNSET_CODE
    low = val.lower()
    if low in _QTYPE_ALIASES:
        return _QTYPE_ALIASES[low]
    if val in _QTYPE_ALIASES:
        return _QTYPE_ALIASES[val]
    for k, code in _QTYPE_ALIASES.items():
        if len(k) >= 2 and k in val:
            return code
    for t in system_repo.list_question_types():
        if val == t["type_code"] or val == t["name"]:
            return str(t["type_code"])
    return UNSET_CODE


def parse_difficulty(raw: str | int | None) -> tuple[int, int]:
    """返回 (difficulty 1..5, difficulty_set 0/1)。"""
    if raw is None:
        return 3, 0
    s = str(raw).strip()
    if not s or s in ("未设置", "unset", "0"):
        return 3, 0
    stars = s.count("★") + s.count("⭐")
    if 1 <= stars <= 5:
        return stars, 1
    m = re.search(r"[1-5]", s)
    if m:
        return int(m.group(0)), 1
    for label, lv in _DIFF_ALIASES.items():
        if label in s:
            return lv, 1
    return 3, 0


def parse_tags_list(raw: str | list[str] | None) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, list):
        parts = [str(x).strip() for x in raw]
    else:
        parts = re.split(r"[,，、;/｜|]+", str(raw))
    seen: list[str] = []
    for p in parts:
        clean = p.strip().strip("#").strip()
        if not clean or clean in ("无", "未设置", "unset", "-"):
            continue
        clean = clean[:MAX_TAG_NAME_LENGTH]
        if clean not in seen:
            seen.append(clean)
        if len(seen) >= MAX_TAGS_PER_QUESTION:
            break
    return seen


def normalize_answer_origin(raw: str) -> str:
    s = (raw or "").strip().lower()
    if not s:
        return "ai"
    if any(k in s for k in ("原卷", "原题", "标准答案", "original", "extract")):
        return "original"
    return "ai"


def origin_source_description(origin: str) -> str:
    if origin == "original":
        return "原卷提取答案（经人工审核确认）"
    return "AI生成解析（经人工审核确认）"


def compose_raw_markdown(raw_answer: str, raw_analysis: str, svg_blocks: list[str] | None = None) -> str:
    """组合成可持久化在 question_answers.raw_markdown 中的标准源码文本。"""
    parts: list[str] = []
    if (raw_answer or "").strip():
        parts.append(f"答案：{raw_answer.strip()}")
    ana = (raw_analysis or "").strip()
    svgs = [s.strip() for s in (svg_blocks or []) if s and s.strip()]
    if ana or svgs:
        body = ana
        for s in svgs:
            if s not in body:
                body = (body + "\n" + s).strip()
        parts.append(f"解析：\n{body}" if "\n" in body else f"解析：{body}")
    return "\n".join(parts).strip()


# ------------------------------------------------------------------ 文本与压缩包解码
def _decode_text_bytes(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _decode_zip_filename(info: zipfile.ZipInfo) -> str:
    name = info.filename
    # Windows 资源管理器打出的中文 zip 常未置 UTF-8 标志位 (0x800)，Python 默认按 cp437 解码导致乱码
    if not (info.flag_bits & 0x800):
        try:
            raw_bytes = name.encode("cp437")
            for enc in ("utf-8", "gb18030"):
                try:
                    name = raw_bytes.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
        except UnicodeEncodeError:
            pass
    return name.replace("\\", "/").lstrip("/")


def _extract_zip_entries(zip_bytes: bytes) -> tuple[list[tuple[str, str]], dict[str, bytes]]:
    """解压内存 zip，返回 ([(文件名, 文本内容), ...], {标准化相对路径: 图片字节})。"""
    texts: list[tuple[str, str]] = []
    images: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            rel_name = _decode_zip_filename(info)
            if not rel_name or rel_name.startswith("__MACOSX/") or Path(rel_name).name.startswith("."):
                continue
            ext = Path(rel_name).suffix.lower()
            data = zf.read(info)
            if ext in TEXT_EXTS:
                texts.append((rel_name, _decode_text_bytes(data)))
            elif ext in IMAGE_EXTS:
                images[rel_name] = data
    return texts, images


# ------------------------------------------------------------------ Markdown 块解析器
def _strip_outer_code_fence(md_text: str) -> str:
    text = (md_text or "").replace("\r\n", "\n").replace("\r", "\n")
    outer = re.match(r"^\s*```(?:markdown|md|text|txt)?\s*\n([\s\S]*?)\n```\s*$", text, re.IGNORECASE)
    return outer.group(1) if outer else text


def _split_exam_markdown_sections(md_text: str) -> list[str]:
    """将可能包含多份试卷的 Markdown 拆分为按试卷独立的文本段（兼容单卷与多卷合包）。"""
    text = _strip_outer_code_fence(md_text)
    if not text.strip():
        return []

    div_matches = list(_EXAM_DIVIDER_RE.finditer(text))
    raw_chunks: list[str] = []
    if div_matches:
        before_first = text[: div_matches[0].start()]
        if _BLOCK_HEADER_RE.search(before_first):
            raw_chunks.append(before_first)
        for idx, m in enumerate(div_matches):
            # 若分隔行自身带有 `# 试卷：XXX`，保留该行以便提取标题；纯 `=== 试卷信息 ===` 从下一行起取
            start = m.start() if m.group(0).lstrip().startswith("#") else m.end()
            end = div_matches[idx + 1].start() if idx + 1 < len(div_matches) else len(text)
            raw_chunks.append(text[start:end])
    else:
        raw_chunks.append(text)

    # 二次细分：兼容未写 `=== 试卷信息 ===`、仅在两份试卷之间直接写 `来源名称：/试卷名称：` 的情况
    final_chunks: list[str] = []
    for chunk in raw_chunks:
        sub_parts = _INLINE_EXAM_META_SPLIT_RE.split(chunk)
        merged_buf = ""
        for part in sub_parts:
            if not part.strip():
                continue
            if merged_buf and _BLOCK_HEADER_RE.search(merged_buf) and _BLOCK_HEADER_RE.search(part):
                final_chunks.append(merged_buf)
                merged_buf = part
            else:
                merged_buf = f"{merged_buf}\n{part}".strip() if merged_buf else part
        if merged_buf.strip():
            final_chunks.append(merged_buf)

    valid = [c for c in final_chunks if _BLOCK_HEADER_RE.search(c)]
    return valid if valid else ([text] if text.strip() else [])


def _parse_header_meta(preamble: str) -> dict[str, str]:
    meta: dict[str, str] = {}
    first_heading = ""
    for line in (preamble or "").splitlines():
        raw_line = line.strip()
        if not raw_line:
            continue
        if raw_line.startswith("#") and ":" not in raw_line and "：" not in raw_line:
            cand = raw_line.lstrip("# ").strip()
            if cand and cand not in ("题目拆解", "试题拆解", "参考答案", "答案与解析", "答案解析") and not first_heading:
                first_heading = cand
        s = raw_line.lstrip("#*- ").strip()
        if not s:
            continue
        m = re.match(r"^([^:：]{1,12})\s*[:：]\s*(.+)$", s)
        if m:
            meta[m.group(1).strip()] = m.group(2).strip()
    if first_heading and not any(k in meta for k in ("来源名称", "试卷名称", "试卷", "名称", "标题")):
        meta["标题"] = first_heading
    return meta


def _split_question_blocks(md_text: str) -> tuple[dict[str, str], list[tuple[int, str]]]:
    text = _strip_outer_code_fence(md_text)

    matches = list(_BLOCK_HEADER_RE.finditer(text))
    if not matches:
        return _parse_header_meta(text), []

    meta = _parse_header_meta(text[: matches[0].start()])
    blocks: list[tuple[int, str]] = []
    inferred_prefix = ""
    for idx, m in enumerate(matches):
        prefix_cand = (m.group(1) or m.group(3) or "").strip(" ·-—_《》")
        if prefix_cand and not inferred_prefix:
            inferred_prefix = prefix_cand
        qno = int(m.group(2) or m.group(4))
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        body = text[start:end]
        body = _BLOCK_END_RE.split(body, maxsplit=1)[0].strip()
        blocks.append((qno, body))
    if inferred_prefix and not any(k in meta for k in ("来源名称", "试卷名称", "试卷", "名称", "标题")):
        meta["标题"] = inferred_prefix
    return meta, blocks


def _parse_regions(raw: str) -> list[list[float]]:
    """解析 '1, 120, 60, 310, 940; 2, 50, 60, 220, 940' 形式的 0~1000 归一化区域。"""
    regions: list[list[float]] = []
    for part in re.split(r"[;；]+", raw or ""):
        nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", part)]
        if len(nums) >= 5:
            page_no, ymin, xmin, ymax, xmax = nums[:5]
            if ymax > ymin and xmax > xmin and page_no >= 1:
                regions.append([int(page_no), ymin, xmin, ymax, xmax])
    return regions


def parse_questions_markdown(md_text: str) -> dict[str, Any]:
    """解析单段 questions.md，返回试卷级元信息与题目候选列表。"""
    meta, blocks = _split_question_blocks(md_text)
    source_name = clean_exam_title(
        meta.get("来源名称")
        or meta.get("试卷名称")
        or meta.get("试卷")
        or meta.get("名称")
        or meta.get("标题")
        or ""
    )
    raw_short = (
        meta.get("来源简称")
        or meta.get("试卷简称")
        or meta.get("简称")
        or ""
    ).strip().strip("《》()（）")
    short_name = raw_short or summarize_source_name(source_name)
    subject_id = map_subject_code(meta.get("学科") or meta.get("科目") or "")
    paper_tags = parse_tags_list(
        meta.get("整卷标签") or meta.get("试卷标签") or meta.get("标签") or ""
    )

    items: list[dict[str, Any]] = []
    for qno, body in blocks:
        img_refs: list[str] = []
        regions: list[list[float]] = []
        qtype = UNSET_CODE
        diff, diff_set = 3, 0
        tags: list[str] = []
        stem_lines: list[str] = []
        in_stem = False

        for line in body.splitlines():
            s = line.strip()
            if not s:
                if in_stem and stem_lines:
                    stem_lines.append("")
                continue
            kv = re.match(
                r"^(题图|截图|图片|区域|坐标|bbox|题型|难度|标签|知识点|题干摘要|题干|文字)\s*[:：]\s*(.*)$",
                s,
                re.IGNORECASE,
            )
            if kv:
                key = kv.group(1).lower()
                val = kv.group(2).strip()
                in_stem = False
                if key in ("题图", "截图", "图片"):
                    refs = [
                        x.strip().strip("`'\"").replace("\\", "/")
                        for x in re.split(r"[,，;；]+", val)
                        if x.strip()
                    ]
                    img_refs.extend(refs)
                elif key in ("区域", "坐标", "bbox"):
                    regions.extend(_parse_regions(val))
                elif key == "题型":
                    qtype = map_question_type(val)
                elif key == "难度":
                    diff, diff_set = parse_difficulty(val)
                elif key in ("标签", "知识点"):
                    tags = parse_tags_list(val)
                elif key in ("题干摘要", "题干", "文字"):
                    if val:
                        stem_lines.append(val)
                    in_stem = True
            else:
                # Markdown 图片语法 ![...](images/q_001.png) 兼容识别
                md_imgs = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", s)
                if md_imgs:
                    for ref in md_imgs:
                        img_refs.append(ref.strip().replace("\\", "/"))
                else:
                    stem_lines.append(s)

        # 合并试卷级标签到单题标签（不重名）
        merged_tags = list(dict.fromkeys([*paper_tags, *tags]))[:MAX_TAGS_PER_QUESTION]
        items.append({
            "qno": qno,
            "img_refs": img_refs,
            "regions": regions,
            "question_type": qtype,
            "difficulty": diff,
            "difficulty_set": diff_set,
            "tags": merged_tags,
            "question_text": "\n".join(stem_lines).strip(),
        })

    return {
        "source_name": source_name,
        "short_name": short_name,
        "subject_id": subject_id,
        "paper_tags": paper_tags,
        "items": items,
    }


def parse_answers_markdown(md_text: str) -> dict[str, Any]:
    """解析单段 answers.md，返回试卷级元信息与按题号组织的答案解析列表。"""
    meta, blocks = _split_question_blocks(md_text)
    source_name = clean_exam_title(
        meta.get("来源名称")
        or meta.get("试卷名称")
        or meta.get("试卷")
        or meta.get("名称")
        or meta.get("标题")
        or ""
    )
    raw_short = (
        meta.get("来源简称")
        or meta.get("试卷简称")
        or meta.get("简称")
        or ""
    ).strip().strip("《》()（）")
    short_name = raw_short or summarize_source_name(source_name)
    subject_id = map_subject_code(meta.get("学科") or meta.get("科目") or "")
    default_origin = normalize_answer_origin(meta.get("答案来源") or meta.get("来源") or "AI生成")

    items: list[dict[str, Any]] = []
    for qno, body in blocks:
        origin = default_origin
        qtype = UNSET_CODE
        diff, diff_set = 3, 0
        tags: list[str] = []
        img_refs: list[str] = []
        ans_lines: list[str] = []
        ana_lines: list[str] = []
        current_field = ""  # 'answer' | 'analysis'

        for line in body.splitlines():
            stripped = line.strip()
            # 仅在未进入 <svg> 块时识别顶层字段头
            kv = re.match(
                r"^(?:【(答案来源|来源|题型|难度|标签|知识点|配图|图片|答案|解析|解答)】"
                r"|(答案来源|来源|题型|难度|标签|知识点|配图|图片|答案|解析|解答)\s*[:：])\s*(.*)$",
                stripped,
            )
            if kv:
                key = (kv.group(1) or kv.group(2) or "").strip()
                val = (kv.group(3) or "").strip()
                if key in ("答案来源", "来源"):
                    origin = normalize_answer_origin(val)
                    current_field = ""
                elif key == "题型":
                    qtype = map_question_type(val)
                    current_field = ""
                elif key == "难度":
                    diff, diff_set = parse_difficulty(val)
                    current_field = ""
                elif key in ("标签", "知识点"):
                    tags = parse_tags_list(val)
                    current_field = ""
                elif key in ("配图", "图片"):
                    refs = [
                        x.strip().strip("`'\"").replace("\\", "/")
                        for x in re.split(r"[,，;；]+", val)
                        if x.strip()
                    ]
                    img_refs.extend(refs)
                    current_field = ""
                elif key == "答案":
                    current_field = "answer"
                    if val:
                        ans_lines.append(val)
                elif key in ("解析", "解答"):
                    current_field = "analysis"
                    if val:
                        ana_lines.append(val)
                continue

            md_imgs = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", stripped)
            if md_imgs and "<svg" not in stripped.lower():
                for ref in md_imgs:
                    img_refs.append(ref.strip().replace("\\", "/"))
                continue

            if current_field == "answer":
                ans_lines.append(line)
            elif current_field == "analysis":
                ana_lines.append(line)
            else:
                # 若未显式写「答案：」「解析：」，整段归入解析/答案正文
                ana_lines.append(line)

        raw_ans = "\n".join(ans_lines).strip()
        raw_ana_full = "\n".join(ana_lines).strip()
        # 提取答案与解析中的全部 <svg> 代码块
        ans_clean, svgs_1 = extract_svg_blocks(raw_ans)
        ana_clean, svgs_2 = extract_svg_blocks(raw_ana_full)
        svg_blocks = [*svgs_1, *svgs_2]

        if not ans_clean and ana_clean and len(ana_clean) <= 40 and "\n" not in ana_clean:
            ans_clean, ana_clean = ana_clean, ""

        items.append({
            "qno": qno,
            "answer_origin": origin,
            "question_type": qtype,
            "difficulty": diff,
            "difficulty_set": diff_set,
            "tags": tags,
            "img_refs": img_refs,
            "raw_answer": ans_clean,
            "raw_analysis": ana_clean,
            "svg_blocks": svg_blocks,
        })

    return {
        "source_name": source_name,
        "short_name": short_name,
        "subject_id": subject_id,
        "items": items,
    }


# ------------------------------------------------------------------ 图片匹配与坐标裁切
def _match_image_in_zip(
    images: dict[str, bytes],
    refs: list[str],
    qno: int,
    *,
    scope_dir: str = "",
    allow_qno_fallback: bool = True,
) -> list[tuple[str, bytes]]:
    """在 zip 图片字典中查找本题关联图片，支持子目录隔离（多卷合包不串图）、精确路径、文件名与 q_001 匹配。"""
    matched: list[tuple[str, bytes]] = []
    used_keys: set[str] = set()
    norm_scope = (scope_dir or "").strip().strip("/")
    if norm_scope == ".":
        norm_scope = ""

    scoped_images = (
        {k: v for k, v in images.items() if k.startswith(f"{norm_scope}/")}
        if norm_scope
        else images
    )
    scoped_by_basename = {Path(k).name.lower(): (k, v) for k, v in scoped_images.items()}
    global_by_basename = {Path(k).name.lower(): (k, v) for k, v in images.items()}

    for ref in refs:
        clean = ref.lstrip("./")
        # 1) 若当前试卷位于子目录，优先匹配 `<scope_dir>/images/q_001.png`
        if norm_scope:
            scoped_key = f"{norm_scope}/{clean}"
            if scoped_key in images and scoped_key not in used_keys:
                matched.append((Path(scoped_key).suffix.lower() or ".png", images[scoped_key]))
                used_keys.add(scoped_key)
                continue
        # 2) 精确相对路径匹配（如根 questions.md 引用 `01_鼓楼/images/q_001.png`）
        if clean in images and clean not in used_keys:
            matched.append((Path(clean).suffix.lower() or ".png", images[clean]))
            used_keys.add(clean)
            continue
        # 3) 先在当前子目录内按文件名查找，避免跨试卷重名 `q_001.png` 串图
        base = Path(clean).name.lower()
        if base in scoped_by_basename:
            orig_k, data = scoped_by_basename[base]
            if orig_k not in used_keys:
                matched.append((Path(orig_k).suffix.lower() or ".png", data))
                used_keys.add(orig_k)
                continue
        if not norm_scope and base in global_by_basename:
            orig_k, data = global_by_basename[base]
            if orig_k not in used_keys:
                matched.append((Path(orig_k).suffix.lower() or ".png", data))
                used_keys.add(orig_k)

    if matched or not allow_qno_fallback:
        return matched

    # 按题号命名约定兜底：仅在当前试卷的作用域图片池内查找
    pat = re.compile(rf"^(?:q[_-]?)?0*{qno}(?:[_-][a-z0-9]+)?$", re.IGNORECASE)
    for k in sorted(scoped_images.keys()):
        stem = Path(k).stem
        if pat.match(stem) and k not in used_keys:
            matched.append((Path(k).suffix.lower() or ".png", scoped_images[k]))
            used_keys.add(k)
    return matched


def _save_normalized_png(img_bytes: bytes, out_path: Path) -> Path:
    """将任意格式图片统一转为 RGB 白底 PNG 保存，确保后续 PDF 嵌入无透明黑底隐患。"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(img_bytes)) as im:
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            rgba = im.convert("RGBA")
            bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            rgb = Image.alpha_composite(bg, rgba).convert("RGB")
        else:
            rgb = im.convert("RGB")
        rgb.save(out_path, format="PNG")
    return out_path


def _crop_regions_from_original(
    orig_bytes: bytes,
    orig_filename: str,
    regions: list[list[float]],
    batch_dir: Path,
    qno: int,
    dpi: int = 300,
) -> list[str]:
    """根据 Gemini 标注的 0~1000 归一化区域 [page, ymin, xmin, ymax, xmax] 从原卷裁切 300 DPI PNG。"""
    if not orig_bytes or not regions:
        return []
    ext = Path(orig_filename or "").suffix.lower()
    saved_rels: list[str] = []

    if ext == ".pdf" or orig_bytes[:4] == b"%PDF":
        doc = pymupdf.open(stream=orig_bytes, filetype="pdf")
        try:
            for idx, reg in enumerate(regions):
                pno, ymin, xmin, ymax, xmax = int(reg[0]), reg[1], reg[2], reg[3], reg[4]
                if pno < 1 or pno > len(doc):
                    continue
                page = doc[pno - 1]
                pw, ph = page.rect.width, page.rect.height
                x0 = max(0.0, min(pw, xmin / 1000.0 * pw - 2.0))
                y0 = max(0.0, min(ph, ymin / 1000.0 * ph - 2.0))
                x1 = max(x0 + 4.0, min(pw, xmax / 1000.0 * pw + 2.0))
                y1 = max(y0 + 4.0, min(ph, ymax / 1000.0 * ph + 2.0))
                pix = page.get_pixmap(clip=pymupdf.Rect(x0, y0, x1, y1), dpi=dpi, alpha=False)
                out_p = batch_dir / f"q_{qno:03d}_{idx + 1}_{file_stamp()}.png"
                out_p.parent.mkdir(parents=True, exist_ok=True)
                pix.save(out_p)
                rel = to_rel(out_p)
                if rel:
                    saved_rels.append(rel)
        finally:
            doc.close()
    else:
        with Image.open(io.BytesIO(orig_bytes)) as im:
            rgb = im.convert("RGB")
            iw, ih = rgb.size
            for idx, reg in enumerate(regions):
                _, ymin, xmin, ymax, xmax = reg[:5]
                x0 = max(0, min(iw, int(xmin / 1000.0 * iw)))
                y0 = max(0, min(ih, int(ymin / 1000.0 * ih)))
                x1 = max(x0 + 4, min(iw, int(xmax / 1000.0 * iw)))
                y1 = max(y0 + 4, min(ih, int(ymax / 1000.0 * ih)))
                out_p = batch_dir / f"q_{qno:03d}_{idx + 1}_{file_stamp()}.png"
                out_p.parent.mkdir(parents=True, exist_ok=True)
                rgb.crop((x0, y0, x1, y1)).save(out_p, format="PNG")
                rel = to_rel(out_p)
                if rel:
                    saved_rels.append(rel)
    return saved_rels


def _render_item_answer_previews(
    item: dict[str, Any],
    batch_dir: Path,
) -> list[str]:
    """为单道候选题目重新生成 300 DPI 公式卡片 PNG + SVG 作图 PNG + 附加图片列表。"""
    # 清理旧的自动生成预览图（保留用户上传/压缩包自带的 extra_a_image_paths）
    extra_paths = set(item.get("extra_a_image_paths") or [])
    for old_rel in item.get("a_preview_paths") or []:
        if old_rel not in extra_paths:
            old_p = from_rel(old_rel)
            if old_p and old_p.exists() and AI_BATCHES_DIR in old_p.parents:
                try:
                    old_p.unlink()
                except OSError:
                    pass

    qno = int(item.get("qno") or 0)
    ekey = str(item.get("exam_key") or "").strip()
    prefix_tag = f"{ekey}_" if ekey else ""
    raw_ans = (item.get("raw_answer") or "").strip()
    raw_ana = (item.get("raw_analysis") or "").strip()
    svg_blocks = [s for s in (item.get("svg_blocks") or []) if s and s.strip()]

    previews: list[str] = []
    stamp = file_stamp()

    if raw_ans or raw_ana:
        card_out = unique_path(batch_dir, f"{prefix_tag}ans_card_{qno:03d}_{stamp}", ".png")
        rendered_card = render_answer_card_png(raw_ans, raw_ana, card_out, dpi=300)
        if rendered_card and rendered_card.exists():
            rel = to_rel(rendered_card)
            if rel:
                previews.append(rel)

    for idx, svg_xml in enumerate(svg_blocks, 1):
        svg_out = unique_path(batch_dir, f"{prefix_tag}ans_svg_{qno:03d}_{idx}_{stamp}", ".png")
        rendered_svg = render_svg_to_png(svg_xml, svg_out, dpi=300)
        if rendered_svg and rendered_svg.exists():
            rel = to_rel(rendered_svg)
            if rel:
                previews.append(rel)

    for ext_rel in item.get("extra_a_image_paths") or []:
        if ext_rel and ext_rel not in previews:
            previews.append(ext_rel)

    item["a_preview_paths"] = previews
    item["has_answer"] = bool(previews or raw_ans or raw_ana)
    return previews


# ------------------------------------------------------------------ 解析上传的题目文件 / 答案文件（兼容单卷与多卷合包）
_DOC_IGNORE_NAMES = {"readme.md", "gemini.md", "agents.md", "claude.md"}
_GENERIC_DIR_NAMES = {"", ".", "images", "imgs", "img", "crops", "assets", "questions", "answers", "题目包", "答案包"}
_GENERIC_MD_STEMS = {"questions", "question", "answers", "answer", "题目", "试题", "答案", "解析", "答案解析"}


def _norm_match_key(raw: str) -> str:
    s = clean_exam_title(raw or "")
    s = re.sub(r"^\d{1,2}[\s._-]+(?=\S)", "", s)
    return re.sub(r"[\s_\-—·()（）《》\[\]【】]", "", s).lower()


def _infer_section_fallback_name(scope_dir: str, rel_md_name: str, upload_filename: str, multi_count: int, idx: int) -> str:
    if scope_dir and scope_dir != ".":
        parts = [p for p in scope_dir.split("/") if p and p.lower() not in _GENERIC_DIR_NAMES]
        if parts:
            cand = clean_exam_title(re.sub(r"^\d{1,2}[\s._-]+(?=\S)", "", parts[-1]))
            if cand:
                return cand
    stem = Path(rel_md_name or "").stem
    if stem and stem.lower() not in _GENERIC_MD_STEMS:
        cand = clean_exam_title(re.sub(r"^\d{1,2}[\s._-]+(?=\S)", "", stem))
        if cand:
            return cand
    base = clean_exam_title(upload_filename) or Path(upload_filename or "导入试卷").stem
    return f"{base}_试卷{idx + 1}" if multi_count > 1 else base


def _unpack_question_upload_sections(
    q_bytes: bytes,
    q_filename: str,
) -> tuple[list[dict[str, Any]], dict[str, bytes]]:
    """解包题目上传文件（支持单卷/多卷子目录 zip、单文件多段 `=== 试卷信息 ===` md、纯截图 zip）。"""
    ext = Path(q_filename or "").suffix.lower()
    if ext == ".zip":
        texts, images = _extract_zip_entries(q_bytes)
        usable_texts = [
            (name, content)
            for name, content in texts
            if Path(name).name.lower() not in _DOC_IGNORE_NAMES
        ]
        q_named = [
            (name, content)
            for name, content in usable_texts
            if any(k in Path(name).name.lower() for k in ("question", "题目", "试题"))
        ]
        if q_named:
            picked_texts = sorted(q_named, key=lambda x: x[0])
        else:
            non_ans = [
                (name, content)
                for name, content in usable_texts
                if not any(k in Path(name).name.lower() for k in ("answer", "答案", "解析"))
            ]
            picked_texts = sorted(non_ans or usable_texts, key=lambda x: x[0])

        sections: list[dict[str, Any]] = []
        raw_pairs: list[tuple[str, str, str]] = []
        for rel_name, content in picked_texts:
            sdir = Path(rel_name).parent.as_posix()
            if sdir == ".":
                sdir = ""
            for chunk in _split_exam_markdown_sections(content):
                raw_pairs.append((sdir, rel_name, chunk))

        for idx, (sdir, rel_name, chunk) in enumerate(raw_pairs):
            parsed = parse_questions_markdown(chunk)
            if not parsed.get("items"):
                continue
            if not parsed["source_name"]:
                parsed["source_name"] = _infer_section_fallback_name(
                    sdir, rel_name, q_filename, len(raw_pairs), idx
                )
            if not parsed.get("short_name"):
                parsed["short_name"] = summarize_source_name(parsed["source_name"])
            parsed["scope_dir"] = sdir
            sections.append(parsed)

        if sections:
            return sections, images

        # 纯截图 zip（无 md）：若包含多个试卷子文件夹则按子文件夹分卷，否则归为单卷
        folder_buckets: dict[str, list[str]] = {}
        for img_key in sorted(images.keys()):
            parts = [p for p in Path(img_key).parts[:-1] if p.lower() not in _GENERIC_DIR_NAMES]
            folder_key = parts[-1] if parts else ""
            folder_buckets.setdefault(folder_key, []).append(img_key)

        for idx, (folder_key, img_keys) in enumerate(folder_buckets.items()):
            auto_items: list[dict[str, Any]] = []
            grouped: dict[int, list[str]] = {}
            fallback_no = 1
            for img_key in img_keys:
                m = re.search(r"(\d+)", Path(img_key).stem)
                qno = int(m.group(1)) if m else fallback_no
                fallback_no = max(fallback_no, qno + 1)
                grouped.setdefault(qno, []).append(img_key)
            for qno in sorted(grouped.keys()):
                auto_items.append({
                    "qno": qno,
                    "img_refs": grouped[qno],
                    "regions": [],
                    "question_type": UNSET_CODE,
                    "difficulty": 3,
                    "difficulty_set": 0,
                    "tags": [],
                    "question_text": "",
                })
            if not auto_items:
                continue
            sname = (
                clean_exam_title(re.sub(r"^\d{1,2}[\s._-]+(?=\S)", "", folder_key))
                if folder_key
                else (clean_exam_title(q_filename) or Path(q_filename).stem)
            )
            sections.append({
                "source_name": sname,
                "short_name": summarize_source_name(sname),
                "subject_id": UNSET_CODE,
                "paper_tags": [],
                "scope_dir": "",
                "items": auto_items,
            })
        return sections, images

    # .md / .txt 纯文本（支持单卷或内含多段 `=== 试卷信息 ===` 的多卷文本）
    md_text = _decode_text_bytes(q_bytes)
    chunks = _split_exam_markdown_sections(md_text)
    sections = []
    for idx, chunk in enumerate(chunks):
        parsed = parse_questions_markdown(chunk)
        if not parsed.get("items"):
            continue
        if not parsed["source_name"]:
            parsed["source_name"] = _infer_section_fallback_name("", q_filename, q_filename, len(chunks), idx)
        if not parsed.get("short_name"):
            parsed["short_name"] = summarize_source_name(parsed["source_name"])
        parsed["scope_dir"] = ""
        sections.append(parsed)
    return sections, {}


def _unpack_answer_upload_sections(
    a_bytes: bytes,
    a_filename: str,
) -> tuple[list[dict[str, Any]], dict[str, bytes]]:
    """解包答案上传文件（支持单卷/多卷子目录 zip、单文件多段 `=== 试卷信息 ===` md、纯截图 zip）。"""
    ext = Path(a_filename or "").suffix.lower()
    if ext == ".zip":
        texts, images = _extract_zip_entries(a_bytes)
        usable_texts = [
            (name, content)
            for name, content in texts
            if Path(name).name.lower() not in _DOC_IGNORE_NAMES
        ]
        a_named = [
            (name, content)
            for name, content in usable_texts
            if any(k in Path(name).name.lower() for k in ("answer", "答案", "解析"))
        ]
        if a_named:
            picked_texts = sorted(a_named, key=lambda x: x[0])
        else:
            non_q = [
                (name, content)
                for name, content in usable_texts
                if not any(k in Path(name).name.lower() for k in ("question", "题目", "试题"))
            ]
            picked_texts = sorted(non_q or usable_texts, key=lambda x: x[0])

        sections: list[dict[str, Any]] = []
        raw_pairs: list[tuple[str, str, str]] = []
        for rel_name, content in picked_texts:
            sdir = Path(rel_name).parent.as_posix()
            if sdir == ".":
                sdir = ""
            for chunk in _split_exam_markdown_sections(content):
                raw_pairs.append((sdir, rel_name, chunk))

        for idx, (sdir, rel_name, chunk) in enumerate(raw_pairs):
            parsed = parse_answers_markdown(chunk)
            if not parsed.get("items"):
                continue
            if not parsed["source_name"]:
                parsed["source_name"] = _infer_section_fallback_name(
                    sdir, rel_name, a_filename, len(raw_pairs), idx
                )
            if not parsed.get("short_name"):
                parsed["short_name"] = summarize_source_name(parsed["source_name"])
            parsed["scope_dir"] = sdir
            sections.append(parsed)

        if sections:
            return sections, images

        # 纯答案截图 zip
        auto_items: list[dict[str, Any]] = []
        grouped: dict[int, list[str]] = {}
        fallback_no = 1
        for img_key in sorted(images.keys()):
            m = re.search(r"(\d+)", Path(img_key).stem)
            qno = int(m.group(1)) if m else fallback_no
            fallback_no = max(fallback_no, qno + 1)
            grouped.setdefault(qno, []).append(img_key)
        for qno in sorted(grouped.keys()):
            auto_items.append({
                "qno": qno,
                "answer_origin": "original",
                "question_type": UNSET_CODE,
                "difficulty": 3,
                "difficulty_set": 0,
                "tags": [],
                "img_refs": grouped[qno],
                "raw_answer": "",
                "raw_analysis": "",
                "svg_blocks": [],
            })
        if auto_items:
            sections.append({
                "source_name": clean_exam_title(a_filename),
                "short_name": summarize_source_name(a_filename),
                "subject_id": UNSET_CODE,
                "scope_dir": "",
                "items": auto_items,
            })
        return sections, images

    md_text = _decode_text_bytes(a_bytes)
    chunks = _split_exam_markdown_sections(md_text)
    sections = []
    for chunk in chunks:
        parsed = parse_answers_markdown(chunk)
        if not parsed.get("items"):
            continue
        parsed["scope_dir"] = ""
        sections.append(parsed)
    return sections, {}


def _pair_answer_sections(
    q_sections: list[dict[str, Any]],
    a_sections: list[dict[str, Any]],
) -> dict[int, dict[str, Any]]:
    """将多份（或单份）题目试卷段与答案试卷段精准配对，返回 {q_idx: a_section}。"""
    if not q_sections or not a_sections:
        return {}
    if len(q_sections) == 1 and len(a_sections) == 1:
        return {0: a_sections[0]}

    paired: dict[int, dict[str, Any]] = {}
    used_a: set[int] = set()

    q_names = [_norm_match_key(s.get("source_name") or "") for s in q_sections]
    a_names = [_norm_match_key(s.get("source_name") or "") for s in a_sections]
    q_dirs = [_norm_match_key(Path(s.get("scope_dir") or "").name) for s in q_sections]
    a_dirs = [_norm_match_key(Path(s.get("scope_dir") or "").name) for s in a_sections]
    q_shorts = [_norm_match_key(s.get("short_name") or summarize_source_name(s.get("source_name") or "")) for s in q_sections]
    a_shorts = [_norm_match_key(s.get("short_name") or summarize_source_name(s.get("source_name") or "")) for s in a_sections]

    # 第 1 轮：精确来源名称匹配
    for qi, qn in enumerate(q_names):
        if not qn:
            continue
        for ai, an in enumerate(a_names):
            if ai not in used_a and an and qn == an:
                paired[qi] = a_sections[ai]
                used_a.add(ai)
                break

    # 第 2 轮：子目录名一致匹配（如 01_鼓楼期中/questions.md <-> 01_鼓楼期中/answers.md）
    for qi, qd in enumerate(q_dirs):
        if qi in paired or not qd:
            continue
        for ai, ad in enumerate(a_dirs):
            if ai not in used_a and ad and qd == ad:
                paired[qi] = a_sections[ai]
                used_a.add(ai)
                break

    # 第 3 轮：包含关系或简称+学科匹配
    for qi, qsec in enumerate(q_sections):
        if qi in paired:
            continue
        qn, qs = q_names[qi], q_shorts[qi]
        qsub = qsec.get("subject_id") or UNSET_CODE
        for ai, asec in enumerate(a_sections):
            if ai in used_a:
                continue
            an, ash = a_names[ai], a_shorts[ai]
            asub = asec.get("subject_id") or UNSET_CODE
            sub_compat = (qsub == UNSET_CODE or asub == UNSET_CODE or qsub == asub)
            if not sub_compat:
                continue
            if (qn and an and len(min(qn, an, key=len)) >= 4 and (qn in an or an in qn)) or (
                qs and ash and qs == ash
            ):
                paired[qi] = asec
                used_a.add(ai)
                break

    # 第 4 轮：若题目卷数与答案卷数相等，剩余未显式命名卷按顺序一一对应
    if len(q_sections) == len(a_sections):
        rem_q = [i for i in range(len(q_sections)) if i not in paired]
        rem_a = [i for i in range(len(a_sections)) if i not in used_a]
        for qi, ai in zip(rem_q, rem_a):
            paired[qi] = a_sections[ai]

    return paired


# ------------------------------------------------------------------ 批次创建与追加入库前管理
def create_new_exam_batch(
    q_bytes: bytes,
    q_filename: str,
    *,
    a_bytes: bytes | None = None,
    a_filename: str = "",
    orig_bytes: bytes | None = None,
    orig_filename: str = "",
    override_source_name: str = "",
    override_subject_id: str = "",
) -> ServiceResult:
    """解析单份或多份合包题目（＋可选答案包＋可选原卷）并写入待审核区，绝不直接入正式题库。"""
    ensure_dirs()
    if not q_bytes:
        return ServiceResult(False, "请先选择要上传的题目包（.zip）或题目拆解文件（.md / .txt）")

    try:
        q_sections, q_images = _unpack_question_upload_sections(q_bytes, q_filename)
    except zipfile.BadZipFile:
        return ServiceResult(False, "题目压缩包损坏或不是有效的 .zip 文件")
    except Exception as exc:
        logger.exception("解析题目拆解文件失败")
        return ServiceResult(False, f"解析题目文件失败：{exc}")

    if not q_sections:
        return ServiceResult(
            False,
            "未在题目文件中识别到 `=== 第 N 题 ===` 格式的题目块或题图，请检查是否使用了规范提示词生成。",
        )

    a_sections: list[dict[str, Any]] = []
    a_images: dict[str, bytes] = {}
    if a_bytes:
        try:
            a_sections, a_images = _unpack_answer_upload_sections(a_bytes, a_filename)
        except zipfile.BadZipFile:
            return ServiceResult(False, "答案压缩包损坏或不是有效的 .zip 文件")
        except Exception as exc:
            logger.exception("解析答案文件失败")
            return ServiceResult(False, f"解析答案文件失败：{exc}")

    paired_a_map = _pair_answer_sections(q_sections, a_sections)
    is_multi_exam = len(q_sections) > 1
    manual_name = override_source_name.strip().strip("《》").strip()

    exams_meta: list[dict[str, Any]] = []
    for sec_idx, qsec in enumerate(q_sections):
        ekey = f"exam_{sec_idx + 1}"
        matched_asec = paired_a_map.get(sec_idx) or {}
        if not is_multi_exam and manual_name:
            sname = manual_name
        else:
            sname = (
                clean_exam_title(qsec.get("source_name") or "")
                or clean_exam_title(q_filename)
                or Path(q_filename).stem
            )
        sshort = (qsec.get("short_name") or "").strip()
        if (not is_multi_exam and manual_name) or not sshort:
            sshort = summarize_source_name(sname)

        sec_sub = qsec.get("subject_id") or UNSET_CODE
        a_sub = matched_asec.get("subject_id") or UNSET_CODE
        if not is_multi_exam and override_subject_id and override_subject_id != UNSET_CODE:
            final_sub = override_subject_id
        elif sec_sub != UNSET_CODE:
            final_sub = sec_sub
        elif a_sub != UNSET_CODE:
            final_sub = a_sub
        elif override_subject_id and override_subject_id != UNSET_CODE:
            final_sub = override_subject_id
        else:
            final_sub = UNSET_CODE

        exams_meta.append({
            "exam_key": ekey,
            "source_name": sname,
            "short_name": sshort,
            "subject_id": final_sub,
            "paper_tags": qsec.get("paper_tags") or [],
            "scope_dir": qsec.get("scope_dir") or "",
            "committed_source_id": None,
        })

    if is_multi_exam:
        first_label = exams_meta[0]["short_name"] or exams_meta[0]["source_name"]
        batch_title = manual_name or f"{first_label} 等 {len(exams_meta)} 份试卷"
        distinct_subs = {e["subject_id"] for e in exams_meta if e["subject_id"] != UNSET_CODE}
        batch_sub = next(iter(distinct_subs)) if len(distinct_subs) == 1 else UNSET_CODE
        batch_tags: list[str] = []
    else:
        batch_title = exams_meta[0]["source_name"]
        batch_sub = exams_meta[0]["subject_id"]
        batch_tags = exams_meta[0]["paper_tags"]

    batch_id = ai_batch_repo.create_batch(
        batch_mode="new_exam",
        source_name=batch_title,
        subject_id=batch_sub,
        paper_tags=batch_tags,
        items=[],
        exams=exams_meta,
    )
    batch_dir = AI_BATCHES_DIR / batch_id
    batch_dir.mkdir(parents=True, exist_ok=True)

    orig_rel: str | None = None
    orig_ftype = ""
    if orig_bytes and orig_filename:
        ext = Path(orig_filename).suffix.lower()
        orig_ftype = "pdf" if ext == ".pdf" else ext.lstrip(".")
        orig_out = unique_path(batch_dir, "orig", ext or ".pdf")
        orig_out.write_bytes(orig_bytes)
        orig_rel = to_rel(orig_out)

    staged_items: list[dict[str, Any]] = []
    missing_img_labels: list[str] = []

    for sec_idx, qsec in enumerate(q_sections):
        emeta = exams_meta[sec_idx]
        ekey = emeta["exam_key"]
        sdir = qsec.get("scope_dir") or ""
        matched_asec = paired_a_map.get(sec_idx) or {}
        a_sdir = matched_asec.get("scope_dir") or ""
        ans_by_qno = {int(ait["qno"]): ait for ait in (matched_asec.get("items") or [])}
        allow_root_fallback = (not is_multi_exam) or bool(sdir)

        for qraw in qsec.get("items") or []:
            qno = int(qraw["qno"])
            q_rels: list[str] = []

            matched_imgs = _match_image_in_zip(
                q_images,
                qraw.get("img_refs") or [],
                qno,
                scope_dir=sdir,
                allow_qno_fallback=allow_root_fallback,
            )
            for idx, (_, raw_img) in enumerate(matched_imgs, 1):
                out_p = unique_path(batch_dir, f"{ekey}_q_{qno:03d}_{idx}", ".png")
                _save_normalized_png(raw_img, out_p)
                rel = to_rel(out_p)
                if rel:
                    q_rels.append(rel)

            if not q_rels and qraw.get("regions") and orig_bytes and not is_multi_exam:
                q_rels = _crop_regions_from_original(
                    orig_bytes, orig_filename, qraw["regions"], batch_dir, qno, dpi=300
                )

            if not q_rels:
                missing_img_labels.append(
                    f"{emeta['short_name']}第{qno}题" if is_multi_exam else str(qno)
                )

            araw = ans_by_qno.get(qno) or {}
            qtype = qraw.get("question_type") or UNSET_CODE
            if qtype == UNSET_CODE and araw.get("question_type"):
                qtype = araw["question_type"]

            diff = int(qraw.get("difficulty") or 3)
            diff_set = int(qraw.get("difficulty_set") or 0)
            if not diff_set and araw.get("difficulty_set"):
                diff = int(araw.get("difficulty") or 3)
                diff_set = 1

            merged_tags = list(
                dict.fromkeys([*(qraw.get("tags") or []), *(araw.get("tags") or [])])
            )[:MAX_TAGS_PER_QUESTION]

            extra_a_rels: list[str] = []
            if araw and a_images:
                matched_a_imgs = _match_image_in_zip(
                    a_images,
                    araw.get("img_refs") or [],
                    qno,
                    scope_dir=a_sdir,
                    allow_qno_fallback=bool(
                        (not is_multi_exam or bool(a_sdir))
                        and not araw.get("raw_answer")
                        and not araw.get("raw_analysis")
                    ),
                )
                for idx, (_, raw_a) in enumerate(matched_a_imgs, 1):
                    a_out = unique_path(batch_dir, f"{ekey}_a_img_{qno:03d}_{idx}", ".png")
                    _save_normalized_png(raw_a, a_out)
                    rel = to_rel(a_out)
                    if rel:
                        extra_a_rels.append(rel)

            candidate: dict[str, Any] = {
                "exam_key": ekey,
                "exam_source_name": emeta["source_name"],
                "exam_short_name": emeta["short_name"],
                "qno": qno,
                "question_id": None,
                "q_image_paths": q_rels,
                "regions": qraw.get("regions") or [],
                "question_text": qraw.get("question_text") or "",
                "question_type": qtype,
                "difficulty": diff,
                "difficulty_set": diff_set,
                "tags": merged_tags,
                "answer_origin": araw.get("answer_origin") or ("ai" if araw else ""),
                "raw_answer": araw.get("raw_answer") or "",
                "raw_analysis": araw.get("raw_analysis") or "",
                "svg_blocks": araw.get("svg_blocks") or [],
                "extra_a_image_paths": extra_a_rels,
                "a_preview_paths": [],
                "has_answer": False,
                "status": "pending",
                "committed_question_id": None,
            }
            _render_item_answer_previews(candidate, batch_dir)
            staged_items.append(candidate)

    ai_batch_repo.update_batch(
        batch_id,
        orig_file_path=orig_rel,
        orig_file_type=orig_ftype,
        items=staged_items,
        exams=exams_meta,
    )
    paired_cnt = sum(1 for it in staged_items if it.get("has_answer"))
    system_repo.log_action(
        "ai_import.create_batch",
        "ai_batch",
        batch_id,
        {"mode": "new_exam", "exams": len(exams_meta), "items": len(staged_items), "paired_answers": paired_cnt},
    )

    exam_prefix = f"共识别 {len(exams_meta)} 份原试卷、" if is_multi_exam else "共 "
    msg = (
        f"已解析进入待审核区：{exam_prefix}{len(staged_items)} 道题目"
        + (f"（已自动配对渲染 {paired_cnt} 道答案解析）" if paired_cnt else "（暂未附带答案，可核对题目入库或稍后补传答案）")
        + "。请在下方核对并勾选确认后正式入库。"
    )
    if missing_img_labels:
        preview_nos = "、".join(missing_img_labels[:8])
        msg += f" 注意：{preview_nos} 缺少题图截图，请补充上传原卷或单题补传题图后再入库。"

    return ServiceResult(
        True,
        msg,
        {"batch_id": batch_id, "count": len(staged_items), "exam_count": len(exams_meta)},
    )


def _effective_exams_for_batch(batch: dict[str, Any]) -> list[dict[str, Any]]:
    """获取批次内的试卷元信息列表（自动兼容 v10/v11 历史单卷批次）。"""
    exams = batch.get("exams") or []
    if exams:
        return exams
    sname = batch.get("source_name") or "AI拆解导入试卷"
    return [{
        "exam_key": "exam_1",
        "source_name": sname,
        "short_name": summarize_source_name(sname),
        "subject_id": batch.get("subject_id") or UNSET_CODE,
        "paper_tags": batch.get("paper_tags") or [],
        "scope_dir": "",
        "committed_source_id": batch.get("committed_source_id"),
    }]


def attach_answers_to_pending_batch(
    batch_id: str,
    a_bytes: bytes,
    a_filename: str,
) -> ServiceResult:
    """给已在待审核区中的单卷或多卷 new_exam 批次追加/更新答案解析文件。"""
    batch = ai_batch_repo.get_batch(batch_id)
    if not batch:
        return ServiceResult(False, "待审核批次不存在")
    if not a_bytes:
        return ServiceResult(False, "请先选择答案解析文件（.md / .txt / .zip）")

    try:
        a_sections, a_images = _unpack_answer_upload_sections(a_bytes, a_filename)
    except Exception as exc:
        logger.exception("解析追加答案文件失败")
        return ServiceResult(False, f"解析答案文件失败：{exc}")

    if not a_sections:
        return ServiceResult(False, "未在答案文件中识别到 `=== 第 N 题 ===` 格式的答案块")

    exams = _effective_exams_for_batch(batch)
    paired_map = _pair_answer_sections(exams, a_sections)
    ans_lookup_by_ekey: dict[str, tuple[dict[int, dict[str, Any]], str, str]] = {}
    for idx, em in enumerate(exams):
        asec = paired_map.get(idx)
        if asec:
            ans_lookup_by_ekey[em["exam_key"]] = (
                {int(x["qno"]): x for x in (asec.get("items") or [])},
                asec.get("scope_dir") or "",
                asec.get("subject_id") or UNSET_CODE,
            )

    batch_dir = AI_BATCHES_DIR / batch_id
    batch_dir.mkdir(parents=True, exist_ok=True)
    items = batch.get("items") or []
    matched = 0

    for item in items:
        if item.get("status") == "committed":
            continue
        ekey = item.get("exam_key") or exams[0]["exam_key"]
        pack = ans_lookup_by_ekey.get(ekey)
        if not pack:
            continue
        ans_by_qno, a_sdir, _ = pack
        qno = int(item.get("qno") or 0)
        araw = ans_by_qno.get(qno)
        if not araw:
            continue
        matched += 1
        item["answer_origin"] = araw.get("answer_origin") or "ai"
        item["raw_answer"] = araw.get("raw_answer") or ""
        item["raw_analysis"] = araw.get("raw_analysis") or ""
        item["svg_blocks"] = araw.get("svg_blocks") or []
        if (item.get("question_type") or UNSET_CODE) == UNSET_CODE and araw.get("question_type"):
            item["question_type"] = araw["question_type"]
        if not item.get("difficulty_set") and araw.get("difficulty_set"):
            item["difficulty"] = int(araw.get("difficulty") or 3)
            item["difficulty_set"] = 1
        if araw.get("tags"):
            item["tags"] = list(
                dict.fromkeys([*(item.get("tags") or []), *araw["tags"]])
            )[:MAX_TAGS_PER_QUESTION]

        extra_a_rels: list[str] = []
        if a_images:
            matched_a_imgs = _match_image_in_zip(
                a_images,
                araw.get("img_refs") or [],
                qno,
                scope_dir=a_sdir,
                allow_qno_fallback=bool(
                    (len(exams) == 1 or bool(a_sdir))
                    and not item["raw_answer"]
                    and not item["raw_analysis"]
                ),
            )
            for idx, (_, raw_a) in enumerate(matched_a_imgs, 1):
                a_out = unique_path(batch_dir, f"{ekey}_a_img_{qno:03d}_{idx}", ".png")
                _save_normalized_png(raw_a, a_out)
                rel = to_rel(a_out)
                if rel:
                    extra_a_rels.append(rel)
        item["extra_a_image_paths"] = extra_a_rels
        _render_item_answer_previews(item, batch_dir)

    for em in exams:
        pack = ans_lookup_by_ekey.get(em["exam_key"])
        if pack and (em.get("subject_id") or UNSET_CODE) == UNSET_CODE and pack[2] != UNSET_CODE:
            em["subject_id"] = pack[2]

    new_subj = batch.get("subject_id") or UNSET_CODE
    if new_subj == UNSET_CODE and len(exams) == 1 and exams[0].get("subject_id"):
        new_subj = exams[0]["subject_id"]
    ai_batch_repo.update_batch(batch_id, subject_id=new_subj, items=items, exams=exams)
    return ServiceResult(
        True,
        f"已为当前待审核批次成功配对并渲染 {matched} 道题的答案解析，请核对后勾选入库。",
        {"matched": matched},
    )


def supply_original_file_to_batch(
    batch_id: str,
    orig_bytes: bytes,
    orig_filename: str,
) -> ServiceResult:
    """为仅含归一化坐标的待审核批次补传原卷 PDF/图片并自动裁切 300 DPI 题图。"""
    batch = ai_batch_repo.get_batch(batch_id)
    if not batch:
        return ServiceResult(False, "待审核批次不存在")
    if not orig_bytes:
        return ServiceResult(False, "请先选择原卷 PDF 或图片文件")

    batch_dir = AI_BATCHES_DIR / batch_id
    batch_dir.mkdir(parents=True, exist_ok=True)
    ext = Path(orig_filename or "").suffix.lower()
    orig_ftype = "pdf" if ext == ".pdf" else ext.lstrip(".")
    orig_out = unique_path(batch_dir, "orig", ext or ".pdf")
    orig_out.write_bytes(orig_bytes)
    orig_rel = to_rel(orig_out)

    cropped_cnt = 0
    items = batch.get("items") or []
    for item in items:
        if item.get("status") == "committed":
            continue
        if not item.get("q_image_paths") and item.get("regions"):
            rels = _crop_regions_from_original(
                orig_bytes, orig_filename, item["regions"], batch_dir, int(item["qno"]), dpi=300
            )
            if rels:
                item["q_image_paths"] = rels
                cropped_cnt += 1

    ai_batch_repo.update_batch(
        batch_id,
        orig_file_path=orig_rel,
        orig_file_type=orig_ftype,
        items=items,
    )
    return ServiceResult(
        True,
        f"已根据原卷自动裁切补全 {cropped_cnt} 道题的 300 DPI 截图。",
        {"cropped": cropped_cnt},
    )


def _match_source_for_answer_section(
    asec: dict[str, Any],
    candidate_sources: list[dict[str, Any]],
    used_sids: set[str],
) -> dict[str, Any] | None:
    aname = _norm_match_key(asec.get("source_name") or "")
    adir = _norm_match_key(Path(asec.get("scope_dir") or "").name)
    ashort = _norm_match_key(asec.get("short_name") or summarize_source_name(asec.get("source_name") or ""))

    for src in candidate_sources:
        sid = str(src["source_id"])
        if sid in used_sids:
            continue
        sn = _norm_match_key(src.get("name") or "")
        if sn and ((aname and sn == aname) or (adir and sn == adir)):
            return src

    for src in candidate_sources:
        sid = str(src["source_id"])
        if sid in used_sids:
            continue
        sn = _norm_match_key(src.get("name") or "")
        ss = _norm_match_key(src.get("short_name") or summarize_source_name(src.get("name") or ""))
        if aname and sn and len(min(aname, sn, key=len)) >= 4 and (aname in sn or sn in aname):
            return src
        if ashort and ss and ashort == ss and len(ashort) >= 4:
            return src
    return None


def create_attach_answers_batch(
    target_source_id: str,
    a_bytes: bytes,
    a_filename: str,
) -> ServiceResult:
    """为题库中已有试卷单独（或按卷名跨多卷批量）导入 Gemini 答案解析，生成左右对照待审核批次（规则 2）。"""
    ensure_dirs()
    if not a_bytes:
        return ServiceResult(False, "请先选择要上传的答案解析文件（.md / .txt / .zip）")

    try:
        a_sections, a_images = _unpack_answer_upload_sections(a_bytes, a_filename)
    except zipfile.BadZipFile:
        return ServiceResult(False, "答案压缩包损坏或不是有效的 .zip 文件")
    except Exception as exc:
        logger.exception("解析答案解析文件失败")
        return ServiceResult(False, f"解析答案文件失败：{exc}")

    if not a_sections:
        return ServiceResult(
            False,
            "未在答案文件中识别到 `=== 第 N 题 ===` 格式的答案块，请检查文件格式。",
        )

    is_auto = (target_source_id or "").strip() == AUTO_MATCH_SOURCE
    matched_pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    unmatched_sec_names: list[str] = []

    if is_auto:
        all_sources = [
            s for s in source_repo.list_sources(limit=500)
            if int(s.get("question_count") or 0) > 0
        ]
        if not all_sources:
            return ServiceResult(False, "题库中尚无已入库题目的试卷，请先导入试卷题目")
        used_sids: set[str] = set()
        for asec in a_sections:
            hit_src = _match_source_for_answer_section(asec, all_sources, used_sids)
            if hit_src:
                used_sids.add(str(hit_src["source_id"]))
                matched_pairs.append((hit_src, asec))
            else:
                unmatched_sec_names.append(asec.get("source_name") or asec.get("scope_dir") or "未命名段落")
        if not matched_pairs:
            return ServiceResult(
                False,
                "未能在题库已有试卷中匹配到答案包内的试卷名称，请检查答案文件中的 `来源名称：` 是否与题库试卷一致，或指定单份目标试卷导入。",
            )
    else:
        src = source_repo.get_source(target_source_id)
        if not src:
            return ServiceResult(False, "所选目标试卷不存在")
        if int(question_repo.count_questions(source_id=target_source_id)) <= 0:
            return ServiceResult(False, f"《{src['name']}》下暂无已入库题目，请先完成该卷题目入库")
        if len(a_sections) == 1:
            matched_pairs.append((src, a_sections[0]))
        else:
            # 对单目标试卷在多段答案中查找最匹配的一段
            best_asec = None
            for asec in a_sections:
                if _match_source_for_answer_section(asec, [src], set()):
                    best_asec = asec
                    break
            matched_pairs.append((src, best_asec or a_sections[0]))

    is_multi_attach = len(matched_pairs) > 1
    first_src = matched_pairs[0][0]
    batch_title = (
        f"{summarize_source_name(first_src['name'])} 等 {len(matched_pairs)} 份试卷答案"
        if is_multi_attach
        else str(first_src["name"])
    )
    exams_meta = [
        {
            "exam_key": f"exam_{idx + 1}",
            "source_name": str(s["name"]),
            "short_name": str(s.get("short_name") or summarize_source_name(s["name"])),
            "subject_id": asec.get("subject_id") or UNSET_CODE,
            "paper_tags": [],
            "committed_source_id": str(s["source_id"]),
        }
        for idx, (s, asec) in enumerate(matched_pairs)
    ]

    batch_id = ai_batch_repo.create_batch(
        batch_mode="attach_answers",
        source_name=batch_title,
        target_source_id=None if is_multi_attach else str(first_src["source_id"]),
        subject_id=exams_meta[0]["subject_id"] if not is_multi_attach else UNSET_CODE,
        paper_tags=[],
        items=[],
        exams=exams_meta,
    )
    batch_dir = AI_BATCHES_DIR / batch_id
    batch_dir.mkdir(parents=True, exist_ok=True)

    staged_items: list[dict[str, Any]] = []
    matched_cnt = 0
    total_ans_blocks = 0

    for idx, (src, asec) in enumerate(matched_pairs):
        sid = str(src["source_id"])
        ekey = f"exam_{idx + 1}"
        a_sdir = asec.get("scope_dir") or ""
        questions = question_repo.list_source_questions_ordered(sid)
        if not questions:
            continue
        ans_by_qno = {int(x["qno"]): x for x in (asec.get("items") or [])}
        total_ans_blocks += len(ans_by_qno)

        q_ids = [str(q["question_id"]) for q in questions]
        q_asset_map = question_repo.asset_map(q_ids)
        cur_ans_map = answer_repo.answer_state_map(q_ids)
        cur_tags_map = tag_repo.tags_for_questions(q_ids)

        for seq_idx, q in enumerate(questions, 1):
            qid = str(q["question_id"])
            qno = int(q.get("source_question_no") or seq_idx)
            araw = ans_by_qno.get(qno)
            if not araw:
                continue
            matched_cnt += 1

            q_rels = [
                str(a["asset_path"])
                for a in (q_asset_map.get(qid) or [])
                if a.get("asset_path")
            ]
            existing_ans = cur_ans_map.get(qid) or {}
            already_has_ans = bool(
                (existing_ans.get("answer_text") or "").strip()
                or int(existing_ans.get("asset_count") or 0) > 0
            )
            existing_tag_names = [str(t["name"]) for t in (cur_tags_map.get(qid) or [])]

            extra_a_rels: list[str] = []
            if a_images:
                matched_a_imgs = _match_image_in_zip(
                    a_images,
                    araw.get("img_refs") or [],
                    qno,
                    scope_dir=a_sdir,
                    allow_qno_fallback=bool(
                        (not is_multi_attach or bool(a_sdir))
                        and not araw.get("raw_answer")
                        and not araw.get("raw_analysis")
                    ),
                )
                for a_i, (_, raw_a) in enumerate(matched_a_imgs, 1):
                    a_out = unique_path(batch_dir, f"{ekey}_a_img_{qno:03d}_{a_i}", ".png")
                    _save_normalized_png(raw_a, a_out)
                    rel = to_rel(a_out)
                    if rel:
                        extra_a_rels.append(rel)

            cur_qtype = str(q.get("question_type") or UNSET_CODE)
            new_qtype = cur_qtype if cur_qtype != UNSET_CODE else (araw.get("question_type") or UNSET_CODE)
            cur_diff_set = int(q.get("difficulty_set") or 0)
            new_diff = int(q.get("difficulty") or 3) if cur_diff_set else int(araw.get("difficulty") or 3)
            new_diff_set = cur_diff_set or int(araw.get("difficulty_set") or 0)
            merged_tags = list(
                dict.fromkeys([*existing_tag_names, *(araw.get("tags") or [])])
            )[:MAX_TAGS_PER_QUESTION]

            candidate = {
                "exam_key": ekey,
                "exam_source_name": str(src["name"]),
                "exam_short_name": str(src.get("short_name") or summarize_source_name(src["name"])),
                "target_source_id": sid,
                "exam_subject_id": asec.get("subject_id") or UNSET_CODE,
                "qno": qno,
                "question_id": qid,
                "already_has_answer": already_has_ans,
                "q_image_paths": q_rels,
                "regions": [],
                "question_text": q.get("question_text") or "",
                "question_type": new_qtype,
                "difficulty": new_diff,
                "difficulty_set": new_diff_set,
                "tags": merged_tags,
                "answer_origin": araw.get("answer_origin") or "ai",
                "raw_answer": araw.get("raw_answer") or "",
                "raw_analysis": araw.get("raw_analysis") or "",
                "svg_blocks": araw.get("svg_blocks") or [],
                "extra_a_image_paths": extra_a_rels,
                "a_preview_paths": [],
                "has_answer": False,
                "status": "pending",
                "committed_question_id": None,
            }
            _render_item_answer_previews(candidate, batch_dir)
            staged_items.append(candidate)

    if not staged_items:
        ai_batch_repo.delete_batch(batch_id)
        shutil.rmtree(batch_dir, ignore_errors=True)
        return ServiceResult(
            False,
            "答案文件中的题号与题库目标试卷中的题号未匹配上任何题目，请核对题号。",
        )

    ai_batch_repo.update_batch(batch_id, items=staged_items)
    system_repo.log_action(
        "ai_import.create_attach_batch",
        "ai_batch",
        batch_id,
        {"target_source_id": target_source_id, "exams": len(matched_pairs), "matched": matched_cnt},
    )
    unmatched = max(0, total_ans_blocks - matched_cnt)
    extra_tip = f"（另有 {unmatched} 个题号在原卷中不存在，已忽略）" if unmatched > 0 else ""
    if unmatched_sec_names:
        extra_tip += f"；未匹配到已有试卷：{', '.join(unmatched_sec_names[:4])}"
    scope_desc = f"{len(matched_pairs)} 份试卷" if is_multi_attach else f"《{first_src['name']}》"
    return ServiceResult(
        True,
        f"已与{scope_desc}成功配对 {matched_cnt} 道题目的答案解析并进入待审核区{extra_tip}。请对照题图核对并勾选确认后写入。",
        {"batch_id": batch_id, "matched": matched_cnt, "exam_count": len(matched_pairs)},
    )


# ------------------------------------------------------------------ 待审核单题与多卷属性编辑、删除
def update_batch_meta(
    batch_id: str,
    *,
    source_name: str | None = None,
    short_name: str | None = None,
    subject_id: str | None = None,
) -> ServiceResult:
    batch = ai_batch_repo.get_batch(batch_id)
    if not batch:
        return ServiceResult(False, "待审核批次不存在")
    exams = _effective_exams_for_batch(batch)
    items = batch.get("items") or []
    updates: dict[str, Any] = {}

    clean_name = source_name.strip().strip("《》").strip() if (source_name is not None and source_name.strip()) else None
    clean_short = short_name.strip().strip("《》()（）").strip() if short_name is not None else None

    if len(exams) == 1:
        em = exams[0]
        if clean_name:
            old_name = em.get("source_name") or ""
            em["source_name"] = clean_name
            updates["source_name"] = clean_name
            if clean_short is None and (
                not em.get("short_name") or em.get("short_name") == summarize_source_name(old_name)
            ):
                em["short_name"] = summarize_source_name(clean_name)
        if clean_short is not None:
            em["short_name"] = clean_short or summarize_source_name(em.get("source_name") or "")
        if subject_id is not None:
            em["subject_id"] = subject_id or UNSET_CODE
            updates["subject_id"] = em["subject_id"]

        for it in items:
            it["exam_source_name"] = em["source_name"]
            it["exam_short_name"] = em["short_name"]

        csid = em.get("committed_source_id") or batch.get("committed_source_id")
        if csid:
            source_repo.update_source(
                str(csid),
                name=em["source_name"],
                short_name=em["short_name"],
            )
        updates["exams"] = exams
        updates["items"] = items
    else:
        if clean_name:
            updates["source_name"] = clean_name
        if subject_id is not None:
            updates["subject_id"] = subject_id or UNSET_CODE

    if updates:
        ai_batch_repo.update_batch(batch_id, **updates)
    return ServiceResult(True, "已更新试卷属性")


def update_batch_exam_meta(
    batch_id: str,
    exam_key: str,
    *,
    source_name: str | None = None,
    short_name: str | None = None,
    subject_id: str | None = None,
) -> ServiceResult:
    """更新多卷待审核批次中某一份具体原试卷的卷名、来源简称与学科。"""
    batch = ai_batch_repo.get_batch(batch_id)
    if not batch:
        return ServiceResult(False, "待审核批次不存在")
    exams = _effective_exams_for_batch(batch)
    items = batch.get("items") or []
    target = next((e for e in exams if e.get("exam_key") == exam_key), None)
    if not target:
        return ServiceResult(False, "未找到对应的子试卷记录")

    if source_name is not None and source_name.strip():
        old_name = target.get("source_name") or ""
        clean_name = source_name.strip().strip("《》").strip()
        target["source_name"] = clean_name
        if short_name is None and (
            not target.get("short_name") or target.get("short_name") == summarize_source_name(old_name)
        ):
            target["short_name"] = summarize_source_name(clean_name)

    if short_name is not None:
        target["short_name"] = (
            short_name.strip().strip("《》()（）").strip()
            or summarize_source_name(target.get("source_name") or "")
        )

    if subject_id is not None:
        target["subject_id"] = subject_id or UNSET_CODE

    for it in items:
        if it.get("exam_key") == exam_key:
            it["exam_source_name"] = target["source_name"]
            it["exam_short_name"] = target["short_name"]

    if target.get("committed_source_id"):
        source_repo.update_source(
            str(target["committed_source_id"]),
            name=target["source_name"],
            short_name=target["short_name"],
        )

    batch_title = (
        f"{exams[0]['short_name'] or exams[0]['source_name']} 等 {len(exams)} 份试卷"
        if len(exams) > 1
        else exams[0]["source_name"]
    )
    ai_batch_repo.update_batch(batch_id, source_name=batch_title, exams=exams, items=items)
    return ServiceResult(True, f"已更新《{target['source_name']}》的卷名与来源简称")


def update_batch_item(
    batch_id: str,
    item_index: int,
    *,
    qno: int | None = None,
    question_type: str | None = None,
    difficulty: int | None = None,
    difficulty_set: int | None = None,
    tags_raw: str | list[str] | None = None,
    question_text: str | None = None,
    answer_origin: str | None = None,
    raw_answer: str | None = None,
    raw_analysis_with_svg: str | None = None,
    new_q_image_bytes: bytes | None = None,
    new_a_image_bytes: bytes | None = None,
    clear_extra_a_images: bool = False,
) -> ServiceResult:
    """在待审核区内编辑单道候选题目，修改公式或 <svg> 后立即重绘 300 DPI 预览图。"""
    batch = ai_batch_repo.get_batch(batch_id)
    if not batch:
        return ServiceResult(False, "待审核批次不存在")
    items = batch.get("items") or []
    if item_index < 0 or item_index >= len(items):
        return ServiceResult(False, "题目索引超出范围")

    item = items[item_index]
    if item.get("status") == "committed":
        return ServiceResult(False, "该题已正式入库，请前往「题库管理」中编辑")

    batch_dir = AI_BATCHES_DIR / batch_id
    batch_dir.mkdir(parents=True, exist_ok=True)

    if qno is not None and qno >= 1:
        item["qno"] = int(qno)
    if question_type is not None:
        item["question_type"] = question_type or UNSET_CODE
    if difficulty is not None:
        if int(difficulty) <= 0:
            item["difficulty"] = 3
            item["difficulty_set"] = 0
        else:
            item["difficulty"] = max(1, min(5, int(difficulty)))
            item["difficulty_set"] = 1 if difficulty_set is None else int(bool(difficulty_set))
    elif difficulty_set is not None:
        item["difficulty_set"] = int(bool(difficulty_set))

    if tags_raw is not None:
        item["tags"] = parse_tags_list(tags_raw)
    if question_text is not None:
        item["question_text"] = question_text.strip()
    if answer_origin is not None:
        item["answer_origin"] = answer_origin

    need_rerender = False
    if raw_answer is not None:
        ans_clean, svgs_a = extract_svg_blocks(raw_answer)
        item["raw_answer"] = ans_clean
        if svgs_a:
            item["svg_blocks"] = [*(item.get("svg_blocks") or []), *svgs_a]
        need_rerender = True

    if raw_analysis_with_svg is not None:
        ana_clean, svgs_b = extract_svg_blocks(raw_analysis_with_svg)
        item["raw_analysis"] = ana_clean
        item["svg_blocks"] = svgs_b
        need_rerender = True

    if new_q_image_bytes:
        out_q = unique_path(batch_dir, f"q_manual_{int(item['qno']):03d}", ".png")
        _save_normalized_png(new_q_image_bytes, out_q)
        rel_q = to_rel(out_q)
        if rel_q:
            item["q_image_paths"] = [rel_q]

    if clear_extra_a_images:
        item["extra_a_image_paths"] = []
        need_rerender = True

    if new_a_image_bytes:
        out_a = unique_path(batch_dir, f"a_manual_{int(item['qno']):03d}", ".png")
        _save_normalized_png(new_a_image_bytes, out_a)
        rel_a = to_rel(out_a)
        if rel_a:
            item["extra_a_image_paths"] = [*(item.get("extra_a_image_paths") or []), rel_a]
            need_rerender = True

    if need_rerender:
        if not item.get("answer_origin"):
            item["answer_origin"] = "ai"
        _render_item_answer_previews(item, batch_dir)

    ai_batch_repo.update_batch(batch_id, items=items)
    return ServiceResult(True, f"已保存第 {item['qno']} 题修改并更新高清预览")


def delete_batch_item(batch_id: str, item_index: int) -> ServiceResult:
    batch = ai_batch_repo.get_batch(batch_id)
    if not batch:
        return ServiceResult(False, "待审核批次不存在")
    items = batch.get("items") or []
    if item_index < 0 or item_index >= len(items):
        return ServiceResult(False, "题目索引超出范围")
    removed = items.pop(item_index)
    ai_batch_repo.update_batch(batch_id, items=items)
    return ServiceResult(True, f"已从待审核区移除第 {removed.get('qno')} 题")


def delete_batch(batch_id: str) -> ServiceResult:
    batch = ai_batch_repo.get_batch(batch_id)
    if not batch:
        return ServiceResult(False, "待审核批次不存在")
    ai_batch_repo.delete_batch(batch_id)
    batch_dir = AI_BATCHES_DIR / batch_id
    shutil.rmtree(batch_dir, ignore_errors=True)
    system_repo.log_action("ai_import.delete_batch", "ai_batch", batch_id, {})
    return ServiceResult(True, f"已删除待审核批次《{batch.get('source_name') or batch_id}》")


# ------------------------------------------------------------------ 标签确保与答案资产落盘辅助
def _ensure_tag_ids(tag_names: list[str]) -> list[str]:
    tag_ids: list[str] = []
    for name in tag_names:
        clean = (name or "").strip()[:MAX_TAG_NAME_LENGTH]
        if not clean:
            continue
        existing = tag_repo.get_tag_by_name(clean)
        if existing:
            tag_ids.append(str(existing["tag_id"]))
        else:
            res = tag_service.create_tag(clean, color="blue")
            if res.ok and res.data and res.data.get("tag_id"):
                tag_ids.append(str(res.data["tag_id"]))
    return list(dict.fromkeys(tag_ids))


def _commit_answer_for_question(
    question_id: str,
    item: dict[str, Any],
    *,
    replace_existing_assets: bool = True,
    created_files: list[Path] | None = None,
) -> None:
    """将待审核条目已确认的 300 DPI 公式卡片与配图写入正式 answer_assets + question_answers。"""
    preview_rels = [r for r in (item.get("a_preview_paths") or []) if r]
    raw_ans = (item.get("raw_answer") or "").strip()
    raw_ana = (item.get("raw_analysis") or "").strip()
    svgs = item.get("svg_blocks") or []
    if not preview_rels and not raw_ans and not raw_ana:
        return

    origin = item.get("answer_origin") or "ai"
    src_desc = origin_source_description(origin)
    raw_md = compose_raw_markdown(raw_ans, raw_ana, svgs)

    answer_id = answer_repo.ensure_answer(question_id)
    if replace_existing_assets:
        for old_asset in answer_repo.list_assets(answer_id):
            answer_repo.delete_asset(str(old_asset["asset_id"]))

    copied_count = 0
    for sort_idx, src_rel in enumerate(preview_rels):
        src_p = from_rel(src_rel)
        if not src_p or not src_p.exists():
            continue
        dst_p = unique_path(ANSWER_ASSETS, f"ans_{question_id}_{sort_idx + 1}", ".png")
        shutil.copy2(src_p, dst_p)
        if created_files is not None:
            created_files.append(dst_p)
        dst_rel = to_rel(dst_p)
        if dst_rel:
            answer_repo.add_asset(
                answer_id=answer_id,
                asset_path=dst_rel,
                render_dpi=300,
                sort_order=sort_idx,
            )
            copied_count += 1

    # 核心设计（方案 A）：若有 300 DPI 公式/图形资产，answer_text 存空串避免 PDF 导出重复打印原始 LaTeX；
    # 原始可编辑 LaTeX + SVG 源码完整保留在 raw_markdown 字段中。
    fallback_text = "" if copied_count > 0 else latex_to_plain_search_text(f"{raw_ans} {raw_ana}")
    answer_repo.save_answer(
        question_id,
        answer_text=fallback_text,
        source_description=src_desc,
        review_status="confirmed",
        change_note="AI拆解导入经人工审核确认",
        raw_markdown=raw_md,
    )


# ------------------------------------------------------------------ 明确确认入库关卡（规则 2）
def commit_selected_items(
    batch_id: str,
    selected_indices: list[int],
    *,
    overwrite_existing_answers: bool = True,
) -> ServiceResult:
    """仅将人工明确勾选的候选题目写入正式题库（支持分批部分确认，绝不重复入库）。"""
    ensure_dirs()
    batch = ai_batch_repo.get_batch(batch_id)
    if not batch:
        return ServiceResult(False, "待审核批次不存在")

    items = batch.get("items") or []
    clean_indices = sorted({int(i) for i in (selected_indices or []) if 0 <= int(i) < len(items)})
    if not clean_indices:
        return ServiceResult(
            False,
            "请先勾选至少 1 道已人工核对无误的题目，再点击「确认入库」（系统禁止未经勾选自动入库）。",
        )

    pending_targets = [idx for idx in clean_indices if items[idx].get("status") != "committed"]
    if not pending_targets:
        return ServiceResult(False, "所勾选的题目均已入库，无需重复提交")

    mode = batch.get("batch_mode") or "new_exam"
    subject_id = batch.get("subject_id") or UNSET_CODE

    if mode == "new_exam":
        exams = _effective_exams_for_batch(batch)
        exam_by_key = {e["exam_key"]: e for e in exams}
        is_multi_exam = len(exams) > 1

        # 校验所选题目是否都具备 300 DPI 题图截图
        missing_labels = []
        for idx in pending_targets:
            it = items[idx]
            has_img = any(
                (p := from_rel(r)) and p.exists()
                for r in (it.get("q_image_paths") or [])
            )
            if not has_img:
                qno_v = int(it.get("qno") or (idx + 1))
                sh = it.get("exam_short_name") or ""
                missing_labels.append(f"{sh}第{qno_v}题" if (is_multi_exam and sh) else f"第 {qno_v} 题")

        if missing_labels:
            nos_str = "、".join(missing_labels[:10])
            return ServiceResult(
                False,
                f"所勾选的 {nos_str} 尚未配好题图截图（本系统要求题目以截图形式入库）。"
                f"请先补传原卷自动裁切，或编辑该题上传题图后再确认入库。",
            )

        def _ensure_exam_source_id(em: dict[str, Any]) -> str:
            csid = em.get("committed_source_id") or (batch.get("committed_source_id") if not is_multi_exam else None)
            if csid and source_repo.get_source(str(csid)):
                em["committed_source_id"] = str(csid)
                return str(csid)

            formal_orig_rel: str | None = None
            file_type = "text"
            file_hash: str | None = None
            file_size: int | None = None
            if not is_multi_exam:
                orig_rel = batch.get("orig_file_path")
                orig_p = from_rel(orig_rel) if orig_rel else None
                if orig_p and orig_p.exists():
                    raw_b = orig_p.read_bytes()
                    file_hash = hashlib.sha256(raw_b).hexdigest()
                    file_size = len(raw_b)
                    ext = orig_p.suffix.lower()
                    if ext == ".pdf":
                        file_type = "pdf"
                        dst_orig = unique_path(SOURCES_PDF, "ai_src", ".pdf")
                    else:
                        file_type = ext.lstrip(".") if ext.lstrip(".") in ("jpg", "jpeg", "png") else "png"
                        dst_orig = unique_path(SOURCES_IMAGES, "ai_src", f".{file_type}")
                    shutil.copy2(orig_p, dst_orig)
                    formal_orig_rel = to_rel(dst_orig)

            sname = em.get("source_name") or batch.get("source_name") or "AI拆解导入试卷"
            sshort = em.get("short_name") or summarize_source_name(sname)
            new_sid = source_repo.create_source(
                name=sname,
                short_name=sshort,
                file_type=file_type,
                original_path=formal_orig_rel,
                file_hash=file_hash,
                file_size=file_size,
                page_count=0,
                status="processed",
                import_mode="ai_split",
                notes="通过 AI 拆解包导入并经人工审核确认",
            )
            em["committed_source_id"] = new_sid
            return new_sid

        committed_qids: list[str] = []
        touched_source_ids: list[str] = []
        ans_written = 0
        created_files: list[Path] = []

        try:
            with transaction():
                for idx in pending_targets:
                    it = items[idx]
                    ekey = it.get("exam_key") or exams[0]["exam_key"]
                    em = exam_by_key.get(ekey) or exams[0]
                    sid = _ensure_exam_source_id(em)
                    if sid not in touched_source_ids:
                        touched_source_ids.append(sid)

                    item_subj = em.get("subject_id") or UNSET_CODE
                    if item_subj == UNSET_CODE:
                        item_subj = subject_id

                    qno = int(it.get("qno") or (idx + 1))
                    search_stem = latex_to_plain_search_text(it.get("question_text") or "")

                    qid = question_repo.create_question(
                        subject_id=item_subj,
                        question_type=it.get("question_type") or UNSET_CODE,
                        question_text=search_stem,
                        difficulty=int(it.get("difficulty") or 3),
                        difficulty_set=int(it.get("difficulty_set") or 0),
                        source_question_no=qno,
                        status="normal",
                        source_id=sid,
                    )

                    for sort_i, q_rel in enumerate(it.get("q_image_paths") or []):
                        q_src = from_rel(q_rel)
                        if not q_src or not q_src.exists():
                            continue
                        q_dst = unique_path(QUESTION_ASSETS, f"q_{qid}_{sort_i + 1}", ".png")
                        shutil.copy2(q_src, q_dst)
                        created_files.append(q_dst)
                        formal_q_rel = to_rel(q_dst)
                        if formal_q_rel:
                            question_repo.add_asset(
                                question_id=qid,
                                asset_path=formal_q_rel,
                                asset_type="crop",
                                render_dpi=300,
                                sort_order=sort_i,
                            )

                    tag_ids = _ensure_tag_ids(it.get("tags") or [])
                    if tag_ids:
                        tag_repo.replace_question_tags(qid, tag_ids)

                    if it.get("has_answer"):
                        _commit_answer_for_question(
                            qid, it, replace_existing_assets=True, created_files=created_files
                        )
                        ans_written += 1

                    it["status"] = "committed"
                    it["committed_question_id"] = qid
                    committed_qids.append(qid)

                primary_sid = touched_source_ids[0] if touched_source_ids else (batch.get("committed_source_id") or "")
                all_done = all(x.get("status") == "committed" for x in items)
                ai_batch_repo.update_batch(
                    batch_id,
                    committed_source_id=primary_sid or None,
                    items=items,
                    exams=exams,
                    status="committed" if all_done else "partial",
                )
                system_repo.log_action(
                    "ai_import.commit_new_exam",
                    "source",
                    primary_sid,
                    {
                        "batch_id": batch_id,
                        "source_ids": touched_source_ids,
                        "questions": len(committed_qids),
                        "answers": ans_written,
                    },
                )
        except Exception:
            for fp in created_files:
                try:
                    fp.unlink(missing_ok=True)
                except OSError:
                    pass
            raise
        rem = sum(1 for x in items if x.get("status") != "committed")
        exam_tip = f"（已自动按原卷归入 {len(touched_source_ids)} 份独立试卷）" if len(touched_source_ids) > 1 else ""
        tail = f"（当前批次尚有 {rem} 道题留在待审核区）" if rem else "（当前批次已全部审核入库）"
        return ServiceResult(
            True,
            f"已成功入库 {len(committed_qids)} 道题目"
            + (f"及 {ans_written} 道高清答案解析" if ans_written else "")
            + exam_tip
            + tail,
            {
                "source_id": primary_sid,
                "source_ids": touched_source_ids,
                "question_ids": committed_qids,
                "remaining": rem,
            },
        )

    # mode == 'attach_answers'：给已有试卷写入人工确认过的答案解析
    updated_cnt = 0
    skipped_cnt = 0
    created_ans_files: list[Path] = []
    try:
        with transaction():
            for idx in pending_targets:
                it = items[idx]
                qid = str(it.get("question_id") or "")
                q_live = question_repo.get_question(qid) if qid else None
                if not q_live:
                    skipped_cnt += 1
                    continue

                if not overwrite_existing_answers and it.get("already_has_answer"):
                    skipped_cnt += 1
                    continue

                _commit_answer_for_question(
                    qid, it, replace_existing_assets=True, created_files=created_ans_files
                )

                item_subj = it.get("exam_subject_id") or subject_id
                q_updates: dict[str, Any] = {}
                if (q_live.get("subject_id") or UNSET_CODE) == UNSET_CODE and item_subj != UNSET_CODE:
                    q_updates["subject_id"] = item_subj
                if (q_live.get("question_type") or UNSET_CODE) == UNSET_CODE:
                    cand_qt = it.get("question_type") or UNSET_CODE
                    if cand_qt != UNSET_CODE:
                        q_updates["question_type"] = cand_qt
                if not int(q_live.get("difficulty_set") or 0) and int(it.get("difficulty_set") or 0):
                    q_updates["difficulty"] = int(it.get("difficulty") or 3)
                    q_updates["difficulty_set"] = 1
                if q_updates:
                    question_repo.update_question(qid, **q_updates)

                tag_ids = _ensure_tag_ids(it.get("tags") or [])
                if tag_ids:
                    tag_repo.add_question_tags([qid], tag_ids)

                it["status"] = "committed"
                it["committed_question_id"] = qid
                updated_cnt += 1

            all_done = all(x.get("status") == "committed" for x in items)
            ai_batch_repo.update_batch(
                batch_id,
                items=items,
                status="committed" if all_done else "partial",
            )
            system_repo.log_action(
                "ai_import.commit_attach_answers",
                "source",
                str(batch.get("target_source_id") or ""),
                {"batch_id": batch_id, "updated": updated_cnt, "skipped": skipped_cnt},
            )
    except Exception:
        for fp in created_ans_files:
            try:
                fp.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    rem = sum(1 for x in items if x.get("status") != "committed")
    msg = f"已为《{batch.get('source_name')}》正式写入 {updated_cnt} 道题的高清答案解析"
    if skipped_cnt:
        msg += f"（跳过 {skipped_cnt} 道已有答案的题目）"
    if rem:
        msg += f"，尚有 {rem} 道留在待审核区。"
    return ServiceResult(True, msg, {"updated": updated_cnt, "skipped": skipped_cnt, "remaining": rem})


def replace_existing_answers_flag(val: bool) -> bool:
    return bool(val)


def rerender_formal_question_markdown_answer(
    question_id: str,
    raw_markdown_input: str,
    *,
    source_description: str = "",
) -> ServiceResult:
    """供「题库管理 -> 单题编辑」调用：修改已入库题目的 LaTeX/SVG 源码后重新生成 300 DPI 答案图。"""
    ensure_dirs()
    q = question_repo.get_question(question_id)
    if not q:
        return ServiceResult(False, "题目不存在")

    wrapped = f"=== 第 1 题 ===\n{raw_markdown_input.strip()}\n=== 结束 ==="
    parsed = parse_answers_markdown(wrapped)
    items = parsed.get("items") or []
    if not items:
        return ServiceResult(False, "解析文本为空，若需清空答案请使用清空功能")

    araw = items[0]
    raw_ans = (araw.get("raw_answer") or "").strip()
    raw_ana = (araw.get("raw_analysis") or "").strip()
    svgs = [s for s in (araw.get("svg_blocks") or []) if s and s.strip()]
    if not raw_ans and not raw_ana and not svgs:
        return ServiceResult(False, "答案与解析内容为空")

    answer_id = answer_repo.ensure_answer(question_id)
    cur_row = answer_repo.get_answer_row(question_id) or {}
    final_desc = (
        source_description.strip()
        if source_description.strip()
        else (cur_row.get("source_description") or "AI生成解析（经人工编辑确认）")
    )

    # 清除旧渲染图并写入新 300 DPI 公式卡片与 SVG 图
    for old_asset in answer_repo.list_assets(answer_id):
        answer_repo.delete_asset(str(old_asset["asset_id"]))

    stamp = file_stamp()
    sort_idx = 0
    if raw_ans or raw_ana:
        card_out = unique_path(ANSWER_ASSETS, f"ans_card_{question_id}_{stamp}", ".png")
        if render_answer_card_png(raw_ans, raw_ana, card_out, dpi=300):
            rel = to_rel(card_out)
            if rel:
                answer_repo.add_asset(
                    answer_id=answer_id, asset_path=rel, render_dpi=300, sort_order=sort_idx
                )
                sort_idx += 1

    for idx, svg_xml in enumerate(svgs, 1):
        svg_out = unique_path(ANSWER_ASSETS, f"ans_svg_{question_id}_{idx}_{stamp}", ".png")
        if render_svg_to_png(svg_xml, svg_out, dpi=300):
            rel = to_rel(svg_out)
            if rel:
                answer_repo.add_asset(
                    answer_id=answer_id, asset_path=rel, render_dpi=300, sort_order=sort_idx
                )
                sort_idx += 1

    raw_md = compose_raw_markdown(raw_ans, raw_ana, svgs)
    answer_repo.save_answer(
        question_id,
        answer_text="",
        source_description=final_desc,
        review_status="confirmed",
        change_note="编辑公式/SVG源码并重绘",
        raw_markdown=raw_md,
    )
    return ServiceResult(True, "已重新渲染 300 DPI 公式与配图并保存答案")
