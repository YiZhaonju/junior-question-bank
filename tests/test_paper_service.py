"""手动组卷与紧凑版 PDF 导出测试（覆盖练习模式、标准试卷模式、原题+解析答案版、页眉页脚）。"""
from __future__ import annotations

import pymupdf

from app.repositories import page_repo, paper_repo
from app.services import (
    answer_service,
    import_service,
    paper_pdf_service,
    paper_service,
    question_service,
)
from tests.helpers import make_pdf


def _seed_questions(types: list[str]) -> list[str]:
    imported = import_service.import_pdf(make_pdf(pages=1), "组卷素材.pdf")
    assert imported.ok
    pid = page_repo.list_pages(imported.data["source_id"])[0]["page_id"]
    ids: list[str] = []
    for idx, qtype in enumerate(types, start=1):
        res = question_service.create_question(
            {"subject_id": "math", "question_type": qtype, "source_question_no": idx},
            [{"page_id": pid, "x0": 50, "y0": 60, "x1": 500, "y1": 240}],
        )
        assert res.ok, res.message
        ids.append(res.data["question_id"])
    return ids


def _pdf_text(path: str) -> str:
    with pymupdf.open(path) as doc:
        return "\n".join(page.get_text() for page in doc)


def test_manual_add_preserves_selection_order(db):
    ids = _seed_questions(["answer", "choice", "fill"])
    paper_id = paper_service.create("练习顺排卷", paper_mode="practice").data["paper_id"]
    res = paper_service.add_questions(paper_id, ids)
    assert res.ok and res.data["added"] == 3

    # 练习模式下保持用户勾选顺序，不擅自重排
    detail = paper_service.detail(paper_id)
    assert [i["question_id"] for i in detail["items"]] == ids

    # 重复添加自动跳过
    again = paper_service.add_questions(paper_id, ids)
    assert again.ok and again.data["added"] == 0


def test_sort_items_by_type_and_move(db):
    ids = _seed_questions(["answer", "choice", "fill"])
    paper_id = paper_service.create("标准排序卷", paper_mode="exam").data["paper_id"]
    paper_service.add_questions(paper_id, ids)

    assert paper_service.sort_items_by_type(paper_id).ok
    items = paper_repo.list_items(paper_id)
    assert [i["question"]["question_type"] for i in items] == ["choice", "fill", "answer"]

    assert paper_service.move_item(paper_id, items[1]["item_id"], -1).ok
    moved = paper_repo.list_items(paper_id)
    assert [i["question"]["question_type"] for i in moved] == ["fill", "choice", "answer"]


def test_practice_vs_exam_pdf_and_answer_pdf(db):
    ids = _seed_questions(["answer", "choice"])
    answer_service.save_text(ids[0], "解：x = 42")
    answer_service.save_text(ids[1], "B")

    paper_id = paper_service.create("双模式测试卷", paper_mode="practice").data["paper_id"]
    paper_service.add_questions(paper_id, ids)

    # 1) 练习模式学生版：不含大题标题、绝不泄露答案
    stu_prac = paper_pdf_service.generate(paper_id, "student")
    assert stu_prac.ok, stu_prac.message
    txt_prac = _pdf_text(stu_prac.data["path"])
    assert "练习卷" in txt_prac
    assert "一、选择题" not in txt_prac
    assert "x = 42" not in txt_prac

    # 2) 切换为标准试卷模式：自动分「一、选择题」「二、解答题」
    paper_service.set_paper_mode(paper_id, "exam")
    stu_exam = paper_pdf_service.generate(paper_id, "student")
    assert stu_exam.ok, stu_exam.message
    txt_exam = _pdf_text(stu_exam.data["path"])
    assert "一、选择题" in txt_exam
    assert "二、解答题" in txt_exam
    assert "x = 42" not in txt_exam

    # 3) 答案解析版：包含原题编号与答案解析
    ans_pdf = paper_pdf_service.generate(paper_id, "answer")
    assert ans_pdf.ok, ans_pdf.message
    txt_ans = _pdf_text(ans_pdf.data["path"])
    assert "x = 42" in txt_ans
    assert "【答案与解析】" in txt_ans


def test_custom_header_footer_tokens(db):
    ids = _seed_questions(["choice"])
    paper_id = paper_service.create("页眉卷").data["paper_id"]
    paper_service.add_questions(paper_id, ids)
    assert paper_service.set_header_footer(
        paper_id, "{卷名} · {日期} · {版本}", "内部练习 第 {页码} 页"
    ).ok

    res = paper_pdf_service.generate(paper_id, "student")
    assert res.ok
    txt = _pdf_text(res.data["path"])
    assert "页眉卷" in txt
    assert "学生版" in txt
    assert "内部练习 第 1 页" in txt
    assert txt.count("第 1 页") == 1


def test_summarize_source_name_and_pdf_question_source_label(db):
    from app.repositories import source_repo
    from app.utils.source_label import summarize_source_name

    assert (
        summarize_source_name("2025-2026学年江苏省南京市鼓楼区八年级（上）期中数学试卷")
        == "2025鼓楼期中"
    )
    assert (
        summarize_source_name("2025-2026学年江苏省南京市玄武区八年级（上）期末物理试卷")
        == "2025玄武期末"
    )
    assert (
        summarize_source_name("2025-2026学年江苏省南京市联合体八年级（上）期末数学试卷")
        == "2025联合体期末"
    )
    assert (
        summarize_source_name("2025-2026学年江苏省南京市秦淮区钟英中学八年级（上）期末数学试卷")
        == "2025秦淮钟英期末"
    )

    imported = import_service.import_pdf(
        make_pdf(pages=1),
        "2025-2026学年江苏省南京市鼓楼区八年级（上）期中数学试卷.pdf",
    )
    assert imported.ok
    sid = imported.data["source_id"]
    src = source_repo.get_source(sid)
    assert src["short_name"] == "2025鼓楼期中"

    pid_page = page_repo.list_pages(sid)[0]["page_id"]
    q_res = question_service.create_question(
        {"subject_id": "math", "question_type": "choice", "source_question_no": 1},
        [{"page_id": pid_page, "x0": 50, "y0": 60, "x1": 500, "y1": 220}],
    )
    assert q_res.ok
    qid = q_res.data["question_id"]
    answer_service.save_text(qid, "A")

    paper_id = paper_service.create("来源小字测试卷", paper_mode="practice").data["paper_id"]
    paper_service.add_questions(paper_id, [qid])

    stu_res = paper_pdf_service.generate(paper_id, "student")
    ans_res = paper_pdf_service.generate(paper_id, "answer")
    assert stu_res.ok and ans_res.ok
    assert "2025鼓楼期中" in _pdf_text(stu_res.data["path"])
    assert "2025鼓楼期中" in _pdf_text(ans_res.data["path"])

    # 支持手工自定义来源简称并同步到试卷，也支持关闭来源小字显示
    assert import_service.rename_source(sid, src["name"], short_name="25鼓楼八上").ok
    assert source_repo.get_source(sid)["short_name"] == "25鼓楼八上"
    assert paper_service.refresh_snapshot(paper_id).ok
    stu_res2 = paper_pdf_service.generate(paper_id, "student")
    assert stu_res2.ok
    assert "25鼓楼八上" in _pdf_text(stu_res2.data["path"])

    assert paper_service.set_show_question_source(paper_id, False).ok
    stu_res3 = paper_pdf_service.generate(paper_id, "student")
    assert stu_res3.ok
    assert "25鼓楼八上" not in _pdf_text(stu_res3.data["path"])


def test_student_pdf_per_type_answer_space_and_physics_safeguard(db, monkeypatch):
    """验证学生版 PDF 分题型作答留空：解答/计算留足空间，物理实验填空与作图只留小间距，且支持全局开关。"""
    import app.config.settings as settings_mod
    from app.config.defaults import DEFAULT_CONFIG

    pdf_cfg = dict(DEFAULT_CONFIG["pdf"])
    # 1. 基础分题型留空规则
    assert paper_pdf_service.resolve_student_answer_space_mm({"question_type": "choice"}, pdf_cfg) <= 6
    assert paper_pdf_service.resolve_student_answer_space_mm({"question_type": "fill"}, pdf_cfg) <= 6
    assert paper_pdf_service.resolve_student_answer_space_mm({"question_type": "drawing"}, pdf_cfg) <= 12
    assert paper_pdf_service.resolve_student_answer_space_mm({"question_type": "experiment"}, pdf_cfg) <= 15
    assert paper_pdf_service.resolve_student_answer_space_mm({"question_type": "calculation", "subject_id": "physics"}, pdf_cfg) >= 50
    assert paper_pdf_service.resolve_student_answer_space_mm({"question_type": "answer", "subject_id": "math"}, pdf_cfg) >= 50
    assert paper_pdf_service.resolve_student_answer_space_mm({"question_type": "comprehensive"}, pdf_cfg) >= 60

    # 2. 物理旧题防误留大空：标为 answer 但题干是实验填空或作图题时，自动回落为小间距
    phys_exp_as_ans = {
        "subject_id": "physics",
        "question_type": "answer",
        "question_text": "31. 实验小组探究平面镜成像特点：（1）用玻璃板代替平面镜目的是________；（2）像与物大小________。",
    }
    assert paper_pdf_service.resolve_student_answer_space_mm(phys_exp_as_ans, pdf_cfg) <= 15

    phys_draw_as_ans = {
        "subject_id": "physics",
        "question_type": "answer",
        "question_text": "27. 按要求作图：（1）请在图中画出入射光线经平面镜反射后的反射光线光路图。",
    }
    assert paper_pdf_service.resolve_student_answer_space_mm(phys_draw_as_ans, pdf_cfg) <= 12

    phys_calc_as_ans = {
        "subject_id": "physics",
        "question_type": "answer",
        "question_text": "28. 一辆汽车在平直公路上以 20 m/s 匀速行驶 5 min，求汽车行驶的路程是多少？",
    }
    assert paper_pdf_service.resolve_student_answer_space_mm(phys_calc_as_ans, pdf_cfg) >= 50

    # 3. 真实 PDF 导出页数验证：4 道解答/计算题应比 4 道物理实验题占用更多页面（有留白）
    exp_ids = _seed_questions(["experiment", "experiment", "experiment", "experiment"])
    calc_ids = _seed_questions(["calculation", "answer", "calculation", "answer"])

    p_exp = paper_service.create("物理实验卷").data["paper_id"]
    paper_service.add_questions(p_exp, exp_ids)
    r_exp = paper_pdf_service.generate(p_exp, "student")
    assert r_exp.ok

    p_calc = paper_service.create("计算解答卷").data["paper_id"]
    paper_service.add_questions(p_calc, calc_ids)
    r_calc = paper_pdf_service.generate(p_calc, "student")
    assert r_calc.ok

    with pymupdf.open(r_exp.data["path"]) as d_exp, pymupdf.open(r_calc.data["path"]) as d_calc:
        exp_pages = d_exp.page_count
        calc_pages = d_calc.page_count
        assert calc_pages > exp_pages

    # 4. 关闭总开关后恢复紧凑排版（页数应明显少于留空版）
    compact_cfg = settings_mod.deep_merge(DEFAULT_CONFIG, {"pdf": {"enable_answer_space": False}})
    monkeypatch.setattr(paper_pdf_service, "get_settings", lambda force=False: compact_cfg)
    r_calc_compact = paper_pdf_service.generate(p_calc, "student")
    assert r_calc_compact.ok
    with pymupdf.open(r_calc_compact.data["path"]) as d_compact:
        assert d_compact.page_count < calc_pages
        assert d_compact.page_count <= exp_pages

