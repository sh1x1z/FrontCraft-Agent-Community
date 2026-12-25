# M4 扩展离线评测

本套件独立于[默认离线评测](m4-evaluation-report.md)及 `Test-OfflineRelease.ps1 -Public`。默认批次仍运行六个固定场景和两个故障夹具；`-Case` 仍只选一个默认场景，不能与 `-Suite` 同用。

## 复跑

在仓库根目录使用 PowerShell 7：

```powershell
./Test-OfflineEvaluation.ps1 -Suite extended
```

目前只使用 Python 和本机回环 HTTP，临时样例服务与 SQLite 在运行后清理。不需要浏览器、Docker、npm 缓存或模型密钥。每批在 `frontcraft/artifacts/evaluations/<run-id>/` 生成独立 Markdown 报告、指标 JSON 及逐项 `http-tests.txt`。场景未运行、被跳过或断言失败时不会记为通过。

在 `frontcraft/` 下可用相同口径复算：

```powershell
python -m evals.offline_summary --suite extended --input ./artifacts/evaluations/<run-id>/records.json
```

## 12-1：首批场景与证据

| 场景 | 检查 | 结果 |
|---|---|---|
| `missing-status-labels` | 契约有状态说明但缺 `mapping.status_labels`：返回 `422` 和未决路径；补齐后返回 `201`。 | 通过 |
| `undocumented-status` | 仅移除契约状态说明，保留枚举和显式标签：仍可导入和选择 B，标签不变。 | 通过 |
| `missing-status-enum` | 缺枚举且未提供选项：返回 `422` 和 `#/mapping/status_options`；补齐后 B 按人工值和标签呈现。 | 通过 |
| `combined-document-query` | 样例 API 名称与状态组合过滤；独立核对未筛选第二页及尾页条数。 | 通过 |
| `document-detail-lookup` | 已知文档 ID 返回 `200` 与对应记录，未知 ID 返回 `404`。 | 通过 |
| `latest-build-export-gate` | 构建报告夹具驱动：当前 B 通过报告允许下载 ZIP，缺通过报告或最新报告失败时拒绝。 | 通过 |

本地实测：`20261219-172005-0ikej1i2`（未提交工作区）。任务首次及最终均为 **6/6**，无阻塞；构建 `not_run=6`，构建和修复通过率均为 **N/A**；模型调用 **0 次**。独立统计器复算与 `summary.json` 一致。导出门禁使用固定构建报告，不代表本批实际构建；详情和查询覆盖的是 API，不新增浏览器交互证据。

## 12-2：新增 HTTP 边界

| 场景 | 独立输入与判定 | 结果 |
|---|---|---|
| `filtered-page-past-end` | 同时按名称和状态筛选并使用每页 1 条；越过末页仍为 `200`，结果为空但匹配总数保持 2。 | 通过 |
| `duplicate-status-filter` | 同一请求给两个状态值时返回 `400`；改为单一 `FAILED` 后恢复，结果只包含该状态。 | 通过 |
| `nullable-failure-detail` | 查询失败文档 `doc-022`，列表的 `errorMessage: null` 在 `200` 详情中原样保留。 | 通过 |
| `project-scoped-request-key` | 两个项目用同一 `requestKey` 得到不同任务；一个完成、另一个待决策时分别重试，仍返回各自的原快照。 | 通过 |
| `reconnect-stale-event-header` | SSE 重连的查询游标更新、请求头游标较旧时，以查询游标为准，不重发旧事件。 | 通过 |
| `restored-revision-export-gate` | 回退生成同源码哈希但不同 ID 的版本；未记录本版本通过报告时拒绝导出，录入后放行（构建报告夹具）。 | 通过 |

本地实测：`20261219-173746-ubp00ozq`（基于 `548ca2f` 的未提交工作区）。扩展套件 **12/12**，含首批 6 项及本批 6 项；独立统计器复算一致，12 份日志各执行一项不同的断言。未运行实际构建或修复，两项指标均为 **N/A**，模型调用 **0 次**。Python 全量 **219/219**，默认 `-Case ambiguous-status` 通过。默认清单和公开发布入口未改动，完整默认批次与 `-Public` 未在本批重跑。

## 12-3：工单契约结构与来源

| 场景 | 独立输入与判定 | 结果 |
|---|---|---|
| `ticket-records-object` | `records_path` 指向外层对象时返回 `422` 和 `#/mapping/records_path`；修正后 B 使用 `data.records`。 | 通过 |
| `ticket-total-array` | 总数指向记录数组时返回 `422` 和 `#/mapping/total_path`；修正后 B 使用 `totalCount`。 | 通过 |
| `ticket-pagination-string` | `pageSize` 声明为字符串时返回 `422` 和 `#/mapping/pagination/size`；改回整数后 B 保留参数及来源。 | 通过 |
| `ticket-detail-missing-binding` | 映射的 `resolution` 只存在于列表时返回 `422` 和 `#/mapping/fields/errorMessage`；补齐详情字段后保留绑定。 | 通过 |
| `ticket-optional-reason-omitted` | 省略可选原因映射时，B 不猜测契约里的同名 `errorMessage` 字段，保留工单无记录提示。 | 通过 |
| `ticket-nested-subject-source` | B 绑定 `metadata.subject` 并保留精确 schema 来源；查询参数仍为 `subject`。 | 通过 |
| `ticket-select-without-enum` | 无枚举的主题设成下拉时返回 `422` 和 `#/mapping/filters/0/field`；改回文本后不生成主题选项。 | 通过 |
| `ticket-vendor-json-response` | 成功响应仅声明 `application/vnd.frontcraft.ticket+json` 时仍可导入，保留媒体类型来源并生成 B。 | 通过 |

本地实测：`20261219-174540-uwszv3vq`（基于 `b75d0cf` 的未提交工作区）。扩展套件 **20/20**，独立复算一致，20 份日志各执行一项不同的断言；构建与修复为 **N/A**，模型调用 **0 次**。Python 全量 **227/227**。默认 `-Case ambiguous-status` 通过，T02 仍执行原 9 项断言。完整默认批次及 `-Public` 未在本批重跑。本批只验证工单契约导入及 B 版 PageSpec，不包含浏览器、ZIP 或实际工单后端验收。

## 12-4：任务生命周期与 API 边界

| 场景 | 独立输入与判定 | 结果 |
|---|---|---|
| `stale-decision-retry` | 过期版本返回 `409` 且不改变任务快照；改用有效版本选择 B 后，只添加两条正常事件。 | 通过 |
| `concurrent-run-retry` | 两个回环 HTTP 客户端同时提交同一新请求键，均返回 `201` 和同一新任务快照，事件序号只含 1、2、3。 | 通过 |
| `cancelled-run-new-key` | 旧键重试保持取消状态；新键创建独立任务并可选 B 完成。 | 通过 |
| `active-run-export-switch` | 新任务待决策时旧版本仍可导出；新任务选 B 后旧导出返回 `409`，旧报告仍可读取。 | 通过 |
| `export-bytes-after-restart` | 同一版本在 API 重启前后导出的 ZIP 字节一致，且未新增构建报告。 | 通过 |
| `document-page-size-limit` | 样例 `size=100` 返回全部 23 条；`size=101` 明确返回 `400`。 | 通过 |
| `document-name-case-insensitive` | 查询 `接入规范.PDF` 匹配两条文档，返回名称保留原始小写扩展名。 | 通过 |
| `ticket-operation-parameter-ref` | 操作级本地 `pageSize` 引用仍解析为整数查询参数；B 保留参数名及引用使用位置。 | 通过 |

本地实测：`20261219-193949-5avuv5ff`（基于 `66a2886` 的未提交工作区）。扩展套件 **28/28**、Python 全量 **235/235**。28 份逐项日志和独立指标复算均已核对；默认 `-Case ambiguous-status` 通过，仍执行原有 9 项 T02 断言。两项导出使用固定构建报告，不代表实际构建；构建和修复通过率为 **N/A**，模型调用 **0 次**。未运行浏览器，不重跑完整默认批次和 `-Public`。已知的路径级参数来源问题不在本批范围。

## 12-5：版本与契约边界

| 场景 | 独立输入与判定 | 结果 |
|---|---|---|
| `ticket-alternate-success-response` | `200` 只有文本、`202` 有 JSON schema 时，导入使用 `202` 并保留来源，B 仍绑定 `totalCount`。 | 通过 |
| `ticket-detail-placeholder-retry` | 详情 `{ticketKey}` 返回 `422` 及 `#/mapping/detail_operation`，修正 `{id}` 后 B 仍以 `ticketKey` 作为记录 ID 字段。 | 通过 |
| `concurrent-revision-edit` | 同一基线并发提交两次编辑，只返回一个 `201` 和一个 `409`，只追加一条编辑事件。 | 通过 |
| `cancel-waiting-run-isolation` | 取消同项目的次要待决任务，不清空原任务已选的 B 版，原任务仍可编辑。 | 通过 |
| `inactive-run-edit-gate` | 项目切换到新任务后，即使用旧任务自身最新版本提交修改也返回 `409`，两边快照均不变。 | 通过 |
| `revision-events-replay` | 从选择 B 后的游标回放，按顺序得到编辑与回退事件，父子版本 ID 和强调标记与实际版本一致。 | 通过 |
| `edited-revision-zip` | 分别为原始 B 和编辑版录入固定构建报告；编辑版 ZIP 才含强调样式，样例数据与锁文件不变。 | 通过 |
| `document-timestamp-tie-pages` | 两条同时间戳的失败记录落在页边界两侧，页内顺序明确且复查一致。 | 通过 |

本地实测：`20261219-195817-fereplgj`（基于 `5d52378` 的未提交工作区）。扩展套件 **36/36**，Python 全量 **243/243**；36 份日志各执行一项不同的检查，独立复算一致。默认 `-Case ambiguous-status` 通过，仍是 9 项 T02 断言。构建和修复通过率为 **N/A**、模型调用 **0 次**；未运行实际构建或浏览器，未重跑完整默认批次及 `-Public`。

## 去重与保留集

**本地固定离线开发回归：保守核验 30 项独立场景。** 扩展套件的 36 个条目中，整体排除首批 6 项：三个状态契约检查已包含在默认 `ambiguous-status` 的 T02 检查中；其余三个也只是将既有查询、详情及导出断言接入扩展入口。本计数不叠加默认 6 个场景、2 个固定故障夹具或 T01–T15 验收项。只按可区分的输入条件及可独立观察的预期计数，不按步骤、重复运行或日志份数计数。

| 覆盖组 | 计数 | 纳入场景 |
|---|---:|---|
| 样例查询与详情 | 6 | `filtered-page-past-end`、`duplicate-status-filter`、`nullable-failure-detail`、`document-page-size-limit`、`document-name-case-insensitive`、`document-timestamp-tie-pages` |
| 工单契约变体 | 11 | `ticket-records-object`、`ticket-total-array`、`ticket-pagination-string`、`ticket-detail-missing-binding`、`ticket-optional-reason-omitted`、`ticket-nested-subject-source`、`ticket-select-without-enum`、`ticket-vendor-json-response`、`ticket-operation-parameter-ref`、`ticket-alternate-success-response`、`ticket-detail-placeholder-retry` |
| 任务与版本写入 | 7 | `project-scoped-request-key`、`stale-decision-retry`、`concurrent-run-retry`、`cancelled-run-new-key`、`concurrent-revision-edit`、`cancel-waiting-run-isolation`、`inactive-run-edit-gate` |
| SSE | 2 | `reconnect-stale-event-header`、`revision-events-replay` |
| 导出门禁与内容 | 4 | `restored-revision-export-gate`、`active-run-export-switch`、`export-bytes-after-restart`、`edited-revision-zip` |

容易混淆的边界：备用媒体类型测试仍用 `200`，备用状态测试改用 `202`；并发创建验证请求键幂等，并发编辑验证版本冲突；导出的四项分别观察回退版本的报告归属、项目切换后的门禁、重启前后二进制一致，以及实际修改是否进入 ZIP。它们也不重复计入 T15 的常规工单迁移或 T10 的服务重启恢复。

以上只核验固定开发回归的场景数量，并不等同于 第 8.2 节已完成真实模型 A/B/C 对照。**真实保留集尚未冻结**（见 [12-6 的仓库外模板、冻结工具与公开演示](m4-holdout.md)）：需在首次用于调试前独立冻结任务、输入和判定；任何用于调试或修正实现的场景转入开发集，不再计入保留集。路径级参数来源问题仍单独处理。
