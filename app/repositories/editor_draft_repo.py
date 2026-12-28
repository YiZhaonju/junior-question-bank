"""整卷编辑草稿的读写（迁移 007，规格 V1.1 §11）。

只做 SQL，不做 JSON 解析 / 结构校验 / 防抖——那些在 `draft_service`。
一份 source_id 一行，UPSERT 覆盖；资料删除时由外键级联清理。
"""
from __future__ import annotations

from app.database.connection import query_one, transaction
from app.repositories.base import row_to_dict
from app.utils.ids import now_text


def get(source_id: str) -> dict | None:
    row = query_one(
        "SELECT * FROM editor_drafts WHERE source_id = ?", (source_id,)
    )
    return row_to_dict(row)


def upsert(source_id: str, plan_json: str, schema_ver: int = 1) -> None:
    with transaction() as conn:
        conn.execute(
            "INSERT INTO editor_drafts"
            "(source_id, plan_json, schema_ver, revision, updated_at) "
            "VALUES (?, ?, ?, 1, ?) "
            "ON CONFLICT(source_id) DO UPDATE SET "
            "plan_json = excluded.plan_json, "
            "schema_ver = excluded.schema_ver, "
            "revision = editor_drafts.revision + 1, "
            "updated_at = excluded.updated_at",
            (source_id, plan_json, int(schema_ver), now_text()),
        )


def delete(source_id: str) -> None:
    with transaction() as conn:
        conn.execute("DELETE FROM editor_drafts WHERE source_id = ?", (source_id,))


def count() -> int:
    row = query_one("SELECT COUNT(*) AS n FROM editor_drafts")
    return int(row["n"]) if row else 0
