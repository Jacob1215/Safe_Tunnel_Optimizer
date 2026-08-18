"""模型管理接口（V0.0.1 仅只读状态与热重载骨架）。

按设计文档 6.4 节预留：模型权重与映射字典单独配置管理，便于迭代替换。
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from app.core.config import get_settings
from app.core.inference import get_registry

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/models")
def models_status(request: Request) -> dict:
    """只读：6 模型版本、加载状态、最后推理时间。"""
    registry = get_registry()
    return {
        "model_dir": str(get_settings().model_dir_abs),
        "mapping_dir": str(get_settings().mapping_dir_abs),
        **registry.health(),
    }


@router.get("/models/html", response_class=HTMLResponse)
def models_page(request: Request) -> HTMLResponse:
    """轻量后台页面：列出 6 模型状态。

    仅供运维查看，与底部信息条呼应；后续可扩展为热替换 UI。
    """
    registry = get_registry()
    health = registry.health()
    settings = get_settings()
    model_dir = str(settings.model_dir_abs)
    mapping_dir = str(settings.mapping_dir_abs)
    rows = "\n".join(
        f"""
        <tr>
          <td>{m['label']}</td>
          <td><code>{m['key']}</code></td>
          <td>{'✅ 已加载' if m['loaded'] else '❌ 未加载'}</td>
          <td>{'桩' if m['is_stub'] else '真实'}</td>
          <td>{m['version']}</td>
          <td>{m['file']}</td>
          <td>{m['last_inferred_at'] or '—'}</td>
        </tr>
        """
        for m in health["models"]
    )
    html = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<title>Safe_Tunnel_Optimizer 模型管理</title>
<style>
  body {{ font-family: system-ui, "Microsoft YaHei", sans-serif; margin: 2rem; background: #f8fafc; color: #0f172a; }}
  h1 {{ color: #2563eb; }}
  table {{ border-collapse: collapse; width: 100%; background: #fff; box-shadow: 0 1px 2px rgba(0,0,0,0.05); }}
  th, td {{ border: 1px solid #e2e8f0; padding: 0.6rem 0.9rem; text-align: left; font-size: 0.9rem; }}
  th {{ background: #eff6ff; color: #1d4ed8; }}
  tr:nth-child(even) {{ background: #f8fafc; }}
  .summary {{ margin: 1rem 0; padding: 0.8rem 1rem; background: #eff6ff; border-left: 4px solid #2563eb; border-radius: 4px; }}
  code {{ background: #f1f5f9; padding: 0.1rem 0.3rem; border-radius: 3px; font-size: 0.85em; }}
  form {{ margin-top: 1rem; }}
  button {{ background: #2563eb; color: #fff; border: 0; padding: 0.5rem 1rem; border-radius: 6px; cursor: pointer; }}
  button:hover {{ background: #1d4ed8; }}
</style></head><body>
  <h1>Safe_Tunnel_Optimizer 模型管理</h1>
  <div class="summary">
    模型目录：<code>{model_dir}</code> ｜
    码表目录：<code>{mapping_dir}</code><br>
    已加载：<strong>{health['loaded_count']}/{health['total']}</strong> ｜
    桩模型：<strong>{health['stub_count']}</strong> 个 ｜
    全部就绪：<strong>{'是' if health['all_loaded'] else '否'}</strong>
  </div>
  <table>
    <thead><tr><th>构件</th><th>键</th><th>加载</th><th>类型</th><th>版本</th><th>文件</th><th>最后推理</th></tr></thead>
    <tbody>{rows}</tbody>
  </table>
  <form method="post" action="/admin/models/reload">
    <button type="submit">重新加载模型</button>
    <span style="color:#64748b;font-size:0.85em;margin-left:0.5rem;">替换 models/ 下 .pkl 后点击此按钮热重载</span>
  </form>
</body></html>
"""
    return HTMLResponse(html)


@router.post("/models/reload")
def reload_models() -> dict:
    """热重载：清空后重新加载全部 6 模型。"""
    registry = get_registry()
    registry.reload()
    return {"ok": True, **registry.health()}
