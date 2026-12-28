"""答案解析测试。

核心是两条：把常见的答案册写法拆对，以及不把正文里的数字误当题号。
"""
from __future__ import annotations

import pytest

from app.services.answer_parser import parse_answer_block, parse_report


# ------------------------------------------------------------------ 正常写法
@pytest.mark.parametrize(
    "text,expected",
    [
        ("1-5 BCADB", {1: "B", 2: "C", 3: "A", 4: "D", 5: "B"}),
        ("1~5：√×√×√", {1: "√", 2: "×", 3: "√", 4: "×", 5: "√"}),
        ("1至3 对错对", {1: "对", 2: "错", 3: "对"}),
        ("1.B 2.C 3.A 4.D 5.B", {1: "B", 2: "C", 3: "A", 4: "D", 5: "B"}),
        ("1、A\n2、B\n3、C", {1: "A", 2: "B", 3: "C"}),
        ("1) A 2) B", {1: "A", 2: "B"}),
        ("（1）A （2）B （3）C", {1: "A", 2: "B", 3: "C"}),
        ("(1) A (2) B", {1: "A", 2: "B"}),
    ],
)
def test_common_formats(text, expected):
    assert parse_answer_block(text) == expected


def test_multiline_solution_answers():
    text = "1. 解：由题意得 x=3，所以最小值为 -1。\n2. 答案 42"
    assert parse_answer_block(text) == {
        1: "解：由题意得 x=3，所以最小值为 -1。",
        2: "答案 42",
    }


def test_range_and_individual_mixed():
    text = "1-3 ABC\n4. D\n5、E"
    assert parse_answer_block(text) == {1: "A", 2: "B", 3: "C", 4: "D", 5: "E"}


# ------------------------------------------------------------------ 防误判
def test_decimal_is_not_question_number():
    """「3.5 米」不是第 3 题。"""
    assert parse_answer_block("The length is 3.5 meters in total.") == {}


def test_number_with_space_after_dot_is_valid():
    """「2. 12」是合法答案，不能因为点号后面是数字就跳过。"""
    assert parse_answer_block("1. x=3\n2. 12") == {1: "x=3", 2: "12"}


def test_subquestion_parens_are_not_question_numbers():
    """大题下的小问不能被当成题号，否则一道题会被拆成好几道。"""
    text = "1. 第一题\n(1) 小问 a\n(2) 小问 b\n2. 第二题"
    parsed = parse_answer_block(text)
    assert set(parsed) == {1, 2}
    assert "(1) 小问 a" in parsed[1]


def test_parens_are_used_when_no_dotted_style():
    """整段都用括号编号时，括号就是题号。"""
    assert parse_answer_block("(1) A (2) B (3) C") == {1: "A", 2: "B", 3: "C"}


def test_range_length_mismatch_is_reported_not_guessed():
    report = parse_report("1-5 BCAD 6. A")
    assert report["items"][0]["number"] == 6
    assert any("跨度" in w for w in report["warnings"])


def test_empty_and_meaningless_text_warns():
    report = parse_report("没有题号的一段话")
    assert report["items"] == []
    assert any("没有识别出任何题号" in w for w in report["warnings"])


def test_blank_text_returns_nothing_quietly():
    assert parse_answer_block("") == {}
    assert parse_report("   ")["items"] == []


# ------------------------------------------------------------------ 细节
def test_duplicate_number_keeps_first_and_flags():
    report = parse_report("1、A\n1、B")
    numbers = [item["number"] for item in report["items"]]
    assert numbers == [1, 1]
    assert report["items"][0]["duplicate"] is False
    assert report["items"][1]["duplicate"] is True
    assert parse_answer_block("1、A\n1、B") == {1: "A"}


def test_huge_number_is_ignored():
    """页码、年份这类大数字不该被当成题号。"""
    assert parse_answer_block("2024. 年度总结") == {}


def test_long_answer_is_truncated():
    long_text = "1. " + "解" * 900
    parsed = parse_answer_block(long_text)
    assert parsed[1].endswith("…")
    assert len(parsed[1]) <= 601
