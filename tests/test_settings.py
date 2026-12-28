"""配置校验与读写测试。"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.models.settings import (
    AppSettings,
    BackupSettings,
    ImportSettings,
    PdfSettings,
    validation_error_text,
)


def test_backup_defaults():
    s = BackupSettings()
    assert s.keep_daily == 7
    assert s.keep_weekly == 4


def test_backup_rejects_bad_range():
    with pytest.raises(ValidationError):
        BackupSettings(keep_daily=0)
    with pytest.raises(ValidationError):
        BackupSettings(hour=24)


def test_import_thumb_not_above_render():
    with pytest.raises(ValidationError):
        ImportSettings(render_dpi=100, thumb_dpi=150)
    ok = ImportSettings(render_dpi=150, thumb_dpi=60)
    assert ok.thumb_dpi == 60


def test_pdf_page_size():
    with pytest.raises(ValidationError):
        PdfSettings(page_size="B5")
    assert PdfSettings(page_size="A4").page_size == "A4"


def test_app_log_level():
    with pytest.raises(ValidationError):
        AppSettings(log_level="VERBOSE")
    assert AppSettings(log_level="debug").log_level == "DEBUG"


def test_error_text_is_readable():
    try:
        BackupSettings(hour=99)
    except ValidationError as exc:
        text = validation_error_text(exc)
        assert "hour" in text


def test_settings_merge_and_save(tmp_path, monkeypatch):
    """保存后能读回，且缺失字段用默认值补齐。"""
    import app.config.settings as settings_mod

    target = tmp_path / "config.json"
    monkeypatch.setattr(settings_mod, "CONFIG_PATH", target)
    monkeypatch.setattr(settings_mod, "CONFIG_EXAMPLE_PATH", tmp_path / "example.json")
    settings_mod._cache = None
    settings_mod._cache_mtime = -1.0

    cfg = settings_mod.get_settings(force=True)
    cfg["backup"]["keep_daily"] = 3
    settings_mod.save_settings(cfg)

    reloaded = settings_mod.get_settings(force=True)
    assert reloaded["backup"]["keep_daily"] == 3
    # 未写入的键仍有默认值
    assert reloaded["import"]["render_dpi"] == 150
    assert target.exists()
