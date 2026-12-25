const assert = require('node:assert/strict');
const path = require('node:path');

const origin = process.env.FRONTCRAFT_BROWSER_ORIGIN;
const evidenceRoot = process.env.FRONTCRAFT_BROWSER_EVIDENCE;
const output = {result: 'blocked', step: 'chrome', browserVersion: '', viewports: []};
const widths = [1440, 1280, 1024, 1023, 768, 390];
const listEndpoint = `${origin}/api/documents`;
const settle = page => page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));

async function run() {
  const {chromium} = require(process.env.PW_LOCAL);
  const chrome = process.env.FRONTCRAFT_CHROME ? {executablePath: process.env.FRONTCRAFT_CHROME} : {channel: 'chrome'};
  const browser = await chromium.launch({...chrome, headless: true, chromiumSandbox: true, timeout: 15000});
  try {
    output.browserVersion = browser.version();
    const context = await browser.newContext({viewport: {width: 1440, height: 900}, locale: 'zh-CN', serviceWorkers: 'block'});
    let externalRequest = false;
    await context.route('**/*', route => {
      if (new URL(route.request().url()).origin === origin) return route.continue();
      externalRequest = true;
      return route.abort();
    });
    const page = await context.newPage();
    page.setDefaultTimeout(8000);
    let pageError = false;
    page.on('pageerror', () => { pageError = true; });
    page.on('requestfailed', request => {
      if (new URL(request.url()).origin !== origin) externalRequest = true;
    });

    output.result = 'failed';
    output.step = 'list';
    await page.goto(origin);
    await page.locator('.document-row').first().waitFor();
    assert.equal(await page.locator('.document-row').count(), 10);
    assert.equal(await page.locator('.record-count').innerText(), '23 条记录');

    output.step = 'filter';
    await page.getByLabel('status').selectOption('FAILED');
    await page.getByLabel('name').fill('接入');
    const filteredResponse = page.waitForResponse(response => response.url().startsWith(listEndpoint));
    await page.getByRole('button', {name: '查询'}).click();
    const filtered = await filteredResponse;
    assert.equal(filtered.status(), 200);
    await page.locator('.document-row').first().waitFor();
    assert.deepEqual(await page.locator('.document-name').allTextContents(), ['接入规范.pdf', '设备接入规范.pdf']);
    assert.equal(await page.locator('.record-count').innerText(), '2 条记录');

    output.step = 'pagination';
    await page.getByLabel('status').selectOption('');
    await page.getByLabel('name').fill('');
    const firstPageResponse = page.waitForResponse(response => {
      const url = new URL(response.url());
      return url.origin === origin && url.pathname === '/api/documents' && url.searchParams.get('page') === '1';
    });
    await page.getByRole('button', {name: '查询'}).click();
    await firstPageResponse;
    await page.waitForFunction(() => document.querySelectorAll('.document-row').length === 10);
    const secondPageResponse = page.waitForResponse(response => {
      const url = new URL(response.url());
      return url.origin === origin && url.pathname === '/api/documents' && url.searchParams.get('page') === '2';
    });
    await page.getByRole('button', {name: '下一页'}).click();
    await secondPageResponse;
    await page.locator('.document-row').first().waitFor();
    assert.match(await page.locator('.pagination').innerText(), /第 2 \/ 3 页/);

    output.step = 'detail';
    const expectedDetailName = (await page.locator('.document-name').first().innerText()).trim();
    await page.locator('.document-row').first().click();
    await page.locator('.document-id').getByText(/doc-022$/).waitFor();
    assert.equal(await page.locator('.detail-panel h2').innerText(), expectedDetailName);

    for (const width of widths) {
      output.step = `viewport_${width}`;
      await page.setViewportSize({width, height: width === 390 ? 844 : 900});
      await settle(page);
      const overflow = await page.evaluate(() => Math.max(
        document.documentElement.scrollWidth - innerWidth,
        ...Array.from(document.querySelectorAll('.table-scroll, .detail-panel, .document-list'), node => node.scrollWidth - node.clientWidth),
      ));
      const drawer = width < 1024;
      assert.equal(overflow, 0);
      output.viewports.push({width, overflow, drawer});
      await page.screenshot({path: path.join(evidenceRoot, `${width}.png`), fullPage: true});
    }

    output.step = 'external_requests';
    assert.equal(externalRequest, false);
    assert.equal(pageError, false);
    output.result = 'passed';
    output.step = 'done';
  } finally {
    await browser.close();
  }
}

run().catch(() => { process.exitCode = 1; }).finally(() => {
  process.stdout.write(JSON.stringify(output));
});
