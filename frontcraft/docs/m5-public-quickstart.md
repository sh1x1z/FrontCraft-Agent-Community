# FrontCraft-Agent 公开快速开始

本文面向第一次从 GitHub 拉取仓库的使用者。当前仓库是 **1.0 候选，NO-GO**：离线工作流可运行，但真实模型入口须独立配置和逐次审批，尚未正式发布。

## 1. 环境要求

最低体验路径需要：

- Windows 10/11；
- PowerShell 7；
- Python 3.14；
- Node.js 24 和 npm。

完整离线验收另外需要 Docker Desktop 的 Linux 引擎、Chrome、Playwright 包以及可用的 npm/Docker 缓存。验收脚本不会为了补齐依赖而联网下载。

## 2. 只体验本地工作台

从仓库根目录执行：

```powershell
Set-Location frontcraft
npm.cmd --prefix apps/workbench ci --ignore-scripts --no-audit --no-fund
if ($LASTEXITCODE -ne 0) { throw '工作台依赖安装失败' }
npm.cmd --prefix apps/workbench run build
if ($LASTEXITCODE -ne 0) { throw '工作台构建失败' }
python -m apps.api --db "$env:LOCALAPPDATA\FrontCraft\demo.sqlite3" --port 8000 --workbench
```

打开 `http://127.0.0.1:8000`，点击“开始设计”，选择 **B · 列表分栏**。此路径使用仓库固定响应和合成文档，不需要 API Key，也不会向外部模型发送请求。

## 3. 运行公开离线复验

日常开发检查：

```powershell
./Test-OfflineDeveloper.ps1 -InstallLockedDependencies
```

完整公开复验：

```powershell
./Test-OfflineDeveloper.ps1 -Full -InstallLockedDependencies `
  -NpmCache "$HOME/.npm-cache" `
  -PlaywrightPath "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright" `
  -Chrome "$env:ProgramFiles/Google/Chrome/Application/chrome.exe"
```

参数路径应替换为本机实际位置。缺少 Docker、Chrome、Playwright 或缓存时，脚本会报告具体阻塞项并返回非零，不会使用网络下载或跳过检查。

## 4. 环境变量与密钥边界

离线体验不需要任何模型环境变量。若另行批准服务端试跑，`DEEPSEEK_API_KEY` 与 `DASHSCOPE_API_KEY` 只能存在于本机服务端进程环境中：

- 不写入仓库、`.env`、前端、浏览器、数据库、日志、ZIP 或截图；
- 不在 PowerShell 输出、请求预览或 GitHub Actions 日志中打印；
- 不代表已经获得真实调用授权；
- 离线入口不会读取供应商密钥、查询账户或发送真实请求。独立真实入口的约束见 [API 与本地启动规范](m5-api-and-startup.md)。

不要把私钥、token、数据库文件、真实用户数据或供应商响应提交到 Git。仓库卫生脚本会拒绝常见凭据文件名和疑似硬编码凭据值。

## 5. 能力边界

当前版本适合本地原型验证和离线评审，不是公网多用户服务：没有身份认证，不应直接暴露到公网；外部契约入口只接受受限的本地 OpenAPI/映射输入；固定样例通过不代表真实模型泛化能力。

详细内容：

- [1.0 使用与维护指南](m5-1.0-guide.md)
- [开发者与贡献者指南](m5-contributor-guide.md)
- [统一离线交付与排障](m4-local-offline-delivery.md)
- [1.0 候选 Go/No-Go](m5-1.0-release-candidate.md)

## 工单常见问题

- **为什么看不到审批？** 默认只启用离线流程。先确认是固定 B 工单、已关闭模拟、无未完成提案，再按[独立启动说明](m5-api-and-startup.md#4-工单真实调用启动)核对服务端模型与终端。仅配置环境变量不会启动付费模式。
- **为什么示例按钮不可点？** 示例不能覆盖草稿。先清空输入，或结束当前预览、审阅，再选择示例。选中后仍要自己核对完整需求。
- **摘要不符、序号不符或用量未知？** 停止操作，核对审批、固定运行库和供应商记录；不要重发、换库或把未知费用当零。不同模型、基准或文字通常会导致请求摘要变化。
- **保存后为何无法下载？** 模型服务不能同时构建。核对交接目标，按[无模型交付流程](m5-docker-and-windows.md#从已保存工单切到无模型交付)恢复并验收。不要把浏览器里看到的未保存预览当成交付版。
