const path = require('node:path');
const { chromium } = require(process.env.PW_LOCAL);

async function visibleTexts(locator) {
  const texts = [];
  for (const element of await locator.all()) {
    if (await element.isVisible()) texts.push((await element.innerText()).trim());
  }
  return texts;
}

async function observe(origin, output) {
  const browser = await chromium.launch({ executablePath: process.env.FRONTCRAFT_CHROME });
  try {
    const externalRequests = [];
    const pageErrors = [];
    async function newPage() {
      const context = await browser.newContext({ serviceWorkers: 'block', viewport: { width: 1280, height: 800 } });
      await context.route('**/*', route => {
        const url = route.request().url();
        if (new URL(url).origin === origin) return route.continue();
        externalRequests.push(url);
        return route.abort();
      });
      const page = await context.newPage();
      page.setDefaultTimeout(4000);
      page.on('pageerror', error => pageErrors.push(error.message));
      return page;
    }

    const initialPage = await newPage();
    const open = page => page.goto(`${origin}/`, { timeout: 10000 });
    const select = (page, lotNo) => page.getByRole('button', { name: lotNo, exact: true }).click();
    const actions = [
      ['list', initialPage, open],
      ['detail', initialPage, page => select(page, 'seed-88')],
      ['missing', initialPage, page => select(page, 'seed-89')],
      ['empty', null, open],
    ];
    const steps = [];
    let stoppedAt = null;
    for (const [index, [step, currentPage, action]] of actions.entries()) {
      const page = currentPage ?? await newPage();
      try {
        await action(page);
        await page.locator('main[aria-busy="false"]').waitFor();
        const messages = await visibleTexts(page.getByRole('status').or(page.getByRole('alert')));
        const detail = page.getByRole('region', { name: '批次详情', exact: true });
        const observed = {
          step, messages, pageText: await page.locator('body').innerText(),
          detailText: (await visibleTexts(detail)).join('\n'),
          heading: (await visibleTexts(detail.getByRole('heading', { level: 3 }))).join('\n'),
          storage: (await visibleTexts(detail.locator('dd'))).join('\n'),
        };
        if (step === 'list' || step === 'empty') {
          const table = page.getByRole('table', { name: '种子批次列表', exact: true });
          const rows = [];
          const quantities = [];
          for (const row of await table.locator('tbody').getByRole('row').all()) {
            if (!(await row.isVisible())) continue;
            const [lotNo, cultivar, quantity] = await visibleTexts(row.getByRole('cell'));
            rows.push([lotNo, cultivar]);
            quantities.push(quantity);
          }
          observed.title = (await visibleTexts(page.getByRole('heading', { level: 1 }))).join('\n');
          observed.rows = rows;
          observed.quantities = quantities;
        }
        steps.push(observed);
      } catch (error) {
        if (error.name !== 'TimeoutError') throw error;
        stoppedAt = step;
      }
      const number = String(index + 1).padStart(2, '0');
      await page.screenshot({ path: path.join(output, `step-${number}-${step}.png`) });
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
