"""应用入口。

启动：
    streamlit run app/main.py
或双击项目根目录的 start.bat
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import streamlit as st  # noqa: E402

from app.config.defaults import APP_NAME  # noqa: E402

st.set_page_config(
    page_title=APP_NAME,
    page_icon="📘",
    layout="wide",
    initial_sidebar_state="expanded",
)

from app.modules.common import bootstrap, layout_css  # noqa: E402

# 侧边导航 / 列间距收窄、正文上限放开，把宽度让给页面整理的整卷双列工作区。
st.markdown(layout_css(), unsafe_allow_html=True)

bootstrap()

# 回收站到期清理：Streamlit 没有后台线程，借每次脚本运行结算，内部按天节流。
# 清理失败不能拖垮整个应用，所以吞掉异常只记日志。
try:
    from app.services import question_service  # noqa: E402

    question_service.purge_expired_deleted()
except Exception:  # noqa: BLE001
    from app.utils.logging_setup import get_logger  # noqa: E402

    get_logger("app.main").exception("回收站到期清理失败，已跳过")

from app.navigation import PAGES  # noqa: E402

st.navigation(PAGES, position="sidebar").run()
