# FrontCraft-Agent 贡献者提交前检查清单

提交或发起评审前逐项确认。未完成的项目应标记为阻塞，不要用“应该可以”替代实际结果。

## 环境与范围

- [ ] 在 Windows/PowerShell 环境中复现，记录 Python、Node.js、npm、Docker、Chrome 和 Playwright 版本。
- [ ] 使用仓库现有锁文件、Docker 镜像和 npm 缓存；没有为了通过检查而升级依赖或改用未锁定版本。
- [ ] 已阅读相关实现、测试和 [1.0 产品契约与支持矩阵](m5-1.0-scope.md)。
- [ ] 改动仍在固定 B 主线和已批准范围内，没有顺手扩大 API、页面、布局、权限或存储边界。

## 代码与单测

- [ ] 已执行 `git diff --check`。
- [ ] 已执行：

  ```powershell
  Push-Location frontcraft
  try {
    python -m unittest discover -s tests -q
    if ($LASTEXITCODE -ne 0) { throw 'Python 回归失败' }
  } finally {
    Pop-Location
  }
  ```

- [ ] 新增或修改的行为有测试覆盖；没有删除、跳过、放宽或注释掉既有断言。
- [ ] 没有保留 `TODO`、调试输出、死代码、静默吞异常或未使用的临时文件。

## 工作台、浏览器与 ZIP

- [ ] npm 依赖可从本机缓存离线安装：

  ```powershell
  npm.cmd --prefix frontcraft/apps/workbench ci --offline --ignore-scripts --no-audit --no-fund
  ```

- [ ] 已执行 `npm.cmd --prefix frontcraft/apps/workbench run build` 并记录返回码。
- [ ] 已执行完整离线交付验收：

  ```powershell
  ./Test-TicketCopyTrial.ps1 `
    -NpmCache "$HOME/.npm-cache" `
    -InstallLockedDependencies
  ```

- [ ] 浏览器场景、四路 ZIP 和导出 hash 均有结果；失败路径按预期停止，没有把 `blocked` 记成 `passed`。
- [ ] 报告中的 `realModel.status` 为 `not_run`，真实调用次数为 `0`；模拟结果已明确标注为离线模拟。

## 安全与隐私

- [ ] `git status --short` 中没有 `.env`、密钥、token、证书、凭证、数据库、真实用户文件或未审阅报告。
- [ ] 没有把 `DEEPSEEK_API_KEY` 或任何凭证写入代码、前端、请求预览、日志、数据库、ZIP 或 Git。
- [ ] 没有把完整契约、接口响应、聊天历史、截图、源码、机器环境或真实业务数据加入模型请求。
- [ ] 未访问供应商、未发送真实模型请求、未查询余额；如果任务需要这些行为，已先取得精确范围的单独批准。
- [ ] 没有修改认证、权限、数据库 schema、存储边界或出站字段；确需修改时已停止并申请审批。

## Git 与评审信息

- [ ] `git diff --stat` 和 `git status --short` 只包含本次任务文件。
- [ ] 提交只包含一个独立 Gate，提交信息符合仓库现有风格。
- [ ] 评审说明包含改动文件、实现理由、实际验证命令、结果、未覆盖场景和安全/审批结论。
- [ ] 已在独立 clean checkout 复跑最终命令，或明确记录尚未完成的 G201 阻塞项。
- [ ] 未使用 `--force`、`--no-verify`、`rebase`、`reset` 或其他绕过历史/检查的方式。

## 发布判断

- [ ] 没有因离线回归通过而宣称真实模型能力已验证。
- [ ] 没有创建 GitHub Release、公开 1.0 发布或对外承诺支持范围。
- [ ] 如果仍存在真实调用、费用硬上限、上下文外发、权限/存储边界或独立复验阻塞，结论明确写为 `NO-GO`。
