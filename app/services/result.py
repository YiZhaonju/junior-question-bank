"""业务层统一返回结构。"""
from __future__ import annotations


class ServiceResult(dict):
    """{ok: bool, message: str, data: Any}

    用 dict 子类，既能在界面直接解构，也支持属性访问。
    """

    def __init__(self, ok: bool, message: str = "", data=None):
        super().__init__(ok=ok, message=message, data=data)

    @property
    def ok(self) -> bool:
        return bool(self.get("ok"))

    @property
    def message(self) -> str:
        return str(self.get("message") or "")

    @property
    def data(self):
        return self.get("data")


def ok(message: str = "", data=None) -> ServiceResult:
    return ServiceResult(True, message, data)


def fail(message: str, data=None) -> ServiceResult:
    return ServiceResult(False, message, data)
