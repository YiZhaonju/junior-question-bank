"""原始资料表读写。"""
from __future__ import annotations

from typing import Any

from app.database.connection import query_all, query_one, query_value, transaction
from app.repositories.base import row_to_dict, rows_to_dicts
from app.utils.ids import SEQ_SOURCE, next_id, now_text
from app.utils.source_label import summarize_source_name


def create_source(
    *,
    name: str,
    file_type: str,
    original_path: str | None,
    processed_path: str | None = None,
    file_hash: str | None = None,
    file_size: int | None = None,
    page_count: int = 0,
    text_content: str = "",
    notes: str = "",
    status: str = "imported",
    import_mode: str = "single_qa",
    answer_source_id: str | None = None,
    short_name: str = "",
) -> str:
    resolved_short = (short_name or "").strip() or summarize_source_name(name)
    with transaction() as conn:
        source_id = next_id(conn, SEQ_SOURCE)
        ts = now_text()
        conn.execute(
            "INSERT INTO sources(source_id, name, short_name, file_type, original_path, processed_path, "
            "file_hash, file_size, page_count, text_content, status, notes, "
            "import_mode, answer_source_id, import_time, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                source_id, name, resolved_short, file_type, original_path, processed_path,
                file_hash, file_size, page_count, text_content, status, notes,
                import_mode, answer_source_id, ts, ts,
            ),
        )
    return source_id


def get_source(source_id: str) -> dict | None:
    return row_to_dict(
        query_one(
            "SELECT s.*, ans.name AS answer_source_name, ans.page_count AS answer_page_count "
            "FROM sources s "
            "LEFT JOIN sources ans ON ans.source_id = s.answer_source_id "
            "WHERE s.source_id = ?",
            (source_id,),
        )
    )


def list_sources(
    file_type: str = "",
    keyword: str = "",
    include_archived: bool = False,
    include_companions: bool = False,
    limit: int = 200,
    offset: int = 0,
) -> list[dict]:
    clauses: list[str] = []
    params: list[Any] = []
    if not include_archived:
        clauses.append("s.status <> 'archived'")
    if not include_companions:
        clauses.append("COALESCE(s.import_mode, 'single_qa') <> 'answer_companion'")
    if file_type:
        clauses.append("s.file_type = ?")
        params.append(file_type)
    if keyword.strip():
        for tok in keyword.replace("，", " ").replace(",", " ").split():
            kw = f"%{tok}%"
            clauses.append("(s.name LIKE ? OR COALESCE(s.short_name, '') LIKE ?)")
            params.extend([kw, kw])
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.extend([limit, offset])
    return rows_to_dicts(
        query_all(
            "SELECT s.*, ans.name AS answer_source_name, ans.page_count AS answer_page_count, "
            "(SELECT COUNT(*) FROM questions q WHERE q.source_id = s.source_id "
            " AND q.deleted_at IS NULL AND q.purged_at IS NULL) AS question_count, "
            "(SELECT COUNT(*) FROM questions q WHERE q.source_id = s.source_id "
            " AND q.deleted_at IS NULL AND q.purged_at IS NULL "
            " AND EXISTS ("
            "   SELECT 1 FROM question_answers qa WHERE qa.question_id = q.question_id "
            "   AND (COALESCE(TRIM(qa.answer_text), '') <> '' "
            "        OR EXISTS (SELECT 1 FROM answer_assets aa WHERE aa.answer_id = qa.answer_id))"
            " )) AS answered_count, "
            "(SELECT q2.subject_id FROM questions q2 WHERE q2.source_id = s.source_id "
            " AND q2.deleted_at IS NULL AND q2.purged_at IS NULL "
            " AND COALESCE(q2.subject_id, 'unset') <> 'unset' "
            " GROUP BY q2.subject_id ORDER BY COUNT(*) DESC LIMIT 1) AS dominant_subject_id, "
            "(SELECT CASE WHEN COUNT(*) > 0 THEN 1 ELSE 0 END "
            " FROM editor_drafts ed WHERE ed.source_id = s.source_id) AS has_draft "
            "FROM sources s "
            "LEFT JOIN sources ans ON ans.source_id = s.answer_source_id"
            f"{where} ORDER BY s.import_time DESC, s.source_id DESC LIMIT ? OFFSET ?",
            params,
        )
    )


def count_sources(
    file_type: str = "",
    keyword: str = "",
    include_archived: bool = False,
    include_companions: bool = False,
) -> int:
    clauses: list[str] = []
    params: list[Any] = []
    if not include_archived:
        clauses.append("status <> 'archived'")
    if not include_companions:
        clauses.append("COALESCE(import_mode, 'single_qa') <> 'answer_companion'")
    if file_type:
        clauses.append("file_type = ?")
        params.append(file_type)
    if keyword.strip():
        for tok in keyword.replace("，", " ").replace(",", " ").split():
            kw = f"%{tok}%"
            clauses.append("(name LIKE ? OR COALESCE(short_name, '') LIKE ?)")
            params.extend([kw, kw])
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return int(query_value(f"SELECT COUNT(*) FROM sources{where}", params, default=0) or 0)


def find_by_hash(file_hash: str, include_companions: bool = False) -> list[dict]:
    if not file_hash:
        return []
    comp_sql = "" if include_companions else " AND COALESCE(import_mode, 'single_qa') <> 'answer_companion'"
    return rows_to_dicts(
        query_all(
            f"SELECT * FROM sources WHERE file_hash = ? AND status <> 'archived'{comp_sql} "
            "ORDER BY import_time DESC",
            (file_hash,),
        )
    )


def update_source(source_id: str, **fields: Any) -> None:
    allowed = {
        "name", "short_name", "processed_path", "file_hash", "file_size", "page_count",
        "text_content", "status", "error_message", "notes",
        "import_mode", "answer_source_id",
    }
    sets = {k: v for k, v in fields.items() if k in allowed}
    if not sets:
        return
    sets["updated_at"] = now_text()
    assignments = ", ".join(f"{k} = ?" for k in sets)
    with transaction() as conn:
        conn.execute(
            f"UPDATE sources SET {assignments} WHERE source_id = ?",
            (*sets.values(), source_id),
        )


def archive_source(source_id: str) -> None:
    update_source(source_id, status="archived")


def restore_source(source_id: str) -> None:
    update_source(source_id, status="imported")


def status_counts() -> dict[str, int]:
    rows = query_all("SELECT status, COUNT(*) AS cnt FROM sources GROUP BY status")
    return {str(r["status"]): int(r["cnt"]) for r in rows}


def set_processing(source_id: str) -> None:
    update_source(source_id, status="processing", error_message="")


def set_failed(source_id: str, message: str) -> None:
    update_source(source_id, status="failed", error_message=str(message)[:1000])
