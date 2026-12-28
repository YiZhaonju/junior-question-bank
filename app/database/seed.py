"""初始数据（幂等，可重复调用）。

写入：学科（含「未设置」）、题型字典（含「未设置」）、基础年级字典。
V2 起不再预灌 165 条僵化知识点树，分类统一采用「基础项 + 自由标签」。
"""
from __future__ import annotations

from app.config.defaults import (
    DEFAULT_GRADES,
    DEFAULT_QUESTION_TYPES,
    DEFAULT_SUBJECTS,
)
from app.database.connection import get_connection, query_value
from app.utils.ids import now_text
from app.utils.logging_setup import get_logger

logger = get_logger("db.seed")


def _seed_dicts() -> None:
    conn = get_connection()
    ts = now_text()

    for subject_id, name, order in DEFAULT_SUBJECTS:
        conn.execute(
            "INSERT OR IGNORE INTO subjects(subject_id, name, sort_order, enabled, created_at) "
            "VALUES (?, ?, ?, 1, ?)",
            (subject_id, name, order, ts),
        )

    for grade_id, name, level, order in DEFAULT_GRADES:
        conn.execute(
            "INSERT OR IGNORE INTO grades(grade_id, name, level, sort_order, enabled, created_at) "
            "VALUES (?, ?, ?, ?, 1, ?)",
            (grade_id, name, level, order, ts),
        )

    for code, name, subject_id, has_options, order in DEFAULT_QUESTION_TYPES:
        conn.execute(
            "INSERT OR IGNORE INTO question_types(type_code, name, subject_id, has_options, "
            "sort_order, enabled, created_at) VALUES (?, ?, ?, ?, ?, 1, ?)",
            (code, name, subject_id, has_options, order, ts),
        )


def seed_initial_data() -> dict:
    conn = get_connection()
    conn.execute("BEGIN IMMEDIATE")
    try:
        _seed_dicts()
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        logger.exception("初始字典数据写入失败")
        raise

    return {
        "subjects": query_value("SELECT COUNT(*) FROM subjects", default=0),
        "grades": query_value("SELECT COUNT(*) FROM grades", default=0),
        "question_types": query_value("SELECT COUNT(*) FROM question_types", default=0),
    }
