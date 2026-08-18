"""页面路由：首页与循环联动。"""

from __future__ import annotations

from fastapi import APIRouter, Request
from sqlmodel import Session, select

from app.core.db import engine
from app.core.models import CycleIndex, GeoParamRecord, SupportResultRecord
from app.templates_render import render_index, render_support_results
from app.core.decode import SupportResult, get_decoder

router = APIRouter(tags=["pages"])


def _serialize_geo(rec: GeoParamRecord | None) -> dict | None:
    if rec is None:
        return None
    return {
        "pile_no": rec.pile_no,
        "cycle_no": rec.cycle_no,
        "rc_mpa": rec.rc_mpa,
        "rock_strength": rec.rock_strength,
        "integrity": rec.integrity,
        "structure_type": rec.structure_type,
        "joint_combination": rec.joint_combination,
        "groundwater_state": rec.groundwater_state,
        "special": rec.special,
        # V0.0.2 新增：自由文本概况（None 时在模板里按空串回填）
        "geo_overview": rec.geo_overview or "",
        "edited": rec.edited,
        "timestamp": rec.timestamp,
    }


def _serialize_support(rec: SupportResultRecord | None) -> dict | None:
    if rec is None:
        return None
    return {
        "pile_no": rec.pile_no,
        "cycle_no": rec.cycle_no,
        "timestamp": rec.timestamp,
        "configs": {
            "shotcrete": rec.config_shotcrete,
            "steel_mesh": rec.config_steel_mesh,
            "bolt": rec.config_bolt,
            "steel_arch": rec.config_steel_arch,
            "secondary_lining": rec.config_secondary_lining,
            "advanced_support": rec.config_advanced_support,
        },
        "codes": {
            "shotcrete": rec.code_shotcrete,
            "steel_mesh": rec.code_steel_mesh,
            "bolt": rec.code_bolt,
            "steel_arch": rec.code_steel_arch,
            "secondary_lining": rec.code_secondary_lining,
            "advanced_support": rec.code_advanced_support,
        },
    }


def _list_cycles(session: Session) -> list[dict]:
    """列出循环索引，最新在前。"""
    rows = session.exec(
        select(CycleIndex).order_by(CycleIndex.id.desc()).limit(200)
    ).all()
    return [
        {
            "id": r.id,
            "pile_no": r.pile_no,
            "cycle_no": r.cycle_no,
            "timestamp": r.timestamp,
        }
        for r in rows
    ]


@router.get("/")
def index(request: Request):
    """首页：三栏工作台。

    - 默认载入最新循环。
    - 若无任何循环数据，展示空态。
    """
    with Session(engine) as session:
        cycles = _list_cycles(session)
        geo = None
        support = None
        pile_no = None
        cycle_no = None

        if cycles:
            latest = cycles[0]
            pile_no = latest["pile_no"]
            cycle_no = latest["cycle_no"]
            geo_rec = session.exec(
                select(GeoParamRecord).where(
                    GeoParamRecord.pile_no == pile_no,
                    GeoParamRecord.cycle_no == cycle_no,
                )
            ).first()
            support_rec = session.exec(
                select(SupportResultRecord).where(
                    SupportResultRecord.pile_no == pile_no,
                    SupportResultRecord.cycle_no == cycle_no,
                )
            ).first()
            geo = _serialize_geo(geo_rec)
            support = _serialize_support(support_rec)

    return render_index(
        request=request,
        pile_no=pile_no,
        cycle_no=cycle_no,
        cycles=cycles,
        geo_record=geo,
        support_record=support,
    )


@router.get("/cycles/{cycle_id}")
def select_cycle(cycle_id: int, request: Request):
    """切换循环：渲染整页（V0.0.1 简化：返回整页 HTML，HTMX 替换 main）。

    后续可拆为多个 hx-target 片段，V0.0.1 整页替换足够。
    """
    with Session(engine) as session:
        target = session.get(CycleIndex, cycle_id)
        if target is None:
            return render_index(request=request, cycles=_list_cycles(session),
                                geo_record=None, support_record=None)

        pile_no = target.pile_no
        cycle_no = target.cycle_no
        geo_rec = session.exec(
            select(GeoParamRecord).where(
                GeoParamRecord.pile_no == pile_no,
                GeoParamRecord.cycle_no == cycle_no,
            )
        ).first()
        support_rec = session.exec(
            select(SupportResultRecord).where(
                SupportResultRecord.pile_no == pile_no,
                SupportResultRecord.cycle_no == cycle_no,
            )
        ).first()
        cycles = _list_cycles(session)

    return render_index(
        request=request,
        pile_no=pile_no,
        cycle_no=cycle_no,
        cycles=cycles,
        geo_record=_serialize_geo(geo_rec),
        support_record=_serialize_support(support_rec),
    )


@router.get("/fragments/support/{pile_no}/{cycle_no}")
def support_fragment(pile_no: str, cycle_no: int, request: Request):
    """从持久化结果渲染右栏片段（用于联动切换循环时还原历史推荐）。"""
    with Session(engine) as session:
        rec = session.exec(
            select(SupportResultRecord).where(
                SupportResultRecord.pile_no == pile_no,
                SupportResultRecord.cycle_no == cycle_no,
            )
        ).first()
        if rec is None:
            # 无历史推荐：返回空态片段
            empty = SupportResult(
                shotcrete=(0, "无"), steel_mesh=(0, "无"), bolt=(0, "无"),
                steel_arch=(0, "无"), secondary_lining=(0, "无"),
                advanced_support=(0, "无"),
            )
            return render_support_results(
                request=request, pile_no=pile_no, cycle_no=cycle_no,
                result=empty, decoder=get_decoder(),
                input_vector=[0] * 7,
            )

        # 重新构造 SupportResult 供渲染
        result = SupportResult(
            shotcrete=(rec.code_shotcrete, rec.config_shotcrete),
            steel_mesh=(rec.code_steel_mesh, rec.config_steel_mesh),
            bolt=(rec.code_bolt, rec.config_bolt),
            steel_arch=(rec.code_steel_arch, rec.config_steel_arch),
            secondary_lining=(rec.code_secondary_lining, rec.config_secondary_lining),
            advanced_support=(rec.code_advanced_support, rec.config_advanced_support),
        )
        vec = [int(x) for x in rec.input_vector.split(",")] if rec.input_vector else [0] * 7
        return render_support_results(
            request=request, pile_no=pile_no, cycle_no=cycle_no,
            result=result, decoder=get_decoder(), input_vector=vec,
        )
