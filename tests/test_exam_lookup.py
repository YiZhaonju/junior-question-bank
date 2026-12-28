"""试卷多关键词同义词查找、发 Gemini 前批量文件预查重与 AI 待审核撞库预警测试。"""
from __future__ import annotations

import io
import zipfile

from PIL import Image
from streamlit.testing.v1 import AppTest


def _make_mini_question_zip(exam_name: str, short_name: str = "", subject: str = "数学") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        q_md = (
            "=== 试卷信息 ===\n"
            f"来源名称：{exam_name}\n"
            + (f"来源简称：{short_name}\n" if short_name else "")
            + f"学科：{subject}\n\n"
            "=== 第 1 题 ===\n"
            "题型：选择题\n难度：2\n标签：全等三角形\n图片：images/q_001.png\n"
            "【题干】\n1. 测试题目\n=== 结束 ===\n"
        )
        zf.writestr("questions.md", q_md)
        ib = io.BytesIO()
        Image.new("RGB", (240, 90), (255, 255, 255)).save(ib, format="PNG")
        zf.writestr("images/q_001.png", ib.getvalue())
    return buf.getvalue()


def test_multi_keyword_and_synonym_exam_search(db):
    from app.repositories import answer_repo, source_repo
    from app.services import ai_split_service, exam_lookup_service, question_service
    from tests.helpers import seed_question

    # 1. 构造两份同区同年同年级但不同学科的正式试卷 + 一份学校月考卷
    q_math_1, sid_gulou_math = seed_question(
        "2025-2026学年江苏省南京市鼓楼区八年级（上）期末数学试卷.pdf", "鼓楼数学题1"
    )
    source_repo.update_source(sid_gulou_math, short_name="2025鼓楼期末", import_mode="ai_split")
    question_service.update_question(q_math_1, {"subject_id": "math", "source_question_no": 1})
    answer_repo.save_answer(q_math_1, answer_text="A", review_status="confirmed")

    q_phy_1, sid_gulou_phy = seed_question(
        "2025-2026学年江苏省南京市鼓楼区八年级（上）期末物理试卷.pdf", "鼓楼物理题1"
    )
    source_repo.update_source(sid_gulou_phy, short_name="2025鼓楼期末", import_mode="ai_split")
    question_service.update_question(q_phy_1, {"subject_id": "physics", "source_question_no": 1})

    q_dw_1, sid_dongwai = seed_question(
        "2025-2026学年江苏省南京市江宁区东山外国语学校八年级（上）月考数学试卷（12月份）.pdf", "东外月考题1"
    )
    source_repo.update_source(sid_dongwai, short_name="2025东外八上12月考", import_mode="ai_split")
    question_service.update_question(q_dw_1, {"subject_id": "math", "source_question_no": 1})

    # 2. 构造一份尚在 AI 待审核区、未正式入库的试卷
    z_bytes = _make_mini_question_zip(
        "2025-2026学年江苏省南京市联合体九年级（上）期末数学试卷",
        short_name="2025联合体九上期末",
        subject="数学",
    )
    b_res = ai_split_service.create_new_exam_batch(z_bytes, "联合体九上_题目包.zip")
    assert b_res.ok

    # 多词乱序 + 年级/学年同义词搜索（"25-26" 命中 "2025-2026"，"初二上" 命中 "八年级（上）"）
    hits_math = exam_lookup_service.search_all_exams("25-26 鼓楼 初二上 数学")
    hit_sids = {h.get("source_id") for h in hits_math}
    assert sid_gulou_math in hit_sids
    assert sid_gulou_phy not in hit_sids
    math_row = next(h for h in hits_math if h.get("source_id") == sid_gulou_math)
    assert int(math_row["question_count"]) >= 1
    assert int(math_row["answered_count"]) >= 1

    # 学校简称搜索（"东外 初二 12月" 命中 "东山外国语学校八年级（上）...（12月份）"）
    hits_dw = exam_lookup_service.search_all_exams("东外 初二 12月")
    assert any(h.get("source_id") == sid_dongwai for h in hits_dw)

    # 待审核区未入库试卷也能被检索到（防止重复拆解已在待审核队列里的试卷）
    hits_pending = exam_lookup_service.search_all_exams("联合体 初三上 期末")
    assert any(
        h.get("record_kind") == "pending_ai_batch" and "联合体" in h.get("name", "")
        for h in hits_pending
    )


def test_batch_precheck_exact_similar_pending_and_distinct_exams(db):
    from app.repositories import source_repo
    from app.services import ai_split_service, exam_lookup_service, import_service, question_service
    from tests.helpers import make_questions_pdf, seed_question

    # 导入一份真实 PDF（用于测试文件内容 SHA-256 完全相同时即使改了怪名也能 100% 检出）
    raw_pdf = make_questions_pdf(count=2)
    imp = import_service.import_exam_pdf("single_q", raw_pdf, "2025-2026玄武区八年级（上）期中数学原卷.pdf")
    assert imp.ok

    # 正式题库已入库试卷
    q_gl, sid_gl = seed_question(
        "2025-2026学年江苏省南京市鼓楼区七年级（上）期末数学试卷.pdf", "鼓楼七上数学1"
    )
    source_repo.update_source(sid_gl, short_name="2025鼓楼七上期末", import_mode="ai_split")
    question_service.update_question(q_gl, {"subject_id": "math", "source_question_no": 1})

    q_shuren, sid_shuren = seed_question(
        "2025-2026学年江苏省南京师大附中树人学校八年级（上）月考数学试卷（12月份）.pdf", "树人八上月考1"
    )
    source_repo.update_source(sid_shuren, short_name="2025树人八上12月考", import_mode="ai_split")
    question_service.update_question(q_shuren, {"subject_id": "math", "source_question_no": 1})

    # 待审核区试卷
    z_pending = _make_mini_question_zip(
        "2025-2026学年江苏省南京市秦淮区八年级（上）期末物理试卷",
        short_name="2025秦淮八上期末",
        subject="物理",
    )
    assert ai_split_service.create_new_exam_batch(z_pending, "秦淮物理_题目包.zip").ok

    results = exam_lookup_service.precheck_candidate_exams([
        # 1) 同文件字节改名 -> exact_imported / pending_review（PDF 尚未确认入库题目则为 pending_review，若有题则 exact）
        {"filename": "微信群转发扫描卷_09.pdf", "data": raw_pdf},
        # 2) 完全同名已入库试卷 -> exact_imported
        {"filename": "2025-2026学年江苏省南京市鼓楼区七年级（上）期末数学试卷.pdf"},
        # 3) 同卷异名（25-26 + 初一上 + 南京鼓楼 + 数学期末） -> similar_imported
        {"filename": "【精品真题】南京鼓楼25-26初一上数学期末试卷(学生版).pdf"},
        # 4) 学校简称同卷异名（树人 + 八上 + 12月考） -> similar_imported
        {"filename": "2025-2026南师附中树人初二上12月月考数学真题.pdf"},
        # 5) 命中待审核区试卷 -> pending_review
        {"filename": "南京秦淮区25-26八上物理期末卷.pdf"},
        # 6) 不同年份（2024-2025 vs 2025-2026） -> 必须判为 new，绝不误报重复！
        {"filename": "2024-2025学年江苏省南京市鼓楼区七年级（上）期末数学试卷.pdf"},
        # 7) 同区但加了具体学校（鼓楼区求真中学 vs 鼓楼区统考）且不同学科（物理 vs 数学） -> 必须判为 new！
        {"filename": "2025-2026学年江苏省南京市鼓楼区求真中学七年级（上）期末数学试卷.pdf"},
        {"filename": "2025-2026学年江苏省南京市鼓楼区七年级（上）期末物理试卷.pdf"},
    ])

    by_name = {r["filename"]: r for r in results}
    assert by_name["微信群转发扫描卷_09.pdf"]["status"] in ("exact_imported", "pending_review")
    assert by_name["2025-2026学年江苏省南京市鼓楼区七年级（上）期末数学试卷.pdf"]["status"] == "exact_imported"
    assert by_name["【精品真题】南京鼓楼25-26初一上数学期末试卷(学生版).pdf"]["status"] == "similar_imported"
    assert sid_gl in {m["source_id"] for m in by_name["【精品真题】南京鼓楼25-26初一上数学期末试卷(学生版).pdf"]["matches"]}
    assert by_name["2025-2026南师附中树人初二上12月月考数学真题.pdf"]["status"] == "similar_imported"
    assert sid_shuren in {m["source_id"] for m in by_name["2025-2026南师附中树人初二上12月月考数学真题.pdf"]["matches"]}
    assert by_name["南京秦淮区25-26八上物理期末卷.pdf"]["status"] == "pending_review"

    assert by_name["2024-2025学年江苏省南京市鼓楼区七年级（上）期末数学试卷.pdf"]["status"] == "new"
    assert by_name["2025-2026学年江苏省南京市鼓楼区求真中学七年级（上）期末数学试卷.pdf"]["status"] == "new"
    assert by_name["2025-2026学年江苏省南京市鼓楼区七年级（上）期末物理试卷.pdf"]["status"] == "new"


def test_ai_import_page_lookup_and_collision_warning_ui(db):
    from pathlib import Path
    from app.repositories import source_repo
    from app.services import ai_split_service, question_service
    from tests.helpers import seed_question

    q_exist, sid_exist = seed_question(
        "2025-2026学年江苏省南京市建邺区八年级（上）期末数学试卷.pdf", "建邺八上数学题1"
    )
    source_repo.update_source(sid_exist, short_name="2025建邺期末", import_mode="ai_split")
    question_service.update_question(q_exist, {"subject_id": "math", "source_question_no": 1})

    # 上传一份同卷异名的拆解包进入待审核区，页面应自动给出撞库提醒
    dup_zip = _make_mini_question_zip(
        "南京建邺25-26初二上期末数学真题",
        short_name="2025建邺期末",
        subject="数学",
    )
    b_res = ai_split_service.create_new_exam_batch(dup_zip, "建邺初二_题目包.zip")
    assert b_res.ok
    bid = b_res.data["batch_id"]

    root = Path(__file__).resolve().parents[1]
    script = (
        "import sys\n"
        f"sys.path.insert(0, r'{root}')\n"
        "import streamlit as st\n"
        f"st.session_state['ai_active_batch_id'] = '{bid}'\n"
        "from app.modules.ai_import.page import render\n"
        "render()\n"
    )
    at = AppTest.from_string(script, default_timeout=120)
    at.run()
    assert not at.exception, [str(e.value) for e in at.exception]

    # 在 AI 拆解导入页顶部的「试卷查找与查重」搜索框输入多词查找
    at.text_input(key="ai_lookup_kw").set_value("建邺 初二上 数学").run()
    assert not at.exception, [str(e.value) for e in at.exception]

    # 页面上应渲染出针对待审核批次撞库的 warning 提示
    all_warnings = " ".join(str(w.value) for w in at.warning)
    assert "建邺区八年级（上）期末数学试卷" in all_warnings
