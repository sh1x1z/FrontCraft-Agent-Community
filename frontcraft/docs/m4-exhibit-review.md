# M4 · 模拟第 02 题：展区筛选与服务端分页

这是 13-2 的固定候选演练，与[模拟第 01 题](m4-observation-review.md)共用离线构建和取证代码。两题仍有独立入口；不使用模型、真实保留集或产品工作台，结果不计入真实盲测。

## 复跑

在仓库根目录用 PowerShell 运行：

```powershell
Set-Location frontcraft
python -m evals.exhibit_review
python -m unittest discover -s tests -p test_exhibit_review.py
```

使用已有 Node/npm、工作台锁文件对应的离线缓存、Playwright 和 Chrome；可按需传 `--npm-cache`、`--playwright-path`、`--chrome`。不需要 Docker，不下载依赖。两份候选都通过类型检查和生产构建才启动 Chrome；命令结束时关闭临时回环服务并清理临时工程。只评审仓库内的固定候选，不接受外部工程路径。

## 独立判定

独立夹具包含 7 件展品。模拟 API `GET /exhibits` 先按展区过滤、再按每页 2 件分页；返回的 `total` 是分页前数量。API 只返回当前页的数据和总数，不把预期检查项传给页面。

| 检查点 | 请求 | 实际页面应显示 |
|---|---|---|
| 进入全量第 1 页，再翻到第 2、3 页 | 对应 `page=1/2/3`，`limit=2`，不传 `hall` | 按顺序显示全量展品，始终共 7 条 |
| 从全量第 3 页选 B | `page=1&limit=2&hall=B` | 重置第 1 页；羽毛、蕨叶，共 5 条 |
| 继续翻到 B 第 2、3 页 | 后两次请求须保持 `hall=B` | 第 2 页珊瑚、雪晶；第 3 页仅木纹，共 5 条 |
| 清除展区 | `page=1&limit=2`，不传 `hall` | 回到全量第 1 页；松针、羽毛，共 7 条 |

判定同时核对回环请求记录与浏览器响应、页面页码、总数和可见行；查询参数顺序不影响结果。错误对照只改变「下一页」调用，使 B 第 2、3 页的请求不传 `hall`。只有正确候选全通过且故障版恰好在这两步的请求、总数、可见行上失败，整体演练才通过。构建失败、环境阻塞或其他业务失败都不算成功识别预设错误。

取证目录为 `frontcraft/artifacts/reviews/exhibit-*/`，含 `report.md`、`report.json`、夹具、日志、步骤数据和截图；材料被 Git 忽略，干净检出后需重跑。
