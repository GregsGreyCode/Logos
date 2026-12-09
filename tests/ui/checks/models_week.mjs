// The Models page's week (9 Dec; gateway/ui/models-week.js, gateway/model_stats.py): seven blocks a person can add to
// the page. Each says its figures in words a person reads, its charts answer to the pointer and the keyboard and have a
// table, nothing spills on a phone or a desktop, and an empty week says so instead of drawing nothing.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const URL = `http://127.0.0.1:${process.env.PORT || 8779}/#/models`;
const IDS = ['week', 'usage', 'context', 'busy', 'tools', 'there', 'gpu'];
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [label, opts] of [['desktop', { viewport: { width: 1600, height: 1000 } }], ['phone', { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true }]]) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/me', async (route) => { const r = await route.fetch(); const d = await r.json(); d.prefs.models_shown = IDS; await route.fulfill({ json: d }); });
  await page.goto(URL); await page.waitForSelector('[data-widget="gpu"]:not(.off)'); await page.waitForTimeout(2000);
  const text = async (id) => (await page.locator(`[data-widget="${id}"]`).innerText()).replace(/\s+/g, ' ');
  ok(/First word 2\.4 s slowest 1 in 20: 38 s · worst 2 min/i.test(await text('week')), `${label}: the wait for the first word, its slow ones and its worst`);
  ok(/Failed 11 of 224 requests/i.test(await text('week')) && /5 the model was off · 3 the connection dropped · 1 thinking went in circles · 2 ran out of room/.test(await text('week')), `${label}: what failed, and why, in words`);
  ok(/By agent/i.test(await text('usage')) && /1 h 42 min/.test(await text('usage')) && /Scheduled work 65 min/.test(await text('usage')) && /Sub-agents/.test(await text('usage')), `${label}: who used the model, by agent and by what asked`);
  ok(/95 %/.test(await text('context')) && /largest 112,500 of 118,784 tokens/.test(await text('context')) && /7 near the limit/.test(await text('context')), `${label}: how full each window got`);
  ok(await page.locator('[data-widget="context"] .m-bar.hot').count() === 1, `${label}: only the window near its limit is marked`);
  ok(/Steps per answer 1\.9/i.test(await text('tools')) && /terminal 54/.test(await text('tools')) && /5 reported a failure/.test(await text('tools')) && /logos web · weather/.test(await text('tools')), `${label}: tools: steps per answer, which are used, which fail, by plain names`);
  ok(/There 93\.2 %/i.test(await text('there')) && /Lost to games 8 h 50 min/i.test(await text('there')) && /Loaded 9 times usually 45 s/i.test(await text('there')), `${label}: time the model was not there, and loading`);
  // the hour chart: a tooltip by pointer or keyboard, and the same as a table
  const hit = page.locator('[data-widget="busy"] svg .hit').nth(19);
  await hit.focus(); await page.waitForTimeout(150);
  ok(/19:00/.test(await page.locator('[data-widget="busy"] .chart-tip').innerText()) && /25 requests/.test(await page.locator('[data-widget="busy"] .chart-tip').innerText()), `${label}: an hour says its requests and waits when focused`);
  ok(await page.locator('[data-widget="busy"] svg .mark').count() === 20 && await page.locator('[data-widget="busy"] .legend').count() === 0, `${label}: one mark per hour with requests, one series, no legend`);
  const tb = page.locator('[data-widget="busy"] button', { hasText: 'Show as a table' });
  await (opts.hasTouch ? tb.tap() : tb.click()); await page.waitForTimeout(150);
  ok(await page.locator('[data-widget="busy"] table tbody tr').count() === 7, `${label}: the week as a table, a row a day`);
  // the GPU: three small charts, one axis each; the line breaks where the PC was not seen
  ok(await page.locator('[data-widget="gpu"] svg.chart').count() === 3, `${label}: memory, temperature and power each on a chart of its own`);
  ok((await page.locator('[data-widget="gpu"] .mw-line').first().getAttribute('d')).split('M').length - 1 === 2, `${label}: nothing is drawn across the time the PC was off`);
  ok(/14\.\d GB/.test(await page.locator('[data-widget="gpu"] .mw-end').first().textContent()), `${label}: the newest value is named at the line's end`);
  const g = page.locator('[data-widget="gpu"] svg .hit').first();
  await g.focus(); await page.keyboard.press('ArrowLeft'); await page.waitForTimeout(150);
  ok(/GB/.test(await page.locator('[data-widget="gpu"] .chart-tip').first().innerText()), `${label}: the line answers to the keyboard`);
  const spill = await page.$$eval('.arr-board > .home-widget:not(.off)', (els) => els.filter((e) => { const R = e.getBoundingClientRect(); return [...e.querySelectorAll('*')].some((d) => { const r = d.getBoundingClientRect(); return r.width && !d.closest('[hidden], .visually-hidden, .chart-tip, .table-box') && (r.right > R.right + 1 || r.left < R.left - 1); }); }).map((e) => e.dataset.widget));
  ok(spill.length === 0 && await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: nothing spills out of a block or the screen (${spill.join(', ') || 'none'})`);
  await page.screenshot({ path: `${OUT}/models_week_${label}.png`, fullPage: true });
  ok(errs.length === 0, `${label}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
{ // an empty week, and blocks nobody added
  const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  let shown = IDS;
  await page.route('**/api/v2/me', async (route) => { const r = await route.fetch(); const d = await r.json(); if (shown) d.prefs.models_shown = shown; await route.fulfill({ json: d }); });
  const zero = { n: 0, median: null, p95: null, worst: null };
  await page.route('**/api/v2/models/stats', (route) => route.fulfill({ json: { days: 7, since: Date.now() / 1000 - 60, requests: 0, answered: 0, first: zero, first_with_wait: zero, reply: zero,
    failures: { model_off: 0, dropped: 0, loop_cut: 0, error: 0, cut: 0, stopped: 0, total: 0, tools: 0 }, who: [], agents: [], context: [], hours: Array.from({ length: 24 }, (_, hour) => ({ hour, requests: 0, wait: 0, worst: 0 })), daily: [],
    tools: { steps: 0, answers: 0, per_answer: null, used: 0, failed: 0, top: [], known: false }, availability: { watched_s: 0, lost_s: 0, up: null, game_s: 0, off_s: 0 }, loads: { n: 0, median_s: null, total_s: 0, last: [] }, gpu: [] } }));
  await page.goto(URL); await page.waitForSelector('[data-widget="gpu"]:not(.off)'); await page.waitForTimeout(1500);
  const all = (await page.locator('.arr-board').innerText()).replace(/\s+/g, ' ');
  ok(/No requests yet\./.test(all) && /Nothing measured yet\./.test(all) && /Not measured yet/.test(all) && /Counted from 9 December/.test(all), 'an empty week says so in every block');
  ok(await page.locator('.arr-board svg.chart').count() === 0 && /Since /.test(all), 'no empty chart is drawn; a young ledger says since when');
  shown = null;
  await page.reload(); await page.waitForSelector('.arr-board > .home-widget'); await page.waitForTimeout(1500);
  ok(await page.locator('[data-widget="week"]:not(.off)').count() === 0, 'the new blocks are not on the page until someone adds them');
  await page.locator('.m-band .home-edit-link').click(); await page.waitForTimeout(400);
  ok(await page.getByRole('button', { name: 'Add How replies went' }).count() === 1 && await page.getByRole('button', { name: 'Add GPU, last 24 hours' }).count() === 1, 'and Edit offers them');
  ok(errs.length === 0, `no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
