# M4 · 模拟第 01 题离线评审

本演练使用合成的观测申请任务，不接入工作台或默认评测，不读取外部保留集，不调用模型。参考实现和故障对照都由开发端固定提供，结果不是盲测或 A/B/C 策略对照。

## 运行

在仓库根目录以 PowerShell 运行：

```powershell
Set-Location frontcraft
python -m evals.observation_review
python -m unittest discover -s tests -p test_observation_review.py
```

需要现有 Node/npm、工作台依赖的本地缓存、Playwright 和 Chrome；可用 `--npm-cache`、`--playwright-path`、`--chrome` 覆盖默认位置，`--help` 列出参数。命令仅用缓存安装，不补下载；不需要 Docker。只构建[仓库内固定候选](../evals/observation_review/candidate/)，不接受外部候选路径。运行时短暂启动一个 `127.0.0.1` 服务，浏览器关闭后停止服务并清理临时工程。

## 判定

1. 用同一份现有依赖锁文件，在临时目录离线安装。先对正确候选和故障对照各运行一次类型检查与生产构建，有一份未构建成功则两份都不启动浏览器。故障对照只将 `labels.get(phase)` 改为 `labels.get(phase.toUpperCase())`。
2. 两份候选均从同一来源的[评审响应夹具](../evals/observation_review/fixture.json)加载 `r`、`R`、`S` 三条记录。回环服务只返回其中的 API 响应，预期行不进入候选工程或浏览器。按 ID 核对可见记录、目标和状态；确认只发出一次 `GET /observation-requests` 并返回 `200`，另检查页面错误和被拦截的站外请求。
3. 对照演练仅在参考候选通过、故障候选仅因 `obs-41` 的状态错误而失败时通过。缺环境或无法收集浏览器证据记为阻塞；阻塞和构建失败都不能算成功识别缺陷。

输出在 `frontcraft/artifacts/reviews/observation-*/`，包含 `report.md`、`report.json`、评审夹具、构建日志、回环请求记录、浏览器采集行及截图。`report.md` 的 `passed` 表示演练识别出了预设错误，**不是两份候选均通过**。该证据目录被 Git 忽略，从干净检出需自行复跑生成。
