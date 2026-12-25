# FrontCraft-Agent 1.0 RC 公开交付说明

**交付性质：公开仓库 RC 文档收口，不是正式 1.0 Release。**

## 当前结论

仓库可用于本地离线体验、固定 B 主线演示和合成工单验收。**1.0 NO-GO**：供应商单次强制费用上限未证实，G376 首轮 DeepSeek：13/16 场景、19/22 回合，拒绝 2/5。R10 DeepSeek 复验：16/16 场景、22/22 回合，拒绝 5/5。G319 的 1 次固定合成试跑成功解析，不计入评测，也不授权再次发送。未创建正式 GitHub Release。

G365 独立检出记录 `11ebbe7`：Python 571/571、Node 14/14、公开验收 14/14、五路确认版 ZIP、双供应商本地生成专项 10/10 通过。模型服务与交付运行器分进程验收，不代表线上质量。

历史基线：G340 独立检出 `d40aa89`：Python 560/560、Node 14/14、公开验收 14/14、四路 ZIP 通过。G341 `8fb9dc4` 增加评测反例后 Python 563/563。扩展离线规则集通过 66/66 场景、89/89 回合，51/51 可生成规格精确匹配。公开保留题的模拟结果仍为 15/16 场景，不能合并计分。详见[发布门槛矩阵](m5-1.0-release-candidate.md)。

## 已交付能力

- 固定 B · 列表分栏工作流，A · 表格抽屉作为对照；
- 本地 Python API、SQLite、Vue 3/TypeScript Workbench；
- 显式契约和字段映射校验，缺少必要映射时拒绝猜测；
- 局部修改、版本回退、筛选/分页/选中项保持；
- 固定响应、离线规则、模拟 Responses 三种非真实调用验收路径；
- 合成工单的受限自然语言文案和展示设置离线流程；
- 单独启用 `--ticket-live` 后，工作台可审阅请求、提交至本地终端等待确认、恢复和保存结果。隔离交付须先停止真实服务，见[工单操作步骤](m5-ticket-model-guide.md#真实提案与隔离交付)。服务端预设及密钥边界见 [API 与本地启动规范](m5-api-and-startup.md)；
- 构建、浏览器检查、独立 ZIP 导出和恢复/失败路径验收；
- 公开快速开始、安全说明、Windows/Docker 指南、CI 排障、演示脚本、Issue/PR 模板。

## 独立干净检出清单

在可信的仓库根目录用 PowerShell 7 执行。核对完整 SHA 与待验收提交一致，目标必须是仓库外的**新目录**。只取已提交的 HEAD，不复制主目录的未跟踪文件。

```powershell
$revision = git rev-parse --verify HEAD
$target = Join-Path $HOME ("frontcraft-check-" + [guid]::NewGuid().ToString('N'))
./Test-OfflineCleanCheckout.ps1 -ExpectedCommit $revision -Destination $target -PreflightOnly
./Test-OfflineCleanCheckout.ps1 -ExpectedCommit $revision -Destination $target
```

1. 预检只核对路径和工具，不检查缓存完整性或 Docker 服务状态，不算通过。可显式传入 `-NpmCache`、`-PlaywrightPath`、`-Chrome`。
2. 正式复验新建 detached 工作树，核对 SHA 及工作树状态。子进程清除双供应商密钥，按离线模式运行文档、工作流策略、仓库卫生与 Python 回归。
3. 锁定依赖离线安装、类型检查与构建成功后才进入浏览器检查；核对公开 T01–T13、T15（不含私有历史 T14）、工单原四路 ZIP、真实提案替身跨进程 ZIP、Node 测试、状态只读以及双供应商审批替身。
4. 以退出码 0 和最终 `PASS independent clean checkout` 对应的同一 SHA 为准。失败不得跳项。工作树和本地产物保留供检查，重跑请换新目录，不上传原始日志、数据库、截图或 ZIP。

## G265 历史离线复验（仅统计该次运行）

复验基线：GitHub `main` 的 `37fe19fecbce4585264af86b9629f4dacfe3c354`（G265 独立 detached 检出）。

| 检查 | 结果 |
|---|---|
| Python 全量回归 | 507/507 通过 |
| Markdown 文档链接 | 118 份通过 |
| 候选状态一致性 | 通过，NO-GO/真实调用 0 |
| 仓库卫生与临时回归 | 通过 |
| 工作流策略审计 | 通过 |
| Workbench 离线安装、类型检查、生产构建 | 通过 |
| 公开离线发布验收 | T01–T13、T15 全部通过 |
| 真实模型调用 | 0 次 |

公开复验的命令：

```powershell
./Test-OfflineDeveloper.ps1 -Full -InstallLockedDependencies `
  -NpmCache "$HOME/.npm-cache" `
  -PlaywrightPath "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright" `
  -Chrome "$env:ProgramFiles/Google/Chrome/Application/chrome.exe"
```

参数应替换为本机实际路径。缺少本地缓存、Docker、Chrome 或 Playwright 时，结果应为明确阻塞，不应删除 `--offline` 或跳过门禁。

## 1.0 验收范围与发布限制

1. 供应商单次强制费用上限没有可核验证据；累计额度、余额预警、价格估值、token/字节启发式都不能替代它。
2. DeepSeek G374 和 [百炼 R14](m5-ticket-generation-checklist.md) 的固定 B 标题修改各通过一次确认版 ZIP 验收。只有 DeepSeek 完成了 R10 复验，百炼未参加公开语义评测。单例、模拟和离线规则结果均不计入公开语义评测成绩。
3. 项目没有身份认证、多用户授权或公网部署承诺；不应直接暴露到公网。
4. 社区版采用 [Apache-2.0](../../LICENSE)。下文及关联文档中的历史提交和评测编号来自来源项目，不属于社区版提交历史。

## 升级、恢复与回退

1. 先记下当前提交、浏览器配置与本机端口。停止原服务后再切换版本。在新检出中用 PowerShell 7 运行下列离线检查，失败时保留原检出，不启动真实模式。
2. 默认演示使用 `%LOCALAPPDATA%\FrontCraft\offline-demo.sqlite3`。原工单交付使用同目录的 `runtime.sqlite3`，不能用演示库替换。不要提交或打包数据库、截图或浏览器存储。
3. 已明确交接的确认版，在停止模型服务后使用[无模型交付入口](../../Start-TicketDelivery.ps1)，沿用原浏览器配置、主机与端口。按任务、版本、内容摘要恢复；不匹配时停止，不能用“最近任务”替代。无需再次发送。
4. 回退仅切回已知可用的代码检出并按对应锁文件重建。没有验证任意历史版本的数据库降级兼容性；无法确认兼容时只运行独立离线演示。不得回滚账本、删除历史尝试或换库重发。重启不会恢复发送授权。

```powershell
./Test-OfflineDeveloper.ps1 -InstallLockedDependencies -NpmCache "$HOME/.npm-cache"
```

该命令只检查常规开发环境、仓库卫生、Python、依赖和工作台构建。最终交付仍须执行上方独立检出全量验收。

## 使用建议

- 先阅读[公开快速开始](m5-public-quickstart.md)并运行[五分钟离线演示](m5-public-demo.md)；
- 开发和复验前阅读[贡献指南](../../CONTRIBUTING.md)、[安全策略](../../SECURITY.md)和[CI 排障](m5-ci-troubleshooting.md)；
- 只使用合成或脱敏契约，不提交数据库、日志、截图、ZIP、密钥或真实业务数据；
- 任何真实模型调用、额外上下文外发、权限/存储变化或正式发布，必须重新进行单独审批。

## 交付边界

本报告不授予真实调用权限、不启用供应商账户、不读取 `DEEPSEEK_API_KEY`、不创建 Release，也不代表生产安全或真实模型泛化能力已经验收通过。
