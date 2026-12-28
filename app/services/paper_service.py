"""手动组卷服务层：支持「练习模式（按顺序直排）」与「标准试卷模式（按题型分大题）」。"""
from __future__ import annotations

from datetime import datetime

from app.config.defaults import MAX_HEADER_FOOTER_LENGTH, UNSET_CODE, UNSET_LABEL
from app.repositories import answer_repo, paper_repo, question_repo, system_repo
from app.services.result import ServiceResult, fail, ok
from app.utils.source_label import summarize_source_name

MAX_ITEMS = 200
TYPE_ORDER = [
    "choice",
    "fill",
    "judge",
    "calculation",
    "drawing",
    "experiment",
    "answer",
    "comprehensive",
    "other",
    "unset",
]


def create(
    name: str,
    *,
    paper_mode: str = "practice",
    notes: str = "",
) -> ServiceResult:
    name = (name or "").strip()
    if not name:
        return fail("试卷名称不能为空")
    mode = paper_mode if paper_mode in ("practice", "exam") else "practice"
    paper_id = paper_repo.create_paper(
        name, paper_mode=mode, answer_mode="with_analysis", notes=notes
    )
    return ok(f"已创建试卷《{name}》", {"paper_id": paper_id})


def list_all(limit: int = 50) -> list[dict]:
    return paper_repo.list_papers(limit)


def detail(paper_id: str) -> dict | None:
    paper = paper_repo.get_paper(paper_id)
    if not paper:
        return None
    paper.setdefault("paper_mode", "practice")
    paper["items"] = paper_repo.list_items(paper_id)
    paper["item_count"] = len(paper["items"])
    return paper


def remove(paper_id: str) -> ServiceResult:
    paper = paper_repo.get_paper(paper_id)
    if not paper:
        return fail("试卷不存在")
    paper_repo.delete_paper(paper_id)
    return ok(f"已删除试卷《{paper['name']}》")


def rename(paper_id: str, name: str) -> ServiceResult:
    name = (name or "").strip()
    if not name:
        return fail("试卷名称不能为空")
    if not paper_repo.get_paper(paper_id):
        return fail("试卷不存在")
    paper_repo.update_paper(paper_id, name=name)
    return ok("已更新试卷名称")


def set_paper_mode(paper_id: str, paper_mode: str) -> ServiceResult:
    if paper_mode not in ("practice", "exam"):
        return fail("组卷模式不合法")
    if not paper_repo.get_paper(paper_id):
        return fail("试卷不存在")
    paper_repo.update_paper(paper_id, paper_mode=paper_mode)
    return ok("已切换组卷模式")


def _clean_hf_text(value: str) -> str:
    return (value or "").replace("\r\n", " ").replace("\r", " ").replace("\n", " ").strip()


def set_header_footer(
    paper_id: str, header_text: str = "", footer_text: str = ""
) -> ServiceResult:
    if not paper_repo.get_paper(paper_id):
        return fail("试卷不存在")
    header = _clean_hf_text(header_text)
    footer = _clean_hf_text(footer_text)
    for label, text in (("页眉", header), ("页脚", footer)):
        if len(text) > MAX_HEADER_FOOTER_LENGTH:
            return fail(f"{label}最多 {MAX_HEADER_FOOTER_LENGTH} 个字")
    paper_repo.update_paper(paper_id, header_text=header, footer_text=footer)
    return ok("已保存页眉页脚设置")


def set_intro_note(
    paper_id: str, intro_note: str = "", show_intro_note: bool = True
) -> ServiceResult:
    if not paper_repo.get_paper(paper_id):
        return fail("试卷不存在")
    clean = (intro_note or "").strip()[:1200]
    paper_repo.update_paper(
        paper_id, intro_note=clean, show_intro_note=1 if show_intro_note else 0
    )
    return ok("已保存卷首审题提醒设置")


def set_paper_student(paper_id: str, student_id: str = "") -> ServiceResult:
    if not paper_repo.get_paper(paper_id):
        return fail("试卷不存在")
    paper_repo.update_paper(paper_id, student_id=(student_id or "").strip() or None)
    return ok("已更新试卷关联学生")


def set_show_question_source(paper_id: str, show: bool = True) -> ServiceResult:
    if not paper_repo.get_paper(paper_id):
        return fail("试卷不存在")
    paper_repo.update_paper(paper_id, show_question_source=1 if show else 0)
    return ok("已更新题目来源显示设置")


def _type_rank(question_type: str) -> int:
    code = question_type or UNSET_CODE
    return TYPE_ORDER.index(code) if code in TYPE_ORDER else len(TYPE_ORDER)


def _type_names() -> dict[str, str]:
    return {row["type_code"]: row["name"] for row in system_repo.list_question_types(enabled_only=False)}


def _answer_snapshot(question_id: str) -> dict:
    answer = answer_repo.get_answer(question_id) or {}
    assets = answer.get("assets") or []
    return {
        "answer_text": answer.get("answer_text") or "",
        "review_status": answer.get("review_status") or "none",
        "source_description": answer.get("source_description") or "",
        "assets": [{"asset_path": a["asset_path"]} for a in assets],
    }


def _answer_state(state: dict) -> str:
    has_text = bool((state.get("answer_text") or "").strip())
    has_image = int(state.get("asset_count") or 0) > 0
    if has_text and has_image:
        return "both"
    if has_text:
        return "text"
    if has_image:
        return "image"
    return "none"


def add_questions(paper_id: str, question_ids: list[str]) -> ServiceResult:
    """将勾选题目按用户勾选顺序追加到试卷末尾（已在卷中的自动跳过）。"""
    paper = paper_repo.get_paper(paper_id)
    if not paper:
        return fail("目标试卷不存在")
    ids = [qid for qid in dict.fromkeys(question_ids or []) if qid]
    if not ids:
        return fail("没有选中任何题目")

    existing = {item["question_id"] for item in paper_repo.list_items(paper_id)}
    fresh = [qid for qid in ids if qid not in existing]
    if not fresh:
        return ok("所选题目已在当前试卷中", {"added": 0})
    if paper_repo.count_items(paper_id) + len(fresh) > MAX_ITEMS:
        return fail(f"一份试卷最多容纳 {MAX_ITEMS} 道题")

    questions = [question_repo.get_question(qid) for qid in fresh]
    questions = [q for q in questions if q and not q.get("deleted_at")]
    if not questions:
        return fail("所选题目不存在或已删除")

    answers = answer_repo.answer_state_map([q["question_id"] for q in questions])
    type_names = _type_names()
    added = 0
    for q in questions:
        qid = q["question_id"]
        qtype = q.get("question_type") or UNSET_CODE
        assets = question_repo.list_assets(qid)
        ans_state = answers.get(qid) or {}
        paper_repo.add_item(
            paper_id,
            qid,
            group_label=type_names.get(qtype, UNSET_LABEL),
            question_snapshot={
                "question_id": qid,
                "question_type": qtype,
                "difficulty": q.get("difficulty"),
                "difficulty_set": q.get("difficulty_set"),
                "source_question_no": q.get("source_question_no"),
                "source_name": q.get("source_name") or "",
                "source_short_name": (
                    (q.get("source_short_name") or "").strip()
                    or summarize_source_name(q.get("source_name") or "")
                ),
                "question_text": q.get("question_text") or "",
                "notes": q.get("notes") or "",
                "subject_id": q.get("subject_id") or UNSET_CODE,
                "source_id": q.get("source_id") or "",
            },
            answer_snapshot=_answer_snapshot(qid),
            asset_snapshot=[
                {
                    "asset_path": a["asset_path"],
                    "asset_type": a["asset_type"],
                    "sort_order": a["sort_order"],
                }
                for a in assets
            ],
            answer_status_snapshot=_answer_state(ans_state),
        )
        added += 1

    return ok(f"已向《{paper['name']}》加入 {added} 道题", {"added": added})


def remove_item(item_id: str) -> ServiceResult:
    item = paper_repo.get_item(item_id)
    if not item:
        return fail("条目不存在")
    paper_repo.remove_item(item_id)
    return ok("已从试卷中移除该题")


def clear_items(paper_id: str) -> ServiceResult:
    if not paper_repo.get_paper(paper_id):
        return fail("试卷不存在")
    paper_repo.clear_items(paper_id)
    return ok("已清空本卷全部题目")


def reorder(paper_id: str, item_ids: list[str]) -> ServiceResult:
    existing = {item["item_id"] for item in paper_repo.list_items(paper_id)}
    if set(item_ids) != existing:
        return fail("排序列表与当前试卷题目不一致，请刷新重试")
    paper_repo.reorder_items(paper_id, item_ids)
    return ok("已调整题目顺序")


def move_item(paper_id: str, item_id: str, offset: int) -> ServiceResult:
    items = paper_repo.list_items(paper_id)
    ids = [item["item_id"] for item in items]
    if item_id not in ids:
        return fail("条目不属于这份试卷")
    index = ids.index(item_id)
    target = index + offset
    if target < 0 or target >= len(ids):
        return ok("已经在最边上")
    ids[index], ids[target] = ids[target], ids[index]
    return reorder(paper_id, ids)


def sort_items_by_type(paper_id: str) -> ServiceResult:
    """一键按标准题型顺序（选择 → 填空 → 解答…）重排卷内题目顺序并同步题型快照。"""
    refresh_snapshot(paper_id)
    items = paper_repo.list_items(paper_id)
    if not items:
        return fail("试卷里还没有题目")
    ordered = sorted(
        items,
        key=lambda it: (
            _type_rank((it.get("question") or {}).get("question_type") or UNSET_CODE),
            int(it.get("sort_order") or 0),
        ),
    )
    paper_repo.reorder_items(paper_id, [it["item_id"] for it in ordered])
    return ok("已按标准题型顺序重排题目")


def update_item_question_type(item_id: str, question_type: str) -> ServiceResult:
    """在组卷页直接快捷修改某题的题型（同时同步回题库与本卷快照）。"""
    item = paper_repo.get_item(item_id)
    if not item:
        return fail("条目不存在")
    qid = item["question_id"]
    question_repo.update_question(qid, question_type=question_type)
    q = question_repo.get_question(qid)
    if q:
        type_names = _type_names()
        snap = paper_repo._loads(item.get("question_snapshot"))
        snap["question_type"] = question_type
        paper_repo.update_item_snapshot(
            item_id,
            question_snapshot=snap,
            group_label=type_names.get(question_type, UNSET_LABEL),
        )
    return ok("已更新题型")


def refresh_snapshot(paper_id: str) -> ServiceResult:
    """按题库最新状态同步本卷题目的题型、题图与答案快照。"""
    items = paper_repo.list_items(paper_id)
    if not items:
        return fail("试卷里还没有题目")
    ids = [item["question_id"] for item in items]
    answers = answer_repo.answer_state_map(ids)
    type_names = _type_names()
    for item in items:
        q = question_repo.get_question(item["question_id"])
        if not q:
            continue
        qid = item["question_id"]
        qtype = q.get("question_type") or UNSET_CODE
        paper_repo.update_item_snapshot(
            item["item_id"],
            question_snapshot={
                "question_id": qid,
                "question_type": qtype,
                "difficulty": q.get("difficulty"),
                "difficulty_set": q.get("difficulty_set"),
                "source_question_no": q.get("source_question_no"),
                "source_name": q.get("source_name") or "",
                "source_short_name": (
                    (q.get("source_short_name") or "").strip()
                    or summarize_source_name(q.get("source_name") or "")
                ),
                "question_text": q.get("question_text") or "",
                "notes": q.get("notes") or "",
                "subject_id": q.get("subject_id") or UNSET_CODE,
                "source_id": q.get("source_id") or "",
            },
            answer_snapshot=_answer_snapshot(qid),
            asset_snapshot=[
                {
                    "asset_path": a["asset_path"],
                    "asset_type": a["asset_type"],
                    "sort_order": a["sort_order"],
                }
                for a in question_repo.list_assets(qid)
            ],
            answer_status_snapshot=_answer_state(answers.get(qid) or {}),
            group_label=type_names.get(qtype, UNSET_LABEL),
        )
    return ok(f"已同步 {len(items)} 道题的最新题型与答案")


def default_name() -> str:
    stamp = datetime.now().strftime("%Y-%m-%d")
    return f"练习卷 {stamp}"
