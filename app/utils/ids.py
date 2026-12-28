"""发号器与时间工具。

编号由 sequences 表在事务内自增，只增不减，永不重复、永不复用。
修改题目内容、归档、删除都不会改变已有编号。
"""
from __future__ import annotations

import sqlite3
from datetime import datetime

SEQ_SOURCE = ("source", "S", 4)
SEQ_PAGE = ("page", "PG", 6)
SEQ_QUESTION = ("question", "Q", 5)
SEQ_ASSET = ("asset", "A", 6)
SEQ_KNOWLEDGE = ("knowledge", "K", 5)
SEQ_CHAPTER = ("chapter", "C", 4)
SEQ_ANSWER = ("answer", "AN", 6)
SEQ_ANSWER_VERSION = ("answer_version", "AV", 6)
SEQ_ANSWER_ASSET = ("answer_asset", "AA", 6)
SEQ_SOLUTION = ("solution", "SL", 6)
SEQ_STEP = ("step", "ST", 6)
SEQ_PAPER = ("paper", "P", 4)
SEQ_PAPER_ITEM = ("paper_item", "PI", 6)
SEQ_TASK = ("task", "T", 6)
SEQ_BACKUP = ("backup", "BK", 8)
SEQ_TAG = ("tag", "TAG", 5)
# 待审核区批次（迁移 008，规则2）；发号器按名字动态建行，不需要改表结构。
SEQ_REVIEW_BATCH = ("review_batch", "RB", 6)
# AI 拆解导入待审核批次（迁移 010，规则2）
SEQ_AI_BATCH = ("ai_batch", "AB", 5)
# 学生极简档案、做题历史记录与历次诊断结论档案（迁移 011 / 013）
SEQ_STUDENT = ("student", "STU", 4)
SEQ_STU_HISTORY = ("student_history", "SH", 6)
SEQ_STU_NOTE = ("student_note", "SDN", 5)


def next_id(conn: sqlite3.Connection, spec: tuple[str, str, int]) -> str:
    name, prefix, width = spec
    conn.execute(
        "INSERT INTO sequences(name, value) VALUES (?, 0) ON CONFLICT(name) DO NOTHING",
        (name,),
    )
    conn.execute("UPDATE sequences SET value = value + 1 WHERE name = ?", (name,))
    row = conn.execute("SELECT value FROM sequences WHERE name = ?", (name,)).fetchone()
    value = int(row[0]) if row else 1
    return f"{prefix}{value:0{width}d}"


def peek_id(conn: sqlite3.Connection, spec: tuple[str, str, int]) -> str:
    """预览下一个编号，不占号，仅用于界面提示。"""
    name, prefix, width = spec
    row = conn.execute("SELECT value FROM sequences WHERE name = ?", (name,)).fetchone()
    value = (int(row[0]) if row else 0) + 1
    return f"{prefix}{value:0{width}d}"


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_text() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def file_stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")
