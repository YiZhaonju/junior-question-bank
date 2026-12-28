"""题目录入与框选区域的输入校验（Pydantic）。

V2 规则：导入入库时无需填写学科、题型、难度（默认均为 unset / 未设置），
坐标校验保持严格（PDF point 坐标系，宽高至少 4pt）。
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.config.defaults import UNSET_CODE

FIELD_LABELS = {
    "subject_id": "学科",
    "question_type": "题型",
    "question_text": "题目文字",
    "difficulty": "难度",
    "difficulty_set": "难度设置标记",
    "source_question_no": "原卷题号",
    "notes": "备注",
    "page_id": "页面",
    "x0": "左边界",
    "y0": "上边界",
    "x1": "右边界",
    "y1": "下边界",
}


class QuestionDraft(BaseModel):
    """新建 / 编辑题目时的表单校验。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    subject_id: str = UNSET_CODE
    grade_id: str | None = None
    semester: str = ""
    question_type: str = UNSET_CODE
    question_text: str = ""
    primary_knowledge_point_id: str | None = None
    difficulty: int | None = None
    difficulty_set: int | None = None
    source_question_no: int | None = None
    notes: str = ""

    @field_validator("subject_id", "question_type", mode="before")
    @classmethod
    def _default_unset(cls, value) -> str:
        text = str(value or "").strip()
        return text or UNSET_CODE

    @field_validator("grade_id", "primary_knowledge_point_id", mode="before")
    @classmethod
    def _blank_to_none(cls, value):
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @model_validator(mode="after")
    def _normalize_difficulty(self):
        raw_diff = self.difficulty
        raw_set = self.difficulty_set
        if raw_diff is None or int(raw_diff) == 0:
            object.__setattr__(self, "difficulty", 3)
            object.__setattr__(self, "difficulty_set", 0 if raw_set is None else int(bool(raw_set)))
        else:
            d = int(raw_diff)
            if d < 1 or d > 5:
                raise ValueError("难度必须在 1 到 5 之间（或留空未设置）")
            object.__setattr__(self, "difficulty", d)
            object.__setattr__(self, "difficulty_set", 1 if raw_set is None else int(bool(raw_set)))
        if self.source_question_no is not None and int(self.source_question_no) <= 0:
            object.__setattr__(self, "source_question_no", None)
        return self

    @field_validator("question_text")
    @classmethod
    def _text_length(cls, value: str) -> str:
        text = str(value or "")
        if len(text) > 20_000:
            raise ValueError("题目文字过长（超过 2 万字）")
        return text

    @field_validator("notes")
    @classmethod
    def _notes_length(cls, value: str) -> str:
        text = str(value or "")
        if len(text) > 2_000:
            raise ValueError("备注过长（超过 2 千字）")
        return text


class RegionDraft(BaseModel):
    """一个框选区域：页面 + point 坐标。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    page_id: str
    x0: float
    y0: float
    x1: float
    y1: float

    @field_validator("page_id")
    @classmethod
    def _page_required(cls, value: str) -> str:
        if not str(value).strip():
            raise ValueError("缺少来源页面")
        return str(value).strip()

    @model_validator(mode="after")
    def _rect_valid(self):
        x0, y0, x1, y1 = self.x0, self.y0, self.x1, self.y1
        if x1 < x0:
            x0, x1 = x1, x0
        if y1 < y0:
            y0, y1 = y1, y0
        if x1 - x0 < 4 or y1 - y0 < 4:
            raise ValueError("选区太小（宽高需大于 4pt），请重新框选")
        object.__setattr__(self, "x0", round(x0, 3))
        object.__setattr__(self, "y0", round(y0, 3))
        object.__setattr__(self, "x1", round(x1, 3))
        object.__setattr__(self, "y1", round(y1, 3))
        return self

    @property
    def rect(self) -> tuple[float, float, float, float]:
        return (self.x0, self.y0, self.x1, self.y1)


class AssetOrderDraft(BaseModel):
    """调整多区域顺序（跨页题拼接顺序）。"""

    asset_ids: list[str]

    @field_validator("asset_ids")
    @classmethod
    def _no_duplicates(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("区域顺序中存在重复项")
        return value


def label_for(field: str) -> str:
    name = str(field).split(".")[-1]
    return FIELD_LABELS.get(name, name)


def readable_error(exc: Exception) -> str:
    errors = getattr(exc, "errors", None)
    if not callable(errors):
        return str(exc)
    parts: list[str] = []
    for err in exc.errors():
        loc = [str(x) for x in err.get("loc", ()) if str(x) not in ("__root__",)]
        msg = str(err.get("msg", "")).replace("Value error, ", "")
        if loc:
            parts.append(f"{label_for(loc[-1])}：{msg}")
        else:
            parts.append(msg)
    return "；".join(parts) or "输入内容不合法"
