"""模板渲染辅助：封装 Jinja2 与片段渲染函数。

模板按设计文档三栏布局拆分：
- base.html：head/theme/Tailwind CDN/lucide，红蓝主题 CSS 变量沿用工作台 HTML
- index.html：三栏骨架
- _cycle_list.html / _geo_params.html / _support_results.html：片段
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi.templating import Jinja2Templates

from app.core.config import PROJECT_ROOT
from app import __version__
from app.core.decode import Decoder, OUTPUT_KEYS, SupportResult, get_decoder
from app.core.quantize import get_quantizer

TEMPLATE_DIR = PROJECT_ROOT / "app" / "templates"
templates = Jinja2Templates(directory=str(TEMPLATE_DIR))


def _format_dt(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, str):
        return value
    try:
        return value.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(value)


# 注册全局过滤器
templates.env.filters["fmt_dt"] = _format_dt


def render_index(request: Any, *,
                 pile_no: str | None = None,
                 cycle_no: int | None = None,
                 cycles: list[dict] | None = None,
                 geo_record: dict | None = None,
                 support_record: dict | None = None,
                 current_face: Any = None,
                 current_face_id: int | None = None) -> Any:
    """渲染首页三栏。

    V0.0.4：新增 current_face 上下文（来自 /?face=<id>），用于顶部状态栏展示当前工作面。
    V0.0.14：新增 current_face_id，模板用其保持循环链接/新增循环的工作面上下文。
    """
    ctx: dict[str, Any] = {
        "request": request,
        "system_name": "Safe_Tunnel_Optimizer",
        "system_subtitle": "公路隧道支护智能设计系统",
        "version": f"V{__version__}",
        "current_pile_no": pile_no or "—",
        "current_cycle_no": cycle_no or "—",
        "cycles": cycles or [],
        "geo_record": geo_record,
        "support_record": support_record,
        # V0.0.3：有当前循环时中栏可手动录入围岩参数；围岩级别（Ⅰ~Ⅵ）下拉选项
        "has_current_cycle": pile_no is not None and cycle_no is not None,
        "rock_grade_options": ["Ⅰ", "Ⅱ", "Ⅲ", "Ⅳ", "Ⅴ", "Ⅵ"],
        "enum_options": _build_enum_options(),
        "rc_bins": get_quantizer().rc_bins(),
        "components": OUTPUT_KEYS,
        "decoder_labels": {k: get_decoder().label(k) for k in OUTPUT_KEYS},
        # V0.0.4：形象面貌页跳转后顶部状态栏显示当前工作面
        "current_face": current_face,
        # V0.0.14：当前工作面 id，模板用于循环链接/新增循环携带 face 上下文
        "current_face_id": current_face_id or current_face.id if current_face else current_face_id,
    }
    return templates.TemplateResponse(request, "index.html", ctx)


def render_faces(request: Any,
                 faces: list[Any],
                 cycle_counts: dict[int, int],
                 face_recent: dict[int, list[dict]],
                 sections: list[tuple[str, list[Any]]] | None = None,
                 recent_logs: dict[str, list[dict]] | None = None,
                 # V0.0.7：标段 → 工作面映射（用于设代日志表单的"对应工作面"下拉框）
                 section_faces: dict[str, list[dict]] | None = None,
                 # V0.0.8：标段 → 全部历史日志（"日期 OK 标注 + 加载已填信息"）
                 all_logs: dict[str, list[dict]] | None = None,
                 # V0.0.8：标段 → 最后保存摘要 {log_date, reporter, saved_at}
                 last_saved: dict[str, dict] | None = None,
                 # V0.0.12：施工方案图（全局单图）
                 construction_plan_image: dict | None = None,
                 # V0.0.13：工程概况文本
                 project_overview: str = "") -> Any:
    """V0.0.4：渲染隧道工程形象面貌页。

    - faces: WorkingFace 列表
    - cycle_counts: face_id -> 循环数
    - face_recent: face_id -> 最近循环 list
    - sections: V0.0.6 新增，按标段分组 [(标段名, [faces...]), ...]
      缺省时回退为单段 ("全部", faces)，保持向后兼容。
    - recent_logs: V0.0.6 新增，标段 -> 最近 5 条日志
    - section_faces: V0.0.7 新增，标段 -> [{id, name, pile_no}] 工作面精简信息
    - all_logs: V0.0.8 新增，标段 -> 全部历史日志（用于日期 OK 标注 + 加载已填信息）
    - last_saved: V0.0.8 新增，标段 -> {log_date, reporter, saved_at}
    """
    if sections is None:
        sections = [("全部", faces)]
    return templates.TemplateResponse(
        request,
        "faces.html",
        {
            "request": request,
            "system_name": "Safe_Tunnel_Optimizer",
            "system_subtitle": "公路隧道支护智能设计系统",
            "version": f"V{__version__}",
            "faces": faces,
            "cycle_counts": cycle_counts,
            "face_recent": face_recent,
            "sections": sections,
            "recent_logs": recent_logs or {},
            # V0.0.7
            "section_faces": section_faces or {},
            # V0.0.8
            "all_logs": all_logs or {},
            "last_saved": last_saved or {},
            # V0.0.12
            "construction_plan_image": construction_plan_image,
            # V0.0.13
            "project_overview": project_overview,
        },
    )


def render_support_results(request: Any,
                           pile_no: str,
                           cycle_no: int,
                           result: SupportResult,
                           decoder: Decoder,
                           input_vector: list[int],
                           current_face_id: int | None = None) -> Any:
    """渲染右栏片段（推荐后或联动时替换）。V0.0.14：新增 current_face_id 供字段表单携带 face 上下文。"""
    # 构造 6 构件展示数据：字段顺序 + 配置分列（预先 zip）
    components_data = []
    for key in OUTPUT_KEYS:
        code, config = getattr(result, key)
        fields = decoder.field_order(key)
        label = decoder.label(key)
        segments = config.split("_")
        # 字段与分段配对，字段数可能少于分段数，多余分段归到最后一个字段
        field_segments = []
        for i, seg in enumerate(segments):
            field_name = fields[i] if i < len(fields) else f"字段{i}"
            field_segments.append((field_name, seg))
        components_data.append({
            "key": key,
            "label": label,
            "code": code,
            "config": config,
            "fields": fields,
            "segments": segments,
            "field_segments": field_segments,
        })

    return templates.TemplateResponse(
        request,
        "_support_results.html",
        {
            "request": request,
            "current_pile_no": pile_no,
            "current_cycle_no": cycle_no,
            "input_vector": input_vector,
            "inferred_at": datetime.now(timezone.utc),
            "components_data": components_data,
            "result": result,
            # V0.0.14：字段表单保存后保持工作面上下文
            "current_face_id": current_face_id,
        },
    )


def _build_enum_options() -> dict[str, list[str]]:
    """构造 6 个枚举字段的下拉选项。"""
    q = get_quantizer()
    return {
        "rock_strength": q.enum_options("rock_strength"),
        "integrity": q.enum_options("integrity"),
        "structure_type": q.enum_options("structure_type"),
        "joint_combination": q.enum_options("joint_combination"),
        "groundwater_state": q.enum_options("groundwater_state"),
        "special": q.enum_options("special"),
    }
