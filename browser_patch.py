"""给老浏览器补两个缺失的 JS 方法，让 Win7 上的 Chrome 109 也能打开界面。

背景
----
界面框架（Streamlit 1.66.1）的前端在深拷贝消息对象时，用了这段代码
（``static/js/utils.4-V1Nt9d.js``）：:

    Object.keys(e).toSorted().forEach(...)

``Array.prototype.toSorted`` 是 Chrome 110 才加入的方法。而 Windows 7
能装的最后一个 Chrome 是 **109**，版本号卡死在这里，于是那台机器一连上
就弹：::

    Bad message format
    Object.keys(...).toSorted is not a function

这不是网络问题，也不是数据问题，纯粹是浏览器太旧。

为什么能这样修
--------------
Streamlit 把前端静态文件放在自己的包目录里（``streamlit/static/index.html``），
由服务进程**按请求从磁盘读取**，而且 HTML 响应带 ``no-cache``。
所以在 ``index.html`` 的 ``<head>`` 里插一段普通 ``<script>``（经典脚本
会在 module 之前同步执行），就能在 bundle 跑起来之前把方法补上。

只需补两个方法
--------------
把整个 bundle 和 CSS 都扫过一遍，Chrome 109 缺的只有 ``toSorted``（110+）
和 ``URL.canParse``（120+）这两个：

- ``Promise.withResolvers`` 框架自带兜底（``Promise.withResolvers===void 0&&(...)``）
- ``Object.hasOwn``(93)、``structuredClone``(98)、``findLast``(97) 都在 109 范围内
- ``String.prototype.toWellFormed`` 有 ``typeof`` 守卫
- ``.union()`` / ``.intersection()`` 是 zrender / cytoscape 自己的集合方法，不是 Set 新 API
- CSS 的 ``:has()``、``@container``、``color-mix()``、``oklch()``、``light-dark()``、
  ``popover`` 一个都没用

所以别多加，补多了反而可能和原生实现语义有偏差。以后升级 Streamlit 若报出
新的 ``xxx is not a function``，往 ``POLYFILL_JS`` 里照着加一段即可。

注意
----
补丁改的是 site-packages 里的文件，``pip install -U streamlit`` 会覆盖掉。
``start.bat`` 每次启动都会重打一遍，所以是自愈的。幂等，重复执行无副作用。

用法::

    python browser_patch.py            # 打补丁（已打过就什么都不做）
    python browser_patch.py --check    # 只看状态，不改文件
    python browser_patch.py --revert   # 撤掉补丁
    python browser_patch.py --quiet    # 静默模式，供 start.bat 调用
"""
from __future__ import annotations

import argparse
import importlib.util
import re
import sys
from pathlib import Path

MARK_START = "<!-- qb-legacy-polyfill:start 由 browser_patch.py 生成，勿手改 -->"
MARK_END = "<!-- qb-legacy-polyfill:end -->"

# 整块（含首尾标记）的匹配式。用 DOTALL，因为中间有换行。
_BLOCK_RE = re.compile(
    re.escape(MARK_START) + r".*?" + re.escape(MARK_END) + r"\n?",
    re.DOTALL,
)

# 补丁本体。写成 ES5 风格，避免再踩一次语法不兼容。
POLYFILL_JS = """\
(function () {
  var A = Array.prototype;

  /* Array.prototype.toSorted —— Chrome 110+
     Streamlit 深拷贝消息对象时调 Object.keys(x).toSorted()，缺了直接报
     "Bad message format"，界面完全不可用。 */
  if (typeof A.toSorted !== "function") {
    var slice = A.slice;
    Object.defineProperty(A, "toSorted", {
      value: function toSorted(compareFn) {
        if (compareFn !== undefined && typeof compareFn !== "function") {
          throw new TypeError(
            "The comparison function must be either a function or undefined"
          );
        }
        return slice.call(this).sort(compareFn);
      },
      writable: true,
      enumerable: false,
      configurable: true
    });
  }

  /* URL.canParse —— Chrome 120+
     前端 sanitizeUrl 在渲染 http(s) 链接时会调它，缺了点链接会抛错。 */
  if (typeof URL.canParse !== "function") {
    URL.canParse = function canParse(url, base) {
      try {
        new URL(url, base);
        return true;
      } catch (err) {
        return false;
      }
    };
  }
  /* 声明中文界面并禁止浏览器自动翻译：
     Streamlit 默认输出 <html lang="en">，若浏览器开启了自动网页翻译，
     会把「继续校对」机翻篡改成「学校继续对」，还可能破坏 React 节点引发报错。 */
  try {
    var html = document.documentElement;
    if (html) {
      html.setAttribute("lang", "zh-CN");
      html.setAttribute("translate", "no");
      if ((" " + html.className + " ").indexOf(" notranslate ") === -1) {
        html.className = html.className ? html.className + " notranslate" : "notranslate";
      }
    }
  } catch (err) {}
})();"""


def build_block() -> str:
    """生成要插进 ``<head>`` 的整段 HTML。

    末尾**不带**换行：换行由 ``_BLOCK_RE`` 的 ``\\n?`` 负责吃掉，
    这样 ``--revert`` 能把 index.html 还原成逐字节一致的原文。
    """
    return (
        f"{MARK_START}\n"
        '<meta name="google" content="notranslate" />\n'
        "<script>\n"
        f"{POLYFILL_JS}\n"
        "</script>\n"
        f"{MARK_END}"
    )


def find_static_dir() -> Path:
    """定位 Streamlit 的静态资源目录。

    用 ``find_spec`` 而不是 ``import streamlit``：后者要几百毫秒，
    而且会把 Streamlit 运行时拉起来，没必要。
    """
    spec = importlib.util.find_spec("streamlit")
    if spec is None or not spec.origin:
        raise RuntimeError(
            "找不到 streamlit。请用项目虚拟环境里的 python 运行本脚本：\n"
            r"  .venv\Scripts\python.exe browser_patch.py"
        )
    static = Path(spec.origin).parent / "static"
    if not static.is_dir():
        raise RuntimeError(f"Streamlit 安装目录下没有 static/：{static}")
    return static


def index_path(static: Path | None = None) -> Path:
    static = static or find_static_dir()
    path = static / "index.html"
    if not path.is_file():
        raise RuntimeError(f"找不到 {path}")
    return path


def is_patched(text: str) -> bool:
    return MARK_START in text and MARK_END in text


def current_block(text: str) -> str | None:
    """取出文件里已有的补丁块（去掉正则吃掉的尾随换行）。"""
    match = _BLOCK_RE.search(text)
    return match.group(0).rstrip("\n") if match else None


def apply_patch(path: Path) -> bool:
    """插入（或刷新）补丁。返回是否改动了文件。"""
    text = path.read_text(encoding="utf-8")
    block = build_block()

    if is_patched(text):
        if current_block(text) == block:
            return False  # 已经是当前版本，不动
        # 版本变了（比如以后补的方法多了），整块替换掉。
        # 匹配式吃掉了块后的换行，替换时补回来。
        text = _BLOCK_RE.sub(lambda _m: block + "\n", text, count=1)
        path.write_text(text, encoding="utf-8", newline="\n")
        return True

    # 插在 <head> 之后。经典脚本在这里同步执行，早于 <script type="module">。
    new_text, count = re.subn(
        r"(<head[^>]*>)",
        lambda m: f"{m.group(1)}\n{block}",
        text,
        count=1,
    )
    if count == 0:
        raise RuntimeError(
            f"{path} 里没有 <head>，结构可能变了。"
            "请手动在第一个 <script> 之前插入补丁。"
        )

    path.write_text(new_text, encoding="utf-8", newline="\n")
    return True


def revert_patch(path: Path) -> bool:
    """撤掉补丁。返回是否改动了文件。"""
    text = path.read_text(encoding="utf-8")
    if not is_patched(text):
        return False
    text = _BLOCK_RE.sub("", text, count=1)
    path.write_text(text, encoding="utf-8", newline="\n")
    return True


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="给 Chrome 109 及以下浏览器补 toSorted / URL.canParse"
    )
    parser.add_argument("--check", action="store_true", help="只检查状态，不改文件")
    parser.add_argument("--revert", action="store_true", help="撤掉补丁")
    parser.add_argument("--quiet", action="store_true", help="静默，只在出错时输出")
    args = parser.parse_args(argv)

    try:
        path = index_path()
    except RuntimeError as exc:
        print(f"[browser_patch] {exc}", file=sys.stderr)
        return 1

    if args.check:
        patched = is_patched(path.read_text(encoding="utf-8"))
        print(f"[browser_patch] {path}")
        print(f"[browser_patch] 状态：{'已打补丁' if patched else '未打补丁'}")
        return 0

    if args.revert:
        changed = revert_patch(path)
        if not args.quiet:
            print(
                "[browser_patch] 已撤掉补丁"
                if changed
                else "[browser_patch] 本来就没打补丁，无需撤销"
            )
        return 0

    changed = apply_patch(path)
    if not args.quiet:
        print(
            "[browser_patch] 已为 Chrome 109 补上 toSorted / URL.canParse"
            if changed
            else "[browser_patch] 补丁已存在，跳过"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
