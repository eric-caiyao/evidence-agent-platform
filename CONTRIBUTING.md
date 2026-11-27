# 贡献指南

感谢你参与 Evidence Agent Platform。当前项目优先验证证据驱动调查、逐环验证与 Runtime 独立性。

## 开始开发

1. Fork 仓库并克隆到本地。
2. 按 README 创建虚拟环境并安装依赖。
3. 从 `main` 创建一个用途明确的分支。
4. 运行内置演示，确认你要调整的行为。

## 修改原则

- 平台掌握外层 Agent Loop，Runtime 只返回下一步动作。
- 因果事件、机制和关联证据须可追溯。
- 新的证据变更入口须维护依赖状态，避免旧结论继续显示为有效。
- 区分模拟数据、真实观测和模型推断。
- 本地演示不执行生产变更。
- 保持单服务、SQLite 和原生前端的轻量边界。
- 不提交 `.env`、密钥、本地数据库、日志或真实调查数据。

## 提交前检查

```bash
python -m unittest discover -s tests -v
python -m compileall -q app tests scripts
node --check app/static/app.js
node --check app/static/graph.js
node --check site/site.js
```

核心验证或依赖逻辑变更需要回归检查。页面变更需要在浏览器中检查桌面和窄屏布局。API 或配置变更需要同步 README。

测试使用临时数据库。保持检查独立于个人模型凭据和生产环境。

## Commit 与 Pull Request

使用简短、明确的提交信息，例如 `feat: add evidence source filtering` 或 `fix: invalidate downstream claims after retraction`。

PR 说明具体触发条件、行为变化、验证方式和当前限制。涉及图谱或页面时，附上不包含敏感信息的截图。提交 PR 前先讨论会扩大架构边界的大型修改。

参与贡献即表示你的贡献按仓库的 MIT 许可证发布。
