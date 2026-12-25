const path = require('node:path');
const { chromium } = require(process.env.PW_LOCAL);

async function visibleText(locator) {
  return await locator.isVisible() ? (await locator.innerText()).trim() : '';
}

async function observe(previewUrl, output) {
  const origin = new URL(previewUrl).origin;
  const browser = await chromium.launch({ executablePath: process.env.FRONTCRAFT_CHROME });
  try {
    const context = await browser.newContext({ serviceWorkers: 'block', viewport: { width: 1280, height: 800 } });
    const externalRequests = [];
    await context.route('**/*', route => {
      const url = route.request().url();
      if (new URL(url).origin === origin) return route.continue();
      externalRequests.push(url);
      return route.abort();
    });
    const page = await context.newPage();
    page.setDefaultTimeout(4000);
    const pageErrors = [];
    page.on('pageerror', error => pageErrors.push(error.message));
    const observed = { title: '', draftVisible: false, detailHeading: '', result: '', reference: '', stoppedAt: null,
      externalRequests, pageErrors, browserVersion: browser.version() };
    const heading = page.getByRole('heading', { level: 1 });
    const detail = page.getByRole('region', { name: '记录详情', exact: true });
    const draftIsVisible = async () => (await page.locator('body').innerText()).includes('校准记录 · 草稿');
    let step = 'preview';
    try {
      await page.goto(previewUrl, { timeout: 10000 });
      await heading.waitFor();
      observed.title = await visibleText(heading);
      observed.draftVisible = await draftIsVisible();
      await page.screenshot({ path: path.join(output, 'step-01-preview.png') });
      step = 'detail';
      await page.getByRole('button', { name: 'cal-01', exact: true }).click();
      const detailHeading = detail.getByRole('heading', { level: 3 });
      await detailHeading.waitFor();
      observed.detailHeading = await visibleText(detailHeading);
      observed.result = await visibleText(detail.getByLabel('校准结果', { exact: true }));
      observed.reference = await visibleText(detail.getByLabel('校准参考值', { exact: true }));
      await page.screenshot({ path: path.join(output, 'step-02-detail.png') });
    } catch (error) {
      if (error.name !== 'TimeoutError') throw error;
      observed.stoppedAt = step;
      await page.screenshot({ path: path.join(output, `stopped-${step}.png`) });
    }
    observed.draftVisible ||= await draftIsVisible();
    return observed;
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
