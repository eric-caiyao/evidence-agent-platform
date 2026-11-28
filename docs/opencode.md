# OpenCode V2 接入说明

当前 Adapter 已在 OpenCode **v2.2.6** 上完成真实模型调查测试。其他 V2 版本需要通过接口、Agent 和权限探测；不兼容 V1，也不自动切换到另一种协议或 Runtime。

## 执行边界

```text
平台 Agent Loop
  → 提供当前 Evidence Workspace 和平台工具 Schema
  → OpenCode 会话 /generate 返回一个 JSON 动作
  → 平台校验工具名、参数及对象引用
  → 平台 ToolRegistry 执行并持久化
  → 平台因果验证与 Completion Gate 判断
```

此 Adapter 不调用 OpenCode `/prompt`。V2 的 `/generate` 生成临时文本，不写入会话消息历史。平台每轮发送当前工作区，OpenCode 对话历史不承担证据存储职责。

OpenCode 在这个模式下提供模型路由、鉴权与单轮生成。它的 Shell、文件、MCP 工具和自主多步循环均不参与调查。若要委托 OpenCode 自行执行一个调查子任务，需要另一个执行接口及原始观测导入机制，当前没有实现。

## 本地启动

1. 安装 OpenCode V2，确认 `opencode --version`。
2. 在 OpenCode 中配置一个可用的模型。
3. 激活项目虚拟环境，安装 `requirements.txt`。
4. 运行 `python scripts/start_opencode.py`。
5. 重启平台，运行 `python run.py`。
6. 在工作台选择 OpenCode V2，检查连接并创建任务。

默认独立服务地址为 `http://127.0.0.1:4097`。端口冲突时使用 `python scripts/start_opencode.py --port 4098`。

启动脚本使用 `data/opencode-workspace` 作为隔离目录，参考 [专用 Agent 配置](../examples/opencode/opencode.json)。口令写入本地 `.env`；OpenCode 服务日志也可能包含该口令，日志和 `.env` 均被 Git 忽略，并限制为当前用户读写。不要分享这些文件。

脚本不升级 OpenCode、不更改全局模型配置，也不停止其他 OpenCode 实例。对同地址、同凭据的现有服务会检查并复用；不同凭据的已占用端口会明确报错。

## 连接已有服务

将 `examples/opencode/opencode.json` 中的专用 Agent 合并到服务端隔离目录的配置中，然后在平台本地 `.env` 设置：

```dotenv
OPENCODE_BASE_URL=http://127.0.0.1:4097
OPENCODE_USERNAME=opencode
OPENCODE_PASSWORD=your-local-server-password
OPENCODE_AGENT=evidence-decision
OPENCODE_DIRECTORY=/absolute/server/path/to/evidence-workspace
OPENCODE_MODEL=provider/model-id
OPENCODE_TIMEOUT=120
```

`OPENCODE_DIRECTORY` 是 OpenCode 服务端的路径。服务和平台不在同一台机器时，不要填写平台机器上的目录。非回环连接请使用受信任的 HTTPS 服务地址。

模型配置支持 `provider/model#variant`，例如 `provider/model-id#low`。留空时由 OpenCode 使用默认模型。平台不把 OpenCode 服务口令或模型凭据发送到浏览器。

## 协议与检查

| 接口 | 用途 |
| --- | --- |
| `GET /api/info` | 验证服务连接与 V2 版本 |
| `GET /openapi.json` | 确认存在单轮 `/generate` 接口 |
| `GET /api/agent` | 确认专用 Agent 为 `steps=1`，工具权限全部拒绝 |
| `POST /api/session` | 创建属于当前任务的独立会话，设置 deny-all 权限 |
| `POST /api/session/{id}/permission` | 实际核对 Shell 操作被拒绝 |
| `POST /api/session/{id}/generate` | 提议一个动作，不启动 Agent Loop |
| `PATCH /api/session/{id}` | 调查结束后归档，支持 HTTP 204 空响应 |

输出契约：

```json
{
  "name": "query_metrics",
  "arguments": {},
  "reason": "先确认异常现象和时序"
}
```

平台仅接受一个 JSON 对象，校验工具白名单和对应工具的 JSON Schema。因果链仍由平台校验对象归属、图结构、证据和时间字段。

单一 JSON 代码块可以解析，但混合解释文本、多个动作、未知工具和错误参数不能直接执行。校验拒绝会记录为 `ACTION_REJECTED`，将错误信息提供给下一轮。反复失败会消耗完轮数预算，任务变为 `INCONCLUSIVE`。连接、鉴权、版本或服务错误会明确标记 `FAILED`。

停止请求取消等待中的 HTTP 决策调用。模型返回后，平台还会在执行工具前检查停止标记。服务端实际停止生成的时点取决于 OpenCode 和模型提供方的取消实现，不承诺立即停止计费。

结束时归档会话。归档失败不撤销已完成的调查，而是记录 `ARCHIVE_FAILED` 和清理失败事件。任务与会话的映射保存在 SQLite 的 `runtime_sessions` 表中，口令不入库。

## 测试

默认回归检查不依赖 OpenCode 进程或模型凭据：

```bash
python -m unittest discover -s tests -v
```

`tests/test_opencode.py` 使用模拟 HTTP 服务验证协议、错误处理、参数修正、无证据完成被阻断、只读权限、归档和停止请求。它不证明真实模型的推理能力。

显式运行真实服务与模型：

```bash
python scripts/smoke_opencode.py --live
```

该命令会调用你在 OpenCode 中配置的模型，可能产生用量。它在本地数据库创建“OpenCode 实机接入验证”任务，保存完整调查时间线，并把摘要写入 `data/opencode-smoke-result.json`。

本次实测结果：OpenCode v2.2.6 自主提议 13 个动作，生成 3 个竞争假设、4 条模拟证据、1 条因果链和 3 个因果环节。环节与根因声明均为 `SUPPORTED`，平台任务为 `COMPLETED`，会话为 `CLOSED`。不同模型和后续版本的调查过程、轮数与结论可能不同。

首次试跑曾选中只有时分秒的时间字段，被平台拒绝。针对这一现象，平台补齐了错误反馈循环；回归检查覆盖错误时间引用被拒绝后修正并完成的情况。

真实接入测试的“真实”指 OpenCode 服务和模型推理。指标、Trace、日志和反证工具仍使用内置模拟数据，尚未访问真实运维环境。规则验证仍不能替代独立语义审查或因果实验。

## 官方参考

- [OpenCode HTTP Client](https://opencode.ai/docs/build/client/)
- [OpenCode API](https://opencode.ai/docs/api)
- [Agent 配置与权限](https://opencode.ai/docs/agents/)
