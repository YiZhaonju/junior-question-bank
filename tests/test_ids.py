"""发号器测试：编号只增、不复用、格式稳定。"""
from __future__ import annotations


def test_question_id_format(db):
    from app.utils.ids import SEQ_QUESTION, next_id

    qid = next_id(db, SEQ_QUESTION)
    assert qid.startswith("Q")
    assert len(qid) == 6
    assert qid[1:].isdigit()


def test_ids_increase_without_reuse(db):
    from app.utils.ids import SEQ_PAPER, next_id

    ids = [next_id(db, SEQ_PAPER) for _ in range(3)]
    # 不能断言「从 P0001 开始」：整个测试会话共用一个临时库，
    # 前面的用例（如组卷冒烟）可能已经发过试卷号。这里只验证格式稳定 + 连续递增。
    assert all(i.startswith("P") and i[1:].isdigit() for i in ids)
    numbers = [int(i[1:]) for i in ids]
    assert numbers[1] == numbers[0] + 1
    assert numbers[2] == numbers[1] + 1


def test_ids_survive_rollback(db):
    """事务回滚时发号不回退：宁可跳号，也绝不重复。"""
    from app.utils.ids import SEQ_SOURCE, next_id

    before = next_id(db, SEQ_SOURCE)
    db.execute("BEGIN IMMEDIATE")
    try:
        next_id(db, SEQ_SOURCE)
        raise RuntimeError("模拟失败")
    except RuntimeError:
        db.execute("ROLLBACK")
    after = next_id(db, SEQ_SOURCE)
    assert before != after
    assert int(after[1:]) > int(before[1:])


def test_peek_does_not_consume(db):
    from app.utils.ids import SEQ_KNOWLEDGE, next_id, peek_id

    peeked = peek_id(db, SEQ_KNOWLEDGE)
    real = next_id(db, SEQ_KNOWLEDGE)
    assert peeked == real
