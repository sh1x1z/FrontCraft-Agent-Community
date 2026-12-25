# M4 盲测保留集：准备、冻结与复核

12-6 交付本地工具与公开演示，**没有冻结真实保留集**。固定开发回归和本页的公开假样例不计入保留集或真实模型 A/B/C 指标。工具不运行模型、不执行任务或判定，也不会扫描真实题目供开发使用。

## 评审人填写模板

由用户或独立评审人在**仓库和开发工作区之外**建立专用目录，用评审人控制的本地权限限制访问。题目不要贴到聊天、issue 或仓库，不要使用客户数据、凭证、真实内网资源或既有开发夹具。工具的目录检查用于防误操作，不能代替权限隔离。

```text
<私有批次目录>/
  inputs/     01.md 至 06.md，每题一个文件
  judgments/  01.md 至 06.md，同编号，每题一个文件
  manifest.json             由 freeze 生成，首次冻结前不要创建
```

建议依次覆盖：`01` 契约理解、`02` 筛选与分页、`03` 详情状态、`04` 局部修改、`05` 第二域迁移、`06` 版本交付。主题只是覆盖建议；评审人要另写未用于开发的输入和判定。每份文件用 UTF-8，删去模板里的占位文字。把契约、初始数据、任务必需环境参数或判定夹具嵌入对应 Markdown 的代码块；不要依赖目录外未冻结的内容。工具只校验文件范围、文件格式和字节，不检查题目或判定是否填得完整、可执行、独立或未公开。

**每份 `inputs/NN.md` 复制后填写：**

```markdown
# 任务 NN

## 目标和可见要求
<生成端需要看到的用户需求、业务约束、交付物，不写隐藏断言。>

## 初始条件
<完整契约、合成数据和必要的初始状态；如有步骤，列出生成端可见步骤。>

## 可用范围
<可编辑文件范围、可用工具或预算等；确保各策略使用相同的约束。>
```

**每份 `judgments/NN.md` 复制后填写：**

```markdown
# 任务 NN · 独立判定（仅评审人）

## 必须满足的条件
<逐条写清通过条件、预期输出、反例和不能接受的退化。>

## 检查方法与证据
<对每条条件写检查步骤、独立的测试数据、预期结果与所需证据。>

## 结果口径
<区分通过、失败、阻塞、未执行；明确环境问题与任务失败的界线。>
```

## 冻结、复核和交接

评审人从仓库根目录自行运行。路径用真实的仓库外私有目录替换；不必把路径、正文、清单或指纹发给 Codex：

```powershell
python ./frontcraft/evals/holdout.py freeze 'D:\PrivateEvaluation\batch-01'
# 单独保存 freeze 输出的 64 位十六进制值；复核必须使用当时保存的原值。
python ./frontcraft/evals/holdout.py verify 'D:\PrivateEvaluation\batch-01' --expected-manifest-sha256 '<独立保存的原始指纹>'
```

- **冻结前**：评审人确认 6 组都齐全，题目与判定不重叠泄露，尚未用于调试。停下编辑、同步或生成进程后再运行。`freeze` 创建 `manifest.json`，记录 UTC 时间与 12 个固定路径的原始字节 SHA-256，不复制正文、不覆盖已有清单。成功时仅输出清单的 SHA-256；把它另存于评审人控制的位置，不放进批次目录。
- **使用前**：评审人对原件复核通过后，只将需要的 `inputs/NN.md` 提供给生成端。`judgments/`、清单和原指纹留在评审侧，不给模型、工作台或开发人员读权限；不要把私有批次目录挂载进生成环境。未来真实对照按比较方法统一模型、初始条件与预算，仍需另行授权。
- **复核失败**：`verify` 返回非零，不修复、不改写清单。检查是否用了原指纹、原文件和正确批次。字节变更（含换行）、缺文件和额外文件都会拒绝。不要用手头的清单重算“原指纹”来替代另存值，也不要靠重新冻结掩盖变更；确需替换时新开批次并留下原因和旧批次记录。
- **退役规则**：私下记录批次、题号、是否暴露给生成或开发端、是否用于调试、何时转入开发集。用于定位问题或修复的题目不再计入保留成绩，判定泄漏的题也一样。校验一致只证明文件字节一致，不能证明题目保密、未参与调试或时间戳由可信第三方见证。

## 公开演示（不计入保留集）

从仓库根目录在 PowerShell 7 运行。它只创建一个新的仓库外临时目录、写入虚构文本，演示冻结、复核、修改后拒绝；不需要 Docker、浏览器或模型。演示目录留在系统临时目录，便于人工检查。

```powershell
$demo = Join-Path ([IO.Path]::GetTempPath()) ('frontcraft-public-holdout-' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $demo | Out-Null
New-Item -ItemType Directory -Path (Join-Path $demo 'inputs'), (Join-Path $demo 'judgments') | Out-Null
foreach ($index in 1..6) {
    $name = '{0:D2}.md' -f $index
    Set-Content -Encoding utf8 -Path (Join-Path $demo "inputs/$name") -Value "Public demo input $index (not a holdout task)."
    Set-Content -Encoding utf8 -Path (Join-Path $demo "judgments/$name") -Value "Public demo check $index (not a holdout criterion)."
}
$fingerprint = python ./frontcraft/evals/holdout.py freeze $demo
if ($LASTEXITCODE -ne 0) { throw 'Demo freeze failed.' }
python ./frontcraft/evals/holdout.py verify $demo --expected-manifest-sha256 $fingerprint
if ($LASTEXITCODE -ne 0) { throw 'Demo verification failed.' }
Add-Content -Encoding utf8 -Path (Join-Path $demo 'judgments/01.md') -Value 'Demo change.'
python ./frontcraft/evals/holdout.py verify $demo --expected-manifest-sha256 $fingerprint
if ($LASTEXITCODE -ne 1) { throw 'Demo should reject a changed judgment.' }
```

第一次复核应输出 `Verified: 12 files match the frozen manifest.`；第二次应报 `Holdout: changed: judgments/01.md` 并返回 `1`，这是正常的拒绝结果。报告不会打印题目、判定正文或绝对目录。

## 离线评审演练

[模拟第 01 题](m4-observation-review.md)用固定候选与故障对照复核「构建 → 浏览器观察 → 判定 → 报告」。[模拟第 02 题](m4-exhibit-review.md)验证筛选与分页的多步操作。[模拟第 03 题](m4-specimen-review.md)验证详情加载、临时故障重试和撤回。[模拟第 04 题](m4-note-review.md)对比基线、详情备注正确改动和错误影响列表摘要的对照。[模拟第 05 题](m4-seed-lot-review.md)验证种子批次第二域迁移、库存零值和空态。[模拟第 06 题](m4-revision-zip-review.md)验证选中版本 ZIP 的独立复跑，并识别仍能构建的误导出草稿。六题均不读取私有批次，也不产生真实保留集成绩。
