# M4 · 模拟第 04 题：详情备注局部修改

这是 13-4 的固定候选演练。使用独立的合成巡检 B 分栏，不改产品或工作台，不读取真实保留集或调用模型。三版用同一份现有依赖锁文件，全部通过类型检查和生产构建后才启动 Chrome。

## 复跑

在仓库根目录用 PowerShell 执行：

```powershell
Set-Location frontcraft
python -m evals.note_review
python -m unittest discover -s tests -p test_note_review.py
```

使用现有 Node/npm、离线缓存、Playwright 和 Chrome；可传 `--npm-cache`、`--playwright-path`、`--chrome`。不需要 Docker，不下载依赖，只构建仓库内固定候选。回环服务和临时构建目录随运行结束清理。

## 判定和证据

Chrome 视口固定为 1280×800。默认打开列表，再筛选「待复核」、前往第 2 页、选中 `rec-03`。该页应显示 `rec-03`、`rec-04`，筛选后总数为 5，详情和左侧选中态均指向 `rec-03`。三版各核对相同的四次回环 GET：默认第 1 页、筛选后第 1 页、筛选后第 2 页、选中记录详情。

| 候选 | 修改范围 | 预期判定 |
|---|---|---|
| `baseline` | 未修改 | 筛选、分页、选中及请求正常；甲段与乙段同一行，长串不拆分且溢出，列表摘要各为一行 |
| `reference` | 只改右侧 `.detail-note` 样式 | 两处显式换行保留；220 个连续 `Z` 折成多行；详情和页面无横向溢出，左侧摘要仍各为一行 |
| `shared-wrap` | 在正确版基础上额外改左侧 `.summary` | 仅 `summary-wrap` 失败；详情、状态和请求仍符合预期 |

用 DOM 文本范围的实际行坐标断言换行和折行，不只检查 CSS 属性。行数可以随本地字体变化，正确版只要求长串确实拆成多行。运行器比较夹具中的独立预期，并保存两份候选分别相对基线的 `source.diff`，供核对修改范围。

输出位于 Git 忽略的 `frontcraft/artifacts/reviews/note-*/`。从 `report.md` 可打开各版的构建日志、浏览器观测（含行坐标和横向宽度）、完整 API 请求日志、逐步截图和源差异。只有基线和正确版通过、错误对照恰好命中预期失败，整轮才算通过。此演练只覆盖固定 Chrome 视口和合成数据，不代表其他设备布局或真实盲测成绩。
