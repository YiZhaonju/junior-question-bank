"""AI 拆解导入待审核批次表（ai_import_batches）读写仓储。"""
from __future__ import annotations

import json
from typing import Any

from app.database.connection import query_all, query_one, transaction
from app.repositories.base import row_to_dict, rows_to_dicts
from app.utils.ids import SEQ_AI_BATCH, next_id, now_text


def _hydrate_row(row: dict | None) -> dict | None:
    if not row:
        return None
    try:
        row["paper_tags"] = json.loads(row.get("paper_tags_json") or "[]")
        if not isinstance(row["paper_tags"], list):
            row["paper_tags"] = []
    except (TypeError, ValueError):
        row["paper_tags"] = []
    try:
        row["items"] = json.loads(row.get("items_json") or "[]")
        if not isinstance(row["items"], list):
            row["items"] = []
    except (TypeError, ValueError):
        row["items"] = []
    try:
        row["exams"] = json.loads(row.get("exams_json") or "[]")
        if not isinstance(row["exams"], list):
            row["exams"] = []
    except (TypeError, ValueError):
        row["exams"] = []
    return row


def create_batch(
    *,
    batch_mode: str = "new_exam",
    source_name: str = "",
    target_source_id: str | None = None,
    orig_file_path: str | None = None,
    orig_file_type: str = "",
    subject_id: str = "unset",
    paper_tags: list[str] | None = None,
    items: list[dict] | None = None,
    exams: list[dict] | None = None,
) -> str:
    tags_json = json.dumps(paper_tags or [], ensure_ascii=False)
    items_json = json.dumps(items or [], ensure_ascii=False)
    exams_json = json.dumps(exams or [], ensure_ascii=False)
    with transaction() as conn:
        batch_id = next_id(conn, SEQ_AI_BATCH)
        ts = now_text()
        conn.execute(
            "INSERT INTO ai_import_batches("
            "batch_id, batch_mode, source_name, target_source_id, committed_source_id, "
            "orig_file_path, orig_file_type, subject_id, paper_tags_json, items_json, exams_json, "
            "status, created_at, updated_at"
            ") VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)",
            (
                batch_id,
                batch_mode,
                source_name,
                target_source_id,
                orig_file_path,
                orig_file_type or "",
                subject_id or "unset",
                tags_json,
                items_json,
                exams_json,
                ts,
                ts,
            ),
        )
    return batch_id


def get_batch(batch_id: str) -> dict | None:
    row = row_to_dict(
        query_one(
            "SELECT b.*, ts.name AS target_source_name, cs.name AS committed_source_name "
            "FROM ai_import_batches b "
            "LEFT JOIN sources ts ON ts.source_id = b.target_source_id "
            "LEFT JOIN sources cs ON cs.source_id = b.committed_source_id "
            "WHERE b.batch_id = ?",
            (batch_id,),
        )
    )
    return _hydrate_row(row)


def list_batches(
    *,
    include_committed: bool = False,
    include_archived: bool = False,
    limit: int = 100,
) -> list[dict]:
    clauses: list[str] = []
    if not include_archived:
        clauses.append("b.status <> 'archived'")
    if not include_committed:
        clauses.append("b.status <> 'committed'")
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = rows_to_dicts(
        query_all(
            "SELECT b.*, ts.name AS target_source_name, cs.name AS committed_source_name "
            "FROM ai_import_batches b "
            "LEFT JOIN sources ts ON ts.source_id = b.target_source_id "
            "LEFT JOIN sources cs ON cs.source_id = b.committed_source_id"
            f"{where} ORDER BY b.updated_at DESC, b.batch_id DESC LIMIT ?",
            (limit,),
        )
    )
    return [_hydrate_row(r) for r in rows if r]


def update_batch(batch_id: str, **fields: Any) -> None:
    data: dict[str, Any] = {}
    if "paper_tags" in fields:
        data["paper_tags_json"] = json.dumps(fields.pop("paper_tags") or [], ensure_ascii=False)
    if "items" in fields:
        data["items_json"] = json.dumps(fields.pop("items") or [], ensure_ascii=False)
    if "exams" in fields:
        data["exams_json"] = json.dumps(fields.pop("exams") or [], ensure_ascii=False)
    allowed = {
        "source_name",
        "target_source_id",
        "committed_source_id",
        "orig_file_path",
        "orig_file_type",
        "subject_id",
        "paper_tags_json",
        "items_json",
        "exams_json",
        "status",
    }
    for k, v in fields.items():
        if k in allowed:
            data[k] = v
    if not data:
        return
    data["updated_at"] = now_text()
    assignments = ", ".join(f"{k} = ?" for k in data)
    with transaction() as conn:
        conn.execute(
            f"UPDATE ai_import_batches SET {assignments} WHERE batch_id = ?",
            (*data.values(), batch_id),
        )


def delete_batch(batch_id: str) -> None:
    with transaction() as conn:
        conn.execute("DELETE FROM ai_import_batches WHERE batch_id = ?", (batch_id,))
