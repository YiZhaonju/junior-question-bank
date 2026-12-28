"""答案表、答案版本表、答案图片表读写。

三条约定：
    1. 一道题最多一条 question_answers 记录（表上有 UNIQUE(question_id)）。
    2. answer_assets.source_page_id 指向**任意资料**的任意页，与题目所在页无关。
       这就是「答案在同卷」和「答案在另一份答案册」能共用一套代码的原因。
    3. 每次内容变化都往 answer_versions 写一条快照，历史试卷取快照即可，
       改题库里的答案不会影响过去生成的答案版 PDF（规格 10.6）。
"""
from __future__ import annotations

import json
from typing import Any

from app.database.connection import query_all, query_one, query_value, transaction
from app.repositories.base import row_to_dict, rows_to_dicts
from app.utils.ids import (
    SEQ_ANSWER,
    SEQ_ANSWER_ASSET,
    SEQ_ANSWER_VERSION,
    next_id,
    now_text,
)

REVIEW_STATUSES = ("none", "pending", "confirmed", "questionable")


# ------------------------------------------------------------------ 答案主记录
def ensure_answer(question_id: str) -> str:
    """拿到该题的 answer_id，没有就建一条空的。

    用 ON CONFLICT DO NOTHING 而不是「先查后插」：两个页面同时打开同一道题时
    不会因为竞态插出两条记录（表上还有 UNIQUE 兜底）。
    """
    with transaction() as conn:
        answer_id = next_id(conn, SEQ_ANSWER)
        ts = now_text()
        conn.execute(
            "INSERT INTO question_answers(answer_id, question_id, answer_text, "
            "source_description, review_status, current_version, created_at, updated_at) "
            "VALUES (?, ?, '', '', 'none', 0, ?, ?) "
            "ON CONFLICT(question_id) DO NOTHING",
            (answer_id, question_id, ts, ts),
        )
        row = conn.execute(
            "SELECT answer_id FROM question_answers WHERE question_id = ?", (question_id,)
        ).fetchone()
    if not row:  # pragma: no cover - 只有外键失败才会走到
        raise RuntimeError("答案记录创建失败")
    return str(row["answer_id"])


def get_answer_row(question_id: str) -> dict | None:
    return row_to_dict(
        query_one("SELECT * FROM question_answers WHERE question_id = ?", (question_id,))
    )


def get_answer(question_id: str) -> dict | None:
    """带图片和版本的完整答案。没有记录时返回 None。"""
    row = get_answer_row(question_id)
    if not row:
        return None
    row["assets"] = list_assets(row["answer_id"])
    row["versions"] = list_versions(row["answer_id"])
    return row


def save_answer(
    question_id: str,
    *,
    answer_text: str,
    source_description: str = "",
    review_status: str | None = None,
    change_note: str = "",
    raw_markdown: str | None = None,
) -> dict:
    """保存答案正文。内容有变化才写版本，避免反复点保存刷出一堆空版本。"""
    answer_id = ensure_answer(question_id)
    current = get_answer_row(question_id) or {}
    new_text = answer_text or ""
    new_source = source_description or ""
    new_raw_md = current.get("raw_markdown") or "" if raw_markdown is None else (raw_markdown or "")
    if review_status in REVIEW_STATUSES:
        new_status = review_status
    elif new_text.strip() or new_raw_md.strip():
        new_status = "confirmed"
    else:
        has_img = count_assets(answer_id) > 0
        new_status = "confirmed" if has_img else "none"

    changed = (
        (current.get("answer_text") or "") != new_text
        or (current.get("source_description") or "") != new_source
        or (current.get("review_status") or "none") != new_status
        or (current.get("raw_markdown") or "") != new_raw_md
    )
    if not changed:
        return current

    version = int(current.get("current_version") or 0) + 1
    snapshot = {
        "answer_text": new_text,
        "raw_markdown": new_raw_md,
        "source_description": new_source,
        "review_status": new_status,
    }
    ts = now_text()
    with transaction() as conn:
        conn.execute(
            "UPDATE question_answers SET answer_text = ?, raw_markdown = ?, source_description = ?, "
            "review_status = ?, current_version = ?, updated_at = ? WHERE answer_id = ?",
            (new_text, new_raw_md, new_source, new_status, version, ts, answer_id),
        )
        conn.execute(
            "INSERT INTO answer_versions(version_id, answer_id, version_number, "
            "answer_snapshot, review_status, source_description, change_note, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                next_id(conn, SEQ_ANSWER_VERSION),
                answer_id,
                version,
                json.dumps(snapshot, ensure_ascii=False),
                new_status,
                new_source,
                change_note or "",
                ts,
            ),
        )
    return get_answer_row(question_id) or {}


def set_review_status(question_id: str, status: str) -> dict | None:
    if status not in REVIEW_STATUSES:
        return None
    answer_id = ensure_answer(question_id)
    with transaction() as conn:
        conn.execute(
            "UPDATE question_answers SET review_status = ?, updated_at = ? WHERE answer_id = ?",
            (status, now_text(), answer_id),
        )
    return get_answer_row(question_id)


def list_versions(answer_id: str) -> list[dict]:
    return rows_to_dicts(
        query_all(
            "SELECT * FROM answer_versions WHERE answer_id = ? "
            "ORDER BY version_number DESC",
            (answer_id,),
        )
    )


# ------------------------------------------------------------------ 答案图片
def add_asset(
    *,
    answer_id: str,
    asset_path: str,
    source_page_id: str | None = None,
    rect: tuple[float, float, float, float] | None = None,
    page_width_pt: float | None = None,
    page_height_pt: float | None = None,
    rotation: int = 0,
    render_dpi: int = 300,
    sort_order: int | None = None,
) -> str:
    x0, y0, x1, y1 = rect if rect else (None, None, None, None)
    with transaction() as conn:
        asset_id = next_id(conn, SEQ_ANSWER_ASSET)
        if sort_order is None:
            row = conn.execute(
                "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM answer_assets WHERE answer_id = ?",
                (answer_id,),
            ).fetchone()
            sort_order = int(row[0]) if row else 0
        ts = now_text()
        conn.execute(
            "INSERT INTO answer_assets(asset_id, answer_id, asset_path, source_page_id, "
            "x0, y0, x1, y1, page_width_pt, page_height_pt, rotation, render_dpi, "
            "sort_order, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                asset_id,
                answer_id,
                asset_path,
                source_page_id,
                x0,
                y0,
                x1,
                y1,
                page_width_pt,
                page_height_pt,
                int(rotation) % 360,
                int(render_dpi),
                int(sort_order),
                ts,
            ),
        )
        # V2 取消答案二次确认关卡：挂上答案图片后直接置为 confirmed 生效可用。
        conn.execute(
            "UPDATE question_answers SET review_status = 'confirmed', updated_at = ? "
            "WHERE answer_id = ?",
            (ts, answer_id),
        )
    return asset_id


def list_assets(answer_id: str) -> list[dict]:
    return rows_to_dicts(
        query_all(
            "SELECT a.*, p.page_number, p.source_id, s.name AS source_name "
            "FROM answer_assets a "
            "LEFT JOIN source_pages p ON p.page_id = a.source_page_id "
            "LEFT JOIN sources s ON s.source_id = p.source_id "
            "WHERE a.answer_id = ? ORDER BY a.sort_order, a.asset_id",
            (answer_id,),
        )
    )


def get_asset(asset_id: str) -> dict | None:
    return row_to_dict(
        query_one("SELECT * FROM answer_assets WHERE asset_id = ?", (asset_id,))
    )


def count_assets(answer_id: str) -> int:
    return int(
        query_value(
            "SELECT COUNT(*) FROM answer_assets WHERE answer_id = ?",
            (answer_id,),
            default=0,
        )
        or 0
    )


def delete_asset(asset_id: str) -> None:
    with transaction() as conn:
        row = conn.execute(
            "SELECT answer_id FROM answer_assets WHERE asset_id = ?", (asset_id,)
        ).fetchone()
        conn.execute("DELETE FROM answer_assets WHERE asset_id = ?", (asset_id,))
        if row:
            aid = row["answer_id"]
            rem = conn.execute(
                "SELECT COUNT(*) FROM answer_assets WHERE answer_id = ?", (aid,)
            ).fetchone()[0]
            if int(rem or 0) == 0:
                conn.execute(
                    "UPDATE question_answers SET review_status = 'none', updated_at = ? "
                    "WHERE answer_id = ? AND TRIM(COALESCE(answer_text, '')) = ''",
                    (now_text(), aid),
                )


# ------------------------------------------------------------------ 答案状态汇总
def answer_state_map(question_ids: list[str]) -> dict[str, dict]:
    """批量取答案状态，避免待配队列里逐题查库。"""
    if not question_ids:
        return {}
    marks = ",".join("?" for _ in question_ids)
    rows = query_all(
        "SELECT ans.question_id, ans.answer_id, ans.answer_text, ans.review_status, "
        "(SELECT COUNT(*) FROM answer_assets aa WHERE aa.answer_id = ans.answer_id) AS asset_count "
        f"FROM question_answers ans WHERE ans.question_id IN ({marks})",
        question_ids,
    )
    result: dict[str, dict] = {}
    for row in rows:
        data = {k: row[k] for k in row.keys()}
        result[str(data["question_id"])] = data
    return result


def questions_missing_answer(question_ids: list[str]) -> list[str]:
    state = answer_state_map(question_ids)
    missing: list[str] = []
    for qid in question_ids:
        item = state.get(qid)
        if not item:
            missing.append(qid)
        elif not (item.get("answer_text") or "").strip() and not int(item.get("asset_count") or 0):
            missing.append(qid)
    return missing


def answer_rects_on_page(question_id: str, page_id: str) -> list[tuple]:
    """该题在指定页上登记的答案区域。

    整页题目重新出图时要按这些矩形再抹一次白，否则答案会回到题目图里。
    """
    rows = query_all(
        "SELECT a.x0, a.y0, a.x1, a.y1 FROM answer_assets a "
        "JOIN question_answers qa ON qa.answer_id = a.answer_id "
        "WHERE qa.question_id = ? AND a.source_page_id = ? "
        "AND a.x0 IS NOT NULL AND a.y0 IS NOT NULL",
        (question_id, page_id),
    )
    return [
        (float(r["x0"]), float(r["y0"]), float(r["x1"]), float(r["y1"])) for r in rows
    ]


def log_payload(question_id: str) -> dict[str, Any]:
    """审计日志用：只记规模，不把答案正文写进日志。"""
    row = get_answer_row(question_id) or {}
    return {
        "has_text": bool((row.get("answer_text") or "").strip()),
        "review_status": row.get("review_status") or "none",
        "version": int(row.get("current_version") or 0),
    }
