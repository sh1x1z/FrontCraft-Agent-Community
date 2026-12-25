const assert = require('node:assert/strict');
const path = require('node:path');
const checkpoint = require('./checkpoints.cjs');

const origin = process.env.FRONTCRAFT_BROWSER_ORIGIN;
const evidenceRoot = process.env.FRONTCRAFT_BROWSER_EVIDENCE;
const layout = process.env.FRONTCRAFT_BROWSER_LAYOUT;
const fixture = process.env.FRONTCRAFT_REPAIR_FIXTURE || '';
const evaluation = process.env.FRONTCRAFT_EVALUATION;
const attempt = Number(process.env.FRONTCRAFT_REPAIR_ATTEMPT || '0');
const output = { result: 'blocked', step: 'chrome', browserVersion: '', viewports: [] };
const widths = [1440, 1280, 1024, 1023, 768, 390];
const listPath = '/api/documents';
const isList = url => url.origin === origin && url.pathname === listPath;
const count = (page, n) => page.waitForFunction(n => document.querySelectorAll('.document-name').length === n, n);

async function checkStates(page, actions, detail) {
  const delayed = Promise.withResolvers();
  await page.route(isList, async route => {
    await delayed.promise;
    await route.continue();
  }, {times: 1});
  output.step = 'loading';
  await page.goto(origin);
  try {
    await page.getByText('正在加载文档…').waitFor();
  } finally {
    delayed.resolve();
  }
  await count(page, 10);

  output.step = 'list_retry';
  const status = page.locator('select');
  const name = page.locator('input');
  const search = (state, text) => async () => {
    await status.selectOption(state);
    await name.fill(text);
    await page.locator('.primary-button').click();
  };
  const listRequest = () => page.waitForRequest(request => isList(new URL(request.url())));
  const query = request => Object.fromEntries(new URL(request.url()).searchParams);
  const filters = async (state, text) => {
    assert.equal(await status.inputValue(), state);
    assert.equal(await name.inputValue(), text);
  };
  await page.route(isList, route => route.fulfill({status: 500, json: {}}), {times: 1});
  const [first] = await Promise.all([listRequest(), search('FAILED', '接入')()]);
  await page.getByRole('alert').filter({hasText: '列表加载失败：HTTP 500'}).waitFor();
  assert.equal(await page.locator('.document-name').count(), 0);
  const [retry] = await Promise.all([listRequest(), page.getByRole('button', {name: '重试', exact: true}).click()]);
  assert.deepEqual(query(first), {name: '接入', status: 'FAILED', page: '1', size: '10'});
  assert.deepEqual(query(retry), query(first));
  await count(page, 2);
  assert.deepEqual(await page.locator('.document-name').allTextContents(), ['接入规范.pdf', '设备接入规范.pdf']);
  await filters('FAILED', '接入');

  output.step = 'empty';
  await search('FAILED', '不存在的文件')();
  await page.getByText('没有匹配的文档。').waitFor();
  await filters('FAILED', '不存在的文件');
  await search('FAILED', '接入')();
  await count(page, 2);
  if (layout === 'split') await detail.locator('.document-id').getByText(/doc-017$/).waitFor();

  output.step = 'detail_retry';
  const secondDocument = `${origin}${listPath}/doc-001`;
  await page.route(secondDocument, route => route.fulfill({status: 404, json: {}}), {times: 1});
  await actions.nth(1).click();
  await detail.getByRole('alert').filter({hasText: '详情加载失败：HTTP 404'}).waitFor();
  const [detailRetry] = await Promise.all([
    page.waitForResponse(secondDocument), detail.getByRole('button', {name: '重试详情'}).click(),
  ]);
  assert.equal(detailRetry.status(), 200);
  await detail.getByText(/doc-001$/).waitFor();
  await filters('FAILED', '接入');
  await count(page, 2);

  if (process.env.FRONTCRAFT_CHECKPOINTS) {
    checkpoint('T06', {loading: true, empty: true, listRetry: 500, detailRetry: 404, query: query(retry)});
    output.step = 'normal_detail';
    await actions.first().click();
    await detail.getByText(/doc-017$/).waitFor();
    assert.equal(await detail.locator('.failure-reason').innerText(), '格式无法识别');
    await actions.nth(1).click();
    await detail.getByText(/doc-001$/).waitFor();
  }
  output.step = 'detail_race';
  if (layout === 'table-drawer') await page.keyboard.press('Escape');
  const held = Promise.withResolvers();
  const oldDocument = `${origin}${listPath}/doc-017`;
  await page.route(oldDocument, async route => {
    await held.promise;
    await route.continue();
  }, {times: 1});
  try {
    await Promise.all([page.waitForRequest(oldDocument), actions.first().click()]);
    await detail.getByText('正在加载详情…').waitFor();
    if (layout === 'table-drawer') await page.keyboard.press('Escape');
    await actions.nth(1).click();
    await detail.getByText(/doc-001$/).waitFor();
    const oldResponse = page.waitForResponse(oldDocument);
    held.resolve();
    assert.equal(await (await oldResponse).finished(), null);
    // Give the older fetch's continuation and Vue render a chance to run.
    await settle(page);
    assert.match(await detail.locator('.document-id').innerText(), /doc-001$/);
    checkpoint('T05', {delayed: 'doc-017', reason: '格式无法识别', selected: 'doc-001'});
  } finally {
    held.resolve();
  }
}

async function filterByName(page, name, total, rows) {
  await page.locator('input').fill(name);
  const [response] = await Promise.all([
    page.waitForResponse(r => isList(new URL(r.url()))), page.locator('.primary-button').click(),
  ]);
  assert.equal(response.status(), 200);
  const query = Object.fromEntries(new URL(response.url()).searchParams);
  assert.deepEqual(query, {page: '1', size: '10', ...(name ? {name} : {})});
  const payload = await response.json();
  assert.equal(payload.total, total);
  assert.equal(payload.items.length, rows);
  await count(page, rows);
  const names = await page.locator('.document-name').allTextContents();
  assert.deepEqual(names, payload.items.map(item => item.name));
  return {query, status: response.status(), total, names};
}

async function checkSearch(page, actions, detail) {
  output.step = evaluation === 'empty-list' ? 'empty' : 'name_filter';
  await page.goto(origin);
  await count(page, 10);
  if (evaluation === 'empty-list') {
    const original = await page.locator('.document-name').allTextContents();
    const empty = await filterByName(page, '不存在的文件', 0, 0);
    const message = page.getByText('没有匹配的文档。');
    await message.waitFor();
    assert.equal(await page.getByRole('alert').count(), 0);
    const restored = await filterByName(page, '', 23, 10);
    assert.deepEqual(restored.names, original);
    assert.equal(await message.count(), 0);
    checkpoint(evaluation, {empty, restored});
    return;
  }
  const filtered = await filterByName(page, '接入', 2, 2);
  assert.deepEqual(filtered.names, ['接入规范.pdf', '设备接入规范.pdf']);
  await filterByName(page, '', 23, 10);
  const lastPage = await checkPagination(page);
  output.step = 'normal_detail';
  const id = lastPage.ids[1];
  const name = await actions.nth(1).locator('.document-name').innerText();
  const [response] = await Promise.all([page.waitForResponse(`${origin}${listPath}/${id}`), actions.nth(1).click()]);
  assert.equal(response.status(), 200);
  const selected = await response.json();
  assert.equal(selected.id, id);
  assert.equal(selected.name, name);
  await detail.locator('.document-id').getByText(new RegExp(`${id}$`)).waitFor();
  assert.equal(await page.locator('.selected .document-name').innerText(), name);
  checkpoint(evaluation, {filtered, selectedId: id, name});
}

async function checkPagination(page) {
  output.step = 'failed_filter';
  const next = page.getByRole('button', {name: '下一页'});
  const requests = [];
  async function checkPage(action, number, total, rows, filtered = false) {
    const [response] = await Promise.all([page.waitForResponse(r => isList(new URL(r.url()))), action()]);
    assert.equal(response.status(), 200);
    const query = Object.fromEntries(new URL(response.url()).searchParams);
    assert.deepEqual(query, {page: String(number), size: '10', ...(filtered ? {status: 'FAILED'} : {})});
    const payload = await response.json();
    assert.equal(payload.total, total);
    assert.equal(payload.items.length, rows);
    if (filtered) assert.ok(payload.items.every(item => item.status === 'FAILED'));
    await page.getByText(`第 ${number} / ${Math.ceil(total / 10)} 页`, {exact: true}).waitFor();
    await page.getByText(`${total} 条记录`, {exact: true}).waitFor();
    await count(page, rows);
    // Consecutive pages can have the same row count before Vue renders the new response.
    await page.waitForFunction(name => document.querySelector('.document-name')?.textContent === name, payload.items[0].name);
    assert.deepEqual(await page.locator('.document-name').allTextContents(), payload.items.map(item => item.name));
    requests.push({query, total, rows, ids: payload.items.map(item => item.id)});
  }
  await checkPage(() => page.reload(), 1, 23, 10);
  await checkPage(() => next.click(), 2, 23, 10);
  await checkPage(() => next.click(), 3, 23, 3);
  await page.locator('select').selectOption('FAILED');
  await checkPage(() => page.locator('.primary-button').click(), 1, 12, 10, true);
  await checkPage(() => next.click(), 2, 12, 2, true);
  assert.equal(new Set(requests.slice(-2).flatMap(item => item.ids)).size, 12);
  checkpoint('T04', {requests});
  return requests.at(-1);
}

const settle = page => page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));

async function measure(page, actions, detail, width, document) {
  await page.setViewportSize({width, height: width === 390 ? 844 : 900});
  await settle(page);
  const drawer = layout === 'table-drawer' || width < 1024;
  assert.equal(await detail.isVisible(), !drawer);
  if (evaluation === 'long-name' && width === 390) {
    const filtered = await filterByName(page, '跨部门', 1, 1);
    assert.deepEqual(filtered.names, [document.name]);
    checkpoint('mobile-filter', filtered);
  }
  const first = actions.first();
  await first.click();
  await detail.getByText(new RegExp(`${document.id}$`)).waitFor();
  assert.equal(await detail.locator('h2').innerText(), document.name);
  const overflow = await page.evaluate(() => Math.max(
    document.documentElement.scrollWidth - innerWidth,
    ...Array.from(document.querySelectorAll('.table-scroll, .detail-panel, .document-list'), node => node.scrollWidth - node.clientWidth),
  ));
  assert.equal(overflow, 0);
  const panel = await detail.boundingBox();
  const list = await page.locator('.results-panel').boundingBox();
  assert.ok(panel.x >= 0 && panel.x + panel.width <= width);
  if (drawer) assert.equal(await detail.evaluate(node => getComputedStyle(node).position), 'fixed');
  else assert.ok(panel.x >= list.x + list.width);
  await page.screenshot({path: path.join(evidenceRoot, `${width}.png`), fullPage: true});
  if (drawer) {
    await page.keyboard.press('Escape');
    await detail.waitFor({state: 'hidden'});
    const focused = () => first.evaluate(node => node === document.activeElement);
    assert.ok(await focused());
    await page.keyboard.press('Enter');
    await detail.waitFor();
    await page.getByRole('button', {name: '关闭详情'}).click();
    await detail.waitFor({state: 'hidden'});
    assert.ok(await focused());
  }
  output.viewports.push({width, drawer, overflow});
}

async function run() {
  const {chromium} = require(process.env.PW_LOCAL);
  const chrome = process.env.FRONTCRAFT_CHROME ? {executablePath: process.env.FRONTCRAFT_CHROME} : {channel: 'chrome'};
  const browser = await chromium.launch({...chrome, headless: true, chromiumSandbox: true, timeout: 15000});
  const watchdog = setTimeout(() => {
    output.result = 'blocked';
    output.step = 'timeout';
    void browser.close().catch(() => {});
  }, 100000);
  try {
    output.browserVersion = browser.version();
    const context = await browser.newContext({viewport: {width: 1440, height: 900}, locale: 'zh-CN', serviceWorkers: 'block'});
    let unexpected = false;
    await context.route('**/*', route => {
      if (new URL(route.request().url()).origin === origin) return route.continue();
      unexpected = true;
      return route.abort();
    });
    const page = await context.newPage();
    page.setDefaultTimeout(8000);
    page.on('pageerror', () => { unexpected = true; });
    page.on('response', response => {
      if (response.ok() || response.status() < 400) return;
      const url = new URL(response.url());
      if ((output.step === 'list_retry' && isList(url) && response.status() === 500) ||
          (output.step === 'detail_retry' && url.pathname === `${listPath}/doc-001` && response.status() === 404)) return;
      unexpected = true;
    });
    output.result = 'failed';
    const actions = page.locator(layout === 'split' ? '.document-row' : '.text-button');
    const detail = page.locator('.detail-panel');
    if (evaluation === 'basic-documents' || evaluation === 'empty-list') {
      await checkSearch(page, actions, detail);
      output.step = 'page_errors';
      assert.equal(unexpected, false);
      output.result = 'passed';
      output.step = 'done';
      return;
    }
    if (!evaluation) {
      await checkStates(page, actions, detail);
      if (process.env.FRONTCRAFT_CHECKPOINTS) await checkPagination(page);
    }
    const documents = Array.from({length: 24}, (_, index) => ({
      id: `doc-${String(index + 1).padStart(3, '0')}`,
      name: index === 0 ? `跨部门接口规范-${'超长文档名称和版本说明'.repeat(9)}.md` : `测试-${index + 1}.md`,
      status: index % 2 === 0 ? 'FAILED' : 'READY',
      updatedAt: '2026-12-16T10:20:00Z', errorMessage: index % 2 === 0 ? '格式无法识别' : null,
    }));
    output.step = 'viewport_1440';
    await page.route(`${origin}${listPath}**`, route => {
      const url = new URL(route.request().url());
      if (isList(url)) {
        const page = Number(url.searchParams.get('page'));
        const size = Number(url.searchParams.get('size'));
        const name = url.searchParams.get('name') || '';
        const matches = documents.filter(item => item.name.includes(name));
        return route.fulfill({json: {items: matches.slice((page - 1) * size, page * size), total: matches.length, page, size}});
      }
      const document = documents.find(document => url.pathname === `${listPath}/${document.id}`);
      return document ? route.fulfill({json: document}) : route.fulfill({status: 404, json: {}});
    });
    if (evaluation) await page.goto(origin);
    else await page.reload();
    await count(page, 10);
    if (fixture === 'long-name-overflow' && attempt === 0 || fixture === 'unrepairable-overflow') {
      const style = fixture === 'long-name-overflow'
        ? '@media (max-width: 390px) { .document-name { max-width: none !important; overflow: visible !important; text-overflow: clip !important; white-space: nowrap !important; } }'
        : '@media (max-width: 390px) { .document-page { width: 1500px !important; max-width: none !important; } }';
      await page.addStyleTag({content: style});
    }
    for (const width of widths) {
      output.step = `viewport_${width}`;
      try {
        await measure(page, actions, detail, width, documents[0]);
      } catch {
        output.result = 'failed';
        // Preserve each attempted viewport screenshot even when its assertion fails.
        const filename = path.join(evidenceRoot, `${width}.png`);
        if (!require('fs').existsSync(filename)) await page.screenshot({path: filename, fullPage: true}).catch(() => {});
        if (fixture) {
          const sample = output.viewports.find(item => item.width === width);
          if (!sample) {
            const overflow = await page.evaluate(() => Math.max(
              document.documentElement.scrollWidth - innerWidth,
              ...Array.from(document.querySelectorAll('.table-scroll, .detail-panel, .document-list'), node => node.scrollWidth - node.clientWidth),
            ));
            output.viewports.push({width, overflow, drawer: layout === 'table-drawer' || width < 1024});
          }
          if (fixture === 'long-name-overflow' && width === 390) output.step = 'viewport_390';
          else output.step = `viewport_${width}`;
          if (fixture === 'unrepairable-overflow' && width === 390) output.step = 'viewport_390';
          if (width === 390) return;
        }
        throw new Error('viewport assertion failed');
      }
    }
    output.step = 'page_errors';
    assert.equal(unexpected, false);
    if (evaluation === 'long-name') checkpoint(evaluation, {widths, escapeAndFocus: true});
    output.result = 'passed';
    output.step = 'done';
  } finally {
    clearTimeout(watchdog);
    await browser.close();
  }
}

run().catch(() => { process.exitCode = 1; }).finally(() => {
  process.stdout.write(JSON.stringify(output));
});
