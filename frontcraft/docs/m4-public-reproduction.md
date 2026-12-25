# 公开离线复验记录

<a id="stage-20-candidate"></a>

## 第 20 阶段交接复验 · `a72c111`

2026-12-20（UTC+08:00），从 `a72c111ead1bdd997a3aae8e9931b2521e5d27f1` 新建独立工作树，不复用主工作树的构建、依赖目录、数据库或报告。只使用现成工具、固定镜像与 npm 缓存，[一键复跑](m4-local-offline-delivery.md)完整六组退出 `0`；开始、结束均干净。证据取自 G5 的代码提交，不将后续文档提交标记为被测提交。

| 检查 | 结果与批次 |
| --- | --- |
| 工作台生产构建与外部 Chrome | 通过；包含恢复、临时失败和旧响应回归 |
| Python 全量 | 320/320 |
| 公开验收 | 14/14，`20261220-161645-evk9g322`（不含 T14） |
| 默认离线评测 | 固定 B 6/6，构建 5/5；故障注入 2/2 检查符合预期、修复 1/2；批次 `20261220-162017-zprj2_3a` |
| 六题合成评审 | 6/6，`review-batch-tbagg5s0` |
| 工单交付和恢复 | 同一 SQLite 重启恢复、真实 ZIP 下载及离线独立运行通过，`run-t15y246m` |

入口总索引为候选工作树 `frontcraft/artifacts/local-delivery/delivery-obb3zl3f/index.json`。用不存在的缓存路径和 Chrome 路径实测，两次都把工作台列为 `blocked`、其余未选组列为 `not_run`，分别在 `delivery-9269jvtx`、`delivery-ifdemztt` 返回 `2`。未改本机缓存、未联网下载、未调用模型；未测试其他平台或真实业务服务。

<a id="stage-18-candidate"></a>

## 第 18 阶段候选 · `e9b38e9`

2026-12-20（UTC+08:00），独立工作树检出 `e9b38e97ed4e513dbb164d4510b6917ae85adc86`，开始和结束均干净。Python **311/311**、公开验收 **14/14**、生产构建、17-1 Chrome、17-2 工单及恢复专项均退出 `0`。本轮没有调用模型，不包含 T14、独立盲测或跨平台验证。G3 为文档收尾，不是被测提交。

- 公开批次 `frontcraft/artifacts/release-preflight/20261220-160435-pedp43ri/`；Python、生产构建和 17-1 日志位于候选工作树 `frontcraft/artifacts/stage-18-candidate/`。
- 工单批次 `frontcraft/artifacts/stage-18-candidate/ticket/run-xnxgbh7u/`：真实隔离构建，同址关闭并重开 SQLite 服务后恢复同版本、同报告，无第二次构建，两份 ZIP 字节相同。浏览器模拟失效和临时故障；真实门禁拒绝旧版本，未将模拟故障计为真实执行。详情及[复跑步骤](m4-external-contract.md#ticket-delivery-acceptance)。

<a id="stage-17-candidate"></a>

## 第 17 阶段候选 · `802d4e6`

在 `802d4e68446a2e2dd6e01068b23ba9cfaf4e789a` 的独立工作树完成 17-3B 复验，批次日期为 2026-12-20（UTC+08:00），检出开始和结束均干净，下列检查命令全部退出 `0`。G6 仅更新文档，不是证据所用的检出。模型调用 0 次，未纳入私人 T14 或真实保留集。

| 检查 | 本轮实测 |
|---|---|
| Python 全量 | 310/310 通过 |
| `-Public`（T01–T13、T15） | 14/14 通过，T14 不计入 |
| 默认离线评测 | 固定响应 B 6/6，构建 5/5（另 1 项仅 API）；故障注入 C 2/2 检查符合预期，最终任务和修复各 1/2 |
| 六题合成评审批跑 | 6/6 通过；正确候选通过，错误对照只命中预期检查 |
| 工作台生产构建与 17-1 Chrome | 离线安装、类型检查、生产构建、巡检状态标签补齐和 B 预览通过，内置 A/B 仍可用 |
| 17-2 工单交付 | 工作台真实隔离构建并下载；10 个文件与固定工程逐文件一致。停止工作台后，独立 ZIP 离线安装、类型检查、生产构建和 Chrome 测试均通过 |

G5 保留了 `apps/workbench` 相对布局并显式复制四个工作台 JSON 资源，修复了共用装配错误。原来失败的 T03、T12 和 `edit-preserving-query` 本次通过，原来未执行的 T07、T10、T13 本次均运行并通过。

环境：Windows 11、Python 3.14.6、Node.js 24.15.0、npm 11.12.1、Playwright 1.62.1、Chrome 159.0.8154.112、Docker Engine 29.10.1。公开验收批次 `20261220-150922-_gfvz31f`，默认评测批次 `20261220-151033-k1knl6gs`，六题批次 `review-batch-4wtvpwf4`。17-1 控制台日志和截图保存在候选工作树的 `frontcraft/artifacts/stage-17-candidate/`。

17-2 批次为 `frontcraft/artifacts/stage-17-candidate/ticket-delivery/run-sz7bug5g/`。`report.json` 记录构建前下载拒绝、旧报告拒绝、同名异内容拒绝和来源切换；`workbench-ticket.png` 和 `tickets-mobile.png` 分别是下载工作台和独立页面证据。Chrome 检查了工单筛选、详情、404 后重试和浏览器夹具驱动的两页翻页，无站外请求；实际 ZIP 仍只有三条记录。ZIP SHA-256：`6b13e15e08a4a12ce6a2df05586973bc3c05e769882fcf20fa26df210882b0ef`。

未覆盖真实服务、真实模型质量、通用外部工程、跨平台浏览器兼容性或部署。固定响应和故障夹具不能用于推断真实模型表现。

## 第 17 阶段基线 · `c6de4ef`

2026-12-20（批次日志时区 UTC+08:00）在 `c6de4ef5e03b417176ef2b139e3b04e61a29999b` 的独立工作树复跑，检出开始和结束均干净。未纳入私人 T14 或真实保留集；模型调用 0 次。

| 检查 | 本轮实测 |
|---|---|
| Python 全量 | 301/301 通过；退出 0 |
| `-Public`（T01–T13、T15） | 9 通过，2 失败（T03、T12），3 未执行（T07、T10、T13）；退出 1 |
| 默认离线评测 | 固定响应 B 5/6 通过，构建 4/5；故障注入 C 2/2 检查符合预期，修复 1/2；退出 1 |
| 六题合成评审批跑 | 6/6 通过；退出 0 |
| 17-1 工作台 | 仓库布局下离线安装、生产构建和外部契约 Chrome 回归通过；退出 0 |

公开验收的 T03、T12 和默认评测的 `edit-preserving-query` 共用临时工作台装配流程。该流程未复制 17-1 新引入的三份设备巡检资源，导致临时环境报 TypeScript `TS2307`；不是固定 Docker 镜像或 npm 缓存阻塞。T07、T10、T13 因前序工作台构建失败而未执行。修复后的实测另见[第 17 阶段候选](#stage-17-candidate)，不能把候选或第 15 阶段的 14/14 作为本基线的结果。

环境：Windows 11、Python 3.14.6、Node.js 24.15.0、npm 11.12.1、Playwright 1.62.1、Chrome 159.0.8154.112、Docker Engine 29.10.1。批次 ID：公开验收 `20261220-144221-lrze43y6`，默认评测 `20261220-144502-3me9un0y`，六题批跑 `review-batch-z3_uikwr`。

## 第 15 阶段 · `3c52603`

2026-12-20（批次日志时区 UTC+08:00），在 `3c526035111e355d697e68be6240e1e5459b025f` 的全新独立工作树完成 15-2 复验。检出开始和结束时均干净；四组命令全部退出 `0`，无环境阻塞。模型调用 0 次，未读取私人 T14 历史或真实保留集。

| 检查 | 干净检出结果 |
|---|---|
| Python 全量 | 301/301 通过 |
| `-Public` 发布验收 | T01–T13、T15 共 14/14 通过；T14 排除 |
| 默认离线评测 · 固定响应 B | 6/6 任务通过；构建 5/5，状态歧义场景仅 API |
| 默认离线评测 · 故障注入 C | 2/2 检查符合预期；最终任务通过 1/2，修复成功 1/2 |
| 六题合成评审批跑 | 6/6 通过，无阻塞或执行错误；正确候选通过，错误对照仅命中各自预期失败项 |

默认评测从原始记录重新计数，与 `summary.json` 一致。不可修复夹具以 `repeated_failure` 停止，仍计为任务失败。六题批次汇总与单题 JSON 一致，178 个报告链接均指向已有的本地证据。上述结果不是同任务真实模型 A/B/C 对照或真实盲测成绩。

环境：Windows 11、PowerShell 7.7.0、Python 3.14.6、Node.js 24.15.0、npm 11.12.1、Playwright 1.62.1、Chrome 159.0.8154.112、Docker Engine 29.10.1。

本地批次 ID：公开发布验收 `20261220-125819-qjzil55e`、默认离线评测 `20261220-130203-flwq4u07`、六题合成评审 `review-batch-t6xn3zfj`。批次 ID 用于对应本地证据，不是公开下载链接；各次复跑会产生新批次。

## 第 14 阶段 · `eea7607`

2026-12-20（批次日志时区 UTC+08:00），在 `eea76073311c071825850c290f19f01e707fef60` 的全新独立工作树完成复验。公开发布验收和默认离线评测均记录 `dirty=false`；九组命令全部退出 `0`，无环境阻塞。模型调用 0 次，不读取私人 T14 历史或真实保留集。

| 检查 | 干净检出结果 |
|---|---|
| Python 全量 | 296/296 通过 |
| `-Public` 发布验收 | T01–T13、T15 共 14/14 通过；T14 排除 |
| 默认离线评测 · 固定响应 B | 6/6 任务通过；构建 5/5，状态歧义场景仅 API |
| 默认离线评测 · 故障注入 C | 2/2 检查符合预期；最终任务通过 1/2，修复成功 1/2 |
| 六题合成评审 | 6/6 演练通过；正确版通过，错误对照只命中各自预期失败项 |
| 评测证据 | 独立汇总与 `summary.json` 一致；核对 30 张截图哈希和 7 对构建/浏览器工程哈希 |

默认评测耗时 108.319 秒（取该批环境记录，不含公开发布验收和六题演练）。390 CSS px 下，可修复夹具溢出 `1187 → 0 px`；不可修复夹具为 `1150 → 1150 px`，以 `repeated_failure` 停止，仍计为任务失败。这里的 B/C 是固定响应与故障注入，六题是合成评审；都不是同任务真实模型 A/B/C 对照或真实盲测成绩。

环境：Windows 11、PowerShell 7.7.0、Python 3.14.6、Node.js 24.15.0、npm 11.12.1、Playwright 1.62.1、Chrome 159.0.8154.112、Docker Engine 29.10.1。

本地批次：公开发布验收 `20261220-024852-x0f6tm6k`，默认离线评测 `20261220-025112-2krakmxf`。

| 模拟题与复跑说明 | 本地批次 | 错误对照的预期失败 |
|---|---|---|
| [01 契约理解](m4-observation-review.md) | `observation-td4p8bwj` | `status:obs-41` |
| [02 筛选与分页](m4-exhibit-review.md) | `exhibit-soaoa2_d` | B 区第 2、3 页的请求、总数和可见行 |
| [03 详情状态](m4-specimen-review.md) | `specimen-nd7gweuv` | `withdrawn:retry` |
| [04 局部修改](m4-note-review.md) | `note-9npjqfkm` | `summary-wrap` |
| [05 第二域迁移](m4-seed-lot-review.md) | `seed-lot-quq9lnsk` | `list:quantities` |
| [06 选中版本 ZIP](m4-revision-zip-review.md) | `revision-zip-5qaa8dhb` | `selected-title` |

## 第 10 阶段 · `6254fbb`（历史记录）

2026-12-19，在 `6254fbb803175a41c9b39daf8bfbcf787ac80f81` 的独立工作树完成第 10 阶段复验。评测和发布验收的环境记录均为 `dirty=false`，模型调用 0 次，未读取私人 T14 历史。本页不替换[提交前评测报告](m4-evaluation-report.md)，两次运行耗时不混用。

| 检查 | 干净检出结果 |
|---|---|
| Python 测试 | 206/206 通过 |
| `-Public` 发布验收 | T01–T13、T15 共 14/14 通过；T14 排除 |
| 固定场景 B | 6/6 任务通过，5/5 构建通过，契约场景仅 API |
| 故障场景 C | 2/2 检查符合预期，最终任务和修复均为 1/2 |
| 评测一致性 | 独立统计器与 `summary.json` 一致，已核对 30 张带哈希的截图和对应工程哈希 |

完整评测耗时 146.916 秒。390 CSS px 下，可修复夹具溢出 `1187 → 0 px`；不可修复夹具为 `1150 → 1150 px`，以 `repeated_failure` 停止，任务仍失败。两组合计无环境阻塞，两组数据不用于推断模型或策略增益。

环境：Windows 11、Python 3.14.6、Node.js 24.15.0、npm 11.12.1、Playwright 1.62.1、Chrome 159.0.8154.107、Docker Engine 29.10.1。

第 10 阶段批次 ID：默认离线评测 `20261219-161217-djnne5sv`，公开发布验收 `20261219-161446-0big6kel`。

## 复跑命令和证据位置

在干净检出根目录使用 PowerShell 7；准备项见 [公开离线验收](../../README.md#公开离线验收)。要复验指定批次，检出上文所列的对应完整提交，而不是包含本页更新的后续文档提交。下列四组命令可逐组执行，遇到非零退出码先查看该项报告。

```powershell
Push-Location frontcraft
$env:PYTHONUTF8 = '1'
python -m unittest discover -s tests
Pop-Location
./Test-OfflineRelease.ps1 -Public
./Test-OfflineEvaluation.ps1
./Test-OfflineReviews.ps1
```

六题只使用仓库中的固定合成候选与现成的本机 npm 缓存、Playwright 和 Chrome，不需要 Docker。可选 `-NpmCache`、`-PlaywrightPath`、`-Chrome`，相对路径以调用目录为准。即使某题失败或阻塞，也继续执行后续题；缺失或无效的单题报告列为执行错误。只有六题都通过才返回 `0`。先看批次报告，再按链接查看各题判定与原始日志。

复现第 14 阶段时，使用上文所列 `eea7607` 的完整提交：全量测试、公开验收与默认评测命令相同，但当时还没有批跑脚本，六题用下列单题入口分别运行。也可用这些入口排查单题（参数为 `--npm-cache`、`--playwright-path`、`--chrome`）：

```powershell
Push-Location frontcraft
python -m evals.observation_review
python -m evals.exhibit_review
python -m evals.specimen_review
python -m evals.note_review
python -m evals.seed_lot_review
python -m evals.revision_zip_review
Pop-Location
```

| 入口 | 证据根目录 | 优先看 |
|---|---|---|
| 离线评测 | `frontcraft/artifacts/evaluations/<run-id>/` | `report.md`、`summary.json`、`environment.json`；各场景或夹具见 `evidence/` |
| 公开验收 | `frontcraft/artifacts/release-preflight/<run-id>/` | `results.json`、`environment.json`；缺环境时查看 `docker-preflight.json`（如已生成）及逐项原因 |
| 六题合成评审批跑 | `frontcraft/artifacts/review-batches/<run-id>/` | `report.md`、`summary.json`，以及各题子目录和进程日志 |
| 外部预览与工单交付 | [17-1 和 17-2 独立命令](m4-external-contract.md#离线复跑) | 工单复验默认写入 `frontcraft/artifacts/ticket-delivery/run-*/`，先看 `report.json`，再看浏览器日志和截图；不计入 `-Public` 的 14 项 |
| 单题合成评审 | `frontcraft/artifacts/reviews/<run-id>/` | `report.md`、`report.json`，以及各候选的观察记录、构建日志与截图 |

原始日志、截图、ZIP 和本机路径不上传；产品体验见[本地演示步骤](m5-public-demo.md)。各次复跑会产生新的证据目录。环境不齐时，`blocked` 不计为通过。
