# M5 · API 与本地启动规范

本文统一说明命令从哪里执行、运行模式、环境变量边界和工单真实调用 API。
当前仓库仍是 **1.0 候选，NO-GO**；默认路径不联网、不读取模型密钥。

## 1. 命令工作目录

| 操作 | 工作目录 |
|---|---|
| `Start-OfflineWorkbench.ps1`、`Test-*.ps1` | 仓库根目录 |
| `python -m apps.api`、`python -m evals.*` | `frontcraft/` |
| `npm.cmd --prefix apps/workbench ...` | `frontcraft/`；从仓库根目录执行时改用 `--prefix frontcraft/apps/workbench` |

首次本地体验：

```powershell
Set-Location <仓库根目录>
./Start-OfflineWorkbench.ps1
```

脚本只构建 Workbench 并启动回环地址 `http://127.0.0.1:8000`。按 `Ctrl+C` 停止，数据库默认在
`%LOCALAPPDATA%\FrontCraft\offline-demo.sqlite3`。

## 2. 运行模式

| 模式 | 启动方式 | 是否需要 API Key | 是否访问模型 |
|---|---|---:|---:|
| 离线工作台 | `Start-OfflineWorkbench.ps1` 或 `python -m apps.api ... --workbench` | 否 | 否 |
| 本地模拟 | 工作台内选择“模型模拟” | 否 | 否，固定本地替身 |
| 设计工作台真实验收 | `--live` | 是 | 仅在逐次终端确认后 |
| 工单真实调用 | `--ticket-live` | 是 | 仅在审批、费用预检和逐次终端确认后 |

`--live` 与 `--ticket-live` 不能同时启用；构建、浏览器和 Docker 验收不能与真实模式共用同一服务。
`Start-LiveWorkbench.ps1` 是 DeepSeek 便捷包装脚本。阿里云百炼使用固定预设时，需在同一 PowerShell
窗口设置百炼环境变量后手动运行 `python -m apps.api`，不要把 key 填入工作台。

## 3. 环境变量

离线路径不要设置模型变量。真实模式只支持两个固定供应商预设：

### DeepSeek

```powershell
$env:FRONTCRAFT_PROVIDER = 'deepseek'
# 服务端进程须已设置 DEEPSEEK_API_KEY
```

模型固定为 `deepseek-flash`。请求地址和路径由代码预设，不接受 `FRONTCRAFT_BASE_URL`。

### 阿里云百炼

```powershell
$env:FRONTCRAFT_PROVIDER = 'bailian'
$env:DASHSCOPE_WORKSPACE_ID = '<工作空间 ID>'
$env:DASHSCOPE_REGION = 'cn-beijing'
$env:DASHSCOPE_MODEL = '<已核对支持工具调用的模型>'
# 服务端进程须已设置 DASHSCOPE_API_KEY
```

Key 只能从环境变量进入服务端；禁止写入 `.env`、前端、SQLite、日志、请求预览、ZIP、截图或 Git。
`.env.example` 只有变量名和注释，不要复制成含真实值的提交文件。

## 4. 工单真实调用启动

先审阅[费用与授权条件](m5-ticket-generation-checklist.md#组合准入)。离线生成首次合成请求计划可在 `frontcraft/` 下运行
`python -m evals.ticket_combo_preflight deepseek smoke 1 20000`。示例估值 20000 微元仅供演练，不是报价；百炼示例用 `bailian`，默认 qwen-plus。[北京 qwen4-max 预检](m5-ticket-generation-checklist.md#r12--北京-qwen4-max预算阻断不可发送)需显式指定 `--model qwen4-max`，目前因估值超限退出。输出不读取密钥、账本，也不能批准发送。

下方原命令仅用于已核实单次硬停止的路径。采用组合准入时，须在启动命令末尾追加
`--ticket-combo <smoke|round|full> <账本下一序号> <本次已核实估值微元> <本次获批的64位小写请求摘要>`，尖括号整体替换。
序号从 1 开始，包含同库所有历史工单尝试，不能跳号。每次重新核对并单独启动；摘要不符取消，账本序号不符不发送，不能换库绕过。未知序号时先核对本机账本。

以下命令从仓库根目录进入 `frontcraft/`，假设已离线安装锁定依赖。只在单独获批后使用，不替代审批和终端确认：

```powershell
Set-Location frontcraft
npm.cmd --offline --prefix apps/workbench run build
if ($LASTEXITCODE -ne 0) { throw "Workbench build failed" }
python -m apps.api `
  --db "$env:LOCALAPPDATA\FrontCraft\runtime.sqlite3" `
  --port 8000 --workbench --ticket-live
```

服务必须监听 `127.0.0.1`，必须使用 `%LOCALAPPDATA%\FrontCraft\runtime.sqlite3`，且必须在交互终端中运行。
离线测试、工作台构建和浏览器检查不要带 `--ticket-live`。

## 5. 关键 API

所有路径均为本机服务的 `/api` 路由；响应中的审批、请求和任务必须属于同一 `runId`。

| 方法 | 路径 | 用途 |
|---|---|---|
| `GET` | `/api/model/status` | 查看非敏感服务状态、供应商绑定和闭锁状态 |
| `POST` | `/api/runs/{runId}/ticket-model/live/approvals` | 创建本地审批，不发送模型请求 |
| `GET` | `/api/runs/{runId}/ticket-model/live/approvals/{approvalId}` | 查询本地审批、预算及用量 |
| `POST` | `/api/runs/{runId}/ticket-model/live/preview` | 生成待审阅请求，不发送模型请求 |
| `GET` | `/api/runs/{runId}/ticket-model/live/approvals/{approvalId}/previews/{requestId}` | 查询 `preview / dismissed / expired / consumed` 状态 |
| `POST` | `/api/runs/{runId}/ticket-model/live/submit` | 工作台只提交 `approvalId` 和 `requestId`，发送前需逐次终端确认 |
| `POST` | `/api/runs/{runId}/ticket-model/live/dismiss` | 取消未执行预览 |
| `GET` | `/api/runs/{runId}/ticket-model/live/latest` | 最近请求状态与该基准可恢复的已结算、未保存结果引用，不含请求正文 |
| `GET` | `/api/runs/{runId}/ticket-model/live/approvals/{approvalId}/results/{requestId}` | 读取已结算结果、用量和已确认的版本 ID（若有） |
| `POST` | `/api/runs/{runId}/ticket-model/live/confirm` | 凭审批、请求标识及原始 `review` 回执本地保存；重复确认返回关联版本，不调用供应商 |

`consumed` 表示已占用请求，不等于成功结算。基准变化时面板会尝试取消未执行预览；若需确认取消，请在切换前显式取消并核对回执。关闭浏览器不是取消，预览最长有效期 5 分钟。终端等待后还会复核最新版本。服务重启后，旧审批只能用于查询、取消或确认已结算提案，后续发送必须重新审批。参见[操作与隔离交付](m5-ticket-model-guide.md#真实提案与隔离交付)。

请求体只接受服务端固定的字段白名单。未知用量、供应商错误、终端拒绝或预算闭锁均停止本次流程，
不得自动重试或把未知用量当作零。详见[供应商预设与密钥边界](m5-provider-config.md)和[安全说明](../../SECURITY.md)。

## 6. 停止与排障

- 前台服务用 `Ctrl+C` 停止；不要在不知情的情况下启动后台常驻进程。
- 端口占用先停止旧的 Python 服务，再重试；不要改成公网监听。
- API Key 缺失、供应商预设不完整或交互终端不可用时，服务应拒绝启动真实模式。
- 离线回归失败先看 `blocked / failed / not_run` 的区分，不要删除门禁或跳过测试。
