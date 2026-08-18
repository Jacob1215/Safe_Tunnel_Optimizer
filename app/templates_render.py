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
                 support_record: dict | None = None) -> Any:
    """渲染首页三栏。"""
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
        "enum_options": _build_enum_options(),
        "rc_bins": get_quantizer().rc_bins(),
        "components": OUTPUT_KEYS,
        "decoder_labels": {k: get_decoder().label(k) for k in OUTPUT_KEYS},
    }
    return templates.TemplateResponse(request, "index.html", ctx)


def render_support_results(request: Any,
                           pile_no: str,
                           cycle_no: int,
                           result: SupportResult,
                           decoder: Decoder,
                           input_vector: list[int]) -> Any:
    """渲染右栏片段（推荐后或联动时替换）。"""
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
