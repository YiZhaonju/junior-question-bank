"""自定义标签：标签字典管理 + 一题多标签的绑定 / 解绑 / 筛选校验。

设计要点：
    1. 标签是**全局字典**，不绑定学科、年级或某道题；题目与标签是多对多。
    2. 单题编辑用「覆盖式」set_question_tags（所见即所得）；
       批量操作用「追加 / 移除」add_tags / remove_tags，避免整批覆盖掉已有标签。
    3. 所有业务判断（重名、长度、颜色、上限、题目是否可用）都在这里，
       仓储层只写 SQL，界面层不碰 SQL。
    4. 服务层不 import streamlit，可在纯 pytest 里跑。
"""
from __future__ import annotations

import sqlite3

from app.config.defaults import (
    MAX_TAGS_PER_QUESTION,
    MAX_TAGS_TOTAL,
    MAX_TAG_NAME_LENGTH,
    TAG_COLORS,
)
from app.repositories import question_repo, tag_repo
from app.services.result import ServiceResult, fail, ok

TAG_FILTER_ANY = "any"
TAG_FILTER_ALL = "all"
MAX_BATCH_QUESTIONS = 500


def _clean_name(name: str) -> str:
    """折叠连续空白并去首尾，避免「期中 」和「期中」并存这类假重名。"""
    return " ".join((name or "").split())


def _validate_name(name: str) -> tuple[str, ServiceResult | None]:
    clean = _clean_name(name)
    if not clean:
        return "", fail("标签名不能为空，请填一个能看懂的短名字")
    if len(clean) > MAX_TAG_NAME_LENGTH:
        return clean, fail(f"标签名最多 {MAX_TAG_NAME_LENGTH} 个字，请缩短一点")
    return clean, None


def _validate_color(color: str) -> str:
    return color if color in TAG_COLORS else "gray"


def _unique(values) -> list[str]:
    return [v for v in dict.fromkeys(str(v) for v in (values or []) if v)]


def _questions_guard(question_ids: list[str]) -> tuple[list[str], ServiceResult | None]:
    ids = _unique(question_ids)
    if not ids:
        return [], fail("没有选中任何题目")
    if len(ids) > MAX_BATCH_QUESTIONS:
        return ids, fail(f"一次最多操作 {MAX_BATCH_QUESTIONS} 道题，请分批处理")
    missing = []
    for qid in ids:
        row = question_repo.get_question(qid)
        # 回收站里的题和墓碑题都不允许再挂标签，否则恢复后会出现幽灵标签。
        if not row or row.get("deleted_at") or row.get("purged_at"):
            missing.append(qid)
    if missing:
        return ids, fail(
            f"{len(missing)} 道题不存在或已在回收站（{missing[0]} 等），请刷新后重试"
        )
    return ids, None


def _tags_guard(tag_ids: list[str]) -> tuple[list[str], ServiceResult | None]:
    ids = _unique(tag_ids)
    if not ids:
        return [], fail("请先选择标签")
    unknown = [tid for tid in ids if not tag_repo.get_tag(tid)]
    if unknown:
        return ids, fail(f"标签 {unknown[0]} 不存在，可能刚被删除，请刷新页面")
    return ids, None


# ------------------------------------------------------------------ 查询
def list_tags() -> list[dict]:
    """全部标签（带在用题目数），供筛选框与标签管理页使用。"""
    return tag_repo.list_tags()


def tags_for_question(question_id: str) -> list[dict]:
    return tag_repo.tags_for_question(question_id)


def tags_for_questions(question_ids: list[str]) -> dict[str, list[dict]]:
    return tag_repo.tags_for_questions(question_ids)


def tag_ids_for_question(question_id: str) -> list[str]:
    return tag_repo.tag_ids_for_question(question_id)


# ------------------------------------------------------------------ 标签字典
def create_tag(name: str, color: str = "gray") -> ServiceResult:
    clean, problem = _validate_name(name)
    if problem:
        return problem
    if tag_repo.get_tag_by_name(clean):
        return fail(f"已经有叫《{clean}》的标签了，换一个名字或直接选用它")
    if len(tag_repo.list_tags()) >= MAX_TAGS_TOTAL:
        return fail(f"最多只能建 {MAX_TAGS_TOTAL} 个标签，请先删掉不用的")
    try:
        tag_id = tag_repo.create_tag(clean, _validate_color(color))
    except sqlite3.IntegrityError:
        # UNIQUE 兜底：两个界面同时提交同名标签时给一句人话，而不是抛栈。
        return fail(f"已经有叫《{clean}》的标签了，请刷新页面后重试")
    return ok(f"已新建标签《{clean}》", {"tag_id": tag_id})


def update_tag(
    tag_id: str, name: str | None = None, color: str | None = None
) -> ServiceResult:
    row = tag_repo.get_tag(tag_id)
    if not row:
        return fail("标签不存在，可能刚被删除，请刷新页面")

    fields: dict = {}
    if name is not None:
        clean, problem = _validate_name(name)
        if problem:
            return problem
        exists = tag_repo.get_tag_by_name(clean)
        if exists and exists["tag_id"] != tag_id:
            return fail(f"已经有叫《{clean}》的标签了，换一个名字")
        fields["name"] = clean

    if color is not None:
        if color not in TAG_COLORS:
            return fail("标签颜色不合法，请从下拉框里选")
        fields["color"] = color

    if not fields:
        return fail("没有要修改的内容")
    try:
        tag_repo.update_tag(tag_id, **fields)
    except sqlite3.IntegrityError:
        return fail("标签名重复了，请换一个名字")
    return ok(f"标签已更新为《{fields.get('name', row['name'])}》")


def delete_tag(tag_id: str) -> ServiceResult:
    row = tag_repo.get_tag(tag_id)
    if not row:
        return fail("标签不存在，可能刚被删除，请刷新页面")
    affected = tag_repo.count_questions_for_tag(tag_id)
    tag_repo.delete_tag(tag_id)
    return ok(
        f"已删除标签《{row['name']}》，并从 {affected} 道题上解绑；题目本身不受影响",
        {"affected": affected},
    )


# ------------------------------------------------------------------ 单题：覆盖式
def set_question_tags(question_id: str, tag_ids: list[str]) -> ServiceResult:
    """把某一道题的标签整组换成 tag_ids（传空列表 = 清空）。"""
    ids, problem = _questions_guard([question_id])
    if problem:
        return problem
    if len(_unique(tag_ids)) > MAX_TAGS_PER_QUESTION:
        return fail(f"一道题最多 {MAX_TAGS_PER_QUESTION} 个标签，请先取消几个")

    clean_tags, problem = _tags_guard(tag_ids) if tag_ids else ([], None)
    if problem:
        return problem
    tag_repo.replace_question_tags(ids[0], clean_tags)
    return ok(
        f"已为 {ids[0]} 设置 {len(clean_tags)} 个标签" if clean_tags
        else f"已清空 {ids[0]} 的标签",
        {"tag_ids": clean_tags},
    )


# ------------------------------------------------------------------ 批量：追加 / 移除
def add_tags(question_ids: list[str], tag_ids: list[str]) -> ServiceResult:
    qids, problem = _questions_guard(question_ids)
    if problem:
        return problem
    tids, problem = _tags_guard(tag_ids)
    if problem:
        return problem

    existing = tag_repo.tags_for_questions(qids)
    overflow = [
        qid for qid in qids
        if len({t["tag_id"] for t in existing.get(qid, [])} | set(tids))
        > MAX_TAGS_PER_QUESTION
    ]
    if overflow:
        return fail(
            f"{overflow[0]} 等 {len(overflow)} 道题加完会超过 "
            f"{MAX_TAGS_PER_QUESTION} 个标签，请先移除几个"
        )

    added = tag_repo.add_question_tags(qids, tids)
    return ok(
        f"已给 {len(qids)} 道题追加 {len(tids)} 个标签（新增 {added} 处关联）",
        {"added": added},
    )


def remove_tags(question_ids: list[str], tag_ids: list[str]) -> ServiceResult:
    qids, problem = _questions_guard(question_ids)
    if problem:
        return problem
    tids, problem = _tags_guard(tag_ids)
    if problem:
        return problem
    removed = tag_repo.remove_question_tags(qids, tids)
    return ok(
        f"已从 {len(qids)} 道题移除 {len(tids)} 个标签（解绑 {removed} 处关联）",
        {"removed": removed},
    )
