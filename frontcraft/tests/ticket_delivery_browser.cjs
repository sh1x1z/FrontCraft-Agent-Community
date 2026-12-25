const assert = require('node:assert/strict');
const path = require('node:path');
const {chromium} = require(process.env.PW_LOCAL || 'playwright');
const {readFileSync, writeFileSync} = require('node:fs');

const fixtures = path.join(__dirname, '../examples/tickets');
const filename = 'frontcraft-tickets-b-split.zip';
const [origin, output, phase, stateFile] = process.argv.slice(2);
const documentPath = path.join(fixtures, 'tickets.openapi.json');
const mappingPath = path.join(fixtures, 'page-mapping.json');

async function main() {
  const configured = process.env.FRONTCRAFT_CHROME;
  let browser;
  try {
    browser = await chromium.launch({...(configured ? {executablePath: configured} : {channel: 'chrome'}),
      headless: true, chromiumSandbox: true});
  } catch (error) {
    process.stdout.write(JSON.stringify({result:'blocked', stage:'chrome', reason:String(error)}) + '\n');
    process.exitCode = 2;
    return;
  }
  try {
    assert(['prepare', 'resume'].includes(phase) && stateFile, 'Run with runner.ticket_delivery_acceptance');
    const persisted = phase === 'resume' ? JSON.parse(readFileSync(stateFile, 'utf8')) : null;
    const context = await browser.newContext({viewport:{width:1440,height:1000}, locale:'zh-CN', storageState:persisted?.browser});
    const page = await context.newPage();
    page.setDefaultTimeout(6000);
    const errors = [];
    const writes = [];
    const modelSubmissions = [];
    page.on('request', request => {
      if (request.method() === 'POST') writes.push(request.url());
      if (request.method() === 'POST' && new URL(request.url()).pathname.endsWith('/ticket-model/submit')) {
        modelSubmissions.push(request.url());
      }
    });
    page.on('pageerror', error => errors.push(error.message));
    await context.route('**/*', route => {
      const url = new URL(route.request().url());
      if (url.origin === origin) return route.continue();
      errors.push(`Unexpected network request: ${url.href}`);
      return route.abort();
    });
    async function generate(input) {
      await page.getByLabel('OpenAPI JSON').setInputFiles(input);
      await page.getByLabel('映射 JSON').setInputFiles(mappingPath);
      await page.getByRole('button', {name:'校验映射', exact:true}).click();
      const response = page.waitForResponse(value => value.request().method() === 'POST' && new URL(value.url()).pathname.endsWith('/decisions'));
      await page.getByRole('button', {name:'确认并生成 B 预览'}).click();
      assert.equal((await response).status(), 200);
      return (await response).json();
    }
    await page.goto(origin);
    await page.getByRole('button', {name:'导入外部契约'}).click();
    const build = page.getByRole('button', {name:'开始隔离构建'});
    const download = page.getByRole('button', {name:'下载已验证 ZIP'});
    const restore = page.getByRole('button', {name:'恢复交付', exact:true});
    async function downloadArchive(destination) {
      const [archive] = await Promise.all([page.waitForEvent('download'), download.click()]);
      assert.equal(archive.suggestedFilename(), filename);
      await archive.saveAs(destination);
    }
    if (phase === 'prepare') {
      const known = await generate(documentPath);
      await page.getByRole('status').filter({hasText:'真实模型模式尚未启用并保持阻断'}).waitFor();
      const liveAttempt = await page.request.post(`${origin}/api/runs/${known.id}/ticket-model/preview`,
        {data:{requirement:'标题改为「演练」',mode:'live'}});
      assert.equal(liveAttempt.status(), 400);
      await page.getByLabel('模型模拟（本地替身，不联网、不计费）').check();
      await page.getByLabel('文案需求').fill('标题改为「演练」');
      const previewResponse = page.waitForResponse(value =>
        new URL(value.url()).pathname.endsWith('/ticket-model/preview'));
      await page.getByRole('button', {name:'预览模拟请求'}).click();
      const modelPreview = await previewResponse;
      assert.equal(modelPreview.status(), 201);
      const reviewed = await modelPreview.json();
      assert.equal(reviewed.mode, 'simulated');
      assert(!JSON.stringify(reviewed.payload).includes('pendingField'));
      await page.getByRole('heading', {name:'模拟请求审阅 · 未执行'}).waitFor();
      const dismissResponse = page.waitForResponse(value =>
        new URL(value.url()).pathname.endsWith('/ticket-model/dismiss'));
      await page.getByRole('button', {name:'取消模拟请求'}).click();
      assert.equal((await dismissResponse).status(), 200);
      assert.deepEqual(modelSubmissions, []);
      await build.waitFor();
      assert(await download.isDisabled());
      const early = await page.request.post(`${origin}/api/runs/${known.id}/ticket-export`, {data:{}});
      assert.equal(early.status(), 409);
      const buildUrl = `/api/revisions/${known.activeRevision.id}/ticket-build`;
      const [response] = await Promise.all([
        page.waitForResponse(value => new URL(value.url()).pathname === buildUrl, {timeout:150000}), build.click(),
      ]);
      assert.equal(response.status(), 201);
      const approvedBuild = await response.json();
      if (approvedBuild.result === 'blocked') {
        process.stdout.write(JSON.stringify({result:'blocked', stage:approvedBuild.stage, reason:approvedBuild.summary}) + '\n');
        process.exitCode = 2;
        return;
      }
      assert.equal(approvedBuild.result, 'passed', JSON.stringify(approvedBuild));
      await downloadArchive(path.join(output, filename));
      await page.screenshot({path:path.join(output, 'workbench-ticket.png'), fullPage:true});
      writeFileSync(stateFile, JSON.stringify({browser:await context.storageState(), known, approvedBuild}));
      assert.deepEqual(errors, []);
      process.stdout.write(JSON.stringify({result:'passed', projectHash:approvedBuild.projectHash,
        buildCheck:approvedBuild.id, beforeBuild:'rejected'}) + '\n');
      return;
    }

    const {known, approvedBuild} = persisted;
    const runUrl = `${origin}/api/runs/${known.id}`;
    const exportUrl = `/api/runs/${known.id}/ticket-export`;
    assert(await download.isHidden());
    await page.setViewportSize({width:390,height:844});
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.screenshot({path:path.join(output, 'workbench-recovery-mobile.png'), fullPage:true});
    for (const result of ['failed', 'blocked']) {
      const report = route => route.fulfill({json:{...known, ticketDelivery:{...known.ticketDelivery,
        build:{...approvedBuild,result,summary:`rehearsal ${result}`}}}});
      await page.route(runUrl, report);
      await restore.click();
      await page.getByText(`rehearsal ${result}`, {exact:true}).waitFor();
      assert(await download.isDisabled());
      await page.getByRole('button', {name:'重试隔离构建'}).waitFor();
      await page.getByRole('button', {name:'返回导入'}).click();
      await page.unroute(runUrl, report);
    }
    const [snapshot] = await Promise.all([page.waitForResponse(runUrl), restore.click()]);
    assert.equal(snapshot.request().method(), 'GET');
    const resumed = await snapshot.json();
    assert.equal(resumed.activeRevision.id, known.activeRevision.id);
    assert.equal(resumed.ticketDelivery.build.id, approvedBuild.id);
    assert.deepEqual(writes, []);
    const resumedArchive = path.join(output, 'restored-ticket.zip');
    await downloadArchive(resumedArchive);
    assert.deepEqual(readFileSync(resumedArchive), readFileSync(path.join(output, filename)));
    assert.deepEqual(writes, [origin + exportUrl]);
    const originalRevision = await (await page.request.get(`${origin}/api/revisions/${known.activeRevision.id}`)).json();
    assert.deepEqual(originalRevision.buildChecks.map(check => check.id), [approvedBuild.id]);

    // Hold an old restore while a second tab obtains a new trusted run. A 404 must not clear the new pointer.
    const secondTab = await context.newPage();
    const key = 'frontcraft-recent-ticket-run';
    await secondTab.goto(origin);
    await secondTab.getByRole('button', {name:'导入外部契约'}).click();
    let releaseOldResponse;
    const hold = new Promise(resolve => { releaseOldResponse = resolve; });
    let enteredOldRequest;
    const entered = new Promise(resolve => { enteredOldRequest = resolve; });
    const slowMissing = async route => {
      enteredOldRequest();
      await hold;
      await route.fulfill({status:404,json:{error:{message:'stale rehearsal'}}});
    };
    await page.getByRole('button', {name:'返回导入'}).click();
    await page.route(runUrl, slowMissing);
    await restore.click();
    try {
      await Promise.race([entered, page.getByText('正在读取交付状态…').waitFor()]);
      await secondTab.getByLabel('OpenAPI JSON').setInputFiles(documentPath);
      await secondTab.getByLabel('映射 JSON').setInputFiles(mappingPath);
      await secondTab.getByRole('button', {name:'校验映射', exact:true}).click();
      const [decision] = await Promise.all([
        secondTab.waitForResponse(value => value.url().endsWith('/decisions')),
        secondTab.getByRole('button', {name:'确认并生成 B 预览'}).click(),
      ]);
      assert.equal(decision.status(), 200);
      const newer = await decision.json();
      await secondTab.waitForFunction(([storageKey, expected]) => localStorage.getItem(storageKey) === expected, [key, newer.id]);
      assert.notEqual(newer.id, known.id);
      releaseOldResponse();
      await page.getByText('原任务无法继续，请重新导入。', {exact:true}).waitFor();
      assert.equal(await page.evaluate(storageKey => localStorage.getItem(storageKey), key), newer.id);
      await secondTab.close();
    } finally {
      releaseOldResponse();
      await page.unroute(runUrl, slowMissing);
    }
    // Use the originally verified run again to exercise a real stale-version rejection below.
    await page.evaluate(([storageKey, id]) => localStorage.setItem(storageKey, id), [key, known.id]);
    await page.reload();
    await page.getByRole('button', {name:'导入外部契约'}).click();
    await restore.click();
    await download.waitFor();
    const start = await page.request.post(`${origin}/api/projects/${known.projectId}/runs`, {data:{
      contractId:known.contractId, mode:'fixed', requirement:'工单管理，使用 B 分栏', requestKey:'ticket-acceptance-replacement',
    }});
    assert.equal(start.status(), 201);
    const replacement = await start.json();
    const selected = await page.request.post(`${origin}/api/runs/${replacement.id}/decisions`, {data:{
      decisionId:replacement.pendingDecision.id, version:replacement.pendingDecision.version, choice:'B',
    }});
    assert.equal(selected.status(), 200);
    const current = await selected.json();
    assert.notEqual(current.activeRevision.id, known.activeRevision.id);
    assert.equal(current.ticketDelivery.build, null);
    assert.equal((await page.request.post(`${origin}/api/runs/${current.id}/ticket-export`, {data:{}})).status(), 409);
    const staleResponse = page.waitForResponse(value => new URL(value.url()).pathname === exportUrl);
    await download.click();
    assert.equal((await staleResponse).status(), 409);
    await page.waitForFunction(() => Array.from(document.querySelectorAll('button')).some(button =>
      button.textContent === '下载已验证 ZIP' && button.disabled));
    await page.getByRole('status').filter({hasText:'尚未构建'}).waitFor();
    await page.getByRole('button', {name:'返回内置示例'}).click();
    await page.getByRole('button', {name:'开始设计', exact:true}).waitFor();
    await page.getByRole('button', {name:'导入外部契约'}).click();
    const altered = JSON.parse(readFileSync(documentPath, 'utf8'));
    altered.info.version = '2.0.0';
    const unknown = await generate({name:path.basename(documentPath), mimeType:'application/json', buffer:Buffer.from(JSON.stringify(altered))});
    await page.getByRole('heading', {name:'工单管理', exact:true}).waitFor();
    assert(!await build.isVisible() && !await download.isVisible());
    assert.equal((await page.request.post(`${origin}/api/revisions/${unknown.activeRevision.id}/ticket-build`, {data:{}})).status(), 409);
    assert.equal((await page.request.post(`${origin}/api/runs/${unknown.id}/ticket-export`, {data:{}})).status(), 409);
    assert.deepEqual(errors, []);
    process.stdout.write(JSON.stringify({result:'passed', restarted:'same origin and SQLite; same revision and build report',
      recovery:'read-only; byte-identical download; failed/blocked snapshots rejected', twoTabs:'older 404 preserved the new task ID', staleBuild:'rejected for old and replacement revisions', unknownSameFilename:'rejected', sourceSwitch:'no stale controls'}) + '\n');
  } finally {
    await browser.close();
  }
}
main().catch(error => {console.error(error); process.exitCode = 1;});
