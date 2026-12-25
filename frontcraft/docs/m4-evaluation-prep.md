# M4 离线评测准备

本轮按路线图第 8.2 节固定六个开发期场景，并用合成结果校验统计口径。它不执行评测，也不改变 [T01–T15 验收盘点](m4-acceptance-inventory.md)的结论。

## 场景和判定来源

场景及其判定条件在 [`evals/scenarios.json`](../evals/scenarios.json)。`inputs` 中的路径相对于 `frontcraft/`，引用仓库内的合成 OpenAPI 契约、人工映射、样本数据或已有检查夹具。

| 场景 ID | 判定关注点 |
|---|---|
| `basic-documents` | 名称与状态筛选；FAILED 分页为 10+2；详情 ID 与选中行一致。 |
| `ambiguous-status` | 缺说明时使用显式标签；缺枚举且未提供选项时返回 422，补齐显式选项后可选择 B。 |
| `long-name` | 长文件名不造成页面级横向溢出；B 按视口切换抽屉和分栏，详情操作可用。 |
| `empty-list` | 成功返回零条与错误区分；清除筛选后可重新加载。 |
| `edit-preserving-query` | 强调失败原因的改动可见，且状态筛选、页码和选中 ID 保持不变。 |
| `ticket-migration` | 按合成工单契约查询和读取 `data.records`，详情与重试正确，不混入文档文案。 |

通过条件以独立观察到的界面行为、请求或响应为准，不采用生成代码自己的成功声明。六个场景都用于开发，不是未用于调试的保留集。

## 输入与复跑

保存一个 UTF-8 JSON 数组，例如 `offline-report.json`：

```json
[
  {
    "source": "fixture",
    "strategy": "B",
    "caseId": "basic-documents",
    "repeat": 1,
    "firstBuild": "passed",
    "finalBuild": "passed",
    "firstTask": "passed",
    "finalTask": "passed",
    "repairAttempted": false
  }
]
```

- `source` 为 `fixture`（固定夹具）或 `fault_injection`（故障注入）。离线入口拒绝 `live`。
- `strategy` 为直接生成 Vue 源码的 `A`、结构化生成的 `B`、结构化生成加反馈修复的 `C`。它不是工作台布局选项；产品仍以 B 分栏为主线。
- `caseId` 必须出现在场景清单中，`repeat` 为正整数，`repairAttempted` 为 JSON 布尔值。四个阶段只接受 `passed`、`failed`、`blocked` 或 `not_run`。
- 缺字段、多字段、未知值或重复的 `(source, strategy, caseId, repeat)` 都会拒绝整份报告，不输出部分结果。

在 `frontcraft/` 下运行：

```powershell
python -m evals.offline_summary --input .\offline-report.json
python -m unittest discover -s tests -p test_offline_evaluation.py -v
python -m unittest discover -s tests
```

CLI 只读取本地 JSON，将汇总 JSON 写到标准输出。不生成或执行报告中的源码、命令，也不运行模型、浏览器或 Docker。

## 统计口径

- 按 `source` → `strategy` 分组，`runs` 是该组记录数。`firstBuild`、`finalBuild` 分别统计首次与最终构建结果；`firstTask`、`finalTask` 分别统计首次与最终任务结果。
- 各阶段通过率为 `passed / (passed + failed)`，四种状态分别输出原始计数。环境阻塞记 `blocked`，未执行记 `not_run`，均不进入该阶段分母。已经执行但没有产出可构建代码时，由记录方把该阶段对应的构建和任务结果记为 `failed`，不能当成未执行。
- `repair` 分母是首次构建或首次任务失败、且最终构建和最终任务均有 `passed` 或 `failed` 结论的运行数。其中只有 `repairAttempted` 为 `true` 且最终两项均通过才计为修复通过。分母为零时 `rate` 为 `null`，不记为 0%。

## 本轮未覆盖

合成报告只验证输入校验、分组和分母，不提供真实 A/B/C 策略比较，也不衡量模型成本、时延或视觉偏好。保留集、真实生成结果、浏览器验收和发布前 T01–T15 统一复跑不在本轮范围内。
