# M3-A · 固定版本隔离构建

设计任务的 `succeeded` 表示已选布局，不代表工程可构建。构建是单独的显式检查，不随选择、编辑、回退、恢复或读取自动执行。当前仅接受固定响应模式、项目和任务都选中的文档样例 A/B 版本（含 B 的失败原因强调样式）。浏览器检查已在 M3-B 接入；修复循环和导出门禁仍不在本切片内。

## 本机复跑（PowerShell）

从仓库根目录进入 `frontcraft`。工作台需已安装锁定依赖。本机须有 M1 的 Node 24.15.0 bookworm-slim 镜像，以及包含 Linux x64 glibc 依赖的 npm 内容缓存。Windows 的普通 npm 安装不一定包含 Linux 原生包。下列命令不下载镜像或补齐缓存。

```powershell
Set-Location frontcraft
npm --prefix apps/workbench run build
if ($LASTEXITCODE -ne 0) { throw '工作台构建失败' }
$cache = npm config get cache
if ($LASTEXITCODE -ne 0 -or !$cache) { throw '未找到 npm 缓存配置' }
python -m apps.api --db "$env:LOCALAPPDATA\FrontCraft\m3-demo.sqlite3" --port 8001 --workbench --build-cache "$cache"
```

在 [本机工作台](http://127.0.0.1:8001) 点击“开始设计”，选择 **B**，复制页面状态栏的 `run-...`。在第二个 PowerShell 窗口执行：

```powershell
$api = 'http://127.0.0.1:8001/api'
$runId = Read-Host '任务 ID（run-...）'
$run = Invoke-RestMethod "$api/runs/$runId"
$revisionId = $run.activeRevision.id
if (!$revisionId) { throw '请先选择布局' }
$check = Invoke-RestMethod -Method Post -Uri "$api/revisions/$revisionId/build" -ContentType 'application/json' -Body '{}' -TimeoutSec 180
$check
Invoke-RestMethod "$api/checks/$($check.id)"
(Invoke-RestMethod "$api/revisions/$revisionId").buildChecks
(Invoke-RestMethod "$api/runs/$runId").execution.checks
```

刷新页面查看“构建”和时间线。应用“突出失败原因”后，新版本应为“未执行”；重新读取当前版本 ID 后再请求检查。使用旧版本 ID 返回 409，旧报告仍可读。回退产生新版本，即使同规格也不继承结果。停止服务用 Ctrl+C。省略 `--build-cache` 可复跑禁用路径。不要使用真实验收启动脚本或账本；不能同时启用 `--live`。

## 判读结果

- `POST /api/revisions/{id}/build` 同步返回 201 表示已登记检查，**不表示检查通过**。仅接受空 JSON 对象，不接受命令、镜像、路径或查询参数。单个运行时同一时刻只允许一个检查，并发请求返回 409。构建期间允许读取和编辑，后完成的检查仍归原版本。
- `GET /api/runs/{id}` 的 `execution.checks.build` 只反映当前版本最近一次完成的结果。无记录为 `not_run`；`blocked` 为未启用、模板/缓存/镜像/运行器不可用或超时；`failed` 为类型或构建失败；`passed` 必须是容器正常退出且收到构建产物哈希。`browser` 同样按当前版本最近一次浏览器报告取值；无记录为 `not_run`。
- `GET /api/revisions/{id}` 的 `buildChecks` 按登记顺序保留每次报告。`check.*` 事件带 `revisionId` 和 `checkId`；`GET /api/checks/{checkId}` 返回同一份 SQLite 证据。`sourceHash` 沿用 M2 的规格哈希，`projectHash` 是整份工程文件映射的 SHA-256，`outputHash` 是容器内构建产物校验清单的 SHA-256。失败时保留阶段、摘要和可用的退出码，类型错误只提取已知文件的首个位置与错误码。不存原始日志、宿主路径或构建目录。
- 固定镜像摘要，限制本机 Docker Desktop Linux 管道或本地 Linux socket。按锁文件 SHA-512 筛选缓存内容，与固定工程一起通过标准输入传入，不挂载宿主目录。不拉取、断网、非 root、只读根、临时可写目录、2 CPU / 2 GiB / 128 PIDs。离线安装禁用依赖脚本，再依次执行模板的 `vue-tsc` 和 Vite。容器内限时 120 秒，宿主 CLI 等待 150 秒；Docker 引擎若在启动前卡住，`--rm` 不能保证回收，此时先检查 Docker Desktop，勿连续重试。

<a id="m3-docker-acceptance"></a>

## 2026-12-18 真实 Docker 验收：4/4 通过

使用临时 SQLite 和本机 API，先选 B，依次检查原版、应用“突出失败原因”的修改版和回退版；另建固定响应任务选择 A。每次都从 `not_run` 开始，单独请求构建。四次均在断网容器内完成锁定依赖安装、类型检查和 Vite 构建，退出码均为 0。下表耗时从发出构建请求到收到检查报告，不含创建任务及后续查询。

| 版本 | 耗时 | 工程 SHA-256 前 16 位 | 产物清单 SHA-256（完整） |
|---|---:|---|---|
| B 原版 | 4.68 s | `670fdf193828cd67` | `a4d885694c7ece5caf8a68c1e198faec4710b14017446390a0650398813cacae` |
| B 突出失败原因 | 4.04 s | `d3bad1bae9fbe8ca` | `400e40450070df58b34e944a25bdc9331233907384f360da2728a52feb104940` |
| B 回退版 | 3.78 s | `670fdf193828cd67` | `a4d885694c7ece5caf8a68c1e198faec4710b14017446390a0650398813cacae` |
| A 对照 | 3.89 s | `299112a9c32e581b` | `3f34ec77155aa11cbcf7a4784a68c4fd2594c60fab3227bfd37fc71406aba2e0` |

- **复现与归属**：按完整值比较，B 原版与回退版的规格、工程和产物哈希均相同，修改版与 A 各不相同。四个版本 ID 和四个检查 ID 互不重复；每条 `check.passed` 均指向对应的版本与报告。重启 API 后四份报告、版本检查历史、两个任务快照和事件序列均与重启前一致。复验后临时数据库已释放，不在日常账本中保留测试记录。
- **隔离与回收**：Docker Server 29.10.1，Linux amd64，Node 24.15.0。旧探针已不在容器列表。使用相同运行参数的独立探针测得 UID 1000、仅 `lo`、根目录只读、`/tmp` 为 512 MiB tmpfs、2 CPU / 2 GiB / 128 PIDs、无有效 capabilities、`NoNewPrivs=1`。探针内 1 秒超时退出 124。探针和每次构建退出后，按固定镜像查询均无残留容器。
- **边界**：模型调用 0 次，生成工程当时尚未执行浏览器检查。本次没有给真实工程注入类型或打包错误，也没有等待生产配置的 120/150 秒超时；这些错误分支由离线测试覆盖。

## 2026-12-18 前期验证与阻塞记录（已解除）

- 从 `frontcraft` 执行 `python -m unittest discover -s tests`：101 项通过。`npm --prefix apps/workbench run build` 类型检查及生产构建通过。按 [M2 工作台复跑步骤](m2-runtime.md#工作台复跑与验收) 运行 `node tests/workbench_browser.cjs --built`：首次在 SSE 订阅等待超时，原因未确定；带时序追踪和原命令各复跑一次均通过，覆盖禁用提示、刷新和 390px 横向溢出 0。不是对生成工程的浏览器验收。
- 首次验收（补齐缓存前）：临时数据库 + 本机 npm 缓存，B 原版、修改版、回退版均返回 `blocked / install`；三个版本分别登记，原版和回退版工程哈希相同，修改版不同，模型调用为 0。缺 `@rolldown/binding-linux-x64-gnu@1.5.1` 与 `lightningcss-linux-x64-gnu@1.33.0`。独立 Docker 隔离探针停在 `Created`，未获得运行证据。当时未完成真实容器内构建；通过、类型错误、构建错误及超时分支仅用离线替身验证，不能用 M1 的历史结果替代。

### 2026-12-18 补齐缓存后复验

按锁文件下载上述两个原生包，校验 SHA-512 后通过 `npm cache add --offline` 写入缓存。运行器筛选的 50 个 Linux x64 glibc 包均通过复核，锁文件未变。7 项运行器测试通过。

使用临时 SQLite 和实际本机 API 检查 B 原版、突出失败原因版、回退版、A 对照。四次均通过缓存预检，但 Docker CLI 返回 1，报告为 `blocked / docker`，无产物哈希。B 原版与回退版工程哈希相同，修改版不同；四份报告和两个任务快照在服务重启后读取一致，模型调用为 0。临时数据库已释放。

复验时 `wsl --list --verbose` 显示 `docker-desktop` 为 `Stopped`，本机 `dockerDesktopLinuxEngine` 管道不存在。引擎就绪后的结果见[真实 Docker 验收](#m3-docker-acceptance)。

<a id="m3-browser-acceptance"></a>

## M3-B：本机 Chrome 自动检查

B 分栏是主线，A 表格/抽屉作为对照。不启动浏览器 Docker 镜像，不调用模型。仅允许固定响应任务中同时被项目和任务选中的当前版本，**且该版本最近一次 Docker 构建为 `passed`**。没有构建或最近构建未通过，浏览器请求返回 `409`，不创建报告、不启动 Chrome。已登记的报告不会随修改或回退复制到新版本。

### 启动与复跑

在 `frontcraft` 下运行。Docker 及其离线缓存按上文准备；本机还需 Node.js 24、Chrome、已安装的 Playwright 包，以及含有**宿主平台**锁定依赖的 npm 缓存。Linux Docker 原生包缓存不能替代 Windows 宿主的原生包缓存。以下示例的 `$pw` 是本次验收使用的 Playwright 目录；若安装在别处，替换成对应的包目录。

```powershell
npm --prefix apps/workbench run build
$cache = (npm config get cache).Trim()
$pw = "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright"
$evidence = "$PWD/artifacts/m3-browser"
python -m apps.api --db artifacts/m3-browser.sqlite3 --port 8001 --workbench `
  --build-cache $cache --browser-cache $cache --browser-evidence $evidence --playwright-path $pw
```

打开 `http://127.0.0.1:8001`，用固定响应创建任务并选择 B。按上文的 PowerShell 步骤对当前版本发起构建。构建通过后刷新工作台，点击「执行浏览器检查」。也可直接请求 API：

```powershell
$report = Invoke-RestMethod "$api/revisions/$revisionId/browser" -Method Post -ContentType 'application/json' -Body '{}'
Invoke-RestMethod "$api/browser-checks/$($report.id)"
(Invoke-RestMethod "$api/revisions/$revisionId").browserChecks
```

`POST` 只收空 JSON 对象，不能指定命令、地址或路径。报告包括 `revisionId`、`sourceHash`、`buildCheckId`、套件版本、检查结果、浏览器版本、视口断言及截图相对路径和 SHA-256。`GET /api/revisions/{id}` 保留旧版的报告历史。截图不通过 HTTP 提供，只在配置的本地证据目录读取；SQLite 重启恢复的是报告与文件引用，若迁移或备份需同时保留证据目录。浏览器检查和 Docker 构建在同一服务实例内互斥，检查中可读任务，也可切换版本；结果始终登记到发起检查的版本。

自动复跑工作台的门槛、触发、报告、截图哈希和刷新恢复（安装且缓存已就绪）：

```powershell
$env:PW_LOCAL = $pw
$env:FRONTCRAFT_NPM_CACHE = $cache
$env:FRONTCRAFT_BROWSER_EVIDENCE = $evidence
node tests/workbench_browser.cjs --built --checks
```

### 2026-12-18 验收记录

- B 原版及 A 对照都先通过真实 Docker 构建，再在 Chrome `159.0.8154.107` 上通过 T06/T08。工作台端到端回归另外验证了 B「突出失败原因」版先构建再点检查、结果刷新后仍可见。未构建的版本实际返回 `409`。
- T06 验证列表加载、筛选请求遇到 500 后用原查询重试、空结果、详情 404 后重试同一文档、快速切换详情时旧响应不能覆盖新状态。故障由 Playwright 拦截本机合成请求产生，不访问真实接口。
- T08 六个宽度均有长文件名截图，横向溢出均为 0。B 在 1440/1280/1024px 为分栏，在 1023/768/390px 为抽屉；A 六档均为抽屉。抽屉检查 Escape、关闭按钮、焦点回到原操作以及键盘重新打开。验收结束后未观察到本次 Vite 或 Playwright Chrome 进程残留。
- Node 仅在临时目录从固定模板装配工程，执行离线 `npm ci`、忽略生命周期脚本，Vite 仅监听回环地址。页面请求限制为本地测试来源，不继承模型凭证，使用临时 Chrome 会话。宿主 Chrome **不是容器隔离**，不能用该入口运行模型生成代码、不受信任的工程或外部网页。只验证了该宿主 Chrome；未覆盖其他浏览器、强杀系统进程、自动修复或付费调用。
- 环境缺失报告为 `blocked`（例如 `environment`、`install`、`vite`、`chrome`、`timeout`），不算页面断言失败。模板文件与构建的工程哈希不一致时先重建。断言失败时报告阶段和已完成的视口证据；不保存原始日志、页面源码和宿主绝对路径。


## M3-C：固定故障修复演练

演练只接受固定 B 文档规格和 `long-name-overflow`、`unrepairable-overflow` 两个夹具。两者均在可信固定工程构建完成后，由本机浏览器检查器注入受限 CSS；夹具标记不进入 PageSpec 或 Docker 构建输入。浏览器检查失败后才会生成独立子版本，并重新构建后执行完整 T06/T08 检查。长文件名夹具只允许一次预定义修复（移除注入），不可修复夹具保持注入并在重复 390px 溢出后停止。最多修复 3 次。失败报告保留浏览器版本、边界测量和截图哈希；基础设施 `blocked` 不算修复次数。演练不调用模型，不接受任意 CSS/脚本/URL/路径输入。

从 `frontcraft` 目录执行，需 Docker、Chrome、Node/npm、离线依赖缓存和 Playwright：

```powershell
$cache = (npm config get cache).Trim()
$pw = "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright"
$evidence = Join-Path $env:TEMP 'frontcraft-m3c-evidence'
python -m runner.repair_drill --fixture long-name-overflow --npm-cache $cache --playwright-path $pw --evidence $evidence
python -m runner.repair_drill --fixture unrepairable-overflow --npm-cache $cache --playwright-path $pw --evidence $evidence
```

第一条预期 `passed`，第二条预期 `stopped` / `repeated_failure`；两条命令都将每个 revision 的构建、浏览器结果和截图证据路径打印为 JSON。演练报告仅在终端输出，不写入任务 SQLite；截图保存在指定本地目录。验收时确认该目录在仓库之外，避免把运行证据意外纳入提交。

### 2026-12-18 M3-C 验收记录

- `long-name-overflow`：初始版本 Docker 构建通过；Chrome 在 390px 记录 1187px 横向溢出并保留截图；新 revision 再次构建通过，六档视口与完整 T06/T08 均通过。结果 `passed`，修复次数 1。
- `unrepairable-overflow`：两版均先构建通过，再记录同一 390px、1150px 溢出和各自截图；第二次相同失败后停止。结果 `stopped / repeated_failure`，修复次数 1。
- 使用 Chrome `159.0.8154.107`；演练证据写在 `%TEMP%\frontcraft-m3c-evidence`。模型调用 0。本演练仅验证固定页面夹具，不代表任意生成代码的自动修复能力。


## M3-D：T11 本机样例 API 验收

T11 使用固定 B 文档工程和固定合成数据。复跑入口先通过 Docker 离线构建；只有构建通过且工程哈希匹配后才启动宿主 Chrome。随后 `BrowserCheck(api_mode="local-sample")` 启动绑定 `127.0.0.1` 随机端口的标准库 HTTP 服务，Vite 仅将 `/api` 代理到该固定服务。Playwright 不拦截或伪造 API 响应，只允许本地工作台来源；检查列表、名称/状态筛选、第二页及详情，并保存六档视口截图。报告附带服务端实际收到的请求方法、路径、查询参数和状态码。服务在成功、失败或异常后关闭。

从 `frontcraft` 目录复跑（需要 Docker/固定镜像、Node/npm 离线缓存、Playwright 和宿主 Chrome；不下载依赖）：

```powershell
$cache = (npm config get cache).Trim()
$pw = "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright"
$evidence = Join-Path $env:TEMP 'frontcraft-m3d-evidence'
python -m runner.sample_api_drill --npm-cache $cache --playwright-path $pw --evidence $evidence
```

通过报告的 `status` 为 `passed`，并分别包含 `build.projectHash`、浏览器结果、视口证据和 `apiRequests`。若构建未通过，浏览器与 API 不会启动。截图写到指定证据目录；报告只打印到终端，不写入工作台 SQLite。服务仅绑定回环地址，不连接公网 API，也不接受可配置主机或任意工程。宿主 Chrome 不属于 Docker 隔离范围。

### 2026-12-18 M3-D 验收记录

- 固定 B 工程先通过 Docker 离线类型检查与构建，再以同一 `projectHash` 启动 Chrome `159.0.8154.107`。T11 列表、筛选、翻页和详情均通过；服务端记录到实际 GET 请求，六档视口溢出均为 0。截图与哈希保存在 `%TEMP%\frontcraft-m3d-evidence`。
- M3-D 单元测试、Python 全量回归、工作台构建和 M3-B 工作台 Chrome 回归通过；M3-C 两个复跑分别得到 `passed` 与 `stopped / repeated_failure`。真实模型调用为 0。宿主 Chrome/Vite 和本机 API 在验收后已正常退出。
