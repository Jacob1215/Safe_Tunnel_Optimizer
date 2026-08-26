"""页面路由：首页、循环联动、形象面貌页。"""

from __future__ import annotations

import re
from datetime import date

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlmodel import Session, func, select

from app.core.config import get_settings
from app.core.db import engine
from app.core.models import ConstructionPlanImage, CycleIndex, GeoParamRecord, ProjectOverview, SectionLog, SectionLogImage, SupportResultRecord, WorkingFace
from app.core.uploads import image_url
from app.templates_render import render_faces, render_index, render_support_results
from app.core.decode import SupportResult, get_decoder

router = APIRouter(tags=["pages"])


# V0.0.7：桩号解析辅助函数。
# 桩号格式：字母前缀 + 整数公里 + "+" + 整数米，例如 "K35+120"、"K36+020"。
# V0.0.11：前缀允许多字母（"ZK"/"YK" 等公路工程双字母前缀），([A-Za-z]? → [A-Za-z]*)
# 返回值：换算为"米"单位的浮点数（K35+120 → 35120.0），便于直接相减。
# 解析失败时返回 None，调用方应保留旧值不破坏数据。
_PILE_RE = re.compile(r"^\s*([A-Za-z]*)\s*(\d+)\s*\+\s*(\d+)\s*(?:\.\d+)?\s*$")


def parse_pile_meters(pile: str | None) -> float | None:
    """V0.0.7：把"K35+120"这类桩号字符串解析为"米"单位的数值。

    解析失败（格式不匹配、含非数字等）返回 None。
    不抛异常，保证工作面保存流程不被脏数据阻塞。
    """
    if not pile:
        return None
    m = _PILE_RE.match(pile)
    if not m:
        return None
    try:
        km = int(m.group(2))
        m_val = int(m.group(3))
    except (ValueError, IndexError):
        return None
    return float(km * 1000 + m_val)


def compute_cumulative_progress(current_pile: str | None, start_pile: str | None) -> float | None:
    """V0.0.7：按公式 |事实进度桩号 - 开工桩号| 计算累计进尺（m）。

    任一桩号缺失或解析失败时返回 None，调用方应保留 DB 中原值。
    """
    cur = parse_pile_meters(current_pile)
    start = parse_pile_meters(start_pile)
    if cur is None or start is None:
        return None
    return abs(cur - start)


def _pile_prefix(pile: str) -> str:
    """提取桩号前缀（"K35+120" → "K"），解析失败时兜底 "K"。"""
    m = _PILE_RE.match(pile or "")
    return (m.group(1) or "K") if m else "K"


def format_pile_meters(meters: float, prefix: str = "K") -> str:
    """把"米"数值格式化为桩号字符串（35123.6 → "K35+123.6"）。

    整数米不带小数位（35120.0 → "K35+120"），非整数保留 1 位小数。
    """
    km = int(meters // 1000)
    m_val = meters - km * 1000
    if abs(m_val - round(m_val)) < 1e-9:
        return f"{prefix}{km}+{int(round(m_val))}"
    return f"{prefix}{km}+{m_val:.1f}"


def derive_new_pile(current_pile: str | None, start_pile: str | None, delta_m: float) -> str | None:
    """V0.0.11：按今日进尺自动推导新事实进度桩号，保证工作面信息与进尺一致。

    方向规则：当前桩号 >= 开工桩号 → 正向推进（+delta）；否则反向推进（-delta）。
    这样累计进尺 = |新桩号 - 开工桩号| = 旧累计 + delta，与今日进尺严格一致。
    任一桩号缺失/解析失败或 delta 无效（<=0）时返回 None，调用方保留原桩号。
    """
    cur = parse_pile_meters(current_pile)
    start = parse_pile_meters(start_pile)
    if cur is None or start is None or delta_m is None or delta_m <= 0:
        return None
    new_m = cur + delta_m if cur >= start else cur - delta_m
    return format_pile_meters(new_m, _pile_prefix(current_pile or ""))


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
        # V0.0.3 新增：围岩级别 / 建筑限界（None 时在模板里按空串回填）
        "rock_grade": rec.rock_grade or "",
        "clearance": rec.clearance or "",
        # V0.0.2 新增：自由文本概况（None 时在模板里按空串回填）
        "geo_overview": rec.geo_overview or "",
        # V0.0.2 新增：掌子面照片/地质素描图可直接用 URL（None → 显示占位虚线框）
        "face_image_url": image_url(rec.face_image_path),
        "sketch_image_url": image_url(rec.sketch_image_path),
        "edited": rec.edited,
        "timestamp": rec.timestamp,
    }


def _component_field_segments(key: str, config: str) -> list[tuple[str, str]]:
    """V0.0.14：把某构件 config 字符串按码表 field_order 拆成 (字段名, 值) 列表。

    字段数少于分段数时多余段归到最后一个字段名；字段数多时分段不足补空串。
    供前端字段级编辑输入框回填。
    """
    decoder = get_decoder()
    order = decoder.field_order(key)
    segments = (config or "").split("_")
    if not order:
        return [("字段" + str(i), s) for i, s in enumerate(segments)]
    pairs = []
    for i, seg in enumerate(segments):
        fname = order[i] if i < len(order) else (order[-1] if order else f"字段{i}")
        pairs.append((fname, seg))
    # 若字段数多于分段数，补空值字段
    for i in range(len(segments), len(order)):
        pairs.append((order[i], ""))
    return pairs


def _serialize_support(rec: SupportResultRecord | None) -> dict | None:
    if rec is None:
        return None
    configs = {
        "shotcrete": rec.config_shotcrete,
        "steel_mesh": rec.config_steel_mesh,
        "bolt": rec.config_bolt,
        "steel_arch": rec.config_steel_arch,
        "secondary_lining": rec.config_secondary_lining,
        "advanced_support": rec.config_advanced_support,
    }
    return {
        "pile_no": rec.pile_no,
        "cycle_no": rec.cycle_no,
        "timestamp": rec.timestamp,
        "configs": configs,
        # V0.0.14：每个构件的 (字段名, 值) 列表，供字段级编辑表单
        "field_segments": {k: _component_field_segments(k, configs[k]) for k in configs},
        "codes": {
            "shotcrete": rec.code_shotcrete,
            "steel_mesh": rec.code_steel_mesh,
            "bolt": rec.code_bolt,
            "steel_arch": rec.code_steel_arch,
            "secondary_lining": rec.code_secondary_lining,
            "advanced_support": rec.code_advanced_support,
        },
    }


def _list_cycles(session: Session, face_id: int | None = None) -> list[dict]:
    """列出循环索引，最新在前。

    V0.0.4：可选按 working_face_id 筛选，使形象面貌页跳转后只看到该工作面下的循环。
    不传 face_id 时行为完全不变（向后兼容 V0.0.3 之前老调用）。
    """
    stmt = select(CycleIndex)
    if face_id is not None:
        stmt = stmt.where(CycleIndex.working_face_id == face_id)
    rows = session.exec(stmt.order_by(CycleIndex.id.desc()).limit(200)).all()
    return [
        {
            "id": r.id,
            "pile_no": r.pile_no,
            "cycle_no": r.cycle_no,
            "timestamp": r.timestamp,
            "working_face_id": r.working_face_id,
        }
        for r in rows
    ]


def _serialize_log(r, session: Session | None = None) -> dict:
    """V0.0.8：把 SectionLog 行序列化为模板可用的 dict。
    集中一处便于按需增减字段；"OK 标注 + 加载已填信息"都依赖这里。

    V0.0.9：saved_at 精确到秒；增加 image_path / image_url（兼容 None）。
    V0.0.11：增加 images[]（1:N 多图，按上传顺序）。
    """
    images: list[dict] = []
    if session is not None and r.id is not None:
        from app.core.models import SectionLogImage
        img_rows = session.exec(
            select(SectionLogImage)
            .where(SectionLogImage.log_id == r.id)
            .order_by(SectionLogImage.order_no.asc(), SectionLogImage.id.asc())
        ).all()
        images = [{"id": im.id, "url": image_url(im.rel_path)} for im in img_rows]
    return {
        "id": r.id,
        "log_date": r.log_date.isoformat() if r.log_date else "",
        "reporter": r.reporter,
        "reviewer": r.reviewer,
        "weather": r.weather,
        "progress_summary": r.progress_summary,
        "site_inspection": r.site_inspection,
        "site_acceptance": r.site_acceptance,
        "geological_logging": r.geological_logging,
        "design_doc": r.design_doc,
        "meetings": r.meetings,
        "quality_safety": r.quality_safety,
        "others": r.others,
        "suggestions": r.suggestions,
        "today_progress": r.today_progress,
        "face_id": r.face_id,
        "updated_pile_no": r.updated_pile_no,
        # V0.0.9：精确到秒（V0.0.8 用 %H:%M，会被需求"精确到时分秒"否决）
        "saved_at": r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
        # V0.0.9：形象图片（兼容旧字段）
        "image_path": r.image_path,
        "image_url": image_url(r.image_path),
        # V0.0.11：多图列表（每条设代日志对应 0~N 张图）
        "images": images,
    }


@router.get("/")
def faces_index(request: Request):
    """V0.0.5 门户页面：直接渲染隧道工程形象面貌页。

    V0.0.4 之前 `/` 是 STO 工作台；V0.0.5 调整为门户。
    """
    with Session(engine) as session:
        faces = session.exec(
            select(WorkingFace).order_by(WorkingFace.id.asc())
        ).all()

        # 每个工作面的循环数（V0.0.4 仅用于卡片 KPI 展示，性能非关键）
        cycle_counts: dict[int, int] = {}
        for f in faces:
            n = session.exec(
                select(func.count(CycleIndex.id)).where(
                    CycleIndex.working_face_id == f.id
                )
            ).one()
            cycle_counts[f.id] = int(n)

        # 每个工作面的最近 10 条循环（用于卡片底部折叠明细头）
        face_recent: dict[int, list[dict]] = {}
        for f in faces:
            recent = session.exec(
                select(CycleIndex)
                .where(CycleIndex.working_face_id == f.id)
                .order_by(CycleIndex.id.desc())
                .limit(10)
            ).all()
            face_recent[f.id] = [
                {
                    "id": r.id,
                    "pile_no": r.pile_no,
                    "cycle_no": r.cycle_no,
                    "timestamp": r.timestamp,
                }
                for r in recent
            ]

        # V0.0.6 BUG FIX：每个标段最近 5 条设代日志，供历史列表展示
        from app.core.models import SectionLog
        section_names = ["土建Ⅰ标", "土建Ⅱ标"]
        recent_logs: dict[str, list[dict]] = {s: [] for s in section_names}
        recent_logs["其他"] = []
        # V0.0.8：同时收集每个标段全部历史日志，供"日期 OK 标注 + 加载已填信息"使用
        all_logs: dict[str, list[dict]] = {s: [] for s in section_names}
        all_logs["其他"] = []
        # V0.0.8：每个标段的"最后保存的日期和人员"
        last_saved: dict[str, dict] = {}
        for s_name in section_names:
            # V0.0.9 BUG FIX：原 V0.0.8 用 (log_date DESC, id DESC) 排序，同日多次更新会被排在
            # 旧日期之后但不会被认为"最新保存"。需求"按时间排序展示"→ 改为按 created_at DESC。
            rows = session.exec(
                select(SectionLog)
                .where(SectionLog.section == s_name)
                .order_by(SectionLog.created_at.desc(), SectionLog.id.desc())
            ).all()
            serialized = [_serialize_log(r, session) for r in rows]
            all_logs[s_name] = serialized
            # V0.0.9：近期栏目仅展示"最近填报的 5 天"。
            # (section, log_date) 在 V0.0.8 已建唯一索引 → 同标段不存在同日多份，
            # 所以 serialized[:5] 天然是"最近 5 个不同日期"。
            recent_logs[s_name] = serialized[:5]
            if serialized:
                head = serialized[0]
                last_saved[s_name] = {
                    "log_date": head["log_date"],
                    "reporter": head["reporter"] or "—",
                    "reviewer": head["reviewer"] or "—",
                    "saved_at": head["saved_at"],
                }
        # 兜底：其他分组
        other_rows = session.exec(
            select(SectionLog)
            .where(SectionLog.section.notin_(section_names))
            .order_by(SectionLog.created_at.desc(), SectionLog.id.desc())
        ).all()
        if other_rows:
            other_serialized = [_serialize_log(r, session) for r in other_rows]
            all_logs["其他"] = other_serialized
            recent_logs["其他"] = other_serialized[:5]
            if "其他" not in last_saved and other_serialized:
                head = other_serialized[0]
                last_saved["其他"] = {
                    "log_date": head["log_date"],
                    "reporter": head["reporter"] or "—",
                    "reviewer": head["reviewer"] or "—",
                    "saved_at": head["saved_at"],
                }

    # V0.0.7：构造"标段 → 工作面列表"的映射，供设代日志表单的"对应工作面"下拉框使用
    grouped = _group_by_section(faces)
    section_faces: dict[str, list[dict]] = {}
    for s_name, items in grouped:
        section_faces[s_name] = [
            {
                "id": f.id,
                "name": f.name,
                # V0.0.10：模板需要 initial value（之前用 current_pile_no 作为唯一桩号，扩展为也带 today_progress）
                "pile_no": f.current_pile_no,
                "actual_pile_no": f.current_pile_no,
                "today_progress": f.today_progress,
            } for f in items
        ]

    # V0.0.12：查询最新施工方案图（全局单图，id 最大即最新）
    with Session(engine) as session:
        plan_img = session.exec(
            select(ConstructionPlanImage).order_by(ConstructionPlanImage.id.desc())
        ).first()
        construction_plan_image = (
            {"id": plan_img.id, "url": image_url(plan_img.rel_path), "rel_path": plan_img.rel_path}
            if plan_img else None
        )

    # V0.0.13：查询工程概况（全局单条）
    with Session(engine) as session:
        overview = session.exec(
            select(ProjectOverview).order_by(ProjectOverview.id.desc())
        ).first()
        project_overview = overview.content if overview else ""

    return render_faces(
        request=request,
        faces=faces,
        cycle_counts=cycle_counts,
        face_recent=face_recent,
        sections=grouped,
        recent_logs=recent_logs,
        # V0.0.7：把标段-工作面映射传给模板
        section_faces=section_faces,
        # V0.0.8：标段全部历史日志（用于"日期 OK 标注 + 加载已填信息"）
        all_logs=all_logs,
        # V0.0.8：每个标段"最后保存的日期和人员"
        last_saved=last_saved,
        # V0.0.12：施工方案图
        construction_plan_image=construction_plan_image,
        # V0.0.13：工程概况
        project_overview=project_overview,
    )


def _group_by_section(faces: list[WorkingFace]) -> list[tuple[str, list[WorkingFace]]]:
    """V0.0.6：按 section 字段把工作面分组。

    顺序：土建Ⅰ标 → 土建Ⅱ标 → 其他（section 为 NULL 的工作面兜底）。
    每组内的顺序保持输入顺序（即 DB id 升序）。
    """
    buckets: dict[str, list[WorkingFace]] = {
        "土建Ⅰ标": [],
        "土建Ⅱ标": [],
    }
    others: list[WorkingFace] = []
    for f in faces:
        if f.section in ("土建Ⅰ标", "土建Ⅱ标"):
            buckets[f.section].append(f)
        else:
            others.append(f)
    sections: list[tuple[str, list[WorkingFace]]] = [
        ("土建Ⅰ标", buckets["土建Ⅰ标"]),
        ("土建Ⅱ标", buckets["土建Ⅱ标"]),
    ]
    if others:
        sections.append(("其他", others))
    return sections


# V0.0.6：保存工作面字段（HTMX 表单提交，返回 OOB 片段）
_WORKING_FACE_SAVE_OK_HTML = """
<div class="text-xs text-[var(--sto-primary)] font-medium">✓ 已保存</div>
""".strip()


@router.post("/api/working-face/{face_id}", status_code=status.HTTP_200_OK, tags=["pages"])
async def save_working_face(face_id: int, request: Request):
    """V0.0.6：保存工作面字段（来自形象面貌页编辑表单）。

    V0.0.7：新增 start_pile_no 字段；按公式 |事实进度桩号 - 开工桩号| 重算累计进尺，
    解析失败时回退使用表单提交的累计进尺（向后兼容）。

    V0.0.10 BUG FIX：之前签名把 section 和 cumulative_progress 声明为 `Form(...)`（必填），
    但前端工作面编辑行的 input.edit-input 不含这两个字段（cumulative_progress 早就是
    "按公式自动计算"的只读派生值）→ FastAPI 校验失败 422 → 前端 fetch 走 catch 报
    "网络错误"/"保存失败"。改为接收原始 multipart，按需读取，缺省走 V0.0.7 的公式。
    """
    form = await request.form()

    def _s(k: str, default: str = "") -> str:
        v = form.get(k)
        if v is None:
            return default
        try:
            return str(v).strip()
        except Exception:
            return default

    def _f(k: str, default: float | None = None) -> float | None:
        v = form.get(k)
        if v is None or v == "":
            return default
        try:
            return float(v)
        except (TypeError, ValueError):
            return default

    name = _s("name")
    if not name:
        raise HTTPException(status_code=400, detail="工作面名称必填")
    # V0.0.10 BUG FIX（"土建Ⅰ标工作面突然没了"）：前端工作面编辑行只有 6 个
    # input.edit-input（name / construction_method / clearance / current_pile_no /
    # start_pile_no / today_progress），**没有 section 字段**。如果直接 `face.section = section or None`，
    # section="" → face.section=None → 工作面从"土建Ⅰ标/Ⅱ标"分组中消失，归到"其他"或被过滤。
    # 修法：section 仅在显式提交时才更新（PATCH 语义），未提交时保持 DB 原值。
    section = _s("section")
    construction_method = _s("construction_method")
    clearance = _s("clearance")
    current_pile_no = _s("current_pile_no")
    start_pile_no = _s("start_pile_no")
    today_progress = _f("today_progress", 0.0) or 0.0
    cumulative_progress = _f("cumulative_progress")  # None 表示按公式计算

    with Session(engine) as session:
        face = session.get(WorkingFace, face_id)
        if face is None:
            raise HTTPException(status_code=404, detail="工作面不存在")
        face.name = name
        if section:
            face.section = section
        # else: 保持原 section 不变（PATCH 语义）
        face.construction_method = construction_method
        face.clearance = clearance
        face.current_pile_no = current_pile_no
        # V0.0.7：开工桩号保存（可空字符串 → None）
        face.start_pile_no = (start_pile_no or None)
        face.today_progress = today_progress
        # V0.0.7：累计进尺按公式重算，公式失败时保留表单值（向后兼容）
        computed = compute_cumulative_progress(face.current_pile_no, face.start_pile_no)
        face.cumulative_progress = computed if computed is not None else (cumulative_progress if cumulative_progress is not None else 0.0)
        from datetime import datetime, timezone
        face.updated_at = datetime.now(timezone.utc)
        session.add(face)
        session.commit()
    # V0.0.11 BUG FIX：编辑工作面保存后，原实现只返回 ✓ 已保存 片段，
    # 浏览器不会刷新页面，导致"累计进尺"虽然 DB 已重算，界面却仍显示旧值。
    # 改为带 HX-Redirect 头，让 HTMX 整页跳转回 /，工作面行 UI 自动同步最新累计进尺。
    return HTMLResponse(
        content=_WORKING_FACE_SAVE_OK_HTML,
        headers={"HX-Redirect": "/"},
    )


# V0.0.6：保存设代日志（HTMX 表单提交）
_SECTION_LOG_SAVE_OK_HTML = """
<div class="text-xs text-[var(--sto-primary)] font-medium">✓ 已保存设代日志</div>
""".strip()


@router.post("/api/section-log", status_code=status.HTTP_200_OK, tags=["pages"])
async def save_section_log(request: Request):
    """V0.0.6：保存设代日志。日期格式 YYYY-MM-DD。

    V0.0.7：保存后联动该标段下选定工作面（face_id > 0 时）：
      - 更新工作面的 today_progress
      - 若 updated_pile_no 非空，更新工作面的 current_pile_no
      - 按公式 |current - start| 重算工作面 cumulative_progress
    保存成功后通过 HX-Redirect 头让前端整页刷新（工作面行 UI 自动同步）。

    V0.0.8：业务约定"一个标段只有一份设代日志"——同一 (section, log_date) 视为
    同一份日志的"修改"而非"新增"。在 (section, log_date) 唯一索引保证下，
    upsert 行为：找到就更新该条，找不到则新增；不再每次都 append。

    V0.0.10：改为接收原始 multipart（`await request.form()`），不依赖 FastAPI 自动按表单字段
    绑定。原因是：一份日志下需要为该标段下**每个工作面各 2 个字段**（face_progress_{id}、
    face_pile_{id}），动态字段数量无法在签名里枚举；显式 form() 解析可拿到全部 multi_items()。
    行为：
      - 解析 section / log_date / 8 个文本字段
      - 解析所有以 "face_progress_<fid>" 开头的数字（今日进尺，m）
      - 解析所有以 "face_pile_<fid>" 开头的文本（新事实进度桩号）
      - 逐个 face_id 找到对应 WorkingFace，**按工作面分别**更新 today_progress /
        current_pile_no / cumulative_progress
    """
    form = await request.form()
    section = (form.get("section") or "").strip()
    log_date_raw = (form.get("log_date") or "").strip()
    if not section or not log_date_raw:
        raise HTTPException(status_code=400, detail="标段与日期必填")
    try:
        d = date.fromisoformat(log_date_raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="日期格式应为 YYYY-MM-DD")

    # 解析所有工作面维度的字段（face_progress_<id>, face_pile_<id>）
    face_progress: dict[int, float] = {}
    face_pile: dict[int, str] = {}
    # V0.0.10 兼容：旧的单行 face_id + today_progress + updated_pile_no 仍能解析一次
    legacy_face_id_raw = form.get("face_id")
    legacy_today_raw = form.get("today_progress")
    legacy_pile_raw = form.get("updated_pile_no")
    for key, val in form.multi_items():
        if not isinstance(key, str):
            continue
        if key.startswith("face_progress_"):
            fid_str = key[len("face_progress_"):]
            try:
                fid = int(fid_str)
            except ValueError:
                continue
            try:
                face_progress[fid] = float(val) if val not in (None, "") else 0.0
            except (TypeError, ValueError):
                face_progress[fid] = 0.0
        elif key.startswith("face_pile_"):
            fid_str = key[len("face_pile_"):]
            try:
                fid = int(fid_str)
            except ValueError:
                continue
            if val:
                face_pile[fid] = str(val).strip()

    # 兼容旧字段：仅当用户仍用单行联动时，按 face_id 写入一次
    if not face_progress and legacy_face_id_raw not in (None, ""):
        try:
            lfid = int(legacy_face_id_raw)
            if lfid > 0:
                try:
                    face_progress[lfid] = float(legacy_today_raw or 0.0)
                except (TypeError, ValueError):
                    face_progress[lfid] = 0.0
                if legacy_pile_raw:
                    face_pile[lfid] = str(legacy_pile_raw).strip()
        except ValueError:
            pass

    with Session(engine) as session:
        # V0.0.10：先按 face_id 逐个联动到工作面（每行填报独立命中一个工作面）
        linked_face_names: list[str] = []
        for fid, progress in face_progress.items():
            face = session.get(WorkingFace, fid)
            if face is None:
                continue
            face.today_progress = float(progress or 0.0)
            # V0.0.11：新桩号优先用用户显式填写的值；未改（或留空）时按今日进尺
            # 自动推进桩号，保证"事实进度桩号 / 累计进尺"与今日进尺保持一致。
            explicit_pile = face_pile.get(fid)
            if explicit_pile and explicit_pile != (face.current_pile_no or ""):
                face.current_pile_no = explicit_pile
            else:
                derived = derive_new_pile(face.current_pile_no, face.start_pile_no, face.today_progress)
                if derived is not None:
                    face.current_pile_no = derived
            computed = compute_cumulative_progress(face.current_pile_no, face.start_pile_no)
            if computed is not None:
                face.cumulative_progress = computed
            from datetime import datetime, timezone
            face.updated_at = datetime.now(timezone.utc)
            session.add(face)
            linked_face_names.append(face.name)

        # V0.0.8：upsert —— 同 (section, log_date) 视为同一份日志的更新
        existing = session.exec(
            select(SectionLog).where(
                SectionLog.section == section,
                SectionLog.log_date == d,
            )
        ).first()
        if existing is not None:
            rec = existing
        else:
            rec = SectionLog(section=section, log_date=d)

        def _s(k: str) -> str:
            v = form.get(k)
            return (str(v).strip() if v is not None else "")

        rec.reporter = _s("reporter")
        rec.reviewer = _s("reviewer")
        rec.weather = _s("weather")
        rec.progress_summary = _s("progress_summary")
        rec.site_inspection = _s("site_inspection")
        rec.site_acceptance = _s("site_acceptance")
        rec.geological_logging = _s("geological_logging")
        rec.design_doc = _s("design_doc")
        rec.meetings = _s("meetings")
        rec.quality_safety = _s("quality_safety")
        rec.others = _s("others")
        rec.suggestions = _s("suggestions")
        # V0.0.10：今天日志的 today_progress 取该标段下所有工作面进尺之和（作为总览记录）
        rec.today_progress = float(sum(face_progress.values()) or 0.0)
        # 兼容：face_id 取第一个；updated_pile_no 留 None
        # V0.0.11 BUG FIX：用户没填任何工作面进尺时 first_fid=None，若 DB 层
        # face_id 是 NOT NULL（旧 schema 升级前）会抛 IntegrityError → 500。
        # 改为仅在 first_fid 非 None 时写入。
        first_fid = next(iter(face_progress), None)
        if first_fid is not None:
            rec.face_id = first_fid
        rec.updated_pile_no = None
        session.add(rec)
        session.commit()
        session.refresh(rec)

    # 整页刷新，让工作面行 UI 同步显示新的进尺/桩号/累计进尺
    return HTMLResponse(
        content=_SECTION_LOG_SAVE_OK_HTML,
        headers={"HX-Redirect": "/"},
    )


@router.get("/api/section-log", tags=["pages"])
def get_section_log(
    section: str = Query(..., description="标段名"),
    log_date: str = Query(..., description="日期 YYYY-MM-DD"),
):
    """V0.0.8：拉取某标段某日期的已保存日志，用于前端"选择已有日期后加载已填信息"。

    返回 JSON：存在则返回序列化日志；不存在则 404，前端走"空白表单"分支。
    """
    try:
        d = date.fromisoformat(log_date)
    except ValueError:
        raise HTTPException(status_code=400, detail="日期格式应为 YYYY-MM-DD")
    with Session(engine) as session:
        rec = session.exec(
            select(SectionLog).where(
                SectionLog.section == section.strip(),
                SectionLog.log_date == d,
            )
        ).first()
        if rec is None:
            raise HTTPException(status_code=404, detail="该日期暂无日志")
        return _serialize_log(rec, session)


@router.post("/api/section-log/{log_id}/images", tags=["pages"])
async def upload_section_log_images(
    log_id: int,
    images: list[UploadFile] = File(..., description="设代日志形象图片（支持一次多张）"),
):
    """V0.0.11：上传一条设代日志的**多张**形象图片（追加式，不替换旧图）。

    文件名约定：{section_safe}_{YYYYMMDD}_photo_{seq:02d}.<ext>，seq 为该日已有图数+1。
    落 upload_dir；每张图在 SectionLogImage 表中独立一行；与 SectionLog.image_path
    旧字段解耦（V0.0.9 旧字段保留为历史兼容，新上传不再写它）。
    成功返回该条日志的 JSON（包含 images[] 列表），便于前端就地刷新缩略图网格。
    """
    from app.core.models import SectionLogImage
    from app.core.uploads import _pick_suffix, _safe, _size_check

    if not images:
        raise HTTPException(status_code=400, detail="未收到图片文件")

    with Session(engine) as session:
        rec = session.get(SectionLog, log_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="设代日志不存在")
        settings = get_settings()
        upload_dir = settings.upload_dir_abs
        date_key = rec.log_date.strftime("%Y%m%d")
        # 已有图数 → 起始 seq
        existing_count = session.exec(
            select(func.count(SectionLogImage.id)).where(SectionLogImage.log_id == log_id)
        ).one()
        seq_start = int(existing_count) + 1

        new_rel_paths: list[str] = []
        for idx, image in enumerate(images, start=seq_start):
            if image is None or not (image.filename or "").strip():
                continue
            data = await image.read()
            if not data:
                continue
            _size_check(settings, len(data))
            suffix = _pick_suffix(settings, image.filename, head=data[:16])
            rel = f"{_safe(rec.section)}_{date_key}_photo_{idx:02d}{suffix}"
            (upload_dir / rel).write_bytes(data)
            session.add(SectionLogImage(
                log_id=log_id,
                rel_path=rel,
                order_no=idx,
            ))
            new_rel_paths.append(rel)
        session.commit()
        session.refresh(rec)
        return _serialize_log(rec, session)


@router.delete("/api/section-log/image/{image_id}", tags=["pages"])
def delete_section_log_image(image_id: int):
    """V0.0.11：删除一张设代日志形象图片（同时移除磁盘文件 + DB 行）。

    返回 {ok: true, remaining: int}，便于前端判断是否要切回"暂无图片"占位。
    """
    from app.core.models import SectionLogImage
    with Session(engine) as session:
        img = session.get(SectionLogImage, image_id)
        if img is None:
            raise HTTPException(status_code=404, detail="图片不存在")
        # 磁盘文件
        try:
            settings = get_settings()
            f = settings.upload_dir_abs / img.rel_path
            if f.exists():
                f.unlink()
        except OSError:
            pass
        session.delete(img)
        session.commit()
        remaining = session.exec(
            select(func.count(SectionLogImage.id)).where(SectionLogImage.log_id == img.log_id)
        ).one()
        return {"ok": True, "remaining": int(remaining), "log_id": img.log_id}


# 保留 V0.0.9 的旧端点为别名（前端旧 JS 仍能 POST 单张图，自动转发到多图端点）
@router.post("/api/section-log/{log_id}/image", tags=["pages"])
async def upload_section_log_image_legacy(
    log_id: int,
    image: UploadFile = File(..., description="设代日志形象图片（单张）"),
):
    """V0.0.9 旧端点的别名：转发到 V0.0.11 的多图端点，保证旧 JS 不 404。"""
    return await upload_section_log_images(log_id, [image])


@router.get("/api/section-log/export", tags=["pages"])
def export_section_log_markdown(
    section: str = Query(..., description="标段名"),
    days: int = Query(default=30, ge=1, le=365, description="导出最近 N 天的日志"),
):
    """V0.0.9：把某标段最近 N 天的设代日志导出为 markdown 文档，
    同时把每条日志的形象图片按 `images/YYYY-MM-DD.<ext>` 命名，**与 .md 一同打包成 zip 下载**。

    需求原文："输出为 markdown 格式文档，展示设代日志的所有信息，
              图片按照日期名称另存为一并导出到一个文件夹"
    """
    import io
    import zipfile
    from datetime import timedelta
    from app.core.models import SectionLogImage

    settings = get_settings()
    cutoff = date.today() - timedelta(days=days)
    with Session(engine) as session:
        rows = session.exec(
            select(SectionLog)
            .where(SectionLog.section == section.strip(), SectionLog.log_date >= cutoff)
            .order_by(SectionLog.log_date.asc(), SectionLog.id.asc())
        ).all()
        # V0.0.11：一次性预取所有图片（避免 N+1 查询）
        log_ids = [r.id for r in rows]
        img_by_log: dict[int, list[SectionLogImage]] = {}
        if log_ids:
            for im in session.exec(
                select(SectionLogImage)
                .where(SectionLogImage.log_id.in_(log_ids))
                .order_by(SectionLogImage.log_id.asc(), SectionLogImage.order_no.asc(), SectionLogImage.id.asc())
            ).all():
                img_by_log.setdefault(im.log_id, []).append(im)

    if not rows:
        raise HTTPException(status_code=404, detail=f"{section} 最近 {days} 天暂无日志")

    md_lines: list[str] = [f"# {section} · 设代日志（最近 {days} 天）", ""]
    md_lines.append(f"导出时间：{date.today().isoformat()}  范围：{cutoff.isoformat()} ~ {date.today().isoformat()}")
    md_lines.append("")

    upload_dir = settings.upload_dir_abs

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for r in rows:
            md_lines.append(f"## {r.log_date.isoformat()}")
            md_lines.append("")
            md_lines.append(f"- 填报人：{r.reporter or '—'}")
            md_lines.append(f"- 审核人：{r.reviewer or '—'}")
            md_lines.append(f"- 最后保存时间：{r.created_at.strftime('%Y-%m-%d %H:%M:%S')}")
            if r.face_id:
                md_lines.append(f"- 关联工作面 ID：{r.face_id}")
            if r.today_progress:
                md_lines.append(f"- 今日进尺：{r.today_progress:.1f} m")
            if r.updated_pile_no:
                md_lines.append(f"- 新事实进度桩号：{r.updated_pile_no}")
            md_lines.append("")

            # 1. 天气情况
            md_lines.append("### 1、天气情况")
            md_lines.append(r.weather or "（无）")
            md_lines.append("")
            # 2. 工程进展简况
            md_lines.append("### 2、工程进展简况")
            md_lines.append(r.progress_summary or "（无）")
            md_lines.append("")
            # 3.1 ~ 3.4
            md_lines.append("### 3.1 现场检查")
            md_lines.append(r.site_inspection or "（无）")
            md_lines.append("")
            md_lines.append("### 3.2 现场验收")
            md_lines.append(r.site_acceptance or "（无）")
            md_lines.append("")
            md_lines.append("### 3.3 地质现场编录及预报")
            md_lines.append(r.geological_logging or "（无）")
            md_lines.append("")
            md_lines.append("### 3.4 设计文件编制")
            md_lines.append(r.design_doc or "（无）")
            md_lines.append("")
            # 4. 会议情况
            md_lines.append("### 4、会议情况")
            md_lines.append(r.meetings or "（无）")
            md_lines.append("")
            # 5. 质量
            md_lines.append("### 5、质量安全问题及处理")
            md_lines.append(r.quality_safety or "（无）")
            md_lines.append("")
            # 7. 其他
            md_lines.append("### 7、其他情况")
            md_lines.append(r.others or "（无）")
            md_lines.append("")
            # 8. 设代建议
            md_lines.append("### 8、设代建议")
            md_lines.append(r.suggestions or "（无）")
            md_lines.append("")
            # 9. 形象图片（V0.0.11：1:N 多图，按 images/YYYY-MM-DD/<n>.<ext> 命名）
            imgs = img_by_log.get(r.id, [])
            # V0.0.9 兼容：如果 SectionLog.image_path 旧字段还有值且新表里没收录，也带上
            if r.image_path and not imgs:
                imgs = [type("_L", (), {"rel_path": r.image_path})()]
            if imgs:
                md_lines.append("### 9、形象图片")
                md_lines.append("")
                for idx, im in enumerate(imgs, start=1):
                    src = upload_dir / im.rel_path
                    if not src.exists():
                        continue
                    ext = src.suffix
                    new_name = f"{idx:02d}{ext}"
                    arcname = f"images/{r.log_date.isoformat()}/{new_name}"
                    zf.write(src, arcname=arcname)
                    md_lines.append(f"![{r.log_date.isoformat()} 形象图{idx}]({arcname})")
                md_lines.append("")
            md_lines.append("---")
            md_lines.append("")

        zf.writestr(f"{section}_设代日志_{date.today().isoformat()}.md", "\n".join(md_lines))

    buf.seek(0)
    # V0.0.9 BUG FIX：之前用 HTMLResponse(content=bytes, media_type="application/zip")
    # 会让 Starlette 把 bytes 强行按 HTML/文本解析 → 遇到 zip 里的 \x00 等不可解码字节
    # → UnicodeDecodeError → 500 Internal Server Error。改用纯 Response 传二进制。
    # filename 含中文 "设代日志"，按 RFC 5987 用 filename*=UTF-8''<percent-encoded>
    # 双写法（ASCII fallback + RFC 5987）兼容老浏览器。
    from urllib.parse import quote
    raw_name = f"{section}_设代日志_{date.today().isoformat()}.zip"
    fallback = raw_name.encode("ascii", "replace").decode("ascii").replace("?", "_")
    encoded = quote(raw_name, safe="")
    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{fallback}"; '
                f"filename*=UTF-8''{encoded}"
            ),
        },
    )


@router.get("/workbench")
def index(request: Request, face: int | None = Query(default=None, alias="face")):
    """V0.0.5 STO 工作台：原 `/` 路由。

    - 默认载入最新循环。
    - 若无任何循环数据，展示空态。
    - 可选 `?face=<id>` 来自形象面貌页跳转，按工作面筛选左栏循环列表；
      同时顶部状态栏展示当前工作面。
    """
    with Session(engine) as session:
        cycles = _list_cycles(session, face_id=face)
        geo = None
        support = None
        pile_no = None
        cycle_no = None
        current_face = None
        if face is not None:
            current_face = session.get(WorkingFace, face)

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
        current_face=current_face,
        # V0.0.14：传给模板，保持循环链接/新增循环的工作面上下文
        current_face_id=face,
    )


@router.post("/cycles")
def create_cycle(
    pile_no: str = Form(...),
    cycle_no: int = Form(..., ge=1),
    working_face_id: int | None = Form(default=None),
):
    """V0.0.3：新增开挖循环（桩号 + 循环编号），upsert 后跳转到该循环。

    V0.0.4：可选 working_face_id（形象面貌页跳转时带过来），回填到循环行便于筛选。
    同名同循环已存在则复用（不重复建索引），随后 303 跳转到 /cycles/{id} 整页加载。
    """
    pile_no = pile_no.strip()
    if not pile_no:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="桩号不能为空")

    with Session(engine) as session:
        existing = session.exec(
            select(CycleIndex).where(
                CycleIndex.pile_no == pile_no,
                CycleIndex.cycle_no == cycle_no,
            )
        ).first()
        if existing is None:
            cycle = CycleIndex(
                pile_no=pile_no,
                cycle_no=cycle_no,
                working_face_id=working_face_id,
            )
            session.add(cycle)
            session.commit()
            session.refresh(cycle)
            cid = cycle.id  # type: ignore[assignment]
        else:
            # V0.0.4：若历史循环 working_face_id 为空但本次表单带过来了，补回填
            if existing.working_face_id is None and working_face_id is not None:
                existing.working_face_id = working_face_id
                session.add(existing)
                session.commit()
            cid = existing.id  # type: ignore[assignment]

    # V0.0.14：重定向保留工作面上下文，确保循环切换后仍是该工作面的开挖循环列表
    if working_face_id is not None:
        return RedirectResponse(f"/cycles/{cid}?face={working_face_id}",
                                status_code=status.HTTP_303_SEE_OTHER)
    return RedirectResponse(f"/cycles/{cid}", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/cycles/{cycle_id}")
def select_cycle(cycle_id: int, request: Request,
                 face: int | None = Query(default=None, alias="face")):
    """切换循环：渲染整页（V0.0.1 简化：返回整页 HTML，HTMX 替换 main）。

    V0.0.14：携带 face 参数；循环列表始终按当前工作面过滤，
    切换循环后仍停留在该工作面的开挖循环视图。
    """
    with Session(engine) as session:
        target = session.get(CycleIndex, cycle_id)
        if target is None:
            return render_index(
                request=request,
                cycles=_list_cycles(session, face_id=face),
                geo_record=None, support_record=None,
                current_face_id=face,
            )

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
        cycles = _list_cycles(session, face_id=face)

    return render_index(
        request=request,
        pile_no=pile_no,
        cycle_no=cycle_no,
        cycles=cycles,
        geo_record=_serialize_geo(geo_rec),
        support_record=_serialize_support(support_rec),
        current_face_id=face,
    )


@router.delete("/cycles/{cycle_id}", tags=["pages"])
def delete_cycle(cycle_id: int, request: Request,
                 face: int | None = Query(default=None, alias="face")):
    """V0.0.14：删除开挖循环及其关联的围岩参数与支护结果。

    删除后 303 重定向回该工作面工作台，保持工作面上下文。
    """
    with Session(engine) as session:
        target = session.get(CycleIndex, cycle_id)
        if target is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="循环不存在")
        pile_no = target.pile_no
        cycle_no = target.cycle_no
        # 删除关联围岩参数
        for g in session.exec(
            select(GeoParamRecord).where(
                GeoParamRecord.pile_no == pile_no,
                GeoParamRecord.cycle_no == cycle_no,
            )
        ).all():
            session.delete(g)
        # 删除关联支护结果
        for s in session.exec(
            select(SupportResultRecord).where(
                SupportResultRecord.pile_no == pile_no,
                SupportResultRecord.cycle_no == cycle_no,
            )
        ).all():
            session.delete(s)
        session.delete(target)
        session.commit()

    if face is not None:
        return RedirectResponse(f"/workbench?face={face}", status_code=status.HTTP_303_SEE_OTHER)
    return RedirectResponse("/workbench", status_code=status.HTTP_303_SEE_OTHER)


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


@router.get("/faces")
def faces_legacy_redirect():
    """V0.0.5：兼容旧链接 `/faces`，301 永久重定向到门户 `/`。

    浏览器/书签中遗留的 /faces 链接仍可继续工作。
    """
    return RedirectResponse("/", status_code=301)


# V0.0.12：施工方案图上传 / 删除端点
_PLAN_SAVE_OK_HTML = '<div class="text-xs text-[var(--sto-primary)] font-medium">✓ 施工方案图已更新</div>'.strip()


@router.post("/api/construction-plan/image", tags=["pages"])
async def upload_construction_plan_image(
    image: UploadFile = File(..., description="施工方案图"),
):
    """V0.0.12：上传施工方案图（全局单图，自动删旧图=修改）。

    保存到 UPLOAD_DIR，删除旧图（DB + 磁盘），写新图到 DB。
    成功后 HX-Redirect:/ 整页刷新。
    """
    from app.core.uploads import _pick_suffix, _size_check

    if image is None or not (image.filename or "").strip():
        raise HTTPException(status_code=400, detail="未收到图片文件")
    data = await image.read()
    if not data:
        raise HTTPException(status_code=400, detail="图片内容为空")

    settings = get_settings()
    _size_check(settings, len(data))
    suffix = _pick_suffix(settings, image.filename, head=data[:16])
    # 用时间戳命名避免重名
    from datetime import datetime, timezone
    ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    rel = f"construction_plan_{ts}{suffix}"
    (settings.upload_dir_abs / rel).write_bytes(data)

    with Session(engine) as session:
        # 删旧图（DB + 磁盘）
        for old in session.exec(select(ConstructionPlanImage)).all():
            try:
                (settings.upload_dir_abs / old.rel_path).unlink()
            except OSError:
                pass
            session.delete(old)
        # 写新图
        session.add(ConstructionPlanImage(rel_path=rel))
        session.commit()

    return HTMLResponse(content=_PLAN_SAVE_OK_HTML, headers={"HX-Redirect": "/"})


@router.delete("/api/construction-plan/image", tags=["pages"])
def delete_construction_plan_image():
    """V0.0.12：删除当前施工方案图（DB + 磁盘）。"""
    settings = get_settings()
    with Session(engine) as session:
        for img in session.exec(select(ConstructionPlanImage)).all():
            try:
                (settings.upload_dir_abs / img.rel_path).unlink()
            except OSError:
                pass
            session.delete(img)
        session.commit()
    return HTMLResponse(content=_PLAN_SAVE_OK_HTML, headers={"HX-Redirect": "/"})


# ===== V0.0.13：工程概况 API =====


@router.get("/api/project-overview", tags=["pages"])
def get_project_overview():
    """V0.0.13：获取工程概况内容。返回 {content: "..."}，不存在时 content 为空串。"""
    with Session(engine) as session:
        rec = session.exec(
            select(ProjectOverview).order_by(ProjectOverview.id.desc())
        ).first()
        return {"content": rec.content if rec else ""}


@router.post("/api/project-overview", tags=["pages"])
async def save_project_overview(request: Request):
    """V0.0.13：保存工程概况（upsert，全局仅一条记录）。"""
    form = await request.form()
    content = (form.get("content") or "").strip()

    with Session(engine) as session:
        rec = session.exec(
            select(ProjectOverview).order_by(ProjectOverview.id.desc())
        ).first()
        if rec is None:
            rec = ProjectOverview(content=content)
        else:
            rec.content = content
        from datetime import datetime, timezone
        rec.updated_at = datetime.now(timezone.utc)
        session.add(rec)
        session.commit()

    return HTMLResponse(
        content='<div class="text-xs text-[var(--sto-primary)] font-medium">✓ 已保存</div>',
        headers={"HX-Redirect": "/"},
    )
