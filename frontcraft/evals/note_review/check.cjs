const path = require('node:path');
const { chromium } = require(process.env.PW_LOCAL);

async function observe(origin, output) {
  const browser = await chromium.launch({ executablePath: process.env.FRONTCRAFT_CHROME });
  try {
    const context = await browser.newContext({ serviceWorkers: 'block', viewport: { width: 1280, height: 800 } });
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
    const actions = [
      ['01-initial', () => page.goto(`${origin}/`, { timeout: 10000 })],
      ['02-filter', () => page.getByRole('combobox', { name: '状态' }).selectOption('PENDING_REVIEW')],
      ['03-page-2', () => page.getByRole('button', { name: '下一页' }).click()],
      ['04-select', () => page.getByRole('button', { name: /^rec-03/ }).click()],
    ];
    const viewport = () => page.evaluate(() => [window.innerWidth, window.innerHeight]);
    for (const [step, action] of actions) {
      try {
        await action();
        await page.locator('main[aria-busy="false"]').waitFor();
      } catch (error) {
        if (error.name !== 'TimeoutError') throw error;
        await page.screenshot({ path: path.join(output, `step-${step}.png`) });
        return { stoppedAt: step, viewport: await viewport(), pageErrors, externalRequests,
          browserVersion: browser.version() };
      }
      await page.screenshot({ path: path.join(output, `step-${step}.png`) });
    }

    const layout = await page.evaluate(() => {
      const visible = element => element?.checkVisibility();
      const select = document.querySelector('select');
      const rowButtons = [...document.querySelectorAll('li button')].filter(visible);
      const summaries = [...document.querySelectorAll('.summary')].filter(visible);
      const detail = document.querySelector('.detail-note');
      const panel = document.querySelector('[aria-label="巡检详情"]');
      const text = selector => {
        const element = document.querySelector(selector);
        return visible(element) ? element.innerText.trim() : '';
      };
      const state = {
        status: visible(select) ? select.value : '',
        statusLabel: visible(select) ? select.selectedOptions[0].text : '',
        page: Number(text('[aria-label="当前页"]')),
        total: Number(text('[aria-label="巡检总数"]')),
        rows: rowButtons.map(button => button.innerText.trim()),
        selected: text('[aria-label="详情编号"]'),
        pressed: rowButtons.filter(button => button.getAttribute('aria-pressed') === 'true')
          .map(button => button.innerText.trim()),
        alerts: [...document.querySelectorAll('[role="alert"]')].filter(visible).map(element => element.innerText),
      };
      const detailText = visible(detail) ? detail.textContent : '';
      const selectedSummary = rowButtons.find(button => button.getAttribute('aria-pressed') === 'true')
        ?.closest('li').querySelector('.summary');

      // Each DOM range locates the painted line independently of the candidate's CSS declarations.
      function lineTops(node, start, end) {
        if (!node) return [];
        const range = document.createRange();
        const tops = new Set();
        for (let index = start; index < end; index += 1) {
          if (node.textContent[index] === '\n') continue;
          range.setStart(node, index);
          range.setEnd(node, index + 1);
          for (const rect of range.getClientRects()) {
            if (rect.width > 0) tops.add(rect.top);
          }
        }
        return [...tops].sort((a, b) => a - b);
      }

      let offset = 0;
      const detailLineTops = [[], [], []];
      for (const [index, segment] of detailText.split('\n', 3).entries()) {
        detailLineTops[index] = lineTops(detail?.firstChild, offset, offset + segment.length);
        offset += segment.length + 1;
      }
      const distinctTops = [...new Set(detailLineTops.flat())].sort((a, b) => a - b);
      const summaryLineTops = summaries.map(summary => lineTops(summary.firstChild, 0, summary.textContent.length));
      const widths = element => ({ client: element.clientWidth, scroll: element.scrollWidth });
      const overflow = ({ client, scroll }) => scroll > client;
      const horizontalWidths = { page: widths(document.documentElement), panel: widths(panel),
        note: visible(detail) ? widths(detail) : null };
      return { state, detailText, selectedSummary: visible(selectedSummary) ? selectedSummary.textContent : '',
        summaryLineTops, detailLineTops, horizontalWidths,
        summaryLines: summaryLineTops.map(tops => tops.length),
        detailLines: detailLineTops.map(tops => tops.map(top => distinctTops.indexOf(top))),
        detailOverflow: overflow(horizontalWidths.panel) || (horizontalWidths.note !== null && overflow(horizontalWidths.note)),
        pageOverflow: overflow(horizontalWidths.page) };
    });
    return { ...layout, viewport: await viewport(), pageErrors, externalRequests, browserVersion: browser.version() };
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
