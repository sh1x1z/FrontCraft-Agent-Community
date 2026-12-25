const path = require('node:path');
const { setTimeout: delay } = require('node:timers/promises');
const { chromium } = require(process.env.PW_LOCAL);

async function visibleText(locator) {
  const texts = [];
  for (const element of await locator.all()) {
    if (await element.isVisible()) texts.push(await element.innerText());
  }
  return texts.join('\n');
}

async function observe(origin, output) {
  const browser = await chromium.launch({ executablePath: process.env.FRONTCRAFT_CHROME });
  let releaseLoading;
  const loadingGate = new Promise(resolve => { releaseLoading = resolve; });
  try {
    const context = await browser.newContext({ serviceWorkers: 'block', viewport: { width: 1080, height: 700 } });
    const externalRequests = [];
    let held = false;
    await context.route('**/*', async route => {
      const address = route.request().url();
      const url = new URL(address);
      if (url.origin !== origin) {
        externalRequests.push(address);
        return route.abort();
      }
      if (!held && url.pathname === '/specimens/sample-02') {
        held = true;
        await loadingGate;
      }
      return route.continue();
    });
    const page = await context.newPage();
    page.setDefaultTimeout(4000);
    const pageErrors = [];
    page.on('pageerror', error => pageErrors.push(error.message));
    await page.goto(`${origin}/`, { timeout: 10000 });
    const detail = page.getByRole('region', { name: '当前详情' });
    const retry = detail.getByRole('button', { name: '重试', exact: true });
    const select = id => page.getByRole('button', { name: new RegExp(`^${id} ·`) }).click();
    async function settledAfter(action) {
      await Promise.all([
        page.waitForResponse(response => {
          const url = new URL(response.url());
          return url.origin === origin && url.pathname.startsWith('/specimens/');
        }),
        action(),
      ]);
      await page.locator('section[aria-busy="false"]').waitFor();
    }
    const actions = [
      ['detail', () => settledAfter(() => select('sample-01'))],
      ['loading', async () => {
        await select('sample-02');
        await page.locator('section[aria-busy="true"]').waitFor();
      }],
      ['temporary', () => settledAfter(async () => releaseLoading())],
      ['recovered', () => settledAfter(() => retry.click())],
      ['withdrawn', async () => {
        await settledAfter(() => select('sample-03'));
        // Observe an explicit window for unintended automatic retries after withdrawal.
        await delay(500);
      }],
    ];
    const steps = [];
    let stoppedAt = null;
    for (const [index, [step, action]] of actions.entries()) {
      try {
        await action();
        steps.push({
          step,
          heading: await visibleText(detail.getByRole('heading', { level: 2 })),
          message: await visibleText(detail.getByRole('status').or(detail.getByRole('alert'))),
          note: await visibleText(detail.locator('dd')),
          retry: await retry.isVisible(),
        });
      } catch (error) {
        if (error.name !== 'TimeoutError') throw error;
        stoppedAt = step;
      }
      const number = String(index + 1).padStart(2, '0');
      await page.screenshot({ path: path.join(output, `step-${number}-${step}.png`), fullPage: true });
      if (stoppedAt) break;
    }
    return { steps, stoppedAt, pageErrors, externalRequests, browserVersion: browser.version() };
  } finally {
    releaseLoading();
    await browser.close();
  }
}

observe(...process.argv.slice(2)).then(result => {
  process.stdout.write(`${JSON.stringify(result)}\n`);
}).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
