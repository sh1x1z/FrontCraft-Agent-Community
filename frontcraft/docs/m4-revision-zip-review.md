# M4 · 模拟第 06 题：选中版本 ZIP 独立交付

13-6 用同一合成校准记录模板、数据和锁定依赖制作两份 ZIP。正确版是选中的「校准记录 · 复核」；错误对照是仍能构建的「校准记录 · 草稿」。除了版本快照，两包内容相同。此演练不经过工作台或产品导出 API；产品导出的独立验收见 [T12](m4-export.md)。

## 复跑

在仓库根目录用 PowerShell 执行：

```powershell
Set-Location frontcraft
python -m evals.revision_zip_review
python -m unittest discover -s tests -p test_revision_zip_review.py
```

需要 Node/npm、已填充的本机 npm 缓存、Playwright 和 Chrome。可传 `--npm-cache`、`--playwright-path`、`--chrome`。无需 Docker、工作台、API 或模型；不联网补依赖。系统临时目录必须在 checkout 外。独立工程及回环预览随运行结束清理。

## 判定与证据

1. 核对完整包成员及内容，只解包和执行本仓库固定的两个合成项目。ZIP 含源码、锁文件和可执行 README，不含工作台运行态、依赖目录、构建产物或提交机器路径。
2. 在两个新空目录，按包内说明分别执行离线安装、独立类型检查和构建，保存各自真实退出码。两版全部通过才在回环地址启动 Vite 生产预览。评审给预览分配临时端口，避免占用 README 示例端口；其余命令与说明一致。
3. Chrome 读取可见标题并点击 `cal-01`。正确版须显示「校准记录 · 复核」，不出现草稿标题，详情显示「合格」和 `18.5`。对照虽然构建和详情都成功，但必须仅因 `selected-title` 被拒绝。环境阻塞或未执行不算通过。

输出位于 Git 忽略的 `frontcraft/artifacts/reviews/revision-zip-*/`。从 `report.md` 可打开每份交付 ZIP、包内 README 与锁文件副本、构建/预览/浏览器日志及交互截图；`report.json` 保存包成员、哈希、实际退出码和判定。合成演练不读取真实保留集、不计入真实模型 A/B/C。
