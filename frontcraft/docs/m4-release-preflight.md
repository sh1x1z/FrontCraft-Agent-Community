# M4 发布前离线预跑：T02、T12、T15

**2026-12-19 结果：三项通过。** 这是当前工作区的分项预跑，使用新建运行目录和已有本地缓存。不是干净检出，也不是 [T01–T15 全套验收](m4-acceptance-inventory.md)。本轮没有执行 T14 或调用真实模型。

## 复跑

在 Windows 的 PowerShell 7 中从仓库根目录运行：

```powershell
./Test-OfflineRelease.ps1
$LASTEXITCODE
```

需要 Git、Python、Node.js/npm、本机 Docker Desktop Linux 引擎及[已缓存的锁定镜像和 npm 包](m3-build.md)、Chrome 与 Playwright。入口默认使用 `npm.cmd --offline config get cache` 和本机既有 Playwright/Chrome 路径，可通过 `-NpmCache`、`-PlaywrightPath`、`-Chrome` 指定。只对可信的仓库代码运行，宿主浏览器不是容器沙箱。

[PowerShell 入口](../../Test-OfflineRelease.ps1)将工作目录切到 `frontcraft/` 并运行 [Python 预跑程序](../runner/release_preflight.py)。它只临时启动回环服务，使用新 SQLite、新工作台副本和独立解压目录，不对已有工作台目录执行 `npm ci`。工作台和独立工程先执行 `npm ci --offline --ignore-scripts --no-audit --no-fund`，再执行 `npm run build`（含类型检查）。镜像使用 `--pull=never`，不补齐缺失缓存。

每次在 `frontcraft/artifacts/release-preflight/<时间戳和随机后缀>/` 创建独立证据目录。`environment.json` 记录 HEAD、工作区变更、时间与系统信息；`results.json` 按项更新。`passed` 为通过，`failed` 为检查失败，`blocked` 为环境阻塞，`not_run` 表示尚未执行。三项均通过才返回 0。单项失败不阻止其余项目继续；缺少脚本启动所需的 PowerShell、Python 或 Git 时可能无法生成报告。原始证据保存在本地，受仓库忽略规则保护。

## 本轮记录

- 源码：`main`，HEAD `2519c55023ccb5667d3a83ecb2871597c7128af6`，包含未提交改动，不能仅凭此提交复现本轮结果。
- 环境：Windows 11、PowerShell 7.7.0、Python 3.14.6、Node.js 24.15.0、npm 11.12.1、Docker Engine 29.10.1、Chrome 159.0.8154.107、Playwright 1.62.1。
- 通过批次：`20261219-100331-k3h1xnk2`，脚本退出码 0。下表证据路径均相对于该批次目录。

| 项目 | 本轮实测 | 证据 |
|---|---|---|
| [T02 · API](m4-t02-api-acceptance.md) | `test_http_api.py` 的 `test_contract_*` 共 9 项通过。只缺 `mapping.status_labels` 时返回 422 和 `#/mapping/status_labels`，补标签重试成功；只缺契约 `description` 时保留枚举和显式标签即可生成 B。另覆盖无枚举时显式选项及拒绝外部引用。未扩展或验收工作台映射 UI。 | `T02/http-tests.txt` |
| [T12 · 固定 B 导出](m4-export.md) | 临时工作台构建通过；固定运行时选 B 并通过 Docker 构建后，Chrome 恢复该任务，点击工作台导出，HTTP 200。关闭工作台，逐文件核对 ZIP 与可信 B 模板一致，再从空目录离线安装、构建、启动独立 Vite。`FAILED + 接入` 返回 `doc-017` 和 `doc-001`；点击第二条，详情响应与界面均为 `doc-001`。 | `T12/docker-build.json`、`T12/workbench.png`、`T12/frontcraft-documents-b-split.zip`、`T12/standalone.png` |
| [T15 · 独立迁移](m4-t15-migration.md) | `runner.ticket_migration_drill` 生成工单 ZIP 并在空目录离线构建。Chrome 核对 `data.records`、文本和状态筛选、详情 ID、未知工单 404、详情报错后重试、无文档文案和外部请求。未扩展工作台契约入口。 | `T15/report.json`、`T15/tickets-mobile.png` |

T12 下载 ZIP 的 SHA-256 为 `efaccd3bceb58e144b27155047c22175ae1464211ccec9e843042372e414a742`。`docker-build.json` 的 `projectHash` 是工程文件映射哈希，不是 ZIP 文件哈希。工作台截图中“浏览器检查：未执行”指工作台内置的 T06/T08 检查；本轮用[独立脚本](../runner/export_check.cjs)验证 T12，不写入内置检查状态。

## 诊断与回归

- 首轮 `20261219-100130-z9uc11fa`：T02 和 T15 通过；T12 下载后被新增脚本拒绝，未执行 ZIP。比对发现运行时持久化 PageSpec 时对键排序，直接从未排序规格渲染会导致 `src/App.vue` 和 `vite.config.ts` 字节不同。按持久化顺序生成预期文件后，工程文件映射哈希与 Docker 报告一致。仅修正了预跑脚本比对基准，仍拒绝额外文件和变更，不改产品代码。
- 缺缓存对照 `20261219-100439-y2iv26h5`：指定不存在的缓存路径，T02 通过，T12 和 T15 均为 `blocked`，退出码 1，未创建该缓存目录。
- 在 `frontcraft/` 执行 `python -m unittest discover -s tests -p test_release_preflight.py -v`，5 项通过；`python -m unittest discover -s tests`，158 项通过。未发现本轮新增的验收容器、浏览器或 Vite 进程残留。
