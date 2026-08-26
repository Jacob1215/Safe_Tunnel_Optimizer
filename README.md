# Safe_Tunnel_Optimizer

公路交通隧道支护智能设计系统 —— 基于围岩地质参数的支护构件量化推荐。

系统作为服务端被动接收外部程序推送的围岩地质参数，经 7 维量化编码送入 6 个机器学习模型推理，输出 6 类支护构件（喷砼 / 钢筋网 / 锚杆 / 钢拱架 / 二次衬砌 / 超前支护）的配置编码，供工程师在 Web 工作台复核与调整。

**当前版本：V0.0.15**

---

## 功能概览

### 核心功能

- **参数接收**：`POST /api/geo-params` 被动接收围岩地质参数（JSON 报文），Pydantic 校验后落库，不做参数计算。
- **量化编码**：Rc 按区间分箱 + 6 项定性枚举映射，输出 7 维整数码向量。码表外置 JSON，调整枚举/区间不必改代码。
- **模型推理**：6 个 XGBoost 构件模型常驻内存，启动时一次性加载，推理为内存调用。
- **码还原**：6 构件类别码经码表还原为配置编码字符串（如喷砼码 1 → `C25_15_拱墙_无`）。
- **三栏工作台**：左栏循环列表、中栏参数编辑、右栏支护结果，HTMX 局部刷新联动。

### 隧道工程形象面貌（V0.0.4+）

- **门户页面**：展示全部工作面，按标段分组（土建Ⅰ标 / 土建Ⅱ标）
- **工作面管理**：施工方法、建筑限界、开工桩号、事实进度桩号、今日进尺、累计进尺
- **围岩支护智能推荐**：选择工作面后跳转 STO 工作台

### 设代日志（V0.0.6+）

- 按标段按日期填写，一个标段一份日志（日期去重）
- 内容：天气、工程进展、现场检查/验收、地质编录、设计文件、会议、质量安全、设代建议等
- 每个工作面一行今日进尺 + 桩号填报，保存后联动更新工作面进度
- 形象图片上传（支持同日多张）、Markdown 导出
- 已保存日志日期标注 OK，加载已填信息支持修改

### 施工方案图与工程概况（V0.0.12+）

- 施工方案图：全局单图，支持上传/替换/删除，按原始比例自适应展示，随页面滚动不固定
- 工程概况：纯文本框，展示工程基本信息（隧道名称、起止桩号、长度、断面形式等）

### 支护参数字段级编辑（V0.0.14+）

- 进入某工作面工作台后，仅展示**该工作面**已完成的开挖循环；循环切换/删除均保留工作面上下文
- 已有开挖循环支持**删除**（级联清理地质参数与支护结果）
- 每个支护构件按码表拆分为**具名字段**展示（如喷砼：喷混标号/厚度/拱墙部位/仰拱部位）
- 字段可直接修改

### 单总保存与字段命名（V0.0.15）

- **一个「保存支护参数」按钮**一次保存全部 6 构件，不再逐构件保存
- 字段名重命名并统一加单位：
  - 喷砼：喷混标号 / 厚度(cm) / 拱墙部位 / 仰拱部位
  - 钢筋网：钢筋型号 / 层数 / 部位 / 网格尺寸(cm) / 保护层厚度(cm)
  - 锚杆：锚杆类型 / 锚杆直径(mm) / 锚杆长度(m) / 环向间距(cm) / 纵向间距(cm)
  - 钢拱架：钢拱架类型 / 钢拱架标号 / 纵向间距(m) / 锁脚锚杆名称 / 锁脚锚杆类型 / 锁脚锚杆长度(m)
  - 二次衬砌：混凝土标号 / 拱墙范围混凝土厚度(cm) / 拱墙范围主要钢筋布置 / 仰拱范围混凝土厚度(cm) / 仰拱范围主要钢筋布置
  - 超前支护：超前支护材料类型 / 材料标号 / 长度(m) / 环向间距(cm) / 纵向间距(cm) / 超前倾斜角度(°) / 布设范围
- 保存后写回 config，下次打开即为**最后修改状态**，持久化于数据库

### 模型管理

- `/admin/models` 只读后台 + 热重载接口，模型权重作为挂载卷 drop-in 替换

## 技术栈

| 层 | 选型 |
| --- | --- |
| 运行时 | Python 3.13 |
| 后端 | FastAPI + Uvicorn（开发）/ Gunicorn+UvicornWorker（生产） |
| 模板/交互 | Jinja2 + HTMX + 原生 CSS（红蓝工程主题） |
| 校验 | Pydantic v2 |
| ML 推理 | joblib + XGBoost |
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
│   ├── __init__.py            __version__ = "0.0.15"
│   ├── templates_render.py    Jinja2 渲染封装
│   ├── api/
│   │   ├── geo.py             POST /api/geo-params 接收围岩参数
│   │   ├── recommend.py       POST /recommend 触发推理→右栏片段
│   │   ├── pages.py           形象面貌页 + 设代日志 + 施工方案图 + 工程概况 API
│   │   └── admin.py           GET /admin/models(+html) 热重载骨架
│   ├── core/
│   │   ├── config.py          Settings（DB_PATH/MODEL_DIR/MAPPING_DIR/PORT）
│   │   ├── db.py              SQLModel 引擎 + 事务作用域
│   │   ├── models.py          8 张表（循环/地质/支护/工作面/设代日志/设代图片/施工方案图/工程概况）
│   │   ├── quantize.py        7 维量化编码
│   │   ├── decode.py          6 构件码→配置编码
│   │   ├── inference.py       ModelRegistry + StubModel 桩实现
│   │   └── uploads.py         图片上传/删除/路径管理
│   ├── templates/             base/index/faces（红蓝主题）
│   └── static/                theme.css / app.js
├── mappings/                  7 输入码表 + 6 输出码表 + manifest.json
├── models/                    6 个 .pkl 权重（XGBoost，挂载卷热替换）
├── data/                       SQLite 数据库 + 上传图片
├── tests/                      单测 + 端到端烟雾脚本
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
# http://localhost:8000          形象面貌门户
# http://localhost:8000/workbench  STO 工作台
```

## Docker 部署

```bash
docker compose up -d --build
docker compose ps                 # 看健康状态
docker compose logs -f sto-app    # 跟踪日志
docker compose down               # 停止
```

容器端口默认映射 `8100:8000`（外部 8100 → 容器内 8000），可在 [docker-compose.yml](docker-compose.yml) 修改。

三卷挂载实现热替换：

| 卷 | 容器路径 | 用途 |
| --- | --- | --- |
| `./data` | `/app/data` | SQLite 持久化 + 上传图片 |
| `./models` | `/app/models` | 模型权重，替换 .pkl 后热重载无需重建镜像 |
| `./mappings` | `/app/mappings` | 码表，可热替换 |

## API 速览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/` | 隧道工程形象面貌门户页 |
| GET | `/workbench` | STO 三栏工作台 |
| GET | `/cycles/{id}` | 切换循环（联动三栏） |
| POST | `/api/geo-params` | 接收围岩参数（JSON），返回量化向量与 cycle_id |
| POST | `/recommend` | 触发推理（表单提交中栏参数），返回右栏 HTML 片段 |
| GET | `/api/recommendations/{pile_no}/{cycle_no}` | 取某循环支护结果 JSON |
| DELETE | `/cycles/{id}` | 删除循环（级联清理地质参数与支护结果） |
| POST | `/api/support-result/update` | 一次保存全部构件的字段级修改（单总保存） |
| GET | `/health` | 健康检查：6 模型加载状态 |
| GET | `/api/version` | 版本信息 |
| GET | `/api/section-log` | 加载标段设代日志信息 |
| POST | `/api/section-log/{log_id}/images` | 设代日志多图上传 |
| DELETE | `/api/section-log/image/{image_id}` | 删除单张设代日志图片 |
| GET | `/api/section-log/export` | 设代日志 Markdown 导出 |
| POST | `/api/construction-plan/image` | 施工方案图上传 |
| DELETE | `/api/construction-plan/image` | 施工方案图删除 |
| GET | `/api/project-overview` | 获取工程概况文本 |
| POST | `/api/project-overview` | 保存工程概况文本 |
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

## 机器学习模型载入机制

### 模型目录

`models/` 下放 6 个 `.pkl`（joblib 序列化），命名固定：

```
models/
├── XGBoost_0_Shotcrete_Classification_model.pkl      喷射混凝土
├── XGBoost_1_Steel_mesh_Classification_model.pkl      钢筋网
├── XGBoost_2_Bolt_Classification_model.pkl            锚杆
├── XGBoost_3_Steel_arch_Classification_model.pkl      钢拱架
├── XGBoost_4_Secondary_lining_Classification_model.pkl 二次衬砌
└── XGBoost_5_Advanced_support_Classification_model.pkl 超前支护
```

### 三级加载策略

每个构件独立判定：

1. `.pkl` 存在且 `joblib.load` 成功 → 真实模型（`_SklearnAdapter` 包装）
2. `.pkl` 存在但加载抛异常 → `ALLOW_STUB_MODELS=true` 时回落到 `StubModel`
3. `.pkl` 不存在 → `ALLOW_STUB_MODELS=true` 时用 `StubModel` 占位

### 热重载

替换 `models/` 下的 `.pkl` 后，无需重建镜像：

```bash
curl -X POST http://localhost:8100/admin/models/reload
```

## 数据模型

8 张表（[app/core/models.py](app/core/models.py)）：

| 表 | 说明 |
| --- | --- |
| `CycleIndex` | 循环索引：桩号 + 循环编号 + 工作面关联 + 时间戳 |
| `GeoParamRecord` | 地质参数：原始 7 项 + 量化 7 码 + 掌子面/素描图片 |
| `SupportResultRecord` | 支护结果：6 构件类别码 + 6 配置编码 + 输入向量 |
| `WorkingFace` | 工作面：标段、施工方法、建筑限界、开工/进度桩号、进尺 |
| `SectionLog` | 设代日志：标段 + 日期唯一，含天气/进展/检查/建议等字段 |
| `SectionLogImage` | 设代日志图片：1:N 多图，log_id + 相对路径 + 排序号 |
| `ConstructionPlanImage` | 施工方案图：全局单图 |
| `ProjectOverview` | 工程概况：全局单条纯文本 |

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

## 版本历史

| 版本 | 主要变更 |
| --- | --- |
| V0.0.1 | 初始版本：参数接收、量化编码、模型推理、三栏工作台 |
| V0.0.2 | 围岩地质概况文本框 + 掌子面/地质素描图片框 |
| V0.0.3 | 真实 XGBoost 模型载入 + 开挖循环/地质参数手动新增 + 围岩级别判断 |
| V0.0.4 | 隧道工程形象面貌界面 + 围岩支护智能推荐跳转 |
| V0.0.5 | 形象面貌改为门户页 + 工作面纵向列表 |
| V0.0.6 | 标段分组 + 设代日志（填报/审核/天气/进展等） |
| V0.0.7 | 开工桩号 + 累计进尺计算 + 设代日志今日进尺联动 |
| V0.0.8 | 设代日志日期 OK 标注 + 一日一标段一份 + 加载已填信息 |
| V0.0.9 | 保存时间精确到秒 + 近期日志排序 + 形象图片上传 + Markdown 导出 |
| V0.0.10 | 多工作面进尺填报 + 同日多图上传 |
| V0.0.11 | 累计进尺计算修复 + 工作面信息与今日进尺同步 |
| V0.0.12 | 施工方案图展示（上传/替换/删除） |
| V0.0.13 | 施工方案图不固定随滚动 + 工程概况文本框区域 |
| V0.0.14 | 工作面循环隔离展示 + 循环删除 + 支护参数字段级编辑保存 |
| V0.0.15 | 支护参数单总保存 + 6 构件字段重命名（含单位） |

## 许可

私有项目，未公开发布。
