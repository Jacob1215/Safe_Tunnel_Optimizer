# Safe_Tunnel_Optimizer

公路交通隧道支护智能设计系统 —— 基于围岩地质参数的支护构件量化推荐。

系统作为服务端被动接收外部程序推送的围岩地质参数，经 7 维量化编码送入 6 个机器学习模型推理，输出 6 类支护构件（喷砼 / 钢筋网 / 锚杆 / 钢拱架 / 二次衬砌 / 超前支护）的配置编码，供工程师在 Web 工作台复核与调整。

**当前版本：V0.0.1**

---

## 功能概览

- **参数接收**：`POST /api/geo-params` 被动接收围岩地质参数（JSON 报文），Pydantic 校验后落库，不做参数计算。
- **量化编码**：Rc 按区间分箱 + 6 项定性枚举映射，输出 7 维整数码向量。码表外置 JSON，调整枚举/区间不必改代码。
- **模型推理**：6 个构件模型常驻内存，启动时一次性加载，推理为内存调用。
- **码还原**：6 构件类别码经码表还原为配置编码字符串（如喷砼码 1 → `C25_15_拱墙_无`）。
- **三栏工作台**：左栏循环列表、中栏参数编辑、右栏支护结果，HTMX 局部刷新联动。
- **模型管理**：`/admin/models` 只读后台 + 热重载接口，模型权重作为挂载卷 drop-in 替换。

V0.0.1 不含：用户登录/权限、按桩号/时间筛选 UI、模型在线训练、PostgreSQL 迁移、CI/CD。

## 技术栈

| 层 | 选型 |
| --- | --- |
| 运行时 | Python 3.13 |
| 后端 | FastAPI + Uvicorn（开发）/ Gunicorn+UvicornWorker（生产） |
| 模板/交互 | Jinja2 + HTMX + 原生 CSS |
| 校验 | Pydantic v2 |
| ML 推理 | joblib + scikit-learn/XGBoost 适配 |
| 码表/配置 | JSON 外置 |
| 数据库 | SQLite + SQLModel |
| 配置 | pydantic-settings + .env |
| 测试/质量 | pytest + ruff |
| 容器 | Docker + docker-compose |

## 项目结构

```
safe-tunnel-optimizer/
├── app/
│   ├── main.py                FastAPI 入口，启动时加载 6 模型
│   ├── __init__.py            __version__ = "0.0.1"
│   ├── templates_render.py    Jinja2 渲染封装
│   ├── api/
│   │   ├── geo.py             POST /api/geo-params 接收围岩参数
│   │   ├── recommend.py       POST /recommend 触发推理→右栏片段
│   │   ├── pages.py           GET / 首页、GET /cycles/{id} 联动
│   │   └── admin.py           GET /admin/models(+html) 热重载骨架
│   ├── core/
│   │   ├── config.py          Settings（DB_PATH/MODEL_DIR/MAPPING_DIR/PORT）
│   │   ├── db.py              SQLModel 引擎 + 事务作用域
│   │   ├── models.py          3 张表（循环/地质/支护）
│   │   ├── quantize.py        7 维量化编码
│   │   ├── decode.py          6 构件码→配置编码
│   │   └── inference.py       ModelRegistry + StubModel 桩实现
│   ├── templates/             base/index/_support_results（红蓝主题）
│   └── static/                theme.css / app.js
├── mappings/                  7 输入码表 + 6 输出码表 + manifest.json
├── models/                    预留：6 个 .pkl 权重挂载点（当前为桩）
├── data/                       SQLite 数据库
├── tests/                      28 项单测 + 端到端烟雾脚本
├── Dockerfile                  多阶段 python:3.13-slim
├── docker-compose.yml          单服务 + 三卷挂载
├── requirements.txt
├── .env.example
└── README.md
```

## 快速开始（本地开发）

依赖：Python 3.13+。

```bash
# 1. 创建并激活虚拟环境
python -m venv .venv
# Windows PowerShell
.\.venv\Scripts\Activate.ps1
# Linux / WSL
source .venv/bin/activate

# 2. 安装依赖（禁用 .pyc 写入可避免 venv 撞系统目录权限）
PYTHONDONTWRITEBYTECODE=1 pip install -r requirements.txt

# 3. 配置环境变量
cp .env.example .env

# 4. 启动开发服务（热重载）
uvicorn app.main:app --reload --port 8000

# 5. 浏览器访问
# http://localhost:8000
```

## Docker 部署

```bash
docker compose up -d --build
docker compose ps                 # 看健康状态
docker compose logs -f sto-app    # 跟踪日志
docker compose down               # 停止
```

容器端口默认映射 `8100:8000`（外部 8100 → 容器内 8000），可在 [docker-compose.yml](docker-compose.yml) 修改。

**Docker 装在 WSL 内（非 Docker Desktop）的访问说明**：端口不自动转发到 Windows localhost，需用 WSL 的 eth0 IP 访问：

```bash
# 在 WSL 内取 IP
hostname -I | cut -d' ' -f1
# 浏览器访问 http://<WSL_IP>:8100
```

三卷挂载实现热替换：

| 卷 | 容器路径 | 用途 |
| --- | --- | --- |
| `./data` | `/app/data` | SQLite 持久化 |
| `./models` | `/app/models` | 模型权重，替换 .pkl 后热重载无需重建镜像 |
| `./mappings` | `/app/mappings` | 码表，可热替换 |

## API 速览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/` | 三栏工作台首页 |
| GET | `/cycles/{id}` | 切换循环（联动三栏） |
| POST | `/api/geo-params` | 接收围岩参数（JSON），返回量化向量与 cycle_id |
| POST | `/recommend` | 触发推理（表单提交中栏参数），返回右栏 HTML 片段 |
| GET | `/api/recommendations/{pile_no}/{cycle_no}` | 取某循环支护结果 JSON（调试用） |
| GET | `/fragments/support/{pile_no}/{cycle_no}` | 从历史结果渲染右栏片段 |
| GET | `/health` | 健康检查：6 模型加载状态 |
| GET | `/api/version` | 版本信息 |
| GET | `/admin/models` | 6 模型状态 JSON |
| GET | `/admin/models/html` | 模型管理后台页 |
| POST | `/admin/models/reload` | 热重载全部 6 模型 |

### 接收围岩参数示例

```bash
curl -X POST http://localhost:8100/api/geo-params \
  -H "Content-Type: application/json" \
  -d '{
    "pile_no": "K35+120",
    "cycle_no": 18,
    "params": {
      "Rc_Mpa": 45,
      "rock_strength": "较坚硬",
      "integrity": "较破碎",
      "structure_type": "层状",
      "joint_combination": "一般",
      "groundwater_state": "干燥",
      "special": "无"
    }
  }'
```

响应：

```json
{
  "pile_no": "K35+120",
  "cycle_no": 18,
  "cycle_id": 1,
  "quantized": [3, 2, 3, 2, 2, 2, 1],
  "received_at": "2026-08-18T12:00:00Z"
}
```

## 机器学习模型载入机制（关键）

模型层设计为"预留 + 桩实现"，真实模型未到位也能跑通全链路。

### 模型目录

`models/` 下放 6 个 `.pkl`（joblib 序列化），命名固定：

```
models/
├── shotcrete.pkl              喷射混凝土
├── steel_mesh.pkl            钢筋网
├── bolt.pkl                  锚杆
├── steel_arch.pkl            钢拱架
├── secondary_lining.pkl      二次衬砌
├── advanced_support.pkl      超前支护
└── <key>.meta.json            可选，记录 version；缺失则用 pkl mtime 作版本
```

### 三级加载策略

每个构件独立判定：

1. `.pkl` 存在且 `joblib.load` 成功 → 真实模型（`_SklearnAdapter` 包装，支持 predict 返回单值或单元素数组）
2. `.pkl` 存在但加载抛异常 → `ALLOW_STUB_MODELS=true` 时回落到 `StubModel`，否则启动报错
3. `.pkl` 不存在 → `ALLOW_STUB_MODELS=true` 时用 `StubModel` 占位，否则抛 `FileNotFoundError`

### 桩实现

`StubModel` 按输入向量求和取模输出，仅保证落在该构件码表合法区间内，**不代表工程合理性**，仅供前后端联调。

### 热重载

替换 `models/` 下的 `.pkl` 后，任选其一（无需重建镜像）：

```bash
# 命令行
curl -X POST http://localhost:8100/admin/models/reload

# 或浏览器访问 /admin/models/html 点"重新加载模型"
```

设 `ALLOW_STUB_MODELS=false` 后重启容器可强制使用真实模型（缺失即报错）。

### 类别数推断

各模型输出类别数取自对应码表 `codes` 的项数（如 `shotcrete.json` 有 5 个码 → n_classes=5），推理输出越界时回落到 0，避免码还原报错。

## 配置

环境变量（见 [.env.example](.env.example)）：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `DB_PATH` | `data/sto.db` | SQLite 文件路径 |
| `MODEL_DIR` | `models` | 模型权重目录 |
| `MAPPING_DIR` | `mappings` | 码表目录 |
| `PORT` | `8000` | 服务端口（容器内） |
| `LOG_LEVEL` | `INFO` | 日志级别 |
| `ALLOW_STUB_MODELS` | `true` | 无真实模型时是否启用桩 |

## 测试

```bash
# 全量单测
pytest -q

# 端到端烟雾测试（需服务在运行）
python tests/smoke_e2e.py http://localhost:8100

# 代码检查
ruff check .
```

## 数据模型

3 张表（[app/core/models.py](app/core/models.py)）：

- `CycleIndex` —— 循环索引：桩号 + 循环编号 + 时间戳
- `GeoParamRecord` —— 地质参数：原始 7 项 + 量化 7 码 + `edited` 标记
- `SupportResultRecord` —— 支护结果：6 构件类别码 + 6 配置编码 + 输入向量

主键逻辑：`桩号 + 循环编号`，同循环重复推送/推理采用覆盖（upsert）。

## 后续迭代方向

- 真实 ML 模型 drop-in 替换（仅需放入 `models/*.pkl`）
- 用户登录与权限
- 按桩号/时间筛选 UI
- 模型在线训练与版本管理
- PostgreSQL 迁移
- CI/CD 流水线

## 许可

私有项目，未公开发布。
