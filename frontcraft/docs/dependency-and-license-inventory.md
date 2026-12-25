# 依赖与许可证现状清单

社区版原有代码采用 [Apache License 2.0](../../LICENSE)。以下记录锁定元数据，不代表第三方软件均采用相同许可。

## 结论

- 本次源码交付不附带已安装的 npm 包、预构建工作台、演示截图或字体。
- Python 侧没有 `requirements.txt`、`pyproject.toml`、`Pipfile` 或 `uv.lock`。现有 Python 代码使用标准库和仓库内部 `engine`、`evals`、`generator`、`runner` 模块；当前不宣称存在可安装的第三方 Python 依赖清单。
- Workbench 使用 npm 锁定依赖：`frontcraft/apps/workbench/package.json` 与同目录 `package-lock.json`。
- 根 Workbench 直接依赖为 `vue@3.5.47`；开发依赖为 `@vitejs/plugin-vue@6.1.1`、`typescript@5.9.3`、`vite@8.4.4` 和 `vue-tsc@3.4.3`。
- `frontcraft/apps/workbench/package-lock.json` 当前包含 78 个 package 条目。锁文件中记录的许可证元数据分布为：MIT 60、MPL-2.0 12、Apache-2.0 2、BSD-2-Clause 1、ISC 1、BSD-3-Clause 1，另有 1 个条目没有许可证元数据。
- `frontcraft/artifacts/documents-b-split/package-lock.json` 是已跟踪的生成夹具锁文件，不扩大根 Workbench 的直接依赖声明；发布前仍应单独确认生成夹具的再发布许可范围。

## 当前约束

1. 不把 npm 锁文件中的许可证字段当成项目整体许可证。
2. 不在未审查许可证兼容性前新增依赖、升级依赖或复制第三方源码/资源。
3. 分发构建产物或生成工程前，另行核对实际包含的第三方代码与资源，保留所需声明。

## 可复核命令

从仓库根目录执行：

```powershell
git ls-files | Select-String -Pattern '(^|/)(LICENSE|NOTICE|COPYING)(\.|$)|package(-lock)?\.json$|requirements|pyproject|Pipfile|uv.lock'
python -c "import json,collections; p=json.load(open('frontcraft/apps/workbench/package-lock.json',encoding='utf-8'))['packages']; print(len(p)); print(collections.Counter(v.get('license','missing') for v in p.values() if v))"
```

这些命令只读取仓库文件，不访问网络、不安装依赖、不发送模型请求。
