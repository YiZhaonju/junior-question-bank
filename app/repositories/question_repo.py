"""题目表与题目图片区域表读写。"""
from __future__ import annotations

from typing import Any

from app.config.defaults import UNSET_CODE
from app.database.connection import query_all, query_one, query_value, transaction
from app.repositories.base import row_to_dict, rows_to_dicts
from app.utils.ids import SEQ_ASSET, SEQ_QUESTION, next_id, now_text

QUESTION_FIELDS = {
    "subject_id", "grade_id", "semester", "chapter_id", "question_type",
    "question_text", "primary_knowledge_point_id", "difficulty", "difficulty_set",
    "source_question_no", "status", "source_id", "notes",
}


def create_question(**fields: Any) -> str:
    data = {k: v for k, v in fields.items() if k in QUESTION_FIELDS}
    data.setdefault("subject_id", UNSET_CODE)
    data.setdefault("question_type", UNSET_CODE)
    data.setdefault("question_text", "")
    data.setdefault("difficulty", 3)
    data.setdefault("difficulty_set", 0)
    data.setdefault("status", "normal")
    data.setdefault("semester", "")
    data.setdefault("notes", "")

    with transaction() as conn:
        question_id = next_id(conn, SEQ_QUESTION)
        ts = now_text()
        columns = ["question_id", *data.keys(), "created_at", "updated_at"]
        values = [question_id, *data.values(), ts, ts]
        conn.execute(
            f"INSERT INTO questions({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
            values,
        )
    return question_id


def get_question(question_id: str) -> dict | None:
    return row_to_dict(
        query_one(
            "SELECT q.*, s.name AS subject_name, t.name AS type_name, "
            "src.name AS source_name, COALESCE(src.short_name, '') AS source_short_name "
            "FROM questions q "
            "LEFT JOIN subjects s ON s.subject_id = q.subject_id "
            "LEFT JOIN question_types t ON t.type_code = q.question_type "
            "LEFT JOIN sources src ON src.source_id = q.source_id "
            "WHERE q.question_id = ?",
            (question_id,),
        )
    )


def get_question_detail(question_id: str) -> dict | None:
    q = get_question(question_id)
    if not q:
        return None
    q["assets"] = list_assets(question_id)
    return q


def _build_filter_where(
    *,
    subject_id: str = "",
    grade_id: str = "",
    question_type: str = "",
    difficulty: int | None = None,
    status: str = "",
    keyword: str = "",
    source_id: str = "",
    has_answer: str = "",
    tag_ids: list[str] | None = None,
    tag_mode: str = "any",
) -> tuple[str, list[Any]]:
    clauses = ["q.deleted_at IS NULL", "q.purged_at IS NULL"]
    params: list[Any] = []
    if subject_id:
        clauses.append("q.subject_id = ?")
        params.append(subject_id)
    if grade_id:
        clauses.append("q.grade_id = ?")
        params.append(grade_id)
    if question_type:
        clauses.append("q.question_type = ?")
        params.append(question_type)
    if difficulty is not None and difficulty != "":
        d_int = int(difficulty)
        if d_int == 0:
            clauses.append("COALESCE(q.difficulty_set, 0) = 0")
        else:
            clauses.append("(q.difficulty = ? AND COALESCE(q.difficulty_set, 1) = 1)")
            params.append(d_int)
    if status:
        clauses.append("q.status = ?")
        params.append(status)
    if source_id:
        clauses.append("q.source_id = ?")
        params.append(source_id)
    if has_answer == "yes":
        clauses.append(
            "EXISTS (SELECT 1 FROM question_answers qa "
            "WHERE qa.question_id = q.question_id AND ("
            "TRIM(COALESCE(qa.answer_text, '')) <> '' OR "
            "EXISTS (SELECT 1 FROM answer_assets aa WHERE aa.answer_id = qa.answer_id)))"
        )
    elif has_answer == "no":
        clauses.append(
            "NOT EXISTS (SELECT 1 FROM question_answers qa "
            "WHERE qa.question_id = q.question_id AND ("
            "TRIM(COALESCE(qa.answer_text, '')) <> '' OR "
            "EXISTS (SELECT 1 FROM answer_assets aa WHERE aa.answer_id = qa.answer_id)))"
        )
    if keyword and keyword.strip():
        title_expr = (
            "COALESCE(src.name, '') || "
            "CASE WHEN q.source_question_no IS NOT NULL THEN '第' || q.source_question_no || '题' ELSE '' END"
        )
        spaced_title_expr = (
            "'《' || COALESCE(src.name, '') || '》 · 第 ' || COALESCE(q.source_question_no, '') || ' 题'"
        )
        short_title_expr = (
            "COALESCE(src.short_name, '') || "
            "CASE WHEN q.source_question_no IS NOT NULL THEN '第' || q.source_question_no || '题' ELSE '' END"
        )
        for token in keyword.strip().split():
            kw = f"%{token}%"
            clauses.append(
                f"(q.question_text LIKE ? OR q.notes LIKE ? OR q.question_id LIKE ? "
                f"OR {title_expr} LIKE ? OR {spaced_title_expr} LIKE ? OR {short_title_expr} LIKE ?)"
            )
            params.extend([kw, kw, kw, kw, kw, kw])
    tag_ids = [t for t in (tag_ids or []) if t]
    if tag_ids:
        marks = ", ".join("?" * len(tag_ids))
        if tag_mode == "all":
            clauses.append(
                "q.question_id IN (SELECT question_id FROM question_tags "
                f"WHERE tag_id IN ({marks}) GROUP BY question_id "
                "HAVING COUNT(DISTINCT tag_id) = ?)"
            )
            params.extend([*tag_ids, len(set(tag_ids))])
        else:
            clauses.append(
                "q.question_id IN (SELECT question_id FROM question_tags "
                f"WHERE tag_id IN ({marks}))"
            )
            params.extend(tag_ids)
    return " WHERE " + " AND ".join(clauses), params


def list_questions(
    subject_id: str = "",
    grade_id: str = "",
    question_type: str = "",
    difficulty: int | None = None,
    status: str = "",
    keyword: str = "",
    source_id: str = "",
    has_answer: str = "",
    tag_ids: list[str] | None = None,
    tag_mode: str = "any",
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    where, params = _build_filter_where(
        subject_id=subject_id,
        grade_id=grade_id,
        question_type=question_type,
        difficulty=difficulty,
        status=status,
        keyword=keyword,
        source_id=source_id,
        has_answer=has_answer,
        tag_ids=tag_ids,
        tag_mode=tag_mode,
    )
    if source_id:
        order_sql = "ORDER BY COALESCE(q.source_question_no, 999999) ASC, q.question_id ASC"
    else:
        order_sql = (
            "ORDER BY q.created_at DESC, COALESCE(q.source_question_no, 999999) ASC, q.question_id ASC"
        )
    params.extend([limit, offset])
    return rows_to_dicts(
        query_all(
            "SELECT q.*, s.name AS subject_name, g.name AS grade_name, "
            "t.name AS type_name, src.name AS source_name, "
            "COALESCE(src.short_name, '') AS source_short_name "
            "FROM questions q "
            "LEFT JOIN subjects s ON s.subject_id = q.subject_id "
            "LEFT JOIN grades g ON g.grade_id = q.grade_id "
            "LEFT JOIN question_types t ON t.type_code = q.question_type "
            "LEFT JOIN sources src ON src.source_id = q.source_id "
            f"{where} {order_sql} LIMIT ? OFFSET ?",
            params,
        )
    )


def count_questions(**filters: Any) -> int:
    clean = {
        k: v for k, v in filters.items()
        if k in {
            "subject_id", "grade_id", "question_type", "difficulty",
            "status", "keyword", "source_id", "has_answer", "tag_ids", "tag_mode",
        }
    }
    where, params = _build_filter_where(**clean)
    return int(
        query_value(
            "SELECT COUNT(*) FROM questions q "
            "LEFT JOIN sources src ON src.source_id = q.source_id "
            f"{where}",
            params,
            default=0,
        )
        or 0
    )


def update_question(question_id: str, **fields: Any) -> None:
    data = {k: v for k, v in fields.items() if k in QUESTION_FIELDS}
    if not data:
        return
    data["updated_at"] = now_text()
    assignments = ", ".join(f"{k} = ?" for k in data)
    with transaction() as conn:
        conn.execute(
            f"UPDATE questions SET {assignments} WHERE question_id = ?",
            (*data.values(), question_id),
        )


def batch_update_questions(question_ids: list[str], **fields: Any) -> int:
    ids = [str(qid) for qid in dict.fromkeys(question_ids or []) if qid]
    data = {k: v for k, v in fields.items() if k in QUESTION_FIELDS}
    if not ids or not data:
        return 0
    data["updated_at"] = now_text()
    assignments = ", ".join(f"{k} = ?" for k in data)
    marks = ", ".join("?" * len(ids))
    with transaction() as conn:
        cur = conn.execute(
            f"UPDATE questions SET {assignments} "
            f"WHERE question_id IN ({marks}) AND deleted_at IS NULL AND purged_at IS NULL",
            (*data.values(), *ids),
        )
        return int(cur.rowcount or 0)


def soft_delete_question(question_id: str) -> None:
    ts = now_text()
    with transaction() as conn:
        conn.execute(
            "UPDATE questions SET deleted_at = ?, updated_at = ? WHERE question_id = ?",
            (ts, ts, question_id),
        )


def batch_soft_delete(question_ids: list[str]) -> int:
    ids = [str(qid) for qid in dict.fromkeys(question_ids or []) if qid]
    if not ids:
        return 0
    ts = now_text()
    marks = ", ".join("?" * len(ids))
    with transaction() as conn:
        cur = conn.execute(
            f"UPDATE questions SET deleted_at = ?, updated_at = ? "
            f"WHERE question_id IN ({marks}) AND deleted_at IS NULL AND purged_at IS NULL",
            (ts, ts, *ids),
        )
        return int(cur.rowcount or 0)


# ------------------------------------------------------------------ 回收站
def list_deleted_questions() -> list[dict]:
    return rows_to_dicts(
        query_all(
            "SELECT q.question_id, q.question_type, q.difficulty, q.difficulty_set, "
            "q.source_question_no, q.question_text, q.source_id, q.deleted_at, "
            "t.name AS type_name, s.name AS source_name, "
            "(SELECT COUNT(*) FROM question_assets a WHERE a.question_id = q.question_id) "
            "AS asset_count "
            "FROM questions q "
            "LEFT JOIN question_types t ON t.type_code = q.question_type "
            "LEFT JOIN sources s ON s.source_id = q.source_id "
            "WHERE q.deleted_at IS NOT NULL AND q.purged_at IS NULL "
            "ORDER BY q.deleted_at DESC, q.question_id DESC"
        )
    )


def restore_question(question_id: str) -> None:
    with transaction() as conn:
        conn.execute(
            "UPDATE questions SET deleted_at = NULL, updated_at = ? WHERE question_id = ?",
            (now_text(), question_id),
        )


def asset_paths_for_questions(question_ids: list[str]) -> list[str]:
    if not question_ids:
        return []
    marks = ", ".join("?" * len(question_ids))
    rows = query_all(
        f"SELECT asset_path FROM question_assets WHERE question_id IN ({marks}) "
        f"UNION SELECT a.asset_path FROM answer_assets a "
        f"JOIN question_answers qa ON qa.answer_id = a.answer_id "
        f"WHERE qa.question_id IN ({marks}) "
        f"UNION SELECT st.asset_path FROM solution_steps st "
        f"JOIN question_solutions s ON s.solution_id = st.solution_id "
        f"WHERE s.question_id IN ({marks}) AND st.asset_path IS NOT NULL "
        f"AND st.asset_path <> ''",
        (*question_ids, *question_ids, *question_ids),
    )
    return [str(r["asset_path"]) for r in rows if r["asset_path"]]


def paper_asset_paths_in_use() -> set[str]:
    import json

    result: set[str] = set()
    rows = query_all("SELECT asset_snapshot, answer_snapshot FROM practice_paper_items")
    for row in rows:
        for raw in (row["asset_snapshot"], row["answer_snapshot"]):
            try:
                data = json.loads(raw) if isinstance(raw, str) and raw else {}
            except (TypeError, ValueError):
                continue
            if isinstance(data, list):
                items = data
            elif isinstance(data, dict):
                items = data.get("assets") or []
            else:
                items = []
            for item in items:
                if isinstance(item, dict) and item.get("asset_path"):
                    result.add(str(item["asset_path"]))
    return result


def purge_questions(question_ids: list[str]) -> None:
    if not question_ids:
        return
    marks = ", ".join("?" * len(question_ids))
    ts = now_text()
    with transaction() as conn:
        conn.execute(
            f"DELETE FROM question_assets WHERE question_id IN ({marks})", question_ids
        )
        conn.execute(
            f"DELETE FROM question_answers WHERE question_id IN ({marks})", question_ids
        )
        conn.execute(
            f"DELETE FROM question_solutions WHERE question_id IN ({marks})", question_ids
        )
        conn.execute(
            f"DELETE FROM question_knowledge_points WHERE question_id IN ({marks})",
            question_ids,
        )
        conn.execute(
            f"DELETE FROM question_tags WHERE question_id IN ({marks})", question_ids
        )
        conn.execute(
            f"UPDATE questions SET question_text = '', notes = '', purged_at = ?, "
            f"updated_at = ? WHERE question_id IN ({marks})",
            (ts, ts, *question_ids),
        )


def expired_deleted_ids(cutoff: str) -> list[str]:
    return [
        str(r["question_id"])
        for r in query_all(
            "SELECT question_id FROM questions "
            "WHERE deleted_at IS NOT NULL AND purged_at IS NULL "
            "AND deleted_at < ? ORDER BY deleted_at",
            (cutoff,),
        )
    ]


# ------------------------------------------------------------------ 图片区域
def add_asset(
    *,
    question_id: str,
    asset_path: str,
    asset_type: str = "crop",
    source_page_id: str | None = None,
    rect: tuple[float, float, float, float] | None = None,
    page_width_pt: float | None = None,
    page_height_pt: float | None = None,
    rotation: int = 0,
    render_dpi: int = 300,
    sort_order: int | None = None,
    notes: str = "",
    dhash: str | None = None,
) -> str:
    with transaction() as conn:
        asset_id = next_id(conn, SEQ_ASSET)
        if sort_order is None:
            row = conn.execute(
                "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM question_assets WHERE question_id = ?",
                (question_id,),
            ).fetchone()
            sort_order = int(row[0]) if row else 0
        x0, y0, x1, y1 = rect if rect else (None, None, None, None)
        conn.execute(
            "INSERT INTO question_assets(asset_id, question_id, source_page_id, asset_path, "
            "asset_type, x0, y0, x1, y1, page_width_pt, page_height_pt, rotation, render_dpi, "
            "sort_order, notes, created_at, dhash) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                asset_id, question_id, source_page_id, asset_path, asset_type,
                x0, y0, x1, y1, page_width_pt, page_height_pt,
                int(rotation) % 360, int(render_dpi), int(sort_order), notes, now_text(),
                dhash,
            ),
        )
    return asset_id


def list_assets(question_id: str) -> list[dict]:
    return rows_to_dicts(
        query_all(
            "SELECT a.*, p.page_number, p.source_id, s.name AS source_name "
            "FROM question_assets a "
            "LEFT JOIN source_pages p ON p.page_id = a.source_page_id "
            "LEFT JOIN sources s ON s.source_id = p.source_id "
            "WHERE a.question_id = ? ORDER BY a.sort_order, a.asset_id",
            (question_id,),
        )
    )


def asset_map(question_ids: list[str]) -> dict[str, list[dict]]:
    if not question_ids:
        return {}
    marks = ",".join("?" for _ in question_ids)
    rows = rows_to_dicts(
        query_all(
            "SELECT a.*, p.page_number, p.source_id, s.name AS source_name "
            "FROM question_assets a "
            "LEFT JOIN source_pages p ON p.page_id = a.source_page_id "
            "LEFT JOIN sources s ON s.source_id = p.source_id "
            f"WHERE a.question_id IN ({marks}) ORDER BY a.question_id, a.sort_order, a.asset_id",
            question_ids,
        )
    )
    result: dict[str, list[dict]] = {qid: [] for qid in question_ids}
    for row in rows:
        result.setdefault(str(row["question_id"]), []).append(row)
    return result


def get_asset(asset_id: str) -> dict | None:
    return row_to_dict(
        query_one("SELECT * FROM question_assets WHERE asset_id = ?", (asset_id,))
    )


def update_asset(asset_id: str, **fields: Any) -> None:
    allowed = {"asset_path", "render_dpi", "notes", "dhash"}
    data = {k: v for k, v in fields.items() if k in allowed}
    if not data:
        return
    assignments = ", ".join(f"{k} = ?" for k in data)
    with transaction() as conn:
        conn.execute(
            f"UPDATE question_assets SET {assignments} WHERE asset_id = ?",
            (*data.values(), asset_id),
        )


def update_asset_rect(
    asset_id: str, rect: tuple[float, float, float, float], asset_path: str | None = None
) -> None:
    x0, y0, x1, y1 = rect
    with transaction() as conn:
        if asset_path:
            conn.execute(
                "UPDATE question_assets SET x0=?, y0=?, x1=?, y1=?, asset_path=? WHERE asset_id=?",
                (x0, y0, x1, y1, asset_path, asset_id),
            )
        else:
            conn.execute(
                "UPDATE question_assets SET x0=?, y0=?, x1=?, y1=? WHERE asset_id=?",
                (x0, y0, x1, y1, asset_id),
            )


def delete_asset(asset_id: str) -> None:
    with transaction() as conn:
        conn.execute("DELETE FROM question_assets WHERE asset_id = ?", (asset_id,))


def reorder_assets(question_id: str, asset_ids: list[str]) -> None:
    with transaction() as conn:
        for index, asset_id in enumerate(asset_ids):
            conn.execute(
                "UPDATE question_assets SET sort_order = ? WHERE asset_id = ? AND question_id = ?",
                (index, asset_id, question_id),
            )


def count_assets(question_id: str) -> int:
    return int(
        query_value(
            "SELECT COUNT(*) FROM question_assets WHERE question_id = ?",
            (question_id,),
            default=0,
        )
        or 0
    )


def questions_on_page(page_id: str) -> list[dict]:
    return rows_to_dicts(
        query_all(
            "SELECT DISTINCT q.question_id, q.question_text, a.asset_type "
            "FROM question_assets a JOIN questions q ON q.question_id = a.question_id "
            "WHERE a.source_page_id = ? AND q.deleted_at IS NULL AND q.purged_at IS NULL",
            (page_id,),
        )
    )


def list_source_questions_ordered(source_id: str) -> list[dict]:
    """按试卷顺序列出某份资料下的题目：优先原卷题号，其次页码与纵向位置。"""
    return rows_to_dicts(
        query_all(
            "SELECT q.question_id, q.source_question_no, q.question_text, q.question_type, "
            "q.difficulty, q.difficulty_set, "
            "MIN(p.page_number) AS page_number, MIN(a.y0) AS y0, MIN(a.x0) AS x0 "
            "FROM questions q "
            "LEFT JOIN question_assets a ON a.question_id = q.question_id "
            "LEFT JOIN source_pages p ON p.page_id = a.source_page_id "
            "WHERE q.source_id = ? AND q.deleted_at IS NULL AND q.purged_at IS NULL "
            "GROUP BY q.question_id "
            "ORDER BY COALESCE(q.source_question_no, 999999), "
            "COALESCE(MIN(p.page_number), 999999), "
            "COALESCE(MIN(a.y0), 0), COALESCE(MIN(a.x0), 0), q.question_id",
            (source_id,),
        )
    )
