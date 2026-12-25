# FrontCraft-Agent Community

从 OpenAPI 契约和字段映射生成 Vue 列表分栏页，在本机预览、修改并保存版本。交付前可用 Docker 构建工程、用 Chrome 检查页面，再导出确认版源码 ZIP。

**v1.0.0** · [Apache-2.0](LICENSE) · [快速开始](frontcraft/docs/m5-public-quickstart.md) · [操作演示](frontcraft/docs/m5-public-demo.md)

## 快速开始

使用 Windows、PowerShell 7、Python 3.14、Node.js 24 和 npm。下载并解压发行版源码 ZIP，或克隆仓库，在包含本文件的目录执行：

```powershell
Set-Location frontcraft
npm.cmd --prefix apps/workbench ci --ignore-scripts --no-audit --no-fund
if ($LASTEXITCODE -ne 0) { throw '安装失败' }
npm.cmd --prefix apps/workbench run build
if ($LASTEXITCODE -ne 0) { throw '构建失败' }
python -m apps.api --db "$env:LOCALAPPDATA\FrontCraft\community-demo.sqlite3" --port 8000 --workbench
```

首次安装依赖可能需要网络。打开 [本地工作台](http://127.0.0.1:8000)，进入“导入外部契约”，选择“工单管理示例”，点击“确认并生成 B 预览”。尝试修改标题，比较原版和提案后再保存。按 Ctrl+C 停止服务。

演示使用合成数据，不需要 API Key。

## 公开离线验收

回到仓库根目录执行 `./Test-OfflineDeveloper.ps1 -InstallLockedDependencies -NpmCache "$HOME/.npm-cache"`。完整交付验收另需 Docker、Chrome、Playwright 与本地缓存，见[离线复验步骤](frontcraft/docs/m5-public-rc-handoff.md)。

## 适用范围

- 适合验证契约映射、版本恢复和源码交付。自然语言修改限固定 B 工单的三项文案和两个展示属性，不能任意生成页面。
- 真实工单入口 `--ticket-live` 需要单独配置、逐次确认，可能产生费用。密钥只从服务端环境读取。不要导入生产数据，工作台没有默认身份认证，不要暴露到公网。
- [模型配置](frontcraft/docs/m5-provider-config.md) · [提案与交付](frontcraft/docs/m5-ticket-model-guide.md) · [安全策略](SECURITY.md)

## 验证记录

下列编号指来源项目的历史实验，不是本仓库提交或本次安装的成绩。离线保留题中，本地规则通过 16/16，模拟 Responses 通过 15/16；模拟结果不代表供应商能力。

| 路径 | 结果 |
| --- | --- |
| 本地规则 | 扩展集 66/66，不计入真实模型成绩 |
| 真实模型 | G319 为 1 次固定合成试跑。G376 首轮 DeepSeek：13/16 场景、19/22 回合，拒绝 2/5；R10 DeepSeek 复验：16/16 场景、22/22 回合，拒绝 5/5 |
| 标题修改与确认版 ZIP | DeepSeek G374 和百炼 R14 各一例。百炼未参加公开语义评测，仅作实验性支持 |

[评测边界](frontcraft/docs/m5-1.0-release-candidate.md) · [架构](frontcraft/docs/architecture.md) · [贡献指南](CONTRIBUTING.md) · [依赖许可](frontcraft/docs/dependency-and-license-inventory.md) · [变更记录](CHANGELOG.md)
