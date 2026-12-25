const assert = require('node:assert/strict');
const {spawn, execFileSync} = require('node:child_process');
const {once} = require('node:events');
const {mkdirSync, mkdtempSync} = require('node:fs');
const {tmpdir} = require('node:os');
const path = require('node:path');
const {chromium} = require(process.env.PW_LOCAL || 'playwright');

const root = path.resolve(__dirname, '..');
const document = require('../examples/inspections/inspections.openapi.json');
const mapping = require('../examples/inspections/page-mapping.json');
const assistCases = require('../evals/ticket_clarification_assist_cases.json');
const db = path.join(mkdtempSync(path.join(tmpdir(), 'frontcraft-external-')), 'runtime.sqlite3');
const dist = process.env.FRONTCRAFT_WORKBENCH_DIST || path.join(root, 'apps/workbench/dist');
const modelDelivery = process.argv.includes('--ticket-model-delivery');
const handoffZip = process.argv.includes('--ticket-generation-delivery');
const handoffBuild = handoffZip || process.argv.includes('--ticket-generation-build');
const generationTest = handoffBuild || process.argv.includes('--ticket-generation');
const unknownUsage = process.argv.includes('--unknown-usage');
const settledInvalid = process.argv.includes('--settled-invalid');
const ordinalMismatch = process.argv.includes('--ordinal-mismatch');
const partialReady = process.argv.includes('--partial-ready');
const refused = process.argv.includes('--refused');
const approvalTest = generationTest || process.argv.includes('--ticket-approval');
const approvalProvider = process.argv.includes('--bailian') ? 'bailian' : 'deepseek';
const approvalModel = approvalProvider === 'bailian' ? 'qwen-plus' : 'deepseek-flash';
const trialDelivery = process.argv.includes('--ticket-trial-delivery');
const displayDelivery = process.argv.includes('--ticket-display-delivery');
const displayPreview = displayDelivery || process.argv.includes('--ticket-display');
const fullDelivery = displayDelivery || trialDelivery || modelDelivery || process.argv.includes('--page-spec-delivery');
const serveBuiltWorkbench = `
import sys
from pathlib import Path
from apps.api.server import create_server
${trialDelivery ? `
from engine import task_runtime
from evals.ticket_trial_import import replay_fixture
task_runtime.ticket_model_response = replay_fixture
` : ''}
options = {}
${approvalTest ? `
def forbidden(*args):
    raise AssertionError("approval must not prompt or send")
options.update(ticket_live_provider="${approvalProvider}", ticket_live_model="${approvalModel}",
               ticket_live_send=forbidden, ticket_live_confirm=forbidden)
${generationTest ? `
from evals.ticket_generation_fixture import TicketGenerationFixture
fixture = TicketGenerationFixture("${approvalProvider}")
options.update(ticket_live_send=${unknownUsage ? 'lambda payload: {"status":"completed"}' : 'fixture.send'},
               ticket_live_confirm=lambda *args: ${refused ? 'False' : 'True'})
${settledInvalid ? `
def two_calls(payload):
    reply = fixture.send(payload)
    reply["output"] *= 2
    return reply
options.update(ticket_live_send=two_calls)
` : ''}
${partialReady ? `
import json
def partial_reply(payload):
    reply = fixture.send(payload)
    args = dict(decision="generate", question=None, page=dict(title="巡查", description=None, reasonLabel=None))
    reply["output"][0]["arguments"] = json.dumps(args)
    return reply
options.update(ticket_live_send=partial_reply)
` : ''}
${ordinalMismatch ? `
from engine.ticket_live_policy import TicketBudget
options.update(ticket_budget=TicketBudget("round", 2, 18432),
               ticket_live_send=forbidden, ticket_live_confirm=forbidden)
` : ''}
` : ''}
` : ''}
if len(sys.argv) > 3:
    options = dict(build_cache=Path(sys.argv[3]), browser_cache=Path(sys.argv[3]),
                   browser_evidence=Path(sys.argv[1]).parent / "evidence", playwright_path=Path(sys.argv[4]))
with create_server(sys.argv[1], web_root=Path(sys.argv[2]), **options) as server:
    print(f'http://127.0.0.1:{server.server_port}', flush=True)
    server.serve_forever()
`;
const python = process.env.PYTHON_EXE || 'python';
if (fullDelivery && (!process.env.FC_CACHE || !process.env.PW_LOCAL)) throw new Error('Set FC_CACHE and PW_LOCAL');
const runnerPaths = fullDelivery ? [process.env.FC_CACHE, process.env.PW_LOCAL] : [];
function localServer(script, ...args) {
  const env = {...process.env};
  delete env.DEEPSEEK_API_KEY;
  delete env.DASHSCOPE_API_KEY;
  const child = spawn(python, ['-c', script, db, dist, ...args], {
    cwd:root, env, windowsHide:true, stdio:['ignore', 'pipe', 'pipe'],
  });
  child.stderr.pipe(process.stderr);
  return child;
}

let api = localServer(serveBuiltWorkbench, ...runnerPaths);

async function stopServer() {
  if (api.exitCode === null && api.signalCode === null && api.pid) {
    const exited = once(api, 'exit');
    api.kill();
    await exited;
  }
}

function startUrl() {
  return new Promise((resolve, reject) => {
    let output = '';
    const timeout = setTimeout(() => reject(new Error('local workbench startup timed out')), 10000);
    api.once('error', error => { clearTimeout(timeout); reject(error); });
    api.once('exit', code => { clearTimeout(timeout); reject(new Error(`workbench exited: ${code}`)); });
    api.stdout.on('data', chunk => {
      output += chunk;
      const url = output.match(/http:\/\/127\.0\.0\.1:\d+/)?.[0];
      if (url) { clearTimeout(timeout); resolve(url); }
    });
  });
}

function file(name, value) {
  return {name, mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(value))};
}

async function verifyDelivery(page, external, origin, saved) {
  const button = external.getByRole('button', {name:'下载确认版本 ZIP'});
  assert(await button.isDisabled());
  const check = page.waitForResponse(`${origin}/api/page-specs/${saved.id}/check`, {timeout:420000});
  await external.getByRole('button', {name:'验收当前确认版本'}).click();
  const report = await (await check).json();
  assert.equal(report.result, 'passed', JSON.stringify(report));
  assert.equal(report.versionId, saved.id);
  assert.equal(report.sourceHash, saved.sourceHash);
  assert.equal(report.build.projectHash, report.browser.projectHash);
  const [download] = await Promise.all([page.waitForEvent('download'), button.click()]);
  assert.equal(download.suggestedFilename(), `frontcraft-tickets-${saved.id}-b-split.zip`);
  const archive = path.join(path.dirname(db), download.suggestedFilename());
  await download.saveAs(archive);
  const verifyZip = `
import hashlib, json, sys, zipfile
from pathlib import Path
from generator.migration_drill import ticket_project_files, ticket_project_hash
saved = json.loads(sys.stdin.buffer.read())
with zipfile.ZipFile(sys.argv[1]) as archive:
    files = {name: archive.read(name).decode("utf-8") for name in archive.namelist()}
    assert len(files) == len(archive.namelist())
assert files == ticket_project_files(saved["spec"])
assert ticket_project_hash(files) == sys.argv[2]
assert saved["requirement"] not in "".join(files.values())
assert all(key not in "".join(files.values()) for key in ("approvalId", "DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY"))
for field in ("title", "description", "reasonLabel"):
    assert saved["spec"]["page"][field] in files["src/App.vue"]
print(hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest())
`;
  const sha = execFileSync(python, ['-c', verifyZip, archive, report.build.projectHash],
    {cwd:root, windowsHide:true, input:JSON.stringify(saved), encoding:'utf8'}).trim();
  console.log('PASS confirmed ZIP', JSON.stringify({version:saved.id, source:saved.sourceHash,
    project:report.build.projectHash, sha, archive}));
}

async function verifyTrial(page, external, origin, known, review, preview) {
  const endpoint = origin + '/api/runs/' + known.id + '/ticket-model';
  const versions = origin + '/api/projects/' + known.projectId + '/page-specs';
  const requestReview = review.getByRole('region', {name:'模拟请求审阅'});
  let saved = null;
  for (const [round, requirement, original, replacement] of [
    [1, '标题改为「冬季值守」', '工单管理', '冬季值守'],
    [2, '处理记录标签改为「值守笔记」', '处理记录', '值守笔记'],
  ]) {
    await review.getByLabel('文案需求').fill(requirement);
    await review.getByRole('button', {name:'预览模拟请求'}).click();
    await requestReview.getByRole('heading', {name:/未执行/}).waitFor();
    await requestReview.getByText('查看完整请求 JSON').click();
    const payload = JSON.parse(await requestReview.locator('pre').textContent());
    const input = JSON.parse(payload.input);
    assert.equal(input.instruction, requirement);
    assert.equal(input.currentCopy.title, saved ? '冬季值守' : '工单管理');
    const submission = page.waitForResponse(endpoint + '/submit');
    await requestReview.getByRole('button', {name:'确认执行模拟'}).click();
    const proposal = await (await submission).json();
    assert.deepEqual(proposal.changes, [round === 1
      ? {field:'title', label:'标题', before:original, after:replacement}
      : {field:'reasonLabel', label:'处理记录标签', before:original, after:replacement}]);
    assert.equal(proposal.review.baseRevisionId, saved?.id ?? known.activeRevision.id);
    await review.getByText(/输入 32、输出 15 token/).waitFor();
    const table = review.getByRole('table', {name:'待审阅 · 尚未保存'});
    await table.getByRole('cell', {name:replacement, exact:true}).waitFor();
    assert.equal(await table.getByRole('cell', {name:original, exact:true}).count(), 1);
    assert.equal(await table.locator('tbody tr').count(), 1);
    assert.deepEqual(await (await page.request.get(versions)).json(), saved ? [saved] : []);
    const confirmation = page.waitForResponse(endpoint + '/confirm');
    await review.getByRole('button', {name:'确认并保存版本'}).click();
    const response = await confirmation;
    assert.equal(response.status(), 200);
    assert.deepEqual(response.request().postDataJSON(), {requestId:proposal.requestId, review:proposal.review});
    const version = await response.json();
    assert.deepEqual(version.spec, proposal.spec);
    assert.equal(version.parentId, saved?.id ?? null);
    assert.equal(version.spec.page.title, '冬季值守');
    assert.equal(version.spec.page.reasonLabel, round === 1 ? '处理记录' : '值守笔记');
    await preview.getByText('已确认版本 · V' + round).waitFor();
    await preview.getByRole('heading', {name:'冬季值守'}).waitFor();
    saved = version;
  }
  await preview.getByRole('button', {name:/TCK-104/}).click();
  await preview.getByText('值守笔记', {exact:true}).waitFor();
  await preview.getByRole('button', {name:'关闭详情'}).click();
  assert.equal((await (await page.request.get(versions)).json()).length, 2);
  await verifyDelivery(page, external, origin, saved);
}

async function verifyLocalTrial(page, review, origin, run, scenario) {
  const endpoint = origin + '/api/runs/' + run.id + '/page-spec-proposal';
  const versions = origin + '/api/projects/' + run.projectId + '/page-specs';
  const expected = structuredClone(run.activeRevision.spec);
  const instruction = review.getByLabel('文案需求');
  const confirm = review.getByRole('button', {name:'确认并保存版本'});
  const saved = [];
  for (const step of scenario.turns) {
    await instruction.fill(step.requirement);
    const response = page.waitForResponse(endpoint);
    await review.getByRole('button', {name:'生成提案'}).click();
    const received = await response;
    const proposal = await received.json();
    assert.equal(proposal.status, step.status, scenario.id + ': ' + step.requirement);
    assert.equal(await instruction.inputValue(), step.requirement);
    assert.deepEqual(await (await page.request.get(versions)).json(), saved);
    const body = received.request().postDataJSON();
    const baseId = saved.at(-1)?.id;
    const requirement = step.requirement === '标签那一项用「后续行动」' ? '处理记录标签改为「后续行动」' : step.requirement;
    assert.deepEqual(body, {requirement, ...(baseId ? {baseId} : {})});
    if (step.status !== 'ready') {
      assert.equal(proposal.spec, null);
      if (step.status === 'clarification_required') assert(proposal.question?.trim());
      else assert.equal(proposal.question, null);
      assert(await confirm.isHidden());
      continue;
    }
    Object.assign(expected.page, step.patch);
    assert.deepEqual(proposal.spec, expected);
    for (const value of Object.values(step.patch)) {
      await review.getByRole('cell', {name:value, exact:true}).waitFor();
    }
    const confirmation = page.waitForResponse(endpoint + '/confirm');
    await confirm.click();
    const confirmed = await confirmation;
    assert.equal(confirmed.status(), 200);
    assert.deepEqual(confirmed.request().postDataJSON(), {...body, spec:expected, review:proposal.review});
    const version = await confirmed.json();
    assert.deepEqual(version.spec, expected);
    saved.push(version);
    await confirm.waitFor({state:'hidden'});
  }
  assert.deepEqual(await (await page.request.get(versions)).json(), saved);
}

async function verifyTicketStatus(page, origin, posts) {
  const statusUrl = origin + '/api/model/status';
  const defaults = await (await page.request.get(statusUrl)).json();
  const configured = {...defaults.ticketLive, available:true, provider:'deepseek', model:'deepseek-flash'};
  const review = page.getByRole('region', {name:'离线文案提案'});
  const summary = review.locator('summary').filter({hasText:'查看调用条件'});
  for (const [status, expected] of [
    [defaults.ticketLive, '真实模型模式尚未启用'],
    [configured, 'DeepSeek / deepseek-flash'],
    [{...configured, provider:'bailian', model:'qwen-plus'}, '阿里云百炼 / qwen-plus'],
    [{...configured, hasUnsettledRequest:true}, '有未结算用量'],
    [{...configured, model:null}, '真实模型模式尚未启用'],
    [undefined, '真实模型模式尚未启用'],
  ]) {
    await page.route(statusUrl, route => route.fulfill({json:{...defaults, ticketLive:status}}), {times:1});
    await page.goto(origin);
    await page.getByRole('button', {name:'工单管理示例'}).click();
    await page.getByRole('button', {name:'确认并生成 B 预览'}).click();
    await review.getByText(expected, {exact:false}).waitFor();
    if (expected.includes(' / ')) {
      await summary.click();
      await review.getByText(/未配置终端确认/).waitFor();
      await review.getByText(/每次发送前.*终端确认/).waitFor();
      await review.getByText(/最多 2 次.*¥0\.050000/).waitFor();
      assert.equal(await review.locator('details button, details input').count(), 0);
    } else {
      assert.equal(await summary.count(), 0);
      if (!status?.hasUnsettledRequest) await review.getByText(/初次使用：.*请勿在需求中输入密钥/).waitFor();
    }
    assert.equal(await review.getByRole('checkbox', {name:/模型模拟/}).isChecked(), false);
    assert.equal(await review.getByRole('button', {name:'生成提案'}).count(), 1);
    assert.equal(await page.getByText('工单模型审批', {exact:true}).count(), 0);
  }
  assert(!posts.some(url => /ticket-model|model\/approvals/.test(url)));
}

async function verifyTicketApproval(page, origin, posts) {
  const statusUrl = origin + '/api/model/status';
  const approvalUrl = origin + '/api/runs/*/ticket-model/live/approvals';
  const settings = await (await page.request.get(statusUrl)).json();
  const modelPosts = () => posts.filter(url => /ticket-model|model\/approvals/.test(url));
  const panel = page.getByRole('region', {name:'工单模型审批'});
  const create = panel.getByRole('button', {name:'确认创建本地审批'});
  const scope = ['requirement', 'current_copy', 'current_display', 'tool_definitions'];
  async function open() {
    await page.goto(origin);
    await page.getByRole('button', {name:'工单管理示例'}).click();
    const decision = page.waitForResponse(response => response.url().endsWith('/decisions'));
    await page.getByRole('button', {name:'确认并生成 B 预览'}).click();
    const run = await (await decision).json();
    await panel.getByText('工单模型审批', {exact:true}).click();
    await panel.getByText('真实模型模式 · 服务端已配置，未验证连通性').waitFor();
    await create.waitFor();
    return run.id;
  }
  const runId = await open();
  const simulation = page.getByRole('checkbox', {name:/模型模拟/});
  await simulation.check();
  await panel.getByText(/关闭模型模拟/).waitFor();
  assert.equal(await create.count(), 0);
  await simulation.uncheck();
  await page.getByLabel('文案需求').fill('不属于审批请求的草稿');
  await panel.getByText(new RegExp(approvalModel)).waitFor();
  await panel.getByText(/本轮需求.*当前三项文案.*展示设置.*工具定义/).waitFor();
  const count = panel.getByLabel('调用次数上限');
  assert.equal(await count.inputValue(), '1');
  await panel.getByText(/本地预算.*¥0\.018432/).waitFor();
  const calls = approvalProvider === 'bailian' ? 2 : 1;
  if (calls === 2) {
    await count.selectOption('2');
    await panel.getByText(/本地预算.*¥0\.036864/).waitFor();
  }
  assert.deepEqual(modelPosts(), []);
  const storage = () => page.evaluate(() => JSON.stringify([localStorage, sessionStorage]));
  const before = await storage();
  const response = page.waitForResponse(approvalUrl);
  await create.evaluate(button => { button.click(); button.click(); });
  const created = await response;
  assert.equal(created.status(), 201);
  assert.deepEqual(created.request().postDataJSON(), {provider:approvalProvider, model:approvalModel, scope,
    maxCalls:calls, budgetMicroCny:18432 * calls});
  const receipt = await created.json();
  assert.equal(receipt.runId, runId);
  assert.equal(receipt.calls, 0);
  await panel.getByRole('status').filter({hasText:'审批已创建'}).waitFor();
  assert.equal(await create.count(), 0);
  assert.equal(await storage(), before);
  assert.deepEqual(modelPosts(), [`/api/runs/${runId}/ticket-model/live/approvals`]);

  await panel.getByRole('status').filter({hasText:/审批状态.*已用 0/}).waitFor();
  const details = panel.getByRole('region', {name:'审批详情'});
  const expectedBudget = (0.018432 * calls).toFixed(6);
  await details.getByText(`审批预算 ¥${expectedBudget}`).waitFor();
  await details.getByText(`剩余本地预算 ¥${expectedBudget}`).waitFor();
  await details.getByText('固定外发范围').waitFor();
  for (const label of ['本轮需求', '当前文案', '当前展示设置', '工具定义']) {
    await details.getByText(label, {exact:true}).waitFor();
  }
  await panel.getByRole('button', {name:'刷新审批状态'}).click();
  await panel.getByRole('status').filter({hasText:/审批状态.*active/}).waitFor();
  const requirement = panel.getByLabel('真实调用预览需求');
  const progress = panel.getByRole('status', {name:'生成进度'});
  await progress.filter({hasText:'2/5'}).waitFor();
  const clarification = process.argv.includes('--clarification');
  const firstInstruction = partialReady ? '把标题改成「巡查」；顺便加一个负责人筛选器'
    : clarification ? '改一下标题' : '把标题改为「晨班工单」';
  const examples = panel.getByRole('group', {name:'需求示例'});
  const beforeExample = modelPosts();
  for (const [label, draft] of [['修改标题','把标题改为「晨班工单」'], ['调整密度','列表改为紧凑'], ['修改处理记录','处理记录标签改为「跟进反馈」']]) {
    await examples.getByRole('button', {name:label, exact:true}).click();
    assert.equal(await requirement.inputValue(), draft);
    assert(await examples.getByRole('button', {name:'修改标题'}).isDisabled());
    await requirement.fill('');
  }
  assert.deepEqual(modelPosts(), beforeExample);
  assert.equal(await storage(), before);
  await requirement.fill(firstInstruction);
  const previewResponse = page.waitForResponse(approvalUrl.replace('/approvals', '/preview'));
  await panel.getByRole('button', {name:'生成未执行预览'}).click();
  const preview = await previewResponse;
  assert.equal(preview.status(), 201);
  assert.deepEqual(preview.request().postDataJSON(), {
    approvalId: receipt.id, requirement:firstInstruction,
  });
  const previewReceipt = await preview.json();
  assert.equal(previewReceipt.mode, 'ticket-live');
  assert.equal(previewReceipt.approvalId, receipt.id);
  const previewStatusUrl = origin + `/api/runs/${runId}/ticket-model/live/approvals/${receipt.id}/previews/${previewReceipt.id}`;
  assert.equal((await (await page.request.get(previewStatusUrl)).json()).status, 'preview');
  await panel.getByRole('region', {name:'真实调用预览'}).getByRole('heading', {name:'真实调用预览 · 未执行'}).waitFor();
  await progress.filter({hasText:'3/5'}).waitFor();
  await panel.getByText('查看完整请求（协议转换前）').click();
  assert.deepEqual(JSON.parse(await panel.locator('pre').innerText()), previewReceipt.payload);
  if (generationTest) {
    const submit = panel.getByRole('button', {name:'提交并等待终端确认'});
    assert(await submit.isDisabled());
    await panel.getByLabel('已核对请求和费用限制').check();
    const submitted = page.waitForResponse(approvalUrl.replace('/approvals', '/submit'));
    await submit.evaluate(button => { button.click(); button.click(); });
    const response = await submitted;
    if (unknownUsage || refused || settledInvalid || ordinalMismatch) {
      const [status, text] = settledInvalid ? [400, '本地用量已结算，工具调用格式不符合要求']
        : ordinalMismatch ? [422, '本次未发送：账本序号与启动参数不符']
        : unknownUsage ? [502, '用量未知'] : [409, '终端未批准'];
      assert.equal(response.status(), status);
      await panel.getByRole('alert').filter({hasText:text}).waitFor();
      assert.equal(await panel.getByRole('button', {name:'确认并保存真实版本'}).count(), 0);
      await progress.filter({hasText:'已停止'}).waitFor();
      assert.equal(await submit.count(), 0);
      assert(await panel.getByRole('button', {name:'生成未执行预览'}).isDisabled());
      assert.equal(modelPosts().filter(url => url.endsWith('/submit')).length, 1);
      assert.equal((await (await page.request.get(statusUrl)).json()).ticketLive.hasUnsettledRequest, unknownUsage);
      await panel.getByText(/不会自动重试/).waitFor();
      return;
    }
    assert.equal(response.status(), 200);
    assert.deepEqual(response.request().postDataJSON(), {approvalId:receipt.id, requestId:previewReceipt.id});
    assert.equal(modelPosts().filter(url => url.endsWith('/submit')).length, 1);
    await panel.getByText(/已收到模型结果/).waitFor();
    await panel.getByText(/输入 31、输出 7 token/).waitFor();
    if (partialReady) {
      const result = await response.json();
      assert.equal(result.status, 'rejected');
      assert.equal(result.scopeBlocked, true);
      assert.equal(result.spec, null);
      assert.equal(result.review, null);
      assert.deepEqual(result.changes, []);
      await panel.getByText('需求超出固定工单范围，未生成版本。').waitFor();
      assert.equal(await panel.getByRole('button', {name:'确认并保存真实版本'}).count(), 0);
      assert.equal(await panel.getByRole('button', {name:'预览真实提案'}).count(), 0);
      return;
    }
    if (clarification) {
      await panel.getByText(/需要补充/).waitFor();
      assert.equal(await panel.getByRole('button', {name:'确认并保存真实版本'}).count(), 0);
      await panel.getByRole('button', {name:'重新填写完整需求'}).click();
      assert.equal(await requirement.inputValue(), '');
      assert.equal(modelPosts().length, 3);
      const instruction = '把标题改为「夜班排查」';
      await requirement.fill(instruction);
      const next = page.waitForResponse(approvalUrl.replace('/approvals', '/preview'));
      await panel.getByRole('button', {name:'生成未执行预览'}).click();
      const preview = await next;
      assert.deepEqual(preview.request().postDataJSON(), {approvalId:receipt.id, requirement:instruction});
      const payload = (await preview.json()).payload;
      assert.equal(JSON.parse(payload.input).instruction, instruction);
      assert(!JSON.stringify(payload).includes(firstInstruction));
      assert(await submit.isDisabled());
      assert.equal(modelPosts().filter(url => url.endsWith('/submit')).length, 1);
      return;
    }
    await panel.getByText('真实提案 · 尚未保存').waitFor();
    await progress.filter({hasText:'4/5'}).waitFor();
    const changes = panel.getByRole('table', {name:'真实提案差异'});
    await changes.getByRole('row', {name:/标题.*工单管理.*晨班工单/}).waitFor();
    await panel.getByText(/变更风险/).waitFor();
    assert(!modelPosts().some(url => url.endsWith('/confirm')));
    assert(await simulation.isDisabled());
    await panel.getByRole('button', {name:'预览真实提案'}).click();
    await page.getByRole('heading', {name:'晨班工单', exact:true}).waitFor();
    await page.getByText('提案预览 · 尚未保存，不用于交付').waitFor();
    await page.getByRole('button', {name:'查看原版'}).click();
    await page.getByRole('heading', {name:'工单管理', exact:true}).waitFor();
    assert.equal(await page.getByRole('button', {name:'确认并保存版本', exact:true}).count(), 0);
    const liveReceipt = await response.json();
    if (calls === 2) {
      const endpoint = origin + '/api/runs/' + runId + '/ticket-model/live';
      const another = await page.request.post(endpoint + '/preview',
        {data:{approvalId:receipt.id, requirement:'把标题改为「无关预览」'}});
      assert.equal(another.status(), 201);
      const cancellation = await page.request.post(endpoint + '/dismiss',
        {data:{approvalId:receipt.id, requestId:(await another.json()).id}});
      assert.equal(cancellation.status(), 200);
    }
    const countBeforeRestore = modelPosts().length;
    await page.reload();
    await page.getByRole('button', {name:'导入外部契约'}).click();
    await page.getByRole('button', {name:'恢复交付', exact:true}).click();
    await panel.getByText('工单模型审批', {exact:true}).click();
    await panel.getByRole('button', {name:'恢复最近真实结果'}).click();
    await panel.getByText('真实提案 · 尚未保存').waitFor();
    assert.equal(modelPosts().length, countBeforeRestore);
    assert.equal(await create.count(), 0);
    const save = panel.getByRole('button', {name:'确认并保存真实版本'});
    const confirmation = page.waitForResponse(approvalUrl.replace('/approvals', '/confirm'));
    await save.evaluate(button => { button.click(); button.click(); });
    const confirmed = await confirmation;
    assert.equal(confirmed.status(), 200);
    assert.deepEqual(confirmed.request().postDataJSON(),
      {approvalId:receipt.id, requestId:previewReceipt.id, review:liveReceipt.review});
    const saved = await confirmed.json();
    await progress.filter({hasText:'5/5'}).waitFor();
    assert.equal(saved.runId, runId);
    assert.equal(saved.spec.page.title, '晨班工单');
    await panel.getByText(/真实版本已保存/).waitFor();
    const handoffPanel = page.getByRole('complementary', {name:'隔离交付交接'});
    await handoffPanel.getByText('交接目标 V1 · 晨班工单 · 内容摘要前 12 位 ' + saved.sourceHash.slice(0, 12)).waitFor();
    await page.getByText('当前确认版本：' + saved.id).waitFor();
    assert(await page.getByRole('button', {name:'验收当前确认版本'}).isDisabled());
    await page.getByRole('heading', {name:'晨班工单', exact:true}).waitFor();
    assert.equal(modelPosts().filter(url => url.endsWith('/confirm')).length, 1);
    assert.equal(modelPosts().filter(url => url.endsWith('/submit')).length, 1);
    assert.equal(await panel.getByText(/审批已创建 · 未发送/).count(), 0);
    assert.equal(await storage(), before);
    if (handoffBuild) {
      await page.getByRole('button', {name:'准备隔离交付'}).click();
      const reference = await page.evaluate(() => JSON.parse(localStorage.getItem('frontcraft-ticket-handoff')));
      assert.deepEqual(reference, {runId, versionId:saved.id, sourceHash:saved.sourceHash});
      await page.evaluate(() => localStorage.setItem('frontcraft-recent-ticket-run', 'other-tab'));
      await verifyGenerationBuild(page, origin, saved);
    }
    if (process.argv.includes('--second-round')) {
      if (calls === 1) {
        await panel.getByRole('button', {name:'重新申请审批'}).click();
        assert.equal(modelPosts().filter(url => url.endsWith('/approvals')).length, 1);
        await create.click();
      }
      await requirement.fill('列表改为紧凑');
      const nextPreview = page.waitForResponse(approvalUrl.replace('/approvals', '/preview'));
      await panel.getByRole('button', {name:'生成未执行预览'}).click();
      const record = await (await nextPreview).json();
      assert.equal(record.baseId, saved.id);
      const input = JSON.parse(record.payload.input);
      assert.equal(input.currentCopy.title, '晨班工单');
      assert.equal(input.currentDisplay.listDensity, 'standard');
      assert.equal(input.instruction, '列表改为紧凑');
      assert(!record.payload.input.includes('把标题改为'));
      assert(await submit.isDisabled());
      await panel.getByLabel('已核对请求和费用限制').check();
      await submit.click();
      await changes.getByRole('row', {name:/列表密度.*标准.*紧凑/}).waitFor();
      const nextSave = page.waitForResponse(approvalUrl.replace('/approvals', '/confirm'));
      await save.click();
      const second = await (await nextSave).json();
      assert.equal(second.parentId, saved.id);
      assert.equal(second.spec.page.title, '晨班工单');
      assert.equal(second.spec.presentation.listDensity, 'compact');
      await page.getByText('当前确认版本：' + second.id).waitFor();
      await page.getByText('历史版本（2）').click();
      const history = page.getByLabel('选择历史版本');
      assert.equal(await history.locator('option').filter({hasText:'真实提案'}).count(), 2);
      await history.selectOption(saved.id);
      await page.getByText(/1 项不同/).waitFor();
      const restoring = page.waitForResponse(origin + '/api/page-specs/' + saved.id + '/restore');
      await page.getByRole('button', {name:'恢复为新版本'}).click();
      const restored = await (await restoring).json();
      assert.equal(restored.parentId, saved.id);
      assert.notEqual(restored.id, saved.id);
      assert.deepEqual(restored.spec, saved.spec);
      assert.equal(restored.fromLiveProposal, undefined);
      assert(await page.getByRole('button', {name:'下载确认版本 ZIP'}).isDisabled());
      assert.equal(await history.locator('option').count(), 4);
      await page.getByText('当前确认版本：' + restored.id).waitFor();
      assert.equal(modelPosts().filter(url => url.endsWith('/submit')).length, 2);
    }
    return;
  }
  const dismissResponse = page.waitForResponse(approvalUrl.replace('/approvals', '/dismiss'));
  await panel.getByRole('button', {name:'取消未执行预览'}).click();
  const dismissed = await dismissResponse;
  assert.equal(dismissed.status(), 200);
  assert.deepEqual(dismissed.request().postDataJSON(), {
    approvalId: receipt.id, requestId: previewReceipt.id,
  });
  await panel.getByText('预览已取消，未发送模型请求').waitFor();
  assert.equal(await panel.getByRole('region', {name:'真实调用预览'}).count(), 0);
  assert.equal((await (await page.request.get(previewStatusUrl)).json()).status, 'dismissed');
  assert.deepEqual(modelPosts(), [
    `/api/runs/${runId}/ticket-model/live/approvals`,
    `/api/runs/${runId}/ticket-model/live/preview`,
    `/api/runs/${runId}/ticket-model/live/dismiss`,
  ]);

  await requirement.fill('把标题改为「基准不匹配」');
  await page.route(approvalUrl.replace('/approvals', '/preview'), async route => {
    const response = await route.fetch();
    const mismatched = await response.json();
    mismatched.baseId = 'stale-base';
    await route.fulfill({response, json:mismatched});
  }, {times:1});
  const beforeMismatch = modelPosts().length;
  await panel.getByRole('button', {name:'生成未执行预览'}).click();
  await panel.getByRole('alert').filter({hasText:'预览回执与当前审批不符'}).waitFor();
  assert.equal(await panel.getByRole('region', {name:'真实调用预览'}).count(), 0);
  assert.equal(modelPosts().length, beforeMismatch + 1);

  await requirement.fill('把标题改为「过期预览」');
  await page.route(approvalUrl.replace('/approvals', '/preview'), async route => {
    const response = await route.fetch();
    const expired = await response.json();
    expired.expiresAt = Math.floor(Date.now() / 1000) - 1;
    await route.fulfill({response, json:expired});
  }, {times:1});
  await panel.getByRole('button', {name:'生成未执行预览'}).click();
  await panel.getByRole('heading', {name:'真实调用预览 · 已过期'}).waitFor();
  await panel.getByText('预览已过期，未发送模型请求').waitFor();
  assert.equal(await panel.getByRole('button', {name:'取消未执行预览'}).count(), 0);
  const beforeExpiredDismiss = modelPosts().length;
  await panel.getByRole('button', {name:'移除已过期预览'}).click();
  await panel.getByText('已清除过期预览，未发送模型请求').waitFor();
  assert.equal(modelPosts().length, beforeExpiredDismiss);

  await page.route(origin + `/api/runs/${runId}/ticket-model/live/approvals/${receipt.id}`,
    route => route.fulfill({json:{...receipt, calls:1, spentMicroCny:1, status:'exhausted'}}), {times:1});
  await panel.getByRole('button', {name:'刷新审批状态'}).click();
  await panel.getByText('审批已耗尽，不能创建新的真实调用预览').waitFor();
  assert(await panel.getByRole('button', {name:'生成未执行预览'}).isDisabled());

  for (const [change, message] of [
    [{hasUnsettledRequest:true}, '未结算'],
    [{scope:[...scope, 'raw_contract']}, '配置已变化'],
    [{terminalConfirmationConfigured:false}, '配置已变化'],
    [{model:'other'}, '配置已变化'],
  ]) {
    await open();
    await page.route(statusUrl, route => route.fulfill({json:{...settings,
      ticketLive:{...settings.ticketLive, ...change}}}), {times:1});
    const beforeBlocked = modelPosts().length;
    await create.click();
    await panel.getByRole('alert').filter({hasText:message}).waitFor();
    assert.equal(modelPosts().length, beforeBlocked);
  }

  await open();
  await page.route(approvalUrl, route => route.fulfill({status:201, json:receipt}), {times:1});
  const beforeReceiptMismatch = modelPosts().length;
  await create.click();
  await panel.getByRole('alert').filter({hasText:'回执'}).waitFor();
  assert.equal(await panel.getByText(/审批已创建/).count(), 0);
  assert.equal(modelPosts().length, beforeReceiptMismatch + 1);

  await open();
  await page.route(approvalUrl, route => route.abort(), {times:1});
  const beforeUnknown = modelPosts().length;
  await create.click();
  await panel.getByRole('alert').filter({hasText:'创建结果未知'}).waitFor();
  assert.equal(await create.count(), 0);
  assert.equal(modelPosts().length, beforeUnknown + 1);
}

async function verifyDesigner(page, posts, capture) {
  await page.getByRole('button', {name:'工单管理示例'}).click();
  const generate = page.getByRole('button', {name:'确认并生成 B 预览'});
  await generate.waitFor();
  assert(posts.some(url => url.endsWith('/contracts')));
  assert(!posts.some(url => url.endsWith('/runs')));
  await generate.click();
  const preview = page.getByRole('region', {name:'外部 B 预览'});
  await preview.getByRole('heading', {name:'工单管理'}).waitFor();
  await preview.locator('.record').first().waitFor();
  assert(!posts.some(url => /page-spec|ticket-model/.test(url)));
  const panel = page.getByRole('form', {name:'页面属性'});
  const review = page.getByRole('region', {name:'离线文案提案'});
  const title = panel.getByLabel('标题', {exact:true});
  const fitsViewport = async () => assert(await page.evaluate(() =>
    window.document.documentElement.scrollWidth <= window.innerWidth));
  assert((await panel.boundingBox()).x > (await preview.boundingBox()).x);
  await title.fill('晨班工单');
  await panel.getByLabel('列表密度').selectOption('compact');
  await panel.getByLabel('处理记录强调').selectOption('prominent');
  const fromPanel = page.waitForResponse(res => res.url().endsWith('/page-spec-proposal'));
  await panel.getByRole('button', {name:'按属性生成提案'}).click();
  const panelSpec = (await (await fromPanel).json()).spec;
  await review.getByRole('table').waitFor();
  const typed = '标题改为「晨班工单」；列表改为紧凑；处理记录改为突出';
  assert.equal(await review.getByLabel('文案需求').inputValue(), typed);
  const changes = await review.locator('tbody tr').allTextContents();
  assert.equal(changes.length, 3);
  const response = page.waitForResponse(res => res.url().endsWith('/page-spec-proposal'));
  await review.getByLabel('文案需求').fill('把标题改为「晨班工单」，列表紧凑一些，突出处理记录');
  await review.getByRole('button', {name:'生成提案',exact:true}).click();
  assert.deepEqual((await (await response).json()).spec, panelSpec);
  await review.getByRole('table').waitFor();
  assert.deepEqual(await review.locator('tbody tr').allTextContents(), changes);
  assert(!posts.some(url => url.endsWith('/confirm')));
  const modified = page.getByRole('button', {name:'查看修改效果'});
  const original = page.getByRole('button', {name:'查看原版'});
  const beforePreview = posts.length;
  await preview.getByRole('button', {name:'下一页'}).click();
  const selected = preview.locator('.record[aria-pressed=true]').filter({hasText:'TCK-106'});
  await selected.waitFor();
  await modified.click();
  await preview.getByRole('heading', {name:'晨班工单'}).waitFor();
  await preview.locator('.ticket-density-compact').waitFor();
  await preview.locator('.ticket-reason-prominent').getByText('等待技术支持复查').waitFor();
  await fitsViewport();
  await capture('designer-desktop.png');
  await selected.waitFor();
  await original.click();
  await preview.getByRole('heading', {name:'工单管理'}).waitFor();
  assert.equal(await preview.locator('.ticket-density-compact').count(), 0);
  await selected.waitFor();
  await preview.getByLabel('状态筛选').selectOption('CLOSED');
  await preview.locator('.record').filter({hasText:'TCK-105'}).waitFor();
  await modified.click();
  await review.getByRole('button', {name:'放弃修改'}).click();
  await preview.getByRole('heading', {name:'工单管理'}).waitFor();
  assert.equal(await preview.getByLabel('状态筛选').inputValue(), 'CLOSED');
  assert.equal(await modified.count(), 0);
  assert.equal(posts.length, beforePreview);
  const input = review.getByLabel('文案需求');
  const propose = review.getByRole('button', {name:'生成提案', exact:true});
  const confirm = review.getByRole('button', {name:'确认并保存版本'});
  await input.fill('列表紧凑点，列表恢复正常');
  await propose.click();
  await review.getByText(/重复或冲突的字段：列表密度/).waitFor();
  await input.fill('调整列表密度');
  await propose.click();
  const compact = review.getByRole('button', {name:'列表改为紧凑'});
  await compact.waitFor();
  const beforeChoice = posts.length;
  await compact.click();
  assert.equal(await input.inputValue(), '列表改为紧凑');
  assert.equal(posts.length, beforeChoice);
  await propose.click();
  await modified.click();
  assert.equal(await panel.getByLabel('列表密度').inputValue(), 'compact');
  await title.fill('复核工单');
  assert.equal(await confirm.count(), 0);
  assert.equal(await modified.count(), 0);
  await panel.getByRole('button', {name:'按属性生成提案'}).click();
  await confirm.waitFor();
  assert.equal(await review.locator('tbody tr').count(), 2);
  await confirm.click();
  await preview.getByRole('heading', {name:'复核工单'}).waitFor();
  await preview.locator('.ticket-density-compact').waitFor();
  assert.equal(posts.filter(url => url.endsWith('/confirm')).length, 1);
  await page.setViewportSize({width:390,height:844});
  const listBox = await preview.boundingBox();
  assert((await panel.boundingBox()).y >= listBox.y + listBox.height);
  await fitsViewport();
  await preview.locator('.record').first().click();
  await preview.getByRole('dialog').getByRole('button', {name:'关闭详情'}).click();
  await input.fill('标题改为「二版」；列表恢复正常；处理记录醒目点');
  await propose.click();
  await review.getByRole('button', {name:'跳转到提案预览'}).click();
  assert(await modified.evaluate(button => button === window.document.activeElement));
  await preview.getByRole('heading', {name:'二版'}).waitFor();
  await fitsViewport();
  await capture('designer-mobile.png');
  await confirm.click();
  await preview.getByText(/已确认版本 · V2/).waitFor();
  await review.getByText(/^历史版本（/).click();
  const history = review.getByLabel('选择历史版本');
  const beforeCompare = posts.length;
  await history.selectOption({index:1});
  const diff = review.getByLabel('恢复前属性对比');
  assert.equal(await diff.locator('dt').count(), 5);
  await diff.getByText(/标准 → 紧凑/).waitFor();
  await diff.getByText(/突出 → 普通/).waitFor();
  await review.getByText(/3 项不同/).waitFor();
  await fitsViewport();
  assert.equal(posts.length, beforeCompare);
  await review.getByRole('button', {name:'恢复为新版本'}).click();
  await preview.getByText(/已确认版本 · V3/).waitFor();
  await preview.getByRole('heading', {name:'复核工单'}).waitFor();
  await preview.locator('.ticket-density-compact').waitFor();
  assert.equal(await history.locator('option').count(), 4);
  assert(await page.getByRole('button', {name:'下载确认版本 ZIP'}).isDisabled());
}

async function verifyGenerationBuild(page, origin, saved) {
  assert(process.env.FC_CACHE && process.env.PW_LOCAL);
  await page.goto('about:blank');
  await stopServer();
  const isolated = `
import os, sys
from pathlib import Path
from apps.api.server import create_server
assert not os.getenv("DEEPSEEK_API_KEY") and not os.getenv("DASHSCOPE_API_KEY")
options = dict(build_cache=Path(sys.argv[4]))
if len(sys.argv) == 6:
    options.update(browser_cache=Path(sys.argv[4]), browser_evidence=Path(sys.argv[1]).parent / "evidence",
                   playwright_path=Path(sys.argv[5]))
with create_server(sys.argv[1], web_root=Path(sys.argv[2]), port=int(sys.argv[3]), **options) as server:
    assert not server.runtime.ticket_live_enabled
    print(f'http://127.0.0.1:{server.server_port}', flush=True)
    server.serve_forever()`;
  api = localServer(isolated, new URL(origin).port, process.env.FC_CACHE,
    ...(handoffZip ? [process.env.PW_LOCAL] : []));
  assert.equal(await startUrl(), origin);
  await page.goto(origin);
  await page.getByRole('button', {name:'导入外部契约'}).click();
  const restore = page.getByRole('button', {name:'恢复交接版本'});
  const historyUrl = origin + '/api/projects/' + saved.projectId + '/page-specs';
  await page.route(historyUrl, route => route.fulfill({json:[{...saved, sourceHash:'mismatch'}]}), {times:1});
  await restore.click();
  await page.getByText(/交接版本不匹配/).waitFor();
  assert.equal(await page.getByRole('button', {name:'验收当前确认版本'}).count(), 0);
  await restore.click();
  await page.getByRole('heading', {name:saved.spec.page.title, exact:true}).waitFor();
  await page.getByText('当前确认版本：' + saved.id).waitFor();
  assert.equal(await page.getByRole('region', {name:'工单模型审批'}).count(), 0);
  if (handoffZip) return verifyDelivery(page, page.getByRole('region', {name:'合成工单工程交付'}), origin, saved);
  const check = page.waitForResponse(origin + '/api/page-specs/' + saved.id + '/check', {timeout:420000});
  await page.getByRole('button', {name:'验收当前确认版本'}).click();
  const report = await (await check).json();
  assert.equal(report.sourceHash, saved.sourceHash);
  assert.equal(report.build.result, 'passed', JSON.stringify(report));
  assert.equal(report.browser.result, 'blocked');
  assert.equal(report.result, 'blocked');
  assert(await page.getByRole('button', {name:'下载确认版本 ZIP'}).isDisabled());
  console.log('PASS isolated version build only; ZIP blocked', report.build.projectHash);
}

async function main() {
  const origin = await startUrl();
  const chrome = process.env.FRONTCRAFT_CHROME ? {executablePath: process.env.FRONTCRAFT_CHROME} : {channel: 'chrome'};
  const browser = await chromium.launch({...chrome, headless: true, chromiumSandbox: true});
  try {
    const page = await browser.newPage({viewport: {width: 1440, height: 1000}, locale: 'zh-CN'});
    page.setDefaultTimeout(3500);
    const evidence = process.env.FRONTCRAFT_EXTERNAL_EVIDENCE;
    if (evidence) mkdirSync(evidence, {recursive: true});
    const capture = name => evidence && page.screenshot({path: path.join(evidence, name), fullPage: true});
    const unexpected = [];
    const posts = [];
    page.on('pageerror', error => unexpected.push(error.message));
    page.on('request', request => {
      const url = new URL(request.url());
      if (url.origin !== origin) unexpected.push(url.href);
      if (request.method() === 'POST') posts.push(url.pathname);
    });
    if (approvalTest) {
      await verifyTicketApproval(page, origin, posts);
      assert.deepEqual(unexpected, []);
      console.log(generationTest ? 'PASS offline ticket generation fixture:' : 'PASS local ticket approval only:', approvalProvider);
      return;
    }
    if (process.argv.includes('--ticket-model-status')) {
      await verifyTicketStatus(page, origin, posts);
      assert.deepEqual(unexpected, []);
      console.log('PASS read-only ticket provider status, no model actions');
      return;
    }
    await page.goto(origin);
    if (process.argv.includes('--ticket-designer')) {
      await verifyDesigner(page, posts, capture);
      assert.deepEqual(unexpected, []);
      console.log('PASS offline ticket designer');
      return;
    }
    await page.getByRole('button', {name: '导入外部契约', exact: true}).click();
    const external = page.getByRole('region', {name: '外部契约导入'});
    const recover = external.getByRole('button', {name:'恢复交付', exact:true});
    assert.equal(await recover.count(), 0);
    const contractInput = external.getByLabel('OpenAPI JSON');
    const mappingInput = external.getByLabel('映射 JSON');
    const validate = external.getByRole('button', {name: '校验映射', exact: true});
    const generate = external.getByRole('button', {name: '确认并生成 B 预览'});
    const preview = external.getByRole('region', {name: '外部 B 预览'});
    const feedback = external.getByRole('alert');
    const unknown = {...document, info: {...document.info, version: '2.0.0'}, servers: [{url:'https://example.invalid'}]};
    const {status_labels: labels, ...missingLabels} = mapping;
    const {page: presentation, ...noPresentation} = mapping;
    await contractInput.setInputFiles(file('inspections.openapi.json', document));
    await mappingInput.setInputFiles(file('missing.json', missingLabels));
    await validate.click();
    await feedback.getByText('#/mapping/status_labels', {exact: true}).waitFor();
    assert.equal(await generate.count(), 0);
    await capture('external-missing-labels.png');
    await external.getByLabel('SCHEDULED', {exact: true}).fill('待检查');
    await external.getByLabel('COMPLETED', {exact: true}).fill('巡检通过');
    const retry = external.getByRole('button', {name: '补齐并重新校验'});
    assert(await retry.isDisabled());
    await external.getByLabel('NEEDS_REVIEW', {exact: true}).fill('人工确认');
    await retry.click();
    await external.getByText('result.items', {exact: true}).waitFor();
    assert.equal(posts.filter(url => url.endsWith('/runs')).length, 0);
    await generate.click();
    await preview.getByRole('heading', {name: '设备巡检'}).waitFor();
    assert.equal(posts.filter(url => url.endsWith('/decisions')).length, 1);
    await capture('external-b.png');
    await preview.getByText('INSP-041', {exact: true}).first().waitFor();
    await preview.getByLabel('状态筛选').selectOption({label: '人工确认'});
    assert.equal(await preview.getByRole('button', {name: /北区冷却泵 A/}).count(), 1);
    assert.equal(await preview.getByRole('button', {name: /三号配电柜/}).count(), 0);
    await preview.getByLabel('状态筛选').selectOption('');
    const search = preview.getByRole('searchbox', {name: '设备名称搜索'});
    await search.fill('东区');
    await preview.getByText('INSP-045', {exact: true}).first().waitFor();
    assert.equal(await preview.getByRole('button', {name: /北区冷却泵/}).count(), 0);
    await search.clear();
    await preview.getByRole('button', {name: /三号配电柜/}).click();
    await preview.getByText(/接线端子无异常/).waitFor();
    await preview.getByRole('button', {name: '下一页'}).click();
    await preview.getByRole('button', {name: /二号消防泵/}).waitFor();
    assert.equal(await external.getByRole('button', {name: /审批演练|导出|构建|浏览器检查|应用修改/}).count(), 0);
    await page.setViewportSize({width: 390, height: 844});
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await preview.getByRole('button', {name: /二号消防泵/}).click();
    const drawer = preview.getByRole('dialog', {name: '巡检详情'});
    await drawer.getByText(/启动响应正常/).waitFor();
    await capture('external-b-mobile.png');
    await drawer.getByRole('button', {name: '关闭详情'}).click();
    await drawer.waitFor({state: 'hidden'});
    await external.getByRole('button', {name: '返回映射'}).click();
    const invalidOperation = {...mapping, list_operation: 'missingOperation'};
    await mappingInput.setInputFiles(file('invalid-operation.json', invalidOperation));
    await validate.click();
    await feedback.getByText('#/mapping/list_operation', {exact: true}).waitFor();
    const mappingEditor = external.getByLabel('映射 JSON 编辑器');
    const editableMapping = JSON.parse(await mappingEditor.inputValue());
    editableMapping.list_operation = 'listInspections';
    const saveMapping = external.getByRole('button', {name: '保存并重新校验'});
    const requestsBeforeInvalidJson = posts.length;
    await mappingEditor.fill('{');
    await saveMapping.click();
    await feedback.getByText(/映射 JSON 格式无效/).waitFor();
    assert.equal(posts.length, requestsBeforeInvalidJson);
    await mappingEditor.fill(JSON.stringify(editableMapping, null, 2));
    await saveMapping.click();
    await external.getByText('result.items', {exact: true}).waitFor();
    console.log('PASS external B: repair, status filtering, details, pagination, compact drawer, actions isolated');

    await contractInput.setInputFiles(file('inspections.openapi.json', unknown));
    assert.equal(await preview.count(), 0);
    assert.equal(await generate.count(), 0);
    await contractInput.setInputFiles(file('inspections.openapi.json', document));
    await mappingInput.setInputFiles(file('page-mapping.json', mapping));
    await validate.click();
    await generate.click();
    await preview.getByRole('heading', {name: '设备巡检'}).waitFor();
    await preview.getByRole('button', {name: /北区冷却泵 A/}).waitFor();
    assert.equal(await external.getByRole('alert').count(), 0);

    await contractInput.setInputFiles(file('inspections.openapi.json', unknown));
    await mappingInput.setInputFiles(file('mapping.json', noPresentation));
    await validate.click();
    await generate.click();
    await preview.getByRole('heading', {name:'外部契约预览'}).waitFor();
    await preview.getByText(/不连接业务接口/).waitFor();
    assert.equal(await preview.getByText('INSP-041', {exact:true}).count(), 0);
    assert(!/文档管理|文档名称|解析详情/.test(await preview.innerText()));
    console.log('PASS complete sample without a status description; unknown matching operations stay empty');

    const noEnum = structuredClone(document);
    delete noEnum.components.schemas.Inspection.properties.inspectionState.enum;
    const stateParameter = noEnum.paths['/api/inspections'].get.parameters.find(parameter => parameter.name === 'state');
    delete stateParameter.schema.enum;
    await contractInput.setInputFiles(file('no-enum.json', noEnum));
    await validate.click();
    await feedback.getByText('#/mapping/status_options', {exact:true}).waitFor();
    assert.equal(await retry.count(), 0);
    const remoteRef = structuredClone(document);
    remoteRef.paths['/api/inspections/{id}'].get.responses['200'].content['application/json'].schema.$ref = 'https://example.invalid/inspection';
    await contractInput.setInputFiles(file('external-ref.json', remoteRef));
    await validate.click();
    await feedback.getByText(/Only local OpenAPI references are supported/).waitFor();
    const beforeInvalid = posts.length;
    await contractInput.setInputFiles({name:'invalid.json',mimeType:'application/json',buffer:Buffer.from('{')});
    await validate.click();
    await feedback.getByText(/无法读取 OpenAPI JSON/).waitFor();
    assert.equal(posts.length, beforeInvalid);
    assert(posts.every(url => /^\/api\/(projects(\/[^/]+\/(contracts|runs))?|runs\/[^/]+\/decisions)$/.test(url)));
    assert.deepEqual(unexpected, []);
    console.log('PASS malformed JSON, unsupported external reference and missing enum; no outbound/model requests');

    await page.getByRole('button', {name:'返回内置示例'}).click();
    await page.getByRole('button', {name:'开始设计',exact:true}).click();
    await page.getByRole('heading', {name:'A · 表格抽屉'}).waitFor();
    await page.getByRole('heading', {name:'B · 列表分栏'}).waitFor();
    console.log('PASS original built-in design still offers A and B');

    await page.getByRole('button', {name:'导入外部契约', exact:true}).click();
    await contractInput.setInputFiles(path.join(root, 'examples/tickets/tickets.openapi.json'));
    await mappingInput.setInputFiles(path.join(root, 'examples/tickets/page-mapping.json'));
    await validate.click();
    const decision = page.waitForResponse(response => response.url().endsWith('/decisions') && response.request().method() === 'POST');
    const ticketList = page.waitForResponse(response => new URL(response.url()).pathname === '/api/tickets'
      && response.request().method() === 'GET');
    const ticketDetail = page.waitForResponse(response => new URL(response.url()).pathname === '/api/tickets/TCK-104'
      && response.request().method() === 'GET');
    await generate.click();
    const known = await (await decision).json();
    const listResponse = await ticketList;
    assert.equal(listResponse.status(), 200);
    const listPayload = await listResponse.json();
    assert.equal(listPayload.data.records[0].ticketKey, 'TCK-104');
    assert.equal(listPayload.totalCount, 3);
    assert.equal(new URL(listResponse.url()).searchParams.get('pageIndex'), '1');
    const detailResponse = await ticketDetail;
    assert.equal(detailResponse.status(), 200);
    assert.equal((await detailResponse.json()).resolution, '已发送密码重置链接');
    const download = external.getByRole('button', {name:'下载已验证 ZIP'});
    await download.waitFor();
    assert(await download.isDisabled());
    const review = external.getByRole('region', {name:'离线文案提案'});
    const instruction = review.getByLabel('文案需求');
    const propose = review.getByRole('button', {name:'生成提案'});
    const simulation = review.getByRole('checkbox', {name:/模型模拟/});
    assert(!(await simulation.isChecked()));
    if (process.argv.includes('--ticket-local-trial')) {
      const trial = require('../evals/ticket_trial_cases.json');
      const projects = new Set();
      let turns = 0;
      let run = known;
      for (const scenario of trial) {
        if (projects.size) {
          await external.getByRole('button', {name:'返回映射'}).click();
          // Re-selecting the same files need not fire change; force a fresh project per scenario.
          await contractInput.setInputFiles([]);
          await contractInput.setInputFiles(path.join(root, 'examples/tickets/tickets.openapi.json'));
          await mappingInput.setInputFiles(path.join(root, 'examples/tickets/page-mapping.json'));
          await validate.click();
          const next = page.waitForResponse(response => response.url().endsWith('/decisions'));
          await generate.click();
          run = await (await next).json();
        }
        assert(!projects.has(run.projectId));
        projects.add(run.projectId);
        await verifyLocalTrial(page, review, origin, run, scenario);
        turns += scenario.turns.length;
      }
      assert.equal(projects.size, 16);
      assert.equal(turns, 22);
      assert(!posts.some(url => url.includes('/ticket-model/')));
      assert.deepEqual(unexpected, []);
      console.log('PASS offline workbench local clarification: ' + projects.size + ' scenarios, ' + turns + ' turns; no model requests');
      return;
    }
    if (displayPreview) {
      const row = preview.getByRole('button', {name:/TCK-104/});
      await row.waitFor();
      assert.equal(await preview.locator('.ticket-density-compact').count(), 0);
      const endpoint = origin + '/api/runs/' + known.id + '/page-spec-proposal';
      await instruction.fill('列表改为紧凑，突出处理记录');
      const response = page.waitForResponse(endpoint);
      await propose.click();
      const proposal = await (await response).json();
      assert.equal(proposal.review.baseRevisionId, known.activeRevision.id);
      assert.deepEqual(proposal.spec.presentation, {listDensity:'compact', reasonEmphasis:'prominent'});
      const changes = review.getByRole('table', {name:'待审阅 · 尚未保存'});
      await changes.getByRole('cell', {name:'紧凑', exact:true}).waitFor();
      assert.deepEqual(await changes.locator('tbody tr').evaluateAll(rows =>
        rows.map(row => [...row.cells].map(cell => cell.textContent))),
      [['列表密度', '标准', '紧凑'], ['处理记录', '普通', '突出']]);
      assert.equal(await preview.locator('.ticket-density-compact').count(), 0);
      const versions = origin + '/api/projects/' + known.projectId + '/page-specs';
      assert.deepEqual(await (await page.request.get(versions)).json(), []);
      const confirmed = page.waitForResponse(endpoint + '/confirm');
      await review.getByRole('button', {name:'确认并保存版本'}).click();
      const confirmation = await confirmed;
      assert.equal(confirmation.status(), 200);
      assert.deepEqual(confirmation.request().postDataJSON().review, proposal.review);
      const saved = await confirmation.json();
      assert.deepEqual(saved.spec, proposal.spec);
      assert.deepEqual(await (await page.request.get(versions)).json(), [saved]);
      await preview.locator('.ticket-density-compact').waitFor();
      for (const width of [1440, 390]) {
        await page.setViewportSize({width, height: 900});
        await row.focus();
        assert(await row.evaluate(button => button === document.activeElement));
        const size = await row.boundingBox();
        assert(size.height >= 44);
        assert.equal(await row.evaluate(button => getComputedStyle(button).paddingInlineStart), '6px');
        await row.press('Enter');
        const note = preview.locator('.ticket-reason-prominent');
        await note.getByText('处理记录', {exact:true}).waitFor();
        await note.getByText('已发送密码重置链接').waitFor();
        assert.equal(await note.evaluate(el => getComputedStyle(el).borderInlineStartWidth), '4px');
        assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        await capture('ticket-display-workbench-' + width + '.png');
        if (width === 390) await preview.getByRole('button', {name:'关闭详情'}).click();
      }
      if (displayDelivery) await verifyDelivery(page, external, origin, saved);
      assert(!posts.some(url => url.includes('/ticket-model/') || url.includes('/model/')));
      assert.deepEqual(unexpected, []);
      console.log('PASS fixed B display settings render only after explicit review');
      return;
    }
    await simulation.check();
    if (trialDelivery) {
      const start = posts.length;
      await verifyTrial(page, external, origin, known, review, preview);
      const actions = posts.slice(start).filter(url => url.includes('/ticket-model/'));
      assert.deepEqual(actions, ['preview', 'submit', 'confirm', 'preview', 'submit', 'confirm']
        .map(action => '/api/runs/' + known.id + '/ticket-model/' + action));
      assert.deepEqual(unexpected, []);
      assert(!posts.some(url => url.includes('/model/')));
      console.log('PASS P13 synthetic replay, two reviewed confirmations and V2 delivery');
      return;
    }
    await instruction.fill('把标题改为「预览专用」');
    const modelEndpoint = `/api/runs/${known.id}/ticket-model`;
    const versionsUrl = `${origin}/api/projects/${known.projectId}/page-specs`;
    const readVersions = async () => {
      const response = await page.request.get(versionsUrl);
      assert.equal(response.status(), 200);
      return response.json();
    };
    await review.getByRole('button', {name:'预览模拟请求'}).click();
    const requestReview = review.getByRole('region', {name:'模拟请求审阅'});
    const confirmCopy = review.getByRole('button', {name:'确认并保存版本'});
    await requestReview.getByRole('heading', {name:/未执行/}).waitFor();
    await requestReview.getByText('查看完整请求 JSON').click();
    assert.match((await requestReview.locator('pre').textContent()), /预览专用/);
    assert(!posts.includes(modelEndpoint + '/submit'));
    await requestReview.getByRole('button', {name:'取消模拟请求'}).click();
    await requestReview.waitFor({state:'hidden'});
    assert(posts.includes(modelEndpoint + '/dismiss'));
    assert(!posts.includes(modelEndpoint + '/submit'));
    assert.deepEqual(await readVersions(), []);
    for (const [requirement, outcome] of [
      ['改一下标题', /需要补充/],
      ['增加关闭工单按钮', /已拒绝/],
      ['把标题改为「模拟预览工单」', /^模拟预览工单$/],
    ]) {
      await instruction.fill(requirement);
      await review.getByRole('button', {name:'预览模拟请求'}).click();
      await requestReview.getByRole('button', {name:'确认执行模拟'}).click();
      await review.getByText(outcome).waitFor();
    }
    assert.equal(posts.filter(url => url === modelEndpoint + '/submit').length, 3);
    assert(!posts.includes(modelEndpoint + '/confirm'));
    await review.getByRole('button', {name:'放弃模拟提案'}).click();
    await review.getByRole('table').waitFor({state:'hidden'});
    assert.deepEqual(await readVersions(), []);
    const submitUrl = origin + modelEndpoint + '/submit';
    const interrupt = route => route.abort();
    await page.route(submitUrl, interrupt);
    await instruction.fill('把标题改为「中断不重试」');
    await review.getByRole('button', {name:'预览模拟请求'}).click();
    const beforeInterrupt = posts.filter(url => url === modelEndpoint + '/submit').length;
    await requestReview.getByRole('button', {name:'确认执行模拟'}).click();
    await review.getByRole('alert').getByText(/此请求不会自动重试/).waitFor();
    assert.equal(posts.filter(url => url === modelEndpoint + '/submit').length, beforeInterrupt + 1);
    assert(await requestReview.isHidden());
    assert(!posts.includes(modelEndpoint + '/confirm'));
    await page.unroute(submitUrl, interrupt);
    const budgetBlocked = route => route.fulfill({status: 422, json: {
      error: {code: 'budget_exhausted', message: '模拟额度不足'},
    }});
    await instruction.fill('把标题改为「费用闭锁」');
    await review.getByRole('button', {name:'预览模拟请求'}).click();
    await requestReview.waitFor();
    await page.route(submitUrl, budgetBlocked);
    await requestReview.getByRole('button', {name:'确认执行模拟'}).click();
    await review.getByRole('alert').getByText(/费用或模拟额度不足.*当前请求已停止/).waitFor();
    assert(await confirmCopy.isHidden());
    assert.deepEqual(await readVersions(), []);
    await page.unroute(submitUrl, budgetBlocked);
    await simulation.uncheck();
    await instruction.fill('把标题改为「值班工单」');
    await propose.click();
    await review.getByText('工单管理', {exact:true}).waitFor();
    await review.getByText('值班工单', {exact:true}).waitFor();
    assert.equal(await review.getByRole('table').locator('tbody tr').count(), 1);
    await preview.getByRole('heading', {name:'工单管理'}).waitFor();
    assert(!posts.some(url => url.endsWith('/page-specs')));
    await capture('ticket-review.png');
    await instruction.fill('改一下标题');
    assert(await review.getByRole('table').isHidden());
    await propose.click();
    await review.getByText(/需要补充.*请为每项指定/).waitFor();
    assert(await confirmCopy.isHidden());
    const assist = review.getByRole('group', {name:'补全需求草稿'});
    const assistField = assist.getByLabel('要修改的字段');
    const assistValue = assist.getByLabel('新文案');
    assert.equal(await assistField.inputValue(), '');
    assert.equal(await assistValue.inputValue(), '');
    const beginClarification = async (opening = '修改处理记录标签') => {
      await instruction.fill(opening);
      await propose.click();
      await assist.waitFor();
      assert.equal(await assistField.inputValue(), '');
      assert.equal(await assistValue.inputValue(), '');
    };
    const cancelAssist = assistCases.find(item => item.id === 'A02');
    await assistField.selectOption(cancelAssist.field);
    await assistValue.fill(cancelAssist.value);
    const beforeCancel = posts.length;
    await assist.getByRole('button', {name:'取消补全'}).click();
    await assist.waitFor({state:'hidden'});
    assert.equal(posts.length, beforeCancel);
    assert.equal(await instruction.inputValue(), cancelAssist.opening);
    await beginClarification();
    await assistField.selectOption('title');
    await assistValue.fill('切换后不继承');
    await simulation.check();
    await assist.waitFor({state:'hidden'});
    await simulation.uncheck();
    const p14Assist = assistCases.find(item => item.id === 'A01');
    assert.deepEqual(p14Assist, {
      id:'A01', reference:'P14.3', opening:'修改处理记录标签', candidateFields:['reasonLabel'], field:'reasonLabel',
      value:'后续行动', action:'fill', draft:'处理记录标签改为「后续行动」',
    });
    await beginClarification(p14Assist.opening);
    const postsBeforeDraft = posts.length;
    const versionsBeforeDraft = await readVersions();
    await assistField.selectOption(p14Assist.field);
    await assistValue.fill('非法\u007f文案');
    await assist.getByRole('button', {name:'填入需求草稿'}).click();
    await assist.getByRole('alert').getByText('无效的展示文案').waitFor();
    assert.equal(await instruction.inputValue(), '修改处理记录标签');
    await assistValue.fill(p14Assist.value);
    await assist.getByRole('button', {name:'填入需求草稿'}).click();
    assert.equal(await instruction.inputValue(), p14Assist.draft);
    assert.equal(posts.length, postsBeforeDraft);
    assert.deepEqual(await readVersions(), versionsBeforeDraft);
    const ambiguousAssist = assistCases.find(item => item.id === 'A05');
    assert.deepEqual(ambiguousAssist, {
      id:'A05', reference:'dual-field-ambiguity',
      opening:'页面说明和标题，有一个要改成「接班」，还没定。',
      candidateFields:['description','title'], field:'title', value:'接班',
      action:'fill', draft:'标题改为「接班」',
    });
    await beginClarification(ambiguousAssist.opening);
    assert.equal(await assistField.inputValue(), '');
    const beforeAmbiguousDraft = posts.length;
    const versionsBeforeAmbiguousDraft = await readVersions();
    await assistField.selectOption(ambiguousAssist.field);
    await assistValue.fill(ambiguousAssist.value);
    await assist.getByRole('button', {name:'填入需求草稿'}).click();
    assert.equal(await instruction.inputValue(), ambiguousAssist.draft);
    assert.equal(posts.length, beforeAmbiguousDraft);
    assert.deepEqual(await readVersions(), versionsBeforeAmbiguousDraft);
    const retypeAssist = assistCases.find(item => item.id === 'A03');
    await beginClarification(retypeAssist.opening);
    await assistField.selectOption(retypeAssist.field);
    await assistValue.fill(retypeAssist.value);
    await instruction.fill(retypeAssist.retyped);
    await propose.click();
    await assist.waitFor({state:'hidden'});
    await review.getByRole('cell', {name:'重新输入', exact:true}).waitFor();
    assert.equal(await review.getByRole('cell', {name:retypeAssist.value, exact:true}).count(), 0);
    await instruction.fill('增加关闭工单按钮');
    await propose.click();
    await review.getByText(/已拒绝.*不支持/).waitFor();
    assert(await confirmCopy.isHidden());
    assert.equal(await review.getByRole('group', {name:'补全需求草稿'}).count(), 0);
    const proposalUrl = `${origin}/api/runs/${known.id}/page-spec-proposal`;
    const followUp = '标签那一项用「后续行动」';
    const expectNoReference = async (text = followUp) => {
      await instruction.fill(text);
      const response = page.waitForResponse(proposalUrl);
      await propose.click();
      const received = await response;
      assert.equal(received.request().postDataJSON().requirement, text);
      assert.equal((await received.json()).status, 'rejected');
      await review.getByText(/已拒绝.*不支持/).waitFor();
      assert(await confirmCopy.isHidden());
    };
    if (!fullDelivery) {
      await beginClarification(ambiguousAssist.opening);
      await expectNoReference();
      await beginClarification();
      await expectNoReference('标题那一项用「冲突」');
      await expectNoReference();
      await beginClarification();
      await assist.getByRole('button', {name:'取消补全'}).click();
      await expectNoReference();
      await beginClarification();
      await instruction.fill(followUp);
      await review.getByRole('button', {name:'取消指代'}).click();
      await expectNoReference();
      await beginClarification();
      await instruction.fill(followUp);
      await simulation.check();
      await review.getByRole('button', {name:'预览模拟请求'}).click();
      await requestReview.waitFor();
      const payload = JSON.parse(await requestReview.locator('pre').textContent());
      assert.equal(JSON.parse(payload.input).instruction, followUp);
      assert(!JSON.stringify(payload).includes('pendingField'));
      await requestReview.getByRole('button', {name:'取消模拟请求'}).click();
      await simulation.uncheck();
      await expectNoReference();
      await beginClarification();
      await instruction.fill(followUp);
      await page.route(proposalUrl, interrupt);
      await propose.click();
      await review.getByRole('alert').getByText(/提案请求失败/).waitFor();
      await page.unroute(proposalUrl, interrupt);
      await expectNoReference();
      assert.deepEqual(await readVersions(), []);
    }
    await page.route(proposalUrl, route => route.abort());
    await propose.click();
    await review.getByRole('alert').getByText(/提案请求失败/).waitFor();
    await page.unroute(proposalUrl);
    assert(await confirmCopy.isHidden());
    if (!fullDelivery) {
      for (const [requirement, feedback] of [
        ['页面说明和标题，有一个要改成「接班」，还没定。', /请选择一个字段.*上方重填字段名/],
        ['改一下标题；在列表里加负责人', /已拒绝.*不支持/],
      ]) {
        await instruction.fill(requirement);
        await propose.click();
        await review.getByRole('status').filter({hasText:feedback}).waitFor();
        assert(await review.getByRole('table').isHidden());
        assert(await confirmCopy.isHidden());
        assert.deepEqual(await readVersions(), []);
      }
      await instruction.fill('工单页的标题就叫「晨班交接」吧。');
      await propose.click();
      const draft = review.getByRole('table', {name:'待审阅 · 尚未保存'});
      await draft.getByRole('cell', {name:'晨班交接', exact:true}).waitFor();
      assert.equal(await draft.locator('tbody tr').count(), 1);
      assert.deepEqual(await readVersions(), []);
      await instruction.fill('标题改为「重填后撤回」');
      await draft.waitFor({state:'hidden'});
      assert(await confirmCopy.isHidden());
      assert.deepEqual(await readVersions(), []);
      await preview.getByRole('heading', {name:'工单管理'}).waitFor();
      console.log('PASS bounded copy clarification, rejection, revised draft and no implicit save');
    }
    const customCopy = '将页面说明改为“仅查看工单”；把处理记录标签改为「处置说明」';
    if (modelDelivery) await simulation.check();
    await instruction.fill(fullDelivery ? '将标题改为「文档服务工单」；' + customCopy : customCopy);
    const proposalResponse = page.waitForResponse(modelDelivery ? origin + modelEndpoint + '/submit' : proposalUrl);
    if (modelDelivery) {
      await review.getByRole('button', {name:'预览模拟请求'}).click();
      await requestReview.getByRole('button', {name:'确认执行模拟'}).click();
    } else {
      await propose.click();
    }
    const reviewed = await (await proposalResponse).json();
    const reviewTable = review.getByRole('table', {name:'待审阅 · 尚未保存'});
    await reviewTable.getByRole('cell', {name:'仅查看工单', exact:true}).waitFor();
    assert.deepEqual(reviewed.changes.map(change => change.field),
      fullDelivery ? ['title', 'description', 'reasonLabel'] : ['description', 'reasonLabel']);
    assert.deepEqual(await reviewTable.locator('tbody tr').evaluateAll(rows => rows.map(
      row => [...row.cells].map(cell => cell.textContent),
    )), reviewed.changes.map(change => [change.label, change.before, change.after]));
    assert.equal(reviewed.review.baseRevisionId, known.activeRevision.id);
    assert(await review.getByRole('alert').isHidden());
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    assert.deepEqual(await readVersions(), []);
    const beforeConfirm = posts.length;
    const confirmEndpoint = modelDelivery ? origin + modelEndpoint : proposalUrl;
    const confirmation = page.waitForResponse(confirmEndpoint + '/confirm');
    await confirmCopy.click();
    const confirmed = await confirmation;
    assert.equal(confirmed.status(), 200);
    const confirmBody = confirmed.request().postDataJSON();
    assert.deepEqual(confirmBody.review, reviewed.review);
    if (modelDelivery) assert.deepEqual(confirmBody, {requestId:reviewed.requestId, review:reviewed.review});
    const saved = await confirmed.json();
    assert.deepEqual(saved.spec, reviewed.spec);
    await external.getByText(saved.id, {exact:true}).waitFor();
    assert.deepEqual(posts.slice(beforeConfirm), [new URL(confirmEndpoint + '/confirm').pathname]);
    await preview.getByText('仅查看工单', {exact:true}).waitFor();
    await preview.getByText(/已确认版本 · V1/).waitFor();
    assert(await confirmCopy.isHidden());
    assert.equal((await (await page.request.get(`${origin}/api/projects/${known.projectId}/page-specs`)).json()).length, 1);
    await external.getByRole('combobox', {name:'状态筛选'}).selectOption('CLOSED');
    await external.getByRole('button', {name:/TCK-105/}).waitFor();
    assert.equal(await external.getByRole('button', {name:/TCK-104/}).count(), 0);
    const allStates = external.getByRole('combobox', {name:'状态筛选'});
    const listPageTwo = page.waitForResponse(response => new URL(response.url()).pathname === '/api/tickets'
      && new URL(response.url()).searchParams.get('pageIndex') === '2');
    await allStates.selectOption('');
    await external.getByRole('button', {name:'下一页'}).click();
    assert.equal((await listPageTwo).status(), 200);
    await external.getByRole('button', {name:/TCK-106/}).waitFor();
    await external.getByRole('button', {name:'上一页'}).click();
    const missingDetailPath = `${origin}/api/tickets/TCK-105`;
    let failOnce = true;
    const notFound = async route => {
      if (failOnce) {
        failOnce = false;
        await route.fulfill({status:404,json:{error:{code:'not_found',message:'not found'}}});
      } else await route.continue();
    };
    await page.route(missingDetailPath, notFound);
    await external.getByRole('button', {name:/TCK-105/}).click();
    await external.getByText(/详情接口返回 HTTP 404/).waitFor();
    const retriedDetail = page.waitForResponse(response => response.url() === missingDetailPath && response.status() === 200);
    await external.getByRole('button', {name:'重试详情'}).click();
    assert.equal((await retriedDetail).status(), 200);
    await external.getByText('地址已更新').waitFor();
    await preview.getByText('处置说明', {exact:true}).waitFor();
    await preview.getByRole('button', {name:'关闭详情'}).click();
    const ticketSearch = preview.getByRole('searchbox');
    const filtered = page.waitForResponse(response => new URL(response.url()).searchParams.get('subject') === '重置');
    await ticketSearch.fill('重置');
    assert.equal((await filtered).request().method(), 'GET');
    await preview.getByRole('button', {name:/TCK-104/}).waitFor();
    assert.equal(await preview.getByRole('button', {name:/TCK-105/}).count(), 0);
    await page.unroute(missingDetailPath, notFound);
    if (fullDelivery) {
      await verifyDelivery(page, external, origin, saved);
      console.log('PASS delivery mode:', modelDelivery ? 'simulated Responses' : 'offline rule');
      assert.deepEqual(unexpected, []);
      assert(!posts.some(url => url.includes('/model/')));
      return;
    }
    await beginClarification();
    await assistField.selectOption('description');
    await assistValue.fill('刷新后不恢复');
    let beforeRecovery = posts.length;
    await page.reload();
    await page.getByRole('button', {name:'导入外部契约', exact:true}).click();
    const runUrl = `${origin}/api/runs/${known.id}`;
    const unavailable = route => route.fulfill({status:503,json:{error:{message:'temporary test failure'}}});
    await page.route(runUrl, unavailable);
    await recover.click();
    await external.getByText(/暂时无法读取/).waitFor();
    await page.unroute(runUrl, unavailable);
    await page.route(versionsUrl, unavailable);
    await external.getByRole('button', {name:'重试恢复'}).click();
    await external.getByText(/版本历史暂不可用/).waitFor();
    await download.waitFor();
    assert(await review.isHidden());
    await external.getByRole('button', {name:'返回导入'}).click();
    await page.unroute(versionsUrl, unavailable);
    const [response] = await Promise.all([page.waitForResponse(runUrl), recover.click()]);
    assert.equal(response.request().method(), 'GET');
    const persisted = await response.json();
    assert.equal(persisted.activeRevision.id, known.activeRevision.id);
    await external.getByText(saved.id, {exact:true}).waitFor();
    await preview.getByText('仅查看工单', {exact:true}).waitFor();
    await preview.getByRole('heading', {name:'工单管理'}).waitFor();
    assert(await download.isDisabled());
    assert.equal(posts.length, beforeRecovery);
    assert(await assist.isHidden());
    await beginClarification();
    await instruction.fill('把标题改成「草稿」');
    await propose.click();
    await review.getByText('草稿', {exact:true}).waitFor();
    beforeRecovery = posts.length;
    await external.getByRole('button', {name:'验收当前确认版本'}).click();
    await external.getByText(/PageSpec blocked/).waitFor();
    assert.equal(await instruction.inputValue(), '把标题改成「草稿」');
    await review.getByText('草稿', {exact:true}).waitFor();
    assert(await external.getByRole('button', {name:'下载确认版本 ZIP'}).isDisabled());
    assert.deepEqual(posts.slice(beforeRecovery), [`/api/page-specs/${saved.id}/check`]);
    await review.getByText(/^历史版本（/).click();
    await simulation.check();
    await instruction.fill('标题改为「历史审阅期间的模拟草稿」');
    await review.getByRole('button', {name:'预览模拟请求'}).click();
    await requestReview.waitFor();
    await review.getByLabel('选择历史版本').selectOption(saved.id);
    assert(await requestReview.isVisible());
    await requestReview.getByRole('button', {name:'取消模拟请求'}).click();
    await requestReview.waitFor({state:'hidden'});
    await simulation.uncheck();
    await review.locator('details').getByText('仅查看工单', {exact:true}).waitFor();
    await instruction.fill('标题改为「待撤回差异」');
    await propose.click();
    await review.getByRole('cell', {name:'待撤回差异', exact:true}).waitFor();
    const beforeHistory = posts.length;
    await review.getByLabel('选择历史版本').selectOption('');
    assert(await review.getByRole('table').isHidden());
    assert(await confirmCopy.isHidden());
    assert.equal(posts.length, beforeHistory);
    assert.deepEqual(await readVersions(), [saved]);
    await beginClarification();
    await review.getByLabel('选择历史版本').selectOption(saved.id);
    await expectNoReference();
    await beginClarification();
    await assistField.selectOption('title');
    await assistValue.fill('切换历史选择后清除');
    await review.getByLabel('选择历史版本').selectOption('');
    assert(await assist.isHidden());
    await beginClarification();
    await assistField.selectOption('title');
    await assistValue.fill('选择历史版本后清除');
    await review.getByLabel('选择历史版本').selectOption(saved.id);
    assert(await assist.isHidden());
    await beginClarification();
    await assistField.selectOption('title');
    await assistValue.fill('恢复版本后不继承');
    const restoreUrl = `${origin}/api/page-specs/${saved.id}/restore`;
    const restoreUnavailable = route => route.fulfill({status:503,json:{error:{message:'temporary restore failure'}}});
    await page.route(restoreUrl, restoreUnavailable);
    const currentBeforeRestoreFailure = await review.getByText('当前确认版', {exact:false}).first().textContent();
    await review.getByRole('button', {name:'恢复为新版本'}).click();
    await external.getByRole('alert').getByText('temporary restore failure').waitFor();
    assert.equal(await review.getByText('当前确认版', {exact:false}).first().textContent(), currentBeforeRestoreFailure);
    assert(await assist.isVisible());
    await page.unroute(restoreUrl, restoreUnavailable);
    const restoredResponse = page.waitForResponse(`${origin}/api/page-specs/${saved.id}/restore`);
    await review.getByRole('button', {name:'恢复为新版本'}).click();
    const restored = await (await restoredResponse).json();
    assert.equal(restored.parentId, saved.id);
    await review.getByText(restored.id, {exact:true}).waitFor();
    assert(await external.getByText(/PageSpec blocked/).isHidden());
    assert(await assist.isHidden());
    await review.getByLabel('选择历史版本').selectOption(saved.id);
    await beginClarification();
    await review.getByText(/本地待补：处理记录标签/).waitFor();
    const restoreAgain = page.waitForResponse(`${origin}/api/page-specs/${saved.id}/restore`);
    await review.getByRole('button', {name:'恢复为新版本'}).click();
    const nextVersion = await (await restoreAgain).json();
    assert.notEqual(nextVersion.id, restored.id);
    await review.getByText(nextVersion.id, {exact:true}).waitFor();
    await expectNoReference();
    await page.clock.install();
    await beginClarification();
    await page.clock.fastForward(300001);
    assert(await review.getByText(/本地待补/).isHidden());
    await expectNoReference();
    console.log('PASS local clarification isolation: ambiguity, cancellation, simulation, failure, history, restore, expiry');
    await beginClarification();
    await instruction.clear();
    const failedGate = async route => route.fulfill({status:201,json:{
      result:'failed',stage:'browser',build:{result:'passed',summary:'构建通过'},
      browser:{result:'failed',summary:'浏览器断言失败'},
    }});
    const fakeRevision = async route => {
      const request = route.request().postDataJSON();
      assert.deepEqual(request.patch, {title:'值班工单'});
      const spec = structuredClone(known.activeRevision.spec);
      spec.page.title = request.patch.title;
      await route.fulfill({status:201,json:{id:'page-spec-ui-child',parentId:'page-spec-ui-parent',spec}});
    };
    await page.route(`${origin}/api/page-specs/*/check`, failedGate);
    await page.route(`${origin}/api/page-specs/*/revisions`, fakeRevision);
    await external.getByRole('button', {name:'验收当前确认版本'}).click();
    const copyRevision = external.locator('form.page-copy-revision');
    await copyRevision.getByLabel('页面标题').fill('值班工单');
    const revisionResponse = page.waitForResponse(response => response.url().includes('/revisions')
      && response.request().method() === 'POST');
    await copyRevision.getByRole('button', {name:'创建文案修正版并重新验收'}).click();
    const revision = await (await revisionResponse).json();
    assert.equal(revision.spec.page.title, '值班工单');
    assert.equal(revision.spec.api.listPath, '/api/tickets');
    await preview.getByRole('heading', {name:'值班工单'}).waitFor();
    await page.unroute(`${origin}/api/page-specs/*/check`, failedGate);
    await page.unroute(`${origin}/api/page-specs/*/revisions`, fakeRevision);
    beforeRecovery = posts.length;
    await page.getByRole('button', {name:'返回内置示例'}).click();
    await page.getByRole('button', {name:'导入外部契约', exact:true}).click();
    await recover.waitFor();
    await capture('ticket-recovery-mobile.png');
    let releaseResponse;
    const held = new Promise(resolve => { releaseResponse = resolve; });
    const delayed = async route => {
      await held;
      try { await route.fulfill({json:persisted}); }
      catch (error) { if (!/closed|interception|already handled/i.test(String(error))) throw error; }
    };
    await page.route(runUrl, delayed);
    await recover.click();
    try {
      await external.getByText('正在读取交付状态…', {exact:true}).waitFor();
      await page.getByRole('button', {name:'返回内置示例'}).click();
      await page.getByRole('button', {name:'导入外部契约', exact:true}).click();
    } finally {
      releaseResponse();
      await page.unroute(runUrl, delayed);
    }
    await recover.waitFor();
    assert(await download.isHidden());
    await page.route(runUrl, route => route.fulfill({status:404,json:{error:{message:'missing'}}}));
    await recover.click();
    await external.getByText('原任务无法继续，请重新导入。', {exact:true}).waitFor();
    assert(await recover.isHidden());
    assert(await contractInput.isVisible());
    assert.equal(posts.length, beforeRecovery);
    await contractInput.setInputFiles(path.join(root, 'examples/tickets/tickets.openapi.json'));
    await mappingInput.setInputFiles(path.join(root, 'examples/tickets/page-mapping.json'));
    await validate.click();
    await generate.click();
    await external.getByRole('button', {name:'保存并验收当前 PageSpec 版本'}).click();
    await external.getByText(/PageSpec blocked/).waitFor();
    assert(posts.slice(beforeRecovery).some(url => /\/page-specs$/.test(url)));
    assert(posts.slice(beforeRecovery).some(url => /\/page-specs\/[^/]+\/check$/.test(url)));
    const switchAssist = assistCases.find(item => item.id === 'A04');
    await beginClarification(switchAssist.opening);
    await assistField.selectOption(switchAssist.field);
    await assistValue.fill(switchAssist.value);
    const beforeTaskSwitch = posts.length;
    const versionsBeforeTaskSwitch = await readVersions();
    await external.getByRole('button', {name:'返回映射'}).click();
    await assist.waitFor({state:'hidden'});
    assert.equal(posts.length, beforeTaskSwitch);
    assert.deepEqual(await readVersions(), versionsBeforeTaskSwitch);
    assert.deepEqual(unexpected, []);
    console.log('PASS ticket recovery and PageSpec gate: reload, source switch, retry, 404, disabled runner stays blocked');
  } finally {
    await browser.close();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; }).finally(stopServer);
