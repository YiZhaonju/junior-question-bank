"""SQLite 连接管理。

- 每线程一个连接（Streamlit 每次交互可能换线程）
- 关闭 Python 隐式事务，改由 transaction() 显式控制，避免"以为提交了"
- WAL + 外键 + busy_timeout，兼顾并发读与完整性
"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from typing import Any, Iterable, Iterator, Sequence

from app.config.paths import DB_PATH, ensure_dirs

_local = threading.local()
_write_lock = threading.RLock()

# 所有已打开连接的登记表。
# 恢复数据时要替换数据库文件，必须确保没有任何线程还持有旧连接，
# 否则旧连接的 WAL 会在替换后回写，把刚恢复的数据覆盖掉。
_connections: set[sqlite3.Connection] = set()
_conn_lock = threading.Lock()


def _new_connection() -> sqlite3.Connection:
    ensure_dirs()
    conn = sqlite3.connect(
        str(DB_PATH), timeout=30.0, isolation_level=None, check_same_thread=False
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=10000")
    conn.execute("PRAGMA synchronous=NORMAL")
    with _conn_lock:
        _connections.add(conn)
    return conn


def get_connection() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = _new_connection()
        _local.conn = conn
    return conn


def _forget(conn: sqlite3.Connection) -> None:
    with _conn_lock:
        _connections.discard(conn)


def close_connection() -> None:
    conn = getattr(_local, "conn", None)
    if conn is not None:
        try:
            conn.close()
        finally:
            _local.conn = None
            _forget(conn)


def close_all_connections() -> int:
    """关闭所有线程的连接。恢复数据库前必须调用。

    返回实际关闭的连接数，便于日志确认。
    """
    with _conn_lock:
        conns = list(_connections)
        _connections.clear()
    closed = 0
    for conn in conns:
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except Exception:
            pass
        try:
            conn.close()
            closed += 1
        except Exception:
            pass
    if getattr(_local, "conn", None) is not None:
        _local.conn = None
    return closed


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    """显式写事务；嵌套时复用外层，不重复 BEGIN。"""
    conn = get_connection()
    if conn.in_transaction:
        yield conn
        return
    with _write_lock:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except Exception:
            conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")


def query_all(sql: str, params: Sequence[Any] | dict = ()) -> list[sqlite3.Row]:
    return list(get_connection().execute(sql, params).fetchall())


def query_one(sql: str, params: Sequence[Any] | dict = ()) -> sqlite3.Row | None:
    return get_connection().execute(sql, params).fetchone()


def query_value(sql: str, params: Sequence[Any] | dict = (), default: Any = None) -> Any:
    row = query_one(sql, params)
    return default if row is None else row[0]


def execute(sql: str, params: Sequence[Any] | dict = ()) -> sqlite3.Cursor:
    with transaction() as conn:
        return conn.execute(sql, params)


def execute_many(sql: str, seq: Iterable[Sequence[Any]]) -> None:
    with transaction() as conn:
        conn.executemany(sql, list(seq))


def table_exists(name: str) -> bool:
    return (
        query_one("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,))
        is not None
    )


def integrity_check() -> tuple[bool, str]:
    try:
        rows = query_all("PRAGMA integrity_check")
        messages = [str(r[0]) for r in rows]
        ok = len(messages) == 1 and messages[0].lower() == "ok"
        return ok, "; ".join(messages)
    except sqlite3.Error as exc:
        return False, str(exc)


def foreign_key_check() -> list[str]:
    rows = query_all("PRAGMA foreign_key_check")
    return [f"{r[0]} 外键异常（rowid={r[1]}）" for r in rows]
