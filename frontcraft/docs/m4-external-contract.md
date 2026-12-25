# 外部契约导入与合成工单交付（17-1 / 17-2）

工作台默认仍是内置文档管理，保留 A 表格抽屉和 B 列表分栏。外部入口提供本地契约校验和固定 B 预览；只有受信的合成工单可以进一步隔离构建并下载 ZIP。不改变内置文档的生成、修改或导出流程。

## 使用步骤

1. 按[快速开始](../../README.md#快速开始)启动本地工作台，点击 **导入外部契约**。
2. 选择两份 JSON：例如[设备巡检契约](../examples/inspections/inspections.openapi.json)和[页面映射](../examples/inspections/page-mapping.json)，点击 **校验映射**。支持现有校验器接受的 OpenAPI 3.0.x 结构；两份文件合并后的请求不得超过 4 MiB。
3. 核对列表与详情操作、数据路径、分页、字段、筛选参数和状态标签，点击 **确认并生成 B 预览**。已知设备巡检样例使用五条合成记录；受信合成工单使用三条。其他有效契约只展示版型和空态。如果未在映射中设置页面文案，将显示通用的「外部契约预览」。

| 校验情形 | 工作台行为 |
| --- | --- |
| 契约有枚举，映射缺 `status_labels` 或没有覆盖全部枚举值 | 服务端返回 `422 unresolved_mapping` 和 `#/mapping/status_labels`；界面使用服务端返回的状态值，让用户填写标签并重新校验。 |
| 仅缺少状态字段的 `description`，映射完整 | 不因此拦截，也不推断标签。 |
| 没有枚举、缺 `status_options`，或存在其他映射错误 | 显示服务端给出的错误位置；可在工作台映射编辑器直接修正 JSON 并重新校验。 |

校验通过的规范化契约及映射会写入本地 SQLite。页面内修正状态标签或映射 JSON 只影响本次提交，不会写回原始磁盘文件；需要复用时请另行保存修正后的映射 JSON。外部入口不读取远程引用、不访问契约声明的接口、不调用模型，也不提供局部页面修改或工作台内的浏览器检查。请勿向工作台导入含凭证的文件或将本地服务暴露到公网。

## 交付合成工单 B 工程

本节针对**原始固定模板**。如需输入中文需求、确认展示文案并下载对应版本，请改用[离线文案提案与确认版本 ZIP 指南](m5-page-spec-gate-guide.md)，该流程还需要启用浏览器运行器。

先按[快速开始](../../README.md#快速开始)构建工作台。用下面的启动命令替换快速开始的 API 启动命令（若已启动，请先按 `Ctrl+C` 停止旧服务）。在 `frontcraft` 下执行；将缓存路径改为实际的本机离线 npm 缓存：

```powershell
python -m apps.api --db "$env:LOCALAPPDATA\FrontCraft\tickets.sqlite3" --port 8000 --workbench --build-cache "$HOME/.npm-cache"
```

1. 在本机工作台导入[合成工单契约](../examples/tickets/tickets.openapi.json)和[原配映射](../examples/tickets/page-mapping.json)，校验后选 **确认并生成 B 预览**。交付资格由服务器按规范化契约内容、有效映射和活动 B 版本判定，不取决于文件名。
2. 点击 **开始隔离构建**。需本机 Docker、仓库固定镜像和锁定的离线依赖；失败或阻塞时不会开放下载。
3. 显示通过后点击 **下载已验证 ZIP**。关掉工作台后仍可运行该工程；检查规则和解包步骤见[外部工单 ZIP](m4-export.md#external-ticket-zip)。

设备巡检不开放构建或下载；同名但内容不等价的工单、任意其他有效契约都不能取得交付资格。

## 恢复最近一次工单交付（18）

刷新、切回内置示例或重启工作台后，进入「导入外部契约」，点击「最近一次合成工单交付」里的「恢复交付」。浏览器只在同一地址下记住一个受信任务 ID；需保留原本的 SQLite，服务重启时请继续使用原地址、端口与数据库。没有记录时按原流程导入两份 JSON。

- 恢复只读本地任务快照。仍有效且最新构建通过时可直接下载；无通过报告时，需手动构建。服务器仍会在下载时检查当前版本及最新报告。
- 暂时连不上时重试；若已明确找不到该任务或已不具备资格，请重新导入。浏览器记录不会删除数据库里的任务；清空浏览器站点数据后也需要重新导入。
- 「重新导入」忽略此次恢复入口，不立即删除原记录；只有生成新的受信工单才替换它。巡检和其他契约仍仅预览。

## 离线复跑

### 17-1 · 外部预览（PowerShell，从仓库根目录）

工作台依赖已安装，Chrome 和 Playwright 已在本机时，运行：

```powershell
npm --prefix frontcraft/apps/workbench run build
if ($LASTEXITCODE -ne 0) { throw '工作台构建失败' }
$env:PW_LOCAL = "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright"
node frontcraft/tests/external_contract_browser.cjs
```

脚本使用临时 SQLite 与随机回环端口，关闭浏览器后停止测试服务。可用 `PW_LOCAL`、`FRONTCRAFT_CHROME`、`PYTHON_EXE` 指向已有本机依赖；如需截图，设置 `FRONTCRAFT_EXTERNAL_EVIDENCE` 为本地输出目录。测试不需要 Docker 或模型密钥。

<a id="ticket-delivery-acceptance"></a>

### 17-2 · 工作台下载与独立 ZIP

准备固定 Docker 镜像、Windows 和 Linux 所需的离线 npm 缓存、Chrome 与已安装的 Playwright。无需手动启动工作台或 Vite；脚本在回环地址启动并在结束时关闭它们。从 `frontcraft` 执行：

```powershell
python -X utf8 -m runner.ticket_delivery_acceptance --npm-cache "$HOME/.npm-cache" --output artifacts/ticket-delivery
```

必要时使用 `--playwright-path` 和 `--chrome` 指向本机工具。每次会创建 `run-*` 子目录，包含 `report.json`、工作台与独立浏览器证据、ZIP 和截图；退出 `0` 为通过、`1` 为失败、`2` 为环境阻塞。脚本在解包前核对全部 ZIP 文件及字节，在关闭工作台后离线安装和构建，并检查筛选、分页、详情和 404 后重试。分页按钮使用浏览器注入的两页合成夹具；原包仍只含三条记录。此脚本不新增公开验收计分项。

第 18 阶段起，工单专项还会关闭工作台，用同一回环端口和 SQLite 重开，确认恢复读取同一版本及报告、没有新增构建报告，且两次下载的字节一致。失败/阻塞报告和延迟 404 使用浏览器模拟；旧版本下载拒绝由真实 API 校验。
