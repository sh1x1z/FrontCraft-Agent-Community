# 一键离线验收与交接（19–20）

这条命令面向 Windows 本地复跑。它使用固定响应、合成数据和现成工具，不需要模型密钥，不接真实业务 API。公开验收仍为 T01–T13、T15 共 14 项；工单恢复及六题模拟各有独立报告，不计入公开 14 项，也不是盲测。

## 从干净检出运行

1. 准备 Git、PowerShell 7、Python、Node.js/npm、Chrome、Playwright、本机 Docker Desktop Linux 引擎，以及[固定镜像和锁定包缓存](m3-build.md)。命令不会拉镜像、下载缺包或用已有的主工作树 `dist` 和 `node_modules` 代替重建。
2. 如要复现某次结果，检出[对应证据提交](m4-public-reproduction.md)，从该检出根目录运行。建议先确认 `git status --short` 无输出，运行期间不要切分支、改代码或改依赖。
3. 执行以下命令，记下输出里的 `Evidence:` 路径和退出码。已有缓存不在此处时替换路径；浏览器工具不在默认位置时也可显式传参。

```powershell
./Test-OfflineDelivery.ps1 -NpmCache "$HOME/.npm-cache"
$LASTEXITCODE
```

可选 `-PlaywrightPath`（指向 Playwright 包目录，包含 `package.json`）、`-Chrome`（Chrome 可执行文件）。默认依次跑临时工作台生产构建与外部 Chrome 回归、Python 全量、公开验收、默认离线评测、六题合成评审、工单交付及重启恢复。生产构建通过后才运行对应工作台 Chrome；独立检查组分别保留结果。

## 如何读报告

入口每次创建新的 `frontcraft/artifacts/local-delivery/delivery-*/`：

- `report.md` 适合先看全局及失败组；`index.json` 记录开始时的提交、工作区状态、是否能在结束时复核同一检出、各组结论及子进程退出码。索引中的带目录路径相对 `frontcraft/`（各组 `logs` 文件名相对本次 `delivery-*`）。
- 有独立批次的组会链接该次运行创建的目录，不能用前一批报告补齐本次。缺报告、错批次、状态与子进程退出码不符，均不视为成功。
- 公开验收详见组内 `results.json`；默认评测看 `summary.json` 与 `report.md`；工单看 `report.json` 及 `workbench-prepare.json`、`workbench-resume.json`。故障夹具的预期停止可让检查通过，但不会改成任务成功。

| 总退出码 | 含义 | 下一步 |
| --- | --- | --- |
| `0` | 六组均通过，检出在运行前后可复核。 | 对照 `index.json` 的提交和实际批次。 |
| `1` | 有执行或断言失败、证据无效，或无法确认同一检出。 | 先看失败组日志；修正后从新批次复跑。 |
| `2` | 没有已知失败，但至少一组被本地条件阻塞。 | 按报告确认本机缓存、Chrome/Playwright、Docker 或固定镜像是否可用。 |
| `3` | 显式选择的组已通过，但其余组未执行。 | 仅代表局部验证，不当作完整验收。 |

如只想查工作台或工单，可局部复跑：

```powershell
./Test-OfflineDelivery.ps1 -Only workbench -NpmCache "$HOME/.npm-cache"
./Test-OfflineDelivery.ps1 -Only workbench,ticket -NpmCache "$HOME/.npm-cache"
```

常见阻塞可先按同样命令指定正确的缓存或工具路径；不要删除现有缓存，也不要用关闭门禁的方式让验收通过。需要检查阻塞提示时，可传入不存在的测试路径，不改任何实际配置。若 Git 或 Python 无法启动入口，本次可能还未创建索引。原始日志、截图、ZIP、SQLite 均留在本机。
