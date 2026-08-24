"""模型推理测试：桩模型加载与 predict_all 全链路。

无真实 .pkl 时，ModelRegistry 加载 StubModel，保证推理链路可测。
"""

from __future__ import annotations

from app.core.config import get_settings
from app.core.inference import MODEL_KEYS, ModelRegistry, StubModel


def test_load_all_with_stubs(tmp_path):
    """6 模型全部以桩加载（空模型目录强制桩），状态健康。"""
    s = get_settings()
    reg = ModelRegistry(
        mapping_dir=s.mapping_dir_abs,
        model_dir=tmp_path,
        allow_stub=True,
    )
    reg.load_all()

    h = reg.health()
    assert h["total"] == 6
    assert h["loaded_count"] == 6
    assert h["stub_count"] == 6  # 无真实模型，全部为桩
    assert h["all_loaded"] is True
    keys = {m["key"] for m in h["models"]}
    assert keys == set(MODEL_KEYS)


def test_predict_all_returns_valid_codes(tmp_path):
    """推理输出 6 个码，每个落在对应码表区间内。"""
    s = get_settings()
    reg = ModelRegistry(
        mapping_dir=s.mapping_dir_abs,
        model_dir=tmp_path,
        allow_stub=True,
    )
    reg.load_all()

    vec = [3, 2, 3, 2, 2, 2, 1, 1]  # 8 维示例输入（末位建筑限界）
    codes = reg.predict_all(vec)

    assert set(codes.keys()) == set(MODEL_KEYS)
    # 各码在合法区间
    assert 0 <= codes["shotcrete"] <= 6
    assert 0 <= codes["steel_mesh"] <= 1
    assert 0 <= codes["bolt"] <= 12
    assert 0 <= codes["steel_arch"] <= 10
    assert 0 <= codes["secondary_lining"] <= 16
    assert 0 <= codes["advanced_support"] <= 8


def test_stub_model_deterministic():
    """桩模型对相同输入产生相同输出（确定性）。"""
    stub = StubModel(key="shotcrete", n_classes=7)
    code1 = stub.predict([3, 2, 3, 2, 2, 2, 1])
    code2 = stub.predict([3, 2, 3, 2, 2, 2, 1])
    assert code1 == code2
    assert 0 <= code1 <= 6


def test_disallow_stub_raises_on_missing(tmp_path):
    """未启用桩且模型缺失（空目录）时，load_all 抛错。"""
    import pytest

    s = get_settings()
    reg = ModelRegistry(
        mapping_dir=s.mapping_dir_abs,
        model_dir=tmp_path,
        allow_stub=False,
    )
    with pytest.raises(FileNotFoundError):
        reg.load_all()


def test_reload_rebuilds(tmp_path):
    """热重载：清空后重新加载。"""
    s = get_settings()
    reg = ModelRegistry(
        mapping_dir=s.mapping_dir_abs,
        model_dir=tmp_path,
        allow_stub=True,
    )
    reg.load_all()
    assert reg.health()["loaded_count"] == 6
    reg.reload()
    assert reg.health()["loaded_count"] == 6
