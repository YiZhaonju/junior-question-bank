"""数据库迁移与初始数据测试（V2 结构 v9）。"""
from __future__ import annotations

from pathlib import Path

EXPECTED_TABLES = {
    "subjects", "grades", "question_types", "chapters", "knowledge_points",
    "sources", "source_pages", "questions", "question_assets",
    "question_knowledge_points", "tags", "question_tags",
    "question_answers", "answer_versions",
    "answer_assets", "question_solutions", "solution_steps",
    "practice_papers", "practice_paper_items", "import_tasks",
    "students", "student_question_history", "student_diagnosis_notes",
    "system_settings", "backup_records", "audit_logs", "sequences",
    "editor_drafts", "schema_migrations",
}


def test_tables_created(db):
    rows = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    names = {r["name"] for r in rows}
    missing = EXPECTED_TABLES - names
    assert not missing, f"缺少数据表：{missing}"


def test_schema_version(db):
    from app.database import current_version

    migrations = sorted(
        (Path(__file__).resolve().parents[1] / "app" / "database" / "migrations").glob("*.sql")
    )
    assert current_version() == len(migrations) >= 9


def test_v2_streamline_columns_present(db):
    q_cols = {r["name"] for r in db.execute("PRAGMA table_info(questions)").fetchall()}
    assert {"source_question_no", "difficulty_set", "purged_at"} <= q_cols

    s_cols = {r["name"] for r in db.execute("PRAGMA table_info(sources)").fetchall()}
    assert {"import_mode", "answer_source_id"} <= s_cols

    p_cols = {r["name"] for r in db.execute("PRAGMA table_info(practice_papers)").fetchall()}
    assert {"header_text", "footer_text", "paper_mode"} <= p_cols

    sdn_cols = {r["name"] for r in db.execute("PRAGMA table_info(student_diagnosis_notes)").fetchall()}
    assert {"note_kind", "source_note_ids_json"} <= sdn_cols

    stu_cols = {r["name"] for r in db.execute("PRAGMA table_info(students)").fetchall()}
    assert "ability_level" in stu_cols


def test_answer_assets_have_geometry_columns(db):
    rows = db.execute("PRAGMA table_info(answer_assets)").fetchall()
    columns = {r["name"] for r in rows}
    assert {"x0", "y0", "x1", "y1", "page_width_pt", "page_height_pt",
            "rotation", "render_dpi"} <= columns


def test_seed_dicts_include_unset_and_common_subjects(db):
    from app.repositories import system_repo

    subjects = system_repo.list_subjects()
    sub_ids = {s["subject_id"] for s in subjects}
    assert {"unset", "math", "physics"} <= sub_ids

    types = system_repo.list_question_types()
    codes = {t["type_code"] for t in types}
    assert {"unset", "choice", "fill", "judge", "answer", "comprehensive", "other"} <= codes


def test_init_idempotent(db):
    from app.database import init_database
    from app.repositories import system_repo

    before = system_repo.dict_counts()
    init_database(force=True)
    after = system_repo.dict_counts()
    assert before == after


def test_integrity(db):
    from app.database import foreign_key_check, integrity_check

    ok, msg = integrity_check()
    assert ok, msg
    assert foreign_key_check() == []


def test_migration_splitter():
    from app.database.migrate import split_statements

    sql = """
    -- 注释里包含分号 ; 不应被拆分
    CREATE TABLE a (id TEXT, note TEXT DEFAULT 'x;y');
    CREATE TABLE b (id TEXT);
    """
    stmts = split_statements(sql)
    assert len(stmts) == 2
    assert "x;y" in stmts[0]
