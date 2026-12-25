# M4 离线评测实测报告

2026-12-19，6 个固定场景的任务均通过；2 个故障夹具都符合预期，其中 **1 个修复成功，1 个仍失败**。两组均无阻塞。模型调用 0 次，未使用 T14 私人记录。

本次完整批次 `20261219-155949-26surl1x` 在 `4166871e743ff592edd3390db73de254264365dc` 加第 10 阶段未提交改动的工作区运行（`dirty=true`），不是该提交干净检出的结果。总耗时 120.312 秒，包括环境记录、离线安装、构建和检查，不代表模型推理时延。

环境：Windows 11、Python 3.14.6、Node.js 24.15.0、npm 11.12.1、Playwright 1.62.1、Chrome 159.0.8154.107、Docker Engine 29.10.1。使用[构建器](../runner/build.py)指定的本地固定镜像，预检通过。

## 固定响应 · fixture / B

首次与最终任务均为 **6/6**；首次与最终构建均为 **5/5**。契约歧义场景只检查 API，构建记为 `not_run`，不进入构建分母。没有首次失败，修复率为 **N/A**。各场景执行一次，单项耗时中位数 10.485 秒。

| 场景 | 秒 | 独立观察与证据（相对于该场景目录） |
|---|---:|---|
| `basic-documents` | 11.885 | “接入”命中 2 条；清空后 FAILED 共 12 条，分页 10+2；选中行、详情请求、响应和显示对应 `doc-001`。见 `checkpoints.json`。 |
| `ambiguous-status` | 5.330 | 9 项本机 HTTP 契约测试通过。缺说明保留人工标签；缺枚举且无选项时 422 指向 `#/mapping/status_options`，补齐后选择 B。见 `http-tests.txt`。 |
| `long-name` | 10.163 | 六个宽度无溢出；390 px 筛选“跨部门”命中 1 条，详情可用；1023 px 抽屉可 Esc 关闭并归还焦点，1024 px 为分栏。见 `browser.json`、`checkpoints.json`。 |
| `empty-list` | 10.807 | 未命中返回 HTTP 200、空数组和总数 0，无错误提示；清空后请求不带名称，恢复 23 条中的原第一页 10 条。见 `checkpoints.json`。 |
| `edit-preserving-query` | 17.074 | FAILED 第 2 页选中 `doc-001`，强调和回退时边框 1→4→1 px，筛选、页码和详情保持。见 `checkpoints.json` 的 T07、`edit.png`。 |
| `ticket-migration` | 9.738 | 独立 ZIP 解包后按 `subject=重置`、`state=OPEN`、`pageIndex=1`、`pageSize=10` 查询 `data.records`；`TCK-104` 详情 404 后重试 200，无文档页文案。见 `report.json`、`tickets-mobile.png`。 |

构建对象并不相同：三个文档页在 Docker 中构建，编辑场景在宿主机构建工作台，迁移场景在宿主机构建独立工单工程。浏览器均在对应构建通过后启动。这里的 5/5 不是五个不同的模型生成工程。

## 故障注入 · fault_injection / C

首次与最终构建均为 **2/2**，首次任务 **0/2**，最终任务 **1/2**，修复成功率 **1/2（50%）**。两项检查均通过，单项耗时中位数 27.346 秒。记录中 `caseId` 同为 `long-name`，`repeat` 1、2 分别标识下面两个夹具，不是同一输入的重复试验。

| 夹具 | 秒 | 390 px 溢出量 | 反馈与最终任务 |
|---|---:|---|---|
| `long-name-overflow` | 23.352 | 1187 → 0 px | 1 轮，移除预设注入样式，重新构建并通过六视口回归；任务成功。 |
| `unrepairable-overflow` | 31.340 | 1150 → 1150 px | 1 轮，无允许应用的补丁；重复失败触发 `repeated_failure` 停止，任务失败。 |

每个夹具的 `report.json` 保留两轮构建、浏览器结论、截图与哈希。本批核对了正常长名称场景 6 张和故障夹具 24 张截图的 SHA-256，以及各轮文档构建与浏览器的工程哈希。

## 复跑与判读

在仓库根目录使用 PowerShell 7，工具和缓存条件同[公开离线验收](../../README.md#公开离线验收)。可用 `-NpmCache`、`-PlaywrightPath`、`-Chrome` 指定本机位置。

```powershell
./Test-OfflineEvaluation.ps1
./Test-OfflineEvaluation.ps1 -Case basic-documents
./Test-OfflineEvaluation.ps1 -Case ambiguous-status
```

不带 `-Case` 执行完整批次；指定[场景 ID](../evals/scenarios.json)只执行对应正常场景。脚本逐次新建 `frontcraft/artifacts/evaluations/<run-id>/`，原始证据不进 Git。查看 `report.md`、`environment.json`、`results.json` 及 `evidence/<场景或夹具名>/`。失败或阻塞返回非零；预期停止只算检查通过，不算修复成功。

在 `frontcraft/` 下将 `<run-id>` 换成实际目录名，独立汇总 `records.json`，对照 `summary.json`：

```powershell
python -m evals.offline_summary --input ./artifacts/evaluations/<run-id>/records.json
python -m unittest discover -s tests
```

本批独立汇总与生成的 JSON 一致。另做过缺缓存负向检查：只有 API 场景通过，其余 7 项阻塞，退出码 1；单跑 `basic-documents` 通过。两次检查均不混入完整批次，完整批次无需补跑。

按[原有口径](m4-evaluation-prep.md#统计口径)，阶段分母只含通过和失败，阻塞与未执行单列；修复分母只含首次失败且最终构建和任务均有结论的运行。两组输入不同，都是开发期样例，不是保留集。B/C 指生成策略而非布局；本次不比较策略 A、不衡量真实模型能力、成本或视觉偏好，也不能据此推断反馈修复带来的增益。
