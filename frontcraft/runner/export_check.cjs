const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require(process.env.PW_LOCAL);

const [origin, output, runId] = process.argv.slice(2);

async function download(page) {
  await page.addInitScript(id => localStorage.setItem('frontcraft:last-run-id', id), runId);
  await page.goto(origin);
  await page.getByText('已完成', { exact: true }).waitFor();
  assert.equal(await page.locator('.status-card small').innerText(), runId);
  assert.equal(await page.locator('.active-card h2').innerText(), 'B · 列表分栏');
  assert.equal(await page.locator('.mode-pill').innerText(), '固定响应模式');
  assert.match(await page.locator('.execution-status').innerText(), /真实模型\s*0 次/);
  const [file, response] = await Promise.all([
    page.waitForEvent('download'),
    page.waitForResponse(`${origin}/api/runs/${runId}/export`),
    page.getByRole('button', { name: '导出已验证 ZIP' }).click(),
  ]);
  assert.equal(response.status(), 200);
  assert.equal(response.headers()['content-type'], 'application/zip');
  assert.equal(file.suggestedFilename(), 'frontcraft-documents-b-split.zip');
  await file.saveAs(path.join(output, file.suggestedFilename()));
  await page.screenshot({ path: path.join(output, 'workbench.png'), fullPage: true });
  return { runId, filename: file.suggestedFilename(), status: response.status(), modelCalls: 0 };
}

async function preview(page) {
  await page.goto(origin, { waitUntil: 'networkidle' });
  await page.locator('select').selectOption('FAILED');
  await page.locator('input').fill('接入');
  const [list] = await Promise.all([
    page.waitForResponse(response => new URL(response.url()).pathname === '/api/documents'),
    page.locator('.primary-button').click(),
  ]);
  assert.equal(list.status(), 200);
  const query = new URL(list.url()).searchParams;
  assert.equal(query.get('name'), '接入');
  assert.equal(query.get('status'), 'FAILED');
  const payload = await list.json();
  assert.equal(payload.total, 2);
  const ids = payload.items.map(item => item.id);
  assert.deepEqual(ids, ['doc-017', 'doc-001']);
  await page.waitForFunction(() => document.querySelectorAll('.document-name').length === 2);
  assert.deepEqual(await page.locator('.document-name').allTextContents(), ['接入规范.pdf', '设备接入规范.pdf']);
  const [detail] = await Promise.all([
    page.waitForResponse(`${origin}/api/documents/doc-001`),
    page.locator('button.document-row').filter({ hasText: '设备接入规范.pdf' }).click(),
  ]);
  assert.equal(detail.status(), 200);
  const selected = await detail.json();
  assert.equal(selected.id, 'doc-001');
  const panel = page.locator('.detail-panel');
  await panel.getByText(/doc-001/).waitFor();
  assert.equal(await panel.locator('h2').innerText(), '设备接入规范.pdf');
  await page.screenshot({ path: path.join(output, 'standalone.png'), fullPage: true });
  return { name: query.get('name'), status: query.get('status'), total: payload.total, ids, detailId: selected.id };
}

async function main() {
  assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
  const browser = await chromium.launch({ executablePath: process.env.FRONTCRAFT_CHROME, headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, serviceWorkers: 'block' });
    page.setDefaultTimeout(15000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/*', route => {
      if (new URL(route.request().url()).origin === origin) return route.continue();
      errors.push('Unexpected non-local request');
      return route.abort();
    });
    const evidence = runId ? await download(page) : await preview(page);
    assert.deepEqual(errors, []);
    process.stdout.write(JSON.stringify({ ...evidence, browserVersion: browser.version() }));
  } finally {
    await browser.close();
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
