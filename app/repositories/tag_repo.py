"""自定义标签与「题目—标签」多对多关联表读写。

分层约定：这里只写 SQL，不做任何业务判断（重名、上限、颜色合法性都在
tag_service）。标签编号走 sequences，和题目 / 试卷一样只增不减。
"""
from __future__ import annotations

from typing import Any

from app.database.connection import query_all, query_one, query_value, transaction
from app.repositories.base import row_to_dict, rows_to_dicts
from app.utils.ids import SEQ_TAG, next_id, now_text

TAG_FIELDS = {"name", "color"}


# ------------------------------------------------------------------ 标签字典
def list_tags() -> list[dict]:
    """全部标签，带「在用题目数」。回收站与墓碑题不算在内。"""
    return rows_to_dicts(
        query_all(
            "SELECT t.*, "
            "(SELECT COUNT(*) FROM question_tags qt "
            " JOIN questions q ON q.question_id = qt.question_id "
            " WHERE qt.tag_id = t.tag_id "
            "   AND q.deleted_at IS NULL AND q.purged_at IS NULL) AS question_count "
            "FROM tags t ORDER BY t.created_at, t.tag_id"
        )
    )


def get_tag(tag_id: str) -> dict | None:
    return row_to_dict(query_one("SELECT * FROM tags WHERE tag_id = ?", (tag_id,)))


def get_tag_by_name(name: str) -> dict | None:
    # tags.name 带 COLLATE NOCASE，所以 '期中' 与 '期中'、大小写变体都会命中。
    return row_to_dict(query_one("SELECT * FROM tags WHERE name = ?", (name,)))


def create_tag(name: str, color: str) -> str:
    with transaction() as conn:
        tag_id = next_id(conn, SEQ_TAG)
        ts = now_text()
        conn.execute(
            "INSERT INTO tags(tag_id, name, color, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (tag_id, name, color, ts, ts),
        )
    return tag_id


def update_tag(tag_id: str, **fields: Any) -> None:
    data = {k: v for k, v in fields.items() if k in TAG_FIELDS}
    if not data:
        return
    data["updated_at"] = now_text()
    assignments = ", ".join(f"{k} = ?" for k in data)
    with transaction() as conn:
        conn.execute(
            f"UPDATE tags SET {assignments} WHERE tag_id = ?",
            (*data.values(), tag_id),
        )


def delete_tag(tag_id: str) -> None:
    """删标签；question_tags 上的 ON DELETE CASCADE 会自动解绑所有题目。"""
    with transaction() as conn:
        conn.execute("DELETE FROM tags WHERE tag_id = ?", (tag_id,))


def count_questions_for_tag(tag_id: str) -> int:
    return int(
        query_value(
            "SELECT COUNT(*) FROM question_tags WHERE tag_id = ?",
            (tag_id,),
            default=0,
        )
        or 0
    )


# ------------------------------------------------------------------ 关联查询
def tags_for_question(question_id: str) -> list[dict]:
    return rows_to_dicts(
        query_all(
            "SELECT t.* FROM tags t "
            "JOIN question_tags qt ON qt.tag_id = t.tag_id "
            "WHERE qt.question_id = ? ORDER BY t.created_at, t.tag_id",
            (question_id,),
        )
    )


def tags_for_questions(question_ids: list[str]) -> dict[str, list[dict]]:
    """批量取标签，供列表页一次查完，避免逐题查库（N+1）。"""
    result: dict[str, list[dict]] = {qid: [] for qid in question_ids}
    if not question_ids:
        return result
    marks = ", ".join("?" * len(question_ids))
    rows = rows_to_dicts(
        query_all(
            "SELECT qt.question_id, t.* FROM question_tags qt "
            "JOIN tags t ON t.tag_id = qt.tag_id "
            f"WHERE qt.question_id IN ({marks}) "
            "ORDER BY qt.question_id, t.created_at, t.tag_id",
            question_ids,
        )
    )
    for row in rows:
        qid = str(row.pop("question_id"))
        result.setdefault(qid, []).append(row)
    return result


def tag_ids_for_question(question_id: str) -> list[str]:
    return [str(r["tag_id"]) for r in tags_for_question(question_id)]


# ------------------------------------------------------------------ 关联写入
def replace_question_tags(question_id: str, tag_ids: list[str]) -> None:
    """整题覆盖式设置标签（单题编辑用）。调用方保证 tag_ids 已去重、已校验。"""
    with transaction() as conn:
        conn.execute("DELETE FROM question_tags WHERE question_id = ?", (question_id,))
        ts = now_text()
        for tag_id in tag_ids:
            conn.execute(
                "INSERT OR IGNORE INTO question_tags(question_id, tag_id, created_at) "
                "VALUES (?, ?, ?)",
                (question_id, tag_id, ts),
            )


def add_question_tags(question_ids: list[str], tag_ids: list[str]) -> int:
    """批量追加标签，返回真正新增的关联数（已有组合不重复计数）。"""
    if not question_ids or not tag_ids:
        return 0
    added = 0
    with transaction() as conn:
        ts = now_text()
        for question_id in question_ids:
            for tag_id in tag_ids:
                cur = conn.execute(
                    "INSERT OR IGNORE INTO question_tags(question_id, tag_id, created_at) "
                    "VALUES (?, ?, ?)",
                    (question_id, tag_id, ts),
                )
                added += max(0, cur.rowcount)
    return added


def remove_question_tags(question_ids: list[str], tag_ids: list[str]) -> int:
    """批量移除标签，返回被解绑的关联数；没挂过的组合不影响。"""
    if not question_ids or not tag_ids:
        return 0
    removed = 0
    q_marks = ", ".join("?" * len(question_ids))
    t_marks = ", ".join("?" * len(tag_ids))
    with transaction() as conn:
        cur = conn.execute(
            f"DELETE FROM question_tags WHERE question_id IN ({q_marks}) "
            f"AND tag_id IN ({t_marks})",
            (*question_ids, *tag_ids),
        )
        removed = max(0, cur.rowcount)
    return removed
