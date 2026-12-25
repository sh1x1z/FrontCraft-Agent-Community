# M5 · 供应商预设与密钥边界

## 当前范围

1.0 只支持两个供应商预设：

- `deepseek`：固定 DeepSeek Responses 协议和固定官方地址；
- `bailian`：固定阿里云百炼兼容协议，地址由固定地域模板和工作空间 ID 生成。

不支持工作台填写任意 URL，也不支持在工作台输入、保存或回显 API Key。

## 环境变量

### DeepSeek

```powershell
$env:FRONTCRAFT_PROVIDER = "deepseek"
# 服务端进程须已设置 DEEPSEEK_API_KEY
```

未指定 `FRONTCRAFT_PROVIDER` 时默认使用 `deepseek`。模型默认值为 `deepseek-flash`。

### 阿里云百炼

```powershell
$env:FRONTCRAFT_PROVIDER = "bailian"
$env:DASHSCOPE_WORKSPACE_ID = "本机工作空间 ID"
$env:DASHSCOPE_REGION = "cn-beijing"
$env:DASHSCOPE_MODEL = "已在百炼确认支持工具调用的模型"
# 服务端进程须已设置 DASHSCOPE_API_KEY
```

当前只接受代码内置的地域集合和工作空间 ID。`DASHSCOPE_MODEL` 必须由操作者根据百炼当前模型能力填写。应用的真实发送入口已接入该固定预设，但真实调用仍需单独审批；没有审批时只运行离线模式。

## 安全约束

- API Key 只由本机服务端进程从环境变量读取；
- 浏览器、SQLite、日志、导出 ZIP 和 Git 不保存 API Key；
- 构建和浏览器验收不会继承模型密钥；
- 请求目标不能由浏览器、模型输出或用户任意输入动态改变；
- 供应商失败、超时或用量未知时不自动重试。

## Transport 验收边界

DeepSeek 和百炼都经固定的 `provider_transport.send_once` 入口发送。该入口只允许
HTTPS 供应商预设，限制请求和响应各 64 KiB，并在 HTTP 非 200、超时、连接错误、
非法 JSON、缺少唯一工具调用或用量字段时直接阻断。每种失败最多发起一次请求，
不会自动重试；结果未知时必须先核对供应商用量，不能重复点击或把失败当作成功。
发送前还会校验请求模型必须等于预设模型、`max_output_tokens` 必须在 1–256 范围内；
这只是本地请求边界，不是供应商承诺的单次费用上限。

工单模拟使用确定性本地替身，不继承设计工作台 `--live` 授权。独立的 `--ticket-live`
入口才绑定服务端真实 transport；本地审批和预览不发送供应商请求。任何真实提交仍需
单独批准并满足费用与外发边界。真实发送审批绑定创建它的服务实例；重启、换工作空间或换地域后必须重新审批。终端会显示实际目标地址，勿外传包含工作空间标识的终端截图。

## 协议说明

DeepSeek 当前沿用项目已有的 Responses 请求路径。百炼不能直接复用该路径：其兼容接口的 Responses 能力对工具定义存在限制，而本项目的 PageSpec 提案依赖工具调用。因此百炼使用独立的 Chat Completions 请求适配和响应归一化；接入入口不等于已完成真实线上核验。

## 双供应商离线契约评测

在 `frontcraft/` 目录执行：

```powershell
python -X utf8 -m evals.provider_contract_evaluation
```

该评测使用本地响应替身，不读取 API Key、不访问供应商。它核对固定地址和路径、
DeepSeek Responses 与百炼 Chat Completions 的请求字段形状、工具调用归一化，以及
密钥不出现在请求体中。当前基线为 DeepSeek 1/1、百炼 1/1，真实调用 0 次。

工单真实调用闭锁可单独复核：

```powershell
python -X utf8 -m evals.ticket_live_closed_loop_evaluation
```

终端拒绝必须取消本次预览且不占次数；用量未知必须记录未结算并拒绝后续提交；
预算不足时仍可预览，但第二次提交必须被阻止，审批用量不变。当前结果为 3/3，真实调用 0 次。

真实调用前的外发字段审计：

```powershell
python -X utf8 -m evals.ticket_live_outbound_audit
```

该审计在未修改的合成基准上分别检查 DeepSeek、百炼的序列化请求。普通文案不含展示设置，
展示需求包含两项当前展示枚举。另核对固定操作、布局、字段、三项当前文案和工具名；排除待补字段、前轮原文、契约正文、
接口响应、代码和密钥。当前结果为 4/4，真实调用 0 次。G348 起，真实请求只在本轮涉及展示设置时附加 `currentDisplay`。已有展示设置后再改文案的路径由 `python -m evals.ticket_generation_evaluation` 单独覆盖。

## 1.0 验收边界

供应商预设本身不代表真实调用已获准。真实调用仍需：

1. 供应商协议和当前模型能力核对；
2. 离线 transport、工具调用和错误路径测试；
3. 可核验的供应商单次强制费用上限或[组合准入](m5-ticket-generation-checklist.md#组合准入)，以及明确的请求字段、次数和费用审批；
4. 用户在本机终端逐次确认。
