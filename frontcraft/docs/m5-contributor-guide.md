# FrontCraft-Agent 开发者与贡献者指南

本指南面向希望在本地阅读、验证或修改 FrontCraft-Agent 的贡献者。项目当前是 **1.0 候选、NO-GO**：离线工作流可以复跑，真实模型调用、上下文外发和正式发布仍然关闭。

## 1. 项目边界

- 产品主线是固定 **B 列表分栏**，用于受信合成工单的受限页面展示修改。
- 支持范围、输入字段、输出 schema 和拒绝项以 [1.0 产品契约与支持矩阵](m5-1.0-scope.md) 为准。
- 离线规则和本地 Responses 替身只用于开发与回归，不能作为真实模型质量证据。
- 当前没有身份认证，不要把本地服务暴露到公网，也不要接入真实业务数据。
- 社区版采用 [Apache-2.0](../../LICENSE)，第三方依赖见[依赖与许可证现状清单](dependency-and-license-inventory.md)。
- 真实模型调用、任何新增上下文外发、权限/存储边界变化和正式发布必须单独审批。

## 2. 本地环境

已验证的首发环境为 Windows、PowerShell 7、Python 3.14、Node.js 24 和 npm。完整交付还需要本机已有 Docker Linux 引擎、Chrome、Playwright 包和锁定的 npm/Docker 缓存。

从仓库根目录开始：

```powershell
Set-Location frontcraft
python --version
node --version
npm.cmd --version
```

不要为了验证而下载依赖或镜像。离线安装使用仓库已有锁文件和缓存：

```powershell
npm.cmd --prefix apps/workbench ci --offline --ignore-scripts --no-audit --no-fund
```

如果本机没有所需缓存，应记录为环境阻塞，不要改用未锁定版本或临时在线依赖。

## 3. 推荐验证顺序

### 3.0 统一开发者入口

从仓库根目录执行：

```powershell
./Test-OfflineDeveloper.ps1 -InstallLockedDependencies
```

该命令先只读预检 PowerShell、Python 和 npm，再运行仓库安全检查、Python 回归、Workbench 构建。传入 `-InstallLockedDependencies` 时，才会使用 npm 离线缓存安装锁定依赖；预检本身不联网、不下载依赖、不启动服务。任一前置条件缺失会报告具体检查项并停止。需要执行公开离线发布验收和工单交付验收时，再显式使用 `-Full`，并按本机环境传入 `-NpmCache`、`-PlaywrightPath` 和 `-Chrome`；Full 预检还会检查 Node、Docker CLI、Playwright、Chrome 和 npm cache 路径。

失败命令会标出离线阶段和退出码；修复后重跑入口，不要仅凭最后的汇总状态判断通过。

仓库还提供只读的工作流策略审查和卫生规则回归：`tests/Test-OfflineWorkflow.ps1`、`tests/Test-RepositoryHygiene.ps1`。它们只检查仓库配置与临时测试夹具，不读取或发送模型密钥。

### 3.1 Python 回归

```powershell
python -m unittest discover -s tests -q
```

最新 G209 detached clean checkout 基线为 **474/474**（G201 历史基线为 469/469）。失败时保留失败输出和环境信息，先修复测试或实现，再继续后续验收。

### 3.2 工作台类型检查与构建

```powershell
npm.cmd --prefix apps/workbench run build
```

### 3.3 完整工单交付验收

从仓库根目录执行：

```powershell
./Test-TicketCopyTrial.ps1 `
  -NpmCache "$HOME/.npm-cache" `
  -InstallLockedDependencies
```

脚本覆盖离线评测、Node 文案测试、类型检查、生产构建、Chrome 浏览器场景和四路 ZIP 交付。它不发送供应商请求；预期记录中的 `realModel.status` 应为 `not_run`，真实调用次数应为 `0`。

### 3.4 独立干净检出

发布候选或较大改动完成后，在新的 detached clean checkout 中重复至少以下命令：

```powershell
python -m unittest discover -s tests -q
./Test-TicketCopyTrial.ps1 `
  -NpmCache "$HOME/.npm-cache" `
  -InstallLockedDependencies
```

开发树和干净检出的结果应分别记录。不要把本机数据库、原始用户反馈、API key、日志或临时 ZIP 提交到仓库。

## 4. 修改规则

1. 先阅读相关模块、测试和文档，再做小范围改动。
2. 新行为必须有对应测试；不要删除、跳过或弱化已有测试。
3. 保持离线默认行为和固定 B 主线，不把模拟结果写成真实模型能力。
4. 不新增依赖、不升级锁文件、不扩大 API/页面/数据边界，除非先取得明确批准。
5. 错误必须显式返回；不要吞异常、保留调试输出或提交死代码。
6. 文档中的测试数量、状态、命令和路径必须与实际验收证据一致。

## 5. 安全与审批边界

- 禁止提交 `.env`、API key、token、证书、凭证、数据库文件和真实用户文件。
- `DEEPSEEK_API_KEY` 只能由受批准的服务端进程读取；不得打印、写入前端、数据库、日志、ZIP 或 Git。
- 当前真实模型调用保持阻断。离线模拟、费用预检和本地闭锁不等于供应商硬费用上限。
- 任何新增外发字段、完整契约/响应/历史上下文、真实请求、权限或存储边界变化都必须重新申请审批。
- 发现凭证泄露、越权外发、真实数据进入测试或服务暴露公网，应立即停止并报告，不要用历史重写或强制推送掩盖问题。

## 6. 提交与评审

提交前请逐项执行[贡献者提交前检查清单](m5-contributor-checklist.md)。

提交前至少检查：

```powershell
git status --short
git diff --check
git diff --stat
```

提交说明应简洁描述一个独立 Gate 的结果；不要把无关重构混入同一提交。评审说明应包含：改动文件、行为边界、实际执行的命令、测试结果、未覆盖场景和是否触及审批边界。

正式 GitHub Release 或公开 1.0 发布不由普通代码提交自动触发，必须以单独的发布批准和最终 `GO` 决策为准。

## 7. 问题报告最小信息

请提供：

- 操作系统、Python、Node.js、npm、Docker、Chrome 和 Playwright 版本；
- 使用的提交 SHA；
- 可复现命令及返回码；
- 脱敏后的错误摘要和失败阶段；
- 是否使用离线缓存、是否存在本地未提交改动。

不要提供 API key、完整请求头、真实业务数据、数据库文件、未审阅的用户文档或包含密钥的日志。
