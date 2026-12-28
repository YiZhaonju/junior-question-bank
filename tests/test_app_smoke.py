"""V2 全页面无头冒烟测试（Streamlit AppTest 覆盖全部 5 个核心页面）。"""
from __future__ import annotations

import sys
from pathlib import Path

from streamlit.testing.v1 import AppTest

_ROOT = Path(__file__).resolve().parents[1]
_MAIN = _ROOT / "app" / "main.py"


def _page_script(module: str, preset: str = "") -> str:
    return (
        "import sys\n"
        f"sys.path.insert(0, r'{_ROOT}')\n"
        "import streamlit as st\n"
        f"{preset}\n"
        f"from {module} import render\n"
        "render()\n"
    )


def _run_page(module: str, preset: str = "", timeout: int = 120):
    at = AppTest.from_string(_page_script(module, preset), default_timeout=timeout)
    at.run()
    return at


def _assert_ok(at) -> None:
    assert not at.exception, [str(e.value) for e in at.exception]


def test_main_script_runs():
    sys.modules.pop("app.navigation", None)
    at = AppTest.from_file(str(_MAIN), default_timeout=120)
    at.run()
    _assert_ok(at)


def test_navigation_registers_clean_pages():
    from app import navigation

    assert set(navigation.PAGES) == {"核心流程", "系统维护"}
    assert navigation.PAGES["核心流程"] == [
        navigation.PAGE_IMPORT,
        navigation.PAGE_AI_IMPORT,
        navigation.PAGE_EDITOR,
        navigation.PAGE_BROWSER,
        navigation.PAGE_PAPER,
        navigation.PAGE_MISTAKE_ARCHIVE,
        navigation.PAGE_TARGETED,
    ]
    assert navigation.PAGES["系统维护"] == [navigation.PAGE_SETTINGS]
    # 确认废弃导航入口已彻底删除
    for removed in ("PAGE_DASHBOARD", "PAGE_WATERMARK", "PAGE_ANSWER", "PAGE_SEARCH", "PAGE_BACKUP"):
        assert not hasattr(navigation, removed), f"不应保留废弃页面 {removed}"


def test_targeted_practice_page_renders_and_matches(db):
    from app.services import question_service, tag_service
    from tests.helpers import seed_question

    q1, _ = seed_question("光学练习1.pdf", "平面镜成像对称作图")
    question_service.update_question(q1, {"subject_id": "physics", "question_type": "drawing", "difficulty": 2, "difficulty_set": 1})
    tid = tag_service.create_tag("平面镜成像_UI测试", color="blue").data["tag_id"]
    tag_service.set_question_tags(q1, [tid])

    at = _run_page("app.modules.targeted_practice.page")
    _assert_ok(at)
    assert len(at.tabs) == 3

    diag = (
        "=== 错题诊断报告 ===\n"
        "学生姓名：测试同学甲\n"
        "学科：物理\n"
        "薄弱知识点：平面镜成像_UI测试\n"
        "建议题量：5\n"
        "【阶段结论与针对性建议】\n"
        "上周练习中平面镜虚像总忘画虚线，本周需重点强化对称作图规范。\n"
        "【卷首审题提醒】\n"
        "1. 虚像务必画虚线。\n"
        "=== 结束 ==="
    )
    at.text_area(key="tp_diag_input").set_value(diag).run()
    _assert_ok(at)
    # 点击「💾 保存结论到错题档案」按钮直接归档
    at.button(key="tp_btn_save_note").click().run()
    _assert_ok(at)
    at.button(key="tp_btn_match").click().run()
    _assert_ok(at)
    at.button(key="tp_btn_create_paper").click().run()
    _assert_ok(at)
    assert len(at.get("download_button")) >= 2

    from app.services import student_practice_service
    stu = student_practice_service.create_or_get_student("测试同学甲").data["student"]
    saved_notes = student_practice_service.list_diagnosis_notes(stu["student_id"])
    assert len(saved_notes) == 1
    assert "平面镜虚像总忘画虚线" in saved_notes[0]["conclusion_text"]
    assert saved_notes[0]["paper_id"]  # 出卷后自动关联到同一条结论记录而不重复建条

    # 所有提示词/历史结论展示文本框必须开启自动换行（wrap_lines=True）
    assert len(at.code) >= 2
    assert all(c.proto.wrap_lines is True for c in at.code)


def test_mistake_archive_page_single_continuous_and_subject_isolation(db):
    """验证独立一级页面「📒 错题档案」（方案 A）：单次考试分析、连续分析结论置顶呈现及数学/物理分舱隔离。"""
    from app.services import student_practice_service

    stu = student_practice_service.create_or_get_student("测试同学乙", "初二").data["student"]
    sid = stu["student_id"]

    # 先准备 1 条物理单次考试记录
    r_p1 = student_practice_service.save_diagnosis_note(
        student_id=sid,
        title="物理光学一测",
        subject_id="physics",
        note_kind="single",
        weak_points=["平面镜成像"],
        conclusion_text="平面镜虚像总忘画虚线，像距与物距对称点找不准。",
        recorded_date="2026-12-03",
    )
    assert r_p1.ok

    at = _run_page(
        "app.modules.mistake_archive.page",
        preset=f"st.session_state['tp_active_stu'] = '{sid}'",
    )
    _assert_ok(at)
    assert len(at.tabs) == 2

    # 在物理分舱保存第 2 次单次考试分析
    at.text_input(key="ma_s_title").set_value("物理光学二测").run()
    at.text_area(key="ma_s_text").set_value(
        "虚线规范已明显改善，但凸透镜焦距判断与双平面镜反射角仍有失误。薄弱知识点：凸透镜成像"
    ).run()
    at.button(key="ma_s_save_btn").click().run()
    _assert_ok(at)

    phys_singles = student_practice_service.list_diagnosis_notes(sid, subject_id="physics", note_kind="single")
    assert len(phys_singles) == 2

    # 在右侧「📈 连续分析结论」保存合并后的连续阶段总评
    at.text_input(key="ma_c_title").set_value("12月物理光学连续阶段总评").run()
    at.text_area(key="ma_c_text").set_value(
        "【阶段连续总评】\n- 已改善问题：虚线画法规范。\n- 顽固反复问题：光路对称与焦距判断仍不稳定。"
    ).run()
    at.button(key="ma_c_save_btn").click().run()
    _assert_ok(at)

    phys_conts = student_practice_service.list_diagnosis_notes(sid, subject_id="physics", note_kind="continuous")
    assert len(phys_conts) == 1
    assert len(phys_conts[0]["source_note_ids"]) == 2
    assert any("12月物理光学连续阶段总评" in m.value for m in at.markdown)
    assert all(c.proto.wrap_lines is True for c in at.code)

    # 再新增数学记录，验证数学/物理分舱严格隔离且数学排最前
    r_m1 = student_practice_service.save_diagnosis_note(
        student_id=sid,
        title="数学一次函数周测",
        subject_id="math",
        note_kind="single",
        weak_points=["一次函数平移"],
        conclusion_text="一次函数平移口诀符号容易记混，需多练解析式变换。",
        recorded_date="2026-12-12",
    )
    assert r_m1.ok
    at2 = _run_page(
        "app.modules.mistake_archive.page",
        preset=f"st.session_state['tp_active_stu'] = '{sid}'",
    )
    _assert_ok(at2)
    arc_radio = at2.radio(key=f"ma_active_subj_{sid}")
    assert arc_radio.options[:2] == ["📐 数学（1 条）", "⚡ 物理（3 条）"]
    arc_radio.set_value("math").run()
    _assert_ok(at2)
    math_codes = [c.value for c in at2.code if "一次函数平移口诀" in c.value]
    assert math_codes
    assert all("平面镜虚像总忘画虚线" not in p for p in math_codes)

    at2.radio(key=f"ma_active_subj_{sid}").set_value("physics").run()
    _assert_ok(at2)
    phys_codes = [c.value for c in at2.code if "平面镜虚像总忘画虚线" in c.value or "光路对称" in c.value]
    assert phys_codes
    assert all("一次函数平移口诀" not in p for p in phys_codes)

    from app.modules.common import layout_css
    css = layout_css()
    assert "pre-wrap" in css and "overflow-wrap: anywhere" in css


def test_ai_import_page_renders_and_commits_selected_only(db):
    import io
    import zipfile
    from PIL import Image
    from app.repositories import question_repo
    from app.services import ai_split_service

    # 1. 空状态无头渲染通过
    at_empty = _run_page("app.modules.ai_import.page")
    _assert_ok(at_empty)
    assert len(at_empty.get("download_button")) >= 2  # GEMINI.md & AGENTS.md

    # 2. 构造一个含 2 道题截图的题目包 + 含公式与 SVG 的答案文件进入待审核区
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        q_md = (
            "试卷名称：八上几何专题卷\n学科：数学\n\n"
            "=== 第 1 题 ===\n题图：images/q_001.png\n题型：选择题\n难度：2\n标签：全等三角形\n=== 结束 ===\n\n"
            "=== 第 2 题 ===\n题图：images/q_002.png\n题型：解答题\n难度：4\n标签：辅助线\n=== 结束 ===\n"
        )
        zf.writestr("questions.md", q_md)
        for name in ("images/q_001.png", "images/q_002.png"):
            ib = io.BytesIO()
            Image.new("RGB", (320, 120), (255, 255, 255)).save(ib, format="PNG")
            zf.writestr(name, ib.getvalue())

    a_md = (
        "=== 第 1 题 ===\n答案来源：原卷提取\n答案：C\n解析：由 $\\triangle ABC \\cong \\triangle DEF$ 可得。\n=== 结束 ===\n"
        "=== 第 2 题 ===\n答案来源：AI生成\n答案：$8\\sqrt{3}$\n解析：作辅助线 $AD \\perp BC$。\n"
        "<svg width='160' height='100'><line x1='80' y1='10' x2='80' y2='90' stroke='red' stroke-dasharray='5,3'/></svg>\n"
        "=== 结束 ===\n"
    ).encode("utf-8")

    base_q_cnt = question_repo.count_questions()
    res = ai_split_service.create_new_exam_batch(
        buf.getvalue(), "八上几何专题卷_题目包.zip", a_bytes=a_md, a_filename="answers.md"
    )
    assert res.ok
    bid = res.data["batch_id"]
    assert question_repo.count_questions() == base_q_cnt  # 未人工勾选确认前，正式题库不新增题目

    at = _run_page("app.modules.ai_import.page")
    _assert_ok(at)
    # 默认两道题复选框都未勾选（规则 2.7）
    assert at.checkbox(key=f"ai_sel_{bid}_0").value is False
    assert at.checkbox(key=f"ai_sel_{bid}_1").value is False
    assert at.button(key=f"ai_commit_{bid}").disabled is True

    # 仅人工勾选第 1 题并确认入库
    at.checkbox(key=f"ai_sel_{bid}_0").check().run()
    _assert_ok(at)
    at.button(key=f"ai_commit_{bid}").click().run()
    _assert_ok(at)
    assert question_repo.count_questions() == base_q_cnt + 1


def test_import_page_renders_three_modes(db):
    from app.config.defaults import IMPORT_MODES

    at = _run_page("app.modules.import_manager.page")
    _assert_ok(at)
    assert len(at.radio) >= 1
    assert set(at.radio[0].options) == {"single_qa", "pair_qa", "single_q"} or set(
        at.radio[0].options
    ) == set(IMPORT_MODES.values())


def test_page_editor_renders_with_and_without_source(db):
    at_empty = _run_page("app.modules.page_editor.page")
    _assert_ok(at_empty)

    from app.services import import_service
    from tests.helpers import make_questions_pdf

    imp = import_service.import_exam_pdf("single_q", make_questions_pdf(count=3), "工作台冒烟.pdf")
    assert imp.ok
    sid = imp.data["source_id"]

    at = _run_page(
        "app.modules.page_editor.page",
        preset=f"st.session_state.setdefault('editor_source_id', '{sid}')",
    )
    _assert_ok(at)
    assert at.selectbox(key="ed_src_select").value == sid


def test_question_browser_range_select_batch_tag_and_editor(db):
    from app.repositories import question_repo
    from app.services import import_service, tag_service, workbench_service
    from tests.helpers import make_questions_pdf

    imp = import_service.import_exam_pdf("single_q", make_questions_pdf(count=4), "题库范围冒烟.pdf")
    assert imp.ok
    sid = imp.data["source_id"]
    plan = workbench_service.load_or_analyze(sid).data
    commit = workbench_service.commit_plan(sid, plan["boxes"])
    assert commit.ok
    qids = commit.data["question_ids"]
    assert len(qids) == 4

    at = _run_page(
        "app.modules.question_browser.page",
        preset=f"st.session_state.setdefault('qb_src', '{sid}')",
    )
    _assert_ok(at)

    # 按题号范围 1-2 快捷勾选
    at.text_input(key="qb_rng_inp").set_value("1-2").run()
    _assert_ok(at)
    at.button(key="qb_rng_btn").click().run()
    _assert_ok(at)
    assert at.checkbox(key=f"qb_sel_{qids[0]}").value is True
    assert at.checkbox(key=f"qb_sel_{qids[1]}").value is True
    assert at.checkbox(key=f"qb_sel_{qids[2]}").value is False

    # 批量设置题型为选择题，并随手输入新标签自动创建绑定
    at.selectbox(key="qb_b_type").set_value("choice").run()
    _assert_ok(at)
    at.button(key="qb_b_apply_meta").click().run()
    _assert_ok(at)
    assert question_repo.get_question(qids[0])["question_type"] == "choice"
    assert question_repo.get_question(qids[2])["question_type"] == "unset"

    # 展开单屏编辑器并保存修改
    at.button(key=f"qb_edbtn_{qids[0]}").click().run()
    _assert_ok(at)
    at.text_input(key=f"ed_newtags_{qids[0]}").set_value("八上数学, 期中必考").run()
    at.text_area(key=f"ed_ans_txt_{qids[0]}").set_value("A").run()
    at.button(key=f"ed_save_all_{qids[0]}").click().run()
    _assert_ok(at)
    tag_names = {t["name"] for t in tag_service.tags_for_question(qids[0])}
    assert {"八上数学", "期中必考"} <= tag_names


def test_paper_builder_manual_modes_and_export(db):
    from app.services import paper_service
    from tests.helpers import seed_question

    q1, _ = seed_question("组卷UI_1.pdf", "题1")
    q2, _ = seed_question("组卷UI_2.pdf", "题2")
    pid = paper_service.create("UI组卷测试", paper_mode="practice").data["paper_id"]
    paper_service.add_questions(pid, [q1, q2])

    at = _run_page(
        "app.modules.paper_builder.page",
        preset=f"st.session_state.setdefault('paper_current', '{pid}')",
    )
    _assert_ok(at)

    # 点击生成学生版与答案解析版 PDF
    at.button(key=f"paper_gen_stu_{pid}").click().run()
    _assert_ok(at)
    at.button(key=f"paper_gen_ans_{pid}").click().run()
    _assert_ok(at)
    assert len(at.get("download_button")) >= 2


def test_settings_backup_and_dict_tabs_render(db):
    at = _run_page("app.modules.settings.page")
    _assert_ok(at)
    assert len(at.tabs) == 3

    at.button(key="set_bk_now").click().run()
    _assert_ok(at)
    assert any("备份完成" in str(s.value) for s in at.success)


def test_targeted_practice_ability_level_and_live_rematch_filter(db):
    """验证「🎯 错题巩固」即时难度微调条与「🔄 按新条件重筛」及学生平时水平档位完整生效。"""
    from app.services import question_service, student_practice_service, tag_service
    from tests.helpers import seed_question

    def _ensure_tag(name: str, color: str = "blue") -> str:
        r = tag_service.create_tag(name, color=color)
        if r.ok and r.data:
            return r.data["tag_id"]
        return next(t["tag_id"] for t in tag_service.list_tags() if t["name"] == name)

    tid = _ensure_tag("一次函数滤水UI", "blue")
    q_low, _ = seed_question("筛选UI卷.pdf", "一次函数滤水UI入门 y=2x+1 当 x=3 时 y=___")
    question_service.update_question(
        q_low, {"subject_id": "math", "question_type": "fill", "difficulty": 1, "difficulty_set": 1, "source_question_no": 8}
    )
    tag_service.set_question_tags(q_low, [tid])

    q_high, _ = seed_question("筛选UI卷.pdf", "一次函数滤水UI：滤水壶净水区与蓄水区动态分段函数解析式")
    question_service.update_question(
        q_high, {"subject_id": "math", "question_type": "answer", "difficulty": 5, "difficulty_set": 1, "source_question_no": 26}
    )
    tag_service.set_question_tags(q_high, [tid])

    stu = student_practice_service.create_or_get_student("周测试", "初二", ability_level="advanced").data["student"]

    at = _run_page(
        "app.modules.targeted_practice.page",
        preset=f"st.session_state.setdefault('tp_active_stu', '{stu['student_id']}')",
    )
    _assert_ok(at)

    # 粘贴诊断报告并点击匹配 -> 因学生为 advanced（冲刺拔高），D1 入门题被硬拦截，只推荐 D5 题
    at.text_area(key="tp_diag_input").set_value(
        "学生姓名：周测试\n学科：数学\n薄弱知识点：一次函数滤水UI\n建议题量：5\n滤水壶分段建模"
    ).run()
    at.button(key="tp_btn_match").click().run()
    _assert_ok(at)
    assert at.slider(key="tp_flt_diff").value == (3, 5)
    assert at.checkbox(key=f"tp_sel_{q_high}").value is True
    assert not any(c.key == f"tp_sel_{q_low}" for c in at.checkbox)

    # 在即时筛选微调条中把难度改为 (1, 2) 并点击「🔄 按新条件重筛」-> 立即切换为只推 D1 基础题
    at.slider(key="tp_flt_diff").set_value((1, 2)).run()
    at.button(key="tp_btn_rematch").click().run()
    _assert_ok(at)
    assert at.checkbox(key=f"tp_sel_{q_low}").value is True
    assert not any(c.key == f"tp_sel_{q_high}" for c in at.checkbox)
