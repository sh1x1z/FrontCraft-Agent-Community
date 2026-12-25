# Docker 与 Windows 配置指南

## 运行模型

FrontCraft-Agent 当前没有面向用户的 `docker compose up` 常驻部署配置。Docker 只用于隔离构建和浏览器/ZIP 离线验收；本地工作台由 Windows 上的 Python API 和 Vue 构建产物提供。不要因为仓库存在 Docker 验收脚本，就把它当成已支持的生产容器镜像。

## Windows 本地体验

在仓库根目录打开 PowerShell 7：

```powershell
Set-Location frontcraft
npm.cmd --prefix apps/workbench ci --ignore-scripts --no-audit --no-fund
npm.cmd --prefix apps/workbench run build
python -m apps.api --db "$env:LOCALAPPDATA\FrontCraft\demo.sqlite3" --port 8000 --workbench
```

仅在离线体验时，如果希望把数据库放到其他本地目录，只需修改 `--db` 参数；不要把 SQLite 文件放回 Git 仓库。服务默认绑定 `127.0.0.1`，不要改成公网监听后直接使用。

## Docker 离线验收

完整验收前确认 Docker Desktop 已切换到 Linux containers，并且本机已有仓库记录的固定镜像、Linux npm 缓存、宿主 Windows npm 缓存、Chrome 和 Playwright：

```powershell
./Test-OfflineDeveloper.ps1 -Full -InstallLockedDependencies `
  -NpmCache "$HOME/.npm-cache" `
  -PlaywrightPath "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright" `
  -Chrome "$env:ProgramFiles/Google/Chrome/Application/chrome.exe"
```

脚本只使用已有缓存和固定镜像，不拉取镜像、不联网安装依赖、不把模型密钥传入构建容器。Docker、缓存或浏览器条件缺失时会明确报告阻塞并退出非零。

## 从已保存工单切到无模型交付

本节只恢复已保存的真实工单版本，不调用模型。若刚完成上面的本地体验，演示库里没有真实工单。不要复制或合并两个数据库。
在真实工作台核对交接目标版本、标题与摘要，点击“准备隔离交付”。在原终端按 Ctrl+C 停止服务，回到**仓库根目录**：

```powershell
docker version --format '{{.Server.Os}}'
if ($LASTEXITCODE) { throw 'Docker 引擎不可用' }
# 确认上面输出为 linux。以下路径和端口必须对应本机已有缓存与原工作台。
./Start-TicketDelivery.ps1 -NpmCache "$HOME/.npm-cache" -Port 8000
```

脚本使用同一 Windows 用户的 `%LOCALAPPDATA%\FrontCraft\runtime.sqlite3`，清除子进程中的双供应商密钥，先构建再启动。
Playwright 不在默认位置时传入 `-PlaywrightPath` 指向已安装的包目录。使用原浏览器配置文件和原地址（不要混用 localhost 和 127.0.0.1），
点击“导入外部契约 → 恢复交接版本”，核对版本后点“验收当前确认版本”。浏览器、构建均通过后才能下载对应 ZIP。
若交接失配，先核对是否保存了更新版本或切换了浏览器；不要为恢复版本再次调用模型。

## 配置样例和密钥

仓库根目录的 `.env.example` 只列出变量名称和安全注释，不能复制成含真实值的 `.env` 后提交。离线体验不需要 `DEEPSEEK_API_KEY` 或 `DASHSCOPE_API_KEY`；真实试跑只能由受批准的服务端进程从环境变量读取，不能把该变量注入前端、Docker 构建、浏览器或日志。

## 常见路径

| 内容 | 默认位置 |
|---|---|
| 本地数据库 | `%LOCALAPPDATA%\FrontCraft\demo.sqlite3` |
| 工作台构建目录 | `frontcraft/apps/workbench/dist` |
| npm 缓存 | `$HOME/.npm-cache`（以本机实际配置为准） |
| Chrome | `%ProgramFiles%\Google\Chrome\Application\chrome.exe` |
| Playwright | 由 `-PlaywrightPath` 显式指定 |

## 失败处理

先阅读预检输出，再补齐对应本地条件。不要删除 `--offline`、改用未锁定版本、跳过 Docker 构建或把主工作树的 `node_modules`/`dist` 当作独立验收证据。
