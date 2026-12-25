# FrontCraft 1.0 候选：迁移与兼容性说明

**当前状态：** 文档化的 `NO-GO` 候选，不是正式发布版本。本文说明开发者如何在不同提交之间安全复验，不承诺生产数据库升级或跨版本数据迁移。

## 1. 支持范围

- 首发验证环境为 Windows、PowerShell 7、Python 3.14、Node.js 24 和 npm。
- 固定 B 工单工作流使用本地合成契约、映射和临时 SQLite 数据库。
- 工作台构建、浏览器检查和 ZIP 导出只针对受信固定工程或受信合成工单。
- 不支持公网部署、多用户、认证、真实业务 API、任意 OpenAPI 自动生成或真实模型端到端能力。

## 2. 数据库与本地状态

当前代码通过运行时创建所需 SQLite 表，但本批没有提供面向用户数据库的版本迁移脚本，也没有承诺旧数据库在未来版本中保持完整兼容。进行跨提交复验时建议：

1. 关闭本地工作台；
2. 将旧 SQLite 文件复制到仓库外的备份目录；
3. 用新的临时数据库启动新提交；
4. 重新导入受信合成契约和映射；
5. 重新运行构建、浏览器检查和 ZIP 门禁。

不要把本机数据库、真实业务记录、用户反馈原文或下载 ZIP 提交到 Git。仓库当前不访问生产数据库，也不提供生产数据迁移工具。

## 3. 版本升级复验

从仓库根目录执行：

```powershell
git status --short
git diff --check
./Test-OfflineDeveloper.ps1 -InstallLockedDependencies
```

需要完整离线交付时：

```powershell
./Test-OfflineDeveloper.ps1 `
  -NpmCache "$HOME/.npm-cache" `
  -PlaywrightPath "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright" `
  -Chrome "$env:ProgramFiles/Google/Chrome/Application/chrome.exe" `
  -Full
```

完整验收需要本机已有 npm 缓存、Playwright、Chrome、Docker 固定镜像和宿主工具。缺少任一项应记录为 `blocked`，不要切换到未锁定依赖或把未运行写成通过。

## 4. 回滚方式

回滚只使用已知提交和独立数据库目录：

```powershell
git worktree add --detach <new-clean-directory> <known-commit>
Set-Location <new-clean-directory>
./Test-OfflineDeveloper.ps1 -InstallLockedDependencies
```

不要在现有工作树使用 `reset --hard` 覆盖未保存文件，也不要让旧版本和新版本共用正在写入的 SQLite 文件。真实环境资源不属于本项目的回滚范围。

## 5. 兼容性边界

- Python 依赖和 npm 依赖必须跟随仓库锁定文件；本批不支持混用包管理器或自行升级依赖。
- `LocalClarificationContext` 只存在于当前离线规则进程内存，不能跨任务、版本或进程迁移，也不进入模型请求、数据库或 ZIP。
- 评测报告中的本地规则、模拟 Responses 和人工澄清辅助是不同证据，不能互相替代，也不能替代真实模型或真实业务验收。
- GitHub Actions 只做无模型密钥的 Python/Workbench 基础回归，不代表本机 Docker、Chrome、ZIP 和真实供应商链路已经验证。

## 6. 发布前置条件

社区版采用 [Apache-2.0](../../LICENSE)。正式发布仍须独立复验及批准。重新调用真实模型须单独核对费用边界、精确载荷和外发授权。
