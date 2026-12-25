# M4 · 模拟第 05 题：种子批次第二域迁移

这是 13-5 的固定候选演练。用独立的只读种子批次 B 分栏验证契约迁移，不改文档管理、工作台或产品默认布局。两版使用同一份现有依赖锁文件，都通过类型检查和生产构建后才启动 Chrome。错误对照仅将库存 `0` 错渲染成 `—`，不改 API、非零库存或其他状态。

## 复跑

在仓库根目录用 PowerShell 执行：

```powershell
Set-Location frontcraft
python -m evals.seed_lot_review
python -m unittest discover -s tests -p test_seed_lot_review.py
```

使用现有 Node/npm、离线缓存、Playwright 和 Chrome；可传 `--npm-cache`、`--playwright-path`、`--chrome`。不需要 Docker，不下载依赖；只构建仓库内固定候选。回环服务和临时构建目录随运行结束清理。

## 判定与证据

| 顺序 | 实际回环请求 | 可见预期 |
|---|---|---|
| 打开列表 | `GET /seed-lots` → 200 | 从 `payload.lots` 读取 `seed-88` 荞麦（`0`）和 `seed-89` 燕麦（`12`） |
| 选择 88 | `GET /seed-lots/seed-88` → 200 | 详情为 `seed-88 · 荞麦`，从 `storage.cabinet` 显示 `柜-独立` |
| 选择 89 | `GET /seed-lots/seed-89` → 404 | 显示 `批次不存在`，不残留 88 的标题或保存位置 |
| 新上下文重开 | `GET /seed-lots` → 200 | 回环夹具改为 `payload.lots: []`，显示 `暂无种子批次`，无行或旧详情 |

每版的 API 单独计数：首次列表返回两条，第二次返回空列表。空态使用同一服务的新浏览器上下文，不依赖前页缓存。浏览器记录真实可见文本及截图，判定与完整服务端请求日志一同核对。四个状态均不得出现「文档管理」或「文件名」。正确版全通过，错误对照只允许 `list:quantities` 失败；未执行或环境阻塞不算通过。

输出在 Git 忽略的 `frontcraft/artifacts/reviews/seed-lot-*/`，包括 `report.md`、结构化观测、构建日志、请求日志、夹具和逐步截图。不调用模型、不读真实保留集，不以演练结果评估真实业务数据或真实模型质量。
