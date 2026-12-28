"""PDF 导入服务测试（覆盖单 PDF、三场景统一导入、角色互换与原卷删除保护）。"""
from __future__ import annotations

from app.config.paths import from_rel
from app.repositories import page_repo, question_repo, source_repo
from app.services import import_service, workbench_service
from tests.helpers import make_pdf, make_questions_pdf


def test_import_pdf_creates_source_and_pages(db):
    result = import_service.import_pdf(make_pdf(pages=3), "期中卷.pdf")
    assert result.ok, result.message

    source_id = result.data["source_id"]
    assert result.data["page_count"] == 3

    source = source_repo.get_source(source_id)
    assert source["name"] == "期中卷"
    assert source["file_type"] == "pdf"
    assert source["status"] == "processed"
    assert from_rel(source["original_path"]).exists()

    pages = page_repo.list_pages(source_id)
    assert len(pages) == 3
    assert [p["page_number"] for p in pages] == [1, 2, 3]
    for page in pages:
        assert page["width_pt"] == 595.0
        assert page["height_pt"] == 842.0
        assert from_rel(page["render_path"]).exists()
        assert from_rel(page["thumb_path"]).exists()


def test_first_import_not_flagged_duplicate_second_warns(db):
    data = make_pdf(pages=1)
    first = import_service.import_pdf(data, "唯一文件A.pdf")
    assert first.ok
    assert first.data["duplicate"] is None

    second = import_service.import_pdf(data, "唯一文件A_副本.pdf")
    assert second.ok
    assert second.data["duplicate"] is not None


def test_unsupported_and_broken_pdf_rejected(db):
    bad_ext = import_service.import_pdf(b"xxx", "文档.docx")
    assert not bad_ext.ok
    assert "PDF" in bad_ext.message

    before = len(source_repo.list_sources(limit=1000))
    broken = import_service.import_pdf(b"this is not a pdf", "坏文件.pdf")
    assert not broken.ok
    after = len(source_repo.list_sources(limit=1000))
    assert after == before


def test_three_mode_exam_import_and_role_swap(db):
    q_bytes = make_questions_pdf(count=3)
    a_bytes = make_questions_pdf(count=3)

    # 1) 仅题目
    r_q = import_service.import_exam_pdf("single_q", q_bytes, "八上数学练习.pdf")
    assert r_q.ok, r_q.message
    assert r_q.data["name"] == "八上数学练习"
    assert r_q.data["question_count"] == 3
    assert r_q.data["matched_count"] == 0
    assert question_repo.count_questions(source_id=r_q.data["source_id"]) == 0, "确认前不得入库"

    # 2) 双文件分册 + 角色互换
    r_pair = import_service.import_exam_pdf(
        "pair_qa", q_bytes, "学生试题卷.pdf", a_data=a_bytes, a_filename="教师解析卷.pdf"
    )
    assert r_pair.ok, r_pair.message
    sid = r_pair.data["source_id"]
    ans_sid = r_pair.data["answer_source_id"]
    assert sid and ans_sid and sid != ans_sid
    # 答案伴随卷不应混入主列表
    listed_ids = {s["source_id"] for s in import_service.list_sources_with_stats()}
    assert sid in listed_ids and ans_sid not in listed_ids

    swapped = import_service.swap_pair_roles(sid)
    assert swapped.ok, swapped.message
    assert swapped.data["new_source_id"] == ans_sid

    # 删除原卷时，主卷与配套答案卷一并清理
    del_res = import_service.delete_source_files(ans_sid)
    assert del_res.ok, del_res.message
    assert source_repo.get_source(ans_sid)["status"] == "archived"
    assert source_repo.get_source(sid)["status"] == "archived"
