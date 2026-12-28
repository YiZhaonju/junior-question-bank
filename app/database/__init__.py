"""数据库包：统一初始化入口。

界面只需调用 init_database()，即完成
建目录 → 迁移 → 初始数据 → 完整性检查（幂等，可重复调用）。
"""
from __future__ import annotations

from app.config.paths import ensure_dirs
from app.database.connection import (
    close_connection,
    foreign_key_check,
    get_connection,
    integrity_check,
)
from app.database.migrate import apply_pending, current_version, migration_status
from app.database.seed import seed_initial_data
from app.utils.logging_setup import get_logger, setup_logging

logger = get_logger("db")

_initialized = False


def init_database(force: bool = False) -> dict:
    global _initialized
    if _initialized and not force:
        return {"already": True, "schema_version": current_version()}

    setup_logging()
    ensure_dirs()
    executed = apply_pending()
    seed = seed_initial_data()
    ok, msg = integrity_check()
    if not ok:
        logger.error("数据库完整性检查未通过：%s", msg)
    fk = foreign_key_check()
    if fk:
        logger.warning("外键检查异常：%s", "；".join(fk[:5]))

    _initialized = True
    return {
        "already": False,
        "migrations": executed,
        "seed": seed,
        "schema_version": current_version(),
        "integrity_ok": ok,
        "integrity_message": msg,
        "foreign_key_issues": fk,
        "status": migration_status(),
    }


__all__ = [
    "init_database",
    "get_connection",
    "close_connection",
    "integrity_check",
    "foreign_key_check",
    "current_version",
    "migration_status",
]
