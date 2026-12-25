# Contributing to FrontCraft-Agent

FrontCraft-Agent Community v1.0.0 的开发和回归默认离线。发布源码不授权真实模型调用或新增上下文外发。

开始前请阅读：

1. [开发者与贡献者指南](frontcraft/docs/m5-contributor-guide.md)
2. [提交前检查清单](frontcraft/docs/m5-contributor-checklist.md)
3. [迁移与兼容性说明](frontcraft/docs/m5-migration-and-compatibility.md)
4. [依赖与许可证现状清单](frontcraft/docs/dependency-and-license-inventory.md)

安全问题和数据边界请先阅读 [SECURITY.md](SECURITY.md) 与[公开安全说明](frontcraft/docs/m5-public-security-and-data-boundary.md)。

最小本地验证：

```powershell
./Test-OfflineDeveloper.ps1 -InstallLockedDependencies
```

提交前不要加入 `.env`、密钥、数据库、真实用户文件或临时验收报告。真实模型、供应商请求、权限/存储边界和正式 Release 都需要单独批准。

提交中的测试数据必须是合成或已脱敏数据。不要把真实 OpenAPI、接口响应、cookie、账单、内部 URL 或模型请求体复制到 Issue、PR、日志或文档中。

社区版采用 [Apache-2.0](LICENSE)。请确认你有权贡献相关内容，并保留第三方许可与必要的版权声明。

提交前的离线检查包含环境预检、仓库卫生扫描、配置策略审查、Python 回归和 Workbench 构建；这些检查不代表真实模型能力。

## Issue 与 Pull Request

- Bug 请使用仓库的 Bug 模板，提供提交 SHA、脱敏环境、复现步骤、退出码和运行模式；不要在公开 Issue 中粘贴密钥、真实契约、完整请求体或供应商响应。
- Feature request 需要写清验收标准和边界影响。新增外发字段、真实模型调用、认证/权限/存储变化或正式发布必须单独批准。
- Pull Request 必须填写变更范围、验证命令、未覆盖项和文档影响。保持小而聚焦的提交，不要顺手重构无关代码。
- 安全问题不要开公开 Issue；按 [`SECURITY.md`](SECURITY.md) 的私密报告要求处理。
