# GitHub Actions 失败排查

仓库的 `Offline regression` 是单个 Windows job，目标是验证离线代码和文档门禁。它不会读取模型密钥、访问供应商、执行真实模型调用或创建 Release。收到失败邮件时，先区分 **工作流本身失败**、**代码/文档断言失败** 和 **环境/缓存阻塞**，不要把任何一种当成真实模型质量结论。

## 先看哪里失败

打开 GitHub Actions 的具体运行，按顺序看第一个红色步骤：

| 步骤 | 常见原因 | 本地复现 |
|---|---|---|
| Check out source | 分支/提交不可用或 GitHub 平台异常 | `git fetch` 后确认提交存在 |
| Set up Python / Node.js | runner 镜像或版本安装异常 | 检查 Python/Node 版本要求 |
| Reject model credentials | CI 环境被注入了 `DEEPSEEK_API_KEY` | 清理仓库/组织/环境 secret，不要把 key 加入离线 job |
| Test offline environment preflight | runner 缺 PowerShell、Python、npm、Node 或缓存路径 | `pwsh -NoProfile -File tests/Test-OfflineEnvironment.ps1` |
| Test repository hygiene rules | 追踪了凭据文件名或疑似硬编码值 | `pwsh -NoProfile -File Test-RepositoryHygiene.ps1` |
| Audit offline workflow policy | 工作流尝试联网、注入密钥或放宽门禁 | `pwsh -NoProfile -File tests/Test-OfflineWorkflow.ps1` |
| Validate documentation links and entrypoints | Markdown 链接、脚本入口或计划引用过期 | `pwsh -NoProfile -File tests/Test-Documentation.ps1` |
| Check current candidate decision | 1.0 状态、固定请求哈希或费用边界文案不一致 | `pwsh -NoProfile -File tests/Test-CandidateConsistency.ps1` |
| Run Python regression | 代码测试失败、环境编码或依赖问题 | `Set-Location frontcraft; python -m unittest discover -s tests -q` |
| Install/Build Workbench | npm 缓存、锁文件、类型检查或 Vite 构建失败 | `npm.cmd --prefix frontcraft/apps/workbench ci --offline --ignore-scripts --no-audit --no-fund` 后运行 `npm.cmd --prefix frontcraft/apps/workbench run build` |

## 常见处理规则

1. **先修第一个失败步骤。** 后续红色步骤可能只是前置失败的连锁结果。
2. **不要给离线 job 配置 `DEEPSEEK_API_KEY`。** 当前工作流故意拒绝模型凭据；真实试跑不是 CI 任务。
3. **不要删掉 `--offline`、放宽仓库卫生或跳过测试。** 这会把环境问题伪装成通过。
4. **依赖失败先确认锁文件和缓存。** 不要在线升级包、修改 lockfile 或提交 `node_modules`/`dist`。
5. **文档失败按仓库相对路径修复。** 不要把本机绝对路径、数据库、截图或私有反馈复制进公开文档。
6. **修复后重新推送新的提交。** 不要用旧成功运行替代当前提交的证据。

## 本地与 GitHub 结果不同

本地完整复验还可能需要 Docker、Chrome、Playwright 和固定缓存；GitHub Actions 当前主要检查 Python、文档门禁和 Workbench 构建，不等同于完整浏览器/ZIP 验收。反过来，GitHub runner 的 npm 缓存命中也不代表另一台 Windows 机器具备相同缓存。两者应分别记录提交 SHA、环境、命令和退出码。

## 失败邮件过多时

- 检查是否同时触发了 `push`、Pull Request 和手动运行；同一提交可能有多个 workflow run；
- 先打开失败 run 的 `Summary` 和第一个失败步骤，再判断是否需要修复代码；
- 不要通过关闭 Actions、删除测试或添加 secret 来消除邮件；
- 如果是 GitHub 平台或 runner 短暂故障，保留失败记录，平台恢复后对**同一提交**重新运行并记录重跑原因。

## 安全提醒

公开日志中不要粘贴 API Key、SSH 私钥、完整请求体、数据库路径、内部 URL 或供应商响应。安全问题按 [`SECURITY.md`](../../SECURITY.md) 的私密报告要求处理。
