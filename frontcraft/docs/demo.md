# FrontCraft-Agent 演示指南

使用内置知识库契约和合成文档，不需要个人项目或模型密钥。所有服务只监听本机，不要暴露到公网。

## 演示顺序

先按 [README 快速开始](../../README.md#快速开始) 启动固定响应工作台，再按下表操作。快速体验不用 Docker，停在第 3 步即可；需要演示导出时改用下节的完整启动命令。

| 步骤 | 操作 | 应看到什么 |
|---|---|---|
| 1. 确认布局 | 点击“开始设计”，选择 **B · 列表分栏**。 | B 是当前版本；A 留作布局对照。时间线记录设计选择，真实模型为 0 次。 |
| 2. 保留操作上下文 | 状态选“失败”，进入第 2 页，点击第二行；输入“突出失败原因”并应用。 | 筛选仍为失败，页码 `2 / 2`，详情仍为 `doc-001`；失败原因的强调样式变了。 |
| 3. 解释和回退 | 打开“查看源码差异”，再点“回退上一版”。 | 差异集中在失败原因样式。回退恢复原样式、保留筛选和选中项，并形成新的活动版本。 |
| 4. 验证并交付 | 用下节的命令构建当前版本，再从工作台检查浏览器并导出。 | 构建与浏览器各有状态；ZIP 解包后可在不启动工作台的情况下打开。 |

工单页面的操作流程见[本地演示步骤](m5-public-demo.md)。

## 构建、检查并导出当前 B 版本

**环境：** 先按快速开始安装并构建工作台。另需已就绪的 Docker、[本地固定镜像和 Linux npm 缓存](m3-build.md#本机复跑powershell)、宿主平台 npm 缓存、Chrome 和本地 Playwright 包。Windows 宿主的 npm 缓存不一定包含 Linux 原生包。本流程不会拉镜像或补齐缓存。

停止快速体验服务。从仓库根目录进入 `frontcraft`，在同一终端执行下列命令。数据库和浏览器证据使用本机演示目录，不接触已有真实验收账本。若 Playwright 安装在别处，修改 `$playwright` 为该包目录（应直接包含 `package.json`）。

```powershell
Set-Location frontcraft
$cache = npm.cmd --offline config get cache
if ($LASTEXITCODE -ne 0 -or !$cache) { throw '未找到 npm 缓存' }
$playwright = "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright"
if (!(Test-Path -LiteralPath "$playwright/package.json")) { throw '请指定已安装的 Playwright 包目录' }
$demo = Join-Path $env:LOCALAPPDATA 'FrontCraft/demo-verified'
python -m apps.api --db "$demo/runtime.sqlite3" --port 8001 --workbench `
  --build-cache "$cache" --browser-cache "$cache" --browser-evidence "$demo/evidence" --playwright-path "$playwright"
```

打开 [完整演示工作台](http://127.0.0.1:8001)。用“开始设计”创建固定响应任务并选择 B。可先做局部修改，再构建你要交付的版本。从页面复制当前 `run-...`，在**另一个** PowerShell 终端对该任务的当前版本发起构建：

```powershell
$api = 'http://127.0.0.1:8001/api'
$runId = Read-Host '任务 ID（run-...）'
$run = Invoke-RestMethod "$api/runs/$runId"
$revisionId = $run.activeRevision.id
if ($run.activeRevision.layout -ne 'split' -or !$revisionId) { throw '请先选择 B 分栏' }
$check = Invoke-RestMethod "$api/revisions/$revisionId/build" -Method Post `
  -ContentType 'application/json' -Body '{}' -TimeoutSec 180
$check
if ($check.result -ne 'passed') { throw "构建未通过：$($check.result)，请检查报告再继续" }
```

1. 刷新工作台确认当前版本“构建：通过”。点击“执行浏览器检查”，等待结果。失败或阻塞时，按阶段信息排查，不当作通过。
2. 点击“导出已验证 ZIP”，将 `frontcraft-documents-b-split.zip` 解包到空目录。导出要求当前 B 版本最新构建通过且哈希一致；浏览器检查是独立验收，不是导出门禁。**修改或回退后要重新读取活动版本再构建。**
3. 进入解包后的工程目录执行以下命令。运行前确保相应宿主依赖已缓存。

```powershell
npm.cmd ci --offline --ignore-scripts --no-audit --no-fund
if ($LASTEXITCODE -ne 0) { throw '独立工程依赖未安装' }
npm.cmd run build
if ($LASTEXITCODE -ne 0) { throw '独立工程构建失败' }
npm.cmd run dev -- --host 127.0.0.1
```

打开 Vite 给出的本机地址。名称查“接入”、状态选“失败”，预期为 2 条，点击“设备接入规范.pdf”可打开 `doc-001` 详情。不需要工作台 API。服务均可在各自终端用 `Ctrl+C` 停止。

## 开发模式

适用于修改工作台前端代码。按快速开始安装过锁定依赖后，从仓库根目录在两个终端分别执行：

```powershell
# 终端一：本地 API
Set-Location frontcraft
python -m apps.api --db "$env:LOCALAPPDATA/FrontCraft/dev.sqlite3" --port 8000
```

```powershell
# 终端二：Vite
Set-Location frontcraft/apps/workbench
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

打开 [开发工作台](http://127.0.0.1:5173)。Vite 将 `/api/` 代理到本机 8000；改用其他 API 端口时，在第二个终端启动前设置 `FRONTCRAFT_API_PORT`。浏览器按来源记忆任务，换端口不会自动恢复原页面的任务。停止两个终端使用 `Ctrl+C`。

如只需从初始规格生成独立 B 工程，不需要工作台服务：从 `frontcraft/` 运行 `python -m generator --layout b --output demo-export`，目标目录需为空。这不等同于导出工作台当前版本。

## 审批演练与受限真实验收

“审批演练”用于预览拟提交的需求、上下文、工具和预算，逐次选择“仅确认本次”执行本地固定响应。可取消或按 Esc。模拟费用不是账单。

真实验收不属于这个演示，不要为演示运行 `Start-LiveWorkbench.ps1`。它需要明确授权、设置本机环境变量并在交互式 PowerShell 启动，且不能与离线构建和浏览器运行器同时启用。已授权的固定流程见[逐次终端确认](m2-runtime.md#第八切片工作台逐次终端确认)和[任务恢复](m2-runtime.md#live-recovery)。
