"""端到端烟雾测试脚本：对运行中的服务跑完整链路。

用法：python tests/smoke_e2e.py [base_url]
默认 base_url=http://127.0.0.1:8765
"""

from __future__ import annotations

import json
import sys
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765"


def post_json(path: str, body: dict) -> tuple[int, dict | str]:
    data = json.dumps(body).encode()
    req = urllib.request.Request(
        BASE + path, data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def post_form(path: str, form: dict) -> tuple[int, str]:
    from urllib.parse import urlencode
    data = urlencode(form).encode()
    req = urllib.request.Request(BASE + path, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status, r.read().decode()


def get(path: str) -> tuple[int, str]:
    with urllib.request.urlopen(BASE + path, timeout=10) as r:
        return r.status, r.read().decode()


def main() -> int:
    print(f"== 端到端烟雾测试，目标 {BASE} ==")

    # 1. health
    s, _ = get("/health")
    print(f"[1] GET /health -> {s}")
    assert s == 200

    # 2. 推送围岩参数
    payload = {
        "pile_no": "K35+120", "cycle_no": 18,
        "timestamp": "2026-08-18T09:30:00",
        "params": {
            "Rc_Mpa": 45.2, "rock_strength": "较坚硬", "integrity": "岩体较完整",
            "structure_type": "块状", "joint_combination": "结合一般",
            "groundwater_state": "潮湿", "special": "无",
        },
    }
    s, body = post_json("/api/geo-params", payload)
    print(f"[2] POST /api/geo-params -> {s}")
    assert s == 201, body
    quantized = body["quantized"] if isinstance(body, dict) else None
    print(f"    量化向量 = {quantized}")
    assert quantized == [3, 2, 3, 2, 2, 2, 1, 1]

    # 3. 首页渲染
    s, html = get("/")
    print(f"[3] GET / -> {s} (len={len(html)})")
    assert s == 200
    assert "Safe_Tunnel_Optimizer" in html
    assert "K35+120" in html

    # 4. 触发推荐（HTMX 表单）
    form = {
        "pile_no": "K35+120", "cycle_no": "18", "Rc_Mpa": "45.2",
        "rock_strength": "较坚硬", "integrity": "岩体较完整",
        "structure_type": "块状", "joint_combination": "结合一般",
        "groundwater_state": "潮湿", "special": "无",
    }
    s, html = post_form("/recommend", form)
    print(f"[4] POST /recommend -> {s} (len={len(html)})")
    assert s == 200
    for label in ["喷射混凝土", "钢筋网", "锚杆", "钢拱架", "二次衬砌", "超前支护"]:
        assert label in html, f"缺构件：{label}"
    print("    6 构件配置均出现在右栏 HTML")

    # 5. 调试取回
    s, body = get("/api/recommendations/K35+120/18")
    print(f"[5] GET /api/recommendations/K35+120/18 -> {s}")
    assert s == 200
    rec = json.loads(body)
    print(f"    codes = {rec['codes']}")
    print(f"    configs.shotcrete = {rec['configs']['shotcrete']}")
    assert set(rec["configs"].keys()) == {
        "shotcrete", "steel_mesh", "bolt",
        "steel_arch", "secondary_lining", "advanced_support",
    }

    # 6. 模型管理页
    s, body = get("/admin/models")
    print(f"[6] GET /admin/models -> {s}")
    assert s == 200
    m = json.loads(body)
    print(f"    loaded {m['loaded_count']}/{m['total']}，stub {m['stub_count']}")

    print("\n== 全链路通过 ✅ ==")
    return 0


if __name__ == "__main__":
    sys.exit(main())
