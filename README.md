# Evidence Agent Platform

**让 Agent 的每一个结论，都能追溯到证据。**

A lightweight, evidence-driven agent platform with structured causal chains, evidence graphs, and verifiable completion gates.

[![CI](https://github.com/eric-caiyao/evidence-agent-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/eric-caiyao/evidence-agent-platform/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](https://www.python.org/)

[项目展示页](https://eric-caiyao.github.io/evidence-agent-platform/) · [快速开始](#快速开始) · [架构说明](docs/architecture.md) · [贡献指南](CONTRIBUTING.md) · [问题反馈](https://github.com/eric-caiyao/evidence-agent-platform/issues)

## 项目介绍

Evidence Agent Platform 是一个用于验证**证据驱动调查能力**的轻量智能体平台。首个演示场景是智能运维根因分析。

平台控制外层 Agent Loop。Runtime 根据当前 Evidence Workspace 返回下一步工具调用；平台负责执行工具、保存观测与证据、维护假设与因果链、验证声明，并判断是否满足完成条件。

调查结果不只是一段聊天文本。原始观测、竞争假设、因果环节、支持与反驳关系、验证记录都会持久化，供后续追溯和复核。证据撤回后，相关环节和下游结论会进入待复核状态。

当前版本是 **MVP / 能力验证原型**。你可以在没有模型 API Key 的情况下运行完整演示，也可以接入支持工具调用的 OpenAI 兼容接口，验证模型对下一步调查动作的选择。

## 核心能力

| 能力 | 实现方式 |
| --- | --- |
| 平台控制 Agent Loop | 管理推理轮次、工具执行、工作区状态、停止请求和完成门禁 |
| Runtime Adapter | 提供 `StepRuntime.next_action()`；支持演示、OpenAI 兼容和 OpenCode V2 单轮决策 Runtime |
| Evidence Workspace | 管理 Task、Hypothesis、Claim、Observation、Evidence 和显式关系 |
| 竞争假设与反证 | 比较不同解释；证据可支持、反驳或冲突于假设、声明或因果环节 |
| 结构化因果链 | 独立存储事件、环节、机制、时间来源及各环证据；支持连通无环的分支结构 |
| 逐环规则验证 | 检查支持证据、原始时间先后、反证 / 冲突以及上游环节状态 |
| 依赖失效传播 | 证据撤回或关系变更后，将相关环节、下游环节与依赖声明标记为待复核 |
| 可交互证据图谱 | 展示观测、证据、假设、因果链、声明、冲突记录和历史验证；支持搜索、缩放与溯源 |
| Completion Gate | 阻止尚未满足验证要求的关键因果声明直接完成任务 |
| 本地持久化 | SQLite 保存任务、结构化状态及原始观测 JSON；前后端由同一服务提供 |

## 演示场景

订单服务 P99 延迟由 120ms 升至 2400ms。Agent 比较三个竞争假设：数据库资源饱和、上游超时引发重试风暴、应用线程池耗尽。

演示会收集指标、Trace、日志和反证检查结果，建立以下结构化因果链：

```text
上游超时 → 请求重试放大 → 数据库资源饱和 → 订单服务 P99 延迟升高
```

每个环节都有关联证据和机制说明。事件时间引用原始观测字段，验证器实际比较时间先后。反证调查削弱“数据库是最初根因”的假设，证据更支持重试放大先于数据库饱和。

新建演示任务会生成 **3 个竞争假设、4 条观测及证据、4 个因果事件、3 个因果环节和1个根因声明**。

**所有监控、日志、Trace 工具目前都返回内置模拟数据。** 演示 Runtime 的调查策略和场景是预设的。选择真实模型或 OpenCode 模式后，调查动作由模型选择，工具数据仍然是模拟数据。

[在线展示页](https://eric-caiyao.github.io/evidence-agent-platform/) 提供项目介绍与交互示意。完整调查工作台需要在本地启动 Python 服务。

## 快速开始

需要 Python 3.10 或更高版本。推荐使用 Python 3.12。

```bash
git clone https://github.com/eric-caiyao/evidence-agent-platform.git
cd evidence-agent-platform
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python run.py
```

Windows PowerShell 激活虚拟环境：

```powershell
.venv\Scripts\Activate.ps1
```

打开 [http://127.0.0.1:8765](http://127.0.0.1:8765)，选择“内置演示模式”，点击“创建并开始调查”。首次启动会自动创建 `data/evidence_agent.db`。

- **总览**：查看假设、声明和最终结论。
- **因果链**：查看原因、结果、机制、时间字段及逐环检查，也可以手动建链或补充证据。
- **证据图谱**：展开画布，搜索节点、聚焦邻居，点击节点或连线追溯来源与关联理由。
- **证据**：检查原始观测及质量信息，填写理由后撤回或恢复证据。
- **验证 / 执行记录**：查看证据缺口、历史判定和 Agent 的调查动作。

健康检查：

```bash
curl http://127.0.0.1:8765/api/health
```

## 配置模型

复制配置模板：

```bash
cp .env.example .env
```

在本地 `.env` 中填写模型配置：

```dotenv
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_API_KEY=your-api-key
OPENAI_MODEL=your-model-id
```

重启服务，然后选择“真实模型模式”。模型需要支持 Chat Completions Tool Calling。兼容服务的模型名称、能力和 API 路径由对应提供方决定。

| 环境变量 | 默认值 | 用途 |
| --- | --- | --- |
| `APP_HOST` | `127.0.0.1` | 服务监听地址 |
| `APP_PORT` | `8765` | 服务端口 |
| `DATABASE_PATH` | `./data/evidence_agent.db` | SQLite 路径；相对路径基于项目根目录 |
| `MAX_AGENT_TURNS` | `18` | 单次调查最大轮数 |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | 兼容模型 API 的基础地址 |
| `OPENAI_API_KEY` | 空 | 模型服务凭据 |
| `OPENAI_MODEL` | 空 | 模型标识 |

不要提交 `.env`、凭据或真实调查数据。仓库已配置对应的忽略规则。

## 接入 OpenCode V2

已实现并实机验证 **OpenCode v2.2.6**。平台通过经过鉴权的 HTTP API 创建专用会话，调用 `POST /api/session/{sessionID}/generate` 获取一个 JSON 动作。平台校验动作后执行工具、更新证据和检查完成条件。

需要先安装 OpenCode V2，并在 OpenCode 中配置可用模型。平台无需重复配置该模型的 API Key。

```bash
source .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/start_opencode.py
python run.py
```

启动脚本在回环地址 `127.0.0.1:4097` 运行独立 OpenCode 服务，准备隔离目录和专用 Agent，并将连接口令保存到被 Git 忽略的本地 `.env`。它复用你已有的 OpenCode 模型配置，不修改全局模型设置。平台已运行时，需要重启以加载新配置。

在工作台选择 **OpenCode V2**，点击“检查 OpenCode 连接”，连接成功后创建调查任务。任务详情保留 OpenCode 版本、会话 ID 和归档状态。

```bash
# 连接检查，不触发模型推理
curl http://127.0.0.1:8765/api/runtimes/opencode/health

# 可选的真实模型闭环检查，会产生模型调用
python scripts/smoke_opencode.py --live
```

| 配置 | 用途 |
| --- | --- |
| `OPENCODE_BASE_URL` | OpenCode 服务地址；空值表示不启用该 Runtime |
| `OPENCODE_USERNAME` / `OPENCODE_PASSWORD` | OpenCode HTTP Basic 鉴权，默认用户名 `opencode` |
| `OPENCODE_MODEL` | 可选 `provider/model#variant`；空值使用 OpenCode 默认模型 |
| `OPENCODE_AGENT` | 专用 `evidence-decision` Agent |
| `OPENCODE_DIRECTORY` | OpenCode 服务端隔离目录的绝对路径 |
| `OPENCODE_TIMEOUT` | 单次 HTTP 请求超时秒数，默认 120 |

这是 **下一步决策模式**：OpenCode 不执行平台工具，也不替代平台外层 Loop。Agent 配置和会话权限均拒绝全部工具，启动时实际检查 Shell 权限。Adapter 使用不写入消息历史的单轮 `/generate`，不调用会自动执行多步调查的 `/prompt`。工作区每轮重新提供，SQLite 仍是调查状态的事实来源。

动作或时间字段错误会记录为 `ACTION_REJECTED` 并返回模型修正，消耗同一轮数预算；鉴权、连接或版本不匹配会明确失败，不会静默回退到演示 Runtime。停止操作会取消当前决策请求；结束时归档会话，保留本地审计映射。

完整协议、部署方式和实测边界见 [OpenCode 接入说明](docs/opencode.md)。

## 验证与状态语义

`SUPPORTED` 表示当前规则所要求的证据条件已满足。它不等同于因果关系已经获得实验性证明。

- 环节检查要求有效支持证据、机制记录、可追溯的原因 / 结果时间，以及满足要求的上游依赖。
- 活跃反证或相关未解决冲突会阻止环节通过，不采用证据数量多数票覆盖反证。
- 因果声明还检查多个支持来源、反证调查、竞争假设和关联链的状态。
- 原始时间必须包含日期和时区；缺少时间或原因不早于结果时，环节不能通过。
- 机制说明目前只检查是否记录。证据是否在语义上足以支持机制，仍需人工或独立语义审查。

证据撤回后，依赖环节和下游环节进入 `STALE`，已完成任务进入 `NEEDS_REVIEW`，原结论会被撤下。恢复证据不会自动恢复旧判定。重新验证后，通过“重新调查并生成结论”更新报告。

旧版任务没有结构化因果链时会标记为待复核。演示任务可点击“重新调查并建立因果链”补齐。

## 架构与技术栈

```mermaid
flowchart LR
    UI[Web 工作台] --> API[FastAPI]
    API --> LOOP[平台 Agent Loop]
    LOOP --> RT[StepRuntime Adapter]
    RT --> DEMO[预设演示策略]
    RT --> LLM[OpenAI 兼容模型]
    RT --> OC[OpenCode V2 单轮生成]
    LOOP --> TOOLS[只读调查工具 / 模拟数据]
    TOOLS --> WS[Evidence Workspace]
    LOOP --> WS
    WS --> VERIFY[声明与因果环节验证]
    VERIFY --> GATE[Completion Gate]
    GATE --> LOOP
    WS --> DB[(SQLite)]
    WS --> GRAPH[证据图谱]
```

- Python、FastAPI、Uvicorn、HTTPX、SQLite。
- 同一服务提供 HTML、原生 JavaScript 与 CSS，无独立前端构建流程。
- 页面目前由 `FileResponse` 提供静态 HTML，没有引入 Jinja2 模板渲染。
- 图谱由原生 SVG 实现，不依赖外部图数据库或图形 CDN。

详细的模块边界与数据关系见 [架构说明](docs/architecture.md)。

## 项目结构

```text
app/
  main.py                 # API、Store、工具、验证器和 Agent Loop
  runtime.py              # Runtime 单轮决策接口
  opencode_runtime.py     # OpenCode V2 鉴权、探测、会话和动作校验
  causal.py               # 因果链、逐环验证、依赖传播和图谱投影
  config.py               # 环境变量配置
  templates/index.html    # 本地工作台
  static/                 # 工作台样式、交互与 SVG 图谱
site/                     # GitHub Pages 项目展示页
scripts/                  # 展示页模拟数据导出
tests/                    # 因果链与 OpenCode 协议 / 异常 / 停止回归检查
.github/                  # CI、Pages 部署、Issue 与 PR 模板
docs/architecture.md      # 架构和数据模型说明
run.py                    # 本地服务启动入口
```

## API

启动后访问 [Swagger UI](http://127.0.0.1:8765/docs) 或 [OpenAPI JSON](http://127.0.0.1:8765/openapi.json)，查看代码自动生成的接口定义。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/api/health`、`/api/config` | 健康与模型配置状态 |
| GET / POST | `/api/tasks` | 列出 / 创建任务 |
| GET | `/api/tasks/{id}` | 任务详情、因果工作区和图谱 |
| POST | `/api/tasks/{id}/run`、`/stop` | 开始调查 / 请求停止 |
| POST | `/api/tasks/{id}/verify/{claim_id}` | 复核声明及关联因果链 |
| GET | `/api/tasks/{id}/graph` | 图谱节点与关系 |
| POST | `/api/tasks/{id}/causal-chains` | 创建结构化因果链 |
| POST | `/api/tasks/{id}/causal-chains/{chain_id}/verify` | 复核因果链及父声明 |
| POST | `/api/tasks/{id}/evidence-links` | 添加 / 更新证据关联 |
| PATCH | `/api/tasks/{id}/evidence/{evidence_id}` | 撤回 / 恢复证据，须提供原因 |

## 开发与检查

激活虚拟环境并安装依赖后运行：

```bash
python -m unittest discover -s tests -v
python -m compileall -q app tests scripts
node --check app/static/app.js
node --check app/static/graph.js
node --check site/site.js
```

Node.js 仅用于 JavaScript 语法检查，本地平台运行不依赖 Node.js。

回归检查使用临时 SQLite 数据库，不会修改本地调查数据。覆盖演示闭环、时间倒序、反证冲突、撤回与恢复、重复关联、非法图、跨任务引用、旧任务升级、稳定复核，以及 OpenCode 鉴权、协议、参数修正、完成门禁和停止操作。GitHub Actions 在 Python 3.10、3.12、3.13 上执行检查。

## 展示页部署

展示页位于 `site/`，使用静态 HTML、CSS、JavaScript 和可重新生成的模拟场景 JSON。GitHub Pages 工作流通过 GitHub Actions 发布该目录。

本地预览：

```bash
python -m http.server 8766 --bind 127.0.0.1 --directory site
```

打开 [http://127.0.0.1:8766](http://127.0.0.1:8766)。重新导出展示数据：

```bash
python scripts/export_site_demo.py
```

导出脚本运行内置场景并使用临时数据库，不读取你的本地任务、凭据或生产数据。

## 当前边界与后续方向

**当前未实现：** 认证、权限、多租户隔离、真实 Prometheus / Loki / Trace / MCP 工具、LangGraph Adapter、独立 LLM Verifier、自动语义冲突检测、完整 TMS、干预实验、统计因果发现及暂停恢复。

现有停止操作会将任务标记为取消，不提供执行检查点恢复。重启服务不会自动续跑调查。内置工具不提供 Shell、SSH 或生产变更操作。

平台面向受信任的本地使用，默认只监听回环地址。因果图谱存储在 SQLite 中；“图谱展示”不意味着已引入通用知识图谱数据库。

后续优先验证：真实模型的调查选择能力、验证器发现错误结论和证据缺口的能力，以及替换 Runtime 后工作区与验证策略的一致性。

## 贡献与许可证

欢迎通过 Issue 反馈可复现的问题或讨论新能力。提交前阅读 [贡献指南](CONTRIBUTING.md)。敏感信息处理方式见 [安全说明](SECURITY.md)。

本项目采用 [MIT License](LICENSE)。Copyright © 2026 eric-caiyao。
