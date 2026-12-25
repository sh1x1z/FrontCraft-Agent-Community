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
    const pageErrors = [];
    page.on('pageerror', error => pageErrors.push(error.message));
    await page.goto(`${origin}/`, { timeout: 10000 });
    let settled = true;
    try {
      await page.locator('[aria-busy="true"]').waitFor({ state: 'hidden', timeout: 5000 });
    } catch (error) {
      if (error.name !== 'TimeoutError') throw error;
      settled = false;
    }
    const rows = [];
    for (const row of await page.locator('tbody').getByRole('row').all()) {
      if (await row.isVisible()) rows.push(await row.getByRole('cell').allInnerTexts());
    }
    await page.screenshot({ path: path.join(output, 'page.png'), fullPage: true });
    return { rows, externalRequests, pageErrors, settled, browserVersion: browser.version() };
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
