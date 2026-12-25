# 合成工单 B：离线文案提案与确认版本 ZIP

本文演示默认离线规则。要复验显式请求审阅、模拟响应和对应 ZIP，见[工单模型模拟指南](m5-ticket-model-guide.md)。模型模拟同样不联网、不计费。

**适用范围：第 36–42 阶段，G32 功能基线。** 仅使用仓库内的虚构工单、本机回环 HTTP、离线依赖和 Chrome/Playwright。无需配置模型 Key。输入由固定中文规则解析，不是通用模型生成，不会访问导入契约的服务器。

**两条交付路径不要混用：**

| 目标 | 操作 | 放行条件 |
| --- | --- | --- |
| 包含自定义文案的工程 | 确认并保存版本 → 验收当前确认版本 → 下载确认版本 ZIP | 同一工单任务、版本、规格与工程；最新构建、浏览器检查均通过 |
| 原始固定工单工程 | 原始固定模板 → 开始隔离构建 → 下载已验证 ZIP | 沿用固定运行修订的构建门禁，不包含提案文案 |

直接体验输入和审阅时，只需构建工作台并启动本机服务。未配置运行器时不能验证或下载自定义工程，报告显示 `blocked`。

## 1. 本机前置条件

- Windows 11/PowerShell 7，仓库已检出；Python 可执行文件已在 `PATH`。
- Node.js/npm 已安装；工作台依赖锁定在 `frontcraft/apps/workbench/package-lock.json`。
- npm 缓存中已存在锁文件要求的 Windows 包和 Linux 构建包；Docker Desktop 已启动，固定 Node 镜像已在本机。脚本均使用离线模式，不会拉镜像或联网补包。
- 本机 Chrome、Playwright 已安装；Playwright 包目录直接包含 `package.json`。

先从仓库根目录设置工具路径，并构建工作台：

```powershell
$pw = "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright"
$chrome = "$env:ProgramFiles/Google/Chrome/Application/chrome.exe"
$npmCache = npm.cmd --offline config get cache
if ($LASTEXITCODE -ne 0 -or !$npmCache) { throw '本机 npm 离线缓存不可用' }
if (!(Test-Path -LiteralPath "$pw/package.json")) { throw '请把 $pw 改为本机已安装的 Playwright 包目录' }
if (!(Test-Path -LiteralPath $chrome)) { throw '请把 $chrome 改为本机 Chrome 可执行文件' }
npm.cmd --prefix frontcraft/apps/workbench ci --offline --ignore-scripts --no-audit --no-fund
if ($LASTEXITCODE -ne 0) { throw '工作台离线依赖安装失败' }
npm.cmd --prefix frontcraft/apps/workbench run build
if ($LASTEXITCODE -ne 0) { throw '工作台类型检查或生产构建失败' }
```

`ci` 只安装已有锁文件依赖，不新增依赖。若 Windows npm 缓存不完整，流程应停止并报告阻塞；不要删除 `--offline` 后重试。

## 2. 启动本机门禁服务

从仓库根目录打开新的 PowerShell 窗口，使用 `$env:LOCALAPPDATA\FrontCraft\m5-page-spec-gate` 下的新数据库；不要复用已有开发/验收数据库。`apps.api` 等模块命令需要以 `frontcraft/` 为当前目录：

```powershell
Set-Location frontcraft
$demo = Join-Path $env:LOCALAPPDATA ("FrontCraft/m5-page-spec-gate/" + [guid]::NewGuid())
$pw = "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright"
$npmCache = npm.cmd --offline config get cache
python -m apps.api --db "$demo/runtime.sqlite3" --port 8001 --workbench `
  --build-cache "$npmCache" --browser-cache "$npmCache" `
  --browser-evidence "$demo/evidence" --playwright-path "$pw"
```

在浏览器打开 `http://127.0.0.1:8001`。API 必须只监听本机回环地址；如果固定镜像、Docker、离线缓存或浏览器工具未就绪，门禁应显示 `blocked`，不可当作代码失败或通过。API Key 不会被传给 PageSpec 浏览器子进程。

## 3. 在工作台复现

1. 选择“导入外部契约”。导入 `frontcraft/examples/tickets/tickets.openapi.json` 和同目录的 `page-mapping.json`，点击“校验映射”与“确认并生成 B 预览”。其他契约不开放工单提案或工单下载。
2. 在“离线文案提案”输入下面一行，点击“生成提案”：

   ```text
   将标题改为「文档服务工单」；将页面说明改为“仅查看工单”；把处理记录标签改为「处置说明」
   ```

   每项只写一次，按“字段 + 改为/改成/设为/设置为/换成 + 引号内新文案”填写。可用「」、中文双引号或英文双引号。多项用分号或换行隔开，文案内勿使用分号或换行。单项最多 80 个字符，总需求最多 2000 个字符。只用合成数据，确认后的需求和规格会保存在本机 SQLite。
3. 核对标题、页面说明、处理记录标签的当前值和建议值。未改字段标记“未修改”。仅生成不保存，编辑输入会丢弃旧提案。可用以下负例复核：
   - `改一下标题` → “需要补充”，按提示给出具体文案；
   - `增加关闭工单按钮` → “已拒绝”，不生成页面规格；
   - 仅 `ready` 出现“确认并保存版本”。请求出错先检查本机服务再重试。
4. 点击“确认并保存版本”。预览标明版本号，卡片列出具体 ID。检查状态筛选、主题搜索、翻页、详情和处理记录标签。刷新后重新进入外部契约，点击“恢复交付”找回该任务最近版本；不会自动运行验收。历史暂不可用时仍可使用原始固定模板。
5. 点击“验收当前确认版本”。只有隔离构建通过才运行同工程的独立浏览器检查。若未创建自定义版本，也可点击“保存并验收当前 PageSpec 版本”保存原始规格。验收进行中不要切换本地服务。
6. `passed` 后点击“下载确认版本 ZIP”。文件名含版本 ID，解包后核对 `src/App.vue` 的三项文案及 `tickets.json`。工程自带模拟接口，不需要工作台或模型 Key。刷新后需重新点击验收以在本界面开放下载。
7. 在“历史版本”选中任一记录，核对文案后点击“恢复为新版本”。原版本不变，恢复会清除未确认草稿，新版本必须重新验收。历史父版本和修正版的报告不会互用。

### 失败与阻塞

- `failed`：构建或浏览器断言失败。仅浏览器阶段失败时显示文案修正入口；修正只改用户填写的白名单字段，创建子版本后从头验收，不能修复依赖或运行环境。
- `blocked`：运行器、离线缓存、镜像、浏览器或证据不可用。核对第 1、2 节配置，不要把阻塞记为通过。
- 下载返回 409：确认任务仍是当前固定工单 B，检查是否发生新验收、任务替换或工程变更。使用对应版本重新验收，不能拿别的任务或版本的报告替代。
- 升级前没有任务关联的旧版本仍可按项目或版本 API 读取，但不自动归属某次任务或获得新版导出资格。请在当前任务重新确认文案。

停止服务时在运行 API 的 PowerShell 窗口按 `Ctrl+C`。本机数据库和浏览器截图/报告位于 `%LOCALAPPDATA%\FrontCraft\m5-page-spec-gate`，不要把数据库、个人路径或机器证据提交到 Git。

## 4. PageSpec API 复核

以下 API 由同源工作台调用。所有请求只到本机服务：

| 方法与路径 | 作用 |
| --- | --- |
| `POST /api/runs/{runId}/page-spec-proposal` | 提交 `requirement`，可选同一任务的 `baseId`。返回 `status / spec / question`，不写版本 |
| `POST /api/runs/{runId}/page-spec-proposal/confirm` | 重传同一请求并附审阅过的 `spec`。服务端重算并比对；同任务、相同父版本和相同需求/规格的重试复用版本 |
| `GET /api/projects/{projectId}/page-specs` | 读取项目历史；工作台按 `runId` 筛选 |
| `GET /api/page-specs/{versionId}` | 查询具体版本、父版本和 source hash |
| `POST /api/page-specs/{versionId}/restore` | 提交 `projectId`，返回新子版本，不复制验收记录 |
| `POST /api/page-specs/{versionId}/export` | 提交 `runId` 和该版本最新的 `checkId`；服务端复核任务、版本、检查套件和重新生成的工程哈希，成功才返回 ZIP |
| `POST /api/projects/{projectId}/page-specs` | 显式保存用户确认的 `{ "requirement": "...", "spec": { ... } }`；服务端严格验证固定工单规格 |
| `POST /api/page-specs/{versionId}/check` | 对已保存版本顺序运行构建和浏览器门禁；请求体必须为空 JSON 对象 `{}` |
| `POST /api/page-specs/{versionId}/revisions` | 浏览器失败后创建文案子版本；请求为 `{ "projectId": "...", "patch": { "title": "..." } }`，patch 只允许 `title`、`description`、`reasonLabel` |
| `GET /api/page-specs/{versionId}/checks` | 查看此版本所有门禁报告 |
| `GET /api/page-spec-checks/{checkId}` | 查看一份持久化报告，含 PageSpec source hash、build 工程 hash、构建和浏览器分别的结果 |

报告只有 build 为 `passed`、browser 对同一工程 hash 也为 `passed` 时才是整体 `passed`。浏览器错误、构建错误、工具缺失、超时和 hash 不一致不得被折叠成通过。

## 5. 自动回归命令

先按第 1 节构建工作台，再在同一窗口从仓库根目录执行。脚本自行使用临时数据库、动态回环端口和测试服务，不依赖第 2 节常驻进程。

```powershell
Push-Location frontcraft
try {
  python -m unittest discover -s tests
  if ($LASTEXITCODE -ne 0) { throw 'Python 回归失败' }
} finally {
  Pop-Location
}
$env:PW_LOCAL = $pw
$env:FRONTCRAFT_CHROME = $chrome
node frontcraft/tests/external_contract_browser.cjs
if ($LASTEXITCODE -ne 0) { throw '外部契约浏览器回归失败' }
$env:FC_CACHE = $npmCache
node frontcraft/tests/external_contract_browser.cjs --page-spec-delivery
if ($LASTEXITCODE -ne 0) { throw '确认版本交付复验未通过' }
```

默认浏览器回归验证未配置运行器时报告阻塞。带 `--page-spec-delivery` 才会启用 Docker 和独立浏览器，在工作台输入示例、确认、验收、下载并逐文件比对 ZIP。成功输出 `PASS confirmed ZIP` 和本机证据位置。

两种模式都不需要 API Key。完整交付模式若出现 `blocked`，应记录缺失的本机工具或缓存并停止，不得把阻塞记为通过。

## 6. 当前限制与未覆盖项

- 离线规则只识别示例中的受限改写，不验证真实模型理解质量。
- PageSpec 门禁只支持一个固定合成工单契约及其 B 页面文案白名单；不支持任意 OpenAPI 自动连业务 API、写操作、任意 Vue 工程或 API Key/认证转发。
- 浏览器失败后的修正是用户明确提交的文案 patch，不是 Agent 自动修复；失败的 TypeScript、Vite、Docker、缓存或浏览器基础设施问题必须单独修复并重新检查。
- 本机清洁检出和模拟评审不等同于未参与实现者的独立盲测；没有外部复现者记录前，不宣称已获得独立用户验证。
- 未验证生产 API、真实业务数据、跨平台（macOS/Linux）运行、公开部署或真实模型调用；真实模型调用次数为 **0**。

独立复核时，请复现者自行记录检出 commit、Windows/Python/Node/npm/Docker/Chrome/Playwright 版本、上述命令返回码、PageSpec/build hashes、遇到的提示和阻断项。不要提交本机数据库、API Key、原始试用反馈或真实业务数据。
