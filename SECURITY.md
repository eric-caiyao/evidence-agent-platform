# 安全说明

Evidence Agent Platform 当前是受信任本地环境中的能力验证原型，没有认证、授权或租户隔离。默认监听 `127.0.0.1`。

## 数据与凭据

- 模型 API Key 仅在本地 `.env` 或环境变量中配置。
- SQLite 保存原始观测 JSON、证据和调查结论。
- 不向公开 Issue、PR 或展示页提交真实业务日志、凭据或个人信息。
- 内置监控、日志、Trace 工具使用模拟数据，不执行生产变更。

## 报告问题

请勿在公开 Issue 中披露可直接利用的漏洞细节、密钥或真实调查数据。

如果仓库启用了 GitHub Private Vulnerability Reporting，请通过仓库的 **Security → Report a vulnerability** 提交报告。未启用时，先创建不含利用细节的 Issue，请维护者提供私下沟通方式。

说明受影响版本、最小复现方式、影响范围和建议修复。此项目暂未承诺生产安全支持或响应时限。
