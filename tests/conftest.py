"""pytest 公共配置。

- 使用临时 SQLite 数据库，避免污染开发库。
- 强制启用桩模型，保证无真实 .pkl 时链路可测。
- 重置核心单例，确保测试间隔离。
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

# 将项目根加入 sys.path，便于直接 `pytest`（无安装）
PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

# 在导入 app 之前设置环境变量
_TMP_DB = Path(tempfile.gettempdir()) / f"sto_test_{os.getpid()}.db"
if _TMP_DB.exists():
    _TMP_DB.unlink()

os.environ["DB_PATH"] = str(_TMP_DB)
os.environ["ALLOW_STUB_MODELS"] = "true"
os.environ["LOG_LEVEL"] = "WARNING"

import pytest  # noqa: E402


@pytest.fixture
def client():
    """FastAPI 测试客户端，触发 lifespan（加载桩模型、建表）。"""
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _reset_singletons():
    """每个测试后重置 quantizer/decoder/registry 单例（部分测试需干净状态）。"""
    yield
    # 重置：让下次测试重新初始化
    import app.core.config as cfg_mod
    import app.core.db as db_mod
    import app.core.decode as dec_mod
    import app.core.inference as inf_mod
    import app.core.quantize as q_mod

    cfg_mod._settings = None
    db_mod._settings = None
    # db engine 需重建
    q_mod._quantizer = None
    dec_mod._decoder = None
    inf_mod._registry = None
