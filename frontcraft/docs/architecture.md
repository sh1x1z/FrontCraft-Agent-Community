# FrontCraft-Agent 架构说明

FrontCraft-Agent 是本机运行的前端设计工作台。默认用固定响应和合成文档，不需要模型密钥。**B 列表分栏（`split`）是主线，A 表格抽屉（`table-drawer`）用同一份数据作对照。** 本文描述当前实现；安装与启动见[根 README](../../README.md)，实际验收范围见 [M4 盘点](m4-acceptance-inventory.md)。

## 固定 B 主流程

```mermaid
flowchart TD
    ui["Vue 工作台"] --> api["本机 HTTP API"]
    api --> runtime["TaskRuntime"]
    runtime <-->|"任务、版本、事件"| db["SQLite"]
    runtime -->|"快照、SSE"| ui
    contract["本地 OpenAPI + 显式映射"] --> spec["DesignAgent · PageSpec"]
    runtime --> spec
    spec --> decide{"用户确认布局"}
    decide --> b["B 列表分栏 · 主线"]
    decide --> a["A 表格抽屉 · 对照"]
    b -->|"显式发起构建"| build["Vue 生成器 → Docker 隔离构建"]
    a -->|"显式发起构建"| build
    build --> gate{"当前版本最新构建通过？"}
    gate -->|"是，校验工程哈希"| browser["本机 Chrome 检查"]
    gate -->|"是，限 B 且工程哈希一致"| export["导出独立 ZIP"]
    gate -->|"未通过"| report["报告结果，不进入后续检查或导出"]
```

纯文本路径：工作台 → 本机 API / TaskRuntime → 契约与 PageSpec → 人工选择 B → 显式构建 → 本机浏览器检查或独立 ZIP 导出。A 只用作对照。

外部路径：导入本地契约与映射 → 固定 B 预览 → 仅受信 T15 合成工单可显式构建并下载独立 ZIP。受信识别由 [trusted_ticket.py](../engine/trusted_ticket.py) 完成，由 TaskRuntime 结合活动版本执行门禁；[migration_drill.py](../generator/migration_drill.py) 为隔离构建和 ZIP 提供相同的工程文件。设备巡检与其他有效导入不走交付路径。

工单展示子路径：需求 → 本地规则或 Responses 替身 → [三项文案和两项展示枚举白名单](../engine/ticket_presentation.py) → 基于当前 B 规格计算字段差异 → 工作台审阅确认 → 新 PageSpec 版本。提案响应附有服务端 `changes` 和 `review`；工作台原样回传回执。回执只绑定审阅内容，不是身份认证；旧版 API 仍走原有复算或模拟请求 ID 校验。确认版本的 ZIP 另要求同版 Docker 构建和 Chrome 均通过，不继承原模板或其他版本的报告。

固定 B 工单的可选 `presentation` 只记录非默认值：`listDensity` 从 `standard` 改为 `compact`，`reasonEmphasis` 从 `normal` 改为 `prominent`。恢复默认时删除相应键，两项都恢复则省略整个对象。旧版无此对象的规格继续有效。仅当识别到展示设置需求或当前基准已有设置时，本地模拟请求才包含 `currentDisplay` 和扩展的工具参数。展示设置只控制固定样式类，不进入模拟接口配置，不接受自定义 CSS。见[操作示例](m5-ticket-model-guide.md#两项展示设置)。

选择 B 不会自动触发构建。浏览器检查和 ZIP 导出各自重新生成工程文件，不读取 Docker 的构建产物。原模板路径中，两者都以当前版本的构建报告为门槛，但导出不要求浏览器检查通过。修改或回退形成新的活动版本，不沿用旧版本的构建报告。

## 从代码入口跟读

| 模块 | 职责与入口 |
|---|---|
| 工作台与 API | [App.vue](../apps/workbench/src/App.vue) 提交内置文档契约与映射、发起设计、展示并选择候选、请求检查与导出；[server.py](../apps/api/server.py) 处理本机同源 HTTP、JSON 和 SSE。默认服务仅供本机使用，不提供身份认证，不面向公网。 |
| 状态与恢复 | [TaskRuntime](../engine/task_runtime.py) 用 SQLite 保存契约、任务、决策、规格版本、事件与检查报告。浏览器保存最近任务 ID；刷新时先读取任务快照，再按事件序号补齐时间线；有待决策项时继续订阅 SSE。局部编辑生成子版本；回退使用父版本规格生成新的活动版本，不覆盖历史记录，也不继承旧版检查报告。 |
| 契约与映射 | [contracts.py](../engine/contracts.py) 从 OpenAPI 3.0.x 提取支持的 GET 操作并解析文档内 `$ref`；不抓取外部引用。[page_spec.py](../engine/page_spec.py) 校验显式列表/详情绑定、筛选和状态标签，不猜测语义。若映射有未决项，导入 API 在落库前返回 `422 unresolved_mapping` 和映射 JSON Pointer；调用方修正后重新提交。[外部契约入口](m4-external-contract.md)接受本地 OpenAPI 和映射两份 JSON，提供 `status_labels` 定向补齐，不提供通用映射编辑器。 |
| 设计与生成 | [DesignAgent](../engine/design_agent.py) 约束工具参数和允许的局部修改，生成 A/B 两份 PageSpec；不让模型直接写 Vue。工作台用 [RevisionPreview.vue](../apps/workbench/src/RevisionPreview.vue) 显示预览，[vue_generator.py](../generator/vue_generator.py) 将规格转成页面，[vue_project.py](../generator/vue_project.py) 整理独立工程。固定文档样例的合成数据与锁文件由 [document_files](../generator/__init__.py) 补齐。 |

## 构建、检查与导出

工作台的构建与浏览器检查只面向已完成的固定响应任务的当前版本，支持固定 A/B 样例；ZIP 导出仅支持 B。

- **隔离构建**：通过 `--build-cache` 启用后，由用户发起。[build.py](../runner/build.py) 从当前规格重建工程文件，使用离线 npm 缓存，在断网、非特权的 Docker 容器里做类型检查和构建。报告关联版本 ID，并记录生成工程的 `projectHash`。
- **浏览器检查**：运行时先确认当前版本最新构建通过，再交给 [browser.py](../runner/browser.py) 核对重新生成的工程与构建报告哈希。检查阶段启动本机预览，在 Chrome 中检查交互与视口并留存证据。未运行记为 `not_run`，缺环境或未启用而无法执行时报告 `blocked`；历史记录不算当前版本的新通过。复跑入口见 [M3 构建与浏览器检查](m3-build.md#m3-browser-acceptance)。
- **工作台导出**：仅支持固定响应任务当前选中的 B 分栏版本。服务端校验任务已完成、项目与任务的活动版本一致、该版本最新构建通过，且待打包的工程文件映射哈希与报告的 `projectHash` 一致（不是对 ZIP 本身算哈希）。ZIP 包含源码、配置、锁文件和合成数据，不需要工作台即可预览；不包含 SQLite、凭证或检查证据。详见 [M4-T12 导出说明](m4-export.md)。[生成器 CLI](../generator/__main__.py) 的初始规格导出是另一条路径。

## 执行模式与验收边界

| 模式 | 实际行为 |
|---|---|
| 固定响应（`fixed`） | 默认入口，用固定工具响应生成和修改页面；真实模型调用为 0。 |
| 模拟模型（`simulated`） | 回归入口注入本地模拟传输，用于验证适配器和用量展示；不读凭证、不访问云端。 |
| 离线审批演练（`review`） | 在工作台预览拟发送内容，逐次确认后执行本地固定响应；模拟用量不代表真实账单。 |
| 真实验收（`live`） | 必须显式启用，按已限定的合成样例与预算，每次在工作台预览请求并转到终端确认，再于本机终端核对并输入确认码后才发送 DeepSeek 请求；不能与隔离构建或浏览器运行器同时启用。详见[审批账本与运行记录](m2-runtime.md#live-recovery)。 |

[M3-C 故障修复、M3-D 本机样例 API](m3-build.md) 和 [M4-T15 工单契约迁移](m4-t15-migration.md) 都是有明确范围的独立演练，不表示工作台支持任意契约、通用自动修复或任意工程导出。T02 的公开用例是 API 回归；17-1 的独立工作台浏览器用例验证外部导入、状态标签补齐和 B 预览。17-2 新增的[工单交付复验](m4-external-contract.md#ticket-delivery-acceptance)验证工作台入口、隔离构建、ZIP 下载与独立运行，不代表开放通用外部导出。公开验收口径始终是 T01–T13 和 T15，不含私人 T14；各提交实测状态见[公开复验记录](m4-public-reproduction.md)。[离线评测](m4-evaluation-report.md)是另一个入口；它不执行真实模型策略对比。
