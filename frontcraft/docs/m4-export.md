# 工作台当前版本独立导出（M4-T12 / 17-2）

## 内置文档 ZIP（M4-T12）

工作台执行“导出已验证 ZIP”时只对固定响应任务的当前选中 B 分栏版本开放。服务端再次校验任务已完成、项目和任务活动版本一致、该版本最新构建为 `passed`，并计算固定生成器文件映射的 SHA-256 与构建报告 `projectHash` 比较。未构建、构建失败/阻塞、哈希不匹配、A 对照、真实/模拟任务或旧版本请求均返回冲突，不生成压缩包。请求只接受同源空 JSON，不接受文件路径、命令或任意规格。

ZIP 只含模板白名单中的 Vue 页面、Vite/TypeScript 配置、固定锁文件、README 与合成 `documents.json`；不含 `node_modules`、`dist`、SQLite、检查报告、证据目录、环境文件或凭证。打包文件与同一固定构建器输入一致。

## 工作台操作

1. 固定响应模式选择 B，按[演示指南](demo.md#构建检查并导出当前-b-版本)使用本机 API 对当前版本发起构建，等待通过后刷新工作台。
2. 点击“导出已验证 ZIP”，浏览器下载 `frontcraft-documents-b-split.zip`。如构建报告不再是最新通过结果，服务端会拒绝导出。
3. 将 ZIP 解压到空目录，在该工程目录执行：

```powershell
npm ci
npm run typecheck
npm run build
npm run dev -- --host 127.0.0.1
```

打开 Vite 输出的本机地址，验证列表、名称/状态筛选和详情。预览使用随包的本地固定 Mock，无须工作台 API 或真实后端。首次 `npm ci` 需要 npm 源或已有缓存；本次验收使用本机离线缓存，没有下载依赖。

<a id="external-ticket-zip"></a>

## 外部工单 ZIP（17-2）

[工单交付入口](m4-external-contract.md#交付合成工单-b-工程)使用独立的 `POST /api/revisions/{id}/ticket-build` 和 `POST /api/runs/{id}/ticket-export`；内置文档的构建、浏览器检查和导出端点不变。只有仓库受信合成工单契约及有效映射的当前固定 B 版本可用，服务端逐次核对最新构建结果与工程哈希。来源或版本切换后不能沿用先前的构建报告。

`frontcraft-tickets-b-split.zip` 只含固定 Vue 工程、锁文件、本地 Mock 配置和 `tickets.json`，不含文档样例、工作台数据库或报告。外部工单未接入工作台内的浏览器运行器；独立验收是另一条路径，不是下载的前提。

关闭工作台，在一个空目录解包后，从工程目录执行（只运行来源明确的 ZIP）：

```powershell
npm.cmd ci --offline --ignore-scripts --no-audit --no-fund --cache "$HOME/.npm-cache"
if ($LASTEXITCODE -ne 0) { throw '离线依赖安装失败' }
npm.cmd run typecheck
if ($LASTEXITCODE -ne 0) { throw '类型检查失败' }
npm.cmd run build
if ($LASTEXITCODE -ne 0) { throw '生产构建失败' }
npm.cmd run dev -- --host 127.0.0.1
```

打开 Vite 输出的本机页面，可按工单主题和状态筛选、打开详情。随包 Mock 不需工作台 API 或真实后端。自动化复验见[17-2 脚本](m4-external-contract.md#ticket-delivery-acceptance)，证据见[公开复验记录](m4-public-reproduction.md)。

## 2026-12-18 内置文档验收记录

- API 门禁测试覆盖未选择、构建未运行、最新构建失败、工程哈希不匹配、拒绝额外请求参数以及 ZIP 白名单/锁文件/启动说明。
- M3 工作台 Chrome 回归中，构建前导出按钮禁用；构建通过后下载成功，Content-Type 为 `application/zip`，文件名正确。构建和浏览器检查的原有回归仍通过。
- 浏览器下载的 ZIP 解压到全新临时目录后执行 `npm ci --offline --ignore-scripts --no-audit --no-fund` 与 `npm run build`，均通过；在 Chrome `159.0.8154.107` 打开独立 Vite 预览，查询 `FAILED + 接入` 返回 2 条，打开详情成功。
- 未覆盖真实后端 API、A 版导出、任意契约/源码导出、非 Windows 平台和已发布部署。当前导出仅服务于固定 B 样例的独立复跑。
