const assert = require('node:assert/strict');
const {once} = require('node:events');
const {createHash} = require('node:crypto');
const {spawn} = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {chromium} = require(process.env.PW_LOCAL || 'playwright');

const root = path.resolve(__dirname, '..');
const checkpoint = require('../runner/checkpoints.cjs');
const db = path.join(process.env.FRONTCRAFT_TEST_ROOT || fs.mkdtempSync(path.join(os.tmpdir(), 'frontcraft-workbench-')), 'runtime.sqlite3');
const apiPort = Number(process.env.FRONTCRAFT_TEST_API_PORT || 5280);
const webPort = Number(process.env.FRONTCRAFT_TEST_WEB_PORT || 5281);
const webOrigin = `http://127.0.0.1:${webPort}`;
const apiOrigin = `http://127.0.0.1:${apiPort}`;
const apiBase = `${webOrigin}/api`;
const children = [];
function start(command, args, options = {}) {
  const child = spawn(command, args, {cwd: options.cwd || root, env: {...process.env, ...(options.env || {})}, stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true});
  child.on('error', error => console.error('child process error', error.message));
  child.stdout.on('data', chunk => process.stdout.write(chunk));
  child.stderr.on('data', chunk => process.stderr.write(chunk));
  children.push(child);
  return child;
}
async function waitFor(url) {
  for (let attempt = 0; attempt < 80; attempt += 1) {
    try { const response = await fetch(url); if (response.status >= 200) return; } catch {}
    await new Promise(resolve => setTimeout(resolve, 150));
  }
  throw new Error(`service did not start: ${url}`);
}
async function main() {
  const python = process.env.PYTHON_EXE || 'D:\\develop\\python\\python.exe';
  const simulated = process.argv.includes('--simulated');
  const apiArgs = simulated ? ['-m', 'tests.workbench_simulation', db, String(apiPort)]
                            : ['-m', 'apps.api', '--db', db, '--port', String(apiPort)];
  const built = process.argv.includes('--built');
  if (built && simulated) throw new Error('--built requires the fixed API');
  if (built) apiArgs.push('--workbench');
  const acceptance = process.argv.includes('--live-fixture');
  const checks = process.argv.includes('--checks');
  if (checks) {
    if (!built || acceptance || !process.env.FRONTCRAFT_NPM_CACHE || !process.env.PW_LOCAL || !process.env.FRONTCRAFT_BROWSER_EVIDENCE) {
      throw new Error('--checks requires --built, FRONTCRAFT_NPM_CACHE, PW_LOCAL and FRONTCRAFT_BROWSER_EVIDENCE');
    }
    apiArgs.push('--build-cache', process.env.FRONTCRAFT_NPM_CACHE, '--browser-cache', process.env.FRONTCRAFT_NPM_CACHE,
      '--playwright-path', process.env.PW_LOCAL, '--browser-evidence', process.env.FRONTCRAFT_BROWSER_EVIDENCE);
  }
  if (acceptance) apiArgs.splice(0, apiArgs.length, '-m', 'tests.workbench_acceptance', db, String(apiPort));
  // Stop owned services before the release runner's outer process deadline.
  if (process.env.FRONTCRAFT_CHECKPOINTS) {
    setTimeout(() => {
      for (const child of children) child.kill();
      console.error('workbench acceptance timeout');
      process.exitCode = 1;
    }, 150000).unref();
  }
  const startApi = () => start(python, apiArgs, {env: {PYTHONIOENCODING: 'utf-8'}});
  let api = startApi();
  start(process.execPath, ['node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', String(webPort), '--strictPort'], {cwd: process.env.FRONTCRAFT_TEST_WORKBENCH || path.join(root, 'apps/workbench'), env: {FRONTCRAFT_API_PORT: String(apiPort)}});
  await waitFor(apiOrigin);
  await waitFor(webOrigin);
  const chrome = process.env.FRONTCRAFT_CHROME ? {executablePath: process.env.FRONTCRAFT_CHROME} : {channel: 'chrome'};
  const browser = await chromium.launch({...chrome, headless: true, chromiumSandbox: true});
  const context = await browser.newContext({viewport: {width: 1440, height: 1000}, locale: 'zh-CN'});
  const page = await context.newPage();
  page.setDefaultTimeout(8000);
  const errors = [];
  context.on('request', request => {
    if (!['fetch', 'eventsource'].includes(request.resourceType())) return;
    if (!request.url().startsWith(`${new URL(request.frame().url()).origin}/api/`)) {
      errors.push(`Unexpected API address: ${request.url()}`);
    }
  });
  page.on('pageerror', error => errors.push(error.message));
  let rejectedEditUrl;
  let interruptedUrl;
  let offlineSnapshotUrl;
  page.on('console', message => {
    if (message.type() !== 'error') return;
    if (rejectedEditUrl && message.location().url === rejectedEditUrl &&
        message.text() === 'Failed to load resource: the server responded with a status of 400 (Bad Request)') return;
    if (offlineSnapshotUrl && message.location().url === offlineSnapshotUrl &&
        message.text() === 'Failed to load resource: the server responded with a status of 502 (Bad Gateway)') return;
    if (interruptedUrl && message.location().url === interruptedUrl &&
        /^Failed to load resource: net::ERR_CONNECTION_(RESET|REFUSED|CLOSED)$/.test(message.text())) return;
    errors.push(`${message.location().url}: ${message.text()}`);
  });
  try {
    if (acceptance) {
      await page.goto(apiOrigin);
      const startLive = page.getByRole('button', {name: '真实验收'});
      const dialog = page.getByRole('dialog', {name: '预览单次付费请求'});
      await page.getByLabel('需求描述').fill('不要发送此内容');
      await startLive.click();
      await dialog.waitFor();
      assert.match(await dialog.innerText(), /逐条核对文档详情/);
      assert.doesNotMatch(await dialog.innerText(), /不要发送此内容|模拟已用/);
      await dialog.getByRole('button', {name: '取消'}).click();
      await startLive.click();
      const proceed = dialog.getByRole('button', {name: '转到终端确认'});
      await proceed.click();
      await page.getByRole('status').filter({hasText: '终端'}).waitFor();
      await page.getByText('3 events', {exact: true}).waitFor();
      assert.match(await page.locator('.tool-trace').textContent(), /模型推荐 A/);
      const targetRun = await page.locator('.status-card small').innerText();
      const resume = page.getByRole('button', {name: '继续真实验收'});
      const requests = [];
      page.on('request', request => { if (request.method() === 'POST') requests.push(request.url()); });
      await page.evaluate(() => localStorage.removeItem('frontcraft:last-run-id'));
      await page.reload();
      await page.getByLabel('需求描述').fill('空白页新草稿');
      await resume.click();
      await page.getByText('3 events', {exact: true}).waitFor();
      assert.equal(await page.getByLabel('需求描述').inputValue(), '空白页新草稿');
      assert.equal(await page.locator('.status-card small').innerText(), targetRun);
      assert.equal(await page.evaluate(() => localStorage.getItem('frontcraft:last-run-id')), targetRun);
      assert.deepEqual(requests, []);
      assert.equal(await resume.count(), 0);
      await page.locator('.candidate').first().getByRole('button', {name: '选择此方案'}).click();
      await page.getByText('5 events', {exact: true}).waitFor();
      assert.match(await page.locator('.execution-status').innerText(), /真实模型\s*1 次/);
      await page.getByRole('button', {name: '开始设计'}).click();
      await page.getByText('3 events', {exact: true}).waitFor();
      assert.notEqual(await page.locator('.status-card small').innerText(), targetRun);
      await page.getByLabel('需求描述').fill('未提交的本地草稿');
      const previousRun = await page.locator('.status-card small').innerText();
      requests.length = 0;
      await page.route(`**/runs/${targetRun}/events?after=0`, route => route.fulfill({
        contentType: 'text/event-stream', body: '',
      }), {times: 1});
      await resume.click();
      await page.getByRole('alert').filter({hasText: '任务时间线不完整'}).waitFor();
      assert.equal(await page.locator('.status-card small').innerText(), previousRun);
      assert.equal(await page.evaluate(() => localStorage.getItem('frontcraft:last-run-id')), previousRun);
      await page.getByText('3 events', {exact: true}).waitFor();
      await page.route('**/api/model/status', async route => {
        const response = await route.fetch();
        const status = await response.json();
        status.live.canContinue = false;
        await route.fulfill({response, json: status});
      }, {times: 1});
      await resume.click();
      await page.getByText('5 events', {exact: true}).waitFor();
      assert.equal(await page.getByLabel('需求描述').inputValue(), '未提交的本地草稿');
      assert.equal(await page.locator('.status-card small').innerText(), targetRun);
      await page.locator('#requirement:enabled').waitFor();
      assert.ok(await page.getByRole('button', {name: '应用修改'}).isDisabled());
      await page.reload();
      await page.getByText('5 events', {exact: true}).waitFor();
      assert.deepEqual(requests, []);
      await page.setViewportSize({width: 390, height: 844});
      await page.getByRole('button', {name: '应用修改'}).click();
      await dialog.waitFor();
      assert.match(await dialog.innerText(), /保留当前筛选和选中项/);
      assert.equal(await dialog.evaluate(node => node.scrollWidth - node.clientWidth), 0);
      if (process.env.LIVE_SCREENSHOT) await page.screenshot({path: process.env.LIVE_SCREENSHOT});
      await proceed.click();
      await page.getByRole('status').filter({hasText: '终端'}).waitFor();
      await page.getByText('6 events', {exact: true}).waitFor();
      await page.reload();
      await page.getByText('6 events', {exact: true}).waitFor();
      const usage = await page.locator('.execution-status').innerText();
      assert.match(usage, /真实模型\s*2 次/);
      assert.match(usage, /0.000560/);
      assert.doesNotMatch(usage, /模拟/);
      assert.equal(await startLive.count(), 0);
      await page.evaluate(() => localStorage.removeItem('frontcraft:last-run-id'));
      requests.length = 0;
      await page.reload();
      const viewRecord = page.getByRole('button', {name: '查看验收记录'});
      await viewRecord.waitFor();
      await page.route('**/api/model/status', route => route.fulfill({status: 200, body: 'invalid JSON'}), {times: 1});
      await viewRecord.click();
      await page.getByText('6 events', {exact: true}).waitFor();
      assert.match(await page.getByRole('alert').innerText(), /无法读取模型状态/);
      await page.reload();
      await page.getByText('6 events', {exact: true}).waitFor();
      assert.equal(await page.getByRole('alert').count(), 0);
      assert.equal(await page.locator('.status-card small').innerText(), targetRun);
      assert.deepEqual(requests, []);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
      assert.deepEqual(errors, []);
      console.log(JSON.stringify({passed: true, mode: 'live-fixture', cloudCalls: 0, mobileOverflow: 0}));
      return;
    }
    if (built) {
      const hosted = await context.newPage();
      hosted.setDefaultTimeout(8000);
      hosted.on('pageerror', error => errors.push(error.message));
      hosted.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
      await hosted.goto(apiOrigin);
      await hosted.getByRole('button', {name: '开始设计'}).click();
      await hosted.getByText('3 events', {exact: true}).waitFor();
      await hosted.locator('.candidate').filter({hasText: 'B · 列表分栏'}).getByRole('button', {name: '选择此方案'}).click();
      await hosted.getByText('5 events', {exact: true}).waitFor();
      await hosted.reload();
      await hosted.getByText('5 events', {exact: true}).waitFor();
      assert.equal(await hosted.locator('.active-card h2').innerText(), 'B · 列表分栏');
      assert.equal(await hosted.getByRole('button', {name: '真实验收'}).count(), 0);
      const dialog = hosted.getByRole('dialog', {name: '确认单次演练'});
      const reviewButton = hosted.getByRole('button', {name: '审批演练'});
      await reviewButton.click();
      await dialog.waitFor();
      assert.match(await dialog.innerText(), /deepseek-flash/);
      assert.match(await dialog.innerText(), /设计一个知识库文档管理页面/);
      assert.match(await dialog.innerText(), /0.018432/);
      await dialog.getByRole('button', {name: '取消'}).click();
      await dialog.waitFor({state: 'hidden'});
      assert.equal(await hosted.locator('.mode-pill').innerText(), '固定响应模式');
      await reviewButton.click();
      await dialog.getByRole('button', {name: '仅确认本次'}).click();
      await hosted.getByText('3 events', {exact: true}).waitFor();
      await hosted.locator('.candidate').filter({hasText: 'B · 列表分栏'}).getByRole('button', {name: '选择此方案'}).click();
      await hosted.getByText('5 events', {exact: true}).waitFor();
      assert.equal(await hosted.locator('.mode-pill').innerText(), '离线审批演练');
      const checkReview = async expected => {
        const status = await hosted.locator('.execution-status').innerText();
        assert.match(status, /真实模型\s*0 次/);
        assert.match(status, new RegExp('演练调用\\s*' + expected + ' / 5 次'));
        assert.ok(status.includes((expected * 0.000118).toFixed(6)));
      };
      await checkReview(1);
      const apply = hosted.getByRole('button', {name: '应用修改'});
      await apply.click();
      await dialog.waitFor();
      assert.match(await dialog.innerText(), /让失败原因更醒目/);
      await hosted.keyboard.press('Escape');
      await dialog.waitFor({state: 'hidden'});
      await checkReview(1);
      await apply.click();
      await dialog.getByRole('button', {name: '仅确认本次'}).click();
      await hosted.getByText('6 events', {exact: true}).waitFor();
      await hosted.getByRole('button', {name: '回退上一版'}).click();
      await hosted.getByText('7 events', {exact: true}).waitFor();
      await hosted.reload();
      await hosted.getByText('7 events', {exact: true}).waitFor();
      await checkReview(2);
      await hosted.setViewportSize({width: 390, height: 844});
      await apply.click();
      await dialog.waitFor();
      assert.equal(await dialog.locator('.cancel').evaluate(node => {
        const text = document.createRange();
        text.selectNodeContents(node);
        return text.getClientRects().length;
      }), 1);
      if (process.env.REVIEW_SCREENSHOT) await hosted.screenshot({path: process.env.REVIEW_SCREENSHOT});
      assert.equal(await dialog.evaluate(node => node.scrollWidth - node.clientWidth), 0);
      assert.equal(await hosted.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
      const dismissed = hosted.waitForResponse(response => response.url().endsWith('/api/model/dismiss'));
      await dialog.getByRole('button', {name: '取消'}).click();
      assert.deepEqual(await (await dismissed).json(), {dismissed: true});
      await hosted.close();
    }
    await page.goto(webOrigin);
    await page.getByRole('button', {name: '开始设计'}).click();
    await page.getByText('B · 列表分栏').waitFor();
    await page.getByText('A · 表格抽屉').waitFor();
    assert.deepEqual(await page.locator('.candidate h3').allTextContents(), ['B · 列表分栏', 'A · 表格抽屉']);
    assert.equal(await page.locator('.step-state').innerText(), '需要你的决定');
    await page.getByText('3 events', {exact: true}).waitFor();
    assert.equal(await page.locator('.event-count').innerText(), '3 events');
    await page.locator('.candidate').filter({hasText: 'B · 列表分栏'}).getByRole('button', {name: '选择此方案'}).click();
    await page.getByText('已完成', {exact: true}).waitFor();
    assert.equal(await page.locator('.active-card h2').innerText(), 'B · 列表分栏');
    assert.equal(await page.locator('.event-count').innerText(), '5 events');
    const verifyOfflineStatus = async (calls = 1) => {
      const status = await page.locator('.execution-status').innerText();
      assert.equal(await page.locator('.mode-pill').innerText(), simulated ? '模拟模型模式' : '固定响应模式');
      assert.match(status, /真实模型\s*0 次/);
      if (simulated) {
        assert.match(status, new RegExp(`模拟调用\\s*${calls} 次`));
        assert.match(status, new RegExp(`模拟用量\\s*${calls * 31} 输入 / ${calls * 7} 输出`));
      } else {
        assert.doesNotMatch(status, /模拟调用|模拟用量/);
      }
      assert.match(status, /构建\s*未执行/);
      assert.match(status, /浏览器检查\s*未执行/);
    };
    await verifyOfflineStatus();
    const completedRunId = await page.locator('.status-card small').innerText();
    if (simulated) {
      await page.getByLabel('状态筛选').selectOption('FAILED');
      await page.getByRole('button', {name: '下一页'}).click();
      await page.locator('.preview-row').nth(1).click();
      const selectedId = await page.locator('.preview-id').innerText();
      rejectedEditUrl = `${apiBase}/runs/${completedRunId}/revisions`;
      const rejection = page.waitForResponse(response => response.url() === rejectedEditUrl && response.request().method() === 'POST');
      await page.getByLabel('修改要求').fill('删除所有文档');
      await page.getByRole('button', {name: '应用修改'}).click();
      assert.equal((await rejection).status(), 400);
      await page.getByText('6 events', {exact: true}).waitFor();
      assert.match(await page.getByRole('alert').innerText(), /超出可用工具/);
      assert.equal(await page.locator('.active-badge').innerText(), '版本 1');
      assert.equal(await page.locator('.timeline small').last().innerText(), '#6 · simulation.rejected');
      assert.equal(await page.getByLabel('状态筛选').inputValue(), 'FAILED');
      assert.equal(await page.locator('.page-number').innerText(), '2 / 2');
      assert.equal(await page.locator('.preview-id').innerText(), selectedId);
      assert.equal(await page.getByLabel('修改要求').inputValue(), '删除所有文档');
      await verifyOfflineStatus(2);
      rejectedEditUrl = undefined;
    }
    await page.reload();
    await page.getByText('已完成', {exact: true}).waitFor();
    assert.equal(await page.locator('.status-card small').innerText(), completedRunId);
    assert.equal(await page.locator('.active-card h2').innerText(), 'B · 列表分栏');
    assert.equal(await page.locator('.event-count').innerText(), simulated ? '6 events' : '5 events');
    await verifyOfflineStatus(simulated ? 2 : 1);
    checkpoint('T03', {runId: completedRunId, choice: 'B', restored: true, browserVersion: browser.version()});
    const connected = () => page.waitForResponse(response => {
      const url = new URL(response.url());
      return url.pathname.endsWith('/events') && url.searchParams.get('follow') === '1'
        && url.searchParams.get('after') === '3' && response.status() === 200;
    });
    const firstStream = connected();
    await page.getByRole('button', {name: '开始设计'}).click();
    const firstSubscription = await firstStream;
    const waitingId = await page.locator('.status-card small').innerText();
    assert.notEqual(waitingId, completedRunId);
    const runUrl = `${apiBase}/runs/${waitingId}`;
    const before = await (await fetch(runUrl)).json();
    assert.equal(before.status, 'waiting_decision');
    const denied = await fetch(runUrl, {headers: {Origin: apiOrigin}});
    assert.equal(denied.status, 403);
    assert.equal(denied.headers.get('access-control-allow-origin'), null);
    const allowed = await fetch(runUrl, {headers: {Origin: webOrigin}});
    assert.equal(allowed.status, 200);
    assert.equal(allowed.headers.get('access-control-allow-origin'), null);
    assert.equal(firstSubscription.headers()['access-control-allow-origin'], undefined);
    const draft = '保留筛选和选中项，突出失败原因';
    await page.locator('#requirement').fill(draft);
    const resumed = connected();
    interruptedUrl = firstSubscription.url();
    // Keep the API offline through one snapshot retry, even on fast machines.
    offlineSnapshotUrl = runUrl;
    const retryFailed = page.waitForResponse(response => response.url() === runUrl && response.status() === 502);
    const stopped = once(api, 'exit');
    api.kill();
    await stopped;
    await retryFailed;
    assert.equal(await page.evaluate(() => localStorage.getItem('frontcraft:last-run-id')), waitingId);
    api = startApi();
    await waitFor(apiOrigin);
    offlineSnapshotUrl = undefined;
    await resumed;
    interruptedUrl = undefined;
    assert.deepEqual(await (await fetch(runUrl)).json(), before);
    assert.equal(await page.locator('#requirement').inputValue(), draft);
    assert.equal(await page.locator('.step-state').innerText(), '需要你的决定');
    assert.deepEqual(await page.locator('.candidate h3').allTextContents(), ['B · 列表分栏', 'A · 表格抽屉']);
    const submitB = () => fetch(`${runUrl}/decisions`, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({decisionId: 'layout-choice', version: 1, choice: 'B'}),
    });
    assert.equal((await submitB()).status, 200);
    assert.equal((await submitB()).status, 409);
    await page.getByText('已完成', {exact: true}).waitFor();
    assert.equal(await page.locator('.status-card small').innerText(), waitingId);
    assert.equal(await page.locator('.active-card h2').innerText(), 'B · 列表分栏');
    assert.deepEqual(await page.locator('.timeline small').allTextContents(), [
      '#1 · run.created', '#2 · candidates.ready', '#3 · decision.waiting',
      '#4 · decision.accepted', '#5 · run.completed',
    ]);
    assert.equal(await page.locator('#requirement').inputValue(), draft);
    const offline = once(api, 'exit');
    api.kill();
    await offline;
    offlineSnapshotUrl = runUrl;
    await page.reload();
    await page.getByText('正在重新连接…', {exact: true}).waitFor();
    assert.equal(await page.evaluate(() => localStorage.getItem('frontcraft:last-run-id')), waitingId);
    api = startApi();
    await waitFor(apiOrigin);
    await page.getByText('已完成', {exact: true}).waitFor();
    offlineSnapshotUrl = undefined;
    assert.equal(await page.locator('.status-card small').innerText(), waitingId);
    await page.getByText('5 events', {exact: true}).waitFor();
    checkpoint('T10', {runId: waitingId, resumedAfter: 3, events: 5, duplicateDecision: 409});
    const trace = page.locator('.tool-trace');
    assert.equal(await trace.count(), 1);
    await trace.first().locator('summary').click();
    assert.deepEqual(await trace.first().locator('code').allTextContents(), ['inspect_contract', 'propose_variants']);
    assert.match(await trace.first().innerText(), /listDocuments/);
    assert.match(await trace.first().innerText(), /getDocument/);
    const preview = page.locator('.revision-preview');
    await preview.getByLabel('状态筛选').selectOption('FAILED');
    await preview.getByRole('button', {name: '下一页'}).click();
    const secondRow = preview.locator('.preview-row').nth(1);
    await preview.getByLabel('状态筛选').focus();
    await page.keyboard.press('Tab');
    assert.equal(await preview.locator('.preview-row').first().evaluate(node => node === document.activeElement), true,
      'Tab from status filter should reach the first document button');
    await page.keyboard.press('Tab');
    assert.equal(await secondRow.evaluate(node => node === document.activeElement), true,
      'The second document button should be reachable in tab order');
    await page.keyboard.press('Enter');
    const selectedId = await preview.locator('.preview-id').innerText();
    assert.equal(await secondRow.getAttribute('aria-pressed'), 'true');
    assert.deepEqual(await secondRow.evaluate(node => ({
      style: getComputedStyle(node).outlineStyle,
      width: getComputedStyle(node).outlineWidth,
    })), {style: 'solid', width: '3px'}, 'Keyboard focus should have a visible high-contrast outline');
    const reason = preview.locator('.failure-reason');
    const reasonStyle = () => reason.evaluate(node => getComputedStyle(node).borderLeftWidth);
    const checkSelection = async () => {
      assert.equal(await preview.getByLabel('状态筛选').inputValue(), 'FAILED');
      assert.equal(await preview.locator('.page-number').innerText(), '2 / 2');
      assert.equal(await preview.locator('.preview-id').innerText(), selectedId);
      assert.equal(await secondRow.getAttribute('aria-pressed'), 'true');
    };
    await checkSelection();
    assert.equal(await reasonStyle(), '1px');
    await preview.getByLabel('修改要求').fill('突出失败原因');
    await preview.getByRole('button', {name: '应用修改'}).click();
    await page.getByText('6 events', {exact: true}).waitFor();
    await preview.locator('.failure-reason.emphasized').waitFor();
    await checkSelection();
    assert.equal(await reasonStyle(), '4px');
    await trace.nth(1).locator('summary').click();
    assert.equal(await trace.nth(1).locator('code').innerText(), 'render_revision');
    assert.match(await trace.nth(1).innerText(), /detail\/emphasizeFailure/);
    await preview.getByText('查看源码差异', {exact: true}).click();
    assert.match(await preview.locator('pre').innerText(), /\+\.failure-reason\.emphasized/);
    await preview.getByText('查看源码差异', {exact: true}).click();
    if (process.env.PREVIEW_SCREENSHOT) await preview.screenshot({path: process.env.PREVIEW_SCREENSHOT});
    await preview.getByRole('button', {name: '回退上一版'}).click();
    await page.getByText('7 events', {exact: true}).waitFor();
    await checkSelection();
    assert.equal(await reasonStyle(), '1px');
    await page.reload();
    await page.getByText('7 events', {exact: true}).waitFor();
    assert.equal(await trace.count(), 2);
    await verifyOfflineStatus(2);
    assert.equal(await reasonStyle(), '1px');
    checkpoint('T07', {runId: waitingId, status: 'FAILED', page: 2, selectedId, diff: true, border: ['1px', '4px', '1px']});
    await page.setViewportSize({width: 390, height: 844});
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
    await preview.getByLabel('名称搜索').fill('接入');
    await preview.getByLabel('状态筛选').selectOption('FAILED');
    await preview.getByRole('button', {name: /^接入规范/}).click();
    const drawer = preview.getByRole('dialog', {name: '文档详情'});
    await drawer.getByText('格式无法识别').waitFor();
    assert.equal(await drawer.evaluate(node => node.scrollWidth - node.clientWidth), 0);
    await drawer.getByRole('button', {name: '关闭详情'}).click();
    await drawer.waitFor({state: 'hidden'});
    await preview.getByRole('button', {name: '应用修改'}).click();
    await page.getByText('8 events', {exact: true}).waitFor();
    assert.equal(await preview.getByLabel('名称搜索').inputValue(), '接入');
    await preview.getByRole('button', {name: /^接入规范/}).click();
    await drawer.locator('.failure-reason.emphasized').waitFor();
    assert.equal(await drawer.locator('.preview-id').innerText(), '文档 ID　doc-017');
    await page.keyboard.press('Escape');
    await drawer.waitFor({state: 'hidden'});
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
    if (!simulated) {
      const current = await (await fetch(`${apiBase}/runs/${waitingId}`)).json();
      if (process.env.FRONTCRAFT_CHECKPOINTS) {
        assert.deepEqual(current.execution, {modelCalls: 0, checks: {build: 'not_run', browser: 'not_run'}});
      }
      const trigger = page.getByRole('button', {name: '执行浏览器检查'});
      const exportTrigger = page.getByRole('button', {name: '导出已验证 ZIP'});
      assert.ok(await trigger.isDisabled());
      assert.ok(await exportTrigger.isDisabled());
      const revision = `${apiBase}/revisions/${current.activeRevision.id}`;
      const report = await fetch(`${revision}/build`, {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}',
      });
      assert.equal(report.status, 201);
      const build = await report.json();
      assert.equal(build.result, checks ? 'passed' : 'blocked');
      await page.reload();
      await page.getByText('9 events', {exact: true}).waitFor();
      if (checks) {
        assert.match(await page.locator('.execution-status').innerText(), /构建\s*通过/);
        assert.ok(await exportTrigger.isEnabled());
        const downloadEvent = page.waitForEvent('download');
        const exportResponse = page.waitForResponse(response => response.url().endsWith(`/runs/${waitingId}/export`));
        await exportTrigger.click();
        const [download, exported] = await Promise.all([downloadEvent, exportResponse]);
        assert.equal(exported.status(), 200);
        assert.equal(exported.headers()['content-type'], 'application/zip');
        assert.equal(download.suggestedFilename(), 'frontcraft-documents-b-split.zip');
        assert.equal(await download.failure(), null);
        if (process.env.FRONTCRAFT_EXPORT_OUTPUT) await download.saveAs(process.env.FRONTCRAFT_EXPORT_OUTPUT);
        const checked = page.waitForResponse(response => response.url().endsWith(`/revisions/${current.activeRevision.id}/browser`), {timeout: 180000});
        await trigger.click();
        const browserReport = await (await checked).json();
        assert.equal(browserReport.result, 'passed', browserReport.summary);
        assert.equal(browserReport.buildCheckId, build.id);
        assert.deepEqual(browserReport.viewports.map(viewport => viewport.overflow), [0, 0, 0, 0, 0, 0]);
        assert.equal(browserReport.evidence.length, 6);
        for (const evidence of browserReport.evidence) {
          assert.match(evidence.path, /^[a-f0-9]{32}\/\d+\.png$/);
          const screenshot = fs.readFileSync(path.join(process.env.FRONTCRAFT_BROWSER_EVIDENCE, evidence.path));
          assert.equal(createHash('sha256').update(screenshot).digest('hex'), evidence.sha256);
        }
        assert.deepEqual(await (await fetch(`${apiBase}/browser-checks/${browserReport.id}`)).json(), browserReport);
        await page.getByText('10 events', {exact: true}).waitFor();
        await page.reload();
        await page.getByText('10 events', {exact: true}).waitFor();
        assert.match(await page.locator('.execution-status').innerText(), /浏览器检查\s*通过/);
        assert.match(await page.locator('.timeline').innerText(), /T06\/T08 浏览器检查通过/);
      } else {
        assert.equal(build.stage, 'disabled');
        assert.ok(await trigger.isDisabled());
        assert.ok(await exportTrigger.isDisabled());
        assert.match(await page.locator('.execution-status').innerText(), /构建\s*阻塞/);
        assert.match(await page.locator('.timeline').innerText(), /隔离运行器未启用/);
      }
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
    }
    await page.getByRole('button', {name: '开始设计'}).click();
    await page.getByText('3 events', {exact: true}).waitFor();
    const pendingId = await page.locator('.status-card small').innerText();
    const observer = await context.newPage();
    observer.on('pageerror', error => errors.push(error.message));
    observer.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
    observer.setDefaultTimeout(8000);
    const observing = observer.waitForResponse(response => response.url().includes(`/runs/${pendingId}/events?after=3&follow=1`));
    await observer.goto(page.url());
    await observing;
    await page.getByRole('button', {name: '取消任务'}).click();
    for (const tab of [page, observer]) {
      await tab.getByText('4 events', {exact: true}).waitFor();
      await tab.locator('.status-card strong').filter({hasText: '已取消'}).waitFor();
      assert.equal(await tab.locator('.candidate').count(), 2);
      assert.equal(await tab.getByRole('button', {name: '选择此方案'}).count(), 0);
    }
    await observer.close();
    await page.reload();
    await page.getByText('4 events', {exact: true}).waitFor();
    assert.equal(await page.locator('.status-card small').innerText(), pendingId);
    assert.equal(await page.locator('.status-card strong').innerText(), '已取消');
    await verifyOfflineStatus();
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
    assert.deepEqual(errors, []);
    if (!simulated && !checks) checkpoint('T13', {mode: 'fixed', modelCalls: 0, initialChecks: 'not_run', disabledBuild: 'blocked'});
    console.log(JSON.stringify({passed: true, built, browserChecks: checks, mode: simulated ? 'simulated' : 'fixed', flow: 'start -> candidates -> choose B -> timeline -> reload restore -> new task -> API restart -> resume SSE -> external B -> reject duplicate -> offline reload -> restore -> filter -> page 2 -> edit -> diff -> rollback -> reload -> mobile drawer -> two-tab cancel -> reload', mobileOverflow: 0}, null, 2));
  } finally {
    await context.close();
    await browser.close();
    for (const child of children) child.kill();
  }
}
main().catch(error => { console.error(error); for (const child of children) child.kill(); process.exitCode = 1; });
