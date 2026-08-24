"""围岩地质参数接收接口。

按设计文档 4.1 节：POST /api/geo-params，JSON 报文，单次推送一个桩号一个循环。
系统作为服务端被动接收，不做参数计算或修正。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Form, Request, UploadFile, File, status
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app.core.db import engine, get_session
from app.core.models import CycleIndex, GeoParamRecord
from app.core.quantize import GeoParams, get_quantizer
from app.core.uploads import save_base64_image, save_upload_file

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
    # V0.0.3 新增：围岩级别（Ⅰ~Ⅵ，人工下拉选择，仅存储不参与量化）
    rock_grade: Optional[str] = Field(default=None, description="围岩级别（Ⅰ~Ⅵ）")
    # V0.0.3 新增：建筑限界（自由文本，送入模型时解析为第 8 维整数码）
    clearance: Optional[str] = Field(default=None, description="建筑限界（Clearance，自由文本）")
    # V0.0.2 新增：自由描述型概况。可选，留空则 DB 落 NULL，不参与量化/推理。
    geo_overview: Optional[str] = Field(default=None, description="围岩地质概况（自由文本）")
    # V0.0.2 新增：掌子面照片 / 地质素描图，支持 base64 或 data:image/xxx;base64, 前缀；空则不传。
    face_image_base64: Optional[str] = Field(default=None, description="掌子面照片（base64，可选）")
    sketch_image_base64: Optional[str] = Field(default=None, description="地质素描图（base64，可选）")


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
        clearance=payload.params.clearance or "",
    )
    q = get_quantizer().quantize(geo)
    vec = q.to_list()

    # V0.0.2：图片（base64）按 3 种语义统一计算最终写入值。
    #   - 字段缺失（None）：保持历史（新建记录则保持 None）
    #   - 字段为 ""：清空图片
    #   - 字段为 base64 / data URI：落盘并使用新文件名
    # save_base64_image 仅对"非空字符串"做落盘，空/None 返回 None，
    # 所以空串需额外借原字段判断来区分 "清空" vs "未上传"。
    def _target_path(field_raw: str | None,
                     old_path: str | None,
                     saved_rel: str | None) -> str | None:
        if field_raw is None:
            return old_path
        if field_raw.strip() == "":
            return None
        return saved_rel

    face_saved = save_base64_image(payload.pile_no, payload.cycle_no, "face",
                                   payload.params.face_image_base64)
    sketch_saved = save_base64_image(payload.pile_no, payload.cycle_no, "sketch",
                                     payload.params.sketch_image_base64)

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
            code_clearance=q.clearance,
            rock_grade=payload.params.rock_grade,
            clearance=payload.params.clearance,
            geo_overview=payload.params.geo_overview,
            face_image_path=_target_path(payload.params.face_image_base64, None, face_saved),
            sketch_image_path=_target_path(payload.params.sketch_image_base64, None, sketch_saved),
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
        existing_geo.rock_grade = payload.params.rock_grade
        existing_geo.clearance = payload.params.clearance
        existing_geo.geo_overview = payload.params.geo_overview
        existing_geo.face_image_path = _target_path(
            payload.params.face_image_base64, existing_geo.face_image_path, face_saved)
        existing_geo.sketch_image_path = _target_path(
            payload.params.sketch_image_base64, existing_geo.sketch_image_path, sketch_saved)
        existing_geo.code_rc = q.rc
        existing_geo.code_rock_strength = q.rock_strength
        existing_geo.code_integrity = q.integrity
        existing_geo.code_structure_type = q.structure_type
        existing_geo.code_joint_combination = q.joint_combination
        existing_geo.code_groundwater = q.groundwater
        existing_geo.code_special = q.special
        existing_geo.code_clearance = q.clearance
        existing_geo.edited = False

    session.commit()

    return GeoParamAck(
        pile_no=payload.pile_no,
        cycle_no=payload.cycle_no,
        cycle_id=cycle_id,
        quantized=vec,
        received_at=datetime.now(timezone.utc),
    )


class ManualSaveAck(BaseModel):
    """手动保存围岩地质参数回执（不触发推理）。"""
    pile_no: str
    cycle_no: int
    cycle_id: int
    received_at: datetime
    quantized: list[int]
    saved: bool = True


# V0.0.3：把 manual 端点响应改为 HTML（HTMX 直接 innerHTML 即可，无须前端拼状态）。
# 这是一个最小模板字符串；保留英文/emoji 兜底，便于 screen reader 读。
_MANUAL_SAVE_OK_HTML = (
    '<span class="inline-flex items-center gap-1 text-[var(--sto-state-success)]">'
    '<i data-lucide="check-circle-2" class="w-3.5 h-3.5"></i>'
    '参数已保存：{pile} / 第 {cyc} 循环（量化码 {vec}）'
    '</span>'
)


@router.post("/geo-params/manual",
             status_code=status.HTTP_200_OK, tags=["geo"])
async def save_geo_params_manual(
    request: Request,
    pile_no: str = Form(...),
    cycle_no: int = Form(..., ge=1),
    geo_overview: str | None = Form(default=None),
    rock_grade: str | None = Form(default=None),
    clearance: str | None = Form(default=None),
    # V0.0.2：可选上传图片（与 /recommend 走同一条落盘链路）
    face_image: UploadFile | None = File(default=None),
    sketch_image: UploadFile | None = File(default=None),
    rc_mpa: float = Form(..., alias="Rc_Mpa"),
    rock_strength: str = Form(...),
    integrity: str = Form(...),
    structure_type: str = Form(...),
    joint_combination: str = Form(...),
    groundwater_state: str = Form(...),
    special: str = Form(...),
):
    """V0.0.3：手动保存围岩地质参数（不调用 6 个模型推理）。

    - 与 /recommend 共用同一组表单字段，确保"中栏 → 后端"序列化路径一致。
    - 图片与 /recommend 同一目录与命名规则。
    - 复用与 /recommend 相同的"空串转 None + _merge_image_path"语义。
    - 仅用于"用户填了一堆参数但暂不推理"的场景；之后用户点"支护参数推荐"会再次落盘。
    - 响应是 HTML 片段（HTMX 直接塞入 #save-params-status），不再返回 JSON。
    """
    # 1) 落盘图片（与 /recommend 一致：未选文件返回 None，表示不替换）
    face_rel = await save_upload_file(pile_no, cycle_no, "face", face_image)
    sketch_rel = await save_upload_file(pile_no, cycle_no, "sketch", sketch_image)

    # 2) 量化：仅用于回执展示与写 code_* 列，不进入推理
    geo = GeoParams(
        rc_mpa=rc_mpa, rock_strength=rock_strength, integrity=integrity,
        structure_type=structure_type, joint_combination=joint_combination,
        groundwater_state=groundwater_state, special=special,
        clearance=clearance or "",
    )
    q = get_quantizer().quantize(geo)
    vec = q.to_list()

    # 3) 空串归一化（与 _save_geo_edit 同语义）
    def _norm(s: str | None) -> str | None:
        if s is None:
            return None
        s2 = s.strip()
        return s2 if s2 else None
    geo_overview_n = _norm(geo_overview)
    rock_grade_n = _norm(rock_grade)
    clearance_n = _norm(clearance)

    # 4) 落盘：upsert CycleIndex + upsert GeoParamRecord（保留旧图 + 不覆盖历史 edited 标记）
    with Session(engine) as session:
        cycle = session.exec(
            select(CycleIndex).where(
                CycleIndex.pile_no == pile_no,
                CycleIndex.cycle_no == cycle_no,
            )
        ).first()
        if cycle is None:
            cycle = CycleIndex(pile_no=pile_no, cycle_no=cycle_no)
            session.add(cycle)
            session.flush()

        rec = session.exec(
            select(GeoParamRecord).where(
                GeoParamRecord.pile_no == pile_no,
                GeoParamRecord.cycle_no == cycle_no,
            )
        ).first()

        if rec is None:
            rec = GeoParamRecord(
                pile_no=pile_no, cycle_no=cycle_no,
                timestamp=datetime.now(timezone.utc),
                rc_mpa=rc_mpa, rock_strength=rock_strength,
                integrity=integrity, structure_type=structure_type,
                joint_combination=joint_combination,
                groundwater_state=groundwater_state, special=special,
                rock_grade=rock_grade_n, clearance=clearance_n,
                geo_overview=geo_overview_n,
                face_image_path=face_rel, sketch_image_path=sketch_rel,
                code_rc=q.rc, code_rock_strength=q.rock_strength,
                code_integrity=q.integrity, code_structure_type=q.structure_type,
                code_joint_combination=q.joint_combination,
                code_groundwater=q.groundwater, code_special=q.special,
                code_clearance=q.clearance,
                edited=True,  # 来自中栏手工编辑/保存
            )
            session.add(rec)
        else:
            rec.rc_mpa = rc_mpa
            rec.rock_strength = rock_strength
            rec.integrity = integrity
            rec.structure_type = structure_type
            rec.joint_combination = joint_combination
            rec.groundwater_state = groundwater_state
            rec.special = special
            rec.rock_grade = rock_grade_n
            rec.clearance = clearance_n
            rec.geo_overview = geo_overview_n
            # 与 /recommend 语义一致：None=未替换，保留旧；非 None=本次已落盘
            rec.face_image_path = face_rel if face_rel is not None else rec.face_image_path
            rec.sketch_image_path = sketch_rel if sketch_rel is not None else rec.sketch_image_path
            # 回填量化码（之前可能没值）
            rec.code_rc = q.rc
            rec.code_rock_strength = q.rock_strength
            rec.code_integrity = q.integrity
            rec.code_structure_type = q.structure_type
            rec.code_joint_combination = q.joint_combination
            rec.code_groundwater = q.groundwater
            rec.code_special = q.special
            rec.code_clearance = q.clearance
            rec.edited = True

        session.commit()

    # 5) 返回 HTML 片段（HTMX innerHTML 替换）
    from fastapi.responses import HTMLResponse
    html = _MANUAL_SAVE_OK_HTML.format(
        pile=pile_no, cyc=cycle_no, vec=",".join(str(x) for x in vec),
    )
    return HTMLResponse(content=html)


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
                           r.code_groundwater, r.code_special, r.code_clearance],
            }
            for r in rows
        ],
    }
