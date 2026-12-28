"""学生极简档案（students）、做题防重历史（student_question_history）与历次诊断建议档案（student_diagnosis_notes）仓储。"""
from __future__ import annotations

import json
from typing import Any

from app.config.defaults import DEFAULT_STUDENT_ABILITY_LEVEL, STUDENT_ABILITY_LEVELS
from app.database.connection import query_all, query_one, transaction
from app.repositories.base import row_to_dict, rows_to_dicts
from app.utils.ids import SEQ_STU_HISTORY, SEQ_STU_NOTE, SEQ_STUDENT, next_id, now_text, today_text

STUDENT_FIELDS = {"name", "grade_note", "ability_level", "status"}


def normalize_ability_level(level: str | None) -> str:
    clean = (level or "").strip().lower()
    return clean if clean in STUDENT_ABILITY_LEVELS else DEFAULT_STUDENT_ABILITY_LEVEL
NOTE_FIELDS = {
    "subject_id",
    "note_kind",
    "source_note_ids_json",
    "title",
    "weak_points_json",
    "conclusion_text",
    "paper_id",
    "recorded_date",
}


def list_students(include_archived: bool = False) -> list[dict]:
    where = "" if include_archived else "WHERE s.status = 'active' "
    return rows_to_dicts(
        query_all(
            "SELECT s.*, "
            "(SELECT COUNT(*) FROM student_question_history h "
            " WHERE h.student_id = s.student_id AND h.allow_repractice = 0) AS blocked_count, "
            "(SELECT COUNT(*) FROM student_question_history h "
            " WHERE h.student_id = s.student_id) AS total_practiced_count, "
            "(SELECT COUNT(*) FROM practice_papers p "
            " WHERE p.student_id = s.student_id) AS paper_count, "
            "(SELECT COUNT(*) FROM student_diagnosis_notes n "
            " WHERE n.student_id = s.student_id) AS note_count "
            f"FROM students s {where}"
            "ORDER BY s.updated_at DESC, s.student_id ASC"
        )
    )


def get_student(student_id: str) -> dict | None:
    if not student_id:
        return None
    return row_to_dict(
        query_one("SELECT * FROM students WHERE student_id = ?", (student_id,))
    )


def get_student_by_name(name: str) -> dict | None:
    clean = (name or "").strip()
    if not clean:
        return None
    return row_to_dict(
        query_one("SELECT * FROM students WHERE name = ?", (clean,))
    )


def create_student(
    name: str,
    grade_note: str = "",
    ability_level: str = DEFAULT_STUDENT_ABILITY_LEVEL,
) -> str:
    clean_name = (name or "").strip()
    clean_note = (grade_note or "").strip()
    clean_level = normalize_ability_level(ability_level)
    with transaction() as conn:
        sid = next_id(conn, SEQ_STUDENT)
        ts = now_text()
        conn.execute(
            "INSERT INTO students(student_id, name, grade_note, ability_level, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 'active', ?, ?)",
            (sid, clean_name, clean_note, clean_level, ts, ts),
        )
    return sid


def update_student(student_id: str, **fields: Any) -> None:
    data = {k: v for k, v in fields.items() if k in STUDENT_FIELDS}
    if not data:
        return
    if "ability_level" in data:
        data["ability_level"] = normalize_ability_level(str(data["ability_level"] or ""))
    data["updated_at"] = now_text()
    assignments = ", ".join(f"{k} = ?" for k in data)
    with transaction() as conn:
        conn.execute(
            f"UPDATE students SET {assignments} WHERE student_id = ?",
            (*data.values(), student_id),
        )


def delete_student(student_id: str) -> None:
    with transaction() as conn:
        conn.execute("UPDATE practice_papers SET student_id = NULL WHERE student_id = ?", (student_id,))
        conn.execute("DELETE FROM students WHERE student_id = ?", (student_id,))


# ------------------------------------------------------------------ 做题历史与防重抽
def record_paper_questions(
    student_id: str,
    paper_id: str,
    paper_name: str,
    question_ids: list[str],
) -> int:
    """将试卷中的题目记入该学生的已练记录（同一 paper_id 重复生成学生版/答案版 PDF 幂等不重复累加次数）。"""
    if not student_id or not question_ids:
        return 0
    unique_qids = [str(q) for q in dict.fromkeys(question_ids) if q]
    if not unique_qids:
        return 0
    written = 0
    with transaction() as conn:
        ts = now_text()
        for qid in unique_qids:
            hid = next_id(conn, SEQ_STU_HISTORY)
            conn.execute(
                "INSERT INTO student_question_history("
                "history_id, student_id, question_id, paper_id, paper_name, "
                "practice_count, allow_repractice, practiced_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, 1, 0, ?, ?) "
                "ON CONFLICT(student_id, question_id) DO UPDATE SET "
                "practice_count = CASE "
                "  WHEN COALESCE(student_question_history.paper_id, '') = COALESCE(excluded.paper_id, '') "
                "  THEN student_question_history.practice_count "
                "  ELSE student_question_history.practice_count + 1 "
                "END, "
                "paper_id = excluded.paper_id, "
                "paper_name = excluded.paper_name, "
                "allow_repractice = 0, "
                "practiced_at = excluded.practiced_at, "
                "updated_at = excluded.updated_at",
                (hid, student_id, qid, paper_id or None, paper_name or "", ts, ts),
            )
            written += 1
        conn.execute("UPDATE students SET updated_at = ? WHERE student_id = ?", (ts, student_id))
    return written


def blocked_question_ids(student_id: str) -> set[str]:
    """返回该学生当前应避开不重复抽取的 question_id 集合（已开启二刷放行的除外）。"""
    if not student_id:
        return set()
    rows = query_all(
        "SELECT question_id FROM student_question_history "
        "WHERE student_id = ? AND allow_repractice = 0",
        (student_id,),
    )
    return {str(r["question_id"]) for r in rows}


def history_map_for_student(student_id: str) -> dict[str, dict]:
    if not student_id:
        return {}
    rows = rows_to_dicts(
        query_all(
            "SELECT * FROM student_question_history WHERE student_id = ?",
            (student_id,),
        )
    )
    return {str(r["question_id"]): r for r in rows}


def list_student_history(student_id: str, limit: int = 300) -> list[dict]:
    if not student_id:
        return []
    return rows_to_dicts(
        query_all(
            "SELECT h.*, q.source_question_no, q.question_type, q.difficulty, q.difficulty_set, "
            "q.question_text, src.name AS source_name, sub.name AS subject_name, qt.name AS type_name "
            "FROM student_question_history h "
            "JOIN questions q ON q.question_id = h.question_id "
            "LEFT JOIN sources src ON src.source_id = q.source_id "
            "LEFT JOIN subjects sub ON sub.subject_id = q.subject_id "
            "LEFT JOIN question_types qt ON qt.type_code = q.question_type "
            "WHERE h.student_id = ? AND q.deleted_at IS NULL AND q.purged_at IS NULL "
            "ORDER BY h.practiced_at DESC, h.history_id DESC LIMIT ?",
            (student_id, limit),
        )
    )


def set_allow_repractice(history_id: str, allow: bool) -> None:
    with transaction() as conn:
        conn.execute(
            "UPDATE student_question_history SET allow_repractice = ?, updated_at = ? "
            "WHERE history_id = ?",
            (1 if allow else 0, now_text(), history_id),
        )


def delete_history_entry(history_id: str) -> None:
    with transaction() as conn:
        conn.execute("DELETE FROM student_question_history WHERE history_id = ?", (history_id,))


# ------------------------------------------------------------------ 学生历次 Gemini 诊断结论与建议档案
def _hydrate_note(d: dict | None) -> dict | None:
    if not d:
        return None
    raw_wp = d.get("weak_points_json")
    wp_list: list[str] = []
    if raw_wp:
        try:
            parsed = json.loads(raw_wp)
            if isinstance(parsed, list):
                wp_list = [str(x).strip() for x in parsed if str(x).strip()]
        except (TypeError, ValueError):
            wp_list = []
    d["weak_points"] = wp_list

    raw_src = d.get("source_note_ids_json")
    src_list: list[str] = []
    if raw_src:
        try:
            parsed_src = json.loads(raw_src)
            if isinstance(parsed_src, list):
                src_list = [str(x).strip() for x in dict.fromkeys(parsed_src) if str(x).strip()]
        except (TypeError, ValueError):
            src_list = []
    d["source_note_ids"] = src_list
    d["note_kind"] = "continuous" if d.get("note_kind") == "continuous" else "single"
    return d


def create_diagnosis_note(
    student_id: str,
    *,
    title: str,
    conclusion_text: str,
    subject_id: str = "unset",
    note_kind: str = "single",
    source_note_ids: list[str] | None = None,
    weak_points: list[str] | None = None,
    recorded_date: str = "",
    paper_id: str = "",
) -> str:
    clean_wp = [str(w).strip() for w in dict.fromkeys(weak_points or []) if str(w).strip()]
    wp_json = json.dumps(clean_wp, ensure_ascii=False)
    clean_src = [str(x).strip() for x in dict.fromkeys(source_note_ids or []) if str(x).strip()]
    src_json = json.dumps(clean_src, ensure_ascii=False)
    kind = "continuous" if note_kind == "continuous" else "single"
    rec_date = (recorded_date or "").strip() or today_text()
    subj = (subject_id or "").strip() or "unset"
    pid = (paper_id or "").strip() or None

    with transaction() as conn:
        nid = next_id(conn, SEQ_STU_NOTE)
        ts = now_text()
        conn.execute(
            "INSERT INTO student_diagnosis_notes("
            "note_id, student_id, subject_id, note_kind, source_note_ids_json, "
            "title, weak_points_json, conclusion_text, paper_id, recorded_date, created_at, updated_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                nid,
                student_id,
                subj,
                kind,
                src_json,
                (title or "").strip(),
                wp_json,
                (conclusion_text or "").strip(),
                pid,
                rec_date,
                ts,
                ts,
            ),
        )
        conn.execute("UPDATE students SET updated_at = ? WHERE student_id = ?", (ts, student_id))
    return nid


def get_diagnosis_note(note_id: str) -> dict | None:
    if not note_id:
        return None
    row = query_one(
        "SELECT n.*, s.name AS student_name, s.grade_note AS student_grade_note, "
        "sub.name AS subject_name, p.name AS paper_name "
        "FROM student_diagnosis_notes n "
        "JOIN students s ON s.student_id = n.student_id "
        "LEFT JOIN subjects sub ON sub.subject_id = n.subject_id "
        "LEFT JOIN practice_papers p ON p.paper_id = n.paper_id "
        "WHERE n.note_id = ?",
        (note_id,),
    )
    return _hydrate_note(row_to_dict(row))


def list_diagnosis_notes(
    student_id: str,
    *,
    subject_id: str = "",
    note_kind: str = "",
    limit: int = 100,
) -> list[dict]:
    if not student_id:
        return []
    params: list[Any] = [student_id]
    clauses: list[str] = []
    if subject_id == "unset":
        clauses.append("COALESCE(NULLIF(n.subject_id, ''), 'unset') = 'unset'")
    elif subject_id:
        clauses.append("n.subject_id = ?")
        params.append(subject_id)
    if note_kind in ("single", "continuous"):
        clauses.append("COALESCE(NULLIF(n.note_kind, ''), 'single') = ?")
        params.append(note_kind)
    extra_sql = ("AND " + " AND ".join(clauses) + " ") if clauses else ""
    params.append(limit)
    rows = rows_to_dicts(
        query_all(
            "SELECT n.*, s.name AS student_name, s.grade_note AS student_grade_note, "
            "sub.name AS subject_name, p.name AS paper_name "
            "FROM student_diagnosis_notes n "
            "JOIN students s ON s.student_id = n.student_id "
            "LEFT JOIN subjects sub ON sub.subject_id = n.subject_id "
            "LEFT JOIN practice_papers p ON p.paper_id = n.paper_id "
            f"WHERE n.student_id = ? {extra_sql}"
            "ORDER BY n.recorded_date DESC, n.created_at DESC, n.note_id DESC LIMIT ?",
            tuple(params),
        )
    )
    return [_hydrate_note(r) for r in rows if r]


def count_diagnosis_notes_by_kind(student_id: str, *, subject_id: str = "") -> dict[str, int]:
    out = {"single": 0, "continuous": 0}
    if not student_id:
        return out
    params: list[Any] = [student_id]
    subj_sql = ""
    if subject_id == "unset":
        subj_sql = "AND COALESCE(NULLIF(subject_id, ''), 'unset') = 'unset' "
    elif subject_id:
        subj_sql = "AND subject_id = ? "
        params.append(subject_id)
    rows = query_all(
        "SELECT COALESCE(NULLIF(note_kind, ''), 'single') AS kind, COUNT(*) AS cnt "
        f"FROM student_diagnosis_notes WHERE student_id = ? {subj_sql}"
        "GROUP BY COALESCE(NULLIF(note_kind, ''), 'single')",
        tuple(params),
    )
    for r in rows:
        k = "continuous" if r["kind"] == "continuous" else "single"
        out[k] = int(r["cnt"] or 0)
    return out


def count_diagnosis_notes_by_subject(student_id: str) -> dict[str, int]:
    if not student_id:
        return {}
    rows = query_all(
        "SELECT COALESCE(NULLIF(subject_id, ''), 'unset') AS sid, COUNT(*) AS cnt "
        "FROM student_diagnosis_notes "
        "WHERE student_id = ? "
        "GROUP BY COALESCE(NULLIF(subject_id, ''), 'unset')",
        (student_id,),
    )
    return {str(r["sid"]): int(r["cnt"] or 0) for r in rows}


def subject_note_counts_map() -> dict[str, dict[str, int]]:
    rows = query_all(
        "SELECT student_id, COALESCE(NULLIF(subject_id, ''), 'unset') AS sid, COUNT(*) AS cnt "
        "FROM student_diagnosis_notes "
        "GROUP BY student_id, COALESCE(NULLIF(subject_id, ''), 'unset')"
    )
    out: dict[str, dict[str, int]] = {}
    for r in rows:
        out.setdefault(str(r["student_id"]), {})[str(r["sid"])] = int(r["cnt"] or 0)
    return out


def get_diagnosis_notes_by_ids(note_ids: list[str]) -> list[dict]:
    clean_ids = [str(x).strip() for x in dict.fromkeys(note_ids or []) if str(x).strip()]
    if not clean_ids:
        return []
    marks = ", ".join("?" * len(clean_ids))
    rows = rows_to_dicts(
        query_all(
            "SELECT n.*, s.name AS student_name, s.grade_note AS student_grade_note, "
            "sub.name AS subject_name, p.name AS paper_name "
            "FROM student_diagnosis_notes n "
            "JOIN students s ON s.student_id = n.student_id "
            "LEFT JOIN subjects sub ON sub.subject_id = n.subject_id "
            "LEFT JOIN practice_papers p ON p.paper_id = n.paper_id "
            f"WHERE n.note_id IN ({marks}) "
            "ORDER BY n.recorded_date ASC, n.created_at ASC, n.note_id ASC",
            tuple(clean_ids),
        )
    )
    return [_hydrate_note(r) for r in rows if r]


def find_duplicate_diagnosis_note(
    student_id: str,
    conclusion_text: str,
    *,
    note_kind: str = "",
) -> dict | None:
    clean_txt = (conclusion_text or "").strip()
    if not student_id or not clean_txt:
        return None
    params: list[Any] = [student_id, clean_txt]
    kind_sql = ""
    if note_kind in ("single", "continuous"):
        kind_sql = "AND COALESCE(NULLIF(note_kind, ''), 'single') = ? "
        params.append(note_kind)
    row = query_one(
        "SELECT * FROM student_diagnosis_notes "
        f"WHERE student_id = ? AND conclusion_text = ? {kind_sql}"
        "ORDER BY created_at DESC, note_id DESC LIMIT 1",
        tuple(params),
    )
    return _hydrate_note(row_to_dict(row))


def update_diagnosis_note(note_id: str, **fields: Any) -> None:
    payload: dict[str, Any] = {}
    if "weak_points" in fields and fields["weak_points"] is not None:
        clean_wp = [str(w).strip() for w in dict.fromkeys(fields["weak_points"]) if str(w).strip()]
        payload["weak_points_json"] = json.dumps(clean_wp, ensure_ascii=False)
    if "source_note_ids" in fields and fields["source_note_ids"] is not None:
        clean_src = [str(x).strip() for x in dict.fromkeys(fields["source_note_ids"]) if str(x).strip()]
        payload["source_note_ids_json"] = json.dumps(clean_src, ensure_ascii=False)
    for k, v in fields.items():
        if k in NOTE_FIELDS:
            if k == "paper_id":
                payload[k] = (str(v).strip() or None) if v is not None else None
            elif k == "note_kind":
                payload[k] = "continuous" if v == "continuous" else "single"
            elif isinstance(v, str):
                payload[k] = v.strip()
            else:
                payload[k] = v
    if not payload:
        return
    payload["updated_at"] = now_text()
    assignments = ", ".join(f"{k} = ?" for k in payload)
    with transaction() as conn:
        conn.execute(
            f"UPDATE student_diagnosis_notes SET {assignments} WHERE note_id = ?",
            (*payload.values(), note_id),
        )


def delete_diagnosis_note(note_id: str) -> None:
    with transaction() as conn:
        conn.execute("DELETE FROM student_diagnosis_notes WHERE note_id = ?", (note_id,))
