# 架构与数据模型

本文描述仓库当前实现。项目采用一个 FastAPI 进程和 SQLite，前端使用原生 JavaScript、CSS 与 SVG。

## 模块边界

| 模块 | 职责 | 代码 |
| --- | --- | --- |
| FastAPI API | 提供工作台、任务操作、因果链、验证和图谱接口 | [main.py](../app/main.py) |
| Store | 保存任务、观测、证据、假设、声明、关联和历史事件 | [main.py](../app/main.py) |
| AgentLoop | 选择 Runtime、控制推理轮次、执行工具、保存事件、检查完成条件 | [main.py](../app/main.py) |
| StepRuntime | 根据任务与工作区返回下一步工具名称、参数和理由 | [runtime.py](../app/runtime.py) |
| OpenCodeRuntime | 使用经过鉴权的 V2 `/generate` 返回经 Schema 校验的单动作；不调用 OpenCode Agent Loop | [opencode_runtime.py](../app/opencode_runtime.py) |
| ToolRegistry | 描述工具接口并分派执行；外部观测目前均为内置模拟数据 | [main.py](../app/main.py) |
| VerificationEngine | 验证声明，调用因果链逐环检查并记录证据缺口 | [main.py](../app/main.py) |
| CompletionPolicy | 根据声明和因果链当前状态判断能否完成 | [main.py](../app/main.py) |
| CausalWorkspace | 验证链结构、比较事件时间、检查上游依赖并传播失效 | [causal.py](../app/causal.py) |
| evidence_graph | 将工作区投影成可展示的节点与关系 | [causal.py](../app/causal.py) |
| Web 工作台 | 任务列表、因果链编辑器、证据图谱、验证与时间线 | [static](../app/static/) |
| GitHub Pages | 项目展示和静态交互示意，使用可重新生成的模拟场景 | [site](../site/) |

## 单轮执行

1. `AgentLoop` 从 Store 读取当前工作区。
2. Runtime 返回一个工具调用。
3. `ToolRegistry` 执行工具，观测与关系写入 SQLite。
4. 平台记录动作和结果，进入下一轮。
5. Runtime 请求结束时，`CompletionPolicy` 检查关键声明和因果链。
6. 检查满足要求时输出结论，否则继续调查。

演示 Runtime 的策略是预设的。OpenAI 兼容 Runtime 每轮把结构化工作区提供给模型，只执行返回的第一个工具调用。OpenCode Runtime 通过专用只决策 Agent 的 `/generate` 获取单个 JSON 动作；平台验证参数后执行。详见 [OpenCode 接入说明](opencode.md)。

## 概念关系

```mermaid
flowchart LR
    O[Observation 原始观测] --> E[Evidence 证据]
    E -->|支持 / 反驳 / 冲突| H[Hypothesis 竞争假设]
    E -->|支持 / 反驳 / 冲突| C[Claim 声明]
    E -->|时间来源| N[Causal Node 事件]
    E -->|逐环证据| S[Causal Edge 环节]
    N --> S
    S --> N2[Causal Node 结果事件]
    S --> CH[Causal Chain 因果链]
    CH -->|解释| C
    C --> V[Verification 历史验证]
```

数据库以任务 ID 组织状态。因果链属于一个 `CAUSAL` 或 `ROOT_CAUSE` 声明。每条因果环节有源事件、目标事件、机制说明和验证结果。

时间来源以 `time_evidence_id` 和 `time_field` 记录。`time_field` 是原始观测 JSON 中的字段路径，例如 `event_times.retry_spike`。验证器读取原值并要求带日期、时区的 ISO 8601 时间。

API 校验引用是否属于当前任务。此校验维护对象关系，不能代替用户身份认证或多租户数据隔离。

## 逐环验证与失效传播

`CausalWorkspace.create()` 拒绝自环、重复边、环路、断开的事件和越任务引用。

验证按依赖顺序执行。某环节支持证据无效、时间不满足要求或存在反证时，该环节不能获得 `SUPPORTED`。其下游环节的上游依赖检查也会失败。分支汇合使用全部上游环节都满足要求的保守规则。

证据撤回、恢复或因果环节证据关系变化时，平台将直接受影响环节和下游环节标记为 `STALE`，并使父声明失效。已完成任务变为 `NEEDS_REVIEW`，清除当前报告，但保留原始观测和历史验证记录。

现有传播范围限于显式因果环节及其父声明，不是支持任意逻辑表达式的通用 TMS。

## 图谱投影

图谱包含观测、证据、假设、因果事件、因果环节、因果链、声明、冲突和历史验证节点。

为了表达“证据支持某一环节”，因果环节在展示图中也是节点。`原因事件 → 环节 → 结果事件` 表达因果结构，证据可以直接连到环节节点。原始数据库仍使用 `causal_edges` 存储因果边。

图谱只展示已记录的关系，不自动发现或证明新的因果关系。历史验证节点保留当时结果；判断当前有效性时，以声明和链的当前状态为准。

## 存储与运行限制

- 原始结果存储在 SQLite 的 JSON 文本字段，没有独立证据文件服务。
- 任务使用 FastAPI `BackgroundTasks` 在当前进程中执行，没有持久任务队列。
- 服务重启不会自动恢复运行中的调查。
- 模型推理属于 HTTP 调用；本地展示页不直接请求模型接口。
- 当前没有认证、权限、生产连接器、自动语义冲突检测或独立 LLM Verifier。
- 机制检查确认文本已填写，来源多样性按工具来源名称计数。这些规则不能证明统计独立性或因果机制本身。

## Runtime 会话与取消

`runtime_sessions` 保存任务与 OpenCode 会话的映射、版本、Agent、模型和归档状态，不保存服务口令。每次调查执行使用一个独立会话；工作区按轮重新提供，不依赖 OpenCode 对话历史。

`AgentLoop` 跟踪当前决策协程，停止请求会取消等待中的模型调用。返回动作在执行前再次检查停止标记。参数错误作为 `ACTION_REJECTED` 返回下一轮；连接或鉴权失败终止调查。
