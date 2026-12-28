"""AI 拆解导入（客户端 Gemini 离线拆解包 + 300 DPI 公式/SVG 渲染 + 待审核入库）全链路测试。"""
from __future__ import annotations

import io
import zipfile

from PIL import Image, ImageDraw


def _make_png_bytes(text: str = "Q", size: tuple[int, int] = (420, 140)) -> bytes:
    img = Image.new("RGB", size, (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle((8, 8, size[0] - 8, size[1] - 8), outline=(30, 41, 59), width=2)
    draw.text((24, 48), text, fill=(15, 23, 42))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_math_and_dashed_svg_renderer_300dpi(tmp_path):
    from app.services.math_svg_renderer import (
        _expand_svg_dashed_elements,
        extract_svg_blocks,
        render_answer_card_png,
        render_svg_to_png,
    )

    raw = (
        "过点 $A$ 作 $AD \\perp BC$ 于点 $D$。\n"
        "$\\because \\angle B = 60^\\circ$，$AB = 4$，"
        "$\\therefore BD = \\frac{1}{2}AB = 2$，$x = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}$。\n"
        "$$\\begin{cases} x + y = 5 \\\\ 2x - y = 1 \\end{cases}$$\n"
        "<svg width='240' height='140' viewBox='0 0 240 140'>"
        "<polygon points='30,115 210,115 120,25' fill='none' stroke='#111' stroke-width='2'/>"
        "<line x1='120' y1='25' x2='120' y2='115' stroke='#dc2626' stroke-width='2' stroke-dasharray='6,4'/>"
        "<text x='115' y='132' font-size='12' fill='#dc2626'>D(辅助线)</text>"
        "</svg>"
    )
    clean_txt, svgs = extract_svg_blocks(raw)
    assert "<svg" not in clean_txt.lower()
    assert len(svgs) == 1

    # 验证虚线 <line> 被展开为多段 M ... L ... 的 <path>
    expanded = _expand_svg_dashed_elements(svgs[0])
    assert "<path" in expanded
    assert expanded.count("M ") >= 5

    card_p = render_answer_card_png(r"$8\sqrt{3}\text{ cm}^2$", clean_txt, tmp_path / "card.png", dpi=300)
    svg_p = render_svg_to_png(svgs[0], tmp_path / "aux_line.png", dpi=300)
    assert card_p is not None and card_p.exists() and card_p.stat().st_size > 2000
    assert svg_p is not None and svg_p.exists() and svg_p.stat().st_size > 1500


def test_new_exam_zip_pending_gate_provenance_and_partial_commit(db):
    """验证规则 2（先进待审核区、空选拒绝、部分确认不重导）与规则 3（AI生成 vs 原卷提取来源区分）。"""
    from app.config.paths import from_rel
    from app.repositories import answer_repo, question_repo, tag_repo
    from app.services import ai_split_service, paper_pdf_service, paper_service

    base_q_cnt = question_repo.count_questions()

    q_zip_buf = io.BytesIO()
    with zipfile.ZipFile(q_zip_buf, "w") as zf:
        zf.writestr(
            "questions.md",
            "试卷名称：初二数学期中压轴拆解卷\n"
            "学科：数学\n"
            "整卷标签：八上, 期中复习\n\n"
            "=== 第 1 题 ===\n"
            "题图：images/q_001.png\n"
            "题型：选择题\n"
            "难度：2\n"
            "标签：平面直角坐标系\n"
            "题干摘要：点 P(-2, 3) 所在的象限是\n"
            "=== 结束 ===\n\n"
            "=== 第 2 题 ===\n"
            "题图：images/q_002.png\n"
            "题型：解答题\n"
            "难度：4\n"
            "标签：全等三角形, 辅助线\n"
            "题干摘要：求三角形 ABC 的面积\n"
            "=== 结束 ===\n\n"
            "=== 第 3 题 ===\n"
            "题图：images/q_003.png\n"
            "题型：作图题\n"
            "难度：3\n"
            "标签：轴对称作图\n"
            "=== 结束 ===\n",
        )
        zf.writestr("images/q_001.png", _make_png_bytes("Q1"))
        zf.writestr("images/q_002.png", _make_png_bytes("Q2"))
        zf.writestr("images/q_003.png", _make_png_bytes("Q3"))

    answers_md = (
        "试卷名称：初二数学期中压轴拆解卷\n"
        "学科：数学\n\n"
        "=== 第 1 题 ===\n"
        "答案来源：原卷提取\n"
        "答案：B\n"
        "解析：横坐标小于 $0$，纵坐标大于 $0$，在第二象限。\n"
        "=== 结束 ===\n\n"
        "=== 第 2 题 ===\n"
        "答案来源：AI生成\n"
        "答案：$8\\sqrt{3}\\text{ cm}^2$\n"
        "解析：\n"
        "如图，过点 $A$ 作 $AD \\perp BC$ 于点 $D$（红色虚线为辅助线），则 $AD = 2\\sqrt{3}$。\n"
        "```svg\n"
        "<svg width='220' height='130'>"
        "<polygon points='20,110 200,110 110,20' fill='none' stroke='#111' stroke-width='2'/>"
        "<line x1='110' y1='20' x2='110' y2='110' stroke='#dc2626' stroke-dasharray='5,3'/>"
        "</svg>\n"
        "```\n"
        "=== 结束 ===\n"
    ).encode("utf-8")

    created = ai_split_service.create_new_exam_batch(
        q_zip_buf.getvalue(),
        "初二数学期中压轴拆解卷_题目包.zip",
        a_bytes=answers_md,
        a_filename="answers.md",
    )
    assert created.ok
    batch_id = created.data["batch_id"]

    # 规则 2：解析后正式题库题目数不增加
    assert question_repo.count_questions() == base_q_cnt

    # 规则 2.7：未勾选任何题目时禁止入库
    empty_commit = ai_split_service.commit_selected_items(batch_id, [])
    assert not empty_commit.ok
    assert question_repo.count_questions() == base_q_cnt

    # 先只确认勾选第 1、2 题（索引 0, 1），保留第 3 题在待审核区
    c1 = ai_split_service.commit_selected_items(batch_id, [0, 1])
    assert c1.ok
    assert c1.data["remaining"] == 1
    source_id = c1.data["source_id"]
    qids = c1.data["question_ids"]
    assert len(qids) == 2
    assert question_repo.count_questions() == base_q_cnt + 2

    # 核验第 1 题（原卷提取）与第 2 题（AI生成 + 公式图 + 辅助线 SVG 图）
    ans1 = answer_repo.get_answer(qids[0])
    ans2 = answer_repo.get_answer(qids[1])
    assert "原卷提取" in ans1["source_description"]
    assert "AI生成" in ans2["source_description"]
    # 方案 A：answer_text 为空串防重印，raw_markdown 保存原始公式，answer_assets 保存 2 张 300 DPI PNG（公式卡 + 辅助线图）
    assert ans2["answer_text"] == ""
    assert r"\sqrt{3}" in ans2["raw_markdown"]
    assert len(ans2["assets"]) == 2
    for asset in ans2["assets"]:
        p = from_rel(asset["asset_path"])
        assert p is not None and p.exists()
        assert int(asset["render_dpi"]) == 300

    q2_tags = {t["name"] for t in tag_repo.tags_for_question(qids[1])}
    assert {"八上", "期中复习", "全等三角形", "辅助线"} <= q2_tags

    # 再确认剩余第 3 题，必须归入同一个 source_id 且不重复导前两题
    c2 = ai_split_service.commit_selected_items(batch_id, [0, 1, 2])
    assert c2.ok
    assert c2.data["source_id"] == source_id
    assert len(c2.data["question_ids"]) == 1
    assert c2.data["remaining"] == 0
    assert question_repo.count_questions() == base_q_cnt + 3

    # 组卷导出学生版 + 答案解析版 PDF 验证完整闭环
    pid = paper_service.create("AI拆解导出闭环验证", paper_mode="exam").data["paper_id"]
    paper_service.add_questions(pid, [*qids, c2.data["question_ids"][0]])
    gen_stu = paper_pdf_service.generate(pid, "student")
    gen_ans = paper_pdf_service.generate(pid, "answer")
    assert gen_stu.ok and from_rel(gen_stu.data["path"]).exists()
    assert gen_ans.ok and from_rel(gen_ans.data["path"]).exists()


def test_coordinate_mode_crops_from_original_pdf_and_separate_answer_attach(db):
    """验证（1）仅坐标 questions.md + 原卷 PDF 自动裁切 300 DPI 题图；（2）分开导题与导答案工作流。"""
    from app.repositories import answer_repo, question_repo
    from app.services import ai_split_service
    from tests.helpers import make_questions_pdf

    orig_pdf = make_questions_pdf(count=3)
    coord_q_md = (
        "试卷名称：物理光学坐标裁切测试卷\n"
        "学科：物理\n\n"
        "=== 第 1 题 ===\n"
        "区域：1, 80, 60, 260, 920\n"
        "=== 结束 ===\n\n"
        "=== 第 2 题 ===\n"
        "区域：1, 280, 60, 480, 920\n"
        "=== 结束 ===\n"
    ).encode("utf-8")

    # 第一阶段：仅上传题目（坐标文件 + 原卷 PDF），不传答案
    b_res = ai_split_service.create_new_exam_batch(
        coord_q_md,
        "questions.md",
        orig_bytes=orig_pdf,
        orig_filename="物理光学卷.pdf",
    )
    assert b_res.ok
    bid_q = b_res.data["batch_id"]
    c_q = ai_split_service.commit_selected_items(bid_q, [0, 1])
    assert c_q.ok
    sid = c_q.data["source_id"]
    qids = c_q.data["question_ids"]
    assert len(qids) == 2
    assert len(question_repo.list_assets(qids[0])) == 1
    assert answer_repo.get_answer(qids[0]) is None

    # 第二阶段：单独上传 Gemini 生成的答案解析文件（含物理法线虚线 SVG 作图），配对到已有试卷 sid
    phys_ans_md = (
        "学科：物理\n\n"
        "=== 第 1 题 ===\n"
        "答案来源：AI生成\n"
        "题型：填空题\n"
        "难度：2\n"
        "标签：光的反射\n"
        "答案：$40^\\circ$\n"
        "解析：反射角等于入射角 $\\beta = \\alpha = 40^\\circ$。\n"
        "=== 结束 ===\n\n"
        "=== 第 2 题 ===\n"
        "答案来源：AI生成\n"
        "题型：作图题\n"
        "难度：3\n"
        "标签：光路图\n"
        "答案：见光路图\n"
        "解析：先过入射点 $O$ 作垂直于镜面的虚线法线 $ON$，再作反射光线 $OB$。\n"
        "<svg width='220' height='130'>"
        "<line x1='20' y1='110' x2='200' y2='110' stroke='#111' stroke-width='2'/>"
        "<line x1='110' y1='20' x2='110' y2='110' stroke='#64748b' stroke-dasharray='4,4'/>"
        "<line x1='40' y1='40' x2='110' y2='110' stroke='#dc2626' stroke-width='2'/>"
        "<line x1='110' y1='110' x2='180' y2='40' stroke='#dc2626' stroke-width='2'/>"
        "</svg>\n"
        "=== 结束 ===\n"
    ).encode("utf-8")

    att_res = ai_split_service.create_attach_answers_batch(sid, phys_ans_md, "phys_answers.md")
    assert att_res.ok
    att_bid = att_res.data["batch_id"]

    # 未确认前，原题依然无答案
    assert answer_repo.get_answer(qids[0]) is None

    # 在待审核区内在线修改第 1 题答案，验证实时重绘
    ed_res = ai_split_service.update_batch_item(
        att_bid,
        0,
        raw_answer=r"$45^\circ$",
        raw_analysis_with_svg=r"修正：入射角与镜面夹角为 $45^\circ$，故反射角 $\beta = 45^\circ$。",
    )
    assert ed_res.ok

    # 确认勾选写入全部 2 道答案
    att_commit = ai_split_service.commit_selected_items(att_bid, [0, 1])
    assert att_commit.ok
    assert att_commit.data["updated"] == 2

    a1 = answer_repo.get_answer(qids[0])
    a2 = answer_repo.get_answer(qids[1])
    assert a1 is not None and "45" in a1["raw_markdown"]
    assert len(a1["assets"]) == 1
    assert a2 is not None and len(a2["assets"]) == 2  # 公式卡 + 光路图 SVG PNG
    # 原题原本 unset 的题型与难度也已按核对结果自动补齐
    assert question_repo.get_question(qids[1])["question_type"] == "drawing"
    assert question_repo.get_question(qids[1])["difficulty"] == 3


def test_ai_exam_title_cleanup_source_filter_and_rename(db):
    """复现并验证：
    1. `_题目包-v2` / `_题目包 (1)` 等后缀在导入时自动剥离；
    2. 待审核区改卷名后直接点入库立即生效；
    3. AI 导入的试卷（file_type='text'）能在「题库管理 -> 来源试卷」下拉框中正常识别筛选；
    4. 已入库试卷支持随时重命名。
    """
    from streamlit.testing.v1 import AppTest
    from app.repositories import source_repo
    from app.services import ai_split_service, import_service

    assert (
        ai_split_service.clean_exam_title(
            "2025-2026学年江苏省南京市鼓楼区八年级（上）期末数学试卷_题目包-v2"
        )
        == "2025-2026学年江苏省南京市鼓楼区八年级（上）期末数学试卷"
    )
    assert (
        ai_split_service.clean_exam_title("鼓楼区期末物理-v3_拆解包 (1).zip")
        == "鼓楼区期末物理"
    )

    q_zip = io.BytesIO()
    with zipfile.ZipFile(q_zip, "w") as zf:
        zf.writestr(
            "questions.md",
            "试卷名称：2025-2026学年江苏省南京市鼓楼区八年级（上）期末数学试卷_题目包-v2\n"
            "学科：数学\n\n"
            "=== 第 1 题 ===\n题图：images/q_001.png\n=== 结束 ===\n",
        )
        zf.writestr("images/q_001.png", _make_png_bytes("Gulou Q1"))

    b_res = ai_split_service.create_new_exam_batch(
        q_zip.getvalue(),
        "2025-2026学年江苏省南京市鼓楼区八年级（上）期末数学试卷_题目包-v2.zip",
    )
    assert b_res.ok
    bid = b_res.data["batch_id"]
    c_res = ai_split_service.commit_selected_items(bid, [0])
    assert c_res.ok
    sid = c_res.data["source_id"]

    src = source_repo.get_source(sid)
    assert src["name"] == "2025-2026学年江苏省南京市鼓楼区八年级（上）期末数学试卷"

    # 验证「题库管理」的「来源试卷」下拉框包含该 AI 导入试卷（哪怕 file_type == 'text'）
    script = (
        "import sys\n"
        "from app.modules.question_browser.page import render\n"
        "render()\n"
    )
    at = AppTest.from_string(script, default_timeout=120)
    at.run()
    assert not at.exception
    src_select = at.selectbox(key="qb_src")
    expected_label = "2025-2026学年江苏省南京市鼓楼区八年级（上）期末数学试卷（1题）"
    assert expected_label in src_select.options
    src_select.select(expected_label).run()
    assert not at.exception
    assert at.selectbox(key="qb_src").value == sid

    # 验证事后重命名试卷同步生效
    rn = import_service.rename_source(sid, "南京鼓楼八上期末数学（精校版）")
    assert rn.ok
    assert source_repo.get_source(sid)["name"] == "南京鼓楼八上期末数学（精校版）"


def test_full_question_title_display_and_title_keyword_search(db):
    """验证导入审核页、题库管理页保留『试卷名+第N题』完整标题，且支持按完整标题或分词查阅。"""
    from streamlit.testing.v1 import AppTest
    from app.repositories import question_repo
    from app.services import ai_split_service

    exam_name = "2025-2026学年江苏省南京市鼓楼区八年级（上）期末数学试卷"
    q_zip = io.BytesIO()
    with zipfile.ZipFile(q_zip, "w") as zf:
        zf.writestr(
            "questions.md",
            f"试卷名称：{exam_name}_题目包-v2\n"
            "学科：数学\n\n"
            "=== 第 1 题 ===\n题图：images/q_001.png\n=== 结束 ===\n\n"
            "=== 第 2 题 ===\n题图：images/q_002.png\n=== 结束 ===\n",
        )
        zf.writestr("images/q_001.png", _make_png_bytes("Title Q1"))
        zf.writestr("images/q_002.png", _make_png_bytes("Title Q2"))

    b_res = ai_split_service.create_new_exam_batch(q_zip.getvalue(), f"{exam_name}_题目包-v2.zip")
    assert b_res.ok
    bid = b_res.data["batch_id"]

    # 1. 在 AI 拆解导入页待审核区，卡片标题应显示「2025-2026学年...期末数学试卷第1题」而非仅有「第 1 题」
    ai_script = (
        "import streamlit as st\n"
        f"st.session_state['ai_active_batch_id'] = '{bid}'\n"
        "from app.modules.ai_import.page import render\n"
        "render()\n"
    )
    at_ai = AppTest.from_string(ai_script, default_timeout=120)
    at_ai.run()
    assert not at_ai.exception
    ai_md_texts = "\n".join(str(m.value) for m in at_ai.markdown)
    assert f"{exam_name}第1题" in ai_md_texts
    assert f"{exam_name}第2题" in ai_md_texts

    # 2. 确认入库后，按完整标题「...试卷第1题」或组合关键词「鼓楼 期末 第1题」能精准查出第 1 题（不含第 2 题）
    c_res = ai_split_service.commit_selected_items(bid, [0, 1])
    assert c_res.ok
    q1_id, q2_id = c_res.data["question_ids"]

    hit_exact = question_repo.list_questions(keyword=f"{exam_name}第1题")
    hit_exact_ids = {r["question_id"] for r in hit_exact}
    assert q1_id in hit_exact_ids
    assert q2_id not in hit_exact_ids

    hit_tokens = question_repo.list_questions(keyword="鼓楼 期末 第2题")
    hit_token_ids = {r["question_id"] for r in hit_tokens}
    assert q2_id in hit_token_ids
    assert q1_id not in hit_token_ids


def test_select_all_28_questions_commits_in_one_click_and_survives_reruns(db):
    """复现并验证：
    1. 28 道题全选待审后（哪怕经历中间控件交互或未挂载 widget GC），一次点击『确认入库』必须 28 题全部入库，绝不漏题；
    2. 题库管理 28 道题跨页（每页 25 题）点击『全选全部(28)』后切换下拉框再应用，第 2 页的 3 道题也必须完整保留选中并全部更新。
    """
    from streamlit.testing.v1 import AppTest
    from app.repositories import ai_batch_repo, question_repo
    from app.services import ai_split_service

    q_zip = io.BytesIO()
    with zipfile.ZipFile(q_zip, "w") as zf:
        blocks = ["试卷名称：二十八题全选一次性入库测试卷\n学科：未设置\n"]
        for i in range(1, 29):
            blocks.append(f"=== 第 {i} 题 ===\n题图：images/q_{i:03d}.png\n=== 结束 ===\n")
            zf.writestr(f"images/q_{i:03d}.png", _make_png_bytes(f"Q{i}"))
        zf.writestr("questions.md", "\n".join(blocks))

    b_res = ai_split_service.create_new_exam_batch(q_zip.getvalue(), "二十八题测试卷.zip")
    assert b_res.ok
    bid = b_res.data["batch_id"]

    # 1. AI 拆解导入页：点击「全选待审 (28)」-> 修改整卷学科触发中间重跑 -> 点击一次「确认入库」应一次性入库全部 28 题
    ai_script = (
        "import streamlit as st\n"
        f"st.session_state['ai_active_batch_id'] = '{bid}'\n"
        "from app.modules.ai_import.page import render\n"
        "render()\n"
    )
    at_ai = AppTest.from_string(ai_script, default_timeout=120)
    at_ai.run()
    assert not at_ai.exception

    at_ai.button(key=f"ai_sel_all_{bid}").click().run()
    assert not at_ai.exception
    # 模拟真实浏览器 fastReruns 中断场景：底部未渲染完成的复选框 widget key 丢失为 False，
    # 但非 widget 集合 ai_checked_set_<bid> 必须完整保留全部 28 道题！
    for dropped_idx in range(15, 28):
        at_ai.session_state[f"ai_sel_{bid}_{dropped_idx}"] = False

    at_ai.selectbox(key=f"ai_bsub_{bid}").set_value("math").run()
    assert not at_ai.exception
    at_ai.button(key=f"ai_commit_{bid}").click().run()
    assert not at_ai.exception

    batch_after = ai_batch_repo.get_batch(bid)
    assert batch_after["status"] == "committed"
    sid = batch_after["committed_source_id"]
    assert question_repo.count_questions(source_id=sid) == 28

    # 2. 题库管理页（PAGE_SIZE=25，共 2 页）：点「全选全部(28)」-> 翻到第 2 页再翻回第 1 页（触发未挂载 widget GC）-> 应用后全部 28 题仍必须生效！
    qb_script = (
        "import streamlit as st\n"
        f"st.session_state['qb_src'] = '{sid}'\n"
        "from app.modules.question_browser.page import render\n"
        "render()\n"
    )
    at_qb = AppTest.from_string(qb_script, default_timeout=120)
    at_qb.run()
    assert not at_qb.exception

    at_qb.button(key="qb_btn_all_filtered").click().run()
    assert not at_qb.exception
    at_qb.button(key="qb_next").click().run()
    assert not at_qb.exception
    at_qb.button(key="qb_prev").click().run()
    assert not at_qb.exception
    at_qb.selectbox(key="qb_b_type").set_value("choice").run()
    assert not at_qb.exception
    at_qb.button(key="qb_b_apply_meta").click().run()
    assert not at_qb.exception

    all_qs = question_repo.list_source_questions_ordered(sid)
    assert len(all_qs) == 28
    assert all(q["question_type"] == "choice" for q in all_qs)


def test_multi_exam_subfolder_zip_and_multi_answer_zip_split_sources(db):
    """验证多份试卷打包成一个题目包 + 一个答案包上传：
    1. 自动识别每份原试卷（哪怕各子文件夹内题图都叫 images/q_001.png、题号都从第 1 题开始，绝不串图串答案）；
    2. 严格遵守规则 2：先进待审核区，默认不自动入库；
    3. 一次性勾选确认入库后，自动拆分为多份独立的正式来源试卷（各自保留完整卷名 + 来源简称）；
    4. 组卷导出 PDF 时每题自动显示各自试卷的概括来源小字（如『2025鼓楼期中』『2025建邺期末』）。
    """
    import pymupdf
    from streamlit.testing.v1 import AppTest
    from app.repositories import answer_repo, question_repo, source_repo
    from app.services import ai_split_service, paper_pdf_service, paper_service

    base_q_cnt = question_repo.count_questions()
    exam1_full = "2025-2026学年江苏省南京市鼓楼区八年级（上）期中数学试卷"
    exam2_full = "2025-2026学年江苏省南京市建邺区八年级（上）期末数学试卷"

    q_zip = io.BytesIO()
    with zipfile.ZipFile(q_zip, "w") as zf:
        zf.writestr(
            "01_鼓楼期中/questions.md",
            f"=== 试卷信息 ===\n来源名称：{exam1_full}\n学科：数学\n整卷标签：八上, 期中\n\n"
            "=== 第 1 题 ===\n题型：选择题\n难度：2\n标签：全等三角形\n图片：images/q_001.png\n【题干】\n1. 鼓楼第一题题干\n=== 结束 ===\n\n"
            "=== 第 2 题 ===\n题型：填空题\n难度：3\n标签：轴对称\n图片：images/q_002.png\n【题干】\n2. 鼓楼第二题题干\n=== 结束 ===\n",
        )
        zf.writestr("01_鼓楼期中/images/q_001.png", _make_png_bytes("GULOU_Q1", (400, 120)))
        zf.writestr("01_鼓楼期中/images/q_002.png", _make_png_bytes("GULOU_Q2", (400, 130)))

        zf.writestr(
            "02_建邺期末/questions.md",
            f"=== 试卷信息 ===\n来源名称：{exam2_full}\n学科：数学\n整卷标签：八上, 期末\n\n"
            "=== 第 1 题 ===\n题型：选择题\n难度：2\n标签：一次函数\n图片：images/q_001.png\n【题干】\n1. 建邺第一题题干\n=== 结束 ===\n\n"
            "=== 第 2 题 ===\n题型：解答题\n难度：4\n标签：勾股定理\n图片：images/q_002.png\n【题干】\n2. 建邺第二题题干\n=== 结束 ===\n",
        )
        zf.writestr("02_建邺期末/images/q_001.png", _make_png_bytes("JIANYE_Q1", (460, 150)))
        zf.writestr("02_建邺期末/images/q_002.png", _make_png_bytes("JIANYE_Q2", (460, 160)))

    a_zip = io.BytesIO()
    with zipfile.ZipFile(a_zip, "w") as zf:
        zf.writestr(
            "01_鼓楼期中/answers.md",
            f"=== 试卷信息 ===\n来源名称：{exam1_full}\n\n"
            "=== 第 1 题 ===\n答案来源：原卷提取\n【答案】\nA\n【解析】\n鼓楼第1题解析\n=== 结束 ===\n\n"
            "=== 第 2 题 ===\n答案来源：AI生成\n【答案】\n$15^\\circ$\n【解析】\n鼓楼第2题解析\n=== 结束 ===\n",
        )
        zf.writestr(
            "02_建邺期末/answers.md",
            f"=== 试卷信息 ===\n来源名称：{exam2_full}\n\n"
            "=== 第 1 题 ===\n答案来源：原卷提取\n【答案】\nD\n【解析】\n建邺第1题解析\n=== 结束 ===\n\n"
            "=== 第 2 题 ===\n答案来源：AI生成\n【答案】\n$y = 2x + 3$\n【解析】\n建邺第2题解析\n=== 结束 ===\n",
        )

    res = ai_split_service.create_new_exam_batch(
        q_zip.getvalue(),
        "八上数学两卷合包_题目包.zip",
        a_bytes=a_zip.getvalue(),
        a_filename="八上数学两卷合包_答案包.zip",
    )
    assert res.ok, res.message
    bid = res.data["batch_id"]
    assert res.data["count"] == 4
    assert res.data.get("exam_count") == 2

    # 规则 2：未人工确认前正式库不增加任何题目
    assert question_repo.count_questions() == base_q_cnt

    # AppTest 验证待审核界面清晰展示两份原试卷名称与简称，且一键全选 + 一次确认即可分卷入库
    ai_script = (
        "import streamlit as st\n"
        f"st.session_state['ai_active_batch_id'] = '{bid}'\n"
        "from app.modules.ai_import.page import render\n"
        "render()\n"
    )
    at = AppTest.from_string(ai_script, default_timeout=120)
    at.run()
    assert not at.exception
    md_joined = "\n".join(str(m.value) for m in at.markdown)
    assert f"{exam1_full}第1题" in md_joined
    assert f"{exam2_full}第1题" in md_joined

    at.button(key=f"ai_sel_all_{bid}").click().run()
    assert not at.exception
    at.button(key=f"ai_commit_{bid}").click().run()
    assert not at.exception

    assert question_repo.count_questions() == base_q_cnt + 4
    s1_list = [s for s in source_repo.list_sources(keyword=exam1_full) if s["name"] == exam1_full]
    s2_list = [s for s in source_repo.list_sources(keyword=exam2_full) if s["name"] == exam2_full]
    assert len(s1_list) == 1 and len(s2_list) == 1
    sid1, sid2 = s1_list[0]["source_id"], s2_list[0]["source_id"]
    assert sid1 != sid2
    assert s1_list[0]["short_name"] == "2025鼓楼期中"
    assert s2_list[0]["short_name"] == "2025建邺期末"

    qs1 = question_repo.list_source_questions_ordered(sid1)
    qs2 = question_repo.list_source_questions_ordered(sid2)
    assert [q["source_question_no"] for q in qs1] == [1, 2]
    assert [q["source_question_no"] for q in qs2] == [1, 2]
    assert "鼓楼第1题解析" in answer_repo.get_answer(qs1[0]["question_id"])["raw_markdown"]
    assert "建邺第1题解析" in answer_repo.get_answer(qs2[0]["question_id"])["raw_markdown"]

    # 跨两份试卷抽题组卷导出 PDF，验证每道题带有各自来源简称小字
    pid = paper_service.create("鼓楼建邺联测卷", paper_mode="practice").data["paper_id"]
    paper_service.add_questions(pid, [qs1[0]["question_id"], qs2[1]["question_id"]])
    pdf_res = paper_pdf_service.generate(pid, "student")
    assert pdf_res.ok
    with pymupdf.open(pdf_res.data["path"]) as doc:
        pdf_txt = "\n".join(p.get_text() for p in doc)
    assert "2025鼓楼期中" in pdf_txt
    assert "2025建邺期末" in pdf_txt


def test_multi_exam_single_markdown_and_multi_attach_answers(db):
    """验证单份 questions.md 内含多段 `=== 试卷信息 ===` 的拆解包，以及事后上传多卷合并 answers.md 自动按卷名配对补导答案。"""
    from app.repositories import answer_repo, question_repo, source_repo
    from app.services import ai_split_service

    e1 = "2025-2026学年江苏省南京市秦淮区八年级（上）期中物理试卷"
    e2 = "2025-2026学年江苏省南京市玄武区八年级（上）期末物理试卷"

    q_zip = io.BytesIO()
    with zipfile.ZipFile(q_zip, "w") as zf:
        zf.writestr(
            "questions.md",
            f"=== 试卷信息 ===\n来源名称：{e1}\n来源简称：2025秦淮期中\n学科：物理\n\n"
            "=== 第 1 题 ===\n题型：选择题\n图片：images/p1_q01.png\n【题干】\n秦淮物理第1题\n=== 结束 ===\n\n"
            f"=== 试卷信息 ===\n来源名称：{e2}\n来源简称：2025玄武期末\n学科：物理\n\n"
            "=== 第 1 题 ===\n题型：填空题\n图片：images/p2_q01.png\n【题干】\n玄武物理第1题\n=== 结束 ===\n",
        )
        zf.writestr("images/p1_q01.png", _make_png_bytes("QH_P1"))
        zf.writestr("images/p2_q01.png", _make_png_bytes("XW_P1"))

    b_q = ai_split_service.create_new_exam_batch(q_zip.getvalue(), "物理两卷题目包.zip")
    assert b_q.ok and b_q.data.get("exam_count") == 2
    c_q = ai_split_service.commit_selected_items(b_q.data["batch_id"], [0, 1])
    assert c_q.ok and len(c_q.data["source_ids"]) == 2

    sid_qh = [s["source_id"] for s in source_repo.list_sources(keyword=e1) if s["name"] == e1][0]
    sid_xw = [s["source_id"] for s in source_repo.list_sources(keyword=e2) if s["name"] == e2][0]

    # 事后单独上传合并的 answers.md（自动按试卷名称跨卷匹配题库已有试卷，仍须经待审核确认）
    multi_ans_md = (
        f"=== 试卷信息 ===\n来源名称：{e1}\n\n"
        "=== 第 1 题 ===\n答案来源：AI生成\n【答案】\nC\n【解析】\n秦淮物理声现象解析\n=== 结束 ===\n\n"
        f"=== 试卷信息 ===\n来源名称：{e2}\n\n"
        "=== 第 1 题 ===\n答案来源：原卷提取\n【答案】\n凸透镜\n【解析】\n玄武物理光学解析\n=== 结束 ===\n"
    ).encode("utf-8")

    b_att = ai_split_service.create_attach_answers_batch("__AUTO__", multi_ans_md, "物理两卷答案.md")
    assert b_att.ok, b_att.message
    assert b_att.data["matched"] == 2

    q_qh = question_repo.list_source_questions_ordered(sid_qh)[0]["question_id"]
    q_xw = question_repo.list_source_questions_ordered(sid_xw)[0]["question_id"]
    assert answer_repo.get_answer(q_qh) is None  # 规则 2：未确认前不写入

    c_att = ai_split_service.commit_selected_items(b_att.data["batch_id"], [0, 1])
    assert c_att.ok and c_att.data["updated"] == 2
    assert "秦淮物理声现象解析" in answer_repo.get_answer(q_qh)["raw_markdown"]
    assert "玄武物理光学解析" in answer_repo.get_answer(q_xw)["raw_markdown"]


def test_auto_find_sibling_answer_package_and_empty_when_absent(tmp_path):
    """验证浏览选中题目包时，同目录同名答案包精准识别，无同名答案包或不同目录重名文件绝不误配。"""
    from app.services import ai_split_service

    # 1. 标准单卷：`<试卷名>_题目包.zip` 自动匹配同目录 `<试卷名>_答案包.zip`（忽略同目录其他试卷答案包）
    d1 = tmp_path / "exam_dir_1"
    d1.mkdir()
    q1 = d1 / "2025鼓楼期末数学_题目包.zip"
    a1 = d1 / "2025鼓楼期末数学_答案包.zip"
    other_a = d1 / "2025玄武期末数学_答案包.zip"
    q1.write_bytes(b"PK_GULOU_Q_BYTES")
    a1.write_bytes(b"PK_GULOU_A_BYTES")
    other_a.write_bytes(b"PK_XUANWU_A_BYTES")

    hit1 = ai_split_service.auto_find_sibling_answer_package(
        q1.name, q1.read_bytes(), hint_dirs=[d1]
    )
    assert hit1 is not None
    assert hit1["name"] == "2025鼓楼期末数学_答案包.zip"
    assert hit1["bytes"] == b"PK_GULOU_A_BYTES"

    # 2. 同目录下另一份试卷 `2025建邺期末数学_题目包.zip` 没有对应答案包 -> 必须返回 None（保持空白）
    q_no_ans = d1 / "2025建邺期末数学_题目包.zip"
    q_no_ans.write_bytes(b"PK_JIANYE_ONLY_Q")
    hit_none = ai_split_service.auto_find_sibling_answer_package(
        q_no_ans.name, q_no_ans.read_bytes(), hint_dirs=[d1]
    )
    assert hit_none is None

    # 3. 兼容 `<试卷名>_题目包.zip` 对应 `<试卷名>_answers.md` 以及多卷 `批量题目包.zip` 对应 `批量答案包.zip`
    d2 = tmp_path / "exam_dir_2"
    d2.mkdir()
    q2 = d2 / "2025联合体物理_题目包.zip"
    a2 = d2 / "2025联合体物理_answers.md"
    q2.write_bytes(b"PK_LHT_Q")
    a2.write_text("=== 第 1 题 ===\n答案：A\n=== 结束 ===", encoding="utf-8")
    hit2 = ai_split_service.auto_find_sibling_answer_package(
        q2.name, q2.read_bytes(), hint_dirs=[d2]
    )
    assert hit2 is not None and hit2["name"] == "2025联合体物理_answers.md"

    qb = d2 / "批量题目包.zip"
    ab = d2 / "批量答案包.zip"
    qb.write_bytes(b"PK_BATCH_Q_V0")
    ab.write_bytes(b"PK_BATCH_A_V0")
    hit_batch = ai_split_service.auto_find_sibling_answer_package(
        qb.name, qb.read_bytes(), hint_dirs=[d2]
    )
    assert hit_batch is not None and hit_batch["name"] == "批量答案包.zip"

    # 浏览器二次下载带 ` (1)` 序号的通用名 `批量题目包 (1).zip`，在尚无 `批量答案包 (1)` 时绝不能误抓旧的 `批量答案包.zip`
    qb_dup = d2 / "批量题目包 (1).zip"
    qb_dup.write_bytes(b"PK_BATCH_Q_NEW_TODAY")
    assert (
        ai_split_service.auto_find_sibling_answer_package(
            qb_dup.name, qb_dup.read_bytes(), hint_dirs=[d2]
        )
        is None
    )

    # 4. 跨目录重名文件防串（基于文件字节 SHA-256 严格校验来源目录）
    dir_old = tmp_path / "old_folder"
    dir_new = tmp_path / "new_folder"
    dir_old.mkdir()
    dir_new.mkdir()
    (dir_old / "questions.md").write_text("OLD_Q_CONTENT", encoding="utf-8")
    (dir_old / "answers.md").write_text("OLD_A_CONTENT", encoding="utf-8")
    (dir_new / "questions.md").write_text("NEW_Q_CONTENT_WITHOUT_ANS", encoding="utf-8")

    hit_cross = ai_split_service.auto_find_sibling_answer_package(
        "questions.md",
        (dir_new / "questions.md").read_bytes(),
        hint_dirs=[dir_old, dir_new],
    )
    assert hit_cross is None


def test_ai_import_ui_auto_selects_sibling_answer_and_leaves_empty_when_missing(db, tmp_path, monkeypatch):
    """AppTest 端到端验证：
    1. 选中题目包且同目录存在同名答案包时，界面自动选中该答案包，直接点『解析』即可连同答案一起配对入待审核区；
    2. 切换选中另一个无同名答案包的题目包时，答案栏自动清空且保持空白。
    """
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    from app.repositories import ai_batch_repo

    work_dir = tmp_path / "gemini_downloads"
    work_dir.mkdir()

    # 构造带同名答案包的试卷 A
    qa_buf = io.BytesIO()
    with zipfile.ZipFile(qa_buf, "w") as zf:
        zf.writestr(
            "questions.md",
            "=== 试卷信息 ===\n来源名称：自动配对测试卷A\n学科：数学\n\n"
            "=== 第 1 题 ===\n题型：选择题\n图片：images/q_001.png\n=== 结束 ===\n",
        )
        zf.writestr("images/q_001.png", _make_png_bytes("AUTO_QA_1"))
    qa_path = work_dir / "自动配对测试卷A_题目包.zip"
    aa_path = work_dir / "自动配对测试卷A_答案包.zip"
    qa_path.write_bytes(qa_buf.getvalue())

    aa_buf = io.BytesIO()
    with zipfile.ZipFile(aa_buf, "w") as zf:
        zf.writestr(
            "answers.md",
            "=== 试卷信息 ===\n来源名称：自动配对测试卷A\n\n"
            "=== 第 1 题 ===\n答案来源：原卷提取\n【答案】\nB\n【解析】\n自动选中同目录答案包解析成功\n=== 结束 ===\n",
        )
    aa_path.write_bytes(aa_buf.getvalue())

    # 构造无答案包的试卷 B
    qb_buf = io.BytesIO()
    with zipfile.ZipFile(qb_buf, "w") as zf:
        zf.writestr(
            "questions.md",
            "=== 试卷信息 ===\n来源名称：无答案测试卷B\n学科：数学\n\n"
            "=== 第 1 题 ===\n题型：填空题\n图片：images/q_001.png\n=== 结束 ===\n",
        )
        zf.writestr("images/q_001.png", _make_png_bytes("NO_ANS_QB_1"))
    qb_path = work_dir / "无答案测试卷B_题目包.zip"
    qb_path.write_bytes(qb_buf.getvalue())

    class _FakeUpload:
        def __init__(self, path):
            self.name = path.name
            self._data = path.read_bytes()
            self.size = len(self._data)

        def getvalue(self):
            return self._data

    active_q = {"file": _FakeUpload(qa_path)}
    orig_uploader = st.file_uploader

    def _patched_uploader(label, *args, **kwargs):
        if kwargs.get("key") == "ai_up_q_pkg":
            return active_q["file"]
        return orig_uploader(label, *args, **kwargs)

    monkeypatch.setattr(st, "file_uploader", _patched_uploader)

    script = (
        "import streamlit as st\n"
        f"st.session_state['ai_hint_dirs'] = [r'{str(work_dir)}']\n"
        "from app.modules.ai_import.page import render\n"
        "render()\n"
    )
    at = AppTest.from_string(script, default_timeout=120)
    at.run()
    assert not at.exception
    assert at.session_state["ai_auto_a_pkg"] is not None
    assert at.session_state["ai_auto_a_pkg"]["name"] == "自动配对测试卷A_答案包.zip"

    # 直接点击「解析拆解文件并送入待审核区」（无需手工二次选答案包），待审核批次应已自动带上答案！
    at.button(key="ai_btn_parse_new").click().run()
    assert not at.exception
    bid_a = at.session_state["ai_active_batch_id"]
    batch_a = ai_batch_repo.get_batch(bid_a)
    assert len(batch_a["items"]) == 1
    assert batch_a["items"][0]["has_answer"] is True
    assert batch_a["items"][0]["raw_answer"] == "B"

    # 切换浏览选中无同名答案包的试卷 B -> 自动答案包状态必须自动清空为空白
    active_q["file"] = _FakeUpload(qb_path)
    at.run()
    assert not at.exception
    assert at.session_state["ai_auto_a_pkg"] is None


def test_large_batch_select_all_and_interrupted_stream_commits_100_percent(db, monkeypatch):
    """复现并根治多卷大题量（如 6 卷 177 题）点击『全选待审』后『确认入库』只入前一部分、漏掉尾部题目的缺陷：
    1. 模拟 Streamlit fastReruns 流式渲染未到底部即点击『确认入库』时，浏览器回传尾部旧复选框 False 触发回调冲掉尾部勾选；
    2. 验证待审核卡片默认分页展示（避免一次挂载数百张 300 DPI 大图拖慢页面），但『全选待审』仍跨页选中全部 75 题且一次点击『确认入库』100% 全量入库。
    """
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    from app.modules.ai_import import page as ai_page
    from app.repositories import ai_batch_repo, question_repo
    from app.services import ai_split_service

    # 1) 直接构造模拟 session_state 验证旧版回调竞态：全选 75 题后若流式中断，浏览器对未流式到达的尾部 50..74 回传旧态 False
    fake_state: dict = {}
    monkeypatch.setattr(st, "session_state", fake_state)
    bid_sim = "AB_SIM75"
    fake_items = [{"qno": i + 1, "status": "pending"} for i in range(75)]
    pairs_v0 = ai_page._selection_keys_for_batch(bid_sim, fake_items)
    # 初始帧：浏览器挂载了 v0 的 0..74 复选框均为 False
    for _, sk in pairs_v0:
        fake_state[sk] = False

    # 用户点击「全选待审 (75)」
    ai_page._set_batch_checked_indices(bid_sim, list(range(75)), pairs_v0)
    assert len(fake_state[ai_page._checked_set_key(bid_sim)]) == 75

    # 模拟页面仅流式渲染到第 49 题时用户就点击了顶部「确认入库」：
    # 浏览器 DOM 中尚未被新帧替换的尾部旧复选框 (50..74) 仍向服务端上报 False 并触发旧回调
    for idx_tail, old_skey in pairs_v0[50:]:
        fake_state[old_skey] = False
        # 兼容旧版 3 参数与新版带版本号的回调签名
        try:
            ai_page._on_ai_item_toggle(bid_sim, idx_tail, old_skey, 0)
        except TypeError:
            ai_page._on_ai_item_toggle(bid_sim, idx_tail, old_skey)

    # 断言尾部 25 题绝不能被旧 DOM 状态冲掉，必须完整保留全部 75 题！
    assert len(fake_state[ai_page._checked_set_key(bid_sim)]) == 75

    # 2) AppTest 端到端验证 3 卷 75 题跨页一次性 100% 全量入库
    monkeypatch.undo()
    shared_png = _make_png_bytes("FAST_Q", (240, 80))
    q_zip = io.BytesIO()
    with zipfile.ZipFile(q_zip, "w") as zf:
        for e_idx in range(1, 4):
            lines = [
                "=== 试卷信息 ===",
                f"来源名称：2025-2026学年测试第{e_idx}中学八年级（上）月考数学试卷",
                f"来源简称：2025测试{e_idx}中月考",
                "学科：数学",
                "",
            ]
            for qno in range(1, 26):
                lines.extend([
                    f"=== 第 {qno} 题 ===",
                    "题型：选择题",
                    "难度：2",
                    f"图片：images/q_{qno:03d}.png",
                    "【题干】",
                    f"{qno}. 大批量测试题干 {e_idx}-{qno}",
                    "=== 结束 ===",
                    "",
                ])
                zf.writestr(f"0{e_idx}_exam/images/q_{qno:03d}.png", shared_png)
            zf.writestr(f"0{e_idx}_exam/questions.md", "\n".join(lines))

    base_cnt = question_repo.count_questions()
    b_res = ai_split_service.create_new_exam_batch(q_zip.getvalue(), "三卷75题合包_题目包.zip")
    assert b_res.ok
    bid = b_res.data["batch_id"]
    assert b_res.data["count"] == 75

    script = (
        "import streamlit as st\n"
        f"st.session_state['ai_active_batch_id'] = '{bid}'\n"
        "from app.modules.ai_import.page import render\n"
        "render()\n"
    )
    at = AppTest.from_string(script, default_timeout=120)
    at.run()
    assert not at.exception
    # 分页生效：首屏仅渲染 30 道预览卡片复选框（而非一次挂载 75 道卡死界面）
    item_chks = [c for c in at.checkbox if (c.key or "").startswith(f"ai_sel_{bid}_")]
    assert len(item_chks) == 30

    # 点击一次「全选待审 (75)」+ 点击一次「确认入库」-> 75 题必须一次全部入库，0 残留！
    at.button(key=f"ai_sel_all_{bid}").click().run()
    assert not at.exception
    at.button(key=f"ai_commit_{bid}").click().run()
    assert not at.exception

    assert question_repo.count_questions() == base_cnt + 75
    batch_after = ai_batch_repo.get_batch(bid)
    assert batch_after["status"] == "committed"
    assert sum(1 for x in batch_after["items"] if x.get("status") != "committed") == 0






