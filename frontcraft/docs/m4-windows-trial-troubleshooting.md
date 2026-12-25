# Windows 私有试用：环境准备与阻塞排查

**适用：** 固定候选 B 的私有离线试用。本文只排查开跑前的 Windows、WSL/Docker、工具和 npm 缓存准备，不改变验收规则。先阅读独立试用协议，按试用指南在固定候选的干净检出执行。准备期间不访问真实业务 API、不使用模型密钥；通过缓存/镜像准备而联网不代表正式验收可以联网。

## 准备与正式验收的分界

- 准备阶段：安装或授权已有工具、等待 WSL/Docker Desktop 初始化、准备可信固定镜像，以及在许可网络环境中准备锁定依赖缓存。需要系统功能或重启时按本机所有者/管理员流程操作；重启会中断其他服务，先确认不会影响他人。
- 正式验收阶段：不下载 Docker 镜像或 npm 依赖，不替换镜像 digest，不修改锁文件/验收脚本，不关闭断言。脚本应在独立报告中把已知环境缺项记成 `blocked`，它不是产品失败，也不是通过。
- **证据归属：** 各步骤独立记录。正式验收入口的一次完整 `0` 才表示六组全过；`1` 为执行/断言/证据失败，`2` 为环境阻塞，`3` 为只运行了指定组的局部通过。准备阶段结果不能补齐正式批次；修好准备条件后，从干净候选重新运行并用新批次报告判断。

## 1. 先核对命令行工具

从仓库根目录用 PowerShell 7 只读查看命令是否可发现和版本是否能返回。Chrome 可以在非默认目录，但必须把准确可执行文件路径传给统一入口。

```powershell
$PSVersionTable.PSVersion
Get-Command git.exe, python.exe, node.exe, npm.cmd, docker.exe -ErrorAction SilentlyContinue | Select-Object Name, Source
git --version
python --version
node --version
npm.cmd --version
docker --version
```

- 缺命令或不是预期工具，记在准备阻塞；不要靠 `PATH` 猜路径。安装或用户 `PATH` 的修改由本机管理员/所有者处理。
- `Test-OfflineDelivery.ps1` 需要 PowerShell 7 与 `python.exe`；工作台需要 `node.exe`、`npm.cmd`、缓存和项目要求的 Linux 构建环境。
- Playwright 自定义目录须包含 `package.json`，Chrome 自定义位置须指向浏览器可执行文件；作为验收参数时填写这两种路径，不把绝对路径抄进可共享反馈。

## 2. WSL 与 Docker Desktop Linux 引擎

不要因 Docker CLI 已安装就假定引擎已启动。准备阶段运行：

```powershell
wsl --status
wsl --list --verbose
docker info --format '{{.OSType}}/{{.Architecture}}'
```

离线构建预期引擎为 `linux/x86_64`。`wsl` 不可用、WSL 状态异常或 Docker server 连不上：

1. 记录实际命令和错误类别；若 WSL 尚需启用系统功能、安装发行环境或重启，先确认权限和其他服务影响，再按设备所有者/管理员流程完成。安装器要求重启时，重启前保存工作。
2. 打开 Docker Desktop，等待 Linux engine 显示就绪后只读重查 `docker info`。Docker Desktop 内部发行版停启状态不能代替 server 响应。
3. 如果安装器拒绝把 WSL 数据目录放在安装目录里面，按安装器要求选择独立目录；不要移动、清理或覆盖已有 Docker 数据以试错。
4. 换 engine/context、重启或更新 Docker 可能影响已有容器与用户任务；不属于普通试用者的自行排障权限。不要停止不相关容器、编辑 daemon 配置或连续重试卡住的构建。

若端口、版本或 server 错误无法由当前用户安全解决，保留 `blocked` 结论并交管理员处理。正式验收不负责自动启动或重置 Docker。

## 3. 固定镜像与镜像连通性

本仓库只接受下面锁定的 Linux amd64 镜像；验收时不会拉取、改用 tag 或解析浮动版本：

```powershell
$image = 'node@sha256:4e6b70dd6cbfc88c8157ba19aa3d9f9cce6ba4703576d55459e45efcbc9c5f5d'
docker image inspect $image --format '{{.Os}}/{{.Architecture}}'
```

预期 `linux/amd64`。如果返回本地无该 image、daemon 不可用或架构不匹配，记作准备未完成。准备者可在有授权且网络可用的准备环境中预取**完全相同的 digest**；试用期间不能拉取。若 Docker Hub 直连不可用：

- 先问网络/设备管理员是否有获批的可信 Docker 镜像代理或离线镜像交付；不要把来源不明的公共代理写进仓库或照搬他人的 daemon 配置。
- 代理必须能按原 digest 提供镜像；获取后仍用上面的 `docker image inspect` 验证解析和平台。只看镜像名相同、可启动或本地存在，不足以证明摘要匹配。
- 如果无法确认来源与 digest，停止准备，记录镜像准备阻塞。不要改 `frontcraft/runner/build.py` 的 pin，不要以联网 `docker pull node:24` 代替。

任何 daemon registry-mirror 改动均可能改变全机镜像获取来源，需管理员授权并在准备记录中说明；不要随试用指南把个人镜像站配置带入其他设备。

## 4. npm 缓存（Windows 与容器 Linux x64/glibc）

工作台生产构建在宿主 Windows 上离线安装；固定 B 的隔离构建在 Linux/amd64 容器里离线安装。因此只在 Windows 上成功跑过 npm install，不证明容器需要的原生包已缓存。锁文件至少包含下列 Linux/glibc 项及版本：

| 锁文件包 | 版本 | 用途 |
| --- | --- | --- |
| `@rolldown/binding-linux-x64-gnu` | `1.5.1` | Linux x64/glibc Vite/Rolldown 绑定 |
| `lightningcss-linux-x64-gnu` | `1.33.0` | Linux x64/glibc CSS 原生包 |

用与入口相同的 npm cache 参数查询匹配记录（查询只读；结果用于初筛，不替代正式锁文件 SHA-512 验证）：

```powershell
$npmCache = 'C:/path/to/your/npm-cache'
npm.cmd cache ls '@rolldown/binding-linux-x64-gnu' --cache $npmCache
npm.cmd cache ls 'lightningcss-linux-x64-gnu' --cache $npmCache
Test-Path -LiteralPath (Join-Path $npmCache '_cacache/content-v2')
```

没有匹配记录、缓存目录不存在，或正式运行报 `ENOTCACHED`/缓存 integrity 错误：停止正式批次并按 `blocked` 记录。准备阶段由获准的依赖管理员按仓库锁文件和既定来源补齐 Windows 及 Linux x64 glibc 的**精确锁定包**；不要在试用检出更新 lockfile、运行在线 `npm install`、直接改缓存内容或把宿主 `node_modules` 复制进 Linux 容器。准备完成后重跑正式入口，让入口自身验证。

## 5. Playwright、Chrome 与本机端口

- 默认参数见 [`review_runtime.py`](../evals/review_runtime.py)；工作区运行时布局不同时，用 `-PlaywrightPath` 指向含 `package.json` 的 Playwright 包目录，用 `-Chrome` 指向浏览器可执行文件。检查 `Test-Path` 只说明路径存在，入口仍需确认浏览器实际可启动。
- 工作台与独立 Vite 预览都应绑定 `127.0.0.1`；不要用 `--host 0.0.0.0`，也不要把无认证的本地 API 暴露到 LAN/公网。
- 如果手动交付步骤的默认端口 `8000` 被占用，先找一个当前空闲的本机端口，统一把 API 的 `--port` 和浏览器地址改成同一数字。不要停止或重启占用该端口的陌生服务。
- 浏览器没打开、页面空白或验收阻塞时，先记步骤及实际提示；确认是浏览器/Playwright路径缺项后再校正参数。不要为让验收变绿而跳过浏览器组或降级到局部结果。

## 6. 安全复跑与升级路径

1. 只记录脱敏环境类型、受影响步骤、工具类别、实际退出码与错误摘要；不要共享系统用户名、绝对路径、完整环境转储、镜像仓库地址、认证配置或原始日志。
2. 不清除 npm 缓存、Docker 数据、已有容器或临时报告来“重置”问题。每次重跑由入口新建批次；保留先前失败/阻塞结论，不用新结果反写旧报告。
3. 如果卡在 Docker 启动或引擎请求超时，先停止重试并检查 Desktop 状态；如果卡在缓存就补齐受信精确锁定内容；缺工具就由设备管理员准备。任何准备变更完成后再从固定候选干净检出运行正式入口。
4. 正式入口结果见[统一离线验收说明](m4-local-offline-delivery.md#如何读报告)。独立合成工单下载与 ZIP 条件见试用指南及[ZIP 契约](m4-export.md#external-ticket-zip)。
