"""针对性错题巩固组卷本地命令行工具（供 AI 助手 Antigravity 快速查库、验重与一键出卷调用）。

用法示例：
1. 查看题库学科与标签库存 + 某学生已做题统计：
   .venv\\Scripts\\python.exe targeted_paper_cli.py catalog --student "张子轩"

2. 按薄弱知识点检索未做过的候选题目（输出题号、完整标题、难度、标签、题干与 300 DPI 原题截图绝对路径供看图核对）：
   .venv\\Scripts\\python.exe targeted_paper_cli.py search --student "张子轩" --subject math --weak "一次函数,平面直角坐标系" --count 15

3. 根据精选的题号一键创建巩固卷、写入卷首审题提醒框、导出学生版+答案解析版 PDF 并记入该生做题档案：
   .venv\\Scripts\\python.exe targeted_paper_cli.py build --student "张子轩" --title "张子轩-一次函数专项巩固" --qids Q00022,Q00025,Q00031 --intro "1. 平移左加右减；2. 注意象限符号。"
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.config.paths import from_rel
from app.database import init_database
from app.repositories import question_repo, student_repo, tag_repo
from app.services import ai_split_service, student_practice_service


def cmd_catalog(args: argparse.Namespace) -> int:
    init_database()
    students = student_practice_service.list_students()
    tags = tag_repo.list_tags()
    blocked: set[str] = set()
    stu_info = None
    stu_notes: list[dict] = []
    if args.student:
        stu = student_repo.get_student_by_name(args.student.strip())
        if stu:
            stu_info = stu
            blocked = student_repo.blocked_question_ids(stu["student_id"])
            subj_f = ai_split_service.map_subject_code(args.subject or "") if getattr(args, "subject", "") else ""
            if subj_f == "unset" and not (args.subject or "").strip():
                subj_f = ""
            stu_notes = student_practice_service.list_diagnosis_notes(
                stu["student_id"], subject_id=subj_f, limit=10
            )

    payload = {
        "total_questions": question_repo.count_questions(),
        "students": [
            {
                "student_id": s["student_id"],
                "name": s["name"],
                "grade_note": s.get("grade_note") or "",
                "ability_level": s.get("ability_level") or "standard",
                "ability_short": s.get("ability_short") or "常规均衡",
                "blocked_count": int(s.get("blocked_count") or 0),
                "paper_count": int(s.get("paper_count") or 0),
                "note_count": int(s.get("note_count") or 0),
            }
            for s in students
        ],
        "queried_student": stu_info,
        "queried_student_blocked_qids": sorted(blocked),
        "queried_student_diagnosis_notes": stu_notes,
        "tags": [
            {"name": t["name"], "question_count": int(t.get("question_count") or 0)}
            for t in sorted(tags, key=lambda x: -int(x.get("question_count") or 0))
            if int(t.get("question_count") or 0) > 0
        ],
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    init_database()
    stu_id = ""
    if args.student:
        stu = student_repo.get_student_by_name(args.student.strip())
        if stu:
            stu_id = stu["student_id"]

    subj_code = ai_split_service.map_subject_code(args.subject or "")
    weak_list = ai_split_service.parse_tags_list(args.weak or "")
    qtypes = [
        c
        for p in (args.types or "").replace("，", ",").split(",")
        if p.strip() and (c := ai_split_service.map_question_type(p.strip())) != "unset"
    ]

    res = student_practice_service.recommend_questions(
        student_id=stu_id,
        subject_id=subj_code,
        weak_points=weak_list,
        question_types=qtypes,
        min_difficulty=args.min_diff,
        max_difficulty=args.max_diff,
        target_count=args.count,
        exclude_practiced=not args.include_practiced,
    )
    items = [*res["recommended"], *res["alternates"]][: args.count]
    asset_map = question_repo.asset_map([it["question_id"] for it in items])

    out_list = []
    for it in items:
        qid = it["question_id"]
        img_paths = [
            str(p)
            for a in (asset_map.get(qid) or [])
            if (p := from_rel(a.get("asset_path"))) and p.exists()
        ]
        out_list.append({
            "question_id": qid,
            "title": it.get("display_title") or qid,
            "source_short_name": it.get("source_short_name") or "",
            "question_type": it.get("type_name") or it.get("question_type"),
            "difficulty": it.get("difficulty") if it.get("difficulty_set") else "unset",
            "has_answer": bool(it.get("has_answer")),
            "tags": [t["name"] for t in (it.get("tags") or [])],
            "match_score": it.get("match_score"),
            "match_reasons": it.get("match_reasons"),
            "question_text": (it.get("question_text") or "")[:240],
            "image_abs_paths": img_paths,
        })

    print(
        json.dumps(
            {
                "student_id": stu_id,
                "policy": res.get("policy") or {},
                "skipped_practiced_count": res["skipped_practiced_count"],
                "skipped_difficulty_count": res.get("skipped_difficulty_count", 0),
                "candidates": out_list,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    init_database()
    qids = [x.strip().upper() for x in (args.qids or "").replace("，", ",").split(",") if x.strip()]
    intro_text = args.intro or ""
    if args.intro_file:
        intro_text = Path(args.intro_file).read_text(encoding="utf-8")
    diag_text = args.diagnosis_text or ""
    if args.diagnosis_file:
        diag_text = Path(args.diagnosis_file).read_text(encoding="utf-8")

    subj_code = ai_split_service.map_subject_code(args.subject or "")
    res = student_practice_service.create_targeted_paper(
        paper_name=args.title or "",
        question_ids=qids,
        student_name=args.student or "",
        subject_id=subj_code,
        paper_mode=args.mode,
        intro_note=intro_text.replace("\\n", "\n"),
        show_intro_note=not args.hide_intro,
        diagnosis_raw=diag_text,
        note_title=args.note_title or "",
        save_to_student_notes=bool(diag_text.strip()),
        generate_pdfs=True,
    )
    print(json.dumps({"ok": res.ok, "message": res.message, "data": res.data}, ensure_ascii=False, indent=2))
    return 0 if res.ok else 1


def cmd_note_add(args: argparse.Namespace) -> int:
    init_database()
    txt = args.text or ""
    if args.text_file:
        txt = Path(args.text_file).read_text(encoding="utf-8")
    res = student_practice_service.save_diagnosis_note(
        student_name=args.student or "",
        title=args.title or "",
        subject_id=args.subject or "",
        note_kind=args.kind or "",
        weak_points=args.weak or None,
        recorded_date=args.date or "",
        conclusion_text=txt.replace("\\n", "\n"),
        paper_id=args.paper_id or "",
    )
    print(json.dumps({"ok": res.ok, "message": res.message, "data": res.data}, ensure_ascii=False, indent=2))
    return 0 if res.ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="针对性错题巩固组卷 CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_cat = sub.add_parser("catalog", help="查看题库标签目录与某生已做题记录")
    p_cat.add_argument("--student", default="", help="学生姓名")
    p_cat.add_argument("--subject", default="", help="可选：按学科筛选该生历史分析档案（如 数学 / 物理）")
    p_cat.set_defaults(func=cmd_catalog)

    p_srch = sub.add_parser("search", help="按薄弱点检索未做过的候选题目及截图路径")
    p_srch.add_argument("--student", default="", help="学生姓名（自动排除该生已做题）")
    p_srch.add_argument("--subject", default="", help="学科（如 数学 / 物理）")
    p_srch.add_argument("--weak", default="", help="逗号分隔的薄弱知识点关键词")
    p_srch.add_argument("--types", default="", help="题型偏好（如 选择题,填空题,作图题）")
    p_srch.add_argument("--min-diff", type=int, default=1)
    p_srch.add_argument("--max-diff", type=int, default=5)
    p_srch.add_argument("--count", type=int, default=15)
    p_srch.add_argument("--include-practiced", action="store_true")
    p_srch.set_defaults(func=cmd_search)

    p_bld = sub.add_parser("build", help="按选定题号一键建卷并导出学生版+答案版 PDF")
    p_bld.add_argument("--student", default="", help="学生姓名")
    p_bld.add_argument("--title", default="", help="巩固卷标题")
    p_bld.add_argument("--subject", default="", help="学科")
    p_bld.add_argument("--qids", required=True, help="逗号分隔的题号，如 Q00022,Q00025")
    p_bld.add_argument("--mode", default="practice", choices=["practice", "exam"])
    p_bld.add_argument("--intro", default="", help="卷首审题提醒文本")
    p_bld.add_argument("--intro-file", default="", help="卷首审题提醒文本文件路径")
    p_bld.add_argument("--diagnosis-text", default="", help="原始错题诊断结论文本（自动存入该生分析档案）")
    p_bld.add_argument("--diagnosis-file", default="", help="原始错题诊断报告文件路径（自动存入该生分析档案）")
    p_bld.add_argument("--note-title", default="", help="存入该生分析档案时的记录标题")
    p_bld.add_argument("--hide-intro", action="store_true", help="不在学生版 PDF 印出提醒框")
    p_bld.set_defaults(func=cmd_build)

    p_note = sub.add_parser("note-add", help="将 Gemini 分析结论与建议单独保存到指定学生的个人档案")
    p_note.add_argument("--student", required=True, help="学生姓名")
    p_note.add_argument("--title", default="", help="记录标题（如：第15周数学周测分析）")
    p_note.add_argument("--subject", default="", help="学科（如 数学 / 物理）")
    p_note.add_argument("--kind", default="", choices=["", "single", "continuous"], help="档案类型：single(单次考试分析) 或 continuous(连续分析结论)")
    p_note.add_argument("--date", default="", help="记录日期 YYYY-MM-DD（默认今天）")
    p_note.add_argument("--weak", default="", help="逗号分隔的薄弱知识点标签（留空自动提取）")
    p_note.add_argument("--text", default="", help="Gemini 分析结论与建议文本")
    p_note.add_argument("--text-file", default="", help="Gemini 分析结论与建议文本文件路径")
    p_note.add_argument("--paper-id", default="", help="可选关联试卷编号")
    p_note.set_defaults(func=cmd_note_add)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
