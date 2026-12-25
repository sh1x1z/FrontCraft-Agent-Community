const assert = require('node:assert/strict');
const { chromium } = require(process.env.PW_LOCAL || 'playwright');

async function verifyTicketCopy(page, detail = false) {
  const fields = [
    ['h1', process.env.FRONTCRAFT_TICKET_TITLE || '工单管理'],
    ['.description', process.env.FRONTCRAFT_TICKET_DESCRIPTION || '按主题和状态筛选，查看工单处理记录。'],
  ];
  if (detail) fields.push(['.detail-panel h3', process.env.FRONTCRAFT_TICKET_REASON || '处理记录']);
  for (const [selector, expected] of fields) {
    assert.equal(await page.locator(selector).textContent(), expected);
  }
  const otherText = await page.locator('body').evaluate((body, selectors) => {
    const copy = body.cloneNode(true);
    for (const selector of selectors) copy.querySelector(selector)?.remove();
    copy.querySelectorAll('script,style').forEach(node => node.remove());
    return copy.textContent;
  }, fields.map(([selector]) => selector));
  assert.ok(!otherText.includes('文档'));
}

async function verifyDisplay(page, origin, evidence, display) {
  for (const width of [1440, 390]) {
    await page.setViewportSize({width, height:900});
    await page.goto(origin);
    const row = page.getByRole('button', {name:'无法重置登录密码'});
    await row.waitFor();
    assert.equal(await page.locator('.ticket-density-compact').count(), Number(display.listDensity === 'compact'));
    if (display.listDensity === 'compact') {
      assert((await row.boundingBox()).height >= 44);
      assert.equal(await row.evaluate(button => getComputedStyle(button).paddingInlineStart), '6px');
    }
    await row.focus();
    assert(await row.evaluate(button => button === document.activeElement));
    await row.press('Enter');
    const reason = page.locator('.failure-reason');
    await reason.getByText('已发送密码重置链接').waitFor();
    assert.equal(await page.locator('.ticket-reason-prominent').count(), Number(display.reasonEmphasis === 'prominent'));
    if (display.reasonEmphasis === 'prominent') {
      assert.equal(await reason.evaluate(el => getComputedStyle(el).borderInlineStartWidth), '4px');
    }
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.screenshot({path: evidence + '/ticket-display-standalone-' + width + '.png', fullPage:true});
  }
}

async function main() {
  const origin = process.env.FRONTCRAFT_TICKET_ORIGIN;
  const evidence = process.env.FRONTCRAFT_TICKET_EVIDENCE;
  const browser = await chromium.launch({
    headless: true,
    ...(process.env.FRONTCRAFT_CHROME ? { executablePath: process.env.FRONTCRAFT_CHROME } : { channel: 'chrome' }),
    chromiumSandbox: true,
  });
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  const errors = [];
  const externalRequests = [];
  const requests = [];
  page.on('pageerror', (error) => errors.push(error.message));
  page.on('request', (request) => {
    requests.push(request.url());
    if (new URL(request.url()).origin !== origin) externalRequests.push(request.url());
  });
  await page.route('**/*', (route) => new URL(route.request().url()).origin === origin ? route.continue() : route.abort());
  let step = 'mock-query';
  try {
    const query = await page.request.get(`${origin}/api/tickets?subject=重置&state=OPEN&pageIndex=1&pageSize=10`);
    const queryPayload = await query.json();
    if (query.status() !== 200 || queryPayload.totalCount !== 1
        || queryPayload.data.records[0]?.ticketKey !== 'TCK-104'
        || queryPayload.pageIndex !== 1 || queryPayload.pageSize !== 10) {
      throw new Error('nested filtered query response did not match the contract');
    }

    step = 'mock-detail';
    const detail = await page.request.get(`${origin}/api/tickets/TCK-104`);
    if (detail.status() !== 200 || (await detail.json()).subject !== '无法重置登录密码') {
      throw new Error('detail ID mapping did not return the matching ticket');
    }

    step = 'mock-error';
    const missing = await page.request.get(`${origin}/api/tickets/TCK-404`);
    const missingPayload = await missing.json();
    if (missing.status() !== 404 || missingPayload.message !== 'Synthetic record not found') {
      throw new Error('unknown detail ID did not return the explicit 404 payload');
    }

    step = 'page-content';
    await page.goto(origin, { waitUntil: 'networkidle' });
    await page.locator('h1').waitFor();
    await verifyTicketCopy(page);
    await page.locator('.document-row').getByText('无法重置登录密码', {exact:true}).first().waitFor();

    step = 'query-filter';
    await page.getByPlaceholder('搜索工单主题…').fill('重置');
    await page.locator('select').selectOption('OPEN');
    const filteredResponse = page.waitForResponse((response) => response.url().includes('/api/tickets?') && response.url().includes('subject='));
    await page.getByRole('button', { name: '查询工单' }).click();
    const filterResponse = await filteredResponse;
    assert.equal(filterResponse.status(), 200);
    const filters = Object.fromEntries(new URL(filterResponse.url()).searchParams);
    assert.deepEqual(filters, {subject: '重置', state: 'OPEN', pageIndex: '1', pageSize: '10'});
    const records = (await filterResponse.json()).data.records;
    assert.deepEqual(records.map(item => item.ticketKey), ['TCK-104']);
    const {ticketKey, subject} = records[0];
    await page.waitForFunction(() => document.querySelectorAll('.document-row').length === 1);
    assert.equal(await page.locator('.document-row .document-name').innerText(), subject);

    step = 'detail-error-retry';
    let injectedFailure = true;
    await page.route('**/api/tickets/TCK-104', async (route) => {
      if (injectedFailure) {
        injectedFailure = false;
        await route.fulfill({ status: 404, contentType: 'application/json', body: '{"message":"synthetic browser failure"}' });
      } else {
        await route.continue();
      }
    });
    const ticketURL = `${origin}/api/tickets/${ticketKey}`;
    const [failure] = await Promise.all([page.waitForResponse(ticketURL), page.locator('button.document-row').click()]);
    assert.equal(failure.status(), 404);
    await page.getByText('详情加载失败').waitFor();
    const [retry] = await Promise.all([page.waitForResponse(ticketURL), page.getByRole('button', { name: '重试详情' }).click()]);
    assert.equal(retry.status(), 200);
    assert.equal((await retry.json()).ticketKey, ticketKey);
    await page.getByText('已发送密码重置链接').waitFor();
    assert.ok((await page.locator('.document-id').innerText()).endsWith(ticketKey));
    assert.equal(await page.locator('.detail-panel h2').innerText(), subject);
    assert.equal(await page.locator('.selected .document-name').innerText(), subject);
    await verifyTicketCopy(page, true);

    step = 'evidence';
    await page.screenshot({ path: `${evidence}/tickets-mobile.png`, fullPage: true });
    step = 'pagination';
    // The real mock has only three records. Exercise a full page without changing the exported ZIP.
    const firstPage = Array.from({ length: 10 }, (_, index) => ({ ...records[0], ticketKey: `PAGE-${index + 1}`,
      subject: `分页工单 ${index + 1}` }));
    await page.route(`${origin}/api/tickets?*`, (route) => {
      const pageIndex = Number(new URL(route.request().url()).searchParams.get('pageIndex'));
      return route.fulfill({ json: { pageIndex, pageSize: 10, totalCount: 11,
        data: { records: pageIndex === 1 ? firstPage : records } } });
    });
    await page.goto(origin);
    await page.getByText(firstPage[0].subject, { exact: true }).waitFor();
    assert.equal(await page.locator('.document-row').count(), 10);
    const next = page.getByRole('button', { name: '下一页' });
    const previous = page.getByRole('button', { name: '上一页' });
    assert(await previous.isDisabled());
    const pageResponse = (index) => page.waitForResponse((response) => {
      const url = new URL(response.url());
      return url.pathname === '/api/tickets' && url.searchParams.get('pageIndex') === String(index)
        && url.searchParams.get('pageSize') === '10';
    });
    const [secondPage] = await Promise.all([pageResponse(2), next.click()]);
    assert.equal(secondPage.status(), 200);
    await page.getByText(subject, { exact: true }).waitFor();
    assert.equal(await page.locator('.document-row').count(), 1);
    assert(await next.isDisabled());
    const [back] = await Promise.all([pageResponse(1), previous.click()]);
    assert.equal(back.status(), 200);
    await page.getByText(firstPage[0].subject, { exact: true }).waitFor();
    assert(await previous.isDisabled());

    const display = process.env.FRONTCRAFT_TICKET_DISPLAY;
    if (display) {
      step = 'display-desktop-and-mobile';
      await page.unroute(origin + '/api/tickets?*');
      await verifyDisplay(page, origin, evidence, JSON.parse(display));
    }
    if (errors.length || externalRequests.length) throw new Error('page errors or external requests were observed');
    process.stdout.write(JSON.stringify({ result: 'passed', step: 'done', browserVersion: browser.version(),
      filters, ticketKey, detailStatuses: [failure.status(), retry.status()],
      assertions: ['nested list query', 'text and enum filters', 'detail ID', '404 payload', 'detail retry', 'pagination with browser fixture', 'no document copy', 'no external requests',
        ...(display ? ['display at 1440/390px', '44px compact target', 'keyboard selection', 'no horizontal overflow'] : [])] }));
  } catch (error) {
    process.stdout.write(JSON.stringify({ result: 'failed', step, browserVersion: browser.version(),
      error: String(error), errors, externalRequests, requests, body: await page.locator('body').innerText().catch(() => '') }));
    process.exitCode = 1;
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  process.stdout.write(JSON.stringify({ result: 'blocked', step: 'chrome', error: String(error) }));
  process.exitCode = 2;
});
