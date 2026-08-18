"""围岩地质参数接收接口。

按设计文档 4.1 节：POST /api/geo-params，JSON 报文，单次推送一个桩号一个循环。
系统作为服务端被动接收，不做参数计算或修正。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app.core.db import get_session
from app.core.models import CycleIndex, GeoParamRecord
from app.core.quantize import GeoParams, get_quantizer

router = APIRouter(prefix="/api", tags=["geo"])


class GeoParamIn(BaseModel):
    """外部推送报文模型，与设计文档 4.1 节示例一致。"""

    pile_no: str = Field(..., description="隧道桩号，如 K35+120")
    cycle_no: int = Field(..., ge=1, description="开挖循环编号")
    timestamp: Optional[datetime] = Field(None, description="数据接收时间，缺省取当前")
    params: GeoParamFields


class GeoParamFields(BaseModel):
    """围岩地质参数集，与 GeoParams 字段对应。"""

    Rc_Mpa: float = Field(..., description="岩石饱和单轴抗压强度，MPa")
    rock_strength: str
    integrity: str
    structure_type: str
    joint_combination: str
    groundwater_state: str
    special: str
    # V0.0.2 新增：自由描述型概况。可选，留空则 DB 落 NULL，不参与量化/推理。
    geo_overview: Optional[str] = Field(default=None, description="围岩地质概况（自由文本）")


class GeoParamAck(BaseModel):
    """接收回执。"""

    pile_no: str
    cycle_no: int
    cycle_id: int
    quantized: list[int]
    received_at: datetime


@router.post("/geo-params", response_model=GeoParamAck,
             status_code=status.HTTP_201_CREATED)
def receive_geo_params(payload: GeoParamIn,
                       session: Session = Depends(get_session)) -> GeoParamAck:
    """接收外部程序推送的围岩地质参数。

    - 校验枚举项合法性（不在码表的取值记入日志但不中断，回落到 default_code）。
    - 量化为 7 维向量。
    - 落地质参数表 + 循环索引表。
    - 不触发推理。
    """
    # 已存在则覆盖（保留最近一次推送）
    existing_cycle = session.exec(
        select(CycleIndex).where(
            CycleIndex.pile_no == payload.pile_no,
            CycleIndex.cycle_no == payload.cycle_no,
        )
    ).first()

    if existing_cycle is None:
        cycle = CycleIndex(
            pile_no=payload.pile_no,
            cycle_no=payload.cycle_no,
            timestamp=payload.timestamp or datetime.now(timezone.utc),
        )
        session.add(cycle)
        session.flush()
        cycle_id = cycle.id  # type: ignore[assignment]
    else:
        cycle_id = existing_cycle.id  # type: ignore[assignment]
        if payload.timestamp is not None:
            existing_cycle.timestamp = payload.timestamp

    # 量化为 7 维向量（码表外置，异常项回落 default_code，不中断）
    geo = GeoParams(
        rc_mpa=payload.params.Rc_Mpa,
        rock_strength=payload.params.rock_strength,
        integrity=payload.params.integrity,
        structure_type=payload.params.structure_type,
        joint_combination=payload.params.joint_combination,
        groundwater_state=payload.params.groundwater_state,
        special=payload.params.special,
    )
    q = get_quantizer().quantize(geo)
    vec = q.to_list()

    # 覆盖同名同循环的地质参数记录
    existing_geo = session.exec(
        select(GeoParamRecord).where(
            GeoParamRecord.pile_no == payload.pile_no,
            GeoParamRecord.cycle_no == payload.cycle_no,
        )
    ).first()

    if existing_geo is None:
        record = GeoParamRecord(
            pile_no=payload.pile_no,
            cycle_no=payload.cycle_no,
            timestamp=payload.timestamp or datetime.now(timezone.utc),
            rc_mpa=payload.params.Rc_Mpa,
            rock_strength=payload.params.rock_strength,
            integrity=payload.params.integrity,
            structure_type=payload.params.structure_type,
            joint_combination=payload.params.joint_combination,
            groundwater_state=payload.params.groundwater_state,
            special=payload.params.special,
            code_rc=q.rc,
            code_rock_strength=q.rock_strength,
            code_integrity=q.integrity,
            code_structure_type=q.structure_type,
            code_joint_combination=q.joint_combination,
            code_groundwater=q.groundwater,
            code_special=q.special,
            geo_overview=payload.params.geo_overview,  # V0.0.2 新增：可空
            edited=False,  # 标记来源为外部推送；中栏手工编辑后会置 True
        )
        session.add(record)
    else:
        existing_geo.timestamp = payload.timestamp or datetime.now(timezone.utc)
        existing_geo.rc_mpa = payload.params.Rc_Mpa
        existing_geo.rock_strength = payload.params.rock_strength
        existing_geo.integrity = payload.params.integrity
        existing_geo.structure_type = payload.params.structure_type
        existing_geo.joint_combination = payload.params.joint_combination
        existing_geo.groundwater_state = payload.params.groundwater_state
        existing_geo.special = payload.params.special
        existing_geo.geo_overview = payload.params.geo_overview  # V0.0.2
        existing_geo.code_rc = q.rc
        existing_geo.code_rock_strength = q.rock_strength
        existing_geo.code_integrity = q.integrity
        existing_geo.code_structure_type = q.structure_type
        existing_geo.code_joint_combination = q.joint_combination
        existing_geo.code_groundwater = q.groundwater
        existing_geo.code_special = q.special
        existing_geo.edited = False

    session.commit()

    return GeoParamAck(
        pile_no=payload.pile_no,
        cycle_no=payload.cycle_no,
        cycle_id=cycle_id,
        quantized=vec,
        received_at=datetime.now(timezone.utc),
    )


@router.get("/geo-params", tags=["geo"])
def list_geo_params(pile_no: Optional[str] = None,
                    session: Session = Depends(get_session)) -> dict:
    """列出已接收的地质参数记录（按桩号可选过滤）。用于调试。"""
    stmt = select(GeoParamRecord).order_by(GeoParamRecord.id.desc()).limit(50)
    if pile_no:
        stmt = stmt.where(GeoParamRecord.pile_no == pile_no)
    rows = session.exec(stmt).all()
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "pile_no": r.pile_no,
                "cycle_no": r.cycle_no,
                "timestamp": r.timestamp.isoformat() if r.timestamp else None,
                "rc_mpa": r.rc_mpa,
                "edited": r.edited,
                "vector": [r.code_rc, r.code_rock_strength, r.code_integrity,
                           r.code_structure_type, r.code_joint_combination,
                           r.code_groundwater, r.code_special],
            }
            for r in rows
        ],
    }
