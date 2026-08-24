"""围岩参数量化编码：原始围岩参数 -> 7 维整数码向量。

按设计文档 3.2 节：
- Rc 按区间分箱为码（5~15->1, 15~30->2, 30~60->3, 60~100->4）。
- 其余 6 项按枚举映射为码。
- 7 码组成模型输入向量，顺序固定为 manifest.input_vector_order。

码表外置在 mappings/*.json，调整枚举/区间不必改代码。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import get_settings


@dataclass(frozen=True)
class GeoParams:
    """原始围岩地质参数（与外部推送报文 4.1 节字段一致）。"""

    rc_mpa: float
    rock_strength: str
    integrity: str
    structure_type: str
    joint_combination: str
    groundwater_state: str
    special: str
    # V0.0.3 新增：建筑限界（自由文本，送入模型时解析为第 8 维整数码）
    clearance: str = ""


@dataclass(frozen=True)
class QuantizedVector:
    """8 维量化向量，字段顺序与 manifest.input_vector_order 固定一致。

    顺序：Rc, 岩石强度, 完整程度, 结构类型, 结合程度, 地下水, 特殊, 建筑限界。
    模型推理与码还原均依赖此顺序，不可调整。
    """

    rc: int
    rock_strength: int
    integrity: int
    structure_type: int
    joint_combination: int
    groundwater: int
    special: int
    clearance: int

    def to_list(self) -> list[int]:
        # 顺序即输入向量顺序，送入模型时直接用
        return [self.rc, self.rock_strength, self.integrity,
                self.structure_type, self.joint_combination,
                self.groundwater, self.special, self.clearance]

    def to_str(self) -> str:
        # 逗号分隔，落库 input_vector 字段，便于追溯
        return ",".join(str(c) for c in self.to_list())


class Quantizer:
    """量化编码器：启动时加载 7 个码表 JSON，之后内存查询。"""

    def __init__(self, mapping_dir: Path | None = None) -> None:
        self.settings = get_settings()
        self.mapping_dir = mapping_dir or self.settings.mapping_dir_abs
        self._tables: dict[str, dict[str, Any]] = {}
        self._load_tables()

    def _load_tables(self) -> None:
        """加载 7 个输入码表 JSON（Rc + 6 枚举项）。"""
        files = {
            "Rc_Mpa": "rc.json",
            "rock_strength": "rock_strength.json",
            "integrity": "integrity.json",
            "structure_type": "structure_type.json",
            "joint_combination": "joint_combination.json",
            "groundwater_state": "groundwater.json",
            "special": "special.json",
        }
        for key, fname in files.items():
            path = self.mapping_dir / fname
            if not path.exists():
                raise FileNotFoundError(f"码表缺失：{path}")
            with path.open(encoding="utf-8") as f:
                self._tables[key] = json.load(f)

    def _quantize_rc(self, value: float) -> int:
        """Rc 按区间分箱。

        区间为左闭右开 [min, max)，与设计文档边界一致：
        5 入 5~15 段（码1），15 入 15~30 段（码2），以此类推。
        超出 [5,100) 范围回落到 out_of_range_fallback（码1，最软岩保守侧）。
        """
        table = self._tables["Rc_Mpa"]
        for bin_spec in table["bins"]:
            if bin_spec["min"] <= value < bin_spec["max"]:
                return int(bin_spec["code"])
        return int(table.get("out_of_range_fallback", 1))

    def _quantize_enum(self, key: str, value: str) -> int:
        """枚举项映射为码。

        取值不在码表（如外部推送了笔误值）时回落到 default_code，
        记入日志但不中断推理链路（设计文档 4.2 节"异常项不中断"）。
        """
        table = self._tables[key]
        code = table["values"].get(value)
        if code is None:
            return int(table.get("default_code", 1))
        return int(code)

    def _quantize_clearance(self, value: str) -> int:
        """建筑限界（自由文本）→ 整数码（第 8 维）。

        纯数字文本直接取整（非负），否则回落默认码 1。
        后续如需「文本↔码」枚举映射，可在 mappings/clearance.json 补表后改走 _quantize_enum。
        """
        s = (value or "").strip()
        if s.isdigit():
            return int(s)
        return 1

    def quantize(self, params: GeoParams) -> QuantizedVector:
        """对一组围岩参数量化，返回 8 维向量。"""
        return QuantizedVector(
            rc=self._quantize_rc(params.rc_mpa),
            rock_strength=self._quantize_enum("rock_strength", params.rock_strength),
            integrity=self._quantize_enum("integrity", params.integrity),
            structure_type=self._quantize_enum("structure_type", params.structure_type),
            joint_combination=self._quantize_enum("joint_combination", params.joint_combination),
            groundwater=self._quantize_enum("groundwater_state", params.groundwater_state),
            special=self._quantize_enum("special", params.special),
            clearance=self._quantize_clearance(params.clearance),
        )

    def enum_options(self, key: str) -> list[str]:
        """供前端渲染下拉框：返回某枚举字段所有合法取值（保持码表顺序）。"""
        table = self._tables[key]
        # JSON 读取的 dict 保序（Python 3.7+），直接返回 keys 即为码表顺序
        return list(table["values"].keys())

    def rc_bins(self) -> list[dict[str, Any]]:
        """供前端展示 Rc 区间表。"""
        return list(self._tables["Rc_Mpa"]["bins"])


# 单例：量化器无状态，全局复用即可，避免重复读码表
_quantizer: Quantizer | None = None


def get_quantizer() -> Quantizer:
    """单例访问器，首次调用时加载码表。"""
    global _quantizer
    if _quantizer is None:
        _quantizer = Quantizer()
    return _quantizer
