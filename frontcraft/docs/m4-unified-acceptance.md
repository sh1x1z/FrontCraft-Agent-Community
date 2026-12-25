# M4 统一离线验收报告

**执行时间：2026-12-19。** 本报告对应本机全量批次 `frontcraft/artifacts/release-preflight/20261219-103828-75d9syak/`，该运行产物受 `.gitignore` 排除，未随公开仓库分发。入口为 `./Test-OfflineRelease.ps1 -Full`。工作区当时包含未提交改动，`environment.json` 记录了 HEAD、变更列表和本机工具版本；这不是干净检出验收。

> 第 8 阶段曾遇到 Docker 阻塞，重启后默认和全量验收均通过，见[预检与复跑记录](#docker-preflight)。下方通过结论只对应上述历史批次。

## 结论

全量入口逐项记录 T01–T15，最终结果全部为 `passed`。T14 的 `passed` 是对 2026-12-18 已保存 JSONL 的只读审查，本轮真实模型调用为 0 次，没有读取密钥、账本或重新发送请求。T03 固定选择 B 为主线；A 只用于同数据布局对照。

| 项目 | 结果 | 本轮证据 |
|---|---|---|
| T01 | passed | `T01/sources.json`：两个 GET 操作、查询参数、字段来源和详情 `id` 来源均逐项核对 |
| T02 | passed | `T02/http-tests.txt`：9 个契约 API 用例；区分 `mapping.status_labels` 缺失和契约说明缺失 |
| T03 | passed | `workbench/checkpoints.json`、`T03` 结果：同数据 A/B，选择 B，刷新恢复；A/B `documents.json` 哈希相同 |
| T04 | passed | `T04` 结果：第 3 页切换 `FAILED` 后重新查询第 1 页，总数 12，分页为 10+2，参数含 `status=FAILED` |
| T05 | passed | `T05` 结果：正常看到 `格式无法识别`；延迟 `doc-017` 后快速切换，当前详情仍为 `doc-001` |
| T06 | passed | `T06` 结果：加载、空结果、列表 500 重试、详情 404 重试均有独立断言，查询条件保留 |
| T07 | passed | `workbench/checkpoints.json`：FAILED 第 2 页、选中项保持、失败原因边框 1px→4px、差异和回退 |
| T08 | passed | `B/browser.json`：1440、1280、1024、1023、768、390 六档视口均无横向溢出；1024 分栏、1023 以下抽屉 |
| T09 | passed | 两个固定夹具：可修复样例 `passed`；不可修复样例 `stopped/repeated_failure`，两次版本均有构建、浏览器和截图证据 |
| T10 | passed | `workbench/checkpoints.json`：SSE 从断点 3 恢复到 5 条事件，重复决策返回 409 |
| T11 | passed | `T11/report.json`：本机样例 API 收到列表、筛选、分页和详情请求，共 7 条记录 |
| T12 | passed | `T12/docker-build.json`、ZIP、工作台与独立预览截图：构建、下载、逐字节 ZIP 校验、独立离线构建和 Chrome 主流程通过 |
| T13 | passed | 固定模式 `modelCalls=0`，构建和浏览器初始均 `not_run`；禁用运行器时构建与导出按钮阻塞 |
| T14 | passed | `T14/review.json`：历史 5 行、两次请求摘要、工具轨迹、用量 776/50、估算 1952 微元；本轮调用 0 |
| T15 | passed | `T15/report.json`：嵌套 `data.records`、筛选、详情、404、重试、独立 ZIP、离线构建和无文档文案检查 |

## 可复跑入口

```powershell
# 默认预跑：T02、T12、T15
./Test-OfflineRelease.ps1

# 统一验收：T01–T15，T14 只读历史复核
./Test-OfflineRelease.ps1 -Full

# 公开复现：T01–T13、T15；明确排除私人 T14 历史记录
./Test-OfflineRelease.ps1 -Public

# Python 回归
cd frontcraft
python -m unittest discover -s tests
```

## 第 9 阶段：公开离线验收入口

`-Public` 复用同一套构建、Docker 预检和浏览器门禁，仅从验收集合中排除 T14。T14 需要本机未入库的 `artifacts/t14-deepseek.jsonl`，公开检出不具备该私人历史；公开模式不会读取、复制或重新生成它，也不会调用真实模型。严格 `-Full` 的行为保持不变，缺少记录时仍会将 T14 标记为 `blocked`。

公开模式的 `environment.json` 包含 `excludedCases: ["T14"]`，`results.json` 不包含 T14。构建失败、浏览器失败和宿主环境阻塞仍按原规则记录；只有真实构建通过后才会执行对应的浏览器检查。

入口会把 Node/npm/Chrome/Playwright 运行限制在本机工具变量，npm 使用离线缓存；Docker 构建使用固定镜像、`--pull=never`、无网络。每次运行在 `frontcraft/artifacts/release-preflight/` 新建证据目录，单项失败或环境阻塞不会吞掉其他独立项目。

## 缺缓存对照

本机批次 `frontcraft/artifacts/release-preflight/20261219-103407-0evbcdo5/` 使用不存在的临时缓存路径；该运行产物受 `.gitignore` 排除，未随公开仓库分发。T01、T02、T14 仍完成；需要 npm、Docker 或 Chrome 的项目为 `blocked`；入口返回码为 1，且没有创建该缓存目录。这验证了离线门禁不会联网补包，也不会把环境阻塞伪装成失败或通过。

<a id="docker-preflight"></a>

## 第 8 阶段：Docker 预检与复跑记录（2026-12-19）

默认入口和 `-Full` 均在首个具备浏览器工具条件的 Docker 项目前做一次只读预检。每条命令限时 5 秒：查询本机引擎、固定镜像和该镜像的 `Created` 容器。若有匹配构建脚本特征的容器，再抽查一个的状态。仅存在旧容器不判失败。预检不创建探针容器，也不拉取镜像、删除容器或重启服务。

结果见批次目录的 `docker-preflight.json`。预检通过不能代替真实构建。若之后宿主 Docker CLI 等待超时、不可用或 `docker run` 返回 125，文件中的 `runtimeBlock` 记录首个阻塞来源，后续依赖项不再发起构建。容器内超时（124）、类型检查、Vite 或浏览器失败不触发批次级阻塞。重新执行脚本会重新预检，不复用上批结论。

| 批次 | 入口 | 结果 | 证据内耗时 |
|---|---|---|---|
| `20261219-115801-ppugynwo`（改动前） | `-Full` | 7 通过，8 阻塞，退出 1 | 939.88 秒 |
| `20261219-132319-vzbzlnfy`（改动后） | `-Full` | 7 通过，8 阻塞，退出 1 | 36.61 秒 |

按 `environment.json` 的 `started` 至 `results.json` 最后写入时间计算。两批均为本机工作区运行，不是干净检出。T03–T06、T08、T09、T11、T12 阻塞；T01、T02、T07、T10、T13、T14、T15 通过。T14 仅读取历史记录，真实调用 0 次。改动后默认批次 `20261219-132211-jxnxpa4w` 的 T02、T15 通过，T12 阻塞，退出 1。

阻塞期间，本机 Docker 引擎和镜像查询正常，但匹配的 6 个旧构建容器停在 `Created`，抽查状态超时。改动后的两次阻塞批次均未新增遗留容器。改动减少的是故障下的重复等待，不是正常构建耗时。

### Docker Desktop 重启后复验

Python 回归 181 项通过。以下两批在 `d8c90b4` 加第 8 阶段工作区改动上执行，不是干净检出。两批只读预检均通过，`createdBuilds` 为 0，无 `runtimeBlock`。耗时沿用上表的证据时间口径。

| 批次 | 入口 | 结果 | 证据内耗时 |
|---|---|---|---|
| `20261219-135037-bqv9j5bo` | 默认 | T02、T12、T15 通过，退出 0 | 52.91 秒 |
| `20261219-135131-f9gbhu0r` | `-Full` | T01–T15 全部通过，退出 0 | 142.72 秒 |

两批共核对 9 份真实 Docker 构建报告，退出码均为 0 且有产物哈希。全量批次 A/B 构建与后续浏览器报告的工程哈希分别一致；T09 可修复夹具通过、不可修复夹具按预期以 `repeated_failure` 停止；T11 记录 7 条本机请求，T12 下载及独立构建通过。T14 仅读取历史记录，两批真实模型调用均为 0。复验后按固定镜像查询未发现残留容器。

## 限制

本报告复跑的是固定文档样例、固定 B 主线、两个固定修复夹具和独立合成工单契约。它不证明任意 OpenAPI 契约、任意模型输出或任意页面修复均能通过。A/B 结果是同一固定输入下的布局对照，不是模型质量对比。真实模型记录沿用已有历史审计，不代表本轮实时调用。
