"""仓储层公共工具。"""
from __future__ import annotations

import sqlite3
from typing import Any, Iterable


def row_to_dict(row: sqlite3.Row | None) -> dict | None:
    return None if row is None else {k: row[k] for k in row.keys()}


def rows_to_dicts(rows: Iterable[sqlite3.Row]) -> list[dict]:
    return [{k: r[k] for k in r.keys()} for r in rows]


def paginate(total: int, page: int, page_size: int) -> dict:
    page_size = max(1, int(page_size))
    total_pages = max(1, (total + page_size - 1) // page_size)
    page = min(max(1, int(page)), total_pages)
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": total_pages,
        "offset": (page - 1) * page_size,
    }


def placeholders(items: Iterable[Any]) -> str:
    return ",".join("?" for _ in items)
