"""框选校对工作台服务层：草稿加载 / 重新识别 / 人工确认入库唯一出口。

严格遵守 PROJECT_RULES.md 规则2 与 规则3：
- 自动识别结果只写入 editor_drafts 草稿，绝不自动进正式题库；
- 用户在双栏 PDF 画布上人工核对并点击「确认入库」后，由 commit_plan() 统一裁图落库；
- 入库时仅自动记录题目来源文件名与原卷题号，学科/题型/难度均为「未设置」，答案无二次关卡直接可用。
"""
from __future__ import annotations

from collections import defaultdict

from pydantic import ValidationError

from app.config.defaults import UNSET_CODE
from app.config.paths import ANSWER_ASSETS, from_rel
from app.config.settings import get_settings
from app.database.connection import transaction
from app.models.question import RegionDraft, readable_error
from app.repositories import (
    answer_repo,
    page_repo,
    question_repo,
    source_repo,
    system_repo,
)
from app.services import (
    box_ops,
    crop_service,
    draft_service,
    text_provider,
    whole_paper_service,
)
from app.services.result import ServiceResult, fail, ok
from app.utils import images


def _crop_dpi() -> int:
    return int((get_settings().get("import", {}) or {}).get("crop_dpi", 300) or 300)


def _cleanup_files(paths: list[str]) -> None:
    for rel in paths:
        p = from_rel(rel)
        if p and p.exists():
            p.unlink(missing_ok=True)


def load_or_analyze(source_id: str) -> ServiceResult:
    """优先恢复已保存的框选草稿；无草稿则自动识别并写入初始草稿。"""
    source = source_repo.get_source(source_id)
    if not source:
        return fail("试卷资料不存在，可能已被删除")

    cached = draft_service.load_plan(source_id)
    if cached is not None:
        cached["source_name"] = source["name"]
        cached["answer_source_id"] = str(source.get("answer_source_id") or "")
        cached["answer_source_name"] = str(source.get("answer_source_name") or "")
        return ok("已恢复上次保存的框选草稿", cached)

    # 若该试卷此前已确认入库且无未完成草稿，绝不静默重跑识别生成假草稿，避免误导用户重复点击入库
    committed_cnt = question_repo.count_questions(source_id=source_id)
    if committed_cnt > 0:
        return ok(
            f"《{source['name']}》已确认入库（共 {committed_cnt} 道题）",
            {
                "schema_ver": 2,
                "already_committed": True,
                "committed_count": committed_cnt,
                "mode": source.get("import_mode") or "single_qa",
                "source_id": source_id,
                "source_name": source["name"],
                "answer_source_id": str(source.get("answer_source_id") or ""),
                "answer_source_name": str(source.get("answer_source_name") or ""),
                "split_page": None,
                "split_reason": "",
                "boxes": [],
                "warnings": [],
            },
        )

    res = whole_paper_service.analyze_source(source_id)
    if not res.ok:
        return res
    plan = res.data
    draft_service.save_plan(source_id, plan, force=True)
    return res


def reanalyze(source_id: str, mode: str | None = None) -> ServiceResult:
    """放弃当前草稿改动，按指定模式重新自动识别全卷。"""
    source = source_repo.get_source(source_id)
    if not source:
        return fail("试卷资料不存在")
    if mode and mode in ("single_q", "single_qa", "pair_qa"):
        source_repo.update_source(source_id, import_mode=mode)
    res = whole_paper_service.analyze_source(source_id, mode=mode)
    if not res.ok:
        return res
    draft_service.save_plan(source_id, res.data, force=True)
    return res


def save_draft_boxes(source_id: str, boxes: list[dict]) -> ServiceResult:
    """保存用户在前端画布微调后的框选草稿。"""
    source = source_repo.get_source(source_id)
    if not source:
        return fail("试卷资料不存在")
    current = draft_service.load_plan(source_id) or {
        "schema_ver": 2,
        "mode": source.get("import_mode") or "single_qa",
        "source_id": source_id,
        "source_name": source["name"],
        "answer_source_id": str(source.get("answer_source_id") or ""),
        "answer_source_name": str(source.get("answer_source_name") or ""),
        "split_page": None,
        "split_reason": "",
        "warnings": [],
    }
    norm = box_ops.normalize_boxes(boxes)
    current["boxes"] = norm
    current["summary"] = box_ops.summarize_boxes(norm)
    saved = draft_service.save_plan(source_id, current, force=True)
    if not saved:
        return fail("草稿保存失败，请检查磁盘空间")
    return ok(
        f"草稿已保存（共 {current['summary']['question_count']} 道题，"
        f"{current['summary']['a_box_count']} 个答案框）",
        current,
    )


def commit_plan(
    source_id: str,
    boxes: list[dict],
    *,
    ignore_orphan_answers: bool = False,
    allow_duplicate_qnos: bool = False,
    dpi: int | None = None,
) -> ServiceResult:
    """人工确认入库：将画布上的题目框与答案框裁剪为高清图并正式写入题库。"""
    source = source_repo.get_source(source_id)
    if not source:
        return fail("来源试卷不存在，可能已被删除")

    norm = box_ops.normalize_boxes(boxes)
    q_by_no: dict[int, list[dict]] = defaultdict(list)
    a_by_no: dict[int, list[dict]] = defaultdict(list)
    for b in norm:
        if b["side"] == "q":
            q_by_no[int(b["qno"])].append(b)
        else:
            a_by_no[int(b["qno"])].append(b)

    sorted_qnos = sorted(q_by_no.keys())
    if not sorted_qnos:
        return fail("画布中还没有任何题目框，请先框选至少一道题再确认入库")

    if not allow_duplicate_qnos:
        existing_qs = question_repo.list_source_questions_ordered(source_id)
        existing_qnos = {
            int(q["source_question_no"])
            for q in existing_qs
            if q.get("source_question_no") is not None
        }
        dup_qnos = sorted(set(sorted_qnos) & existing_qnos)
        if dup_qnos:
            shown_dups = "、".join(str(n) for n in dup_qnos[:12])
            more = "…" if len(dup_qnos) > 12 else ""
            return fail(
                f"《{source['name']}》的第 {shown_dups}{more} 题（共 {len(dup_qnos)} 道）已在正式题库中，"
                "已自动拦截重复入库！如需重导，请先到「📚 题库管理」删除该卷旧题，或仅保留新增题号框。",
                {"duplicate_qnos": dup_qnos},
            )

    orphan_anos = sorted(set(a_by_no.keys()) - set(sorted_qnos))
    if orphan_anos and not ignore_orphan_answers:
        shown = "、".join(str(n) for n in orphan_anos[:10])
        return fail(
            f"存在未匹配到题目的孤立答案框（答案号：{shown}）。"
            "请先双击修改其号码、删除多余答案框，或勾选忽略孤立答案框后再确认入库。",
            {"orphan_anos": orphan_anos},
        )

    # 先校验全部坐标并加载所需页面
    page_cache: dict[str, tuple[dict, dict]] = {}

    def _get_page_and_source(pid: str) -> tuple[dict, dict]:
        if pid in page_cache:
            return page_cache[pid]
        p = page_repo.get_page(pid)
        if not p:
            raise crop_service.CropError(f"页面 {pid} 不存在，可能已被删除")
        s = source_repo.get_source(p["source_id"])
        if not s:
            raise crop_service.CropError(f"资料 {p['source_id']} 不存在")
        page_cache[pid] = (p, s)
        return p, s

    parsed_items: list[dict] = []
    for qno in sorted_qnos:
        q_regs: list[RegionDraft] = []
        for raw in sorted(q_by_no[qno], key=box_ops.sort_key):
            try:
                q_regs.append(
                    RegionDraft(
                        page_id=raw["page_id"],
                        x0=raw["x0"],
                        y0=raw["y0"],
                        x1=raw["x1"],
                        y1=raw["y1"],
                    )
                )
            except ValidationError as exc:
                return fail(f"第 {qno} 题框选不合法：{readable_error(exc)}")

        a_regs: list[RegionDraft] = []
        for raw in sorted(a_by_no.get(qno) or [], key=box_ops.sort_key):
            try:
                a_regs.append(
                    RegionDraft(
                        page_id=raw["page_id"],
                        x0=raw["x0"],
                        y0=raw["y0"],
                        x1=raw["x1"],
                        y1=raw["y1"],
                    )
                )
            except ValidationError as exc:
                return fail(f"第 {qno} 题答案框不合法：{readable_error(exc)}")

        parsed_items.append({"qno": qno, "q_regs": q_regs, "a_regs": a_regs})

    target_dpi = int(dpi or _crop_dpi())
    created_files: list[str] = []
    rendered_items: list[dict] = []

    try:
        for entry in parsed_items:
            q_rendered: list[dict] = []
            text_parts: list[str] = []
            for reg in entry["q_regs"]:
                page, src = _get_page_and_source(reg.page_id)
                info = crop_service.save_crop(src, page, reg.rect, target_dpi, prefix="q")
                created_files.append(info["asset_path"])
                img_path = from_rel(info["asset_path"])
                q_rendered.append({
                    "page": page,
                    "info": info,
                    "rect": reg.rect,
                    "dhash": images.dhash(img_path) if img_path and img_path.exists() else None,
                })
                snippet = text_provider.region_text(page, reg.rect)
                if snippet:
                    text_parts.append(snippet)

            a_rendered: list[dict] = []
            for reg in entry["a_regs"]:
                page, src = _get_page_and_source(reg.page_id)
                info = crop_service.save_crop(
                    src, page, reg.rect, target_dpi, prefix="an", base_dir=ANSWER_ASSETS
                )
                created_files.append(info["asset_path"])
                a_rendered.append({
                    "page": page,
                    "info": info,
                    "rect": reg.rect,
                })

            rendered_items.append({
                "qno": entry["qno"],
                "q_rendered": q_rendered,
                "a_rendered": a_rendered,
                "question_text": "\n".join(text_parts)[:20_000],
            })
    except crop_service.CropError as exc:
        _cleanup_files(created_files)
        return fail(str(exc))
    except Exception as exc:
        _cleanup_files(created_files)
        return fail(f"裁剪生成图片失败：{exc}")

    question_ids: list[str] = []
    matched_answers = 0
    try:
        with transaction():
            for item in rendered_items:
                qid = question_repo.create_question(
                    subject_id=UNSET_CODE,
                    question_type=UNSET_CODE,
                    question_text=item["question_text"],
                    difficulty=3,
                    difficulty_set=0,
                    source_question_no=int(item["qno"]),
                    source_id=source_id,
                    status="normal",
                    notes="",
                )
                for idx, qr in enumerate(item["q_rendered"]):
                    p = qr["page"]
                    question_repo.add_asset(
                        question_id=qid,
                        asset_path=qr["info"]["asset_path"],
                        asset_type="crop",
                        source_page_id=p["page_id"],
                        rect=qr["rect"],
                        page_width_pt=p["width_pt"],
                        page_height_pt=p["height_pt"],
                        rotation=int(p.get("rotation") or 0),
                        render_dpi=qr["info"]["render_dpi"],
                        sort_order=idx,
                        dhash=qr["dhash"],
                    )
                if item["a_rendered"]:
                    aid = answer_repo.ensure_answer(qid)
                    for idx, ar in enumerate(item["a_rendered"]):
                        p = ar["page"]
                        answer_repo.add_asset(
                            answer_id=aid,
                            asset_path=ar["info"]["asset_path"],
                            source_page_id=p["page_id"],
                            rect=ar["rect"],
                            page_width_pt=p["width_pt"],
                            page_height_pt=p["height_pt"],
                            rotation=int(p.get("rotation") or 0),
                            render_dpi=ar["info"]["render_dpi"],
                            sort_order=idx,
                        )
                    matched_answers += 1
                question_ids.append(qid)
            source_repo.update_source(source_id, status="processed")
    except Exception as exc:
        _cleanup_files(created_files)
        return fail(f"题库写入失败，已自动回滚：{exc}")

    draft_service.clear_plan(source_id)
    system_repo.log_action(
        "workbench.commit",
        "source",
        source_id,
        {
            "source_name": source["name"],
            "question_count": len(question_ids),
            "matched_answers": matched_answers,
            "first_id": question_ids[0],
            "last_id": question_ids[-1],
        },
    )

    msg = f"已确认入库 {len(question_ids)} 道题（来源：《{source['name']}》）"
    if matched_answers:
        msg += f"，其中 {matched_answers} 道已附带答案图片"
    return ok(
        msg,
        {
            "source_id": source_id,
            "source_name": source["name"],
            "question_ids": question_ids,
            "count": len(question_ids),
            "matched_answers": matched_answers,
        },
    )
