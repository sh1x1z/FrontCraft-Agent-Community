# M4-T15 · 第二份合成工单契约独立迁移验收

## 范围

本验收按独立迁移路径执行：使用未内置的合成 OpenAPI 工单契约、显式字段映射及本地合成记录，调用通用 PageSpec / Vue 工程生成器导出独立 ZIP。工作台/API 的通用契约导入导出不在本次范围内；不连接真实后端，不调用模型或公网服务。

契约和映射位于 `frontcraft/examples/tickets/`。映射显式指定 `records_path: ["data", "records"]`、`totalCount`、`pageIndex/pageSize`、工单 ID `ticketKey`、状态枚举及 `/api/tickets` 查询/详情路径。页面标题、字段标签及空/错误提示由映射提供。既有文档样例继续使用 PageSpec 默认文案和固定样例数据。

独立 Mock 按 PageSpec 中的列表/详情路由、字段绑定、记录路径、总数路径、分页与筛选参数构造响应。详情 ID 找不到时返回 404 和合成错误 JSON。Mock 只随独立预览工程运行；不会请求真实服务。

## 复跑

需要当前项目的 Python、Node.js/npm、已缓存的锁文件依赖、Playwright 与本机 Chrome。首次 npm 安装严格离线；缓存不完整时会失败，不自动改为联网安装。

从 `frontcraft` 目录运行：

```powershell
python -m unittest discover -s tests -p test_migration_drill.py -v
python -m runner.ticket_migration_drill
```

可选参数：`--output` 指定截图/报告目录，`--npm-cache`、`--playwright-path`、`--chrome` 指定本机运行环境。脚本将生成 ZIP、解压到临时目录、离线 `npm ci`、执行 `npm run build`，启动只监听 `127.0.0.1` 的 Vite，再用本机 Chrome 与 Playwright 检查。

## 2026-12-18 验收记录

- 4 项 T15 Python 测试通过：嵌套记录映射、生成物业务文案隔离、ZIP 文件与数据、可重复导出和锁文件元数据一致、拒绝覆盖已有输出。
- 独立 ZIP 解压到临时目录后 `npm ci --offline --ignore-scripts --no-audit --no-fund` 成功；`npm run build` 中的 Vue/TypeScript 类型检查及 Vite 生产构建通过。
- Chrome `159.0.8154.107` 浏览器验收通过：`subject + state + pageIndex + pageSize` 查询得到 `data.records`，文本筛选生效，工单详情 ID 对应，未知 ID 返回 404，页面详情 404 可见并能重试恢复；页面无“文档”业务文案、无脚本异常或外部请求。
- 报告和手机视口截图位于 `frontcraft/artifacts/t15-ticket-migration/`。自动化复跑的临时工程及 `node_modules` 会在退出后清理。

## 限制

- 只验证当前 OpenAPI 子集可表达的字符串 ID、单一 `{id}` 详情路径、文本/枚举筛选和整数分页；未扩展复杂 schema、认证或真实后端兼容性。
- 浏览器验收覆盖 390px 手机视口与 Mock 查询/详情错误重试；未做多浏览器或部署环境验收。工作台导入、构建和下载由独立的 [17-2 工单交付复验](m4-external-contract.md#ticket-delivery-acceptance)覆盖，不计为新的 T15 指标。
- 完成本项不等于 T01–T15 全部通过，也不表示 MVP 总体验收完成。
