"""字典表、系统设置、审计日志、首页统计。

业务代码只通过本模块读取学科/年级/题型，不写死中文名称。
"""
from __future__ import annotations

import json
from typing import Any

from app.database.connection import query_all, query_one, query_value, transaction
from app.repositories.base import row_to_dict, rows_to_dicts
from app.utils.ids import now_text


# ------------------------------------------------------------------ 字典
def list_subjects(enabled_only: bool = True) -> list[dict]:
    sql = "SELECT * FROM subjects"
    if enabled_only:
        sql += " WHERE enabled = 1"
    sql += " ORDER BY sort_order, name"
    return rows_to_dicts(query_all(sql))


def list_grades(enabled_only: bool = True) -> list[dict]:
    sql = "SELECT * FROM grades"
    if enabled_only:
        sql += " WHERE enabled = 1"
    sql += " ORDER BY sort_order, level"
    return rows_to_dicts(query_all(sql))


def list_question_types(subject_id: str | None = None, enabled_only: bool = True) -> list[dict]:
    """通用题型 + 指定学科专属题型。"""
    clauses: list[str] = []
    params: list[Any] = []
    if enabled_only:
        clauses.append("enabled = 1")
    if subject_id:
        clauses.append("(subject_id IS NULL OR subject_id = ?)")
        params.append(subject_id)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return rows_to_dicts(
        query_all(f"SELECT * FROM question_types{where} ORDER BY sort_order, name", params)
    )


def question_type_map(subject_id: str | None = None) -> dict[str, str]:
    return {r["type_code"]: r["name"] for r in list_question_types(subject_id)}


def question_type_has_options(type_code: str) -> bool:
    row = query_one("SELECT has_options FROM question_types WHERE type_code = ?", (type_code,))
    return bool(row and row["has_options"])


def subject_map() -> dict[str, str]:
    return {r["subject_id"]: r["name"] for r in list_subjects(enabled_only=False)}


def grade_map() -> dict[str, str]:
    return {r["grade_id"]: r["name"] for r in list_grades(enabled_only=False)}


def add_subject(subject_id: str, name: str) -> None:
    with transaction() as conn:
        row = conn.execute("SELECT COALESCE(MAX(sort_order), 0) + 1 FROM subjects").fetchone()
        order = int(row[0]) if row else 1
        conn.execute(
            "INSERT INTO subjects(subject_id, name, sort_order, enabled, created_at) "
            "VALUES (?, ?, ?, 1, ?)",
            (subject_id, name, order, now_text()),
        )


def delete_subject(subject_id: str) -> int:
    """将使用该学科的题目回退为 unset 后删除学科字典项（unset 不可删）。"""
    if subject_id == "unset":
        return 0
    with transaction() as conn:
        conn.execute(
            "UPDATE questions SET subject_id = 'unset' WHERE subject_id = ?", (subject_id,)
        )
        conn.execute(
            "UPDATE practice_papers SET subject_id = NULL WHERE subject_id = ?", (subject_id,)
        )
        conn.execute(
            "UPDATE question_types SET subject_id = NULL WHERE subject_id = ?", (subject_id,)
        )
        cur = conn.execute("DELETE FROM subjects WHERE subject_id = ?", (subject_id,))
        return int(cur.rowcount or 0)


def add_question_type(type_code: str, name: str, has_options: bool = False) -> None:
    with transaction() as conn:
        row = conn.execute("SELECT COALESCE(MAX(sort_order), 0) + 1 FROM question_types").fetchone()
        order = int(row[0]) if row else 1
        conn.execute(
            "INSERT INTO question_types(type_code, name, subject_id, has_options, "
            "sort_order, enabled, created_at) VALUES (?, ?, NULL, ?, ?, 1, ?)",
            (type_code, name, 1 if has_options else 0, order, now_text()),
        )


def delete_question_type(type_code: str) -> int:
    """将使用该题型的题目回退为 unset 后删除题型字典项（unset 不可删）。"""
    if type_code == "unset":
        return 0
    with transaction() as conn:
        conn.execute(
            "UPDATE questions SET question_type = 'unset' WHERE question_type = ?", (type_code,)
        )
        cur = conn.execute("DELETE FROM question_types WHERE type_code = ?", (type_code,))
        return int(cur.rowcount or 0)


def dict_counts() -> dict:
    return {
        "subjects": query_value("SELECT COUNT(*) FROM subjects", default=0),
        "grades": query_value("SELECT COUNT(*) FROM grades", default=0),
        "question_types": query_value("SELECT COUNT(*) FROM question_types", default=0),
        "knowledge_points": query_value(
            "SELECT COUNT(*) FROM knowledge_points WHERE status = 'enabled'", default=0
        ),
        "chapters": query_value("SELECT COUNT(*) FROM chapters", default=0),
    }


# ------------------------------------------------------------------ 设置项
def get_setting(key: str, default: str = "") -> str:
    row = query_one("SELECT value FROM system_settings WHERE key = ?", (key,))
    return str(row["value"]) if row else default


def set_setting(key: str, value: str) -> None:
    with transaction() as conn:
        conn.execute(
            "INSERT INTO system_settings(key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (key, str(value), now_text()),
        )


def get_json_setting(key: str, default: Any = None) -> Any:
    raw = get_setting(key, "")
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


def set_json_setting(key: str, value: Any) -> None:
    set_setting(key, json.dumps(value, ensure_ascii=False))


# ------------------------------------------------------------------ 审计
def log_action(
    action: str,
    target_type: str = "",
    target_id: str = "",
    detail: Any = "",
    actor: str = "local",
) -> None:
    if not isinstance(detail, str):
        detail = json.dumps(detail, ensure_ascii=False, default=str)
    with transaction() as conn:
        conn.execute(
            "INSERT INTO audit_logs(action, target_type, target_id, detail, actor, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (action, target_type, target_id, detail[:4000], actor, now_text()),
        )


def recent_audit_logs(limit: int = 30) -> list[dict]:
    return rows_to_dicts(
        query_all("SELECT * FROM audit_logs ORDER BY log_id DESC LIMIT ?", (limit,))
    )


# ------------------------------------------------------------------ 首页统计
def dashboard_counts() -> dict:
    def scalar(sql: str, params: tuple = ()) -> int:
        return int(query_value(sql, params, default=0) or 0)

    return {
        "questions_total": scalar("SELECT COUNT(*) FROM questions WHERE deleted_at IS NULL"),
        "questions_normal": scalar(
            "SELECT COUNT(*) FROM questions WHERE status = 'normal' AND deleted_at IS NULL"
        ),
        "questions_pending": scalar(
            "SELECT COUNT(*) FROM questions WHERE status = 'pending' AND deleted_at IS NULL"
        ),
        "questions_archived": scalar(
            "SELECT COUNT(*) FROM questions WHERE status = 'archived' AND deleted_at IS NULL"
        ),
        "answers_confirmed": scalar(
            "SELECT COUNT(*) FROM question_answers WHERE review_status = 'confirmed'"
        ),
        "answers_pending": scalar(
            "SELECT COUNT(*) FROM question_answers WHERE review_status IN ('pending', 'questionable')"
        ),
        "sources_total": scalar("SELECT COUNT(*) FROM sources WHERE status <> 'archived'"),
        "pages_total": scalar("SELECT COUNT(*) FROM source_pages"),
        "papers_total": scalar("SELECT COUNT(*) FROM practice_papers WHERE status <> 'archived'"),
        "backup_last": get_setting("backup.last_success_at", ""),
        "backup_last_status": get_setting("backup.last_status", ""),
        "tasks_failed": scalar("SELECT COUNT(*) FROM import_tasks WHERE status = 'failed'"),
    }


def question_count_by_subject() -> list[dict]:
    return rows_to_dicts(
        query_all(
            "SELECT s.subject_id, s.name, COUNT(q.question_id) AS cnt FROM subjects s "
            "LEFT JOIN questions q ON q.subject_id = s.subject_id AND q.deleted_at IS NULL "
            "GROUP BY s.subject_id ORDER BY s.sort_order"
        )
    )


def question_count_by_grade() -> list[dict]:
    return rows_to_dicts(
        query_all(
            "SELECT g.grade_id, g.name, COUNT(q.question_id) AS cnt FROM grades g "
            "LEFT JOIN questions q ON q.grade_id = g.grade_id AND q.deleted_at IS NULL "
            "GROUP BY g.grade_id ORDER BY g.sort_order"
        )
    )


def question_count_by_difficulty() -> list[dict]:
    rows = query_all(
        "SELECT difficulty, COUNT(*) AS cnt FROM questions WHERE deleted_at IS NULL "
        "GROUP BY difficulty ORDER BY difficulty"
    )
    data = {int(r["difficulty"]): int(r["cnt"]) for r in rows}
    return [{"difficulty": d, "count": data.get(d, 0)} for d in range(1, 6)]


def recent_sources(limit: int = 8) -> list[dict]:
    return rows_to_dicts(
        query_all(
            "SELECT * FROM sources WHERE status <> 'archived' ORDER BY import_time DESC LIMIT ?",
            (limit,),
        )
    )


def recent_papers(limit: int = 8) -> list[dict]:
    return rows_to_dicts(
        query_all(
            "SELECT p.*, s.name AS subject_name FROM practice_papers p "
            "LEFT JOIN subjects s ON s.subject_id = p.subject_id "
            "WHERE p.status <> 'archived' ORDER BY p.created_at DESC LIMIT ?",
            (limit,),
        )
    )


def table_row_counts() -> dict:
    """系统设置页展示各表记录数，便于确认数据规模。"""
    tables = [
        "subjects", "grades", "question_types", "chapters", "knowledge_points",
        "sources", "source_pages", "questions", "question_assets",
        "question_knowledge_points", "question_answers", "answer_versions",
        "answer_assets", "question_solutions", "solution_steps",
        "practice_papers", "practice_paper_items", "import_tasks",
        "audit_logs", "backup_records",
    ]
    result = {}
    for t in tables:
        try:
            result[t] = int(query_value(f"SELECT COUNT(*) FROM {t}", default=0) or 0)
        except Exception:
            result[t] = -1
    return result


def next_preview(spec: tuple[str, str, int]) -> str:
    from app.utils.ids import peek_id

    from app.database.connection import get_connection

    return peek_id(get_connection(), spec)


def get_source(source_id: str) -> dict | None:
    return row_to_dict(query_one("SELECT * FROM sources WHERE source_id = ?", (source_id,)))
