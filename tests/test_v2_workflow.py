"""V2 核心业务流程端到端回归测试：
1. 画布框选与序号自动顺延规则（删单框、删整题、空白新建顺延、并入上一题、双击改号顺延）；
2. 三种 PDF 导入情况（仅题目、同页/跨页题答同卷、题答双文件分册）与规则2人工确认前不入库验证；
3. 孤立答案框拦截与强制忽略入库；
4. 重置清空题库（自动备份保护 + 清理干净）。
"""
from __future__ import annotations

import pymupdf

from app.repositories import answer_repo, question_repo
from app.services import (
    backup_service,
    box_ops,
    import_service,
    paper_pdf_service,
    paper_service,
    workbench_service,
)


def _build_pdf(pages_spec: list[list[tuple[float, float, str, float]]]) -> bytes:
    doc = pymupdf.open()
    for lines in pages_spec:
        page = doc.new_page(width=595, height=842)
        for x, y, text, size in lines:
            has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in text)
            page.insert_text(
                (x, y), text, fontsize=size, fontname="china-s" if has_cjk else "helv"
            )
    raw = doc.tobytes()
    doc.close()
    return raw


def test_box_ops_all_numbering_rules():
    initial = [
        {"id": "q1", "side": "q", "page_id": "P1", "page_number": 1, "x0": 50, "y0": 80, "x1": 500, "y1": 130, "qno": 1},
        {"id": "q2_extra", "side": "q", "page_id": "P1", "page_number": 1, "x0": 50, "y0": 140, "x1": 500, "y1": 170, "qno": 2},
        {"id": "q3", "side": "q", "page_id": "P1", "page_number": 1, "x0": 50, "y0": 190, "x1": 500, "y1": 240, "qno": 3},
        {"id": "q4", "side": "q", "page_id": "P1", "page_number": 1, "x0": 50, "y0": 260, "x1": 500, "y1": 310, "qno": 4},
        {"id": "a1", "side": "a", "page_id": "P2", "page_number": 2, "x0": 50, "y0": 80, "x1": 500, "y1": 120, "qno": 1},
        {"id": "a2", "side": "a", "page_id": "P2", "page_number": 2, "x0": 50, "y0": 140, "x1": 500, "y1": 180, "qno": 2},
        {"id": "a3", "side": "a", "page_id": "P2", "page_number": 2, "x0": 50, "y0": 200, "x1": 500, "y1": 240, "qno": 3},
    ]

    # 1. 删除误识别多出的单框 q2_extra -> 仅题目侧后续 -1，立即与答案侧 1,2,3 对齐
    b1 = box_ops.delete_single_box(initial, "q2_extra")
    assert [(b["id"], b["qno"]) for b in b1 if b["side"] == "q"] == [
        ("q1", 1), ("q3", 2), ("q4", 3)
    ]
    assert [(b["id"], b["qno"]) for b in b1 if b["side"] == "a"] == [
        ("a1", 1), ("a2", 2), ("a3", 3)
    ]

    # 2. 删除整道第 2 题 -> q3 与 a2 同时删除，双侧第 3 题自动顺延为第 2 题
    b2 = box_ops.delete_whole_question(b1, 2)
    assert [(b["id"], b["qno"]) for b in b2] == [
        ("q1", 1), ("q4", 2), ("a1", 1), ("a3", 2)
    ]

    # 3. 空白插入新框并按 M 并入上一题（多块同题号）
    b3, nid = box_ops.insert_box_by_order(
        b2, {"side": "q", "page_id": "P1", "page_number": 1, "x0": 50, "y0": 150, "x1": 500, "y1": 180}
    )
    assert {b["id"]: b["qno"] for b in b3 if b["side"] == "q"} == {"q1": 1, nid: 2, "q4": 3}
    b4 = box_ops.merge_with_previous(b3, nid)
    assert {b["id"]: b["qno"] for b in b4 if b["side"] == "q"} == {"q1": 1, nid: 1, "q4": 2}

    # 删除多区域题的其中一个子框 nid -> q1 仍在，q4 保持为 2 不误减
    b5 = box_ops.delete_single_box(b4, nid)
    assert {b["id"]: b["qno"] for b in b5 if b["side"] == "q"} == {"q1": 1, "q4": 2}

    # 4. 双击改号顺延 vs 仅改此框
    b6 = box_ops.renumber_box(b5, "a1", 10, cascade=True)
    assert [(b["id"], b["qno"]) for b in b6 if b["side"] == "a"] == [("a1", 10), ("a3", 11)]
    b7 = box_ops.renumber_box(b6, "a1", 1, cascade=False)
    assert [(b["id"], b["qno"]) for b in b7 if b["side"] == "a"] == [("a1", 1), ("a3", 11)]


def test_midpage_answer_split_and_orphan_answer_guard(db):
    """同页上半部分为题目、下半部分出现「参考答案」标题时应精准上下切开。"""
    pdf = _build_pdf([
        [
            (60, 100, "1. Question one stem", 11),
            (60, 200, "2. Question two stem", 11),
            (220, 420, "参考答案与试题解析", 14),
            (60, 480, "1. Solution for one", 11),
            (60, 560, "2. Solution for two", 11),
            (60, 640, "3. Extra orphan answer", 11),
        ]
    ])
    imp = import_service.import_exam_pdf("single_qa", pdf, "同页分界卷.pdf")
    assert imp.ok, imp.message
    sid = imp.data["source_id"]

    # 规则2：人工确认前正式题库没有写入该卷题目
    assert question_repo.count_questions(source_id=sid) == 0

    plan = workbench_service.load_or_analyze(sid).data
    assert plan["summary"]["question_count"] == 2
    assert plan["summary"]["orphan_anos"] == [3]

    # 默认拦截孤立答案框，防误丢答案
    blocked = workbench_service.commit_plan(sid, plan["boxes"], ignore_orphan_answers=False)
    assert not blocked.ok and "孤立答案框" in blocked.message

    # 用户确认忽略孤立答案后可正常入库
    ok_res = workbench_service.commit_plan(sid, plan["boxes"], ignore_orphan_answers=True)
    assert ok_res.ok, ok_res.message
    qs = question_repo.list_questions(source_id=sid)
    assert len(qs) == 2
    assert qs[0]["source_name"] == "同页分界卷"
    assert answer_repo.get_answer(qs[0]["question_id"])["review_status"] == "confirmed"

    # 立即加入练习卷导出答案版 PDF，无需任何二次答案确认即可印出答案图
    pid = paper_service.create("即刻出卷").data["paper_id"]
    paper_service.add_questions(pid, [q["question_id"] for q in qs])
    ans_pdf = paper_pdf_service.generate(pid, "answer")
    assert ans_pdf.ok, ans_pdf.message


def test_reset_question_bank_backs_up_and_wipes_clean(db):
    res = backup_service.reset_question_bank(create_pre_backup=True)
    assert res.ok, res.message
    assert res.data["backup_path"]
    assert question_repo.count_questions() == 0
    assert len(import_service.list_sources_with_stats()) == 0


def test_multimodule_paired_handout_skips_knowledge_and_aligns_modules(db):
    """多模块学生版+教师版配对导入：自动跳过知识梳理页与双虚线知识框，跨模块顺延对齐且不误判公式右括号。"""
    student_pdf = _build_pdf([
        # 第1页：纯知识梳理（无题目特征词）
        [
            (385, 45, "关注数学公众号", 9),
            (56, 90, "【模块一】点的坐标", 11),
            (56, 110, "----------------------------------------", 10),
            (62, 160, "4. 点到原点的距离公式", 10.5),
            (62, 240, "7．平行于x轴的直线上的点纵坐标相等；", 10.5),
            (285, 775, "1 / 4", 9),
        ],
        # 第2页：模块一正式练习 1~2（含模拟公式拆出的右括号片段）
        [
            (385, 45, "关注数学公众号", 9),
            (56, 80, "1．已知点 P(2, -3)，求点 P 到 x 轴的距离（ ）", 11),
            (56, 110, "A．2   B．3   C．5   D．1", 10.5),
            (56, 170, "2．若点 C(-3, k) 与 D(4, 3k-", 11),
            (185, 170, "7)", 11),
            (205, 170, "满足条件，求 k 的值．", 11),
            (285, 775, "2 / 4", 9),
        ],
        # 第3页：模块二双虚线知识框 + 底部第1题
        [
            (385, 45, "关注数学公众号", 9),
            (56, 65, "【模块二】点的几何变换", 11),
            (56, 85, "----------------------------------------", 10),
            (56, 115, "1．对称点的坐标特征", 10.5),
            (56, 160, "2. 旋转90度模型", 10.5),
            (56, 210, "----------------------------------------", 10),
            (56, 250, "1．如图，将点 A(1, 0) 平移后求坐标（ ）", 11),
            (56, 280, "A．1   B．2   C．3   D．4", 10.5),
            (285, 775, "3 / 4", 9),
        ],
        # 第4页：模块二第2题 + 同页重启【模块三】第1~2题
        [
            (385, 45, "关注数学公众号", 9),
            (56, 70, "2．已知正方形顶点 A(-2, 1)，求点 B 坐标．", 11),
            (56, 360, "【模块三】坐标系与翻折", 11),
            (56, 380, "----------------------------------------", 10),
            (56, 420, "1．如图，在直角三角形 ABC 中，求 AC 长．", 11),
            (56, 540, "2．如图，已知点 B(0, 3)，求翻折后坐标．", 11),
            (285, 775, "4 / 4", 9),
        ],
    ])

    teacher_pdf = _build_pdf([
        [
            (385, 45, "关注数学公众号", 9),
            (56, 90, "【模块一】点的坐标", 11),
            (56, 110, "----------------------------------------", 10),
            (56, 140, "1．【解答】解：距离为 3，故选 B．", 11),
            (56, 220, "2．【解答】解：由题意解得 k = 2．", 11),
            (285, 775, "1 / 3", 9),
        ],
        [
            (385, 45, "关注数学公众号", 9),
            (56, 65, "【模块二】点的几何变换", 11),
            (56, 85, "----------------------------------------", 10),
            (56, 120, "1．【解答】解：平移可得答案为 C．", 11),
            (56, 220, "2．【解答】解：作垂线全等可得 B 坐标．", 11),
            (285, 775, "2 / 3", 9),
        ],
        # 教师版即便将模块三笔误写成【模块四】，题号仍顺延为 5~6 与学生版精准对齐
        [
            (385, 45, "关注数学公众号", 9),
            (56, 65, "【模块四】坐标系与翻折", 11),
            (56, 85, "----------------------------------------", 10),
            (56, 120, "1．【解答】解：勾股定理得 AC = 5．", 11),
            (56, 220, "2．【解答】解：翻折对称得坐标．", 11),
            (285, 775, "3 / 3", 9),
        ],
    ])

    imp = import_service.import_exam_pdf(
        "pair_qa",
        student_pdf,
        "第七讲_平面直角坐标系.pdf",
        a_data=teacher_pdf,
        a_filename="第七讲_平面直角坐标系（教师版）.pdf",
    )
    assert imp.ok, imp.message
    plan = workbench_service.load_or_analyze(imp.data["source_id"]).data
    assert plan["summary"]["question_count"] == 6
    assert plan["summary"]["matched_count"] == 6
    assert plan["warnings"] == []


def test_pill_badge_examples_and_reprinted_stem_trimming(db):
    """验证讲义彩色胶囊例题/变式题号识别，以及题答同卷答案区重印题干自动剔除。"""
    # 1. 构造含蓝底[例1][例2]、绿底[变1]与课后巩固 1. 2. 的讲义 PDF
    doc = pymupdf.open()
    p1 = doc.new_page(width=595, height=842)
    p1.draw_rect(pymupdf.Rect(34, 150, 64, 165), color=None, fill=(0.0, 0.5, 0.8))
    p1.insert_text((54, 162), "1", fontsize=10.5)
    p1.insert_text((70, 162), "例题一：求温度计示数（ ）", fontsize=10.5, fontname="china-s")
    p1.draw_rect(pymupdf.Rect(34, 260, 64, 275), color=None, fill=(0.0, 0.75, 0.0))
    p1.insert_text((54, 272), "1", fontsize=10.5)
    p1.insert_text((70, 272), "变式一：两支水银温度计读数比较（ ）", fontsize=10.5, fontname="china-s")
    p1.draw_rect(pymupdf.Rect(34, 380, 65, 397), color=None, fill=(0.0, 0.5, 0.8))
    p1.draw_rect(pymupdf.Rect(65, 380, 205, 397), color=None, fill=(0.8, 0.92, 0.98))
    p1.insert_text((72, 393), "课后巩固", fontsize=10.5, fontname="china-s")
    p1.insert_text((40, 430), "1. 课后第一题题干（ ）", fontsize=10.5, fontname="china-s")
    p1.insert_text((40, 510), "2. 课后第二题题干（ ）", fontsize=10.5, fontname="china-s")
    badge_pdf = doc.tobytes()
    doc.close()

    imp_b = import_service.import_exam_pdf("single_q", badge_pdf, "物理讲义样本.pdf")
    assert imp_b.ok, imp_b.message
    plan_b = workbench_service.load_or_analyze(imp_b.data["source_id"]).data
    assert plan_b["summary"]["question_count"] == 4
    assert plan_b["warnings"] == []

    # 2. 构造无「参考答案」标题但第2页从1重启、且重印原题干后跟【答案】的同卷 PDF
    reprint_pdf = _build_pdf([
        [
            (54, 120, "1. 如图，已知 AB=AC，求证 BD=CE．", 11),
            (54, 220, "2. 已知等腰三角形两边为 4 和 8，求周长．", 11),
            (54, 320, "3. 在直角三角形中，求斜边长．", 11),
            (54, 420, "4. 如图，求角平分线交点角度．", 11),
        ],
        [
            (54, 120, "1. 如图，已知 AB=AC，求证 BD=CE．", 11),
            (54, 180, "【答案】证明见解析", 11),
            (54, 210, "【解析】由全等三角形判定定理可得．", 11),
            (54, 290, "2. 已知等腰三角形两边为 4 和 8，求周长．", 11),
            (54, 345, "【答案】20", 11),
            (54, 375, "【解析】由三边关系舍去 4+4=8，故周长为 20．", 11),
            (54, 450, "3. 在直角三角形中，求斜边长．", 11),
            (54, 505, "【答案】10", 11),
            (54, 580, "4. 如图，求角平分线交点角度．", 11),
            (54, 635, "【答案】125°", 11),
        ],
    ])
    imp_r = import_service.import_exam_pdf("single_qa", reprint_pdf, "月考重印题干卷.pdf")
    assert imp_r.ok, imp_r.message
    plan_r = workbench_service.load_or_analyze(imp_r.data["source_id"]).data
    assert plan_r["summary"]["question_count"] == 4
    assert plan_r["summary"]["matched_count"] == 4
    a1 = next(b for b in plan_r["boxes"] if b["side"] == "a" and b["qno"] == 1)
    # A1 顶边应从 y≈165..180 的【答案】行开始，跳过 y=120 的重印题干
    assert a1["y0"] > 155

