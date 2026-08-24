"""量化编码测试：对照设计文档 3.2 节码表。"""

from __future__ import annotations

from app.core.quantize import GeoParams, Quantizer


def test_rc_bin_boundaries():
    """Rc 区间分箱：5~15->1, 15~30->2, 30~60->3, 60~100->4。"""
    q = Quantizer()
    assert q._quantize_rc(5.0) == 1
    assert q._quantize_rc(14.9) == 1
    assert q._quantize_rc(15.0) == 2
    assert q._quantize_rc(29.9) == 2
    assert q._quantize_rc(30.0) == 3
    assert q._quantize_rc(59.9) == 3
    assert q._quantize_rc(60.0) == 4
    assert q._quantize_rc(99.9) == 4


def test_rc_out_of_range_falls_back():
    """Rc 超出 [5,100) 回落到 fallback=1。"""
    q = Quantizer()
    assert q._quantize_rc(0.0) == 1
    assert q._quantize_rc(150.0) == 1


def test_enum_mapping():
    """6 个枚举字段映射为码，与设计文档码表一致。"""
    q = Quantizer()
    assert q._quantize_enum("rock_strength", "坚硬岩") == 1
    assert q._quantize_enum("rock_strength", "软岩") == 4
    assert q._quantize_enum("integrity", "岩体完整") == 4
    assert q._quantize_enum("structure_type", "薄层状") == 8
    assert q._quantize_enum("joint_combination", "结合好") == 3
    assert q._quantize_enum("groundwater_state", "涌流状出水") == 6
    assert q._quantize_enum("special", "洞口段") == 6


def test_enum_unknown_value_uses_default():
    """枚举取值不在码表时回落到 default_code=1。"""
    q = Quantizer()
    assert q._quantize_enum("rock_strength", "不存在的值") == 1


def test_quantize_full_vector():
    """整组参数量化为 7 维向量，顺序固定。"""
    q = Quantizer()
    geo = GeoParams(
        rc_mpa=45.2,          # -> 3
        rock_strength="较坚硬",  # -> 2
        integrity="岩体较完整",   # -> 3
        structure_type="块状",   # -> 2
        joint_combination="结合一般",  # -> 2
        groundwater_state="潮湿",    # -> 2
        special="无",               # -> 1
    )
    vec = q.quantize(geo)
    assert vec.to_list() == [3, 2, 3, 2, 2, 2, 1, 1]  # 第 8 维建筑限界缺省码 1
    assert vec.to_str() == "3,2,3,2,2,2,1,1"


def test_clearance_quantize():
    """建筑限界文本 -> 第 8 维整数码：纯数字取整，否则默认 1。"""
    q = Quantizer()
    assert q._quantize_clearance("2") == 2
    assert q._quantize_clearance("标准限界") == 1
    assert q._quantize_clearance("") == 1
    assert q._quantize_clearance(None) == 1


def test_enum_options_preserve_order():
    """下拉选项保持码表顺序。"""
    q = Quantizer()
    assert q.enum_options("rock_strength") == ["坚硬岩", "较坚硬", "较软岩", "软岩"]
    assert q.enum_options("groundwater_state")[0] == "无水"
    assert q.enum_options("groundwater_state")[-1] == "涌流状出水"


def test_rc_bins_returned():
    """Rc 区间表可供前端展示。"""
    q = Quantizer()
    bins = q.rc_bins()
    assert len(bins) == 4
    assert bins[0]["code"] == 1
    assert bins[-1]["code"] == 4
