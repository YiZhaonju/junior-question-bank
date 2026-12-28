"""答案读写与批量补录（V2 精简版：取消待核对二次关卡，支持单题文字/图片答案与按卷批量补文字答案）。"""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageOps
from pydantic import ValidationError

from app.config.paths import ANSWER_ASSETS, from_rel, to_rel, unique_path
from app.config.settings import get_settings
from app.database.connection import transaction
from app.models.question import RegionDraft, readable_error
from app.repositories import answer_repo, page_repo, question_repo, source_repo, system_repo
from app.services import answer_parser, crop_service
from app.services.result import ServiceResult, fail, ok


def _crop_dpi() -> int:
    return int((get_settings().get("import", {}) or {}).get("crop_dpi", 300) or 300)


def get(question_id: str) -> dict:
    answer = answer_repo.get_answer(question_id)
    if not answer:
        return {
            "answer_id": "",
            "question_id": question_id,
            "answer_text": "",
            "raw_markdown": "",
            "source_description": "",
            "review_status": "none",
            "current_version": 0,
            "assets": [],
        }
    return answer


def has_answer(question_id: str) -> bool:
    answer = answer_repo.get_answer_row(question_id)
    if not answer:
        return False
    if (answer.get("answer_text") or "").strip():
        return True
    return answer_repo.count_assets(answer["answer_id"]) > 0


def save_text(
    question_id: str,
    text: str,
    source_description: str = "",
) -> ServiceResult:
    if not question_repo.get_question(question_id):
        return fail("题目不存在，可能已被删除")
    try:
        cur = answer_repo.get_answer_row(question_id) or {}
        final_desc = source_description if source_description else (cur.get("source_description") or "")
        answer_repo.save_answer(
            question_id,
            answer_text=text or "",
            source_description=final_desc,
            review_status="confirmed" if (text or "").strip() else None,
        )
    except Exception as exc:
        return fail(f"答案保存失败：{exc}")
    return ok("已保存文字答案")


def upload_image(question_id: str, data: bytes, filename: str = "answer.png") -> ServiceResult:
    """在题库编辑界面直接上传 PNG/JPG 图片作为该题的答案解析图。"""
    if not question_repo.get_question(question_id):
        return fail("题目不存在，可能已被删除")
    ext = Path(filename).suffix.lower()
    if ext not in {".png", ".jpg", ".jpeg"}:
        return fail("仅支持上传 PNG 或 JPG 格式的答案图片")
    try:
        with Image.open(io.BytesIO(data)) as img:
            img = ImageOps.exif_transpose(img).convert("RGB")
            if img.width < 8 or img.height < 8:
                return fail("图片尺寸过小")
            out_path = unique_path(ANSWER_ASSETS, "an_up", ".png")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            img.save(out_path, format="PNG", optimize=True)
    except Exception as exc:
        return fail(f"无法读取上传图片：{exc}")

    rel = to_rel(out_path)
    try:
        with transaction():
            aid = answer_repo.ensure_answer(question_id)
            answer_repo.add_asset(answer_id=aid, asset_path=rel)
    except Exception as exc:
        out_path.unlink(missing_ok=True)
        return fail(f"答案图片入库失败：{exc}")

    return ok("已添加答案图片")


def add_image(
    question_id: str,
    page_id: str,
    rect: tuple[float, float, float, float] | list[float],
    dpi: int | None = None,
) -> ServiceResult:
    if not question_repo.get_question(question_id):
        return fail("题目不存在")
    try:
        region = RegionDraft(
            page_id=page_id, x0=rect[0], y0=rect[1], x1=rect[2], y1=rect[3]
        )
    except ValidationError as exc:
        return fail(readable_error(exc))

    page = page_repo.get_page(page_id)
    if not page:
        return fail("来源页面不存在")
    source = source_repo.get_source(page["source_id"])
    if not source:
        return fail("来源资料不存在")

    target_dpi = int(dpi or _crop_dpi())
    try:
        info = crop_service.save_crop(
            source, page, region.rect, target_dpi, prefix="an", base_dir=ANSWER_ASSETS
        )
    except Exception as exc:
        return fail(f"答案图片生成失败：{exc}")

    try:
        with transaction():
            answer_id = answer_repo.ensure_answer(question_id)
            answer_repo.add_asset(
                answer_id=answer_id,
                asset_path=info["asset_path"],
                source_page_id=page["page_id"],
                rect=region.rect,
                page_width_pt=page["width_pt"],
                page_height_pt=page["height_pt"],
                rotation=int(page.get("rotation") or 0),
                render_dpi=info["render_dpi"],
            )
    except Exception as exc:
        p = from_rel(info.get("asset_path"))
        if p and p.exists():
            p.unlink(missing_ok=True)
        return fail(f"答案图片保存失败：{exc}")

    return ok("已添加答案图片")


def remove_image(asset_id: str) -> ServiceResult:
    asset = answer_repo.get_asset(asset_id)
    if not asset:
        return fail("答案图片不存在")
    answer_repo.delete_asset(asset_id)
    path = from_rel(asset.get("asset_path"))
    if path and path.exists():
        path.unlink(missing_ok=True)
    return ok("已删除该答案图片")


# ------------------------------------------------------------------ 按原卷题号批量灌入文字答案
def apply_fill_for_source(source_id: str, text: str, overwrite: bool = True) -> ServiceResult:
    """按原卷题号（或试卷内顺序）批量写入文字答案，例如粘贴 `1-5 BCADB`。"""
    report = answer_parser.parse_report(text)
    if not report["items"]:
        return fail("未识别到「题号 + 答案」内容（支持格式如：1.B 2.C 或 1-5 BCADB）")

    rows = question_repo.list_source_questions_ordered(source_id)
    if not rows:
        return fail("该试卷在题库中暂无题目")

    by_qno: dict[int, dict] = {}
    for idx, r in enumerate(rows, start=1):
        qno = int(r.get("source_question_no") or idx)
        by_qno.setdefault(qno, r)

    state = answer_repo.answer_state_map([r["question_id"] for r in rows])
    written = 0
    skipped = 0
    unmatched: list[int] = []

    for entry in report["items"]:
        num = int(entry["number"])
        ans = (entry.get("answer") or "").strip()
        if not ans:
            continue
        target = by_qno.get(num)
        if target is None and 1 <= num <= len(rows):
            target = rows[num - 1]
        if target is None:
            unmatched.append(num)
            continue
        qid = target["question_id"]
        old = (state.get(qid, {}).get("answer_text") or "").strip()
        if old and not overwrite:
            skipped += 1
            continue
        res = save_text(qid, ans, source_description="批量录入文字答案")
        if res.ok:
            written += 1

    if not written:
        msg = "没有写入任何答案"
        if unmatched:
            msg += f"（题号 {unmatched[:8]} 在该卷中未找到）"
        elif skipped:
            msg += f"（{skipped} 道题已有文字答案且未勾选覆盖）"
        return fail(msg)

    system_repo.log_action(
        "bulk_fill_answers", "source", source_id, {"written": written, "unmatched": unmatched[:20]}
    )
    msg = f"已批量写入 {written} 道题的文字答案"
    if skipped:
        msg += f"，跳过已有答案 {skipped} 道"
    if unmatched:
        msg += f"，未匹配题号：{', '.join(map(str, unmatched[:8]))}"
    return ok(msg, {"written": written, "skipped": skipped, "unmatched": unmatched})
