"""题目生成、批量修改、批量删除与异常回滚测试。"""
from __future__ import annotations

from app.repositories import page_repo, question_repo, source_repo
from app.services import import_service, question_service
from tests.helpers import make_pdf


def _draft(**overrides) -> dict:
    base = {
        "subject_id": "math",
        "question_type": "answer",
        "question_text": "测试题目",
        "difficulty": 3,
        "notes": "",
    }
    base.update(overrides)
    return base


def _pages(count: int = 2, name: str = "建题样本.pdf"):
    result = import_service.import_pdf(make_pdf(pages=count), name)
    assert result.ok, result.message
    return result.data["source_id"], page_repo.list_pages(result.data["source_id"])


def test_default_unset_draft_creates_question(db):
    """V2：导入建题不传学科/题型/难度时，默认均为 unset / 未设置。"""
    _, pages = _pages(1, "免表单建题.pdf")
    res = question_service.create_question(
        {}, [{"page_id": pages[0]["page_id"], "x0": 50, "y0": 50, "x1": 400, "y1": 200}]
    )
    assert res.ok, res.message
    q = question_repo.get_question(res.data["question_id"])
    assert q["subject_id"] == "unset"
    assert q["question_type"] == "unset"
    assert q["difficulty_set"] == 0


def test_region_question_stores_exact_coordinates(db):
    _, pages = _pages(1, "框选建题.pdf")
    rect = (60.0, 150.0, 400.0, 300.0)
    result = question_service.create_question(
        _draft(),
        [{"page_id": pages[0]["page_id"], "x0": rect[0], "y0": rect[1], "x1": rect[2], "y1": rect[3]}],
    )
    assert result.ok, result.message
    asset = question_repo.list_assets(result.data["question_id"])[0]
    assert (asset["x0"], asset["y0"], asset["x1"], asset["y1"]) == rect
    assert asset["source_page_id"] == pages[0]["page_id"]


def test_cross_page_question_merges_regions(db):
    _, pages = _pages(2, "跨页题.pdf")
    regions = [
        {"page_id": pages[0]["page_id"], "x0": 60, "y0": 60, "x1": 400, "y1": 200},
        {"page_id": pages[1]["page_id"], "x0": 60, "y0": 400, "x1": 400, "y1": 700},
    ]
    result = question_service.create_question(_draft(), regions)
    assert result.ok, result.message
    assert result.data["asset_count"] == 2
    assets = question_repo.list_assets(result.data["question_id"])
    assert [a["page_number"] for a in assets] == [1, 2]


def test_cannot_remove_last_region(db):
    _, pages = _pages(1, "唯一区域.pdf")
    created = question_service.create_question(
        _draft(), [{"page_id": pages[0]["page_id"], "x0": 50, "y0": 50, "x1": 300, "y1": 200}]
    )
    asset = question_repo.list_assets(created.data["question_id"])[0]
    result = question_service.remove_region(asset["asset_id"])
    assert not result.ok
    assert "唯一" in result.message


def test_invalid_inputs_rejected(db):
    _, pages = _pages(1, "非法输入.pdf")
    assert not question_service.create_question(_draft(), []).ok
    tiny = question_service.create_question(
        _draft(), [{"page_id": pages[0]["page_id"], "x0": 10, "y0": 10, "x1": 12, "y1": 12}]
    )
    assert not tiny.ok and "选区太小" in tiny.message
    bad_diff = question_service.create_question(
        _draft(difficulty=9),
        [{"page_id": pages[0]["page_id"], "x0": 50, "y0": 50, "x1": 300, "y1": 200}],
    )
    assert not bad_diff.ok and "难度" in bad_diff.message


def test_batch_update_and_batch_delete(db):
    _, pages = _pages(1, "批量改删.pdf")
    pid = pages[0]["page_id"]
    batch = question_service.create_batch(
        {},
        [
            [{"page_id": pid, "x0": 50, "y0": 50, "x1": 450, "y1": 150}],
            [{"page_id": pid, "x0": 50, "y0": 200, "x1": 450, "y1": 300}],
        ],
    )
    assert batch.ok
    qids = batch.data["question_ids"]

    upd = question_service.batch_update(
        qids, {"subject_id": "physics", "question_type": "fill", "difficulty": 4}
    )
    assert upd.ok
    for qid in qids:
        q = question_repo.get_question(qid)
        assert q["subject_id"] == "physics"
        assert q["question_type"] == "fill"
        assert q["difficulty"] == 4 and q["difficulty_set"] == 1

    # 重置难度为未设置
    assert question_service.batch_update(qids, {"difficulty": 0}).ok
    assert question_repo.get_question(qids[0])["difficulty_set"] == 0

    assert question_service.batch_delete(qids).ok
    assert question_repo.get_question(qids[0])["deleted_at"] is not None


def test_source_files_protected_when_question_exists(db):
    source_id, pages = _pages(1, "被引用资料.pdf")
    question_service.create_question(
        _draft(), [{"page_id": pages[0]["page_id"], "x0": 50, "y0": 50, "x1": 300, "y1": 200}]
    )
    result = import_service.delete_source_files(source_id)
    assert not result.ok
    assert source_repo.get_source(source_id)["status"] != "archived"


def test_batch_rollback_removes_rendered_images(db, monkeypatch, data_dir):
    from app.repositories import question_repo as repo

    _, pages = _pages(1, "批量回滚.pdf")
    pid = pages[0]["page_id"]
    groups = [
        [{"page_id": pid, "x0": 50, "y0": 50, "x1": 500, "y1": 150}],
        [{"page_id": pid, "x0": 50, "y0": 200, "x1": 500, "y1": 300}],
    ]
    assets_dir = data_dir / "questions" / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    before = {p.name for p in assets_dir.glob("*.png")}

    def boom(*args, **kwargs):
        raise RuntimeError("模拟写库失败")

    monkeypatch.setattr(repo, "add_asset", boom)
    result = question_service.create_batch(_draft(), groups)
    assert not result.ok
    added = {p.name for p in assets_dir.glob("*.png")} - before
    assert added == set()
