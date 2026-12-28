"""试卷 PDF 导入服务（覆盖三种场景：仅题目 / 题目+答案同卷 / 题目+答案双文件）。

职责：
1. 校验并保存原始 PDF，预渲染页面预览图，提取自带文字层（无本地 OCR / AI）；
2. 导入时仅自动记录题目来源 PDF 文件名，无需填写繁琐标签；
3. 自动运行整卷题号与答案几何识别，将候选框写入 editor_drafts 草稿，绝不直接写入正式题库。
"""
from __future__ import annotations

import io
from pathlib import Path
from typing import Callable

from PIL import Image

from app.config.paths import (
    SOURCES_PDF,
    from_rel,
    source_page_dir,
    to_rel,
    unique_path,
)
from app.config.settings import get_settings
from app.repositories import page_repo, question_repo, source_repo, system_repo
from app.services import draft_service, pdf_service, workbench_service
from app.services.result import ServiceResult, fail, ok
from app.utils.images import file_hash

ALLOWED_PDF_EXT = {".pdf"}

ProgressCb = Callable[[int, int], None]


def _import_cfg() -> dict:
    return dict(get_settings().get("import", {}) or {})


def _render_dpi() -> int:
    return int(_import_cfg().get("render_dpi", 150) or 150)


def _thumb_width() -> int:
    return int((get_settings().get("ui", {}) or {}).get("thumb_width", 120) or 120)


def _size_mb(data: bytes) -> float:
    return len(data) / (1024 * 1024)


def clean_source_name(filename: str) -> str:
    return Path(filename).stem.strip() or Path(filename).name


def _make_thumb(png_bytes: bytes, out_path: Path, width: int) -> None:
    with Image.open(io.BytesIO(png_bytes)) as img:
        img = img.convert("RGB")
        if img.width > width:
            ratio = width / img.width
            img = img.resize((width, max(1, int(img.height * ratio))), Image.LANCZOS)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(out_path, format="PNG", optimize=True)


def _duplicate_warning(file_hash_value: str, exclude_id: str = "") -> dict | None:
    dupes = [
        d for d in source_repo.find_by_hash(file_hash_value)
        if d["source_id"] != exclude_id
    ]
    if not dupes:
        return None
    first = dupes[0]
    return {
        "source_id": first["source_id"],
        "name": first["name"],
        "import_time": first["import_time"],
        "count": len(dupes),
    }


def import_pdf(
    data: bytes,
    filename: str,
    name: str = "",
    notes: str = "",
    import_mode: str = "single_qa",
    answer_source_id: str | None = None,
    progress_cb: ProgressCb | None = None,
) -> ServiceResult:
    """底层单份 PDF 导入：落盘、建 sources + source_pages。"""
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_PDF_EXT:
        return fail(f"不支持的文件类型：{ext or '未知'}，仅支持 PDF 文件")

    limit = float(_import_cfg().get("max_pdf_mb", 300) or 300)
    if _size_mb(data) > limit:
        return fail(f"文件过大（{_size_mb(data):.1f} MB），上限 {limit:.0f} MB")

    try:
        info = pdf_service.info_from_bytes(data)
    except pdf_service.PdfError as exc:
        return fail(str(exc))

    stem = clean_source_name(filename)
    saved = unique_path(SOURCES_PDF, stem, ".pdf")
    saved.write_bytes(data)
    digest = file_hash(saved)

    display_name = name.strip() or stem
    dupe = _duplicate_warning(digest) if import_mode != "answer_companion" else None
    source_id = source_repo.create_source(
        name=display_name,
        file_type="pdf",
        original_path=to_rel(saved),
        file_hash=digest,
        file_size=len(data),
        page_count=info["page_count"],
        notes=notes,
        status="processing",
        import_mode=import_mode,
        answer_source_id=answer_source_id,
    )

    page_dir = source_page_dir(source_id)
    render_dpi = _render_dpi()
    thumb_w = _thumb_width()
    texts: list[str] = []

    try:
        doc = pdf_service.open_document(saved)
        try:
            total = doc.page_count
            for index in range(total):
                page = doc[index]
                w_pt, h_pt = pdf_service.page_size(page)
                png, _, _ = pdf_service.render_page_png(page, render_dpi)
                render_path = page_dir / f"p{index + 1:04d}.png"
                render_path.write_bytes(png)
                thumb_path = page_dir / f"t{index + 1:04d}.png"
                _make_thumb(png, thumb_path, thumb_w)
                text = pdf_service.page_text(page)
                texts.append(text)
                page_repo.create_page(
                    source_id=source_id,
                    page_number=index + 1,
                    width_pt=w_pt,
                    height_pt=h_pt,
                    rotation=int(page.rotation) % 360,
                    render_path=to_rel(render_path),
                    thumb_path=to_rel(thumb_path),
                    render_dpi=render_dpi,
                    text_content=text,
                )
                if progress_cb:
                    progress_cb(index + 1, total)
        finally:
            doc.close()
    except Exception as exc:
        source_repo.set_failed(source_id, str(exc))
        return fail(f"第 {page_repo.count_pages(source_id) + 1} 页处理失败：{exc}")

    joined = "\n".join(texts)[:200_000]
    source_repo.update_source(
        source_id, status="processed", page_count=len(texts), text_content=joined
    )
    system_repo.log_action(
        "import_pdf", "source", source_id,
        {"name": display_name, "pages": len(texts), "mode": import_mode},
    )

    message = f"已导入《{display_name}》，共 {len(texts)} 页"
    if dupe:
        message += f"（提示：与已有试卷《{dupe['name']}》文件内容相同）"
    return ok(
        message,
        {
            "source_id": source_id,
            "name": display_name,
            "page_count": len(texts),
            "duplicate": dupe,
            "has_text_layer": sum(len(t.strip()) for t in texts) >= 20,
        },
    )


def import_exam_pdf(
    mode: str,
    q_data: bytes,
    q_filename: str,
    *,
    a_data: bytes | None = None,
    a_filename: str = "",
    progress_cb: ProgressCb | None = None,
) -> ServiceResult:
    """三场景统一导入并自动生成识别草稿（不直接进题库，跳转框选校对页人工核对确认）。"""
    if mode not in ("single_q", "single_qa", "pair_qa"):
        return fail("不支持的导入模式")
    if not q_data or not q_filename:
        return fail("请先选择题目 PDF 文件")
    if mode == "pair_qa" and (not a_data or not a_filename):
        return fail("「题目 + 答案分册」模式下，请同时选择题目 PDF 和答案 PDF 两个文件")

    answer_source_id: str | None = None
    if mode == "pair_qa" and a_data is not None:
        ans_res = import_pdf(
            a_data,
            a_filename,
            name=clean_source_name(a_filename),
            import_mode="answer_companion",
            progress_cb=progress_cb,
        )
        if not ans_res.ok:
            return fail(f"答案 PDF 导入失败：{ans_res.message}")
        answer_source_id = ans_res.data["source_id"]

    q_res = import_pdf(
        q_data,
        q_filename,
        name=clean_source_name(q_filename),
        import_mode=mode,
        answer_source_id=answer_source_id,
        progress_cb=progress_cb,
    )
    if not q_res.ok:
        if answer_source_id:
            _purge_single_source(answer_source_id)
        return fail(f"题目 PDF 导入失败：{q_res.message}")

    source_id = q_res.data["source_id"]
    rec_res = workbench_service.reanalyze(source_id, mode=mode)
    summary = (rec_res.data or {}).get("summary") or {}
    q_cnt = summary.get("question_count", 0)
    m_cnt = summary.get("matched_count", 0)

    msg = f"已导入《{q_res.data['name']}》并完成自动识别：框出 {q_cnt} 道题"
    if mode != "single_q":
        msg += f"，配对 {m_cnt} 道答案"
    if q_res.data.get("duplicate"):
        msg += f"（提示：此前已导入过同名内容《{q_res.data['duplicate']['name']}》）"

    return ok(
        msg,
        {
            "source_id": source_id,
            "answer_source_id": answer_source_id or "",
            "name": q_res.data["name"],
            "mode": mode,
            "question_count": q_cnt,
            "matched_count": m_cnt,
            "has_text_layer": q_res.data.get("has_text_layer", True),
        },
    )


def swap_pair_roles(source_id: str) -> ServiceResult:
    """双文件模式下，一键互换「题目卷」与「答案卷」并重新识别。"""
    src = source_repo.get_source(source_id)
    if not src or src.get("import_mode") != "pair_qa" or not src.get("answer_source_id"):
        return fail("只有「题目 + 答案分册」试卷支持互换题目卷与答案卷")

    ans_id = str(src["answer_source_id"])
    ans = source_repo.get_source(ans_id)
    if not ans:
        return fail("关联的答案卷不存在")

    if question_repo.count_questions(source_id=source_id) > 0:
        return fail("该试卷已有题目确认入库，不能再互换原卷角色")

    draft_service.clear_plan(source_id)
    draft_service.clear_plan(ans_id)

    # 将原答案卷升为主卷 (pair_qa)，原主卷降为 answer_companion
    source_repo.update_source(source_id, import_mode="answer_companion", answer_source_id=None)
    source_repo.update_source(ans_id, import_mode="pair_qa", answer_source_id=source_id)

    rec = workbench_service.reanalyze(ans_id, mode="pair_qa")
    return ok(
        f"已互换角色：当前题目卷为《{ans['name']}》，答案卷为《{src['name']}》",
        {"new_source_id": ans_id, "plan": rec.data if rec.ok else None},
    )


def _purge_single_source(source_id: str) -> None:
    src = source_repo.get_source(source_id)
    if not src:
        return
    draft_service.clear_plan(source_id)
    for rel in (src.get("original_path"), src.get("processed_path")):
        p = from_rel(rel)
        if p and p.exists():
            p.unlink(missing_ok=True)
    page_dir = source_page_dir(source_id)
    if page_dir.exists():
        for f in page_dir.glob("*"):
            f.unlink(missing_ok=True)
        try:
            page_dir.rmdir()
        except OSError:
            pass
    page_repo.delete_pages(source_id)
    source_repo.archive_source(source_id)


def delete_source_files(source_id: str) -> ServiceResult:
    """删除已导入试卷及其配对答案卷（若仍有在用题目引用则提示先删题目）。"""
    src = source_repo.get_source(source_id)
    if not src:
        return fail("试卷不存在")

    q_count = question_repo.count_questions(source_id=source_id)
    if q_count > 0:
        return fail(
            f"《{src['name']}》在题库中还有 {q_count} 道题目，请先到「题库管理」删除该卷题目后再删原卷"
        )

    pages = page_repo.list_pages(source_id)
    used = sum(page_repo.questions_using_page(p["page_id"]) for p in pages)
    if used:
        return fail(f"该试卷页面仍被 {used} 道题引用，请先删除对应题目")

    ans_id = str(src.get("answer_source_id") or "")
    _purge_single_source(source_id)
    if ans_id:
        _purge_single_source(ans_id)

    system_repo.log_action("delete_source_files", "source", source_id, {"name": src["name"]})
    return ok(f"已删除试卷《{src['name']}》及其页面缓存")


def rename_source(
    source_id: str,
    new_name: str,
    short_name: str | None = None,
) -> ServiceResult:
    """修改已导入试卷的显示名称与来源简称（所有关联题目的来源名称同步生效）。"""
    from app.utils.source_label import summarize_source_name

    src = source_repo.get_source(source_id)
    if not src:
        return fail("试卷不存在")
    clean = (new_name or "").strip().strip("《》").strip()
    if not clean:
        return fail("试卷名称不能为空")
    old_name = str(src.get("name") or "")
    old_short = str(src.get("short_name") or "").strip()

    if short_name is not None:
        final_short = short_name.strip().strip("《》()（）").strip() or summarize_source_name(clean)
    elif not old_short or old_short == summarize_source_name(old_name):
        final_short = summarize_source_name(clean)
    else:
        final_short = old_short

    source_repo.update_source(source_id, name=clean, short_name=final_short)
    system_repo.log_action(
        "source.rename",
        "source",
        source_id,
        {"old_name": old_name, "new_name": clean, "short_name": final_short},
    )
    return ok(
        f"试卷已更新为《{clean}》（来源简称：{final_short}）",
        {"source_id": source_id, "name": clean, "short_name": final_short},
    )


def list_sources_with_stats(
    keyword: str = "",
    limit: int = 200,
    offset: int = 0,
    *,
    pdf_only: bool = False,
) -> list[dict]:
    rows = source_repo.list_sources(
        file_type="pdf" if pdf_only else "",
        keyword=keyword,
        include_companions=False,
        limit=limit,
        offset=offset,
    )
    if pdf_only:
        rows = [r for r in rows if (r.get("import_mode") or "") != "ai_split"]
    for r in rows:
        r["page_count_actual"] = int(r.get("page_count") or page_repo.count_pages(r["source_id"]))
    return rows
