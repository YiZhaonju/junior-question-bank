"""极简数据库迁移器。

规则：
1. 迁移文件在 app/database/migrations/，命名 00N_xxx.sql（当前已到 006，下一个是 007）
2. 已执行的迁移文件不得修改（校验和变化只告警，不阻断）
3. 新增表 / 字段只能通过新增迁移文件，绝不改写历史脚本
4. 每条语句在同一个事务内执行，失败整体回滚，不留半成品结构
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from app.database.connection import get_connection
from app.utils.logging_setup import get_logger

logger = get_logger("db.migrate")

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"

_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version    INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    checksum   TEXT NOT NULL,
    applied_at TEXT NOT NULL
)
"""


def split_statements(sql: str) -> list[str]:
    """按分号拆分 SQL，跳过 -- 行注释和单引号字符串内的分号。"""
    statements: list[str] = []
    buf: list[str] = []
    i, n = 0, len(sql)
    in_string = False
    while i < n:
        ch = sql[i]
        if in_string:
            buf.append(ch)
            if ch == "'":
                if i + 1 < n and sql[i + 1] == "'":
                    buf.append(sql[i + 1])
                    i += 2
                    continue
                in_string = False
            i += 1
            continue
        if ch == "'":
            in_string = True
            buf.append(ch)
            i += 1
            continue
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            while i < n and sql[i] != "\n":
                i += 1
            continue
        if ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                statements.append(stmt)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def _checksum(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def list_migration_files() -> list[tuple[int, Path]]:
    files: list[tuple[int, Path]] = []
    if not MIGRATIONS_DIR.exists():
        return files
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        prefix = path.name.split("_", 1)[0]
        if not prefix.isdigit():
            logger.warning("忽略命名不规范的迁移文件：%s", path.name)
            continue
        files.append((int(prefix), path))
    files.sort(key=lambda item: item[0])
    return files


def applied_versions() -> dict[int, str]:
    conn = get_connection()
    conn.execute(_CREATE_TABLE)
    rows = conn.execute("SELECT version, checksum FROM schema_migrations").fetchall()
    return {int(r["version"]): str(r["checksum"]) for r in rows}


def current_version() -> int:
    versions = applied_versions()
    return max(versions) if versions else 0


def apply_pending() -> list[str]:
    from app.utils.ids import now_text

    conn = get_connection()
    conn.execute(_CREATE_TABLE)
    done = applied_versions()
    executed: list[str] = []

    for version, path in list_migration_files():
        sql = path.read_text(encoding="utf-8")
        digest = _checksum(sql)
        if version in done:
            if done[version] != digest:
                logger.warning(
                    "迁移 %s 已被修改（校验和不一致）。已执行的迁移不应再改，请新增迁移文件。",
                    path.name,
                )
            continue

        statements = split_statements(sql)
        logger.info("应用迁移 %s（%d 条语句）", path.name, len(statements))
        conn.execute("BEGIN IMMEDIATE")
        try:
            for stmt in statements:
                conn.execute(stmt)
            conn.execute(
                "INSERT INTO schema_migrations(version, name, checksum, applied_at) "
                "VALUES (?, ?, ?, ?)",
                (version, path.name, digest, now_text()),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            logger.exception("迁移失败：%s", path.name)
            raise
        executed.append(path.name)

    if executed:
        logger.info("迁移完成：%s", ", ".join(executed))
    return executed


def migration_status() -> dict:
    files = list_migration_files()
    done = applied_versions()
    return {
        "current_version": max(done) if done else 0,
        "total_files": len(files),
        "applied": len(done),
        "pending": [p.name for v, p in files if v not in done],
    }
