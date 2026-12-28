"""配置类输入校验（Pydantic）。

界面提交的配置先校验再落盘，避免把非法值写进 config.json。
题目 / 答案 / 试卷的校验模型随对应版本加入。
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config.defaults import DEFAULT_TYPE_ANSWER_SPACE_MM


class BackupSettings(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    enabled: bool = True
    dir: str = ""
    keep_daily: int = Field(default=7, ge=1, le=90)
    keep_weekly: int = Field(default=4, ge=0, le=52)
    hour: int = Field(default=2, ge=0, le=23)


class ImportSettings(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    render_dpi: int = Field(default=150, ge=72, le=400)
    thumb_dpi: int = Field(default=60, ge=24, le=150)
    crop_dpi: int = Field(default=300, ge=150, le=600)
    max_pdf_mb: int = Field(default=300, ge=1, le=2000)
    max_image_mb: int = Field(default=40, ge=1, le=200)

    @field_validator("thumb_dpi")
    @classmethod
    def _thumb_below_render(cls, value: int, info) -> int:
        render = (info.data or {}).get("render_dpi")
        if render and value > render:
            raise ValueError("缩略图 dpi 不能高于预览 dpi")
        return value


class PdfSettings(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    font_path: str = ""
    page_size: str = "A4"
    margin_mm: int = Field(default=18, ge=5, le=50)
    answer_space_mm: int = Field(default=30, ge=0, le=200)
    enable_answer_space: bool = True
    type_answer_space_mm: dict[str, int] = Field(
        default_factory=lambda: dict(DEFAULT_TYPE_ANSWER_SPACE_MM)
    )
    title_size: int = Field(default=16, ge=8, le=32)
    body_size: int = Field(default=11, ge=6, le=24)

    @field_validator("page_size")
    @classmethod
    def _page_size_valid(cls, value: str) -> str:
        if value not in ("A4", "A4_landscape"):
            raise ValueError("纸张只支持 A4 纵向或横向")
        return value

    @field_validator("type_answer_space_mm")
    @classmethod
    def _type_space_valid(cls, value: dict[str, int]) -> dict[str, int]:
        out = dict(DEFAULT_TYPE_ANSWER_SPACE_MM)
        for k, v in (value or {}).items():
            iv = int(v)
            if iv < 0 or iv > 180:
                raise ValueError(f"题型 {k} 的作答留空须在 0~180 mm 之间")
            out[str(k)] = iv
        return out


class AppSettings(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    data_dir: str = ""
    log_level: str = "INFO"
    page_size: int = Field(default=20, ge=5, le=200)

    @field_validator("log_level")
    @classmethod
    def _level_valid(cls, value: str) -> str:
        level = value.upper()
        if level not in ("DEBUG", "INFO", "WARNING", "ERROR"):
            raise ValueError("日志级别只能是 DEBUG / INFO / WARNING / ERROR")
        return level


def validation_error_text(exc: Exception) -> str:
    """把 Pydantic 校验错误转成中文可读提示。"""
    errors = getattr(exc, "errors", None)
    if callable(errors):
        messages = []
        for err in exc.errors():
            loc = ".".join(str(x) for x in err.get("loc", ()))
            msg = str(err.get("msg", "")).replace("Value error, ", "")
            messages.append(f"{loc}: {msg}" if loc else msg)
        return "；".join(messages)
    return str(exc)
