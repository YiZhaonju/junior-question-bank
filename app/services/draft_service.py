"""框选校对草稿的持久化读写（迁移 007 editor_drafts，V2 schema_ver = 2）。

边界约定：
1. 草稿只存编辑中间态（boxes 坐标与题号、导入模式、分界说明），绝不是正式题库数据；
2. 坐标原样存 PDF point 浮点数；
3. 确认入库成功后清除草稿。
"""
from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
import time
from uuid import uuid4

from app.repositories import editor_draft_repo as repo
from app.services import box_ops
from app.utils.ids import now_text
from app.utils.logging_setup import get_logger

logger = get_logger("service.draft")

DRAFT_SCHEMA_VERSION = 2
SAVE_DEBOUNCE_SECONDS = 0.5

_PLAN_FIELDS = (
    "schema_ver",
    "token",
    "mode",
    "source_id",
    "source_name",
    "answer_source_id",
    "answer_source_name",
    "split_page",
    "split_reason",
    "boxes",
    "warnings",
)

_last: dict[str, tuple[str, float]] = {}


def sanitize(plan: dict) -> dict:
    snap = {
        key: copy.deepcopy(plan[key])
        for key in _PLAN_FIELDS
        if key in plan
    }
    snap["schema_ver"] = DRAFT_SCHEMA_VERSION
    snap["boxes"] = box_ops.normalize_boxes(snap.get("boxes") or [])
    return snap


def _dump(plan: dict) -> str:
    return json.dumps(
        sanitize(plan), ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), default=str,
    )


def fingerprint(plan: dict) -> str:
    return hashlib.sha1(_dump(plan).encode("utf-8")).hexdigest()


def save_plan(
    source_id: str,
    plan: dict,
    *,
    force: bool = False,
    now: float | None = None,
) -> bool:
    if not source_id or not isinstance(plan, dict):
        return False
    raw = _dump(plan)
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()
    stamp = time.time() if now is None else float(now)
    prev_digest, prev_stamp = _last.get(source_id, ("", 0.0))

    if not force:
        if digest == prev_digest:
            return False
        if stamp - prev_stamp < SAVE_DEBOUNCE_SECONDS:
            return False

    try:
        repo.upsert(source_id, raw, DRAFT_SCHEMA_VERSION)
    except (sqlite3.Error, OSError) as exc:
        logger.warning("草稿保存失败（source_id=%s）：%s", source_id, exc)
        return False
    _last[source_id] = (digest, stamp)
    return True


def clear_plan(source_id: str) -> None:
    _last.pop(source_id, None)
    try:
        repo.delete(source_id)
    except (sqlite3.Error, OSError) as exc:
        logger.warning("草稿清除失败（source_id=%s）：%s", source_id, exc)


def load_plan(source_id: str) -> dict | None:
    if not source_id:
        return None
    try:
        row = repo.get(source_id)
    except (sqlite3.Error, OSError) as exc:
        logger.warning("草稿读取失败（source_id=%s）：%s", source_id, exc)
        return None
    if not row:
        return None
    if int(row.get("schema_ver") or 0) != DRAFT_SCHEMA_VERSION:
        return None
    try:
        payload = json.loads(str(row.get("plan_json") or ""))
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict) or not isinstance(payload.get("boxes"), list):
        return None

    plan = dict(payload)
    plan["boxes"] = box_ops.normalize_boxes(plan.get("boxes") or [])
    plan["summary"] = box_ops.summarize_boxes(plan["boxes"])
    plan.setdefault("token", uuid4().hex[:10])
    plan["saved_at"] = str(row.get("updated_at") or now_text())
    _last[source_id] = (fingerprint(plan), time.time())
    return plan
