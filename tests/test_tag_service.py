"""自定义标签：一题多标签、标签字典管理、批量操作与筛选回归。

测试库是**所有用例共享的临时库**，所以：
    - 标签名 / 题干关键词都带唯一前缀，不依赖「库是空的」；
    - 筛选题时用 keyword 把范围收窄到本用例造的几道题；
    - 不断言绝对数量，只断言相对变化与集合内容。
"""
from __future__ import annotations

from tests.helpers import seed_question


def _tag(name: str, color: str = "blue") -> str:
    from app.services import tag_service

    result = tag_service.create_tag(name, color)
    assert result.ok, result.message
    return result.data["tag_id"]


def _tag_row(tag_id: str) -> dict:
    from app.services import tag_service

    return next(t for t in tag_service.list_tags() if t["tag_id"] == tag_id)


def test_migration_005_creates_tag_tables(db):
    """迁移 005 必须真的建出两张表，否则后面所有测试都会在 sqlite 层炸。"""
    tables = {
        r["name"] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert {"tags", "question_tags"} <= tables
    tag_cols = {r["name"] for r in db.execute("PRAGMA table_info(tags)").fetchall()}
    assert {"tag_id", "name", "color", "created_at", "updated_at"} <= tag_cols
    link_cols = {
        r["name"] for r in db.execute("PRAGMA table_info(question_tags)").fetchall()
    }
    assert {"question_id", "tag_id", "created_at"} <= link_cols


def test_create_tag_validates_name_and_duplicates(db):
    from app.config.defaults import MAX_TAG_NAME_LENGTH
    from app.services import tag_service

    blank = tag_service.create_tag("   ")
    assert not blank.ok and "不能为空" in blank.message

    too_long = tag_service.create_tag("长" * (MAX_TAG_NAME_LENGTH + 1))
    assert not too_long.ok and "最多" in too_long.message

    first = _tag("标签A_期中复习")
    assert not tag_service.create_tag("标签A_期中复习").ok, "同名必须拦下"
    assert not tag_service.create_tag("  标签A_期中复习  ").ok, "首尾空格也应算重名"
    # COLLATE NOCASE：大小写不同也视为重名
    assert tag_service.create_tag("TagCaseA").ok
    assert not tag_service.create_tag("tagcasea").ok, "大小写不同也应算重名"

    # 非法颜色降级为默认灰，不让用户看到栈
    bad_color = tag_service.create_tag("标签A_颜色兜底", "#ff0000")
    assert bad_color.ok, bad_color.message
    from app.repositories import tag_repo

    assert tag_repo.get_tag(bad_color.data["tag_id"])["color"] == "gray"
    assert tag_repo.get_tag(first)["name"] == "标签A_期中复习"


def test_update_tag_name_color_and_conflict(db):
    from app.repositories import tag_repo
    from app.services import tag_service

    a = _tag("标签B_甲")
    _tag("标签B_乙")

    conflict = tag_service.update_tag(a, name="标签B_乙")
    assert not conflict.ok and "已经有" in conflict.message

    bad_color = tag_service.update_tag(a, color="#00ff00")
    assert not bad_color.ok and "颜色" in bad_color.message

    result = tag_service.update_tag(a, name="标签B_甲改名", color="purple")
    assert result.ok, result.message
    row = tag_repo.get_tag(a)
    assert row["name"] == "标签B_甲改名"
    assert row["color"] == "purple"


def test_one_question_supports_multiple_tags(db):
    """核心需求：一道题可以挂好几个标签，重复传入要自动去重。"""
    from app.services import tag_service

    qid, _ = seed_question("标签C_多标签.pdf", "标签C唯一标记")
    ids = [_tag("标签C_一"), _tag("标签C_二"), _tag("标签C_三")]

    result = tag_service.set_question_tags(qid, ids + [ids[0]])
    assert result.ok, result.message
    assert [t["name"] for t in tag_service.tags_for_question(qid)] == [
        "标签C_一", "标签C_二", "标签C_三",
    ]
    assert tag_service.tag_ids_for_question(qid) == ids
    assert len(tag_service.tags_for_questions([qid])[qid]) == 3


def test_set_question_tags_clears_and_enforces_limit(db):
    from app.config.defaults import MAX_TAGS_PER_QUESTION
    from app.services import tag_service

    qid, _ = seed_question("标签D_上限.pdf", "标签D唯一标记")
    ids = [_tag(f"标签D_{i}") for i in range(3)]
    assert tag_service.set_question_tags(qid, ids).ok

    cleared = tag_service.set_question_tags(qid, [])
    assert cleared.ok, cleared.message
    assert tag_service.tags_for_question(qid) == []

    too_many = [f"FAKE{i}" for i in range(MAX_TAGS_PER_QUESTION + 1)]
    rejected = tag_service.set_question_tags(qid, too_many)
    assert not rejected.ok and "最多" in rejected.message
    assert tag_service.tags_for_question(qid) == [], "失败不能留下半成品"


def test_set_question_tags_rejects_unknown_tag_and_deleted_question(db):
    from app.services import question_service, tag_service

    qid, _ = seed_question("标签E_非法.pdf", "标签E唯一标记")
    tag_id = _tag("标签E_一")

    unknown = tag_service.set_question_tags(qid, ["NOT_A_TAG"])
    assert not unknown.ok and "不存在" in unknown.message
    assert not tag_service.set_question_tags("Q99999", [tag_id]).ok

    assert question_service.delete_question(qid).ok
    in_bin = tag_service.set_question_tags(qid, [tag_id])
    assert not in_bin.ok and "回收站" in in_bin.message
    assert tag_service.tags_for_question(qid) == []


def test_batch_add_remove_preserves_other_tags(db):
    """批量是「追加/移除」，不能把题目原有的标签顺手覆盖掉。"""
    from app.services import tag_service

    q1, _ = seed_question("标签F_1.pdf", "标签F唯一标记")
    q2, _ = seed_question("标签F_2.pdf", "标签F唯一标记")
    shared = _tag("标签F_共同")
    extra = _tag("标签F_追加")
    keep = _tag("标签F_保留")

    assert tag_service.set_question_tags(q1, [shared, keep]).ok
    assert tag_service.set_question_tags(q2, [keep]).ok

    added = tag_service.add_tags([q1, q2], [shared, extra])
    assert added.ok, added.message
    assert {t["tag_id"] for t in tag_service.tags_for_question(q2)} == {
        shared, extra, keep,
    }, "批量加标签不能清掉原有标签"

    removed = tag_service.remove_tags([q1, q2], [shared])
    assert removed.ok, removed.message
    for qid in (q1, q2):
        assert {t["tag_id"] for t in tag_service.tags_for_question(qid)} == {
            extra, keep,
        }
    assert not tag_service.add_tags([q1], []).ok, "没选标签应给出提示"


def test_delete_tag_unbinds_without_touching_questions(db):
    from app.repositories import question_repo
    from app.services import tag_service

    qid, _ = seed_question("标签G_删除.pdf", "标签G唯一标记")
    doomed = _tag("标签G_将删")
    kept = _tag("标签G_保留")
    assert tag_service.set_question_tags(qid, [doomed, kept]).ok

    result = tag_service.delete_tag(doomed)
    assert result.ok, result.message
    assert result.data["affected"] == 1
    assert [t["tag_id"] for t in tag_service.tags_for_question(qid)] == [kept]
    assert question_repo.get_question(qid) is not None, "删标签绝不能删题"
    assert not tag_service.delete_tag(doomed).ok, "重复删除要给人话提示"


def test_tag_question_count_excludes_deleted_questions(db):
    from app.services import question_service, tag_service

    qid, _ = seed_question("标签H_计数.pdf", "标签H唯一标记")
    tag_id = _tag("标签H_计数标签")
    assert tag_service.set_question_tags(qid, [tag_id]).ok
    before = _tag_row(tag_id)["question_count"]
    assert before >= 1

    assert question_service.delete_question(qid).ok
    assert _tag_row(tag_id)["question_count"] == before - 1

    assert question_service.restore_question(qid).ok
    assert _tag_row(tag_id)["question_count"] == before, "恢复后标签也应跟着回来"


def test_filter_by_any_and_all_tags(db):
    """列表筛选：任一命中 vs 全部命中，count_questions 必须同口径。"""
    from app.repositories import question_repo
    from app.services import tag_service

    keyword = "标签I筛选唯一标记"
    q_a, _ = seed_question("标签I_A.pdf", keyword)
    q_b, _ = seed_question("标签I_B.pdf", keyword)
    q_c, _ = seed_question("标签I_C.pdf", keyword)
    a = _tag("标签I_甲")
    b = _tag("标签I_乙")

    assert tag_service.set_question_tags(q_a, [a]).ok
    assert tag_service.set_question_tags(q_b, [b]).ok
    assert tag_service.set_question_tags(q_c, [a, b]).ok

    any_rows = question_repo.list_questions(
        keyword=keyword, tag_ids=[a, b], tag_mode="any"
    )
    assert {r["question_id"] for r in any_rows} == {q_a, q_b, q_c}

    all_rows = question_repo.list_questions(
        keyword=keyword, tag_ids=[a, b], tag_mode="all"
    )
    assert {r["question_id"] for r in all_rows} == {q_c}
    assert question_repo.count_questions(
        keyword=keyword, tag_ids=[a, b], tag_mode="all"
    ) == 1

    only_b = question_repo.list_questions(keyword=keyword, tag_ids=[b])
    assert {r["question_id"] for r in only_b} == {q_b, q_c}


def test_purge_question_clears_tag_links(db):
    """墓碑化不删 questions 行，CASCADE 不触发，标签关联必须手动清。"""
    from app.services import question_service, tag_service

    qid, _ = seed_question("标签J_墓碑.pdf", "标签J唯一标记")
    tag_id = _tag("标签J_墓碑标签")
    assert tag_service.set_question_tags(qid, [tag_id]).ok

    assert question_service.delete_question(qid).ok
    purged = question_service.purge_question(qid)
    assert purged.ok, purged.message
    assert tag_service.tags_for_question(qid) == [], "墓碑题不该再挂在标签下"
    assert _tag_row(tag_id)["question_count"] == 0
