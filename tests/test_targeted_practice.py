"""多学生错题诊断解析、做题记录隔离避重、二刷放行、卷首提醒框 PDF 与 CLI 全链路测试。"""
from __future__ import annotations

from pathlib import Path

import pymupdf


def test_multi_student_dedup_repractice_and_intro_box_pdf(db):
    from app.services import (
        paper_pdf_service,
        paper_service,
        question_service,
        student_practice_service,
        tag_service,
    )
    from tests.helpers import seed_question

    # 准备 3 道同一薄弱知识点的题目
    t_res = tag_service.create_tag("一次函数平移专项", color="blue")
    tid = t_res.data["tag_id"]
    seeded_qids: list[str] = []
    for idx in range(1, 4):
        qid, _ = seed_question(f"函数题源_{idx}.pdf", f"将直线 y=2x+{idx} 向上平移 3 个单位")
        question_service.update_question(
            qid,
            {
                "subject_id": "math",
                "question_type": "choice" if idx < 3 else "fill",
                "difficulty": idx,
                "difficulty_set": 1,
                "source_question_no": idx,
            },
        )
        tag_service.set_question_tags(qid, [tid])
        seeded_qids.append(qid)

    q1, q2, q3 = seeded_qids

    # 1. 解析 Gemini《错题诊断报告》
    report_txt = (
        "=== 错题诊断报告 ===\n"
        "学生姓名：张子轩\n"
        "学科：数学\n"
        "建议卷名：张子轩-一次函数平移巩固卷（一）\n"
        "薄弱知识点：一次函数平移专项\n"
        "建议题型：选择题, 填空题\n"
        "建议难度：1-3\n"
        "建议题量：2\n"
        "【卷首审题提醒】\n"
        "1. 平移口诀：左加右减自变量，上加下减常数项。\n"
        "2. 注意看清题目是沿 x 轴平移还是沿 y 轴平移。\n"
        "=== 结束 ==="
    )
    parsed = student_practice_service.parse_diagnosis_report(report_txt)
    assert parsed["student_name"] == "张子轩"
    assert parsed["subject_id"] == "math"
    assert "一次函数平移专项" in parsed["weak_points"]
    assert "左加右减自变量" in parsed["intro_note"]
    assert parsed["target_count"] == 2

    # 2. 为张子轩首次匹配并建立第 1 份巩固卷（选 q1, q2）
    stu_a = student_practice_service.create_or_get_student("张子轩", "初二").data["student"]
    stu_b = student_practice_service.create_or_get_student("李雨桐", "初二").data["student"]

    m_first = student_practice_service.recommend_questions(
        student_id=stu_a["student_id"],
        subject_id="math",
        weak_points=["一次函数平移专项"],
        target_count=2,
    )
    first_ids = [r["question_id"] for r in m_first["recommended"]]
    assert len(first_ids) == 2

    build_1 = student_practice_service.create_targeted_paper(
        paper_name=parsed["paper_title"],
        question_ids=[q1, q2],
        student_id=stu_a["student_id"],
        subject_id="math",
        intro_note=parsed["intro_note"],
        show_intro_note=True,
        diagnosis_raw=report_txt,
        generate_pdfs=True,
    )
    assert build_1.ok
    pid_1 = build_1.data["paper_id"]
    stu_pdf_1 = Path(build_1.data["student_pdf_path"])
    assert stu_pdf_1.exists()

    # 验证学生版 PDF 卷首确实印出了「薄弱点与审题提醒」框及学生姓名
    with pymupdf.open(stu_pdf_1) as doc:
        page1_text = doc[0].get_text()
    assert "张子轩" in page1_text
    assert "薄弱点与审题提醒" in page1_text
    assert "左加右减自变量" in page1_text

    # 验证关闭卷首提醒开关后重新导出学生版 PDF，不再印出提醒框
    paper_service.set_intro_note(pid_1, parsed["intro_note"], show_intro_note=False)
    paper_pdf_service.generate(pid_1, "student")
    with pymupdf.open(stu_pdf_1) as doc2:
        page1_text_hidden = doc2[0].get_text()
    assert "左加右减自变量" not in page1_text_hidden

    # 验证同一 paper_id 重复生成 PDF 不会重复虚增练习次数（仍为 1 次）
    hist_a = student_practice_service.list_student_history(stu_a["student_id"])
    assert len(hist_a) == 2
    assert all(int(h["practice_count"]) == 1 for h in hist_a)

    # 3. 再次为张子轩抽题：q1, q2 必须被自动避开，只推荐尚未做过的 q3！
    m_second_a = student_practice_service.recommend_questions(
        student_id=stu_a["student_id"],
        subject_id="math",
        weak_points=["一次函数平移专项"],
        target_count=3,
    )
    rec_a2_ids = [r["question_id"] for r in m_second_a["recommended"]]
    assert q1 not in rec_a2_ids
    assert q2 not in rec_a2_ids
    assert q3 in rec_a2_ids
    assert m_second_a["skipped_practiced_count"] >= 2

    # 4. 为另一位学生「李雨桐」抽题：她的做题记录独立，q1, q2, q3 全部可选！
    m_first_b = student_practice_service.recommend_questions(
        student_id=stu_b["student_id"],
        subject_id="math",
        weak_points=["一次函数平移专项"],
        target_count=3,
    )
    rec_b_ids = {r["question_id"] for r in m_first_b["recommended"]}
    assert {q1, q2, q3} <= rec_b_ids

    # 5. 二刷放行机制：将张子轩的 q1 设为「允许重抽」，则 q1 重新进入张子轩的推荐列表；
    #    生成新卷后 practice_count 升为 2 且自动恢复避重状态！
    q1_hist = next(h for h in hist_a if h["question_id"] == q1)
    student_practice_service.set_question_repractice(q1_hist["history_id"], True)

    m_repractice = student_practice_service.recommend_questions(
        student_id=stu_a["student_id"],
        subject_id="math",
        weak_points=["一次函数平移专项"],
        target_count=3,
    )
    assert q1 in {r["question_id"] for r in m_repractice["recommended"]}
    assert q2 not in {r["question_id"] for r in m_repractice["recommended"]}

    build_2 = student_practice_service.create_targeted_paper(
        paper_name="张子轩-二刷强化卷",
        question_ids=[q1, q3],
        student_id=stu_a["student_id"],
        subject_id="math",
        generate_pdfs=True,
    )
    assert build_2.ok
    hist_a_after = {
        h["question_id"]: h
        for h in student_practice_service.list_student_history(stu_a["student_id"])
    }
    assert int(hist_a_after[q1]["practice_count"]) == 2
    assert int(hist_a_after[q1]["allow_repractice"]) == 0


def test_targeted_paper_cli_commands(db, capsys):
    import json
    import targeted_paper_cli
    from app.services import question_service, tag_service
    from tests.helpers import seed_question

    qid, _ = seed_question("CLI测试源.pdf", "光的折射规律实验探究")
    question_service.update_question(qid, {"subject_id": "physics", "difficulty": 3, "difficulty_set": 1})
    tid = tag_service.create_tag("光的折射_CLI", color="green").data["tag_id"]
    tag_service.set_question_tags(qid, [tid])

    # 1) search
    rc_s = targeted_paper_cli.main.__wrapped__ if hasattr(targeted_paper_cli.main, "__wrapped__") else None
    del rc_s
    import sys
    old_argv = sys.argv[:]
    try:
        sys.argv = ["targeted_paper_cli.py", "search", "--student", "王同学", "--subject", "物理", "--weak", "光的折射_CLI"]
        assert targeted_paper_cli.main() == 0
        out_s = json.loads(capsys.readouterr().out)
        assert any(c["question_id"] == qid for c in out_s["candidates"])

        # 2) build
        sys.argv = [
            "targeted_paper_cli.py", "build",
            "--student", "王同学",
            "--title", "王同学-折射巩固卷",
            "--subject", "物理",
            "--qids", qid,
            "--intro", "注意空气中角总是大角。",
        ]
        assert targeted_paper_cli.main() == 0
        out_b = json.loads(capsys.readouterr().out)
        assert out_b["ok"] is True
        assert Path(out_b["data"]["student_pdf_path"]).exists()

        # 3) catalog 验证王同学已避重 qid
        sys.argv = ["targeted_paper_cli.py", "catalog", "--student", "王同学"]
        assert targeted_paper_cli.main() == 0
        out_c = json.loads(capsys.readouterr().out)
        assert qid in out_c["queried_student_blocked_qids"]

        # 4) note-add 保存王同学的 Gemini 阶段分析结论，并通过 catalog 读取历史结论
        sys.argv = [
            "targeted_paper_cli.py", "note-add",
            "--student", "王同学",
            "--subject", "物理",
            "--title", "第14周光学测验总结",
            "--date", "2026-12-03",
            "--weak", "光的折射_CLI",
            "--text", "上周光学测验中折射角与入射角大小关系判断易混，建议强化空气与水界面光路作图。",
        ]
        assert targeted_paper_cli.main() == 0
        out_n = json.loads(capsys.readouterr().out)
        assert out_n["ok"] is True

        sys.argv = ["targeted_paper_cli.py", "catalog", "--student", "王同学"]
        assert targeted_paper_cli.main() == 0
        out_c2 = json.loads(capsys.readouterr().out)
        assert len(out_c2["queried_student_diagnosis_notes"]) >= 1
        assert "第14周光学测验总结" in out_c2["queried_student_diagnosis_notes"][0]["title"]
    finally:
        sys.argv = old_argv


def test_student_diagnosis_notes_archive_isolated_recall_and_followup_prompt(db):
    from app.services import question_service, student_practice_service, tag_service
    from tests.helpers import seed_question

    t1 = tag_service.create_tag("一次函数平移_档案", color="blue").data["tag_id"]
    t2 = tag_service.create_tag("等腰三角形分类_档案", color="orange").data["tag_id"]

    q1, _ = seed_question("档案题源1.pdf", "直线 y=3x-1 向左平移 2 个单位")
    question_service.update_question(q1, {"subject_id": "math", "question_type": "choice", "difficulty": 2, "difficulty_set": 1})
    tag_service.set_question_tags(q1, [t1])

    q2, _ = seed_question("档案题源2.pdf", "等腰三角形一腰上的高与腰长之比为 1:2，求顶角")
    question_service.update_question(q2, {"subject_id": "math", "question_type": "fill", "difficulty": 3, "difficulty_set": 1})
    tag_service.set_question_tags(q2, [t2])

    stu_a = student_practice_service.create_or_get_student("陈沐阳", "初二").data["student"]
    stu_b = student_practice_service.create_or_get_student("周语嫣", "初二").data["student"]

    # 1. 保存陈沐阳上周（第14周）与周语嫣各自独立的 Gemini 分析结论
    week1_text = (
        "=== 错题诊断报告 ===\n"
        "学生姓名：陈沐阳\n"
        "学科：数学\n"
        "薄弱知识点：一次函数平移_档案\n"
        "【阶段结论与针对性建议】\n"
        "上周周测反映一次函数左右平移符号经常写反，对自变量括号加减理解不牢。\n"
        "【卷首审题提醒】\n"
        "1. 左右平移只改 x 括号内：左加右减。\n"
        "=== 结束 ==="
    )
    r_save_a1 = student_practice_service.save_diagnosis_note(
        student_id=stu_a["student_id"],
        title="上周第14周周测分析",
        conclusion_text=week1_text,
        recorded_date="2026-12-03",
    )
    assert r_save_a1.ok
    note_a1_id = r_save_a1.data["note_id"]

    r_save_b1 = student_practice_service.save_diagnosis_note(
        student_id=stu_b["student_id"],
        title="周语嫣物理光学诊断",
        subject_id="physics",
        weak_points=["凸透镜成像"],
        conclusion_text="凸透镜焦距与物距关系记忆模糊，动态移动题容易判断反方向。",
        recorded_date="2026-12-04",
    )
    assert r_save_b1.ok

    # 验证不同学生档案严格隔离，且学生列表统计出各自 note_count
    notes_a = student_practice_service.list_diagnosis_notes(stu_a["student_id"])
    notes_b = student_practice_service.list_diagnosis_notes(stu_b["student_id"])
    assert len(notes_a) == 1
    assert len(notes_b) == 1
    assert "一次函数平移_档案" in notes_a[0]["weak_points"]
    assert "凸透镜成像" not in notes_a[0]["conclusion_text"]

    stu_stats = {s["student_id"]: s for s in student_practice_service.list_students()}
    assert int(stu_stats[stu_a["student_id"]]["note_count"]) == 1
    assert int(stu_stats[stu_b["student_id"]]["note_count"]) == 1

    # 2. 生成发给 Gemini 的「结合历史问题＋本周新卷连续诊断」提示词
    prompt_bundle = student_practice_service.build_gemini_followup_prompt(stu_a["student_id"])
    assert "陈沐阳" in prompt_bundle["followup_prompt"]
    assert "2026-12-03" in prompt_bundle["followup_prompt"]
    assert "上周第14周周测分析" in prompt_bundle["followup_prompt"]
    assert "一次函数左右平移符号经常写反" in prompt_bundle["followup_prompt"]
    assert "周语嫣" not in prompt_bundle["followup_prompt"]
    assert "凸透镜成像" not in prompt_bundle["followup_prompt"]
    assert "改善" in prompt_bundle["followup_prompt"]

    # 3. 本周（第15周）Gemini 结合上周问题与新试卷给出新结论，保存并支持合并多条历史结论调用抽题
    week2_text = (
        "结合上周问题与本周单元卷复盘：一次函数平移已明显好转，但遇到含参平移仍需巩固；"
        "本周新暴露出等腰三角形高在外部时漏掉钝角情况的分类讨论问题。\n"
        "薄弱知识点：等腰三角形分类_档案\n"
        "【卷首审题提醒】\n"
        "1. 无图几何题遇等腰三角形的高，先分锐角、直角、钝角画草图。"
    )
    r_save_a2 = student_practice_service.save_diagnosis_note(
        student_id=stu_a["student_id"],
        title="本周第15周单元卷连续诊断",
        subject_id="math",
        conclusion_text=week2_text,
        recorded_date="2026-12-10",
    )
    assert r_save_a2.ok
    note_a2_id = r_save_a2.data["note_id"]

    # 支持编辑已保存的记录
    r_upd = student_practice_service.update_diagnosis_note(
        note_a2_id,
        title="第15周单元卷连续诊断（已修订）",
        conclusion_text=week2_text,
        subject_id="math",
        weak_points=["等腰三角形分类_档案"],
        recorded_date="2026-12-10",
    )
    assert r_upd.ok

    # 合并上周 + 本周两条记录一键调用抽题，应同时覆盖 q1 与 q2
    recalled = student_practice_service.combine_diagnosis_notes_for_matching([note_a1_id, note_a2_id])
    assert recalled.ok
    assert {"一次函数平移_档案", "等腰三角形分类_档案"} <= set(recalled.data["weak_points"])
    rec_qids = {r["question_id"] for r in recalled.data["matched"]["recommended"]}
    assert {q1, q2} <= rec_qids
    assert "左加右减" in recalled.data["intro_note"]
    assert "无图几何题" in recalled.data["intro_note"]

    # 4. 先保存结论再点生成巩固卷时自动去重并补绑 paper_id（不产生重复记录）
    build_res = student_practice_service.create_targeted_paper(
        paper_name="张子轩-第15周综合巩固",
        question_ids=[q1, q2],
        student_id=stu_a["student_id"],
        subject_id="math",
        diagnosis_raw=week2_text,
        save_to_student_notes=True,
        generate_pdfs=False,
    )
    assert build_res.ok
    notes_after_build = student_practice_service.list_diagnosis_notes(stu_a["student_id"])
    assert len(notes_after_build) == 2
    latest_note = next(n for n in notes_after_build if n["note_id"] == note_a2_id)
    assert latest_note["paper_id"] == build_res.data["paper_id"]

    # 5. 删除单条记录不影响学生与另一条记录
    assert student_practice_service.delete_diagnosis_note(note_a1_id).ok
    assert len(student_practice_service.list_diagnosis_notes(stu_a["student_id"])) == 1


def test_same_student_math_and_physics_subject_isolation(db):
    """同一名学生同时有数学与物理分析档案时，必须按学科彻底隔离、单科锁定提示词并拦截跨科混拼。"""
    from app.services import student_practice_service

    stu = student_practice_service.create_or_get_student("林思远", "初二").data["student"]
    sid = stu["student_id"]

    # 1. 保存数学记录（显式学科）与物理记录（自由文本自动关键词推断物理）
    r_m1 = student_practice_service.save_diagnosis_note(
        student_id=sid,
        title="第14周数学周测",
        subject_id="math",
        weak_points=["全等三角形"],
        conclusion_text="全等三角形辅助线倍长中线思路不熟，几何证明跳步严重。",
        recorded_date="2026-12-03",
    )
    assert r_m1.ok
    math_n1 = r_m1.data["note_id"]

    r_p1 = student_practice_service.save_diagnosis_note(
        student_id=sid,
        title="第14周物理光学测试",
        conclusion_text="本周物理卷暴露出凸透镜成像规律与平面镜作图易混，折射角大小关系频繁写反。",
        recorded_date="2026-12-05",
    )
    assert r_p1.ok
    phys_n1 = r_p1.data["note_id"]
    assert r_p1.data["note"]["subject_id"] == "physics"

    # 再保存一条无法推断学科的纯通用记录，验证 unset 分组精确筛查
    r_u1 = student_practice_service.save_diagnosis_note(
        student_id=sid,
        title="考前习惯提醒",
        conclusion_text="答题卡填涂注意核对题号，交卷前留五分钟检查漏题。",
        recorded_date="2026-12-06",
    )
    assert r_u1.ok
    assert r_u1.data["note"]["subject_id"] == "unset"

    # 2. 按学科精确过滤与计数
    counts = student_practice_service.count_diagnosis_notes_by_subject(sid)
    assert counts["math"] == 1
    assert counts["physics"] == 1
    assert counts["unset"] == 1

    math_notes = student_practice_service.list_diagnosis_notes(sid, subject_id="math")
    phys_notes = student_practice_service.list_diagnosis_notes(sid, subject_id="physics")
    unset_notes = student_practice_service.list_diagnosis_notes(sid, subject_id="unset")
    assert [n["note_id"] for n in math_notes] == [math_n1]
    assert [n["note_id"] for n in phys_notes] == [phys_n1]
    assert len(unset_notes) == 1

    # 3. 连续追踪提示词严格按单学科生成并锁定学科抬头
    m_prompt = student_practice_service.build_gemini_followup_prompt(sid, subject_id="math")
    assert not m_prompt.get("mixed_subjects")
    assert m_prompt["subject_id"] == "math"
    assert m_prompt["subject_name"] == "数学"
    assert "全等三角形" in m_prompt["followup_prompt"]
    assert "凸透镜成像" not in m_prompt["followup_prompt"]
    assert "学科：数学" in m_prompt["followup_prompt"]

    p_prompt = student_practice_service.build_gemini_followup_prompt(sid, subject_id="physics")
    assert not p_prompt.get("mixed_subjects")
    assert p_prompt["subject_id"] == "physics"
    assert p_prompt["subject_name"] == "物理"
    assert "凸透镜成像" in p_prompt["followup_prompt"]
    assert "全等三角形" not in p_prompt["followup_prompt"]
    assert "学科：物理" in p_prompt["followup_prompt"]

    # 未传 subject_id 时，也应自动锁定该生最近一条具体学科（physics），绝不把数学和物理拼进同一个对话框
    auto_prompt = student_practice_service.build_gemini_followup_prompt(sid)
    assert not auto_prompt.get("mixed_subjects")
    assert auto_prompt["subject_id"] == "physics"
    assert "凸透镜成像" in auto_prompt["followup_prompt"]
    assert "全等三角形" not in auto_prompt["followup_prompt"]

    # 4. 跨学科防呆拦截：同时传数学+物理 note_ids 时，禁止拼提示词、禁止合并抽题
    mixed_prompt = student_practice_service.build_gemini_followup_prompt(sid, note_ids=[math_n1, phys_n1])
    assert mixed_prompt["mixed_subjects"] is True
    assert mixed_prompt["followup_prompt"] == ""
    assert "数学" in mixed_prompt["error"] and "物理" in mixed_prompt["error"]

    mixed_comb = student_practice_service.combine_diagnosis_notes_for_matching([math_n1, phys_n1])
    assert not mixed_comb.ok
    assert "多" in mixed_comb.message or "学科" in mixed_comb.message


def test_single_vs_continuous_diagnosis_archive_merge_and_snowball(db):
    """验证单次考试分析与多次合并连续分析结论的独立存储、溯源关联、合并提示词与滚雪球追评。"""
    from app.services import question_service, student_practice_service, tag_service
    from tests.helpers import seed_question

    t_wp = tag_service.create_tag("勾股定理逆定理_连续", color="orange").data["tag_id"]
    q_math, _ = seed_question("连续追踪题源.pdf", "判断三边长是否构成直角三角形并求面积")
    question_service.update_question(q_math, {"subject_id": "math", "difficulty": 3, "difficulty_set": 1})
    tag_service.set_question_tags(q_math, [t_wp])

    stu = student_practice_service.create_or_get_student("顾知行", "初二").data["student"]
    sid = stu["student_id"]

    # 1. 保存两次数学单次考试分析 + 一次物理单次考试分析
    r_m1 = student_practice_service.save_diagnosis_note(
        student_id=sid,
        title="第13周数学周测",
        subject_id="math",
        note_kind="single",
        weak_points=["一次函数图像"],
        conclusion_text="一次函数象限判断漏掉 k<0 情况，画图不够规范。",
        recorded_date="2026-12-01",
    )
    r_m2 = student_practice_service.save_diagnosis_note(
        student_id=sid,
        title="第14周数学月考",
        subject_id="math",
        note_kind="single",
        weak_points=["一次函数图像", "勾股定理逆定理_连续"],
        conclusion_text="一次函数 k<0 仍有漏解，且新暴露勾股定理逆定理书写缺少平方和验证步骤。",
        recorded_date="2026-12-08",
    )
    r_p1 = student_practice_service.save_diagnosis_note(
        student_id=sid,
        title="第14周物理声光测试",
        subject_id="physics",
        note_kind="single",
        weak_points=["光的折射"],
        conclusion_text="空气斜射入水中折射角大小判断反了。",
        recorded_date="2026-12-09",
    )
    assert r_m1.ok and r_m2.ok and r_p1.ok
    m1_id, m2_id, p1_id = r_m1.data["note_id"], r_m2.data["note_id"], r_p1.data["note_id"]

    # 2. 生成「多次考试合并连续分析」提示词（仅限单学科）
    merge_bundle = student_practice_service.build_continuous_merge_prompt_bundle(
        sid, note_ids=[m1_id, m2_id], subject_id="math"
    )
    assert not merge_bundle["mixed_subjects"]
    assert merge_bundle["subject_id"] == "math"
    assert "第13周数学周测" in merge_bundle["merge_prompt"]
    assert "第14周数学月考" in merge_bundle["merge_prompt"]
    assert "顽固" in merge_bundle["merge_prompt"]
    assert "连续分析" in merge_bundle["merge_prompt"]
    assert "光的折射" not in merge_bundle["merge_prompt"]

    # 跨学科合并必须被拦截
    bad_merge = student_practice_service.build_continuous_merge_prompt_bundle(
        sid, note_ids=[m1_id, p1_id]
    )
    assert bad_merge["mixed_subjects"] is True
    assert bad_merge["merge_prompt"] == ""

    # 3. 保存 Gemini 合并总结后的「连续分析结论」，并记录合并来源 [m1_id, m2_id]
    cont_text = (
        "=== 错题诊断报告 ===\n"
        "分析类型：连续分析结论\n"
        "学生姓名：顾知行\n"
        "学科：数学\n"
        "薄弱知识点：勾股定理逆定理_连续, 一次函数图像\n"
        "【阶段连续总评】\n"
        "- 已改善问题：画图规范性明显提高。\n"
        "- 顽固反复问题：一次函数含参 k 符号分类连续两次出错。\n"
        "- 近期新暴露问题：勾股定理逆定理书写缺平方验证。\n"
        "【卷首审题提醒】\n"
        "1. 含参一次函数先分 k>0 与 k<0 讨论。\n"
        "=== 结束 ==="
    )
    r_cont = student_practice_service.save_diagnosis_note(
        student_id=sid,
        title="12月上旬数学连续阶段总结",
        subject_id="math",
        note_kind="continuous",
        source_note_ids=[m1_id, m2_id],
        conclusion_text=cont_text,
        recorded_date="2026-12-10",
    )
    assert r_cont.ok
    cont_id = r_cont.data["note_id"]

    # 4. 验证按 note_kind 严格分流、计数与来源溯源信息
    counts = student_practice_service.count_diagnosis_notes_by_kind(sid, subject_id="math")
    assert counts == {"single": 2, "continuous": 1}

    singles = student_practice_service.list_diagnosis_notes(sid, subject_id="math", note_kind="single")
    conts = student_practice_service.list_diagnosis_notes(sid, subject_id="math", note_kind="continuous")
    assert len(singles) == 2
    assert len(conts) == 1
    assert conts[0]["note_id"] == cont_id
    assert conts[0]["source_note_ids"] == [m1_id, m2_id]
    assert [m["title"] for m in conts[0]["source_notes_meta"]] == ["第13周数学周测", "第14周数学月考"]

    # 置顶最新连续结论按学科隔离：数学有，物理为空
    assert student_practice_service.get_latest_continuous_note(sid, subject_id="math")["note_id"] == cont_id
    assert student_practice_service.get_latest_continuous_note(sid, subject_id="physics") is None

    # 5. 再新增第 15 周数学单次考试后，滚雪球提示词应组合「最新连续总评 + 第15周新考」，且不混入物理
    r_m3 = student_practice_service.save_diagnosis_note(
        student_id=sid,
        title="第15周数学随堂测",
        subject_id="math",
        note_kind="single",
        weak_points=["勾股定理逆定理_连续"],
        conclusion_text="本次逆定理书写规范已改善，但折叠求边长方程列错。",
        recorded_date="2026-12-15",
    )
    assert r_m3.ok
    snow = student_practice_service.build_snowball_followup_prompt(sid, subject_id="math")
    assert "12月上旬数学连续阶段总结" in snow["followup_prompt"]
    assert "第15周数学随堂测" in snow["followup_prompt"]
    assert "第13周数学周测" not in snow["followup_prompt"]  # 已被连续总结消化，无需重复堆砌旧卷
    assert "光的折射" not in snow["followup_prompt"]

    # 6. 直接拿连续分析结论去抽巩固题，应精准命中 q_math
    recalled = student_practice_service.combine_diagnosis_notes_for_matching([cont_id])
    assert recalled.ok
    assert q_math in {r["question_id"] for r in recalled.data["matched"]["recommended"]}


def test_rolling_archive_state_auto_lifecycle(db):
    """验证滚动累计结论自动状态机：空 -> 单考1次 -> 2次首次合并 -> 更新后待新卷 -> 加第3次自动待累计 -> 再更新旧版归档。"""
    from app.services import student_practice_service

    stu = student_practice_service.create_or_get_student("陆明远", "初二").data["student"]
    sid = stu["student_id"]

    # 1. 初始为空
    st0 = student_practice_service.get_rolling_archive_state(sid, subject_id="math")
    assert st0["action_mode"] == "empty"
    assert st0["latest_rolling"] is None
    assert st0["pending_single_notes"] == []

    # 2. 录入第 1 次单考
    n1 = student_practice_service.save_diagnosis_note(
        student_id=sid,
        title="第1次周测",
        subject_id="math",
        note_kind="single",
        conclusion_text="一次函数象限符号易错。",
        recorded_date="2026-12-01",
    ).data["note_id"]
    st1 = student_practice_service.get_rolling_archive_state(sid, subject_id="math")
    assert st1["action_mode"] == "single_only"
    assert len(st1["pending_single_notes"]) == 1
    assert "第1次周测" in st1["auto_prompt"]

    # 3. 录入第 2 次单考 -> 自动进入 first_roll，一键拼好前 2 次
    n2 = student_practice_service.save_diagnosis_note(
        student_id=sid,
        title="第2次月考",
        subject_id="math",
        note_kind="single",
        conclusion_text="一次函数仍有错，新暴露勾股折叠问题。",
        recorded_date="2026-12-10",
    ).data["note_id"]
    st2 = student_practice_service.get_rolling_archive_state(sid, subject_id="math")
    assert st2["action_mode"] == "first_roll"
    assert [x["note_id"] for x in st2["pending_single_notes"]] == [n1, n2]
    assert st2["all_covered_single_ids"] == [n1, n2]
    assert "第1次周测" in st2["auto_prompt"] and "第2次月考" in st2["auto_prompt"]

    # 4. 保存第 1 版滚动累计结论 -> 全部已累计，进入 ready_for_next_exam
    c1 = student_practice_service.save_diagnosis_note(
        student_id=sid,
        title="12月中期滚动累计结论",
        subject_id="math",
        note_kind="continuous",
        source_note_ids=st2["all_covered_single_ids"],
        conclusion_text="滚动累计：一次函数符号顽固，勾股折叠需加强。",
        recorded_date="2026-12-11",
    ).data["note_id"]
    st3 = student_practice_service.get_rolling_archive_state(sid, subject_id="math")
    assert st3["action_mode"] == "ready_for_next_exam"
    assert st3["latest_rolling"]["note_id"] == c1
    assert st3["older_rolling"] == []
    assert st3["pending_single_notes"] == []
    assert st3["merged_single_ids"] == {n1, n2}

    # 5. 再录入第 3 次单考 -> 自动识别只有 n3 待加入，进入 roll_update，拼好「c1 + n3」
    n3 = student_practice_service.save_diagnosis_note(
        student_id=sid,
        title="第3次单元测",
        subject_id="math",
        note_kind="single",
        conclusion_text="折叠有进步，但斜边中线证明不规范。",
        recorded_date="2026-12-20",
    ).data["note_id"]
    st4 = student_practice_service.get_rolling_archive_state(sid, subject_id="math")
    assert st4["action_mode"] == "roll_update"
    assert [x["note_id"] for x in st4["pending_single_notes"]] == [n3]
    assert "12月中期滚动累计结论" in st4["auto_prompt"]
    assert "第3次单元测" in st4["auto_prompt"]
    assert "第1次周测" not in st4["auto_prompt"]  # 已消化在 c1 中，不重复堆砌

    # 6. 更新为第 2 版滚动累计结论 -> c1 退居 older_rolling，n1/n2/n3 全部标为已累计
    c2 = student_practice_service.save_diagnosis_note(
        student_id=sid,
        title="12月下旬滚动累计结论",
        subject_id="math",
        note_kind="continuous",
        source_note_ids=st4["all_covered_single_ids"],
        conclusion_text="滚动累计更新：折叠已改善，重点攻坚一次函数与斜边中线。",
        recorded_date="2026-12-21",
    ).data["note_id"]
    st5 = student_practice_service.get_rolling_archive_state(sid, subject_id="math")
    assert st5["action_mode"] == "ready_for_next_exam"
    assert st5["latest_rolling"]["note_id"] == c2
    assert [x["note_id"] for x in st5["older_rolling"]] == [c1]
    assert st5["pending_single_notes"] == []
    assert st5["merged_single_ids"] == {n1, n2, n3}


def test_high_level_student_precision_matching_and_hard_difficulty_floor(db):
    """复现并锁定高分段学生（如 80+ 冲刺拔高）出题不混入入门题、细粒度考法优先、薄弱点均衡覆盖。"""
    from app.services import question_service, student_practice_service, tag_service
    from tests.helpers import seed_question

    def _ensure_tag(name: str, color: str = "blue") -> str:
        r = tag_service.create_tag(name, color=color)
        if r.ok and r.data:
            return r.data["tag_id"]
        return next(t["tag_id"] for t in tag_service.list_tags() if t["name"] == name)

    t_func = _ensure_tag("一次函数", "blue")
    t_mid = _ensure_tag("直角三角形斜边中线", "orange")
    t_fold = _ensure_tag("勾股定理", "green")

    def _add_q(src: str, text: str, qtype: str, diff: int, qno: int, tids: list[str]) -> str:
        qid, _ = seed_question(src, text)
        question_service.update_question(
            qid,
            {
                "subject_id": "math",
                "question_type": qtype,
                "difficulty": diff,
                "difficulty_set": 1,
                "source_question_no": qno,
            },
        )
        tag_service.set_question_tags(qid, tids)
        return qid

    # 1. 入门/常规 D1-D3 题（只带大标签「一次函数」或 D2 斜边中线基础填空）
    q_basic_d1 = _add_q("卷A.pdf", "已知一次函数 y=kx+1，当 x 增加 2 时 y 减少 5，求 k", "fill", 1, 9, [t_func])
    q_basic_d2 = _add_q("卷A.pdf", "Rt△ABC中，CE是斜边中线，CE=5，求AB", "fill", 2, 12, [t_mid, t_fold])
    q_basic_d3_1 = _add_q("卷A.pdf", "画一次函数图像并向上平移 4 个单位", "answer", 3, 21, [t_func])
    q_basic_d3_2 = _add_q("卷B.pdf", "已知一次函数表格部分对应值，当 x=3 时 y=___", "fill", 3, 15, [t_func])

    # 2. 真正对症的 D4-D5 压轴题（双水池分段注水、动点分段面积、斜边中线综合证明）
    q_hard_pool = _add_q(
        "卷C.pdf",
        "甲、乙两个水池同时注水，总注水速率恒定，甲池先注满后改为向乙池注水，求分段函数解析式与图像拐点",
        "answer",
        5,
        26,
        [t_func],
    )
    q_hard_trip = _add_q(
        "卷C.pdf",
        "甲乙两车不同时出发相向而行，两车相遇后继续行驶，根据行程函数图像求速度与相遇时间",
        "answer",
        4,
        24,
        [t_func],
    )
    q_hard_mid = _add_q(
        "卷D.pdf",
        "在 Rt△ABC 中取斜边中点连斜边中线，结合翻折与勾股定理证明线段相等并求长",
        "answer",
        4,
        23,
        [t_mid, t_fold],
    )

    # 创建「冲刺拔高（80+）」学生
    stu = student_practice_service.create_or_get_student(
        "拔高测试生", "初二", ability_level="advanced"
    ).data["student"]
    assert stu["ability_level"] == "advanced"

    # 用接近真实报告的诊断文本做匹配（即使报告里没写明难度或写 3-5，也应硬挡 D1/D2 并优先推 D4-D5）
    res = student_practice_service.recommend_questions(
        student_id=stu["student_id"],
        subject_id="math",
        weak_points=["分段一次函数建模", "一次函数行程问题", "直角三角形斜边中线"],
        question_types=["fill", "answer"],
        min_difficulty=3,
        max_difficulty=5,
        target_count=3,
        context_text="双池注水先满后分流分段建模、双车行程相遇压轴、斜边中线证明",
    )
    rec_ids = [r["question_id"] for r in res["recommended"]]
    # 硬门槛：D1、D2 绝不能进入推荐列表
    assert q_basic_d1 not in rec_ids
    assert q_basic_d2 not in rec_ids
    # 精准命中＋高档优先＋多薄弱点均衡：3 道真正的 D4/D5 题全部入选，入门 D3 不得挤掉它们！
    assert set(rec_ids) == {q_hard_pool, q_hard_trip, q_hard_mid}
    assert q_basic_d3_1 not in rec_ids
    assert q_basic_d3_2 not in rec_ids

    # 验证「夯实基础」学生档案：默认限制在基础难度，不乱推 D5 压轴题
    stu_base = student_practice_service.create_or_get_student(
        "基础生", "初二", ability_level="foundation"
    ).data["student"]
    note_id = student_practice_service.save_diagnosis_note(
        student_id=stu_base["student_id"],
        title="基础诊断",
        subject_id="math",
        conclusion_text="学生姓名：基础生\n学科：数学\n薄弱知识点：一次函数, 直角三角形斜边中线\n基础概念不牢。",
    ).data["note_id"]
    recalled = student_practice_service.combine_diagnosis_notes_for_matching([note_id])
    assert recalled.ok
    rec_base_ids = [r["question_id"] for r in recalled.data["matched"]["recommended"]]
    assert q_hard_pool not in rec_base_ids
    assert any(q in rec_base_ids for q in (q_basic_d1, q_basic_d2))


def test_student_grade_bidirectional_hard_isolation(db):
    """初二学生出题默认双向硬隔离七年级与九年级题，即使空诊断框也不混入七上/九上题；显式选不限年级时可放开。"""
    from app.services import question_service, student_practice_service, tag_service
    from tests.helpers import seed_question

    def _ensure_tag(name: str) -> str:
        r = tag_service.create_tag(name, color="blue")
        if r.ok and r.data:
            return r.data["tag_id"]
        return next(t["tag_id"] for t in tag_service.list_tags() if t["name"] == name)

    t_g7 = _ensure_tag("七上")
    t_g8 = _ensure_tag("八上")
    t_g9 = _ensure_tag("九上")

    q_g7, _ = seed_question("2025-2026树人七年级（上）月考数学.pdf", "七上动点压轴题")
    question_service.update_question(q_g7, {"subject_id": "math", "question_type": "answer", "difficulty": 5, "difficulty_set": 1, "source_question_no": 27})
    tag_service.set_question_tags(q_g7, [t_g7])

    q_g8, _ = seed_question("2025-2026鼓楼八年级（上）期末数学.pdf", "八上一次函数分段压轴题")
    question_service.update_question(q_g8, {"subject_id": "math", "question_type": "answer", "difficulty": 5, "difficulty_set": 1, "source_question_no": 26})
    tag_service.set_question_tags(q_g8, [t_g8])

    q_g9, _ = seed_question("2025-2026东南九年级（上）月考数学.pdf", "九上二次函数压轴题")
    question_service.update_question(q_g9, {"subject_id": "math", "question_type": "answer", "difficulty": 5, "difficulty_set": 1, "source_question_no": 27})
    tag_service.set_question_tags(q_g9, [t_g9])

    stu_g8 = student_practice_service.create_or_get_student(
        "初二拔高生_年级隔离", "初二", ability_level="advanced"
    ).data["student"]

    # 1. 空诊断框直接匹配：默认严格锁定初二（8年级），绝不混入七上或九上！
    res_auto = student_practice_service.recommend_questions(
        student_id=stu_g8["student_id"],
        subject_id="math",
        weak_points=[],
        target_count=10,
    )
    rec_auto_ids = {r["question_id"] for r in res_auto["recommended"]}
    assert q_g8 in rec_auto_ids
    assert q_g7 not in rec_auto_ids
    assert q_g9 not in rec_auto_ids
    assert res_auto["skipped_grade_count"] >= 2
    assert res_auto["effective_grade"] == 8

    # 2. 显式切为「不限年级 (grade_filter=0)」时，七上与九上均可入选
    res_all = student_practice_service.recommend_questions(
        student_id=stu_g8["student_id"],
        subject_id="math",
        weak_points=[],
        target_count=50,
        grade_filter=0,
    )
    rec_all_ids = {r["question_id"] for r in res_all["recommended"]} | {r["question_id"] for r in res_all["alternates"]}
    assert {q_g7, q_g8, q_g9} <= rec_all_ids
