"""本地配置读写。

配置文件：<项目根>/config.json（不提交到版本库）
模板文件：<项目根>/config.example.json

选 JSON 而不是 TOML：Python 标准库能读 TOML 但不能写，
而本系统需要在界面里直接修改并保存配置，JSON 读写都无额外依赖。
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

from app.config.defaults import DEFAULT_CONFIG

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = PROJECT_ROOT / "config.json"
CONFIG_EXAMPLE_PATH = PROJECT_ROOT / "config.example.json"

# 环境变量覆盖（可选，便于不把路径写死在文件里）
_ENV_OVERRIDES = {
    ("app", "data_dir"): "QB_DATA_DIR",
    ("backup", "dir"): "QB_BACKUP_DIR",
    ("pdf", "font_path"): "QB_PDF_FONT",
}

_cache: dict | None = None
_cache_mtime: float = -1.0


def deep_merge(base: dict, override: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _read_file() -> dict:
    if not CONFIG_PATH.exists():
        return {}
    try:
        with CONFIG_PATH.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        # 配置损坏不应导致程序无法启动
        return {}


def _apply_env(cfg: dict) -> dict:
    for path, env_name in _ENV_OVERRIDES.items():
        value = os.environ.get(env_name, "").strip()
        if not value:
            continue
        node = cfg
        for key in path[:-1]:
            node = node.setdefault(key, {})
        node[path[-1]] = value
    return cfg


def get_settings(force: bool = False) -> dict:
    global _cache, _cache_mtime
    try:
        mtime = CONFIG_PATH.stat().st_mtime if CONFIG_PATH.exists() else 0.0
    except OSError:
        mtime = 0.0
    if _cache is not None and not force and mtime == _cache_mtime:
        return _cache
    cfg = _apply_env(deep_merge(DEFAULT_CONFIG, _read_file()))
    _cache = cfg
    _cache_mtime = mtime
    return cfg


def save_settings(cfg: dict) -> None:
    global _cache, _cache_mtime
    merged = deep_merge(DEFAULT_CONFIG, cfg)
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_PATH.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(merged, fh, ensure_ascii=False, indent=2)
    tmp.replace(CONFIG_PATH)
    _cache = merged
    try:
        _cache_mtime = CONFIG_PATH.stat().st_mtime
    except OSError:
        _cache_mtime = 0.0


def set_values(updates: dict[tuple, Any]) -> dict:
    cfg = copy.deepcopy(get_settings(force=True))
    for path, value in updates.items():
        node = cfg
        for key in path[:-1]:
            node = node.setdefault(key, {})
        node[path[-1]] = value
    save_settings(cfg)
    return cfg


def ensure_config_file() -> Path:
    """首次运行生成 config.json 与模板，方便用户直接编辑。"""
    if not CONFIG_PATH.exists():
        save_settings(get_settings(force=True))
    if not CONFIG_EXAMPLE_PATH.exists():
        try:
            with CONFIG_EXAMPLE_PATH.open("w", encoding="utf-8") as fh:
                json.dump(DEFAULT_CONFIG, fh, ensure_ascii=False, indent=2)
        except OSError:
            pass
    return CONFIG_PATH
