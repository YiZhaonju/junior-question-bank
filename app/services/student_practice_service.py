"""学生错题诊断解析、多学生做题历史防重与针对性抽题组卷服务。

支持双工作流共用同一内核：
1. AI 助手直连模式（Antigravity 直接读库、看 300 DPI 原题截图比对后调用本服务一键成卷出双份 PDF）；
2. 网页独立入口模式（老师在「🎯 错题巩固」页面管理学生做题记录、粘贴 Win10 Gemini 客户端生成的《错题诊断报告》自动匹配候选池、核对微调并导出带卷首审题提醒框的 PDF）。
"""
from __future__ import annotations

import re
from typing import Any

from app.config.defaults import (
    DEFAULT_STUDENT_ABILITY_LEVEL,
    STUDENT_ABILITY_LEVELS,
    UNSET_CODE,
)
from app.repositories import (
    answer_repo,
    paper_repo,
    question_repo,
    student_repo,
    system_repo,
    tag_repo,
)
from app.services import ai_split_service, paper_pdf_service, paper_service
from app.services.ai_spec_templates import (
    build_continuous_merge_prompt,
    build_followup_diagnosis_prompt,
)
from app.services.result import ServiceResult, fail, ok
from app.utils.ids import today_text

NOTE_KIND_SINGLE = "single"
NOTE_KIND_CONTINUOUS = "continuous"


# ------------------------------------------------------------------ 学科优先顺序、图标与关键词兜底识别
PRIMARY_SUBJECT_IDS: tuple[str, ...] = ("math", "physics")
SUBJECT_PRIORITY_ORDER: tuple[str, ...] = ("math", "physics", "chemistry", "english", "chinese")
SUBJECT_ICONS: dict[str, str] = {
    "math": "📐",
    "physics": "⚡",
    "chemistry": "🧪",
    "english": "🔤",
    "chinese": "📖",
    "unset": "⚠️",
}

_SUBJECT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "math": (
        "数学", "一次函数", "二次函数", "反比例函数", "函数图像", "函数解析式",
        "全等三角形", "相似三角形", "等腰三角形", "直角三角形", "等边三角形",
        "勾股定理", "因式分解", "一元一次方程", "二元一次方程", "一元二次方程",
        "不等式", "平面直角坐标系", "象限", "平行四边形", "菱形", "矩形",
        "正方形", "轴对称", "中心对称", "垂直平分线", "角平分线", "倍长中线",
        "截长补短", "手拉手模型", "几何证明", "分式方程", "分式", "整式",
        "平方根", "立方根", "算术平方根", "实数", "绝对值", "数轴", "有理数",
        "圆周角", "切线", "锐角三角函数", "概率", "方差", "中位数",
    ),
    "physics": (
        "物理", "平面镜", "凸透镜", "凹透镜", "光的折射", "光的反射", "光的直线传播",
        "折射角", "入射角", "反射角", "虚像", "实像", "焦距", "物距", "像距",
        "声现象", "响度", "音调", "音色", "物态变化", "熔化", "凝固", "汽化",
        "液化", "升华", "凝华", "沸腾", "晶体", "非晶体", "密度", "天平", "量筒",
        "压强", "液体压强", "大气压", "浮力", "阿基米德", "受力分析", "二力平衡",
        "摩擦力", "重力", "弹力", "弹簧测力计", "牛顿第一定律", "惯性", "杠杆",
        "滑轮", "功和功率", "机械效率", "动能", "势能", "机械能", "比热容",
        "热值", "热机", "电路", "串联", "并联", "电流表", "电压表", "滑动变阻器",
        "欧姆定律", "电阻", "电功", "电功率", "焦耳定律", "安全用电", "电磁感应",
        "磁场", "s-t图像", "v-t图像", "平均速度", "参照物",
    ),
    "chemistry": (
        "化学", "化学方程式", "化合价", "质量守恒", "化学式", "相对分子质量",
        "氧气制取", "二氧化碳", "酸碱盐", "复分解反应", "金属活动性", "溶解度",
        "溶质质量分数", "中和反应", "催化剂", "原子结构", "元素周期表",
    ),
    "english": (
        "英语", "完形填空", "阅读理解", "语法填空", "首字母填空", "书面表达",
        "宾语从句", "定语从句", "状语从句", "被动语态", "现在完成时", "一般过去时",
    ),
    "chinese": (
        "语文", "文言文", "古诗词", "现代文阅读", "记叙文", "说明文", "议论文",
        "病句修改", "名著阅读", "作文", "修辞手法",
    ),
}


def infer_subject_from_text(text: str) -> str:
    """当分析结论未显式写明「学科：xxx」时，按学科核心知识点关键词兜底推断学科编码。"""
    src = (text or "").strip()
    if not src:
        return UNSET_CODE
    scores: dict[str, int] = {}
    for sid, kws in _SUBJECT_KEYWORDS.items():
        score = 0
        for kw in kws:
            if kw in src:
                # 显式学科名或较长专有名词权重更高
                score += 2 if (kw in ("数学", "物理", "化学", "英语", "语文") or len(kw) >= 4) else 1
        if score > 0:
            scores[sid] = score
    if not scores:
        return UNSET_CODE
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], SUBJECT_PRIORITY_ORDER.index(kv[0]) if kv[0] in SUBJECT_PRIORITY_ORDER else 99))
    top_sid, top_score = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else 0
    if top_score > second_score and (second_score == 0 or top_score >= second_score * 1.5):
        return top_sid
    return UNSET_CODE


# ------------------------------------------------------------------ 学生极简档案与做题历史
def get_ability_profile(level: str | None) -> dict[str, Any]:
    code = student_repo.normalize_ability_level(level)
    return {"code": code, **STUDENT_ABILITY_LEVELS[code]}


def resolve_student_difficulty_policy(
    student: dict | None,
    *,
    min_difficulty: int = 1,
    max_difficulty: int = 5,
    has_explicit_difficulty: bool = True,
    prefer_harder: bool | None = None,
    strict_difficulty: bool = True,
    respect_ability_level: bool = True,
) -> dict[str, Any]:
    """结合学生平时水平档位与诊断报告/手动难度参数，确定最终生效的难度硬区间与排序倾向。"""
    prof = get_ability_profile((student or {}).get("ability_level"))
    lo_in, hi_in = min(int(min_difficulty), int(max_difficulty)), max(int(min_difficulty), int(max_difficulty))
    lo_in = max(1, min(5, lo_in))
    hi_in = max(1, min(5, hi_in))

    if respect_ability_level and student:
        if not has_explicit_difficulty:
            lo = int(prof["default_min"])
            hi = int(prof["default_max"])
        else:
            lo, hi = lo_in, hi_in
            if prof.get("floor_min") is not None:
                lo = max(lo, int(prof["floor_min"]))
                hi = max(lo, hi)
            if prof.get("ceil_max") is not None:
                hi = min(hi, int(prof["ceil_max"]))
                lo = min(lo, hi)
        eff_prefer_harder = (
            bool(prof["prefer_harder"] or lo >= 3)
            if prefer_harder is None
            else bool(prefer_harder)
        )
        eff_skip_basic = bool(prof["skip_basic_qno"] or (eff_prefer_harder and lo >= 3))
    else:
        lo, hi = lo_in, hi_in
        eff_prefer_harder = bool(lo >= 3) if prefer_harder is None else bool(prefer_harder)
        eff_skip_basic = bool(eff_prefer_harder and lo >= 3)

    return {
        "ability_level": prof["code"],
        "ability_label": prof["label"],
        "ability_short": prof["short"],
        "ability_icon": prof["icon"],
        "min_difficulty": lo,
        "max_difficulty": hi,
        "prefer_harder": eff_prefer_harder,
        "strict_difficulty": bool(strict_difficulty),
        "skip_basic_qno": eff_skip_basic,
    }


def list_students() -> list[dict]:
    rows = student_repo.list_students(include_archived=False)
    subj_map = student_repo.subject_note_counts_map()
    for r in rows:
        r["subject_note_counts"] = dict(subj_map.get(r["student_id"]) or {})
        prof = get_ability_profile(r.get("ability_level"))
        r["ability_level"] = prof["code"]
        r["ability_short"] = prof["short"]
        r["ability_icon"] = prof["icon"]
        r["ability_label"] = prof["label"]
    return rows


def count_diagnosis_notes_by_subject(student_id: str) -> dict[str, int]:
    return student_repo.count_diagnosis_notes_by_subject(student_id)


def get_student_subject_tabs(
    student_id: str,
    *,
    include_empty_primary: bool = True,
) -> dict[str, Any]:
    """返回该学生的学科分舱配置（数学、物理排在最前；其他学科仅在已有记录时显示；未分学科仅在有遗留记录时显示）。"""
    counts = student_repo.count_diagnosis_notes_by_subject(student_id) if student_id else {}
    all_subjects = {s["subject_id"]: s["name"] for s in system_repo.list_subjects()}

    ordered_ids: list[str] = []
    if include_empty_primary:
        for sid in PRIMARY_SUBJECT_IDS:
            if sid in all_subjects:
                ordered_ids.append(sid)

    for sid in SUBJECT_PRIORITY_ORDER:
        if sid not in ordered_ids and int(counts.get(sid) or 0) > 0:
            ordered_ids.append(sid)

    for sid, cnt in counts.items():
        if sid != UNSET_CODE and cnt > 0 and sid not in ordered_ids:
            ordered_ids.append(sid)

    if int(counts.get(UNSET_CODE) or 0) > 0:
        ordered_ids.append(UNSET_CODE)

    tabs: list[dict[str, Any]] = []
    for sid in ordered_ids:
        cnt = int(counts.get(sid) or 0)
        name = "待补标学科" if sid == UNSET_CODE else all_subjects.get(sid, sid)
        icon = SUBJECT_ICONS.get(sid, "📘")
        tabs.append({
            "subject_id": sid,
            "name": name,
            "icon": icon,
            "count": cnt,
            "label": f"{icon} {name}（{cnt} 条）",
        })

    # 默认优先落在该生最近一条具体学科记录的分舱；若仅有未分学科记录则落未分学科；否则默认数学
    default_sid = PRIMARY_SUBJECT_IDS[0] if ordered_ids else UNSET_CODE
    if student_id:
        recent = student_repo.list_diagnosis_notes(student_id, limit=10)
        latest_concrete = next(
            (n["subject_id"] for n in recent if n.get("subject_id") and n["subject_id"] != UNSET_CODE),
            "",
        )
        if latest_concrete and latest_concrete in ordered_ids:
            default_sid = latest_concrete
        elif recent and UNSET_CODE in ordered_ids and all(
            (n.get("subject_id") or UNSET_CODE) == UNSET_CODE for n in recent
        ):
            default_sid = UNSET_CODE
        elif ordered_ids:
            default_sid = ordered_ids[0]

    return {
        "tabs": tabs,
        "counts": counts,
        "default_subject_id": default_sid,
    }


def create_or_get_student(
    name: str,
    grade_note: str = "",
    ability_level: str = "",
) -> ServiceResult:
    clean = (name or "").strip()
    if not clean:
        return fail("请输入学生姓名")
    if len(clean) > 32:
        return fail("学生姓名最多 32 个字")
    existing = student_repo.get_student_by_name(clean)
    if existing:
        upd: dict[str, Any] = {}
        if grade_note.strip() and grade_note.strip() != (existing.get("grade_note") or ""):
            upd["grade_note"] = grade_note.strip()
        if (ability_level or "").strip():
            norm_lv = student_repo.normalize_ability_level(ability_level)
            if norm_lv != existing.get("ability_level"):
                upd["ability_level"] = norm_lv
        if upd:
            student_repo.update_student(existing["student_id"], **upd)
            existing = student_repo.get_student(existing["student_id"]) or existing
        return ok(f"已选中学生：{existing['name']}", {"student": existing, "created": False})

    norm_level = (
        student_repo.normalize_ability_level(ability_level)
        if (ability_level or "").strip()
        else DEFAULT_STUDENT_ABILITY_LEVEL
    )
    sid = student_repo.create_student(clean, grade_note=grade_note.strip(), ability_level=norm_level)
    stu = student_repo.get_student(sid)
    system_repo.log_action(
        "student.create",
        "student",
        sid,
        {"name": clean, "ability_level": norm_level},
    )
    return ok(f"已添加学生：{clean}", {"student": stu, "created": True})


def update_student(
    student_id: str,
    name: str,
    grade_note: str = "",
    ability_level: str | None = None,
) -> ServiceResult:
    stu = student_repo.get_student(student_id)
    if not stu:
        return fail("学生不存在")
    clean = (name or "").strip()
    if not clean:
        return fail("学生姓名不能为空")
    dup = student_repo.get_student_by_name(clean)
    if dup and dup["student_id"] != student_id:
        return fail(f"已存在同名学生「{clean}」")
    upd: dict[str, Any] = {"name": clean, "grade_note": (grade_note or "").strip()}
    if ability_level is not None and str(ability_level).strip():
        upd["ability_level"] = student_repo.normalize_ability_level(ability_level)
    student_repo.update_student(student_id, **upd)
    return ok(f"已更新学生「{clean}」信息")


def remove_student(student_id: str) -> ServiceResult:
    stu = student_repo.get_student(student_id)
    if not stu:
        return fail("学生不存在")
    student_repo.delete_student(student_id)
    system_repo.log_action("student.delete", "student", student_id, {"name": stu["name"]})
    return ok(f"已删除学生「{stu['name']}」及其做题记录（历史生成的试卷仍保留）")


def list_student_history(student_id: str, limit: int = 300) -> list[dict]:
    rows = student_repo.list_student_history(student_id, limit=limit)
    for r in rows:
        sname = (r.get("source_name") or "").strip()
        qno = r.get("source_question_no")
        r["display_title"] = (
            f"{sname}第{qno}题" if (sname and qno) else (sname or r["question_id"])
        )
    return rows


def set_question_repractice(history_id: str, allow: bool) -> ServiceResult:
    student_repo.set_allow_repractice(history_id, allow)
    msg = "已放行该题（后续出卷允许再次抽到进行二刷巩固）" if allow else "已恢复防重（后续出卷自动避开该题）"
    return ok(msg)


def remove_history_record(history_id: str) -> ServiceResult:
    student_repo.delete_history_entry(history_id)
    return ok("已移除该条做题记录")


# ------------------------------------------------------------------ 《错题诊断报告》宽容解析器
_QID_RE = re.compile(r"\b(Q\d{4,6})\b", re.IGNORECASE)


def _parse_diff_range(raw: str) -> tuple[int, int]:
    nums = [int(x) for x in re.findall(r"[1-5]", raw or "")]
    if len(nums) >= 2:
        return min(nums[0], nums[1]), max(nums[0], nums[1])
    if len(nums) == 1:
        return max(1, nums[0] - 1), min(5, nums[0] + 1)
    if "基础" in (raw or "") or "简单" in (raw or ""):
        return 1, 2
    if "压轴" in (raw or "") or "较难" in (raw or ""):
        return 3, 5
    return 1, 5


def parse_diagnosis_report(raw_text: str) -> dict[str, Any]:
    """解析 Win10 Gemini 客户端生成的《错题诊断报告》（兼容规范模板与自由 Markdown 报告）。"""
    text = (raw_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    outer = re.match(r"^\s*```(?:markdown|md|text|txt)?\s*\n([\s\S]*?)\n```\s*$", text, re.I)
    if outer:
        text = outer.group(1).strip()

    # 若包含 === 错题诊断报告 === ... === 结束 ===，提取核心段
    m_block = re.search(
        r"===\s*(?:错题诊断报告|组卷处方|错题诊断)\s*===([\s\S]*?)(?:===\s*结束\s*===|$)",
        text,
    )
    body = m_block.group(1).strip() if m_block else text

    student_name = ""
    note_title = ""
    note_kind = ""
    subject_id = UNSET_CODE
    paper_title = ""
    weak_points: list[str] = []
    qtypes: list[str] = []
    min_diff, max_diff = 1, 5
    has_explicit_difficulty = False
    target_count = 8
    intro_lines: list[str] = []
    conclusion_lines: list[str] = []
    detail_lines: list[str] = []
    explicit_qids = [m.upper() for m in dict.fromkeys(_QID_RE.findall(body))]

    section = ""  # 'intro' | 'conclusion' | 'detail'
    for line in body.splitlines():
        s = line.strip()
        if not s or s.startswith("==="):
            continue

        # 分段标题识别：【阶段结论与针对性建议】 / 【卷首审题提醒】 / 【逐题错因...】
        sec_m = re.match(
            r"^(?:【([^】]+)】|#{1,4}\s*(.+?))\s*[:：]?\s*$",
            s,
        )
        if sec_m:
            sec_title = (sec_m.group(1) or sec_m.group(2) or "").strip()
            if any(k in sec_title for k in ("审题提醒", "薄弱点提醒", "卷首提醒", "易错提醒", "注意事项")):
                section = "intro"
                continue
            if any(k in sec_title for k in ("阶段结论", "阶段连续总评", "连续分析", "针对性建议", "结论与建议", "诊断结论", "对比前期", "对比上次", "学习建议")):
                section = "conclusion"
                if "连续" in sec_title and not note_kind:
                    note_kind = NOTE_KIND_CONTINUOUS
                continue
            if any(k in sec_title for k in ("错因", "选题目光", "逐题", "选题方向", "诊断详情")):
                section = "detail"
                continue

        kv = re.match(r"^[\-\*]*\s*([^:：]{2,12})\s*[:：]\s*(.*)$", s)
        if kv:
            key = kv.group(1).strip().strip("*_")
            val = kv.group(2).strip()
            if key in ("学生姓名", "学生", "姓名"):
                if val and val not in ("未知", "未提供", "无", "（若我告知了姓名请填写，未知留空）"):
                    student_name = val.strip("《》【】 ")
                section = ""
                continue
            if key in ("分析类型", "档案类型", "结论类型"):
                if any(w in val for w in ("连续", "合并", "阶段总评", "汇总")):
                    note_kind = NOTE_KIND_CONTINUOUS
                elif any(w in val for w in ("单次", "单卷")):
                    note_kind = NOTE_KIND_SINGLE
                section = ""
                continue
            if key in ("分析主题", "记录标题", "考试名称", "阶段主题"):
                if val and not val.startswith("（"):
                    note_title = val.strip("《》【】 ")
                section = ""
                continue
            if key in ("学科", "科目"):
                subject_id = ai_split_service.map_subject_code(val)
                section = ""
                continue
            if key in ("建议卷名", "试卷名称", "卷名"):
                paper_title = val.strip("《》 ")
                section = ""
                continue
            if key in ("薄弱知识点", "薄弱点", "核心考点", "考察知识点", "标签"):
                weak_points.extend(ai_split_service.parse_tags_list(val))
                section = ""
                continue
            if key in ("建议题型", "题型"):
                for part in re.split(r"[,，、;/｜|\s]+", val):
                    code = ai_split_service.map_question_type(part)
                    if code != UNSET_CODE and code not in qtypes:
                        qtypes.append(code)
                section = ""
                continue
            if key in ("建议难度", "难度", "难度区间"):
                min_diff, max_diff = _parse_diff_range(val)
                has_explicit_difficulty = True
                section = ""
                continue
            if key in ("建议题量", "题量", "题目数量", "数量"):
                m_cnt = re.search(r"(\d+)", val)
                if m_cnt:
                    target_count = max(1, min(50, int(m_cnt.group(1))))
                section = ""
                continue
            if any(k in key for k in ("审题提醒", "薄弱点提醒", "卷首提醒", "易错提醒")):
                section = "intro"
                if val:
                    intro_lines.append(val)
                continue
            if any(k in key for k in ("阶段结论", "核心问题总结", "后续针对性建议", "对比前期进展", "本次新暴露问题", "下阶段学习建议")):
                section = "conclusion"
                conclusion_lines.append(f"{key}：{val}" if val else key)
                continue
            if any(k in key for k in ("错因", "选题目光", "选题建议")):
                section = "detail"
                if val:
                    detail_lines.append(val)
                continue

        if section == "intro":
            intro_lines.append(s)
        elif section == "conclusion":
            conclusion_lines.append(s)
        else:
            detail_lines.append(s)

    # 去重薄弱知识点并保持原顺序
    weak_points = [w for w in dict.fromkeys(weak_points) if w]

    # 若自由格式报告未写「薄弱知识点：」，自动与题库现有标签词库做一次扫描提纯
    if not weak_points and text:
        existing_tag_names = [
            t["name"]
            for t in tag_repo.list_tags()
            if len(t["name"]) >= 2 and t["name"] not in ("初一", "初二", "初三", "七上", "七下", "八上", "八下", "九上", "九下", "期中", "期末")
        ]
        for tname in existing_tag_names:
            if tname in text and tname not in weak_points:
                weak_points.append(tname)

    # 若未显式写「学科：xxx」，尝试按知识点关键词兜底推断学科（如物理/数学）
    if subject_id == UNSET_CODE and text:
        subject_id = infer_subject_from_text(text)

    return {
        "student_name": student_name,
        "note_title": note_title,
        "note_kind": note_kind or NOTE_KIND_SINGLE,
        "subject_id": subject_id,
        "paper_title": paper_title,
        "weak_points": weak_points,
        "question_types": qtypes,
        "min_difficulty": min_diff,
        "max_difficulty": max_diff,
        "has_explicit_difficulty": has_explicit_difficulty,
        "target_count": target_count,
        "intro_note": "\n".join(intro_lines).strip(),
        "conclusion_summary": "\n".join(conclusion_lines).strip(),
        "detail_notes": "\n".join(detail_lines).strip(),
        "explicit_qids": explicit_qids,
    }


# ------------------------------------------------------------------ 智能匹配候选题目（自动避开该生已做题）
# 一级宽泛大类标签：在题库里几乎覆盖从入门到压轴的全部题目，不能让其跨多个薄弱点重复叠加得分
_BROAD_CATEGORY_TAGS: frozenset[str] = frozenset({
    "一次函数", "二次函数", "反比例函数", "函数", "函数图像", "函数图象",
    "三角形", "全等三角形", "直角三角形", "等腰三角形", "相似三角形",
    "勾股定理", "平面直角坐标系", "轴对称", "实数", "不等式", "方程",
    "四边形", "平行四边形", "圆", "整式", "分式",
    "声现象", "物态变化", "光现象", "光的反射", "光的折射", "透镜",
    "凸透镜成像", "密度", "压强", "浮力", "力学", "电路", "欧姆定律", "电功率",
})

# 高区分度细粒度考法 / 模型特征词（用于把真正的压轴/对症变式与入门送分题精准拉开）
_FINE_FEATURE_LEXICON: tuple[str, ...] = (
    # 数学函数压轴与细粒度建模
    "分段", "注水", "水池", "蓄水", "放水", "排水", "滤水", "行程", "相遇", "追及",
    "同时出发", "不同时出发", "往返", "折返", "相向", "折线", "绝对值", "W形",
    "拐点", "截距", "交点", "最值", "利润", "租车", "出租车", "计费", "动点", "面积",
    "存在性", "恒成立", "取值范围", "自变量", "定义域", "平移", "不等式",
    # 数学几何压轴与细粒度模型
    "斜边中线", "斜边上的中线", "倍长中线", "截长补短", "手拉手", "半角模型",
    "一线三垂直", "三垂直", "将军饮马", "胡不归", "折叠", "翻折", "旋转",
    "垂直平分线", "中垂线", "角平分线", "动点路径", "路径长", "路径", "最短路径",
    "分类讨论", "勾股方程", "共线", "30°", "45°", "60°",
    # 物理中高档考法
    "平面镜成像", "光路作图", "实像", "虚像", "焦距", "像距", "物距", "动态电路",
    "滑动变阻器", "极值", "比值", "浮沉", "液面变化", "容器底压强",
    "s-t", "v-t", "平均速度", "回声", "测速", "空心", "合金", "混合密度",
)

# 剥离泛大类词与通用后缀时用到的词表（按长度降序）
_STRIP_BROAD_SORTED: tuple[str, ...] = tuple(
    sorted(_BROAD_CATEGORY_TAGS, key=len, reverse=True)
)
_GENERIC_NOISE_TOKENS: frozenset[str] = frozenset({
    "问题", "专题", "综合", "应用", "计算", "性质", "判定", "定义", "概念",
    "辨析", "作图", "分类", "建模", "图像", "图象", "实际", "意义", "实际意义",
    "数学", "物理", "化学", "初二", "八上", "八下", "七上", "七下", "九上", "九下",
})


def _keyword_fragments(phrase: str) -> list[str]:
    """将复合知识点短语（如『平面镜成像作图』『一次函数平移』）拆出核心匹配词根。"""
    clean = re.sub(r"(问题|专题|综合|应用|计算|性质|判定|定义|概念|辨析|作图|分类|建模)$", "", phrase.strip())
    frags = [phrase.strip()]
    if clean and clean != phrase.strip() and len(clean) >= 2:
        frags.append(clean)
    return frags


def _extract_fine_tokens(phrase: str) -> list[str]:
    """从薄弱知识点短语中提取高区分度细粒度特征词（排除泛大类词本身）。"""
    src = (phrase or "").strip()
    if not src:
        return []
    tokens: list[str] = []
    # 1. 先命中内置细粒度考法词典
    for tok in _FINE_FEATURE_LEXICON:
        if tok in src and tok not in tokens:
            tokens.append(tok)
    # 2. 再剥离泛大类名称与连接词，提取剩余 2~6 字特异子词（如「双池」「分流」「参数」）
    rem = src
    for b in _STRIP_BROAD_SORTED:
        if b in rem and rem != b:
            rem = rem.replace(b, " ")
    for part in re.split(r"[与和及的、，,\s/（）()\-]+", rem):
        p = part.strip()
        p = re.sub(r"(问题|专题|综合|应用|计算|性质|判定|定义|概念|辨析|作图|分类|建模)$", "", p)
        if 2 <= len(p) <= 6 and p not in _BROAD_CATEGORY_TAGS and p not in _GENERIC_NOISE_TOKENS:
            if p not in tokens:
                tokens.append(p)
    return tokens


def _extract_context_fine_tokens(context_text: str) -> list[str]:
    """从诊断报告正文/错因分析中提取细粒度考法特征词（仅取高区分度模型词，避免误伤）。"""
    src = (context_text or "").strip()
    if not src:
        return []
    found: list[str] = []
    for tok in _FINE_FEATURE_LEXICON:
        if tok in src and tok not in found:
            found.append(tok)
    return found


def _infer_grade_num(text: str) -> int:
    """从学生年级备注或试卷来源/标签中粗略识别初中年级（7/8/9），未提及返回 0。"""
    s = (text or "").strip()
    if not s:
        return 0
    if any(k in s for k in ("初三", "九年级", "九上", "九下")):
        return 9
    if any(k in s for k in ("初二", "八年级", "八上", "八下")):
        return 8
    if any(k in s for k in ("初一", "七年级", "七上", "七下")):
        return 7
    return 0


def _is_basic_grid_or_intro_trap(q: dict, requested_tokens: set[str]) -> bool:
    """识别高分段拔高时常见的“伪 D3 入门题”（例如纯方格纸画对称/平移图形题）。"""
    q_diff = int(q.get("difficulty") or 3) if q.get("difficulty_set") else 3
    if q_diff >= 4:
        return False
    txt = (q.get("question_text") or "").strip()
    if not txt:
        return False
    # 纯网格画对称/平移/旋转基础作图题（若学生薄弱点本身未要求网格/对称/平移/旋转，则高分段降权）
    drawing_cues = ("画出△", "画出该函数", "方格纸", "网格中", "关于原点对称的图形", "向右平移", "向左平移")
    hard_cues = ("分段", "注水", "水池", "行程", "相遇", "绝对值", "动点", "最值", "斜边中线", "折叠", "翻折", "路径", "存在")
    if any(c in txt for c in drawing_cues) and not any(h in txt for h in hard_cues):
        if not any(w in requested_tokens for w in ("平移", "旋转", "网格", "轴对称", "对称", "作图")):
            return True
    return False


def recommend_questions(
    *,
    student_id: str = "",
    subject_id: str = "",
    weak_points: list[str] | None = None,
    question_types: list[str] | None = None,
    min_difficulty: int = 1,
    max_difficulty: int = 5,
    target_count: int = 10,
    explicit_qids: list[str] | None = None,
    exclude_practiced: bool = True,
    context_text: str = "",
    has_explicit_difficulty: bool = True,
    strict_difficulty: bool = True,
    prefer_harder: bool | None = None,
    respect_ability_level: bool = True,
    grade_filter: int | None = None,
) -> dict[str, Any]:
    """根据诊断条件与学生平时水平档位，精准匹配、硬控难度门槛并均衡覆盖多薄弱点（严格避开该生已做题）。"""
    stu = student_repo.get_student(student_id) if student_id else None
    policy = resolve_student_difficulty_policy(
        stu,
        min_difficulty=min_difficulty,
        max_difficulty=max_difficulty,
        has_explicit_difficulty=has_explicit_difficulty,
        prefer_harder=prefer_harder,
        strict_difficulty=strict_difficulty,
        respect_ability_level=respect_ability_level,
    )
    lo_d = int(policy["min_difficulty"])
    hi_d = int(policy["max_difficulty"])
    eff_prefer_harder = bool(policy["prefer_harder"])
    eff_strict = bool(policy["strict_difficulty"])
    eff_skip_basic = bool(policy["skip_basic_qno"])

    blocked_ids = student_repo.blocked_question_ids(student_id) if (student_id and exclude_practiced) else set()
    history_map = student_repo.history_map_for_student(student_id) if student_id else {}

    subj_filter = subject_id if (subject_id and subject_id != UNSET_CODE) else ""
    pool = question_repo.list_questions(subject_id=subj_filter, limit=2000, offset=0)
    # 若指定学科后因部分历史题学科为 unset 导致数量太少，补充 unset 题目参与标签匹配
    if subj_filter and len(pool) < target_count * 2:
        unset_pool = question_repo.list_questions(subject_id=UNSET_CODE, limit=1000, offset=0)
        seen_p = {r["question_id"] for r in pool}
        pool.extend([r for r in unset_pool if r["question_id"] not in seen_p])

    all_qids = [r["question_id"] for r in pool]
    tags_by_q = tag_repo.tags_for_questions(all_qids)
    ans_by_q = answer_repo.answer_state_map(all_qids)
    by_qid = {r["question_id"]: r for r in pool}

    weak_list = [w.strip() for w in (weak_points or []) if w and w.strip()]
    wp_fine_map: list[list[str]] = [_extract_fine_tokens(wp) for wp in weak_list]
    all_requested_tokens: set[str] = set()
    for wp, ftoks in zip(weak_list, wp_fine_map):
        all_requested_tokens.add(wp)
        all_requested_tokens.update(ftoks)
    ctx_fine_tokens = _extract_context_fine_tokens(context_text)
    all_requested_tokens.update(ctx_fine_tokens)

    pref_types = set(question_types or [])
    if grade_filter is None:
        effective_grade = _infer_grade_num((stu or {}).get("grade_note") or "")
        if not effective_grade and context_text:
            effective_grade = _infer_grade_num(context_text[:300])
    else:
        effective_grade = int(grade_filter) if int(grade_filter) in (7, 8, 9) else 0

    skipped_practiced: list[dict] = []
    skipped_difficulty_count = 0
    skipped_grade_count = 0
    selected: list[dict] = []
    selected_ids: set[str] = set()

    # 1. 先处理显式点名的 Q 题号
    for qid in explicit_qids or []:
        q = by_qid.get(qid) or question_repo.get_question(qid)
        if not q or q.get("deleted_at") or q.get("purged_at"):
            continue
        if qid in blocked_ids:
            skipped_practiced.append({
                "question_id": qid,
                "practiced_at": (history_map.get(qid) or {}).get("practiced_at", ""),
                "paper_name": (history_map.get(qid) or {}).get("paper_name", ""),
            })
            continue
        q_copy = dict(q)
        q_copy["match_reasons"] = ["指定题号"]
        q_copy["match_score"] = 100.0
        q_copy["tags"] = tags_by_q.get(qid) or tag_repo.tags_for_question(qid)
        ans_info = ans_by_q.get(qid) or {}
        q_copy["has_answer"] = bool(
            (ans_info.get("answer_text") or "").strip() or int(ans_info.get("asset_count") or 0) > 0
        )
        selected.append(q_copy)
        selected_ids.add(qid)

    # 2. 对题库候选池按「薄弱点精准度 + 细粒度考法词 + 难度硬门槛 + 题型」打分
    in_range_candidates: list[dict] = []
    out_range_candidates: list[dict] = []

    for q in pool:
        qid = q["question_id"]
        if qid in selected_ids:
            continue
        if qid in blocked_ids:
            skipped_practiced.append({
                "question_id": qid,
                "practiced_at": (history_map.get(qid) or {}).get("practiced_at", ""),
                "paper_name": (history_map.get(qid) or {}).get("paper_name", ""),
            })
            continue

        q_diff = int(q.get("difficulty") or 3) if q.get("difficulty_set") else 3
        in_diff_range = lo_d <= q_diff <= hi_d

        q_tags = tags_by_q.get(qid) or []
        q_tag_names = [str(t["name"]) for t in q_tags]
        q_tag_blob = " ".join(q_tag_names)

        # 年级双向硬隔离：已锁定年级（如初二=8）时，严格拦截明确属于其他年级（如七年级或九年级）的题目
        if effective_grade:
            q_grade_num = _infer_grade_num((q.get("source_name") or "") + " " + q_tag_blob)
            if q_grade_num and q_grade_num != effective_grade:
                skipped_grade_count += 1
                continue

        q_text_only = (q.get("question_text") or "").strip()
        q_text = q_text_only + " " + (q.get("source_name") or "")

        score = 0.0
        reasons: list[str] = []
        used_broad_tags: set[str] = set()
        used_fine_tokens: set[str] = set()
        # 记录每个薄弱点上该题获得的精准匹配分（供多薄弱点轮询均衡配额使用）
        wp_specific_scores: dict[int, float] = {}
        wp_broad_scores: dict[int, float] = {}

        if weak_list:
            for wp_idx, wp in enumerate(weak_list):
                wp_spec = 0.0
                wp_broad = 0.0
                frags = _keyword_fragments(wp)
                # (a) 标签匹配：严格区分精准细粒度标签 vs 宽泛一级大类标签
                for frag in frags:
                    for tname in q_tag_names:
                        is_broad = tname in _BROAD_CATEGORY_TAGS
                        if frag.lower() == tname.lower():
                            if is_broad:
                                if tname not in used_broad_tags:
                                    wp_broad = max(wp_broad, 10.0)
                                    used_broad_tags.add(tname)
                                    if f"标签:{tname}" not in reasons:
                                        reasons.append(f"标签:{tname}")
                            else:
                                wp_spec = max(wp_spec, 18.0)
                                if f"标签:{tname}" not in reasons:
                                    reasons.append(f"标签:{tname}")
                            break
                        if len(frag) >= 2 and (frag in tname or (len(tname) >= 2 and tname in frag)):
                            if is_broad and len(tname) < len(frag):
                                # 泛大类标签被复合薄弱词包含（如「一次函数」被「分段一次函数建模」包含）：
                                # 仅允许计 1 次低权重底分，绝不重复叠加淹没精准考法！
                                if tname not in used_broad_tags:
                                    wp_broad = max(wp_broad, 4.0)
                                    used_broad_tags.add(tname)
                                    if f"大类:{tname}" not in reasons:
                                        reasons.append(f"大类:{tname}")
                            else:
                                wp_spec = max(wp_spec, 12.0)
                                if f"相近标签:{tname}" not in reasons:
                                    reasons.append(f"相近标签:{tname}")
                            break
                    if wp_spec > 0:
                        break

                # (b) 细粒度考法词命中题干或标签（如「分段」「注水」「水池」「行程」「绝对值」「斜边中线」「折叠」「动点」）
                fine_hit_pts = 0.0
                for tok in wp_fine_map[wp_idx]:
                    if tok in used_fine_tokens:
                        continue
                    if tok in q_tag_blob or tok in q_text_only:
                        fine_hit_pts += 9.0
                        used_fine_tokens.add(tok)
                        if f"考点:{tok}" not in reasons:
                            reasons.append(f"考点:{tok}")
                        if fine_hit_pts >= 15.0:
                            break
                wp_spec += min(15.0, fine_hit_pts)

                # (c) 直接在题干中命中薄弱词根（非宽泛词优先）
                if wp_spec <= 0:
                    for frag in frags:
                        if len(frag) >= 2 and frag in q_text:
                            if frag in _BROAD_CATEGORY_TAGS:
                                if frag not in used_broad_tags:
                                    wp_broad = max(wp_broad, 4.0)
                                    used_broad_tags.add(frag)
                                    if f"题干含:{frag}" not in reasons:
                                        reasons.append(f"题干含:{frag}")
                            else:
                                wp_spec = max(wp_spec, 8.0)
                                if f"题干含:{frag}" not in reasons:
                                    reasons.append(f"题干含:{frag}")
                                break

                if wp_spec > 0:
                    wp_specific_scores[wp_idx] = wp_spec
                    score += wp_spec
                elif wp_broad > 0:
                    wp_broad_scores[wp_idx] = wp_broad
                    score += wp_broad

            if score <= 0:
                continue

            # (d) 结合诊断报告正文/错因分析中的细粒度特征词做二次精准加权（仅对已命中相关主题的题）
            ctx_pts = 0.0
            for ctok in ctx_fine_tokens:
                if ctok in used_fine_tokens:
                    continue
                if ctok in q_tag_blob or ctok in q_text_only:
                    ctx_pts += 5.0
                    used_fine_tokens.add(ctok)
                    if f"错因特征:{ctok}" not in reasons:
                        reasons.append(f"错因特征:{ctok}")
                    if ctx_pts >= 15.0:
                        break
            score += ctx_pts
        else:
            # 未填薄弱词时按学科/题型/难度筛选
            score = 1.0

        # 难度硬门槛检查
        if not in_diff_range:
            skipped_difficulty_count += 1
            if eff_strict:
                # 严格难度模式下，不进入推荐池；仅把差 1 档的题目保留为“超范围替补”供手动开关放宽时使用
                continue
            gap = abs(q_diff - min(max(q_diff, lo_d), hi_d))
            score -= gap * 6.0

        # 区间内难度导向加分
        if in_diff_range:
            score += 3.0
            if eff_prefer_harder:
                # 冲刺拔高 / 高分段：区间内难度越高加分越多（如 3-5 时 D5 +7.0、D4 +3.5、D3 +0.0）
                score += (q_diff - lo_d) * 3.5

        # 高分段识别“原卷压轴题号”与“伪 D3 入门画图题”
        q_type = q.get("question_type") or UNSET_CODE
        qno = int(q.get("source_question_no") or 0)
        if eff_skip_basic and in_diff_range:
            if (q_type == "choice" and 1 <= qno <= 5 and q_diff <= 3) or (
                q_type == "fill" and 1 <= qno <= 13 and q_diff <= 3
            ):
                score -= 3.0
            elif (q_type == "answer" and qno >= 24 and q_diff >= 4) or (
                q_type == "fill" and qno >= 16 and q_diff >= 4
            ):
                score += 2.5
            if _is_basic_grid_or_intro_trap(q, all_requested_tokens):
                score -= 4.0

        # 题型偏好加分
        if pref_types:
            if q_type in pref_types:
                score += 3.5
            elif q_type != UNSET_CODE:
                score -= 3.0

        ans_info = ans_by_q.get(qid) or {}
        has_ans = bool(
            (ans_info.get("answer_text") or "").strip() or int(ans_info.get("asset_count") or 0) > 0
        )
        if has_ans:
            score += 2.0

        if score > 0:
            q_copy = dict(q)
            q_copy["match_score"] = round(score, 1)
            q_copy["match_reasons"] = reasons[:5] or ["符合学科/难度条件"]
            q_copy["tags"] = q_tags
            q_copy["has_answer"] = has_ans
            q_copy["in_difficulty_range"] = in_diff_range
            q_copy["_wp_specific_scores"] = wp_specific_scores
            q_copy["_wp_broad_scores"] = wp_broad_scores
            if in_diff_range:
                in_range_candidates.append(q_copy)
            else:
                out_range_candidates.append(q_copy)

    def _cand_sort_key(item: dict) -> tuple:
        d_val = int(item.get("difficulty") or 3) if item.get("difficulty_set") else 3
        qno_val = int(item.get("source_question_no") or 0)
        return (
            -float(item["match_score"]),
            -d_val if eff_prefer_harder else d_val,
            -qno_val if eff_prefer_harder else qno_val,
            item["question_id"],
        )

    in_range_candidates.sort(key=_cand_sort_key)
    out_range_candidates.sort(key=_cand_sort_key)
    scored_candidates = in_range_candidates if eff_strict else [*in_range_candidates, *out_range_candidates]

    # 3. 多薄弱点均衡轮询配额选出 need_more 道题（防止单个泛标签占满整张巩固卷）
    need_more = max(0, int(target_count) - len(selected))
    picked_auto: list[dict] = []
    picked_auto_ids: set[str] = set()

    if need_more > 0 and len(weak_list) >= 2 and scored_candidates:
        # 为每个薄弱点建桶：优先放入精准命中该薄弱点的题，其次放仅大类命中该薄弱点的题
        wp_buckets: list[list[dict]] = []
        for wp_idx in range(len(weak_list)):
            spec_list = [
                c for c in scored_candidates if wp_idx in (c.get("_wp_specific_scores") or {})
            ]
            spec_list.sort(
                key=lambda c, idx=wp_idx: (
                    -float((c.get("_wp_specific_scores") or {}).get(idx, 0.0)),
                    _cand_sort_key(c),
                )
            )
            broad_list = [
                c
                for c in scored_candidates
                if wp_idx not in (c.get("_wp_specific_scores") or {})
                and wp_idx in (c.get("_wp_broad_scores") or {})
            ]
            wp_buckets.append([*spec_list, *broad_list])

        # 轮询从各薄弱点桶各挑 1 道最高质量未入选题目
        made_progress = True
        while len(picked_auto) < need_more and made_progress:
            made_progress = False
            for bucket in wp_buckets:
                if len(picked_auto) >= need_more:
                    break
                while bucket:
                    cand = bucket.pop(0)
                    cid = cand["question_id"]
                    if cid in picked_auto_ids:
                        continue
                    picked_auto.append(cand)
                    picked_auto_ids.add(cid)
                    made_progress = True
                    break

    # 不足部分按全局总分顺序补齐
    for cand in scored_candidates:
        if len(picked_auto) >= need_more:
            break
        if cand["question_id"] not in picked_auto_ids:
            picked_auto.append(cand)
            picked_auto_ids.add(cand["question_id"])

    remain_backup = [c for c in scored_candidates if c["question_id"] not in picked_auto_ids][:20]

    # 最终组卷顺序：按「题型顺序 + 难度由浅入深」排列，符合教学认知梯度
    combined = [*selected, *picked_auto]
    combined.sort(
        key=lambda item: (
            paper_service._type_rank(item.get("question_type") or UNSET_CODE),
            int(item.get("difficulty") or 3) if item.get("difficulty_set") else 3,
            item["question_id"],
        )
    )

    for r in (*combined, *remain_backup):
        r.pop("_wp_specific_scores", None)
        r.pop("_wp_broad_scores", None)
        sname = (r.get("source_name") or "").strip()
        qno = r.get("source_question_no")
        r["display_title"] = f"{sname}第{qno}题" if (sname and qno) else (sname or r["question_id"])

    return {
        "recommended": combined,
        "alternates": remain_backup,
        "skipped_practiced_count": len({x["question_id"] for x in skipped_practiced}),
        "skipped_practiced_sample": skipped_practiced[:10],
        "skipped_difficulty_count": skipped_difficulty_count,
        "skipped_grade_count": skipped_grade_count,
        "effective_grade": effective_grade,
        "policy": policy,
    }


# ------------------------------------------------------------------ 学生历次 Gemini 分析结论与建议档案
def _resolve_subject_code(raw_subj: str, fallback: str = UNSET_CODE) -> str:
    clean = (raw_subj or "").strip()
    if not clean or clean == UNSET_CODE:
        return fallback or UNSET_CODE
    valid_codes = {s["subject_id"] for s in system_repo.list_subjects()}
    if clean in valid_codes:
        return clean
    mapped = ai_split_service.map_subject_code(clean)
    return mapped if mapped != UNSET_CODE else (fallback or UNSET_CODE)


def _auto_note_title(
    stu_name: str,
    rec_date: str,
    parsed: dict[str, Any],
    weak_points: list[str],
) -> str:
    if parsed.get("note_title"):
        return str(parsed["note_title"]).strip()
    pt = str(parsed.get("paper_title") or "").strip()
    if pt:
        if stu_name and pt.startswith(f"{stu_name}-"):
            pt = pt[len(stu_name) + 1 :].strip()
        if pt:
            return pt
    if weak_points:
        return f"{'、'.join(weak_points[:2])}诊断分析"
    return f"{rec_date} 错题分析与建议"


def _attach_source_notes_meta(notes: list[dict]) -> list[dict]:
    """为连续分析记录批量补全 source_notes_meta（所合并的原始考试标题与日期），避免 N+1 查询。"""
    all_src_ids: list[str] = []
    for n in notes:
        for sid in n.get("source_note_ids") or []:
            if sid not in all_src_ids:
                all_src_ids.append(sid)
    src_map: dict[str, dict] = {}
    if all_src_ids:
        for row in student_repo.get_diagnosis_notes_by_ids(all_src_ids):
            src_map[row["note_id"]] = {
                "note_id": row["note_id"],
                "title": row.get("title") or row["note_id"],
                "recorded_date": row.get("recorded_date") or (row.get("created_at") or "")[:10],
                "note_kind": row.get("note_kind") or NOTE_KIND_SINGLE,
            }
    for n in notes:
        n["source_notes_meta"] = [
            src_map[sid]
            for sid in (n.get("source_note_ids") or [])
            if sid in src_map
        ]
    return notes


def save_diagnosis_note(
    *,
    student_id: str = "",
    student_name: str = "",
    conclusion_text: str = "",
    title: str = "",
    subject_id: str = "",
    default_subject_id: str = "",
    note_kind: str = "",
    source_note_ids: list[str] | None = None,
    weak_points: list[str] | str | None = None,
    recorded_date: str = "",
    paper_id: str = "",
    deduplicate: bool = False,
) -> ServiceResult:
    """将一次 Gemini 分析结论（单次考试分析或多次合并连续分析）单独保存到对应学生的个人档案。"""
    clean_text = (conclusion_text or "").strip()
    if not clean_text:
        return fail("请粘贴或输入 Gemini 分析结论与建议内容")

    parsed = parse_diagnosis_report(clean_text)

    resolved_sid = (student_id or "").strip()
    stu = student_repo.get_student(resolved_sid) if resolved_sid else None
    if not stu:
        cand_name = (student_name or "").strip() or parsed["student_name"]
        if not cand_name:
            return fail("请先选择学生（或在文本中写明「学生姓名：XXX」），以便将结论单独保存到该生名下")
        s_res = create_or_get_student(cand_name)
        if not s_res.ok or not s_res.data:
            return s_res
        stu = s_res.data["student"]
        resolved_sid = stu["student_id"]

    if note_kind in (NOTE_KIND_SINGLE, NOTE_KIND_CONTINUOUS):
        resolved_kind = note_kind
    elif parsed.get("note_kind") == NOTE_KIND_CONTINUOUS:
        resolved_kind = NOTE_KIND_CONTINUOUS
    else:
        resolved_kind = NOTE_KIND_SINGLE

    valid_src_ids: list[str] = []
    if source_note_ids:
        src_rows = student_repo.get_diagnosis_notes_by_ids(list(source_note_ids))
        by_id = {r["note_id"]: r for r in src_rows if r["student_id"] == resolved_sid}
        valid_src_ids = [sid for sid in dict.fromkeys(source_note_ids) if sid in by_id]

    inferred_subj = parsed["subject_id"]
    if inferred_subj == UNSET_CODE and (title or "").strip():
        inferred_subj = infer_subject_from_text(f"{title}\n{clean_text}")
    fallback_subj = inferred_subj if inferred_subj != UNSET_CODE else _resolve_subject_code(default_subject_id, fallback=UNSET_CODE)
    resolved_subj = _resolve_subject_code(subject_id, fallback=fallback_subj)
    if isinstance(weak_points, str):
        resolved_wp = ai_split_service.parse_tags_list(weak_points) or parsed["weak_points"]
    elif isinstance(weak_points, list):
        resolved_wp = [str(w).strip() for w in dict.fromkeys(weak_points) if str(w).strip()] or parsed["weak_points"]
    else:
        resolved_wp = parsed["weak_points"]

    rec_date = (recorded_date or "").strip() or today_text()
    if (title or "").strip():
        final_title = title.strip()
    elif resolved_kind == NOTE_KIND_CONTINUOUS:
        cnt_suffix = f"（合并{len(valid_src_ids)}次）" if valid_src_ids else ""
        final_title = (
            parsed.get("note_title")
            or f"{rec_date} 阶段连续分析总评{cnt_suffix}"
        )
    else:
        final_title = _auto_note_title(stu["name"], rec_date, parsed, resolved_wp)

    if deduplicate:
        dup = student_repo.find_duplicate_diagnosis_note(resolved_sid, clean_text)
        if dup:
            upd_fields: dict[str, Any] = {}
            if paper_id and not dup.get("paper_id"):
                upd_fields["paper_id"] = paper_id
            if title and title.strip() and title.strip() != dup.get("title"):
                upd_fields["title"] = title.strip()
            if (dup.get("subject_id") or UNSET_CODE) == UNSET_CODE and resolved_subj != UNSET_CODE:
                upd_fields["subject_id"] = resolved_subj
            if upd_fields:
                student_repo.update_diagnosis_note(dup["note_id"], **upd_fields)
            latest_dup = student_repo.get_diagnosis_note(dup["note_id"]) or dup
            _attach_source_notes_meta([latest_dup])
            return ok(
                f"已关联「{stu['name']}」的错题档案：《{latest_dup['title']}》",
                {"note_id": dup["note_id"], "student": stu, "note": latest_dup, "deduplicated": True},
            )

    nid = student_repo.create_diagnosis_note(
        resolved_sid,
        title=final_title,
        conclusion_text=clean_text,
        subject_id=resolved_subj,
        note_kind=resolved_kind,
        source_note_ids=valid_src_ids,
        weak_points=resolved_wp,
        recorded_date=rec_date,
        paper_id=paper_id,
    )
    note = student_repo.get_diagnosis_note(nid)
    if note:
        _attach_source_notes_meta([note])
    subj_tag = (
        f" · {note['subject_name']}"
        if (note and note.get("subject_id") and note.get("subject_id") != UNSET_CODE and note.get("subject_name"))
        else ""
    )
    kind_label = "连续分析结论" if resolved_kind == NOTE_KIND_CONTINUOUS else "单次考试分析"
    system_repo.log_action(
        "student_note.create",
        "student_note",
        nid,
        {
            "student_id": resolved_sid,
            "student_name": stu["name"],
            "subject_id": resolved_subj,
            "note_kind": resolved_kind,
            "title": final_title,
        },
    )
    return ok(
        f"已保存到「{stu['name']}{subj_tag}」的{kind_label}：《{final_title}》",
        {"note_id": nid, "student": stu, "note": note, "deduplicated": False},
    )


def list_diagnosis_notes(
    student_id: str,
    *,
    subject_id: str = "",
    note_kind: str = "",
    limit: int = 100,
) -> list[dict]:
    rows = student_repo.list_diagnosis_notes(
        student_id, subject_id=subject_id, note_kind=note_kind, limit=limit
    )
    return _attach_source_notes_meta(rows)


def count_diagnosis_notes_by_kind(student_id: str, *, subject_id: str = "") -> dict[str, int]:
    return student_repo.count_diagnosis_notes_by_kind(student_id, subject_id=subject_id)


def get_latest_continuous_note(student_id: str, *, subject_id: str = "") -> dict | None:
    rows = list_diagnosis_notes(
        student_id, subject_id=subject_id, note_kind=NOTE_KIND_CONTINUOUS, limit=1
    )
    return rows[0] if rows else None


def update_diagnosis_note(
    note_id: str,
    *,
    title: str,
    conclusion_text: str,
    subject_id: str = "",
    note_kind: str = "",
    source_note_ids: list[str] | None = None,
    weak_points: list[str] | str | None = None,
    recorded_date: str = "",
) -> ServiceResult:
    existing = student_repo.get_diagnosis_note(note_id)
    if not existing:
        return fail("该条分析记录不存在或已被删除")
    clean_text = (conclusion_text or "").strip()
    if not clean_text:
        return fail("分析结论与建议内容不能为空")

    parsed = parse_diagnosis_report(clean_text)
    if isinstance(weak_points, str):
        wp_list = ai_split_service.parse_tags_list(weak_points)
    elif isinstance(weak_points, list):
        wp_list = [str(w).strip() for w in dict.fromkeys(weak_points) if str(w).strip()]
    else:
        wp_list = parsed["weak_points"]

    rec_date = (recorded_date or "").strip() or existing.get("recorded_date") or today_text()
    resolved_subj = _resolve_subject_code(subject_id, fallback=existing.get("subject_id") or parsed["subject_id"])
    final_title = (title or "").strip() or _auto_note_title(
        existing.get("student_name") or "", rec_date, parsed, wp_list
    )

    upd_kwargs: dict[str, Any] = {
        "title": final_title,
        "conclusion_text": clean_text,
        "subject_id": resolved_subj,
        "weak_points": wp_list,
        "recorded_date": rec_date,
    }
    if note_kind in (NOTE_KIND_SINGLE, NOTE_KIND_CONTINUOUS):
        upd_kwargs["note_kind"] = note_kind
    if source_note_ids is not None:
        upd_kwargs["source_note_ids"] = [x for x in source_note_ids if x != note_id]

    student_repo.update_diagnosis_note(note_id, **upd_kwargs)
    updated = student_repo.get_diagnosis_note(note_id)
    if updated:
        _attach_source_notes_meta([updated])
    return ok(f"已更新分析记录：《{final_title}》", {"note": updated})


def delete_diagnosis_note(note_id: str) -> ServiceResult:
    existing = student_repo.get_diagnosis_note(note_id)
    if not existing:
        return fail("该条分析记录不存在")
    student_repo.delete_diagnosis_note(note_id)
    system_repo.log_action(
        "student_note.delete",
        "student_note",
        note_id,
        {"student_id": existing["student_id"], "title": existing.get("title") or ""},
    )
    return ok(f"已删除分析记录：《{existing.get('title') or note_id}》")


def _distinct_concrete_subjects(notes: list[dict]) -> list[tuple[str, str]]:
    """提取笔记列表中的去重具体学科 (subject_id, subject_name) 列表（不含 unset）。"""
    subj_map = {s["subject_id"]: s["name"] for s in system_repo.list_subjects()}
    seen: dict[str, str] = {}
    for n in notes:
        sid = (n.get("subject_id") or "").strip()
        if sid and sid != UNSET_CODE and sid not in seen:
            seen[sid] = n.get("subject_name") or subj_map.get(sid, sid)
    ordered = sorted(
        seen.items(),
        key=lambda kv: (SUBJECT_PRIORITY_ORDER.index(kv[0]) if kv[0] in SUBJECT_PRIORITY_ORDER else 99, kv[0]),
    )
    return ordered


def build_gemini_followup_prompt(
    student_id: str,
    *,
    note_ids: list[str] | None = None,
    subject_id: str = "",
    max_notes: int = 5,
) -> dict[str, Any]:
    """将该学生的单学科历史分析结论按时间线整理为纯文本摘要与可直接发给 Gemini 的连续追踪提示词。

    严格按「学生 × 学科」隔离：禁止把数学与物理等不同学科的历史记录拼进同一个 Gemini 对话提示词。
    """
    stu = student_repo.get_student(student_id)
    empty_res: dict[str, Any] = {
        "student": stu,
        "subject_id": "",
        "subject_name": "",
        "note_count": 0,
        "note_ids": [],
        "history_summary": "",
        "followup_prompt": "",
        "mixed_subjects": False,
        "mixed_subject_names": [],
        "error": "",
    }
    if not stu:
        return empty_res

    subj_dict = {s["subject_id"]: s["name"] for s in system_repo.list_subjects()}
    target_subj = (subject_id or "").strip()

    if note_ids is not None:
        notes = [
            n
            for n in student_repo.get_diagnosis_notes_by_ids(note_ids)
            if n["student_id"] == student_id
        ]
    else:
        if not target_subj:
            # 未指定学科时，自动锁定该生最近一条有具体学科的记录，绝不把多学科混拼进同一个提示词
            latest_any = student_repo.list_diagnosis_notes(student_id, limit=20)
            latest_concrete = next(
                (n["subject_id"] for n in latest_any if n.get("subject_id") and n["subject_id"] != UNSET_CODE),
                "",
            )
            target_subj = latest_concrete or (UNSET_CODE if latest_any else "")
        recent_desc = student_repo.list_diagnosis_notes(
            student_id, subject_id=target_subj, limit=max(1, int(max_notes))
        )
        notes = list(reversed(recent_desc))

    if not notes:
        return empty_res

    concrete_subjs = _distinct_concrete_subjects(notes)
    if len(concrete_subjs) > 1:
        names = [name for _, name in concrete_subjs]
        return {
            **empty_res,
            "note_count": len(notes),
            "note_ids": [n["note_id"] for n in notes],
            "mixed_subjects": True,
            "mixed_subject_names": names,
            "error": (
                f"所选记录横跨多个学科（{'、'.join(names)}），"
                "同一名学生的不同学科不能混在同一个 Gemini 对话框分析，请仅勾选同一学科的历史记录。"
            ),
        }

    if len(concrete_subjs) == 1:
        resolved_subj_id, resolved_subj_name = concrete_subjs[0]
    elif target_subj and target_subj != UNSET_CODE:
        resolved_subj_id = target_subj
        resolved_subj_name = subj_dict.get(target_subj, target_subj)
    else:
        resolved_subj_id = UNSET_CODE
        resolved_subj_name = ""

    grade_str = f"（{stu['grade_note']}）" if stu.get("grade_note") else ""
    header_subj = f"｜学科：【{resolved_subj_name}】" if resolved_subj_name else ""
    blocks: list[str] = [f"学生：{stu['name']}{grade_str}{header_subj}｜历史分析档案（共 {len(notes)} 次）"]
    for idx, n in enumerate(notes, start=1):
        subj_label = (
            f"｜学科：{n['subject_name']}"
            if (n.get("subject_id") and n.get("subject_id") != UNSET_CODE and n.get("subject_name"))
            else ""
        )
        wp_str = "、".join(n.get("weak_points") or []) or "（未单独标标签，详见结论正文）"
        rdate = n.get("recorded_date") or (n.get("created_at") or "")[:10]
        blocks.append(
            f"--- 历史记录 {idx}：{rdate} · {n.get('title') or '错题分析'}{subj_label} ---\n"
            f"薄弱知识点：{wp_str}\n"
            f"结论与建议：\n{(n.get('conclusion_text') or '').strip()}"
        )

    history_summary = "\n\n".join(blocks)
    followup_prompt = build_followup_diagnosis_prompt(
        stu["name"],
        stu.get("grade_note") or "",
        history_summary,
        subject_name=resolved_subj_name,
    )
    return {
        "student": stu,
        "subject_id": resolved_subj_id,
        "subject_name": resolved_subj_name,
        "note_count": len(notes),
        "note_ids": [n["note_id"] for n in notes],
        "history_summary": history_summary,
        "followup_prompt": followup_prompt,
        "mixed_subjects": False,
        "mixed_subject_names": [],
        "error": "",
    }


def _format_notes_history_blocks(
    stu: dict,
    notes: list[dict],
    resolved_subj_name: str,
) -> str:
    grade_str = f"（{stu['grade_note']}）" if stu.get("grade_note") else ""
    header_subj = f"｜学科：【{resolved_subj_name}】" if resolved_subj_name else ""
    blocks: list[str] = [f"学生：{stu['name']}{grade_str}{header_subj}｜参与合并记录（共 {len(notes)} 条）"]
    for idx, n in enumerate(notes, start=1):
        kind_tag = "【前期连续阶段总评】" if n.get("note_kind") == NOTE_KIND_CONTINUOUS else f"单次考试 {idx}"
        subj_label = (
            f"｜学科：{n['subject_name']}"
            if (n.get("subject_id") and n.get("subject_id") != UNSET_CODE and n.get("subject_name"))
            else ""
        )
        wp_str = "、".join(n.get("weak_points") or []) or "（未单独标标签，详见结论正文）"
        rdate = n.get("recorded_date") or (n.get("created_at") or "")[:10]
        blocks.append(
            f"--- {kind_tag}：{rdate} · {n.get('title') or '错题分析'}{subj_label} ---\n"
            f"薄弱知识点：{wp_str}\n"
            f"结论与建议：\n{(n.get('conclusion_text') or '').strip()}"
        )
    return "\n\n".join(blocks)


def build_continuous_merge_prompt_bundle(
    student_id: str,
    *,
    note_ids: list[str],
    subject_id: str = "",
) -> dict[str, Any]:
    """将所选的同学生同学科多次考试记录（或前期连续总评＋新增单次考试）组装为「合并连续分析提示词」。"""
    stu = student_repo.get_student(student_id)
    empty_res: dict[str, Any] = {
        "student": stu,
        "subject_id": "",
        "subject_name": "",
        "note_count": 0,
        "source_note_ids": [],
        "source_labels": [],
        "history_summary": "",
        "merge_prompt": "",
        "mixed_subjects": False,
        "mixed_subject_names": [],
        "error": "",
    }
    if not stu or not note_ids:
        return empty_res

    notes = [
        n
        for n in student_repo.get_diagnosis_notes_by_ids(note_ids)
        if n["student_id"] == student_id
    ]
    if not notes:
        return empty_res

    concrete_subjs = _distinct_concrete_subjects(notes)
    if len(concrete_subjs) > 1:
        names = [name for _, name in concrete_subjs]
        return {
            **empty_res,
            "note_count": len(notes),
            "source_note_ids": [n["note_id"] for n in notes],
            "mixed_subjects": True,
            "mixed_subject_names": names,
            "error": (
                f"所选记录横跨多个学科（{'、'.join(names)}），"
                "同一名学生的不同学科不能合并生成同一份连续分析结论，请仅勾选同一学科的记录。"
            ),
        }

    subj_dict = {s["subject_id"]: s["name"] for s in system_repo.list_subjects()}
    if len(concrete_subjs) == 1:
        resolved_subj_id, resolved_subj_name = concrete_subjs[0]
    elif subject_id and subject_id != UNSET_CODE:
        resolved_subj_id = subject_id
        resolved_subj_name = subj_dict.get(subject_id, subject_id)
    else:
        resolved_subj_id = UNSET_CODE
        resolved_subj_name = ""

    has_prior_cont = any(n.get("note_kind") == NOTE_KIND_CONTINUOUS for n in notes)
    history_summary = _format_notes_history_blocks(stu, notes, resolved_subj_name)
    merge_prompt = build_continuous_merge_prompt(
        stu["name"],
        stu.get("grade_note") or "",
        history_summary,
        subject_name=resolved_subj_name,
        has_prior_continuous=has_prior_cont,
    )
    return {
        "student": stu,
        "subject_id": resolved_subj_id,
        "subject_name": resolved_subj_name,
        "note_count": len(notes),
        "source_note_ids": [n["note_id"] for n in notes],
        "source_labels": [
            f"{n.get('recorded_date') or ''} · {n.get('title') or n['note_id']}"
            for n in notes
        ],
        "history_summary": history_summary,
        "merge_prompt": merge_prompt,
        "mixed_subjects": False,
        "mixed_subject_names": [],
        "error": "",
    }


def build_snowball_followup_prompt(
    student_id: str,
    *,
    subject_id: str = "",
    max_recent_singles: int = 3,
) -> dict[str, Any]:
    """滚雪球式连续追踪：优先取「最新 1 份连续分析总评 ＋ 此后新增的单次考试」，避免把所有历史旧卷堆砌进 Gemini 对话。"""
    stu = student_repo.get_student(student_id)
    if not stu:
        return build_gemini_followup_prompt(student_id, subject_id=subject_id)

    target_subj = (subject_id or "").strip()
    if not target_subj:
        latest_any = student_repo.list_diagnosis_notes(student_id, limit=20)
        target_subj = next(
            (n["subject_id"] for n in latest_any if n.get("subject_id") and n["subject_id"] != UNSET_CODE),
            UNSET_CODE if latest_any else "",
        )

    latest_cont = get_latest_continuous_note(student_id, subject_id=target_subj)
    if not latest_cont:
        return build_gemini_followup_prompt(
            student_id, subject_id=target_subj, max_notes=max_recent_singles
        )

    # 筛选在最新连续总评之后新增的（且未被它合并消化过的）单次考试记录
    consumed_ids = set(latest_cont.get("source_note_ids") or [])
    cont_key = (
        latest_cont.get("recorded_date") or "",
        latest_cont.get("created_at") or "",
        latest_cont["note_id"],
    )
    singles_desc = list_diagnosis_notes(
        student_id, subject_id=target_subj, note_kind=NOTE_KIND_SINGLE, limit=30
    )
    newer_singles: list[dict] = []
    for sn in singles_desc:
        if sn["note_id"] in consumed_ids:
            continue
        sn_key = (sn.get("recorded_date") or "", sn.get("created_at") or "", sn["note_id"])
        if sn_key > cont_key:
            newer_singles.append(sn)
    newer_singles = list(reversed(newer_singles[:max_recent_singles]))

    picked_ids = [latest_cont["note_id"], *[n["note_id"] for n in newer_singles]]
    bundle = build_gemini_followup_prompt(
        student_id, note_ids=picked_ids, subject_id=target_subj
    )
    bundle["used_continuous_id"] = latest_cont["note_id"]
    bundle["newer_single_ids"] = [n["note_id"] for n in newer_singles]
    return bundle


def get_rolling_archive_state(
    student_id: str,
    *,
    subject_id: str = "",
) -> dict[str, Any]:
    """计算某学生单学科的「滚动累计结论」唯一主档状态与下一步自动提示词（零手动勾选）。

    返回 5 种清晰状态（action_mode）：
    - 'roll_update'        ：已有滚动累计结论，且有 1+ 次尚未加入的新单次考试 → 自动拼「当前滚动结论 + 新单考」
    - 'first_roll'         ：尚无滚动累计结论，但已有 2+ 次单次考试 → 自动拼「全部单考首次合并」
    - 'ready_for_next_exam'：已有滚动累计结论，且所有单次考试都已累计完毕 → 自动拼「带最新滚动结论分析下次新卷」
    - 'single_only'        ：尚无滚动累计结论，仅有 1 次单次考试 → 自动拼「带第 1 次单考分析第 2 次新卷」
    - 'empty'              ：尚无任何单次/滚动记录
    """
    single_notes = list_diagnosis_notes(
        student_id, subject_id=subject_id, note_kind=NOTE_KIND_SINGLE, limit=200
    )
    continuous_notes = list_diagnosis_notes(
        student_id, subject_id=subject_id, note_kind=NOTE_KIND_CONTINUOUS, limit=100
    )
    latest_rolling = continuous_notes[0] if continuous_notes else None
    older_rolling = continuous_notes[1:] if len(continuous_notes) > 1 else []

    singles_chrono = list(reversed(single_notes))
    all_covered_single_ids = [n["note_id"] for n in singles_chrono]

    # 计算哪些单次考试已累计进入 latest_rolling（支持传递展开旧版滚动结论的来源）
    merged_single_ids: set[str] = set()
    if latest_rolling:
        cont_by_id = {c["note_id"]: c for c in continuous_notes}
        queue = list(latest_rolling.get("source_note_ids") or [])
        seen_q: set[str] = set()
        while queue:
            cur_id = queue.pop(0)
            if cur_id in seen_q:
                continue
            seen_q.add(cur_id)
            if cur_id in cont_by_id:
                queue.extend(cont_by_id[cur_id].get("source_note_ids") or [])
            else:
                merged_single_ids.add(cur_id)

        # 兼容极少数手工保存连续结论但未填来源的记录：按日期/时间早于等于该连续结论的视为已累计
        if not merged_single_ids:
            rk = (
                latest_rolling.get("recorded_date") or "",
                latest_rolling.get("created_at") or "",
                latest_rolling["note_id"],
            )
            for sn in singles_chrono:
                sk = (sn.get("recorded_date") or "", sn.get("created_at") or "", sn["note_id"])
                if sk <= rk:
                    merged_single_ids.add(sn["note_id"])

    single_id_set = set(all_covered_single_ids)
    merged_single_ids &= single_id_set
    pending_single_notes = [n for n in singles_chrono if n["note_id"] not in merged_single_ids]

    subj_arg = subject_id if (subject_id and subject_id != UNSET_CODE) else ""
    auto_prompt = ""
    auto_prompt_title = ""
    auto_prompt_hint = ""
    action_mode = "empty"

    if latest_rolling and pending_single_notes:
        action_mode = "roll_update"
        pick_ids = [latest_rolling["note_id"], *[n["note_id"] for n in pending_single_notes]]
        bundle = build_continuous_merge_prompt_bundle(
            student_id, note_ids=pick_ids, subject_id=subj_arg
        )
        auto_prompt = bundle.get("merge_prompt") or ""
        auto_prompt_title = f"🔄 将最近 {len(pending_single_notes)} 次新考试加入「滚动累计结论」"
        auto_prompt_hint = (
            "系统已自动组合「当前滚动累计结论 ＋ 待加入的新考试」，无需手动勾选。"
            "一键复制发给 Gemini，再把回复粘贴到下方点保存，即可滚动升级为最新版！"
        )
    elif (not latest_rolling) and len(singles_chrono) >= 2:
        action_mode = "first_roll"
        bundle = build_continuous_merge_prompt_bundle(
            student_id, note_ids=all_covered_single_ids, subject_id=subj_arg
        )
        auto_prompt = bundle.get("merge_prompt") or ""
        auto_prompt_title = f"✨ 将已有 {len(singles_chrono)} 次单次结论首次合并为「滚动累计结论」"
        auto_prompt_hint = (
            "系统已自动组合该科全部单次考试结论。一键复制发给 Gemini，"
            "再把回复粘贴到下方点保存，即可建立「滚动累计结论」主档！"
        )
    elif latest_rolling and not pending_single_notes:
        action_mode = "ready_for_next_exam"
        bundle = build_gemini_followup_prompt(
            student_id, note_ids=[latest_rolling["note_id"]], subject_id=subj_arg
        )
        auto_prompt = bundle.get("followup_prompt") or ""
        auto_prompt_title = "📋 带「当前滚动累计结论」去分析下一次新试卷"
        auto_prompt_hint = (
            "所有已记录的单次考试都已同步到最新「滚动累计结论」。"
            "下次拿到新试卷时，一键复制此提示词连同新试卷发给 Gemini 即可。"
        )
    elif (not latest_rolling) and len(singles_chrono) == 1:
        action_mode = "single_only"
        bundle = build_gemini_followup_prompt(
            student_id, note_ids=[singles_chrono[0]["note_id"]], subject_id=subj_arg
        )
        auto_prompt = bundle.get("followup_prompt") or ""
        auto_prompt_title = "📋 带第 1 次单次结论去分析第 2 次新试卷"
        auto_prompt_hint = (
            "当前仅有 1 次单次考试结论。拿到第 2 次试卷时可复制此提示词发给 Gemini，"
            "或在右侧「📝 单次考试结论」录完第 2 次后一键合并成「滚动累计结论」。"
        )

    return {
        "action_mode": action_mode,
        "single_notes": single_notes,
        "continuous_notes": continuous_notes,
        "latest_rolling": latest_rolling,
        "older_rolling": older_rolling,
        "merged_single_ids": merged_single_ids,
        "pending_single_notes": pending_single_notes,
        "all_covered_single_ids": all_covered_single_ids,
        "auto_prompt": auto_prompt,
        "auto_prompt_title": auto_prompt_title,
        "auto_prompt_hint": auto_prompt_hint,
    }


def combine_diagnosis_notes_for_matching(
    note_ids: list[str],
    *,
    target_count: int | None = None,
) -> ServiceResult:
    """调用 1 条或多条同学生同学科历史保存的 Gemini 分析结论，合并薄弱点与审题提醒并立即匹配对症巩固题。"""
    notes = student_repo.get_diagnosis_notes_by_ids(note_ids)
    if not notes:
        return fail("请至少选择 1 条历史分析记录")

    concrete_subjs = _distinct_concrete_subjects(notes)
    if len(concrete_subjs) > 1:
        names = "、".join(name for _, name in concrete_subjs)
        return fail(f"所选记录包含多个学科（{names}），不能合并到同一张巩固卷，请只勾选同一学科的记录后再抽题")

    latest = notes[-1]
    student_id = latest["student_id"]
    student_name = latest.get("student_name") or ""

    merged_wp: list[str] = []
    merged_qtypes: list[str] = []
    merged_qids: list[str] = []
    intro_parts: list[str] = []
    raw_parts: list[str] = []
    min_diffs: list[int] = []
    max_diffs: list[int] = []
    explicit_diff_flags: list[bool] = []
    counts: list[int] = []
    resolved_subj = UNSET_CODE

    for n in notes:
        txt = (n.get("conclusion_text") or "").strip()
        p = parse_diagnosis_report(txt)
        for w in [*(n.get("weak_points") or []), *(p.get("weak_points") or [])]:
            if w and w not in merged_wp:
                merged_wp.append(w)
        for qt in p.get("question_types") or []:
            if qt and qt not in merged_qtypes:
                merged_qtypes.append(qt)
        for qid in p.get("explicit_qids") or []:
            if qid and qid not in merged_qids:
                merged_qids.append(qid)
        if p.get("intro_note"):
            for line in p["intro_note"].splitlines():
                clean_l = re.sub(r"^\d+[\.、\s]+", "", line.strip()).strip()
                if clean_l and clean_l not in intro_parts:
                    intro_parts.append(clean_l)
        if p.get("has_explicit_difficulty"):
            min_diffs.append(int(p.get("min_difficulty") or 1))
            max_diffs.append(int(p.get("max_difficulty") or 5))
            explicit_diff_flags.append(True)
        counts.append(int(p.get("target_count") or 8))
        n_subj = n.get("subject_id") or p.get("subject_id") or UNSET_CODE
        if n_subj != UNSET_CODE:
            resolved_subj = n_subj
        rdate = n.get("recorded_date") or (n.get("created_at") or "")[:10]
        raw_parts.append(f"【{rdate} · {n.get('title') or '分析记录'}】\n{txt}")

    has_explicit_diff = bool(explicit_diff_flags)
    final_min_d = min(min_diffs) if min_diffs else 1
    final_max_d = max(max_diffs) if max_diffs else 5
    if target_count is not None:
        final_count = max(1, min(50, int(target_count)))
    elif len(notes) == 1:
        final_count = counts[0]
    else:
        final_count = min(20, max(10, max(counts)))

    numbered_intro = "\n".join(f"{idx}. {line}" for idx, line in enumerate(intro_parts[:5], start=1))
    stu_prefix = f"{student_name}-" if student_name else ""
    if len(notes) == 1:
        only_p = parse_diagnosis_report(notes[0].get("conclusion_text") or "")
        paper_title = (
            only_p.get("paper_title")
            or f"{stu_prefix}{notes[0].get('title') or '错题巩固'}练习"
        )
    else:
        wp_head = "、".join(merged_wp[:2]) if merged_wp else "阶段综合"
        paper_title = f"{stu_prefix}{wp_head}（合并{len(notes)}次诊断）巩固练习"

    combined_text = "\n\n".join(raw_parts)
    matched = recommend_questions(
        student_id=student_id,
        subject_id=resolved_subj,
        weak_points=merged_wp,
        question_types=merged_qtypes,
        min_difficulty=final_min_d,
        max_difficulty=final_max_d,
        target_count=final_count,
        explicit_qids=merged_qids,
        exclude_practiced=True,
        context_text=combined_text,
        has_explicit_difficulty=has_explicit_diff,
        strict_difficulty=True,
        respect_ability_level=True,
    )
    eff_policy = matched.get("policy") or {}
    eff_min_d = int(eff_policy.get("min_difficulty") or final_min_d)
    eff_max_d = int(eff_policy.get("max_difficulty") or final_max_d)

    combined_parsed = {
        "student_name": student_name,
        "subject_id": resolved_subj,
        "paper_title": paper_title,
        "weak_points": merged_wp,
        "question_types": merged_qtypes,
        "min_difficulty": eff_min_d,
        "max_difficulty": eff_max_d,
        "has_explicit_difficulty": has_explicit_diff,
        "target_count": final_count,
        "intro_note": numbered_intro,
        "explicit_qids": merged_qids,
    }
    rec_cnt = len(matched.get("recommended") or [])
    return ok(
        f"已调用 {len(notes)} 条历史分析记录，智能匹配出 {rec_cnt} 道推荐巩固题",
        {
            "student_id": student_id,
            "student_name": student_name,
            "subject_id": resolved_subj,
            "paper_title": paper_title,
            "weak_points": merged_wp,
            "intro_note": numbered_intro,
            "combined_text": combined_text,
            "parsed": combined_parsed,
            "matched": matched,
            "policy": eff_policy,
        },
    )


# ------------------------------------------------------------------ 一键建立针对性巩固卷并生成双份 PDF
def create_targeted_paper(
    *,
    paper_name: str,
    question_ids: list[str],
    student_id: str = "",
    student_name: str = "",
    subject_id: str = "",
    paper_mode: str = "practice",
    intro_note: str = "",
    show_intro_note: bool = True,
    diagnosis_raw: str = "",
    save_to_student_notes: bool = True,
    note_title: str = "",
    generate_pdfs: bool = True,
) -> ServiceResult:
    """创建针对性巩固卷（关联学生、写入卷首审题提醒框、可选直接生成学生版+答案版 PDF 并记入做题记录）。"""
    clean_qids = [str(q).strip() for q in dict.fromkeys(question_ids or []) if str(q).strip()]
    if not clean_qids:
        return fail("请至少选择 1 道题目组成巩固卷")

    resolved_stu_id = (student_id or "").strip()
    resolved_stu_name = (student_name or "").strip()
    if not resolved_stu_id and resolved_stu_name:
        stu_res = create_or_get_student(resolved_stu_name)
        if stu_res.ok and stu_res.data and stu_res.data.get("student"):
            resolved_stu_id = stu_res.data["student"]["student_id"]
            resolved_stu_name = stu_res.data["student"]["name"]
    elif resolved_stu_id and not resolved_stu_name:
        stu = student_repo.get_student(resolved_stu_id)
        if stu:
            resolved_stu_name = stu["name"]

    final_title = (paper_name or "").strip()
    if not final_title:
        prefix = f"{resolved_stu_name}-" if resolved_stu_name else ""
        final_title = f"{prefix}错题针对性巩固卷"

    pid = paper_repo.create_paper(
        final_title,
        subject_id=subject_id if subject_id != UNSET_CODE else "",
        paper_mode=paper_mode if paper_mode in ("practice", "exam") else "practice",
        student_id=resolved_stu_id,
        intro_note=(intro_note or "").strip(),
        show_intro_note=1 if show_intro_note else 0,
        diagnosis_raw=(diagnosis_raw or "").strip(),
        notes="基于错题诊断生成的针对性巩固练习",
    )

    add_res = paper_service.add_questions(pid, clean_qids)
    if not add_res.ok:
        paper_repo.delete_paper(pid)
        return add_res

    stu_pdf_path = ""
    ans_pdf_path = ""
    if generate_pdfs:
        r_stu = paper_pdf_service.generate(pid, "student")
        r_ans = paper_pdf_service.generate(pid, "answer")
        if r_stu.ok and r_stu.data:
            stu_pdf_path = r_stu.data.get("path") or ""
        if r_ans.ok and r_ans.data:
            ans_pdf_path = r_ans.data.get("path") or ""
    elif resolved_stu_id:
        student_repo.record_paper_questions(resolved_stu_id, pid, final_title, clean_qids)

    saved_note_id = ""
    if save_to_student_notes and resolved_stu_id and (diagnosis_raw or "").strip():
        n_res = save_diagnosis_note(
            student_id=resolved_stu_id,
            conclusion_text=diagnosis_raw,
            title=note_title,
            subject_id=subject_id,
            paper_id=pid,
            deduplicate=True,
        )
        if n_res.ok and n_res.data:
            saved_note_id = n_res.data.get("note_id") or ""

    system_repo.log_action(
        "targeted_paper.create",
        "paper",
        pid,
        {
            "student_id": resolved_stu_id,
            "questions": len(clean_qids),
            "generated_pdf": bool(stu_pdf_path),
            "note_id": saved_note_id,
        },
    )

    stu_tip = f"（已记入「{resolved_stu_name}」的已练题档案，下次出卷自动避重）" if resolved_stu_id else ""
    return ok(
        f"已生成巩固卷《{final_title}》（共 {len(clean_qids)} 题）{stu_tip}",
        {
            "paper_id": pid,
            "student_id": resolved_stu_id,
            "student_name": resolved_stu_name,
            "student_pdf_path": stu_pdf_path,
            "answer_pdf_path": ans_pdf_path,
            "question_count": len(clean_qids),
            "note_id": saved_note_id,
        },
    )
