# M1 独立导出与验收记录

日期：2026-12-17。默认主线为 B 分栏，A 表格抽屉作为对照。

## 可交付工程

仓库保留验收记录，生成目录和 ZIP 可在本地重建。首次克隆后，从 `frontcraft` 目录运行 `python -m generator --layout both --output artifacts/m1-export-verified-2`，可得到 `documents-b-split`、`documents-a-table` 及对应 ZIP。已有输出时请另选空目录。复跑 `tests/export_browser.cjs` 前，须在上述默认路径的两个工程内分别安装锁定依赖。

ZIP 白名单包括 Vue 页面、Vite/TypeScript 配置、Node 24 使用说明、锁文件和 23 条合成文档数据；不包含 `node_modules`、`dist`、个人资料、环境变量或凭证。数据按更新时间降序排列，共 12 条失败记录；`doc-017` 为最新失败记录，错误详情为“格式无法识别”。

## 验收结果

| 项目 | 结果 | 证据/范围 |
| --- | --- | --- |
| CLI 默认 B、A/B 对照、非法选项、拒绝覆盖 | 通过 | `python -m unittest discover -s tests -v`，16 项通过；ZIP 可重复生成且字节一致 |
| ZIP 内容与启动说明 | 通过 | `test_export.py` 核对 ZIP 文件白名单、文件一致性、锁文件依赖和数据数量 |
| A/B 锁定依赖、类型检查、构建 | 通过 | Node 24.15.0；宿主机 `npm ci && npm run build`，且 Docker 断网容器 `npm ci --offline && npm run build` 均通过 |
| Docker 运行约束 | 通过 | 非 root `node` 用户、`--network none`、只读根目录、只读源码挂载、临时可写目录、2 CPU、2 GB、128 PIDs；新建缓存卷及容器均已清理 |
| 超时回收探针 | 通过 | 容器内 1 秒超时退出码 124，`--rm` 自动回收 |
| 列表 500、详情 404、重试和查询保留 | 通过 | 两版本机 Chrome；重试后页面恢复，列表筛选仍为 `FAILED` 和“接入” |
| 详情请求竞态 | 通过 | 两版本机 Chrome；延迟旧请求完成后，页面仍展示最后选中的 `周会纪要.docx` |
| 全宽度视觉回归 | 已有上一轮结果 | B/A 各 12 组既有布局记录（本地留存），该报告对应当时的原有 8 条 Mock 工程 |

浏览器回归脚本短时启动 B/A Vite，分别绑定 `127.0.0.1:5273` 和 `127.0.0.1:5274`，结束时回收子进程。仅本机 Chrome 验证，没有声称浏览器运行在 Docker 隔离环境。

## 从 ZIP 独立复跑

PowerShell：

```powershell
Expand-Archive .\documents-b-split.zip .\documents-b-split
Set-Location .\documents-b-split
npm ci
npm run typecheck
npm run build
npm run dev -- --host 127.0.0.1
```

仓库回归命令（从 `frontcraft` 目录执行）：

```powershell
python -m unittest discover -s tests -v
$env:PW_LOCAL = "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright"
node tests/export_browser.cjs
```

## 范围限制

当前 CLI 生成固定知识库契约和已批准的两个 PageSpec；不是任意 OpenAPI 的通用页面迁移器，也没有模型调用或工作台。契约无法解析时会在来源位置报错。真实后端、生产数据、实体移动设备以及浏览器容器化尚未覆盖。全套 T01–T15、M2–M4 仍按项目计划逐步验收。
