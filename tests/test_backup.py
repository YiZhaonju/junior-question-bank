"""备份与恢复测试（整库热备、业务文件打包、恢复回滚与数据完整性）。"""
from __future__ import annotations

from pathlib import Path


def _count(table: str) -> int:
    from app.database.connection import query_value

    return int(query_value(f"SELECT COUNT(*) FROM {table}", default=0) or 0)


def test_backup_creates_zip(db, data_dir):
    from app.services import backup_service

    result = backup_service.create_backup("manual")
    assert result["ok"], result["message"]

    path = Path(result["data"]["path"])
    assert path.exists()
    assert path.suffix == ".zip"

    info = backup_service.verify_backup(path)
    assert info["ok"], info["message"]
    assert info["has_db"]


def test_backup_contains_files(db, data_dir):
    import zipfile

    from app.config.paths import QUESTION_ASSETS, to_rel
    from app.services import backup_service

    QUESTION_ASSETS.mkdir(parents=True, exist_ok=True)
    sample = QUESTION_ASSETS / "test_sample.png"
    sample.write_bytes(b"\x89PNG\r\n\x1a\n test")
    rel = to_rel(sample)
    assert rel and rel.startswith("questions/assets/")

    result = backup_service.create_backup("manual")
    assert result["ok"]

    with zipfile.ZipFile(result["data"]["path"]) as zf:
        names = zf.namelist()
    assert "database/questionbank.db" in names
    assert any(n.endswith("test_sample.png") for n in names), names[:20]
    assert "meta.json" in names
    sample.unlink()


def test_restore_recovers_deleted_data(db, data_dir):
    from app.services import backup_service
    from tests.helpers import seed_question

    seed_question("备份恢复题.pdf", "待恢复题目")
    before = _count("questions")
    assert before > 0

    backup = backup_service.create_backup("manual")
    assert backup["ok"]
    zip_path = backup["data"]["path"]

    db.execute("DELETE FROM practice_paper_items")
    db.execute("DELETE FROM questions")
    assert _count("questions") == 0

    restored = backup_service.restore_backup(zip_path)
    assert restored["ok"], restored["message"]

    from app.database.connection import get_connection

    after = int(get_connection().execute("SELECT COUNT(*) FROM questions").fetchone()[0])
    assert after == before


def test_restore_rejects_bad_zip(db, data_dir):
    from app.services import backup_service

    bad = Path(data_dir) / "temp" / "broken.zip"
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_bytes(b"not a zip file")

    result = backup_service.restore_backup(bad)
    assert not result["ok"]
    assert "损坏" in result["message"] or "无法恢复" in result["message"]


def test_restore_creates_pre_restore_backup(db, data_dir):
    from app.services import backup_service

    backup = backup_service.create_backup("manual")
    backup_service.restore_backup(backup["data"]["path"])

    kinds = {r["kind"] for r in backup_service.list_backups(20)}
    assert "pre_restore" in kinds


def test_environment_check(db, data_dir):
    from app.services import backup_service

    info = backup_service.check_environment()
    assert info["db_ok"], info["db_message"]
    assert info["foreign_keys"] == []


def test_restore_recovers_papers_and_tags(db, data_dir):
    from app.database.connection import query_value
    from app.services import backup_service, paper_service, tag_service
    from tests.helpers import seed_question

    question_id, _ = seed_question("备份回归.pdf", "备份测试题干")
    tag_res = tag_service.create_tag("备份回归标签", "blue")
    assert tag_res.ok
    assert tag_service.set_question_tags(question_id, [tag_res.data["tag_id"]]).ok

    paper = paper_service.create("备份回归卷")
    assert paper.ok
    paper_id = paper.data["paper_id"]
    assert paper_service.add_questions(paper_id, [question_id]).ok

    counts_before = {
        t: int(query_value(f"SELECT COUNT(*) FROM {t}", default=0) or 0)
        for t in ("tags", "question_tags", "practice_papers", "practice_paper_items")
    }

    backup = backup_service.create_backup("manual")
    assert backup.ok

    db.execute("DELETE FROM practice_paper_items")
    db.execute("DELETE FROM practice_papers")
    db.execute("DELETE FROM question_tags")
    db.execute("DELETE FROM tags")

    restored = backup_service.restore_backup(backup.data["path"])
    assert restored.ok, restored.message

    for table, expected in counts_before.items():
        actual = int(query_value(f"SELECT COUNT(*) FROM {table}", default=0) or 0)
        assert actual == expected

    items = paper_service.detail(paper_id)["items"]
    assert items and items[0]["question"]["question_text"] == "备份测试题干"


def test_restore_keeps_schema_version(db, data_dir):
    from app.database import migrate
    from app.services import backup_service

    before = migrate.current_version()
    backup = backup_service.create_backup("manual")
    assert backup.ok
    backup_service.restore_backup(backup.data["path"])
    assert migrate.current_version() == before
