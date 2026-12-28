"""试卷与试卷条目读写。

关键设计：**条目里存快照**。
历史试卷一旦生成，就不再随题库变化——即使原题被改了难度、答案被重写，
甚至题目被删除，那份已经发出去的卷子还是原样。所以
practice_paper_items 里保存 question/answer/asset 三份 JSON 快照，
生成 PDF 时只读快照，不回查题库。

这条约束的代价是数据冗余，换来的是「发出去的卷子不会变」，
对老师来说这个确定性比省几 KB 重要得多。
"""
from __future__ import annotations

import json
from typing import Any

from app.database.connection import query_all, query_one, query_value, transaction
from app.repositories.base import row_to_dict, rows_to_dicts
from app.utils.ids import SEQ_PAPER, SEQ_PAPER_ITEM, next_id, now_text

PAPER_FIELDS = {
    "name", "subject_id", "grade_id", "selection_conditions",
    "answer_mode", "student_pdf_path", "answer_pdf_path", "status", "notes",
    "header_text", "footer_text", "paper_mode",
    "student_id", "intro_note", "show_intro_note", "diagnosis_raw",
    "show_question_source",
}


def create_paper(
    name: str,
    *,
    subject_id: str = "",
    grade_id: str = "",
    conditions: dict | None = None,
    answer_mode: str = "with_analysis",
    paper_mode: str = "practice",
    notes: str = "",
    student_id: str = "",
    intro_note: str = "",
    show_intro_note: int = 1,
    diagnosis_raw: str = "",
    show_question_source: int = 1,
) -> str:
    mode = paper_mode if paper_mode in ("practice", "exam") else "practice"
    with transaction() as conn:
        paper_id = next_id(conn, SEQ_PAPER)
        ts = now_text()
        conn.execute(
            "INSERT INTO practice_papers(paper_id, name, subject_id, grade_id, "
            "selection_conditions, answer_mode, paper_mode, status, notes, "
            "student_id, intro_note, show_intro_note, diagnosis_raw, show_question_source, "
            "created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                paper_id, name, subject_id or None, grade_id or None,
                json.dumps(conditions or {}, ensure_ascii=False),
                answer_mode, mode, notes,
                student_id or None, intro_note or "", int(bool(show_intro_note)),
                diagnosis_raw or "", int(bool(show_question_source)),
                ts, ts,
            ),
        )
    return paper_id


def get_paper(paper_id: str) -> dict | None:
    paper = row_to_dict(
        query_one(
            "SELECT p.*, st.name AS student_name, st.grade_note AS student_grade_note "
            "FROM practice_papers p "
            "LEFT JOIN students st ON st.student_id = p.student_id "
            "WHERE p.paper_id = ?",
            (paper_id,),
        )
    )
    if paper:
        paper["conditions"] = _loads(paper.get("selection_conditions"))
    return paper


def list_papers(limit: int = 50, student_id: str = "") -> list[dict]:
    where_sql = "WHERE p.student_id = ? " if student_id else ""
    params: tuple = (student_id, limit) if student_id else (limit,)
    papers = rows_to_dicts(
        query_all(
            "SELECT p.*, st.name AS student_name, COUNT(i.item_id) AS item_count "
            "FROM practice_papers p "
            "LEFT JOIN students st ON st.student_id = p.student_id "
            "LEFT JOIN practice_paper_items i ON i.paper_id = p.paper_id "
            f"{where_sql}"
            "GROUP BY p.paper_id ORDER BY p.created_at DESC, p.paper_id DESC LIMIT ?",
            params,
        )
    )
    for paper in papers:
        paper["conditions"] = _loads(paper.get("selection_conditions"))
    return papers


def update_paper(paper_id: str, **fields: Any) -> None:
    data = {k: v for k, v in fields.items() if k in PAPER_FIELDS}
    if "selection_conditions" in data and not isinstance(data["selection_conditions"], str):
        data["selection_conditions"] = json.dumps(
            data["selection_conditions"] or {}, ensure_ascii=False
        )
    if not data:
        return
    assignments = ", ".join(f"{key} = ?" for key in data)
    with transaction() as conn:
        conn.execute(
            f"UPDATE practice_papers SET {assignments}, updated_at = ? WHERE paper_id = ?",
            (*data.values(), now_text(), paper_id),
        )


def delete_paper(paper_id: str) -> None:
    with transaction() as conn:
        # 条目由外键 CASCADE 删除
        conn.execute("DELETE FROM practice_papers WHERE paper_id = ?", (paper_id,))


# ------------------------------------------------------------------ 条目
def add_item(
    paper_id: str,
    question_id: str,
    *,
    sort_order: int | None = None,
    group_label: str = "",
    question_snapshot: dict | None = None,
    answer_snapshot: dict | None = None,
    asset_snapshot: list | None = None,
    answer_status_snapshot: str = "none",
    full_score: float | None = None,
) -> str:
    with transaction() as conn:
        item_id = next_id(conn, SEQ_PAPER_ITEM)
        if sort_order is None:
            row = conn.execute(
                "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM practice_paper_items "
                "WHERE paper_id = ?",
                (paper_id,),
            ).fetchone()
            sort_order = int(row[0]) if row else 0
        conn.execute(
            "INSERT INTO practice_paper_items(item_id, paper_id, question_id, sort_order, "
            "group_label, question_snapshot, answer_snapshot, asset_snapshot, "
            "answer_status_snapshot, full_score, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                item_id, paper_id, question_id, int(sort_order), group_label,
                json.dumps(question_snapshot or {}, ensure_ascii=False),
                json.dumps(answer_snapshot or {}, ensure_ascii=False),
                json.dumps(asset_snapshot or [], ensure_ascii=False),
                answer_status_snapshot, full_score, now_text(),
            ),
        )
    return item_id


def list_items(paper_id: str) -> list[dict]:
    items = rows_to_dicts(
        query_all(
            "SELECT * FROM practice_paper_items WHERE paper_id = ? "
            "ORDER BY sort_order, item_id",
            (paper_id,),
        )
    )
    for item in items:
        item["question"] = _loads(item.get("question_snapshot"))
        item["answer"] = _loads(item.get("answer_snapshot"))
        item["assets"] = _loads(item.get("asset_snapshot")) or []
    return items


def get_item(item_id: str) -> dict | None:
    return row_to_dict(
        query_one("SELECT * FROM practice_paper_items WHERE item_id = ?", (item_id,))
    )


def update_item_snapshot(
    item_id: str,
    *,
    question_snapshot: dict | None = None,
    answer_snapshot: dict | None = None,
    asset_snapshot: list | None = None,
    answer_status_snapshot: str | None = None,
    group_label: str | None = None,
    full_score: float | None = None,
) -> None:
    """重拍快照。只有用户明确点「按题库刷新」时才调用。"""
    data: dict[str, Any] = {}
    if question_snapshot is not None:
        data["question_snapshot"] = json.dumps(question_snapshot, ensure_ascii=False)
    if answer_snapshot is not None:
        data["answer_snapshot"] = json.dumps(answer_snapshot, ensure_ascii=False)
    if asset_snapshot is not None:
        data["asset_snapshot"] = json.dumps(asset_snapshot, ensure_ascii=False)
    if answer_status_snapshot is not None:
        data["answer_status_snapshot"] = answer_status_snapshot
    if group_label is not None:
        data["group_label"] = group_label
    if full_score is not None:
        data["full_score"] = full_score
    if not data:
        return
    assignments = ", ".join(f"{key} = ?" for key in data)
    with transaction() as conn:
        conn.execute(
            f"UPDATE practice_paper_items SET {assignments} WHERE item_id = ?",
            (*data.values(), item_id),
        )


def remove_item(item_id: str) -> None:
    with transaction() as conn:
        row = conn.execute(
            "SELECT paper_id FROM practice_paper_items WHERE item_id = ?", (item_id,)
        ).fetchone()
        conn.execute("DELETE FROM practice_paper_items WHERE item_id = ?", (item_id,))
        if row:
            _renumber(conn, row[0])


def clear_items(paper_id: str) -> None:
    with transaction() as conn:
        conn.execute("DELETE FROM practice_paper_items WHERE paper_id = ?", (paper_id,))


def reorder_items(paper_id: str, item_ids: list[str]) -> None:
    with transaction() as conn:
        # 两步走：UNIQUE(paper_id, sort_order) 直接交换会中途撞车
        for index, item_id in enumerate(item_ids):
            conn.execute(
                "UPDATE practice_paper_items SET sort_order = ? "
                "WHERE item_id = ? AND paper_id = ?",
                (-index - 1, item_id, paper_id),
            )
        for index, item_id in enumerate(item_ids):
            conn.execute(
                "UPDATE practice_paper_items SET sort_order = ? "
                "WHERE item_id = ? AND paper_id = ?",
                (index, item_id, paper_id),
            )


def count_items(paper_id: str) -> int:
    return int(
        query_value(
            "SELECT COUNT(*) FROM practice_paper_items WHERE paper_id = ?", (paper_id,)
        )
        or 0
    )


def paper_ids_for_question(question_id: str) -> list[str]:
    """这道题被哪些试卷用过——删除题目时要提醒，避免历史卷子指向空。"""
    rows = query_all(
        "SELECT DISTINCT paper_id FROM practice_paper_items WHERE question_id = ?",
        (question_id,),
    )
    return [str(r["paper_id"]) for r in rows]


def _renumber(conn, paper_id: str) -> None:
    rows = conn.execute(
        "SELECT item_id FROM practice_paper_items WHERE paper_id = ? ORDER BY sort_order",
        (paper_id,),
    ).fetchall()
    for index, row in enumerate(rows):
        conn.execute(
            "UPDATE practice_paper_items SET sort_order = ? WHERE item_id = ?",
            (-index - 1, row[0]),
        )
    for index, row in enumerate(rows):
        conn.execute(
            "UPDATE practice_paper_items SET sort_order = ? WHERE item_id = ?",
            (index, row[0]),
        )


def _loads(value) -> Any:
    if not value:
        return {}
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return {}
