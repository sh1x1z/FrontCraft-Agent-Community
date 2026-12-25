const path = require('node:path');
const { chromium } = require(process.env.PW_LOCAL);

async function observe(origin, output) {
  const browser = await chromium.launch({ executablePath: process.env.FRONTCRAFT_CHROME });
  try {
    const context = await browser.newContext({ serviceWorkers: 'block', viewport: { width: 1080, height: 700 } });
    const externalRequests = [];
    await context.route('**/*', async route => {
      const url = route.request().url();
      if (new URL(url).origin === origin) return route.continue();
      externalRequests.push(url);
      return route.abort();
    });
    const page = await context.newPage();
    page.setDefaultTimeout(4000);
    const pageErrors = [];
    page.on('pageerror', error => pageErrors.push(error.message));
    const hall = page.getByRole('combobox', { name: '展区' });
    const next = () => page.getByRole('button', { name: '下一页' }).click();
    const steps = [];
    const actions = [
      ['initial', () => page.goto(`${origin}/`, { timeout: 10000 })],
      ['all-2', next],
      ['all-3', next],
      ['filter-b', () => hall.selectOption('B')],
      ['b-2', next],
      ['b-3', next],
      ['clear', () => hall.selectOption('')],
    ];
    let stoppedAt = null;
    for (const [step, action] of actions) {
      try {
        const [response] = await Promise.all([
          page.waitForResponse(item => {
            const url = new URL(item.url());
            return url.origin === origin && url.pathname === '/exhibits';
          }),
          action(),
        ]);
        await page.locator('main[aria-busy="false"]').waitFor();
        const pageNumber = page.getByLabel('当前页');
        const total = page.getByLabel('展品总数');
        const rows = [];
        for (const row of await page.locator('tbody').getByRole('row').all()) {
          if (await row.isVisible()) rows.push(await row.getByRole('cell').allInnerTexts());
        }
        const url = new URL(response.url());
        steps.push({
          step, settled: true, page: await pageNumber.isVisible() ? Number(await pageNumber.innerText()) : null,
          total: await total.isVisible() ? Number(await total.innerText()) : null,
          rows, request: { method: response.request().method(), path: url.pathname + url.search, status: response.status() },
        });
      } catch (error) {
        if (error.name !== 'TimeoutError') throw error;
        stoppedAt = step;
      }
      const index = String(actions.findIndex(([name]) => name === step) + 1).padStart(2, '0');
      await page.screenshot({ path: path.join(output, `step-${index}-${step}.png`), fullPage: true });
      if (stoppedAt) break;
    }
    return { steps, stoppedAt, pageErrors, externalRequests, browserVersion: browser.version() };
  } finally {
    await browser.close();
  }
}

observe(...process.argv.slice(2)).then(result => {
  process.stdout.write(`${JSON.stringify(result)}\n`);
}).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
