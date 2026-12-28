"""V2 框选草稿持久化测试（schema_ver = 2）。"""
from __future__ import annotations

import json

import pytest

from app.repositories import editor_draft_repo
from app.services import draft_service


@pytest.fixture(autouse=True)
def _draft_sources(db):
    from app.utils.ids import now_text

    ts = now_text()
    for code in ("A", "B", "C", "BAD"):
        db.execute(
            "INSERT OR IGNORE INTO sources(source_id, name, file_type, import_time, updated_at) "
            "VALUES (?, ?, 'pdf', ?, ?)",
            (f"SD_{code}", f"草稿源_{code}", ts, ts),
        )


def _sample_plan() -> dict:
    return {
        "schema_ver": 2,
        "token": "tok123",
        "mode": "single_qa",
        "source_id": "SD_A",
        "source_name": "草稿源_A",
        "answer_source_id": "",
        "answer_source_name": "",
        "split_page": 2,
        "split_reason": "测试分界",
        "boxes": [
            {"id": "b1", "side": "q", "page_id": "PG1", "page_number": 1, "x0": 45.125, "y0": 102.5, "x1": 520.0, "y1": 210.75, "qno": 1},
            {"id": "b2", "side": "a", "page_id": "PG2", "page_number": 2, "x0": 45.125, "y0": 90.0, "x1": 520.0, "y1": 160.0, "qno": 1},
        ],
        "warnings": [],
    }


def test_save_and_load_roundtrip(db):
    plan = _sample_plan()
    assert draft_service.save_plan("SD_A", plan, force=True, now=100.0) is True
    loaded = draft_service.load_plan("SD_A")
    assert loaded is not None
    assert loaded["token"] == "tok123"
    assert len(loaded["boxes"]) == 2
    assert loaded["boxes"][0]["x0"] == 45.125
    assert loaded["summary"]["question_count"] == 1
    assert loaded["summary"]["matched_count"] == 1


def test_debounce_and_clear(db):
    plan = _sample_plan()
    draft_service.clear_plan("SD_B")
    assert draft_service.save_plan("SD_B", plan, force=True, now=100.0) is True
    assert draft_service.save_plan("SD_B", plan, now=105.0) is False, "未改动不重复写"
    plan["boxes"][0]["y1"] += 5.0
    assert draft_service.save_plan("SD_B", plan, now=100.1) is False, "防抖期内跳过"
    assert draft_service.save_plan("SD_B", plan, now=102.0) is True

    draft_service.clear_plan("SD_B")
    assert draft_service.load_plan("SD_B") is None


def test_corrupt_or_old_schema_ignored(db):
    editor_draft_repo.upsert("SD_BAD", "{bad", 2)
    assert draft_service.load_plan("SD_BAD") is None

    editor_draft_repo.upsert("SD_BAD", json.dumps({"items": []}), 1)
    assert draft_service.load_plan("SD_BAD") is None


def test_committed_pdf_does_not_recreate_spurious_draft_or_duplicate_commit(db):
    """复现并根治 S0001 现象：已确认入库过的 PDF 试卷，再次打开『✂️ 框选校对』页时：
    1. 绝不应自动重新识别并生成一份假草稿（导致『有待确认草稿』假象）；
    2. 若再次尝试提交已存在相同原卷题号的框选，commit_plan 必须自动拦截防重复入库。
    """
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    from app.repositories import question_repo
    from app.services import import_service, workbench_service
    from tests.helpers import make_questions_pdf

    imp = import_service.import_exam_pdf("single_q", make_questions_pdf(count=3), "防重测试教辅.pdf")
    assert imp.ok
    sid = imp.data["source_id"]

    plan = workbench_service.load_or_analyze(sid).data
    boxes = plan["boxes"]
    c1 = workbench_service.commit_plan(sid, boxes)
    assert c1.ok
    assert question_repo.count_questions(source_id=sid) == 3
    assert draft_service.load_plan(sid) is None

    # 模拟用户日后重新点进「✂️ 框选校对」页面选中该已入库试卷
    root = Path(__file__).resolve().parents[1]
    script = (
        "import sys\n"
        f"sys.path.insert(0, r'{root}')\n"
        "import streamlit as st\n"
        f"st.session_state['editor_source_id'] = '{sid}'\n"
        "from app.modules.page_editor.page import render\n"
        "render()\n"
    )
    at = AppTest.from_string(script, default_timeout=120)
    at.run()
    assert not at.exception

    # 绝不能悄悄在后台重新生成未确认草稿！
    assert draft_service.load_plan(sid) is None

    # 若强行再次对同卷已入库过的 1..3 题调用 commit_plan，必须拒绝重复入库
    c_dup = workbench_service.commit_plan(sid, boxes)
    assert not c_dup.ok
    assert "已在正式题库中" in c_dup.message or "已入库" in c_dup.message
    assert question_repo.count_questions(source_id=sid) == 3

