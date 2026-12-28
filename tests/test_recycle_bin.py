"""回收站与软删除引用保护。

软删除的题目在业务上已经「不在」，所有引用计数／候选池／列表都必须一致地
把它排除掉。这里同时验证恢复、永久删除与到期自动清理。
"""
from __future__ import annotations

from tests.helpers import make_pdf


def _seed_source_with_question(name: str):
    """建一份资料 + 一页 + 一道带题图的题，返回 (source_id, page_id, question_id)。"""
    from app.repositories import page_repo, question_repo
    from app.services import import_service

    imported = import_service.import_pdf(make_pdf(pages=1), name)
    assert imported.ok, imported.message
    source_id = imported.data["source_id"]
    page = page_repo.list_pages(source_id)[0]
    question_id = question_repo.create_question(
        subject_id="math", question_type="choice", difficulty=3,
        source_id=source_id,
    )
    question_repo.add_asset(
        question_id=question_id,
        asset_path=f"questions/assets/{name}.png",
        source_page_id=page["page_id"],
        rect=(10.0, 10.0, 100.0, 100.0),
        page_width_pt=page["width_pt"],
        page_height_pt=page["height_pt"],
    )
    return source_id, page["page_id"], question_id


def test_deleted_questions_do_not_block_source_file_deletion(db):
    """回归：题目移入回收站后，不再算「资料被引用」，应允许删除资料文件。

    用户实测：题目浏览里删光了题，删资料仍提示「该资料已被 5 处题目引用」。
    """
    from app.services import import_service, question_service

    source_id, _, question_id = _seed_source_with_question("引用保护.pdf")

    # 题还在：保护必须生效
    blocked = import_service.delete_source_files(source_id)
    assert not blocked.ok and "道题" in blocked.message

    # 题移入回收站：引用归零，放行
    assert question_service.delete_question(question_id).ok
    result = import_service.delete_source_files(source_id)
    assert result.ok, result.message


def _make_asset_file(rel: str):
    """在临时数据目录里放一个真实的假图片，验证永久删除会不会删文件。"""
    from app.config.paths import from_rel

    path = from_rel(rel)
    assert path is not None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"fake-png")
    return path


def test_migration_004_adds_purged_column(db):
    from app.database.connection import query_all

    columns = [r["name"] for r in query_all("PRAGMA table_info(questions)")]
    assert "purged_at" in columns


def test_restore_question_returns_to_normal_list(db):
    from app.repositories import question_repo
    from app.services import question_service

    _, _, qid = _seed_source_with_question("恢复测试.pdf")
    assert question_service.delete_question(qid).ok

    rows = question_service.list_recycle_bin()
    row = next(r for r in rows if r["question_id"] == qid)
    assert 0 <= row["days_left"] <= 15

    assert question_service.restore_question(qid).ok
    assert question_repo.get_question(qid)["deleted_at"] is None
    assert not any(r["question_id"] == qid for r in question_service.list_recycle_bin())
    assert qid in [
        q["question_id"] for q in question_repo.list_questions(limit=100000)
    ]


def test_purge_question_tombstones_and_removes_unused_image(db):
    from app.repositories import question_repo
    from app.services import question_service

    _, _, qid = _seed_source_with_question("永久删除.pdf")
    path = _make_asset_file("questions/assets/永久删除.pdf.png")
    assert path.exists()

    assert question_service.delete_question(qid).ok
    result = question_service.purge_question(qid)
    assert result.ok, result.message

    row = question_repo.get_question(qid)
    assert row is not None, "questions 行要保留，否则试卷外键会断"
    assert row["purged_at"], "应写墓碑标记"
    assert row["question_text"] == ""
    assert question_repo.count_assets(qid) == 0
    assert not path.exists(), "没被试卷引用的图片应清掉"
    assert not any(r["question_id"] == qid for r in question_service.list_recycle_bin())
    assert not question_service.restore_question(qid).ok


def test_purge_keeps_images_and_items_used_by_papers(db):
    """最关键的快照约束：入过卷的题永久删除后，老卷子仍要能导出。"""
    from app.services import paper_service, question_service

    _, _, qid = _seed_source_with_question("已入卷.pdf")
    path = _make_asset_file("questions/assets/已入卷.pdf.png")

    created = paper_service.create("快照保留测试")
    assert created.ok, created.message
    paper_id = created.data["paper_id"]
    assert paper_service.add_questions(paper_id, [qid]).ok
    detail = paper_service.detail(paper_id)
    assert qid in [i["question_id"] for i in detail.get("items") or []]

    assert question_service.delete_question(qid).ok
    assert question_service.purge_question(qid).ok

    detail = paper_service.detail(paper_id)
    assert qid in [i["question_id"] for i in detail.get("items") or []], "试卷条目不能消失"
    assert path.exists(), "试卷快照引用的图片绝不能删，否则 PDF 会缺图"


def test_clear_recycle_bin(db):
    from app.repositories import question_repo
    from app.services import question_service

    _, _, first = _seed_source_with_question("清空A.pdf")
    _, _, second = _seed_source_with_question("清空B.pdf")
    assert question_service.delete_question(first).ok
    assert question_service.delete_question(second).ok

    result = question_service.clear_recycle_bin()
    assert result.ok, result.message
    assert question_repo.get_question(first)["purged_at"]
    assert question_repo.get_question(second)["purged_at"]
    assert question_service.clear_recycle_bin().ok


def test_purge_expired_respects_retention_and_throttles(db):
    """到期才清，且每天最多结算一次。"""
    from datetime import datetime, timedelta

    from app.config.defaults import RECYCLE_BIN_DAYS
    from app.database.connection import transaction
    from app.repositories import question_repo, system_repo
    from app.services import question_service
    from app.utils.ids import today_text

    _, _, old = _seed_source_with_question("过期题.pdf")
    _, _, fresh = _seed_source_with_question("新删题.pdf")
    assert question_service.delete_question(old).ok
    assert question_service.delete_question(fresh).ok

    past = (datetime.now() - timedelta(days=RECYCLE_BIN_DAYS + 2)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    with transaction() as conn:
        conn.execute(
            "UPDATE questions SET deleted_at = ? WHERE question_id = ?", (past, old)
        )

    system_repo.set_setting("recycle_last_purge", "")
    removed = question_service.purge_expired_deleted()
    assert removed >= 1
    assert question_repo.get_question(old)["purged_at"]
    assert not question_repo.get_question(fresh)["purged_at"], "没到期的不能清"
    assert system_repo.get_setting("recycle_last_purge") == today_text()
    assert question_service.purge_expired_deleted() == 0, "同一天应被节流"
