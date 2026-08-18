"""SQLModel 数据表定义。

三张表均以桩号 + 循环编号为联合主键，按设计文档 4.3 节组织。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlmodel import Field, SQLModel
from pydantic import ConfigDict


def _utcnow() -> datetime:
    """当前 UTC 时间（替代已弃用的 datetime.utcnow()）。"""
    return datetime.now(timezone.utc)


class CycleIndex(SQLModel, table=True):
    """循环索引表：桩号、循环编号、时间戳，供左栏列表筛选与联动。"""

    __tablename__ = "cycle_index"

    id: Optional[int] = Field(default=None, primary_key=True)
    pile_no: str = Field(index=True, description="隧道桩号，如 K35+120")
    cycle_no: int = Field(index=True, description="开挖循环编号")
    timestamp: datetime = Field(default_factory=_utcnow, index=True, description="数据接收时间")

    model_config = ConfigDict(unique_together=("pile_no", "cycle_no"))


class GeoParamRecord(SQLModel, table=True):
    """地质参数表：原始围岩参数 + 7 维量化码。"""

    __tablename__ = "geo_param_record"

    id: Optional[int] = Field(default=None, primary_key=True)
    pile_no: str = Field(index=True)
    cycle_no: int = Field(index=True)
    timestamp: datetime = Field(default_factory=_utcnow, index=True)

    # 原始围岩参数
    rc_mpa: float = Field(description="岩石饱和单轴抗压强度 Rc，MPa")
    rock_strength: str
    integrity: str
    structure_type: str
    joint_combination: str
    groundwater_state: str
    special: str
    # V0.0.2 新增：自由描述型概况（岩性、节理、不良地质等），纯备注，不参与量化/推理
    geo_overview: Optional[str] = Field(default=None, description="围岩地质概况（自由文本）")

    # 7 维量化码（与输入向量顺序一致）
    code_rc: int
    code_rock_strength: int
    code_integrity: int
    code_structure_type: int
    code_joint_combination: int
    code_groundwater: int
    code_special: int

    # 是否为人工编辑后版本（编辑未推荐前不覆盖历史）
    edited: bool = Field(default=False, description="是否经过人工编辑")


class SupportResultRecord(SQLModel, table=True):
    """支护结果表：6 构件类别码 + 配置编码字符串。"""

    __tablename__ = "support_result_record"

    id: Optional[int] = Field(default=None, primary_key=True)
    pile_no: str = Field(index=True)
    cycle_no: int = Field(index=True)
    timestamp: datetime = Field(default_factory=_utcnow, index=True, description="推理时间")

    # 6 构件类别码
    code_shotcrete: int
    code_steel_mesh: int
    code_bolt: int
    code_steel_arch: int
    code_secondary_lining: int
    code_advanced_support: int

    # 6 构件配置编码字符串（码还原后的可读配置）
    config_shotcrete: str
    config_steel_mesh: str
    config_bolt: str
    config_steel_arch: str
    config_secondary_lining: str
    config_advanced_support: str

    # 输入向量快照（7 维），用于追溯
    input_vector: str = Field(description="逗号分隔的 7 维量化码")
