# M4-T02 · 状态语义与外部引用的 API 验收

验证环境：Windows / Python 3.14.6，本机 HTTP 和临时 SQLite。基线为仓库的合成文档契约与映射；测试只修改内存中的夹具，不改样例文件。范围仅为 API，不含工作台 UI 或浏览器验收。

## 2026-12-19 初次实测（改动前）

| 输入变化 | 实测响应与断言 | 结论 |
|---|---|---|
| 保留契约的状态 `description` 和 `enum`，只移除 `mapping.status_labels` | 导入返回 `422 unresolved_mapping`，未决路径为 `#/mapping/status_labels`，提示修正后重新提交。原契约不变，补充人工标签后返回 `201`，返回的映射保留人工填写的标签。 | 通过：说明文字不代替显式映射。 |
| 只删除 OpenAPI `DocumentStatus.description`，保留 `enum` 和完整 `mapping.status_labels` | 删除前后均返回 `201`，契约 `sourceHash` 不同，映射相同。用删除说明后的契约创建任务并选择 B 后，PageSpec 的标签等于人工映射，筛选选项等于声明的 `enum`，状态字段来源是 `#/components/schemas/DocumentStatus`，真实模型调用数为 `0`。 | 通过：没有说明文字仍可依据显式映射继续，不从状态值猜标签。 |
| 契约连 `DocumentStatus.enum` 也未声明，但仍提交原来的完整 `mapping.status_labels` | 导入返回 `422 unresolved_mapping`，未决路径为 `#/mapping/filters/1/field`，消息说明选择筛选器需要声明枚举。 | 未满足路线图 4.1 的无枚举示例：不会从标签映射推断合法状态值；仅补标签不能继续。当时需在契约中明确声明状态值，再配套映射。 |
| 将状态 schema 的本地 `$ref` 换成外部地址 | 返回 `400 invalid_request`，消息包含拒绝原因及 `$ref` 的 JSON Pointer；测试拦截了经过 Python `socket.getaddrinfo` 和 `socket.socket.connect` 的非回环目标，记录到的尝试为 `0`。 | 通过：外部引用未解析或访问。 |

初次实测：定向 HTTP 用例 4 项通过，全量 Python 回归 143 项通过。上述缺枚举场景是当时的已知缺口。

## A 方案：无枚举时显式补充状态选项

`description` 是说明文字；契约的 `enum` 声明合法值；`mapping.status_labels` 只为已有枚举指定显示文案。若列表状态字段、详情状态字段及绑定的状态查询参数都未声明枚举，可在契约不变的情况下，重试 `POST /api/projects/{id}/contracts`，在原请求的 `mapping` 内加入：

```json
{
  "status_options": [
    {"value": 2, "label": "需复核"},
    {"value": 0, "label": "未开始"}
  ]
}
```

以上是整数状态示例。选项值须符合契约声明的 `string` 或 `integer` 类型，列表和详情及所绑定的查询参数类型须一致；不接受重复值、空白标签、空白或保留键 `__proto__` 的字符串值，以及超出 JavaScript 安全整数范围的值。人工选项模式下仅用 `status_options` 生成状态标签，不从 `status_labels` 推断状态值。它们是调用方提供的界面选项，不写入契约、不代表后端验证过这些值，也不影响已有枚举契约使用 `status_labels` 的规则。

| 场景 | A 方案后的 HTTP 证据 |
|---|---|
| 无枚举，只传旧 `status_labels` | 返回 `422 unresolved_mapping`，未决项指向 `#/mapping/status_options`，提示补充后重试。 |
| 无枚举，补合法人工选项 | 字符串选项可直接导入；整数选项补齐后返回 `201`，可创建任务并选择 B。原值保留在映射里，PageSpec 按提交顺序使用查询字符串 `"2"`、`"0"` 作为筛选选项，标签取自人工映射，状态字段来源仍指向 OpenAPI，真实模型调用数为 `0`。 |
| 错误类型、重复值、空标签或试图覆盖枚举 | 均返回 `422`，并给出对应映射 JSON Pointer。已有枚举的正常导入与外部 `$ref` 的拒绝行为继续通过回归；外部引用用例无非回环解析或连接尝试。 |

以上满足已批准的 T02 API 范围。不包含无映射时按原值展示的模式，也不代表工作台 UI、浏览器或干净环境的 T01–T15 已验收。

## 复跑

从仓库根目录执行：

```powershell
Set-Location frontcraft
python -m unittest discover -s tests -p test_http_api.py -k 'contract_' -v
python -m unittest discover -s tests
```

A 方案实测：9 项定向 HTTP 用例通过，默认环境重跑全量 Python 回归 148 项通过。首次额外设置 `PYTHONIOENCODING=utf-8` 时出现子进程 GBK 解码异常；去掉该额外设置后回归无此异常。定向用例见 [test_http_api.py](../tests/test_http_api.py)；对应设计意图见项目路线图，第 4.1 与 8.1 节。
