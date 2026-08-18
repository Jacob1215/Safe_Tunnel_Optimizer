"""配置解码测试：6 构件类别码 -> 配置编码字符串，对照设计文档 3.3 节。"""

from __future__ import annotations

from app.core.decode import OUTPUT_KEYS, Decoder


def test_shotcrete_decode():
    """喷射混凝土码表 0~6。"""
    d = Decoder()
    assert d.decode("shotcrete", 0) == "C25_12_拱墙_无"
    assert d.decode("shotcrete", 6) == "C25_27_拱墙_无"
    # 越界兜底
    assert "越界" in d.decode("shotcrete", 99)


def test_bolt_decode():
    """锚杆码表 0~12。"""
    d = Decoder()
    assert d.decode("bolt", 0) == "砂浆锚杆_C22_2.5_150_150"
    assert d.decode("bolt", 12) == "砂浆锚杆_C22_4.5_120_60"


def test_secondary_lining_decode():
    """二次衬砌码表 0~16。"""
    d = Decoder()
    assert d.decode("secondary_lining", 0) == "无_无_无_无_无"
    assert d.decode("secondary_lining", 7) == "C30_40_C22/250_40_C22/250"
    assert d.decode("secondary_lining", 16) == "C30_60_C22/200_60_C22/200"


def test_advanced_support_decode():
    """超前支护码表 0~8。"""
    d = Decoder()
    assert d.decode("advanced_support", 0) == "无_无_无_无_无_无_无"
    assert d.decode("advanced_support", 1) == "超前锚杆_C25_4.5_40_300_10_拱部90"
    assert d.decode("advanced_support", 8) == "超前小导管_A42_4.5_35_240_10_拱部120"


def test_decode_all_six_components():
    """6 构件并行解码，键齐全。"""
    d = Decoder()
    codes = {
        "shotcrete": 2, "steel_mesh": 1, "bolt": 5,
        "steel_arch": 4, "secondary_lining": 10, "advanced_support": 5,
    }
    result = d.decode_all(codes)
    assert set(result.codes().keys()) == set(OUTPUT_KEYS)
    assert result.configs()["shotcrete"] == "C25_20_拱墙_无"
    assert result.configs()["bolt"] == "砂浆锚杆_C22_3.0_100_100"
    assert result.codes()["advanced_support"] == 5


def test_field_order_and_label():
    """字段顺序与标签可用于前端分列。"""
    d = Decoder()
    assert d.label("shotcrete") == "喷射混凝土"
    assert d.field_order("bolt") == ["类型", "型号", "长度(m)", "纵向间距(cm)", "环向间距(cm)"]


def test_class_counts():
    """各构件码表条目数与设计文档一致。"""
    d = Decoder()
    assert len(d.table("shotcrete")["codes"]) == 7
    assert len(d.table("steel_mesh")["codes"]) == 2
    assert len(d.table("bolt")["codes"]) == 13
    assert len(d.table("steel_arch")["codes"]) == 11
    assert len(d.table("secondary_lining")["codes"]) == 17
    assert len(d.table("advanced_support")["codes"]) == 9
