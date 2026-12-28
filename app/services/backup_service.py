"""备份与恢复。

为什么不能只拷 .db：题目图片、页面渲染图、原始 PDF、生成的试卷都在 data/ 下，
只备份数据库会得到一个「有记录没图」的空壳库。

安全原则：
1. 恢复前强制先备份当前数据，失败则中止恢复。
2. 解压到临时目录，先校验数据库能否打开、完整性是否通过，再替换。
3. 替换过程中任何异常都回滚到恢复前的数据库。
4. 恢复后执行数据库完整性 + 外键 + 文件存在性检查。
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import zipfile
from pathlib import Path

from app.config.paths import (
    DATA_DIR,
    DB_PATH,
    PROJECT_ROOT,
    TEMP_DIR,
    backup_dir,
    ensure_dirs,
)
from app.config.settings import CONFIG_PATH, get_settings
from app.database.connection import (
    close_all_connections,
    close_connection,
    foreign_key_check,
    integrity_check,
    query_all,
    query_value,
    transaction,
)
from app.repositories import system_repo
from app.services.result import ServiceResult
from app.utils.ids import SEQ_BACKUP, file_stamp, next_id, now_text
from app.utils.logging_setup import get_logger

logger = get_logger("service.backup")

# 需要一起打包的目录（相对 data/）
BACKUP_SUBDIRS = [
    "sources",
    "pages",
    "questions",
    "answers",
    "papers",
    "ai_batches",
]
CONFIG_FILES = ["config.json"]


def _safe_db_copy(target: Path) -> None:
    """SQLite 官方备份接口热备，避免直接拷文件时出现半写状态。"""
    ensure_dirs()
    src = sqlite3.connect(str(DB_PATH), timeout=30)
    dst = sqlite3.connect(str(target))
    try:
        with dst:
            src.backup(dst)
    finally:
        dst.close()
        src.close()


def _add_dir(zf: zipfile.ZipFile, directory: Path, arc_prefix: str) -> int:
    if not directory.exists():
        return 0
    count = 0
    for path in directory.rglob("*"):
        if path.is_file():
            zf.write(path, f"{arc_prefix}/{path.relative_to(directory).as_posix()}")
            count += 1
    return count


def create_backup(kind: str = "manual") -> ServiceResult:
    ensure_dirs()
    if not DB_PATH.exists():
        return ServiceResult(False, "数据库文件不存在，无法备份")

    target_dir = backup_dir()
    zip_path = target_dir / f"questionbank_{kind}_{file_stamp()}.zip"
    temp_db = TEMP_DIR / f"_backup_{file_stamp()}.db"
    file_count = 0

    try:
        TEMP_DIR.mkdir(parents=True, exist_ok=True)
        _safe_db_copy(temp_db)
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            zf.write(temp_db, "database/questionbank.db")
            file_count = 1
            for sub in BACKUP_SUBDIRS:
                file_count += _add_dir(zf, DATA_DIR / sub, sub)
            for name in CONFIG_FILES:
                cfg = PROJECT_ROOT / name
                if cfg.exists():
                    zf.write(cfg, f"config/{name}")
                    file_count += 1
            meta = {
                "created_at": now_text(),
                "kind": kind,
                "schema_version": query_value("SELECT MAX(version) FROM schema_migrations", default=0),
                "files": file_count,
            }
            zf.writestr("meta.json", json.dumps(meta, ensure_ascii=False, indent=2))
        size = zip_path.stat().st_size
    except Exception as exc:
        logger.exception("备份失败")
        _unlink(temp_db)
        _record(kind, str(zip_path), 0, "failed", str(exc))
        system_repo.set_setting("backup.last_status", "failed")
        system_repo.set_setting("backup.last_error", str(exc)[:300])
        return ServiceResult(False, f"备份失败：{exc}")
    finally:
        _unlink(temp_db)

    _record(kind, str(zip_path), size, "success", "")
    system_repo.set_setting("backup.last_status", "success")
    system_repo.set_setting("backup.last_success_at", now_text())
    system_repo.log_action("backup.create", "backup", zip_path.name,
                           {"kind": kind, "size": size, "files": file_count})
    _apply_retention()
    return ServiceResult(
        True,
        f"备份完成：{zip_path.name}（{file_count} 个文件，{size / 1024 / 1024:.1f} MB）",
        {"path": str(zip_path), "size": size, "files": file_count},
    )


def _unlink(path: Path) -> None:
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


def _record(kind: str, path: str, size: int, status: str, error: str) -> None:
    schema_version = query_value("SELECT MAX(version) FROM schema_migrations", default=0)
    with transaction() as conn:
        backup_id = next_id(conn, SEQ_BACKUP)
        conn.execute(
            "INSERT INTO backup_records(backup_id, kind, file_path, size_bytes, status, "
            "error_message, schema_version, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (backup_id, kind, path, size, status, error[:500], schema_version, now_text()),
        )


def list_backups(limit: int = 30) -> list[dict]:
    return [
        {k: r[k] for k in r.keys()}
        for r in query_all(
            "SELECT * FROM backup_records ORDER BY created_at DESC LIMIT ?", (limit,)
        )
    ]


def _apply_retention() -> None:
    cfg = get_settings().get("backup", {})
    keep_daily = int(cfg.get("keep_daily", 7))
    keep_weekly = int(cfg.get("keep_weekly", 4))
    for kind, keep in (("daily", keep_daily), ("weekly", keep_weekly)):
        rows = query_all(
            "SELECT file_path FROM backup_records WHERE kind = ? AND status <> 'failed' "
            "ORDER BY created_at DESC",
            (kind,),
        )
        for row in rows[keep:]:
            path = Path(str(row["file_path"]))
            if path.exists():
                try:
                    path.unlink()
                    logger.info("按保留策略删除旧备份：%s", path.name)
                except OSError:
                    pass


# ------------------------------------------------------------------ 校验
def verify_backup(zip_path: str | Path) -> dict:
    path = Path(zip_path)
    if not path.exists():
        return {"ok": False, "message": "备份文件不存在"}
    try:
        with zipfile.ZipFile(path) as zf:
            bad = zf.testzip()
            names = zf.namelist()
    except zipfile.BadZipFile as exc:
        return {"ok": False, "message": f"备份包损坏：{exc}"}
    if bad:
        return {"ok": False, "message": f"备份包内文件损坏：{bad}"}
    has_db = "database/questionbank.db" in names
    return {
        "ok": has_db,
        "message": "备份包完整" if has_db else "备份包内缺少数据库文件",
        "entries": len(names),
        "has_db": has_db,
        "size": path.stat().st_size,
    }


def check_environment() -> dict:
    """环境自检：数据库完整性、外键、缺失文件、磁盘空间。"""
    ok, msg = integrity_check()
    fk = foreign_key_check()
    return {
        "db_ok": ok,
        "db_message": msg,
        "foreign_keys": fk,
        "missing_files": find_missing_files(),
        "db_size": DB_PATH.stat().st_size if DB_PATH.exists() else 0,
        "backup_dir": str(backup_dir()),
        "free_disk": _free_disk(),
    }


def _free_disk() -> int:
    try:
        return shutil.disk_usage(DATA_DIR if DATA_DIR.exists() else PROJECT_ROOT).free
    except OSError:
        return 0


def find_missing_files(limit: int = 500) -> list[dict]:
    """数据库引用了但磁盘上不存在的文件。"""
    from app.config.paths import from_rel

    rows = query_all(
        "SELECT asset_id AS id, asset_path AS path, 'question_assets' AS src FROM question_assets "
        "UNION ALL SELECT asset_id, asset_path, 'answer_assets' FROM answer_assets "
        "UNION ALL SELECT page_id, render_path, 'source_pages.render' FROM source_pages "
        "WHERE render_path IS NOT NULL AND render_path <> '' "
        "UNION ALL SELECT page_id, thumb_path, 'source_pages.thumb' FROM source_pages "
        "WHERE thumb_path IS NOT NULL AND thumb_path <> '' "
        "UNION ALL SELECT source_id, original_path, 'sources' FROM sources "
        "WHERE original_path IS NOT NULL AND original_path <> '' "
        "UNION ALL SELECT paper_id, student_pdf_path, 'papers.student' FROM practice_papers "
        "WHERE student_pdf_path IS NOT NULL AND student_pdf_path <> '' "
        "UNION ALL SELECT paper_id, answer_pdf_path, 'papers.answer' FROM practice_papers "
        "WHERE answer_pdf_path IS NOT NULL AND answer_pdf_path <> '' "
        "LIMIT ?",
        (limit,),
    )
    missing = []
    for row in rows:
        rel = row["path"]
        if not rel:
            continue
        p = from_rel(rel)
        if p is None or not p.exists():
            missing.append({"id": row["id"], "path": rel, "source": row["src"]})
    return missing


# ------------------------------------------------------------------ 恢复
def restore_backup(zip_path: str | Path) -> ServiceResult:
    """一键恢复。恢复前自动备份当前数据；失败则回滚。"""
    path = Path(zip_path)
    info = verify_backup(path)
    if not info.get("ok"):
        return ServiceResult(False, f"无法恢复：{info['message']}")
    original_name = path.name

    # 先复制到临时目录：恢复前的备份会触发保留策略，可能把正在使用的备份包清掉
    working = TEMP_DIR / f"_restoring_{file_stamp()}.zip"
    try:
        TEMP_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, working)
        path = working
    except OSError as exc:
        return ServiceResult(False, f"无法读取备份包：{exc}")

    # 1. 恢复前先备份当前数据
    pre = create_backup("pre_restore")
    if not pre.get("ok"):
        return ServiceResult(
            False, "恢复已中止：恢复前备份当前数据失败，为避免数据丢失不做任何改动。"
        )
    pre_path = str(pre["data"]["path"])
    pre_size = int(pre["data"]["size"])

    stamp = file_stamp()
    extract_dir = TEMP_DIR / f"restore_{stamp}"
    old_db = TEMP_DIR / f"old_{stamp}.db"

    try:
        extract_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path) as zf:
            zf.extractall(extract_dir)

        new_db = extract_dir / "database" / "questionbank.db"
        if not new_db.exists():
            return ServiceResult(False, "备份包内缺少数据库文件，未做任何改动")

        # 2. 先校验待恢复的数据库
        probe = sqlite3.connect(str(new_db))
        try:
            rows = probe.execute("PRAGMA integrity_check").fetchall()
            messages = [str(r[0]) for r in rows]
        finally:
            probe.close()
        if not (len(messages) == 1 and messages[0].lower() == "ok"):
            return ServiceResult(False, f"备份中的数据库完整性检查未通过：{'; '.join(messages)}")

        # 3. 关闭所有线程的连接（含界面线程），checkpoint 后替换数据库
        #    否则残留连接的 WAL 会在替换后回写，把刚恢复的数据覆盖掉
        closed = close_all_connections()
        logger.info("恢复前关闭 %s 个数据库连接", closed)
        if DB_PATH.exists():
            shutil.copy2(DB_PATH, old_db)
        for suffix in ("-wal", "-shm"):
            side = DB_PATH.with_name(DB_PATH.name + suffix)
            _unlink(side)

        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(new_db, DB_PATH)

        # 4. 覆盖文件目录（保留备份包中不存在的旧文件，不影响正确性）
        for sub in BACKUP_SUBDIRS:
            src_dir = extract_dir / sub
            if not src_dir.exists():
                continue
            dst_dir = DATA_DIR / sub
            for item in src_dir.rglob("*"):
                if not item.is_file():
                    continue
                target = dst_dir / item.relative_to(src_dir)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, target)

        cfg_src = extract_dir / "config" / "config.json"
        if cfg_src.exists():
            shutil.copy2(cfg_src, CONFIG_PATH)

        # 5. 恢复后检查
        close_all_connections()
        ok, msg = integrity_check()
        if not ok:
            raise RuntimeError(f"恢复后完整性检查未通过：{msg}")

        from app.database.migrate import apply_pending

        apply_pending()  # 旧备份可能缺新迁移，这里补齐
        fk = foreign_key_check()
        missing = find_missing_files()
    except Exception as exc:
        logger.exception("恢复失败，开始回滚")
        close_all_connections()
        try:
            if old_db.exists():
                shutil.copy2(old_db, DB_PATH)
            close_connection()
        except Exception:
            logger.exception("回滚也失败了，请手工从备份包恢复")
        return ServiceResult(False, f"恢复失败，已回滚到恢复前状态：{exc}")
    finally:
        shutil.rmtree(extract_dir, ignore_errors=True)
        _unlink(old_db)
        _unlink(working)

    # 恢复前的备份记录原本写在旧库里，随数据库替换一起消失，这里补写回新库
    try:
        _record("pre_restore", pre_path, pre_size, "success", "")
    except Exception:
        logger.warning("补写恢复前备份记录失败（不影响数据恢复结果）", exc_info=True)

    system_repo.log_action(
        "backup.restore", "backup", original_name,
        {"foreign_key_issues": len(fk), "missing_files": len(missing)},
    )
    message = "恢复完成。数据库完整性检查通过。"
    if fk:
        message += f" 但发现 {len(fk)} 处外键异常。"
    if missing:
        message += f" 另有 {len(missing)} 个文件缺失，请到数据自检中查看。"
    return ServiceResult(
        True, message, {"foreign_key_issues": fk[:10], "missing_files": missing[:20]}
    )


# ------------------------------------------------------------------ 清空重置题库
def reset_question_bank(create_pre_backup: bool = True) -> ServiceResult:
    """清空所有业务数据（试卷、题目、答案、草稿、组卷、自定义标签及文件），保留基础字典。

    默认先自动创建一份完整备份，防止误操作无法反悔。
    """
    ensure_dirs()
    backup_path = ""
    if create_pre_backup and DB_PATH.exists():
        pre = create_backup("manual")
        if not pre.get("ok"):
            return ServiceResult(False, f"重置已中止：重置前自动备份失败（{pre.get('message')}）")
        backup_path = str((pre.get("data") or {}).get("path") or "")

    tables_in_delete_order = [
        "student_diagnosis_notes",
        "student_question_history",
        "practice_paper_items",
        "practice_papers",
        "students",
        "question_tags",
        "tags",
        "solution_steps",
        "question_solutions",
        "answer_assets",
        "answer_versions",
        "question_answers",
        "question_knowledge_points",
        "question_assets",
        "questions",
        "editor_drafts",
        "ai_import_batches",
        "review_items",
        "review_batches",
        "review_files",
        "import_tasks",
        "source_pages",
        "sources",
        "knowledge_points",
        "chapters",
    ]
    business_sequences = (
        "source", "page", "question", "asset", "knowledge", "chapter",
        "answer", "answer_version", "answer_asset", "solution", "step",
        "paper", "paper_item", "task", "tag", "review_batch", "ai_batch",
        "student", "student_history", "student_note",
    )

    try:
        with transaction() as conn:
            existing_tables = {
                str(r[0])
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            for table in tables_in_delete_order:
                if table in existing_tables:
                    conn.execute(f"DELETE FROM {table}")
            marks = ", ".join("?" * len(business_sequences))
            conn.execute(
                f"DELETE FROM sequences WHERE name IN ({marks})",
                business_sequences,
            )
            conn.execute(
                "DELETE FROM system_settings WHERE key LIKE 'pair_import.%' "
                "OR key LIKE 'review.%' OR key = 'recycle_last_purge'"
            )

        from app.database.seed import seed_initial_data

        seed_initial_data()

        removed_files = 0
        for sub in BACKUP_SUBDIRS:
            sub_dir = DATA_DIR / sub
            if sub_dir.exists():
                for item in sorted(sub_dir.rglob("*"), reverse=True):
                    try:
                        if item.is_file():
                            item.unlink(missing_ok=True)
                            removed_files += 1
                        elif item.is_dir():
                            item.rmdir()
                    except OSError:
                        pass
        ensure_dirs()
    except Exception as exc:
        logger.exception("清空重置题库失败")
        return ServiceResult(False, f"清空重置失败：{exc}")

    system_repo.log_action(
        "system.reset_bank",
        "system",
        "",
        {"backup_path": backup_path, "removed_files": removed_files},
    )
    msg = f"已清空并重置题库（清理 {removed_files} 个数据文件）"
    if backup_path:
        msg += f"，重置前已自动备份至 {Path(backup_path).name}"
    return ServiceResult(True, msg, {"backup_path": backup_path, "removed_files": removed_files})
