"""pytest 公共配置。

关键：必须在导入 app.* 之前设置 QB_DATA_DIR，
因为 app.config.paths 在导入时就会确定数据目录。
这样测试永远使用临时目录，绝不碰真实数据。
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

_TEMP_DATA = Path(tempfile.mkdtemp(prefix="qb_test_"))
os.environ["QB_DATA_DIR"] = str(_TEMP_DATA)

import pytest  # noqa: E402


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_TEMP_DATA, ignore_errors=True)


@pytest.fixture(scope="session")
def data_dir() -> Path:
    return _TEMP_DATA


@pytest.fixture()
def db():
    """每次都取当前线程的有效连接。

    恢复流程会 close_connection() 后重新打开数据库，
    因此这里不能用 session 级缓存，否则会拿到已关闭的连接。
    """
    from app.database import init_database
    from app.database.connection import get_connection

    init_database()
    return get_connection()
