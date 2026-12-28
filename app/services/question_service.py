"""题目服务层：新建、编辑、批量属性更新、批量删除、回收站维护。"""
from __future__ import annotations

from pydantic import ValidationError

from app.config.defaults import RECYCLE_BIN_DAYS, UNSET_CODE
from app.config.paths import ANSWER_ASSETS, from_rel
from app.config.settings import get_settings
from app.database.connection import transaction
from app.models.question import QuestionDraft, RegionDraft, readable_error
from app.repositories import (
    answer_repo,
    page_repo,
    question_repo,
    source_repo,
    system_repo,
)
from app.services import crop_service, text_provider
from app.services.result import ServiceResult, fail, ok
from app.utils import images

MAX_BATCH = 200
MAX_BATCH_UPDATE = 500


def _crop_dpi() -> int:
    return int((get_settings().get("import", {}) or {}).get("crop_dpi", 300) or 300)


def _load_page(page_id: str) -> tuple[dict, dict]:
    page = page_repo.get_page(page_id)
    if not page:
        raise crop_service.CropError("来源页面不存在，可能已被删除")
    source = source_repo.get_source(page["source_id"])
    if not source:
        raise crop_service.CropError("来源资料不存在，可能已被删除")
    return page, source


def _render_one(
    region: RegionDraft,
    dpi: int,
    asset_type: str = "crop",
    exclude_rects: list | None = None,
) -> dict:
    page, source = _load_page(region.page_id)
    if asset_type == "fullpage":
        info = crop_service.save_fullpage(
            source, page, dpi, exclude_rects=exclude_rects
        )
    else:
        info = crop_service.save_crop(source, page, region.rect, dpi)
    path = from_rel(info["asset_path"])
    return {
        "page": page,
        "source": source,
        "info": info,
        "rect": region.rect,
        "asset_type": asset_type,
        "dhash": images.dhash(path) if path and path.exists() else None,
    }


def _asset_row(item: dict, sort_order: int | None = None) -> dict:
    page = item["page"]
    row = {
        "asset_path": item["info"]["asset_path"],
        "asset_type": item["asset_type"],
        "source_page_id": page["page_id"],
        "rect": item["rect"],
        "page_width_pt": page["width_pt"],
        "page_height_pt": page["height_pt"],
        "rotation": int(page.get("rotation") or 0),
        "render_dpi": item["info"]["render_dpi"],
        "dhash": item.get("dhash"),
    }
    if sort_order is not None:
        row["sort_order"] = sort_order
    return row


def _cleanup_files(rendered: list[dict]) -> None:
    for item in rendered:
        p = from_rel(item["info"].get("asset_path"))
        if p and p.exists():
            p.unlink(missing_ok=True)


def _render_answer_group(regions: list[RegionDraft], dpi: int) -> list[dict]:
    items: list[dict] = []
    for region in regions:
        page, source = _load_page(region.page_id)
        info = crop_service.save_crop(
            source, page, region.rect, dpi, prefix="an", base_dir=ANSWER_ASSETS
        )
        items.append({"page": page, "info": info, "rect": region.rect})
    return items


def create_question(
    draft_data: dict,
    regions: list[dict],
    dpi: int | None = None,
) -> ServiceResult:
    """新建单道题目。"""
    try:
        draft = QuestionDraft(**(draft_data or {}))
    except ValidationError as exc:
        return fail(readable_error(exc))

    if not regions:
        return fail("请先框选题目区域")

    parsed: list[tuple[RegionDraft, str, list | None]] = []
    for raw in regions:
        asset_type = str(raw.get("asset_type") or "crop")
        payload = {k: raw[k] for k in ("page_id", "x0", "y0", "x1", "y1") if k in raw}
        exclude = raw.get("exclude_rects") if asset_type == "fullpage" else None
        try:
            parsed.append((RegionDraft(**payload), asset_type, exclude))
        except ValidationError as exc:
            return fail(readable_error(exc))

    target_dpi = int(dpi or _crop_dpi())
    rendered: list[dict] = []
    try:
        for region, asset_type, exclude in parsed:
            rendered.append(_render_one(region, target_dpi, asset_type, exclude))
    except crop_service.CropError as exc:
        _cleanup_files(rendered)
        return fail(str(exc))
    except Exception as exc:
        _cleanup_files(rendered)
        return fail(f"题目图片生成失败：{exc}")

    q_text = draft.question_text
    if not q_text.strip():
        parts = [text_provider.region_text(r["page"], r["rect"]) for r in rendered]
        q_text = "\n".join(p for p in parts if p)[:20_000]

    try:
        with transaction():
            question_id = question_repo.create_question(
                subject_id=draft.subject_id,
                grade_id=draft.grade_id,
                semester=draft.semester,
                question_type=draft.question_type,
                question_text=q_text,
                difficulty=draft.difficulty,
                difficulty_set=draft.difficulty_set,
                source_question_no=draft.source_question_no,
                notes=draft.notes,
                source_id=rendered[0]["source"]["source_id"],
                status="normal",
            )
            for index, item in enumerate(rendered):
                question_repo.add_asset(question_id=question_id, **_asset_row(item, index))
    except Exception as exc:
        _cleanup_files(rendered)
        return fail(f"题目保存失败：{exc}")

    system_repo.log_action(
        "create_question", "question", question_id, {"regions": len(rendered)}
    )
    return ok(
        f"已保存题目 {question_id}（含 {len(rendered)} 个区域）",
        {"question_id": question_id, "asset_count": len(rendered)},
    )


def create_batch(
    draft_data: dict | None,
    groups: list[list[dict]],
    dpi: int | None = None,
    answer_groups: list[list[dict]] | None = None,
    question_nos: list[int] | None = None,
) -> ServiceResult:
    """批量创建题目。"""
    try:
        draft = QuestionDraft(**(draft_data or {}))
    except ValidationError as exc:
        return fail(readable_error(exc))

    cleaned: list[list[dict]] = []
    cleaned_answers: list[list[dict]] = []
    cleaned_nos: list[int | None] = []
    for index, group in enumerate(groups):
        if not group:
            continue
        cleaned.append(group)
        raw_answer = (
            answer_groups[index] if answer_groups and index < len(answer_groups) else []
        )
        cleaned_answers.append(list(raw_answer or []))
        qno = (
            int(question_nos[index])
            if question_nos and index < len(question_nos) and question_nos[index]
            else index + 1
        )
        cleaned_nos.append(qno)

    if not cleaned:
        return fail("请先框选题目区域")
    if len(cleaned) > MAX_BATCH:
        return fail(f"一次最多建 {MAX_BATCH} 道题，当前 {len(cleaned)} 道")

    parsed_groups: list[list[RegionDraft]] = []
    for group in cleaned:
        parsed: list[RegionDraft] = []
        for raw in group:
            payload = {k: raw[k] for k in ("page_id", "x0", "y0", "x1", "y1") if k in raw}
            try:
                parsed.append(RegionDraft(**payload))
            except ValidationError as exc:
                return fail(readable_error(exc))
        if parsed:
            parsed_groups.append(parsed)

    parsed_answers: list[list[RegionDraft]] = []
    for raw_group in cleaned_answers:
        parsed_answer: list[RegionDraft] = []
        for raw in raw_group:
            payload = {k: raw[k] for k in ("page_id", "x0", "y0", "x1", "y1") if k in raw}
            try:
                parsed_answer.append(RegionDraft(**payload))
            except ValidationError as exc:
                return fail(readable_error(exc))
        parsed_answers.append(parsed_answer)
    while len(parsed_answers) < len(parsed_groups):
        parsed_answers.append([])

    target_dpi = int(dpi or _crop_dpi())
    rendered_groups: list[list[dict]] = []
    rendered_answers: list[list[dict]] = []
    all_rendered: list[dict] = []
    try:
        for parsed, parsed_answer in zip(parsed_groups, parsed_answers):
            items = [_render_one(region, target_dpi) for region in parsed]
            rendered_groups.append(items)
            all_rendered.extend(items)
            answer_items = _render_answer_group(parsed_answer, target_dpi)
            rendered_answers.append(answer_items)
            all_rendered.extend(answer_items)
    except crop_service.CropError as exc:
        _cleanup_files(all_rendered)
        return fail(str(exc))
    except Exception as exc:
        _cleanup_files(all_rendered)
        return fail(f"题目图片生成失败：{exc}")

    question_ids: list[str] = []
    answer_count = 0
    try:
        with transaction():
            for group_index, items in enumerate(rendered_groups):
                parts = [text_provider.region_text(it["page"], it["rect"]) for it in items]
                auto_text = "\n".join(p for p in parts if p)[:20_000]
                question_id = question_repo.create_question(
                    subject_id=draft.subject_id,
                    question_type=draft.question_type,
                    question_text=draft.question_text or auto_text,
                    difficulty=draft.difficulty,
                    difficulty_set=draft.difficulty_set,
                    source_question_no=cleaned_nos[group_index],
                    notes=draft.notes,
                    source_id=items[0]["source"]["source_id"],
                    status="normal",
                )
                for index, item in enumerate(items):
                    question_repo.add_asset(
                        question_id=question_id, **_asset_row(item, index)
                    )
                answer_items = rendered_answers[group_index]
                if answer_items:
                    answer_id = answer_repo.ensure_answer(question_id)
                    for answer_index, item in enumerate(answer_items):
                        page = item["page"]
                        answer_repo.add_asset(
                            answer_id=answer_id,
                            asset_path=item["info"]["asset_path"],
                            source_page_id=page["page_id"],
                            rect=item["rect"],
                            page_width_pt=page["width_pt"],
                            page_height_pt=page["height_pt"],
                            rotation=int(page.get("rotation") or 0),
                            render_dpi=item["info"]["render_dpi"],
                            sort_order=answer_index,
                        )
                        answer_count += 1
                question_ids.append(question_id)
    except Exception as exc:
        _cleanup_files(all_rendered)
        return fail(f"题目保存失败：{exc}")

    system_repo.log_action(
        "create_question_batch",
        "question",
        question_ids[0],
        {"count": len(question_ids), "ids": question_ids},
    )
    msg = f"已入库 {len(question_ids)} 道题"
    if answer_count:
        msg += f"（附 {answer_count} 张答案图）"
    return ok(
        msg,
        {
            "question_ids": question_ids,
            "count": len(question_ids),
            "answer_count": answer_count,
        },
    )


def update_question(question_id: str, draft_data: dict) -> ServiceResult:
    question = question_repo.get_question(question_id)
    if not question:
        return fail("题目不存在")
    merged = {
        "subject_id": question.get("subject_id") or UNSET_CODE,
        "question_type": question.get("question_type") or UNSET_CODE,
        "question_text": question.get("question_text") or "",
        "difficulty": question.get("difficulty") if question.get("difficulty_set") else None,
        "difficulty_set": question.get("difficulty_set"),
        "source_question_no": question.get("source_question_no"),
        "notes": question.get("notes") or "",
        **(draft_data or {}),
    }
    try:
        draft = QuestionDraft(**merged)
    except ValidationError as exc:
        return fail(readable_error(exc))

    try:
        question_repo.update_question(
            question_id,
            subject_id=draft.subject_id,
            question_type=draft.question_type,
            question_text=draft.question_text,
            difficulty=draft.difficulty,
            difficulty_set=draft.difficulty_set,
            source_question_no=draft.source_question_no,
            notes=draft.notes,
        )
    except Exception as exc:
        return fail(f"保存失败：{exc}")

    system_repo.log_action("update_question", "question", question_id)
    return ok(f"已保存题目 {question_id} 的修改")


def batch_update(question_ids: list[str], fields: dict) -> ServiceResult:
    """批量修改学科 / 题型 / 难度。"""
    ids = [qid for qid in dict.fromkeys(question_ids or []) if qid]
    if not ids:
        return fail("请先勾选要操作的题目")
    if len(ids) > MAX_BATCH_UPDATE:
        return fail(f"一次最多批量操作 {MAX_BATCH_UPDATE} 道题")

    updates: dict = {}
    if fields.get("subject_id"):
        updates["subject_id"] = str(fields["subject_id"])
    if fields.get("question_type"):
        updates["question_type"] = str(fields["question_type"])
    if "difficulty" in fields and fields["difficulty"] not in ("", None):
        d = int(fields["difficulty"])
        if d == 0:
            updates["difficulty"] = 3
            updates["difficulty_set"] = 0
        elif 1 <= d <= 5:
            updates["difficulty"] = d
            updates["difficulty_set"] = 1
        else:
            return fail("难度取值不合法")

    if not updates:
        return fail("请先选择要批量设置的属性")

    affected = question_repo.batch_update_questions(ids, **updates)
    system_repo.log_action(
        "batch_update", "question", ",".join(ids[:20]),
        {"count": affected, "fields": sorted(updates)},
    )
    return ok(f"已批量更新 {affected} 道题", {"count": affected})


def delete_question(question_id: str) -> ServiceResult:
    question = question_repo.get_question(question_id)
    if not question or question.get("purged_at"):
        return fail("题目不存在")
    if question.get("deleted_at"):
        return fail("题目已在回收站里")
    question_repo.soft_delete_question(question_id)
    system_repo.log_action("delete_question", "question", question_id)
    return ok(f"题目 {question_id} 已移入回收站（{RECYCLE_BIN_DAYS} 天内可恢复）")


def batch_delete(question_ids: list[str]) -> ServiceResult:
    ids = [qid for qid in dict.fromkeys(question_ids or []) if qid]
    if not ids:
        return fail("请先勾选要删除的题目")
    removed = question_repo.batch_soft_delete(ids)
    if not removed:
        return fail("所选题目不存在或已在回收站中")
    system_repo.log_action(
        "batch_delete_questions", "question", ",".join(ids[:20]), {"count": removed}
    )
    return ok(f"已将 {removed} 道题移入回收站（{RECYCLE_BIN_DAYS} 天内可恢复）", {"count": removed})


def get_detail(question_id: str) -> dict | None:
    return question_repo.get_question_detail(question_id)


def remove_region(asset_id: str) -> ServiceResult:
    asset = question_repo.get_asset(asset_id)
    if not asset:
        return fail("区域不存在")
    question_id = asset["question_id"]
    if question_repo.count_assets(question_id) <= 1:
        return fail("这是该题唯一的题目图，不能删除；如需删除整题请使用删除题目")
    question_repo.delete_asset(asset_id)
    path = from_rel(asset.get("asset_path"))
    if path and path.exists():
        path.unlink(missing_ok=True)
    return ok("已删除该题目图片区域")


# ------------------------------------------------------------------ 回收站
def list_recycle_bin() -> list[dict]:
    from datetime import datetime

    rows = question_repo.list_deleted_questions()
    now = datetime.now()
    for row in rows:
        try:
            deleted = datetime.strptime(str(row["deleted_at"]), "%Y-%m-%d %H:%M:%S")
            left = RECYCLE_BIN_DAYS - (now - deleted).days
        except (TypeError, ValueError):
            left = RECYCLE_BIN_DAYS
        row["days_left"] = max(0, left)
    return rows


def _purge_questions(question_ids: list[str]) -> int:
    if not question_ids:
        return 0
    in_use = question_repo.paper_asset_paths_in_use()
    removed = 0
    for rel in question_repo.asset_paths_for_questions(question_ids):
        if rel in in_use:
            continue
        path = from_rel(rel)
        if path and path.exists():
            path.unlink(missing_ok=True)
            removed += 1
    question_repo.purge_questions(question_ids)
    return removed


def restore_question(question_id: str) -> ServiceResult:
    question = question_repo.get_question(question_id)
    if not question or question.get("purged_at"):
        return fail("题目不存在")
    if not question.get("deleted_at"):
        return fail("这道题目不在回收站里")
    question_repo.restore_question(question_id)
    system_repo.log_action("restore_question", "question", question_id)
    return ok(f"已恢复题目 {question_id}")


def purge_question(question_id: str) -> ServiceResult:
    question = question_repo.get_question(question_id)
    if not question or question.get("purged_at"):
        return fail("题目不存在")
    if not question.get("deleted_at"):
        return fail("只能永久删除回收站里的题目")
    files = _purge_questions([question_id])
    system_repo.log_action("purge_question", "question", question_id, {"files": files})
    return ok(f"已永久删除题目 {question_id}（清理 {files} 个图片文件）")


def clear_recycle_bin() -> ServiceResult:
    ids = [r["question_id"] for r in question_repo.list_deleted_questions()]
    if not ids:
        return ok("回收站已经是空的")
    files = _purge_questions(ids)
    system_repo.log_action(
        "clear_recycle_bin", "question", "", {"count": len(ids), "files": files}
    )
    return ok(f"已清空回收站：永久删除 {len(ids)} 道题，清理 {files} 个图片文件")


def purge_expired_deleted(days: int | None = None) -> int:
    from datetime import datetime, timedelta

    from app.utils.ids import today_text

    retention = int(days if days is not None else RECYCLE_BIN_DAYS)
    today = today_text()
    if system_repo.get_setting("recycle_last_purge") == today:
        return 0
    cutoff = (datetime.now() - timedelta(days=retention)).strftime("%Y-%m-%d %H:%M:%S")
    ids = question_repo.expired_deleted_ids(cutoff)
    if ids:
        files = _purge_questions(ids)
        system_repo.log_action(
            "purge_expired_deleted", "question", "",
            {"count": len(ids), "files": files, "days": retention},
        )
    system_repo.set_setting("recycle_last_purge", today)
    return len(ids)
