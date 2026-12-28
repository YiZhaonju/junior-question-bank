"""答案服务测试：文字答案直接生效、上传/裁剪答案图、按原卷题号批量灌入文字答案。"""
from __future__ import annotations

from app.config.paths import from_rel
from app.repositories import page_repo, question_repo
from app.services import answer_service, import_service, question_service
from tests.helpers import make_image, make_pdf, make_questions_pdf


def _source(pages: int = 1, name: str = "答案样本.pdf", data: bytes | None = None):
    result = import_service.import_pdf(data or make_pdf(pages=pages), name)
    assert result.ok, result.message
    return result.data["source_id"], page_repo.list_pages(result.data["source_id"])


def _one_question(page_id: str, qno: int = 1) -> str:
    result = question_service.create_question(
        {"source_question_no": qno},
        [{"page_id": page_id, "x0": 50, "y0": 60, "x1": 500, "y1": 200}],
    )
    assert result.ok, result.message
    return result.data["question_id"]


def test_save_text_directly_confirmed(db):
    _, pages = _source(1, "文字答案.pdf")
    qid = _one_question(pages[0]["page_id"])
    result = answer_service.save_text(qid, "x = 3")
    assert result.ok
    ans = answer_service.get(qid)
    assert ans["answer_text"] == "x = 3"
    assert ans["review_status"] == "confirmed"
    assert answer_service.has_answer(qid) is True


def test_upload_and_remove_answer_image(db):
    _, pages = _source(1, "上传答案图.pdf")
    qid = _one_question(pages[0]["page_id"])

    up = answer_service.upload_image(qid, make_image(300, 120), "ans.png")
    assert up.ok, up.message
    ans = answer_service.get(qid)
    assert ans["review_status"] == "confirmed"
    assert len(ans["assets"]) == 1
    path = from_rel(ans["assets"][0]["asset_path"])
    assert path.exists()

    rm = answer_service.remove_image(ans["assets"][0]["asset_id"])
    assert rm.ok
    assert not path.exists()
    assert answer_service.get(qid)["review_status"] == "none"


def test_answer_image_from_another_source(db):
    q_src, q_pages = _source(1, "试题.pdf")
    a_src, a_pages = _source(1, "解析册.pdf")
    qid = _one_question(q_pages[0]["page_id"])

    res = answer_service.add_image(qid, a_pages[0]["page_id"], (60, 80, 500, 260))
    assert res.ok, res.message
    asset = answer_service.get(qid)["assets"][0]
    assert asset["source_page_id"] == a_pages[0]["page_id"]
    assert question_repo.get_question(qid)["source_id"] == q_src


def test_bulk_fill_for_source_by_question_no(db):
    source_id, pages = _source(1, "仅题目补答案.pdf", make_questions_pdf(count=3))
    pid = pages[0]["page_id"]
    batch = question_service.create_batch(
        {},
        [
            [{"page_id": pid, "x0": 50, "y0": 60, "x1": 500, "y1": 160}],
            [{"page_id": pid, "x0": 50, "y0": 200, "x1": 500, "y1": 300}],
            [{"page_id": pid, "x0": 50, "y0": 350, "x1": 500, "y1": 450}],
        ],
        question_nos=[1, 2, 3],
    )
    assert batch.ok
    qids = batch.data["question_ids"]

    res = answer_service.apply_fill_for_source(source_id, "1-3 BCA", overwrite=False)
    assert res.ok, res.message
    assert [answer_service.get(q)["answer_text"] for q in qids] == ["B", "C", "A"]

    # 不覆盖模式下跳过已有答案
    res_skip = answer_service.apply_fill_for_source(source_id, "1-3 DDD", overwrite=False)
    assert not res_skip.ok

    # 覆盖模式下更新
    res_ow = answer_service.apply_fill_for_source(source_id, "1-3 DDD", overwrite=True)
    assert res_ow.ok
    assert [answer_service.get(q)["answer_text"] for q in qids] == ["D", "D", "D"]
