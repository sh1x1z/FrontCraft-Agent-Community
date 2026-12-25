# M2 任务运行时、局部编辑与重连

日期：2026-12-18。

## 已实现

`engine.task_runtime.TaskRuntime` 使用 SQLite 保存 M2 第一阶段所需的最小状态：

- 项目和已导入契约；契约导入复用现有 OpenAPI 解析和字段映射校验。
- 运行请求、状态、请求键和运行模式（默认固定响应，测试可使用离线模拟）。
- 同一契约生成的 B/A 候选 PageSpec。B 对应 `split`，固定排在 A（`table-drawer`）之前。
- 待决项 `layout-choice`，包含选择 ID、决策类型、版本和选项。
- 不可变候选版本、当前激活版本以及有序事件。
- SQLite 重启后的快照恢复和 `after` 序号事件回放。

固定响应任务的状态流转为：

```text
start_run
  → waiting_decision
  → submit_decision("B")
  → succeeded
```

默认候选生成模式写为 `fixed`，不调用真实模型，也不启动后台任务。运行服务由调用方创建和关闭，不会自行启动常驻进程。

## Python 接口

```python
from engine.task_runtime import TaskRuntime

runtime = TaskRuntime("runtime.sqlite3")
project = runtime.create_project("文档管理")
contract = runtime.import_contract(project["id"], openapi_document, page_mapping)
run = runtime.start_run(
    project["id"],
    contract["id"],
    "生成文档管理页面，优先使用 B 分栏",
    request_key="demo-001",
)

# run["status"] == "waiting_decision"
# run["pendingDecision"] == {"id": "layout-choice", "version": 1, ...}
completed = runtime.submit_decision(
    run["id"], "layout-choice", version=1, choice="B"
)
assert completed["activeRevision"]["layout"] == "split"

snapshot = runtime.snapshot(run["id"])
history = runtime.events(run["id"], after=0)
runtime.close()
```

重复使用 `request_key="demo-001"` 会返回原运行，不会创建第二个运行或重复事件。旧 A 候选仍保留在 `snapshot()["candidates"]` 中。

## 验证

从 `frontcraft` 目录运行：

```powershell
python -m unittest discover -s tests -v
```

第三切片于 2026-12-18 通过 **38 项**测试，覆盖幂等启动、重启恢复、事件序号、过期决策拒绝、B 激活、HTTP 错误映射、SSE 续读、局部修改和回退、Vue 样式生成、工具记录、调用预算、固定模式状态、取消任务及原有 M1 回归。

## HTTP/SSE 适配层

`apps.api.server.create_server()` 已把运行时包装成不依赖第三方包的本地 HTTP 服务。工作台统一在以下路径前加 `/api`，例如 `POST /api/projects`。本地脚本仍可使用原路径。

- `POST /projects`
- `POST /projects/{id}/contracts`
- `POST /projects/{id}/runs`
- `GET /runs/{id}`
- `POST /runs/{id}/decisions`
- `POST /runs/{id}/cancel`
- `GET /runs/{id}/events?after=N`
- `GET /runs/{id}/events?after=N&follow=1`
- `POST /runs/{id}/revisions`
- `GET /revisions/{id}`

### T10 等待决策与重连

默认 `after=N` 回放序号大于 N 的事件后结束。`follow=1` 在等待选择时保持连接，游标取 `after` 和 `Last-Event-ID` 的较大值。每 10 秒空闲时发送心跳注释。提交决策后推送新增事件并结束。之后的版本修改由工作台主动请求快照和增量事件，不做跨窗口实时推送。

工作台按任务 ID 和序号去重。断线后约 1.5 秒重新读取快照，补读缺少的事件，等待选择时重新订阅。服务暂时不可用时保留上次任务 ID，404 时才清除失效记录。重连不重新提交需求或决策，不覆盖当前输入草稿。重复布局选择返回 409。

### T07 B 分栏固定响应编辑

选定 B 后，`POST /runs/{id}/revisions` 接受两种互斥的 JSON 请求。`baseRevisionId` 取当前 `activeRevision.id`。

```json
{"baseRevisionId":"revision-…","instruction":"突出失败原因"}
```

```json
{"baseRevisionId":"revision-…","restoreParent":true}
```

- 修改只在 `detail.emphasizeFailure` 写入布尔值。当前识别“突出失败原因”“让失败原因更醒目”和设计文档中的完整例句。未识别指令返回 400，过期基准、重复强调、无父版本回退或修改 A 返回 409。
- 修改与回退均创建新的不可变子版本。回退复制当前父版本的规格，保留全部历史。再次回退会切换到上一次操作前的样式。最初两份 A/B 候选保持不变。
- `GET /revisions/{id}` 返回版本、父版本 ID、合成文档和相对父版本的 `sourceDiff`。差异在读取时由当前生成器重建，尚未归档不同生成器版本的历史源码。工作台用固定组件预览规格，独立工程由 Vue 生成器输出。
- 同一任务内应用和回退时保留名称、状态、页码与选中文档。刷新可恢复活动版本和时间线，预览筛选和页码只保存在当前页面。

### 固定响应工具与调用记录

`engine/design_agent.py` 定义 `ModelAdapter.next_call(stage, instruction, observation)`。`TaskRuntime` 默认使用 `FixedAdapter`，仅在本地执行已限定的步骤。测试可通过 `adapter=` 注入离线响应。HTTP 端没有开放自选模型或工具的入口。

| 操作 | 调用及其结果 | 记录位置 |
| --- | --- | --- |
| 创建任务 | `inspect_contract` 核对已映射的列表和详情操作 ID，再交给 `propose_variants` 生成 B、A 两份 PageSpec | `candidates.ready` |
| 修改 B | `render_revision` 只允许把 `/detail/emphasizeFailure` 设为布尔值 `true`。生成源码差异仍在读取版本时完成 | `revision.edited` |
| 重复启动、回退、取消 | 读取现有记录或复制父版本规格，不重新调用适配器 | 沿用原有事件语义 |

工作台在时间线中展开 `payload.toolCalls`，显示工具名称、输入摘要和结果。摘要不复制用户需求全文和契约正文。历史任务没有该字段时仍可回放。固定响应下每次新建任务调用两次工具，每次有效修改调用一次，尚未计量真实模型用量。工具名称、顺序或参数不符合约定时，请求失败且不创建新版本。

### T13 固定响应的执行状态和工具预算

工作台用快照的 `execution` 展示本次任务的真实模型调用次数和检查状态。固定模式下 `modelCalls` 为 0，`checks.build` 和 `checks.browser` 均为 `not_run`。完成设计选择后仍会显示“未执行”。开发期间单独进行的测试不会作为某次任务的检查结果。

创建候选和每次编辑各自使用独立的调用预算。每轮最多 20 次工具请求，最多 600 秒活动时间。等待选择、读取快照、重复请求键和回退不消耗工具次数。在调度前和同步调用返回后检查上限。超限返回 HTTP 422 和 `budget_exhausted`，丢弃本轮结果并保留原有版本。同步执行中的操作无法强制中断。用缩小次数上限及模拟时钟测试边界，未接入计费服务。

### 取消等待中的任务

在工作台点击“取消任务”，或向 `POST /runs/{id}/cancel` 提交 `{}`。`waiting_decision` 转为 `cancelled`，清除待选项，保留两份候选并发送 `run.cancelled`，随后关闭订阅。重复取消会返回相同快照。取消后选择布局、对已完成任务发起取消均返回 409。可以开始新任务。当前同步生成阶段还不能中途停止。

## Vue 工作台

Vue 工作台位于 `apps/workbench`，复用 M1 锁定的 Vue/Vite/TypeScript 版本，不增加 UI 组件依赖。默认启动方式使用固定响应。输入需求后创建项目与 run，展示 B/A PageSpec 候选，用户选择后激活选中的版本，并查看事件时间线。最近 run ID 保存在浏览器 `localStorage`；刷新页面会从 API 恢复快照并重新读取事件。

推荐在 `frontcraft` 目录构建后启动单进程工作台，打开 [本地工作台](http://127.0.0.1:8000)。

```powershell
npm --prefix apps/workbench run build
python -m apps.api --db "$env:LOCALAPPDATA\FrontCraft\runtime.sqlite3" --port 8000 --workbench
```

开发时可在两个 PowerShell 窗口分别启动 API 和 Vite，打开 [开发工作台](http://127.0.0.1:5173)。Vite 保留浏览器请求的 Host，并将 `/api/` 代理到 `127.0.0.1` 的指定端口。

```powershell
Set-Location ./frontcraft
python -m apps.api --db "$env:LOCALAPPDATA\FrontCraft\runtime.sqlite3" --port 8000
```

```powershell
Set-Location ./frontcraft/apps/workbench
$env:FRONTCRAFT_API_PORT = '8000'
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

## 当前限制

- 服务仅供本地演示，默认绑定 127.0.0.1。浏览器同源检查无法验证调用者身份，请勿对公网开放。
- 尚未持久化截图、源码包和检查产物登记表。
- 暂不支持开放式自然语言编辑、执行中断及自动修复预算。
- `fixed` 运行模式仅用于 M2 流程回放，不能代表真实模型调用。
- 工作台默认离线。真实验收需手动启用，不与独立 T14 试验共用授权或计量。浏览器不接收密钥。

## 工作台复跑与验收

在 `frontcraft` 目录执行，使用已安装的依赖。浏览器脚本短时占用 5280、5281 端口，重启临时 API 验证恢复，退出时关闭 API 和 Vite。

```powershell
npm --prefix apps/workbench run build
$env:PW_LOCAL = "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright"
$env:PYTHON_EXE = (Get-Command python).Source
node tests/workbench_browser.cjs --built
node tests/workbench_browser.cjs --simulated
node tests/workbench_browser.cjs --live-fixture
```

`--built` 先检查单进程构建版，再跑固定响应的开发代理回归。`--simulated` 使用开发代理和离线模拟。脚本会主动停止并重启 API，期间 Vite 会记录连接中断和拒绝连接。

2026-12-18 本地 Chrome 结果

1. 等待选择时中止 API，用同一 SQLite 文件重启。候选未变，工作台重连，另一个客户端选择 B 后时间线恰好显示第 1–5 条，重复选择返回 409。离线刷新后恢复同一任务。
2. 筛选失败、翻到第 2 页、选中 `doc-001`，输入“突出失败原因”。左边框由 1px 变为 4px，源码差异可见。回退变回 1px，筛选、页码和选中项未变。刷新后保留回退版本和 7 条事件。
3. 390px 无横向溢出。按“接入”和失败状态筛选后能打开 `doc-017` 抽屉，应用修改后名称保留，支持关闭按钮和 Escape。
4. 另行在临时目录生成编辑后的 B 工程，复用工作台依赖，通过类型检查、构建与 Chrome 检查。`doc-017` 的原因得到强调，`doc-022` 缺少原因时显示常规提示，768px 可打开抽屉。此项未重跑 Docker 构建。
5. Chrome 中展开工具摘要，可查看 `inspect_contract`、`propose_variants` 和 `render_revision`。重载后记录仍可读取。两个标签页打开同一等待选择的任务，一侧取消后两侧均显示 4 条事件并保留候选，刷新后仍为已取消。选择、回退和取消后均显示真实模型调用 0 次，构建和浏览器检查未执行。

<a id="t14"></a>

## T14 云端模型试验（独立真实调用已验收）

第四切片于 2026-12-18 确认云端 API 方向，当时工作台仅使用 `fixed`。独立测试把模拟传输注入 `ResponsesAdapter`，由 `DesignAgent` 执行本地契约检查、生成候选和修改分栏。即使模型推荐 A，候选顺序仍为 B、A。推荐结果不能替用户激活版本。

在 `frontcraft` 目录运行下列命令。`--check-key` 只检查试验进程中的 `DEEPSEEK_API_KEY` 是否非空，不显示密钥，也不验证账户权限。`--model` 仅打印两个 JSON 请求，不读取凭证。两种模式均不联网。`deepseek-flash` 是已批准的试验模型。

```powershell
python -X utf8 -m evals.t14 --check-key
python -X utf8 -m evals.t14 --model deepseek-flash
python -m unittest discover -s tests -p test_responses_adapter.py -v
python -m unittest discover -s tests -v
```

若 Windows 用户级变量已配置而终端未继承，可在本次 PowerShell 会话中执行 `$env:DEEPSEEK_API_KEY = [Environment]::GetEnvironmentVariable('DEEPSEEK_API_KEY', 'User')`，再运行检查。

| 顺序 | 合成需求原文 | 上下文 | 允许的工具 |
|---|---|---|---|
| 1 | 我需要逐条核对文档详情，切换文档时希望列表一直可见。 | `listDocuments`、`getDocument` 两个操作名 | `recommend_layout` 仅返回 A 或 B，或 `unsupported` |
| 2 | 请把文档解析失败的原因标得更醒目，保留当前筛选和选中项。 | `layout` 为 `split` | `highlight_failure` 或 `unsupported`，均无参数 |

请求还包括意图判断说明、工具定义和模型设置。每次输出上限 256 tokens。[DeepSeek 官方兼容说明](https://api-docs.deepseek.com/zh-cn/guides/responses_api/) 指出服务端会忽略 `parallel_tool_calls` 和 `store` 参数。适配器在本地要求恰好一次工具调用。不附带真实文档、完整契约、源码、截图或聊天记录。局部修改只允许把 `/detail/emphasizeFailure` 设为 `true`。

`ReviewedTrial` 按顺序校验完整请求体，独立的 `evals.deepseek_trial` 还校验两条已批准请求的 SHA-256。真实请求固定发送到 DeepSeek 的 `/responses`，不跟随重定向或自动重试。`--run` 才会尝试联网。发送前先在 `artifacts/t14-deepseek.jsonl` 独占创建记录并写入 `pending`；已有该文件时不会开启第二轮。超时或结果不明时保留记录、停止试验并人工核对用量。不要删除记录来重试；新一轮需重新批准。

本轮预算 ¥0.05，最多两次，每次最多输出 256 tokens。对短小的固定请求，每次预留 8,192 输入 tokens，按[官方价格表](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)的高峰、无缓存价格计算，共预留 ¥0.036864。输入预留是本地估算，不是服务端限额；每次拿到用量后更新估算并校验预留。实际扣费以平台账单为准。

### 2026-12-18 真实验收结果

| 请求 | 输入 tokens | 输出 tokens | 按高峰无缓存价估算 | 结果 |
|---|---:|---:|---:|---|
| 布局推荐 | 401 | 33 | ¥0.001066 | 推荐 B；候选顺序仍为 B、A |
| 局部修改 | 375 | 17 | ¥0.000886 | 只设置 `/detail/emphasizeFailure`，布局及其余配置不变；生成的 Vue 源码含对应样式 |
| 合计 | 776 | 50 | ¥0.001952 | 两次调用，无重试 |

本地 JSONL 记录保留请求摘要、响应结果与 token 用量，不含密钥、认证头、需求正文或原始响应。记录目录已被 Git 忽略。执行 `Get-Content -LiteralPath artifacts/t14-deepseek.jsonl -Encoding utf8` 可在 `frontcraft` 目录复核结果，无需再调用 API。

第四切片通过 53 项 Python 测试（含 11 项适配器和 4 项独立试验测试）。该切片未重跑 Chrome 或 Docker，也未将真实模型接入工作台。

## 第五切片：模拟工作台与按任务持久化用量

常规入口 `python -m apps.api` 保持固定响应。回归脚本使用 `--simulated` 时，由测试入口 `tests.workbench_simulation` 注入本地模拟传输；不读取凭证、不发出云端请求。运行模式随任务保存，不因服务重启或切换测试入口而改变。B 分栏固定为主线，A 仅作对照，即使模拟模型推荐 A 也不改变展示顺序或自动选版。

快照的 `execution.simulation` 展示调用次数、已报告的输入和输出 tokens，以及用量未知的次数。统计来自该任务的 SQLite 事件，不跨任务累加；选择、回退和读取不会增加次数。用量未知不等于零用量。真实模型调用始终显示 0，构建和浏览器检查仍显示未执行，这些字段只描述该任务，不代表开发回归结果。

模拟局部修改被拒绝时，如果适配器已尝试调用，则保存 `simulation.rejected`，不产生新版本。工作台补读快照和事件，继续显示原错误，保留当前筛选、页码、选中文档和修改要求，不会自动重发修改。模拟候选创建失败时不创建任务，暂不提供该失败的跨任务统计。

2026-12-18 验收：**56 项 Python 测试通过**，工作台类型检查和生产构建通过，固定与模拟两轮 Chrome 回归通过，390px 下均无横向溢出。模拟回归覆盖“不支持的修改”返回 HTTP 400、保持版本 1、时间线增加一条拒绝事件，以及刷新后仍显示两次模拟调用。Python 回归另覆盖模拟超时后重启仍保留未知用量。本轮不重跑 Docker，也没有新增真实模型调用。

## 第六切片：工作台同源访问

默认 API 不托管页面。`--workbench` 仅开放 `dist` 的首页和 `assets` 下符合构建命名规则的 JS、CSS。工作台的 JSON、事件回放和实时订阅统一走同源 `/api/`。旧的 `VITE_API_BASE` 不再控制客户端请求地址。开发和构建版分别使用 5173 和 8000 端口时，浏览器会分别保存最近任务 ID。

API 的 JSON、SSE 和 OPTIONS 响应均已移除跨域允许头。新旧 API 路径使用相同的来源检查。浏览器有 Origin 时须与 HTTP Host 一致，跨来源的 Fetch Metadata 也会触发拒绝。正常的跨源读写请求返回 403。无浏览器来源标记的本机脚本仍可调用接口。空闲的实时订阅先发送 `: connected` 注释，避免 Vite 等待首个心跳，事件序号保持不变。

2026-12-18 验收通过 61 项 Python 测试、工作台类型检查与构建。Chrome 验证了构建版 B 选版和刷新，以及开发代理下固定与模拟模式的断线重连、编辑回退和双标签取消。两轮 390px 回归的横向溢出均为 0。Windows 延迟发送请求体的跨源 POST 重复 10 次均收到 403。

第六切片时真实模型仍未接入工作台。T14 已用完的两次调用授权不再复用。

## 第七切片：逐次审批与离线预算演练

默认“开始设计”不变。点击“审批演练”，检查需求、操作名或布局、工具定义和完整拟发送请求，再点击“仅确认本次”。选择 B 后，局部修改需再次预览确认。取消或 Esc 不计次数；预览前创建的本地项目、契约和策略记录仍保留。回退、刷新、布局选择不触发模拟调用。真实模型次数为 0。

- `GET /api/model/status` 报告当前模型策略与真实发送不可用状态。`POST /api/model/approvals` 保存项目、模型、范围、预算和次数限制，不授权发送；`GET /api/model/approvals/{id}` 可核对尝试记录。
- `POST /api/model/preview` 产生仅对本次内容有效的五分钟确认标识。新预览替换旧标识，`POST /api/model/dismiss` 撤销对应标识。设计时绑定契约和请求键，修改时绑定任务及基础版本。提交时再次比对本地构造的完整请求。确认标识不写入任务事件，SQLite 仅保存其摘要。
- `mode=review` 只使用内置响应。按 T14 冻结的演练费率，输入与输出分别按每 token 2 和 8 微元模拟。每次预留 8192 输入及 256 输出，合计 ¥0.018432；实际模拟用量返回后计入任务累计。预算 ¥0.05、最多 5 次，任一限制先到即停。模拟金额不是实时价格或服务商硬性限额。
- SQLite 在模拟调用前提交预留。没有用量的中断、超时或超出预留时停止后续尝试，不自动重试。工具不支持但返回有效用量时仍计一次，不创建新版本。审批记录不保存完整请求、响应或密钥；原有任务表仍在本机保存需求文本。
- 浏览器的确认标识仅用于防止误操作和重复提交，不能认证本机程序。未显式启用真实模式时，即使配置了环境变量，工作台也不会读取密钥，`mode=live` 仍返回 409。真实发送需独立可信的本地授权入口，且新的付费调用必须另行批准。

2026-12-18：76 项 Python 测试通过，类型检查与构建通过。按上方“工作台复跑与验收”的命令复跑。`--built` 另验证审批演练的取消、Esc、设计与修改分别确认、回退、刷新后计量不变和 390px 对话框。开发模式固定、模拟两轮 Chrome 回归均通过，无横向溢出。本轮未运行 Docker，未调用云端。

## 第八切片：工作台逐次终端确认

[启动步骤](m5-api-and-startup.md)。仅本机 Windows 的 `--workbench --live`、`127.0.0.1`、交互终端和 `%LOCALAPPDATA%\FrontCraft\runtime.sqlite3` 组合允许启动真实验收。API 进程从 `DEEPSEEK_API_KEY` 取凭证，浏览器与任务表不保存凭证。启用服务本身不产生模型请求。默认“开始设计”和“审批演练”仍离线。

| 顺序 | 固定合成需求 | 上下文 | 允许的业务工具 |
|---|---|---|---|
| 1 | 我需要逐条核对文档详情，切换文档时希望列表一直可见。 | `listDocuments`、`getDocument` | `recommend_layout` |
| 2 | 请把文档解析失败的原因标得更醒目，保留当前筛选和选中项。 | `layout: split` | `highlight_failure` |

- 两次请求均限定 `deepseek-flash`，包含固定意图说明、工具定义及 `unsupported` 选项。按紧凑 UTF-8 JSON 校验整份请求 SHA-256。不会把用户输入框里的任意需求、契约正文、文档、代码或截图作为模型输入。模型推荐记录在工具摘要，不改变 B/A 顺序，不自动选版。第二步必须在同一任务选 B 后进行，选 A 或取消无法重新领取第一次额度。
- `GET /api/model/status` 的 `live.available` 表示服务启用了真实发送，`live.canStart` 表示还可开始第一次真实设计。`POST /api/model/approvals` 默认 `mode=review`；真实策略必须显式 `mode=live`，与演练不能互换。旧库自动为历史策略标记 `review`。
- 浏览器先预览，再提交设计或修改。服务在原终端展示完整请求体、目标、摘要、预算和单次随机码。只允许一个待确认提示，等待时可读取任务和撤销预览。回车、输入错误均取消，不计次数。超时后即使输入正确也不会发送；若提示仍在等待，请按回车结束。不要将确认码发到聊天或网页。终端确认不提供多用户身份认证。
- 首次预留后，SQLite 唯一索引把整轮验收绑定到同一个审批。确认后在事务内复查归属、基础版本或请求键、有效期和尝试记录。每次发送前落盘预留 ¥0.018432；输入/输出沿用 2/8 微元每 token 的冻结估价，最多两次、总估算预算 ¥0.05。不能用新项目、换任务或重启补充额度。不能删除或替换账本以重试。
- 请求仅发往 `api.deepseek.com` 的 `/responses`，不重定向、不自动重试。未知用量返回 502 并停发，超限或未结算也停发。已报告的用量即使工具结果被拒绝也照计。`execution.live` 展示累计用量和估算金额；第一步失败未创建任务时，可用终端显示的审批 ID 查询 `GET /api/model/approvals/{id}`。此前 T14 记录不变。

`--live-fixture` 使用临时数据库、本地终端替身和合成响应，不会发起真实调用。离线回归不代表已通过付费验收。

2026-12-18 离线结果：86 项 Python 测试通过，工作台类型检查与构建通过。Chrome 固定响应与构建版审批演练、模拟模型、真实流程本地替身三轮通过，390px 横向溢出均为 0。未重跑 Docker。第八切片离线回归期间未进行真实调用。

<a id="live-recovery"></a>

## 第九切片：恢复真实验收任务

从仓库根目录运行 `./Start-LiveWorkbench.ps1`，使用同一 Windows 用户的本机账本。浏览器仍优先恢复最近打开的任务。若它与本轮验收任务不同，可在需求区手动切换。切换时关闭原任务的 SSE 订阅，读取任务、当前版本和时间线，保留本页尚未提交的需求草稿。工作台校验时间线完整后才切换任务并更新浏览器最近任务 ID。时间线读取失败时保留原任务，恢复其待选版订阅，可再次点击恢复。刷新页面不会保存未提交的草稿。

`GET /api/model/status` 的 `live` 字段由 SQLite 中首次预留绑定的审批和任务共同决定。状态接口不返回审批 ID。

| 服务和账本状态 | `canStart` | `runId` | `canContinue` | 其他任务或空白页的入口 |
|---|---|---|---|---|
| 未启用真实服务 | false | null | false | 隐藏 |
| 已启用，尚无预留 | true | null | false | 真实验收 · 固定样例 |
| 已预留，任务未创建成功 | false | null | false | 提示核对终端记录和用量 |
| 审批有效，待选版或已选项目当前的 B 版 | false | 任务 ID | true | 继续真实验收 |
| 已取消、选 A、额度耗尽、停发或版本已过期 | false | 任务 ID | false | 查看验收记录 |

恢复只发送 GET 请求。读取模型状态失败时显示错误并关闭真实验收入口，刷新后可重试读取。恢复和选择布局均不增加模型调用次数。第二次请求仍需在同一任务选 B、点“应用修改”，核对预览并在启动服务的终端确认。

**2026-12-18 离线回归**　89 项 Python 测试、工作台类型检查和生产构建通过。Chrome 固定响应、模拟模型、真实流程本地替身三轮通过，390px 下横向溢出均为 0。替身回归覆盖清除最近任务、切换任务、保留草稿、时间线不完整后重试、禁用过期版本的修改按钮、读取历史记录和模型状态异常。恢复期间观察到 0 次 POST，替身测试云端调用 0 次。一次串行回归在固定响应重连阶段异常退出，原因未确定。按[工作台复跑步骤](#工作台复跑与验收)逐条重跑三种模式均通过，临时端口已释放。本轮未重跑 Docker 构建。

**工作台真实验收进度（2026-12-18）**　本机账本已记录第 1 次设计请求，输入 401 tokens、输出 33 tokens，按冻结费率估算 ¥0.001066。任务为 `waiting_decision`，尚未选版，第二次修改请求尚未发送。此处与第四切片的独立 T14 试验分开计量。
