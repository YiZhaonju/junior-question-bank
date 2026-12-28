"""统一路径管理。

业务代码禁止硬编码路径。数据库只存「相对 data/ 的 POSIX 路径」，
换电脑、移动项目目录后无需改数据库。
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

# question_bank/app/config/paths.py -> parents[0]=config, [1]=app, [2]=question_bank
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _resolve_data_root() -> Path:
    env = os.environ.get("QB_DATA_DIR", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    try:
        from app.config.settings import get_settings

        configured = str(get_settings().get("app", {}).get("data_dir", "") or "").strip()
        if configured:
            return Path(configured).expanduser().resolve()
    except Exception:
        pass
    return PROJECT_ROOT / "data"


DATA_DIR = _resolve_data_root()

DB_DIR = DATA_DIR / "database"
DB_PATH = DB_DIR / "questionbank.db"

SOURCES_DIR = DATA_DIR / "sources"
SOURCES_PDF = SOURCES_DIR / "pdf"
SOURCES_IMAGES = SOURCES_DIR / "images"
SOURCES_TEXT = SOURCES_DIR / "text"
PAGES_DIR = DATA_DIR / "pages"
QUESTION_ASSETS = DATA_DIR / "questions" / "assets"
ANSWER_ASSETS = DATA_DIR / "answers" / "assets"
PAPERS_DIR = DATA_DIR / "papers"
AI_BATCHES_DIR = DATA_DIR / "ai_batches"
BACKUP_DIR = DATA_DIR / "backups"
TEMP_DIR = DATA_DIR / "temp"

LOG_DIR = PROJECT_ROOT / "logs"

ALL_DIRS = [
    DB_DIR,
    SOURCES_PDF,
    SOURCES_IMAGES,
    SOURCES_TEXT,
    PAGES_DIR,
    QUESTION_ASSETS,
    ANSWER_ASSETS,
    PAPERS_DIR,
    AI_BATCHES_DIR,
    BACKUP_DIR,
    TEMP_DIR,
    LOG_DIR,
]


def ensure_dirs() -> None:
    for d in ALL_DIRS:
        d.mkdir(parents=True, exist_ok=True)


def to_rel(path: str | Path | None) -> str | None:
    if not path:
        return None
    p = Path(path)
    try:
        return p.resolve().relative_to(DATA_DIR).as_posix()
    except ValueError:
        return p.as_posix()


def from_rel(rel: str | Path | None) -> Path | None:
    if not rel:
        return None
    p = Path(str(rel))
    if p.is_absolute():
        return p
    return (DATA_DIR / p).resolve()


def exists(rel: str | None) -> bool:
    p = from_rel(rel)
    return bool(p and p.exists())


def unique_path(base_dir: Path, prefix: str, suffix: str) -> Path:
    """唯一文件名，避免中文名、重名、覆盖。"""
    import uuid

    base_dir.mkdir(parents=True, exist_ok=True)
    safe = "".join(c for c in prefix if c.isalnum() or c in "-_") or "f"
    return base_dir / f"{safe}_{uuid.uuid4().hex[:12]}{suffix}"


def source_page_dir(source_id: str) -> Path:
    d = PAGES_DIR / source_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def backup_dir() -> Path:
    """备份目录可指向 U 盘或移动硬盘。"""
    try:
        from app.config.settings import get_settings

        configured = str(get_settings().get("backup", {}).get("dir", "") or "").strip()
        if configured:
            p = Path(configured).expanduser()
            p.mkdir(parents=True, exist_ok=True)
            return p
    except Exception:
        pass
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    return BACKUP_DIR


def disk_usage() -> dict:
    def dir_size(d: Path) -> int:
        if not d.exists():
            return 0
        return sum(f.stat().st_size for f in d.rglob("*") if f.is_file())

    result = {
        "db": DB_PATH.stat().st_size if DB_PATH.exists() else 0,
        "sources": dir_size(SOURCES_DIR),
        "pages": dir_size(PAGES_DIR),
        "questions": dir_size(QUESTION_ASSETS),
        "answers": dir_size(ANSWER_ASSETS),
        "papers": dir_size(PAPERS_DIR),
        "free_disk": 0,
    }
    result["total"] = sum(v for k, v in result.items() if k != "free_disk")
    try:
        result["free_disk"] = shutil.disk_usage(DATA_DIR if DATA_DIR.exists() else PROJECT_ROOT).free
    except OSError:
        pass
    return result
