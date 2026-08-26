"""支护参数推荐接口。

按设计文档 3.3 节：用户点击"支护参数推荐"后，以中栏当前（含修改）参数
生成 7 维量化向量，送入 6 模型推理，码还原后渲染右栏。
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import HTMLResponse
from sqlmodel import Session, select

from app.core.db import engine
from app.core.decode import OUTPUT_KEYS, get_decoder
from app.core.inference import get_registry
from app.core.models import CycleIndex, GeoParamRecord, SupportResultRecord
from app.core.quantize import GeoParams, get_quantizer
from app.core.uploads import save_upload_file
from app.templates_render import render_support_results

router = APIRouter(tags=["recommend"])


def _merge_image_path(old_path: str | None, new_path: str | None) -> str | None:
    """表单未重传图片 → 保留旧值；重传（包括空 → 新传/新图替换/ 但 None 和 '' 在这里永远对应 未选文件）。

    当前仅当“用户选了文件并成功落盘”才会返回非 None。因此 new_path=None 一律按“不替换”处理。
    若以后要支持“清空图片”，可加显式字段再走这里扩展。
    """
    if new_path is not None:
        return new_path
    return old_path  # 旧值可能是 None（原本就没上传），也合法


def _save_geo_edit(pile_no: str, cycle_no: int,
                   rc_mpa: float, rock_strength: str, integrity: str,
                   structure_type: str, joint_combination: str,
                   groundwater_state: str, special: str,
                   rock_grade: str | None,
                   clearance: str | None,
                   geo_overview: str | None,
                   face_image_path: str | None,
                   sketch_image_path: str | None,
                   session: Session) -> GeoParamRecord:
    """将中栏编辑后的参数写回地质参数表（标记 edited=True）。

    若该桩号+循环无原记录，则按编辑值新建一条。
    - rock_grade: V0.0.3 新增围岩级别（Ⅰ~Ⅵ），允许为 None/空串
    - clearance: V0.0.3 新增建筑限界（自由文本），允许为 None/空串
    - geo_overview: V0.0.2 新增的自由文本概况，允许为 None/空串
    - face_image_path / sketch_image_path: V0.0.2 新增的已落盘文件名（相对 UPLOAD_DIR），
      None 表示本次提交**未替换图片**；_merge_image_path 已在调用方完成新旧合并。
    """
    # 空串转 None，避免 DB 里"空串 vs NULL"两态分化（页面回填时再统一判空即可）
    if geo_overview is not None and geo_overview.strip() == "":
        geo_overview = None
    if rock_grade is not None and rock_grade.strip() == "":
        rock_grade = None
    if clearance is not None and clearance.strip() == "":
        clearance = None

    record = session.exec(
        select(GeoParamRecord).where(
            GeoParamRecord.pile_no == pile_no,
            GeoParamRecord.cycle_no == cycle_no,
        )
    ).first()

    if record is None:
        record = GeoParamRecord(
            pile_no=pile_no, cycle_no=cycle_no,
            timestamp=datetime.now(timezone.utc),
            rc_mpa=rc_mpa, rock_strength=rock_strength,
            integrity=integrity, structure_type=structure_type,
            joint_combination=joint_combination,
            groundwater_state=groundwater_state, special=special,
            rock_grade=rock_grade,
            clearance=clearance,
            geo_overview=geo_overview,
            face_image_path=face_image_path,
            sketch_image_path=sketch_image_path,
            code_rc=0, code_rock_strength=0, code_integrity=0,
            code_structure_type=0, code_joint_combination=0,
            code_groundwater=0, code_special=0, code_clearance=0,
            edited=True,
        )
        session.add(record)
    else:
        record.rc_mpa = rc_mpa
        record.rock_strength = rock_strength
        record.integrity = integrity
        record.structure_type = structure_type
        record.joint_combination = joint_combination
        record.groundwater_state = groundwater_state
        record.special = special
        record.rock_grade = rock_grade
        record.clearance = clearance
        record.geo_overview = geo_overview
        # 本次若没重传文件，保持旧路径
        record.face_image_path = _merge_image_path(record.face_image_path, face_image_path)
        record.sketch_image_path = _merge_image_path(record.sketch_image_path, sketch_image_path)
        record.edited = True

    # 同步建/更新循环索引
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
    return record


@router.post("/recommend")
async def recommend(request: Request,
                    pile_no: str = Form(...),
                    cycle_no: int = Form(..., ge=1),
                    geo_overview: str | None = Form(default=None),
                    # V0.0.3：围岩级别（Ⅰ~Ⅵ，人工下拉）与建筑限界（自由文本）
                    rock_grade: str | None = Form(default=None),
                    clearance: str | None = Form(default=None),
                    # V0.0.2：两张可选上传图片（掌子面/地质素描）。模板 enctype=multipart/form-data。
                    face_image: UploadFile | None = File(default=None),
                    sketch_image: UploadFile | None = File(default=None),
                    rc_mpa: float = Form(..., alias="Rc_Mpa"),
                    rock_strength: str = Form(...),
                    integrity: str = Form(...),
                    structure_type: str = Form(...),
                    joint_combination: str = Form(...),
                    groundwater_state: str = Form(...),
                    special: str = Form(...),
                    # V0.0.14：可选工作面 id，推荐后右栏字段表单携带此上下文
                    face: int | None = Form(default=None)):
    """触发推理，返回右栏 HTML 片段（HTMX 替换右栏）。

    V0.0.2：表单提交类型改为 multipart（带两张图片）。
    V0.0.14：新增可选 face，推荐后右栏字段表单保存时保持工作面上下文。
    """
    # 图片落盘放在事务外：磁盘 I/O 不要跟 DB 事务耦合，也避免超时
    face_rel = await save_upload_file(pile_no, cycle_no, "face", face_image)
    sketch_rel = await save_upload_file(pile_no, cycle_no, "sketch", sketch_image)

    geo = GeoParams(
        rc_mpa=rc_mpa,
        rock_strength=rock_strength,
        integrity=integrity,
        structure_type=structure_type,
        joint_combination=joint_combination,
        groundwater_state=groundwater_state,
        special=special,
        clearance=clearance or "",
    )
    q = get_quantizer().quantize(geo)
    vec = q.to_list()

    # 推理
    registry = get_registry()
    codes = registry.predict_all(vec)

    # 解码
    decoder = get_decoder()
    result = decoder.decode_all(codes)

    # 持久化：先写回编辑后的地质参数，再写支护结果
    with Session(engine) as session:
        # _save_geo_edit 返回会话内的 GeoParamRecord，直接复用设量化码，避免再查一次
        rec = _save_geo_edit(
            pile_no=pile_no, cycle_no=cycle_no,
            rc_mpa=rc_mpa, rock_strength=rock_strength,
            integrity=integrity, structure_type=structure_type,
            joint_combination=joint_combination,
            groundwater_state=groundwater_state, special=special,
            rock_grade=rock_grade,
            clearance=clearance,
            geo_overview=geo_overview,
            face_image_path=face_rel,
            sketch_image_path=sketch_rel,
            session=session,
        )

        # 量化码回写到地质参数记录
        rec.code_rc = q.rc
        rec.code_rock_strength = q.rock_strength
        rec.code_integrity = q.integrity
        rec.code_structure_type = q.structure_type
        rec.code_joint_combination = q.joint_combination
        rec.code_groundwater = q.groundwater
        rec.code_special = q.special
        rec.code_clearance = q.clearance

        # 覆盖同循环的支护结果
        existing = session.exec(
            select(SupportResultRecord).where(
                SupportResultRecord.pile_no == pile_no,
                SupportResultRecord.cycle_no == cycle_no,
            )
        ).first()
        cfg = result.configs()
        cd = result.codes()

        if existing is None:
            record = SupportResultRecord(
                pile_no=pile_no, cycle_no=cycle_no, timestamp=datetime.now(timezone.utc),
                code_shotcrete=cd["shotcrete"], code_steel_mesh=cd["steel_mesh"],
                code_bolt=cd["bolt"], code_steel_arch=cd["steel_arch"],
                code_secondary_lining=cd["secondary_lining"],
                code_advanced_support=cd["advanced_support"],
                config_shotcrete=cfg["shotcrete"], config_steel_mesh=cfg["steel_mesh"],
                config_bolt=cfg["bolt"], config_steel_arch=cfg["steel_arch"],
                config_secondary_lining=cfg["secondary_lining"],
                config_advanced_support=cfg["advanced_support"],
                input_vector=q.to_str(),
            )
            session.add(record)
        else:
            existing.timestamp = datetime.now(timezone.utc)
            existing.code_shotcrete = cd["shotcrete"]
            existing.code_steel_mesh = cd["steel_mesh"]
            existing.code_bolt = cd["bolt"]
            existing.code_steel_arch = cd["steel_arch"]
            existing.code_secondary_lining = cd["secondary_lining"]
            existing.code_advanced_support = cd["advanced_support"]
            existing.config_shotcrete = cfg["shotcrete"]
            existing.config_steel_mesh = cfg["steel_mesh"]
            existing.config_bolt = cfg["bolt"]
            existing.config_steel_arch = cfg["steel_arch"]
            existing.config_secondary_lining = cfg["secondary_lining"]
            existing.config_advanced_support = cfg["advanced_support"]
            existing.input_vector = q.to_str()
        session.commit()

    # 渲染右栏片段
    return render_support_results(
        request=request,
        pile_no=pile_no,
        cycle_no=cycle_no,
        result=result,
        decoder=decoder,
        input_vector=vec,
        current_face_id=face,
    )


@router.get("/api/recommendations/{pile_no}/{cycle_no}", tags=["recommend"])
def get_recommendation(pile_no: str, cycle_no: int):
    """调试用：取出某循环的支护结果 JSON。"""
    with Session(engine) as session:
        rec = session.exec(
            select(SupportResultRecord).where(
                SupportResultRecord.pile_no == pile_no,
                SupportResultRecord.cycle_no == cycle_no,
            )
        ).first()
        if rec is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="该循环尚无推荐结果")
        return {
            "pile_no": rec.pile_no,
            "cycle_no": rec.cycle_no,
            "timestamp": rec.timestamp.isoformat() if rec.timestamp else None,
            "input_vector": rec.input_vector,
            "codes": {
                "shotcrete": rec.code_shotcrete,
                "steel_mesh": rec.code_steel_mesh,
                "bolt": rec.code_bolt,
                "steel_arch": rec.code_steel_arch,
                "secondary_lining": rec.code_secondary_lining,
                "advanced_support": rec.code_advanced_support,
            },
            "configs": {
                "shotcrete": rec.config_shotcrete,
                "steel_mesh": rec.config_steel_mesh,
                "bolt": rec.config_bolt,
                "steel_arch": rec.config_steel_arch,
                "secondary_lining": rec.config_secondary_lining,
                "advanced_support": rec.config_advanced_support,
            },
        }


# ===== V0.0.14：支护参数字段级编辑保存 =====

# 6 构件配置字符串到 DB 列的映射
_CONFIG_COL = {
    "shotcrete": "config_shotcrete",
    "steel_mesh": "config_steel_mesh",
    "bolt": "config_bolt",
    "steel_arch": "config_steel_arch",
    "secondary_lining": "config_secondary_lining",
    "advanced_support": "config_advanced_support",
}


@router.post("/api/support-result/update", tags=["recommend"])
async def update_support_fields(request: Request):
    """V0.0.15：一次保存全部构件的字段级修改。

    V0.0.14 实现单构件 `component:<field>=<value>` 的字段级编辑保存；
    V0.0.15 改为同一 form 提交所有构件字段，扫描 form 中所有 `构件:字段` 键，
    按构件分组，各自按码表 field_order 顺序用 `_` 拼接回 config，更新对应 config_<key>。
    下次打开时从最新 config 拆分回填 → 即"最后修改状态"。
    """
    form = await request.form()
    pile_no = (form.get("pile_no") or "").strip()
    cycle_no = int(form.get("cycle_no") or 0)
    face = form.get("face")
    face = int(face) if face and str(face).isdigit() else None
    if cycle_no < 1:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="无效循环编号")

    decoder = get_decoder()
    # 按构件分组收集字段值，键形如 "shotcrete:喷混标号"
    grouped: dict[str, dict[str, str]] = {}
    for k, v in form.items():
        if ":" in k:
            prefix, _, fname = k.partition(":")
            if prefix in _CONFIG_COL:
                grouped.setdefault(prefix, {})[fname] = v

    if not grouped:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="未提交任何构件的字段值")

    for component in grouped:
        if component not in _CONFIG_COL or not decoder.field_order(component):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail=f"构件 {component} 无 field_order")

    with Session(engine) as session:
        rec = session.exec(
            select(SupportResultRecord).where(
                SupportResultRecord.pile_no == pile_no,
                SupportResultRecord.cycle_no == cycle_no,
            )
        ).first()
        if rec is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="该循环尚无支护结果")
        cid = rec.id

        for component, values in grouped.items():
            order = decoder.field_order(component)
            old_config = getattr(rec, _CONFIG_COL[component]) or ""
            old_segments = old_config.split("_")
            new_segments = []
            for i, fname in enumerate(order):
                if fname in values:
                    new_segments.append(values[fname])
                else:
                    new_segments.append(old_segments[i] if i < len(old_segments) else "")
            setattr(rec, _CONFIG_COL[component], "_".join(new_segments))
        session.commit()

    redirect_to = f"/cycles/{cid}" + (f"?face={face}" if face is not None else "")
    return HTMLResponse(
        content='<div class="text-xs text-[var(--sto-primary)] font-medium">✓ 支护参数已保存</div>',
        headers={"HX-Redirect": redirect_to},
    )
