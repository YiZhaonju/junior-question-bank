"""browser_patch 的行为测试。

补丁本身改的是 site-packages 里的文件，测试**绝不能**碰真实安装目录，
全部在 tmp_path 里造一个假的 index.html 来验证。
"""
from __future__ import annotations

from pathlib import Path

import pytest

import browser_patch

FAKE_HTML = """<!DOCTYPE html>
<html>
  <head>
    <meta charset="UTF-8" />
    <script type="module" src="./static/js/index.js"></script>
  </head>
  <body><div id="root"></div></body>
</html>
"""


def _make(tmp_path: Path) -> Path:
    path = tmp_path / "index.html"
    path.write_text(FAKE_HTML, encoding="utf-8")
    return path


def test_apply_inserts_polyfill(tmp_path: Path) -> None:
    path = _make(tmp_path)
    assert browser_patch.apply_patch(path) is True
    text = path.read_text(encoding="utf-8")
    assert browser_patch.MARK_START in text
    assert browser_patch.MARK_END in text
    assert "toSorted" in text


def test_polyfill_runs_before_bundle(tmp_path: Path) -> None:
    """必须插在 module 脚本之前，否则 bundle 先跑，补丁来不及生效。"""
    path = _make(tmp_path)
    browser_patch.apply_patch(path)
    text = path.read_text(encoding="utf-8")
    assert text.index(browser_patch.MARK_START) < text.index('<script type="module"')


def test_polyfill_guards_native_implementation(tmp_path: Path) -> None:
    """必须带原生检测，否则会覆盖浏览器自带的正确实现。"""
    path = _make(tmp_path)
    browser_patch.apply_patch(path)
    text = path.read_text(encoding="utf-8")
    assert 'typeof A.toSorted !== "function"' in text
    assert 'typeof URL.canParse !== "function"' in text


def test_polyfill_covers_both_missing_apis(tmp_path: Path) -> None:
    """Chrome 109 缺两个方法：toSorted(110+) 与 URL.canParse(120+)。

    少补一个，远程电脑就会在另一处报 xxx is not a function。
    """
    path = _make(tmp_path)
    browser_patch.apply_patch(path)
    text = path.read_text(encoding="utf-8")
    assert "toSorted" in text
    assert "URL.canParse" in text


def test_apply_is_idempotent(tmp_path: Path) -> None:
    path = _make(tmp_path)
    browser_patch.apply_patch(path)
    assert browser_patch.apply_patch(path) is False
    assert path.read_text(encoding="utf-8").count(browser_patch.MARK_START) == 1


def test_apply_refreshes_stale_block(tmp_path: Path) -> None:
    """补丁内容升级后，旧块要被整块替换，不能叠加。"""
    path = _make(tmp_path)
    browser_patch.apply_patch(path)
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace("slice.call(this).sort(compareFn)", "/* 旧版本 */"),
        encoding="utf-8",
    )

    assert browser_patch.apply_patch(path) is True
    new = path.read_text(encoding="utf-8")
    assert new.count(browser_patch.MARK_START) == 1
    assert "slice.call(this).sort(compareFn)" in new
    assert "/* 旧版本 */" not in new


def test_revert_restores_original_bytes(tmp_path: Path) -> None:
    path = _make(tmp_path)
    browser_patch.apply_patch(path)
    assert browser_patch.revert_patch(path) is True
    assert path.read_text(encoding="utf-8") == FAKE_HTML


def test_revert_without_patch_is_noop(tmp_path: Path) -> None:
    path = _make(tmp_path)
    assert browser_patch.revert_patch(path) is False
    assert path.read_text(encoding="utf-8") == FAKE_HTML


def test_missing_head_raises(tmp_path: Path) -> None:
    path = tmp_path / "index.html"
    path.write_text("<html><body>没有 head</body></html>", encoding="utf-8")
    with pytest.raises(RuntimeError, match="<head>"):
        browser_patch.apply_patch(path)


def test_real_index_html_keeps_module_script_intact(tmp_path: Path) -> None:
    """用真实安装的 index.html 跑一遍，确认没破坏原有标签。

    只读真实文件、写到临时文件，不改 site-packages。
    真实文件可能已经打好补丁了，所以先撤销得到干净基准。
    """
    real = browser_patch.index_path()
    target = tmp_path / "index.html"
    target.write_text(real.read_text(encoding="utf-8"), encoding="utf-8")
    browser_patch.revert_patch(target)
    baseline = target.read_text(encoding="utf-8")
    assert not browser_patch.is_patched(baseline)

    browser_patch.apply_patch(target)
    patched = target.read_text(encoding="utf-8")

    # 原有的 module 入口、样式表、root 容器都还在
    assert '<div id="root"></div>' in patched
    assert patched.count('<script type="module"') == baseline.count(
        '<script type="module"'
    )
    assert patched.count("<link") == baseline.count("<link")

    browser_patch.revert_patch(target)
    assert target.read_text(encoding="utf-8") == baseline
