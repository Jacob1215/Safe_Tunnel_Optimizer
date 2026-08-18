"""API 集成测试：接收参数 -> 推理 -> 还原，全链路。"""

from __future__ import annotations


def test_health(client):
    """/health 返回 6 模型状态。"""
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["models"]["total"] == 6
    assert body["models"]["loaded_count"] == 6


def test_version(client):
    """/api/version 返回系统名与版本。"""
    r = client.get("/api/version")
    assert r.status_code == 200
    body = r.json()
    assert body["version"] == "0.0.1"
    assert body["system"] == "Safe_Tunnel_Optimizer"


def test_receive_geo_params(client):
    """POST /api/geo-params 接收围岩参数，返回量化向量。"""
    payload = {
        "pile_no": "K35+120",
        "cycle_no": 18,
        "timestamp": "2026-08-18T09:30:00",
        "params": {
            "Rc_Mpa": 45.2,
            "rock_strength": "较坚硬",
            "integrity": "岩体较完整",
            "structure_type": "块状",
            "joint_combination": "结合一般",
            "groundwater_state": "潮湿",
            "special": "无",
        },
    }
    r = client.post("/api/geo-params", json=payload)
    assert r.status_code == 201
    body = r.json()
    assert body["pile_no"] == "K35+120"
    assert body["cycle_no"] == 18
    assert body["quantized"] == [3, 2, 3, 2, 2, 2, 1]


def test_receive_geo_params_validation_error(client):
    """缺字段触发 422。"""
    r = client.post("/api/geo-params", json={"pile_no": "K1", "cycle_no": 1})
    assert r.status_code == 422


def test_recommend_returns_html(client):
    """POST /recommend 触发推理，返回右栏 HTML 片段，含 6 构件配置。"""
    form = {
        "pile_no": "K35+120",
        "cycle_no": 18,
        "Rc_Mpa": "45.2",
        "rock_strength": "较坚硬",
        "integrity": "岩体较完整",
        "structure_type": "块状",
        "joint_combination": "结合一般",
        "groundwater_state": "潮湿",
        "special": "无",
    }
    r = client.post("/recommend", data=form)
    assert r.status_code == 200
    html = r.text
    # 右栏根元素
    assert 'id="support-results"' in html
    # 6 构件标签均出现
    for label in ["喷射混凝土", "钢筋网", "锚杆", "钢拱架", "二次衬砌", "超前支护"]:
        assert label in html


def test_index_page(client):
    """首页渲染三栏布局。"""
    r = client.get("/")
    assert r.status_code == 200
    html = r.text
    assert "Safe_Tunnel_Optimizer" in html
    assert 'data-region="cycle-list"' in html
    assert 'data-region="geo-params"' in html
    assert 'data-region="support-results"' in html


def test_full_workflow(client):
    """端到端：推送参数 -> 首页展示 -> 推荐 -> 落库 -> 调试取回。"""
    # 1. 推送
    payload = {
        "pile_no": "K35+125", "cycle_no": 1,
        "params": {
            "Rc_Mpa": 32.0, "rock_strength": "较坚硬", "integrity": "岩体较破碎",
            "structure_type": "块状", "joint_combination": "结合一般",
            "groundwater_state": "潮湿", "special": "无",
        },
    }
    r = client.post("/api/geo-params", json=payload)
    assert r.status_code == 201

    # 2. 首页能看到该循环
    r = client.get("/")
    assert "K35+125" in r.text

    # 3. 推荐
    form = {
        "pile_no": "K35+125", "cycle_no": "1", "Rc_Mpa": "32.0",
        "rock_strength": "较坚硬", "integrity": "岩体较破碎",
        "structure_type": "块状", "joint_combination": "结合一般",
        "groundwater_state": "潮湿", "special": "无",
    }
    r = client.post("/recommend", data=form)
    assert r.status_code == 200

    # 4. 调试取回
    r = client.get("/api/recommendations/K35+125/1")
    assert r.status_code == 200
    body = r.json()
    assert body["pile_no"] == "K35+125"
    assert set(body["configs"].keys()) == {
        "shotcrete", "steel_mesh", "bolt",
        "steel_arch", "secondary_lining", "advanced_support",
    }


def test_admin_models_status(client):
    """/admin/models 暴露 6 模型状态。"""
    r = client.get("/admin/models")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 6
    assert body["loaded_count"] == 6


def test_recommendation_not_found(client):
    """查不存在的循环推荐 -> 404。"""
    r = client.get("/api/recommendations/K99+999/999")
    assert r.status_code == 404
