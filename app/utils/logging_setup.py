"""日志初始化。关键操作同时写文件与审计表。"""
from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler

from app.config.paths import LOG_DIR

_CONFIGURED = False
_FMT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"


def setup_logging(level: str = "INFO") -> logging.Logger:
    global _CONFIGURED
    root = logging.getLogger("qb")
    if _CONFIGURED:
        return root

    root.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    root.propagate = False

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    fh = RotatingFileHandler(
        LOG_DIR / "app.log", maxBytes=2 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    fh.setFormatter(logging.Formatter(_FMT))
    root.addHandler(fh)

    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(logging.Formatter(_FMT))
    root.addHandler(sh)

    _CONFIGURED = True
    return root


def get_logger(name: str) -> logging.Logger:
    if not _CONFIGURED:
        setup_logging()
    return logging.getLogger(f"qb.{name}")
