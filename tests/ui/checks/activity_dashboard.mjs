// The Activity dashboard (30 Nov: "better ways of separating, filtering and understanding activity"): tiles
// against the period before, charts with names for screen readers and a table view, filters that change the
// numbers and stay in the link, Today / 7 / 30 days, the admin's All agents; desktop and phone.
// 13 Dec (density): one chart open (runs by day, failures in red on the same bars); the tiles and the other charts behind "More
// charts and figures"; the filters behind one Filters button on every width; only problems get a word in the run list.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2], base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const tileValue = (page, label) => page.locator(`.act-tile[aria-label="${label}"] .act-tile-value`).innerText();
const hash = (page) => decodeURIComponent(page.url().split('#')[1] || '');

const desk = await browser.newPage({ viewport: { width: 1440, height: 900 }, locale: 'en-US' });
await desk.goto(`${base}/#/agents/gary/activity`); await desk.waitForTimeout(1800);
ok(await desk.locator('.act-chart:visible').count() === 1 && await desk.locator('.act-tiles').isHidden() && await desk.locator('.act-filter-more').isHidden(),
  'one chart open; the tiles, the other charts and the filters start folded');
ok(await desk.locator('.act-chart .mark.bad').count() > 0 && await desk.locator('.act-chart .legend').first().innerText().then((t) => /Done/.test(t) && /Failed/.test(t)), 'the one chart draws failures in red on the same bars');
ok(await desk.locator('.run-outcome', { hasText: 'Done' }).count() === 0, 'no "Done" word on a run: only problems get one');
await desk.locator('.st-fold', { hasText: 'More charts and figures' }).click(); await desk.locator('.act-fold').click(); await desk.waitForTimeout(200);
const labels = await desk.locator('.act-tile-label').allInnerTexts();
ok(['Runs', 'Failure rate', 'Typical time', 'Slowest run', 'Waiting for the AI', 'AI computer off'].every((l) => labels.includes(l)),
  `tiles: ${labels.join(', ')}`);
ok(await desk.locator('.act-tile .act-trend').count() >= 5 && /vs the 7 days before/.test(await desk.locator('.act-tiles').innerText()), 'tiles: each compared with the 7 days before');
// 20 Dec: the tiles in three groups; chat answer times; this agent's own use of the model; the slowest run named
const groups = await desk.locator('.act-tiles .act-group-h').allInnerTexts();
ok(JSON.stringify(groups) === JSON.stringify(['Chat answers', 'Runs', 'The model']), `tiles: in groups (${groups.join(', ')})`);
ok(['Typical answer', 'Slow answer', 'First word', 'Writing speed', 'Tokens written', 'Fullest window'].every((l) => labels.includes(l)), 'tiles: chat answers and the model');
{ const typ = await tileValue(desk, 'Typical answer'), slow = await tileValue(desk, 'Slow answer');
  const secs = (t) => { const m = /^(\d+) (s|min)$/.exec(t); return m ? Number(m[1]) * (m[2] === 'min' ? 60 : 1) : NaN; };
  ok(secs(typ) > 0 && secs(slow) >= secs(typ), `chat answers: the typical one (${typ}) and the slow one in ten (${slow})`); }
ok(await tileValue(desk, 'First word') === '6.2 s' && /one in ten after 21 s/.test(await desk.locator('.act-tile[aria-label="First word"]').innerText()), 'chat answers: the first word, and the slow one in ten');
{ const w = await desk.locator('.act-tile[aria-label="Waiting for the AI"]').innerText();
  ok(/3\.4 s/.test(w) && /longest 48 s/.test(w) && !/all agents/.test(w), `the model: waiting is this agent's own (${w.replace(/\n/g, ' · ')})`); }
ok(await tileValue(desk, 'Writing speed') === '13' && /tokens a second/.test(await desk.locator('.act-tile[aria-label="Writing speed"]').innerText()), 'the model: how fast it wrote');
{ const t = await desk.locator('.act-tile[aria-label="Tokens written"]').innerText(); ok(/288k/.test(t) && /13M read/.test(t) && /427 requests/.test(t), `the model: tokens written and read (${t.replace(/\n/g, ' · ')})`); }
{ const t = await desk.locator('.act-tile[aria-label="Fullest window"]').innerText(); ok(/71%/.test(t) && /typically 34% of 101k tokens/.test(t), `the model: how full its window got (${t.replace(/\n/g, ' · ')})`); }
ok(/the whole household/.test(await desk.locator('.act-tile[aria-label="AI computer off"]').innerText()), 'the model: the AI computer off is said to be the whole household\'s');
{ const t = await desk.locator('.act-tile[aria-label="Slowest run"] .act-tile-sub').innerText(); ok(/\S+ · .*\d{1,2}:\d{2}/.test(t), `runs: the slowest run is named, with when (${t})`); }
// the scheduled jobs: each with its runs, failures, usual time and last run; a name filters the page to it
{ const rows = await desk.locator('.act-job-row').count(), first = await desk.locator('.act-job-row').first().innerText();
  ok(rows >= 2 && /\d+ runs? · .* · last /.test(first.replace(/\n/g, ' ')), `scheduled jobs: a line each, with its runs, failures, usual time and last run (${rows}; ${first.replace(/\n/g, ' ')})`);
  ok(/[1-9]\d* failed or missed/.test(first) && await desk.locator('.act-job-row').first().locator('.act-bad').count() >= 1, 'scheduled jobs: the ones with trouble first, in red and in words');
  const nameOf = await desk.locator('.act-job-pick').first().innerText();
  await desk.locator('.act-job-pick').first().click(); await desk.waitForTimeout(300);
  ok(hash(desk).replace(/\+/g, " ").includes(`job=${nameOf}`) && await desk.locator('.act-job-row').count() === 1, `scheduled jobs: a name filters the page to that job (${hash(desk)})`);
  await desk.locator('.act-job-pick').first().click(); await desk.waitForTimeout(300);
  ok(!/job=/.test(hash(desk)), 'and again puts every job back'); }
{ const ticks = await desk.locator('.act-chart[aria-label="Chat answers by day"] svg text.tick').evaluateAll((els) => els.map((e) => e.textContent));
  ok(await desk.locator('.act-chart[aria-label="Chat answers by day"] .mark').count() > 3 && ticks.includes('1 min') && ticks[0] === '0' && !ticks.some((t) => /\d\.\d/.test(t)), `a chart of chat answer times by day, its axis in clock steps (${ticks.slice(0, 5).join(', ')})`); }
// "failed or missed" up top is a button: only those runs, and back
{ const b = desk.locator('.activity-today button.act-fig'); await b.click(); await desk.waitForTimeout(300);
  ok(/problems=1/.test(hash(desk)), `the failed or missed figure shows only those runs (${hash(desk)})`);
  await desk.locator('.activity-today button.act-fig').click(); await desk.waitForTimeout(300);
  ok(!/problems/.test(hash(desk)), 'and again shows every run'); }
const runs7 = Number((await tileValue(desk, 'Runs')).replace(/,/g, ''));
ok(runs7 === await desk.evaluate(async () => (await (await fetch('/api/v2/agents/gary/timeline?days=7')).json()).runs.length), `tiles: runs counts the range (${runs7})`);
const titles = await desk.locator('.act-chart > h2').allInnerTexts();
ok(['Runs by day', 'Runs by day and kind', 'Busy hours', 'How long runs take'].every((t) => titles.includes(t)), `charts: ${titles.join(', ')}`);
const named = await desk.$$eval('.act-chart svg[role="img"]', (els) => els.every((e) => e.getAttribute('aria-label') && e.querySelector('title')));
ok(named && await desk.locator('.act-chart svg[role="img"]').count() >= 3, 'charts: every chart is named for screen readers');
ok(await desk.locator('.act-chart .legend').first().isVisible() && await desk.locator('.act-chart').first().locator('details.act-table').count() === 1, 'charts: a legend and a table view');
ok(await desk.locator('.act-chart .hit[aria-label^="Nov"], .act-chart .hit[aria-label*=" "]').count() >= 7, 'charts: each day can be focused and read');
await desk.locator('.act-chart .hit').nth(6).hover(); await desk.waitForTimeout(150);
ok(await desk.locator('.act-chart .chart-tip:not([hidden])').count() === 1, 'charts: hovering a day shows its numbers');
await desk.screenshot({ path: `${out}/desk/activity-dashboard.png`, fullPage: true });

// Filters: they change the numbers, the charts and the list, and the link.
await desk.locator('.act-chip', { hasText: 'Failed' }).click(); await desk.waitForTimeout(400);
ok(/outcome=failed/.test(hash(desk)), `filters: in the link (${hash(desk)})`);
const failedRuns = Number(await tileValue(desk, 'Runs'));
ok(failedRuns > 0 && failedRuns < runs7, `filters: the Runs tile counts only failures (${failedRuns} of ${runs7})`);
const pills = await desk.locator('.run-outcome').allInnerTexts();
ok(pills.length > 0 && pills.every((p) => p === 'Failed'), `filters: the list shows only failures (${[...new Set(pills)].join(', ')})`);
ok(await desk.locator('.act-chip', { hasText: 'Failed' }).getAttribute('aria-pressed') === 'true', 'filters: the chip says it is on');
await desk.locator('.act-chip', { hasText: 'Failed' }).click(); await desk.waitForTimeout(300);
await desk.locator('.act-chip', { hasText: 'Scheduled jobs' }).click(); await desk.waitForTimeout(300);
const labelsJobs = await desk.locator('.run-label').allInnerTexts();
ok(labelsJobs.length && labelsJobs.every((l) => l !== 'Chat reply'), 'filters: a kind keeps only its runs');
ok(await desk.locator('.act-chart', { hasText: 'and kind' }).locator('.legend').count() === 0, 'filters: one kind, one colour, no legend');
await desk.selectOption('.act-job select', 'Morning briefing (weekdays)'); await desk.waitForTimeout(300);
ok((await desk.locator('.run-label').allInnerTexts()).every((l) => l === 'Morning briefing (weekdays)') && /job=Morning[+ ]briefing/.test(hash(desk)), 'filters: one job');
await desk.locator('.act-clear').click(); await desk.waitForTimeout(300);
ok(!/kind=|job=/.test(hash(desk)) && Number(await tileValue(desk, 'Runs')) === runs7, 'filters: Clear filters puts everything back');

// Ranges.
await desk.locator('.act-seg', { hasText: '30 days' }).click(); await desk.waitForTimeout(800);
const runs30 = Number((await tileValue(desk, 'Runs')).replace(/,/g, ''));
ok(/range=30/.test(hash(desk)) && runs30 > runs7, `range: 30 days (${runs30} runs)`);
ok(/the 30 days before/.test(await desk.locator('.act-tiles').innerText()), 'range: compared with the 30 days before');
await desk.locator('.act-seg', { hasText: 'Today' }).click(); await desk.waitForTimeout(800);
const todayTitles = await desk.locator('.act-chart > h2').allInnerTexts();
ok(todayTitles.includes('Runs by hour') && !todayTitles.includes('Busy hours'), `range: Today is by hour (${todayTitles.join(', ')})`);
ok(/vs yesterday|Same as yesterday/.test(await desk.locator('.act-tiles').innerText()), 'range: Today against yesterday');
ok(await desk.locator('.run-day').count() === 1, 'range: Today lists today');

// A link with filters opens as it was left.
await desk.goto(`${base}/#/agents/gary/activity?range=30&problems=1`); await desk.reload(); await desk.waitForTimeout(1800);
ok(await desk.locator('.act-seg.on').innerText() === '30 days' && await desk.locator('.act-chip', { hasText: 'Only problems' }).getAttribute('aria-pressed') === 'true',
  'link: a filtered view can be shared');
const probs = await desk.locator('.run-outcome').allInnerTexts();
ok(probs.length && probs.every((p) => ['Failed', 'Missed', 'Queued'].includes(p)), `link: only problems (${[...new Set(probs)].join(', ')})`);

// The admin: every agent side by side.
await desk.goto(`${base}/#/agents/gary/activity`); await desk.reload(); await desk.waitForTimeout(1500);
await desk.locator('.activity-agents .chip-pill', { hasText: 'All agents' }).click(); await desk.waitForTimeout(1200);
const rowsAll = await desk.locator('.act-all tbody tr').count();
ok(rowsAll === 3 && /all=1/.test(hash(desk)), `admin: All agents side by side (${rowsAll})`);
await desk.screenshot({ path: `${out}/desk/activity-all.png`, fullPage: true });

// Light theme.
await desk.goto(`${base}/#/agents/gary/activity`); await desk.reload(); await desk.waitForTimeout(1500);
await desk.evaluate(() => document.documentElement.setAttribute('data-theme', 'light')); await desk.waitForTimeout(200);
const fill = await desk.$eval('.act-chart .mark.k1', (e) => getComputedStyle(e).fill);
ok(fill === 'rgb(42, 120, 214)', `light: the chart takes the light colours (${fill})`);
await desk.screenshot({ path: `${out}/desk/activity-dashboard-light.png`, fullPage: true });

// Phone.
const phone = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: 'en-US' });
await phone.goto(`${base}/#/agents/household/activity`); await phone.waitForTimeout(2000);
await phone.locator('.st-fold', { hasText: 'More charts and figures' }).tap(); await phone.waitForTimeout(200);
const wide = await phone.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
ok(wide <= 0, `phone: nothing runs off the side (${wide}px)`);
// Kinds and outcomes fold behind Filters on a phone (30 Nov): hidden at first, shown by one tap.
ok(await phone.locator('.act-filter-more').isHidden() && await phone.locator('.act-fold').isVisible(), 'phone: kinds and outcomes fold behind Filters');
await phone.locator('.act-fold').tap(); await phone.waitForTimeout(300);
ok(await phone.locator('.act-filter-more').isVisible() && await phone.locator('.act-fold').getAttribute('aria-expanded') === 'true', 'phone: Filters opens them');
const small = await phone.$$eval('.act-chip, .act-seg, .act-job select, .act-fold', (els) => els.filter((e) => e.getBoundingClientRect().height < 44).length);
ok(small === 0, `phone: every filter is big enough to tap (${small} too small)`);
const cols = await phone.$eval('.act-tile-row', (e) => getComputedStyle(e).gridTemplateColumns.split(' ').length);
ok(cols === 2, `phone: tiles two by two (${cols})`);
const inside = await phone.$$eval('.act-chart, .act-tile', (els) => els.every((e) => e.getBoundingClientRect().right <= innerWidth));
ok(inside, 'phone: tiles and charts fit the screen');
await phone.locator('.act-chip', { hasText: 'Chats' }).tap(); await phone.waitForTimeout(400);
ok(/kind=chat/.test(hash(phone)), 'phone: a filter is a tap');
await phone.locator('.act-clear').tap(); await phone.waitForTimeout(400);
await phone.locator('.act-charts').screenshot({ path: `${out}/activity-charts-phone.png` });
await phone.screenshot({ path: `${out}/activity-dashboard-phone.png`, fullPage: true });
// Phone scroll (13 Dec): about 2,200 px at most, with the fake data (it was 4,942).
{
  const p = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: 'en-US' });
  await p.goto(`${base}/#/agents/gary/activity`); await p.waitForSelector('.run-day', { timeout: 10000 }); await p.waitForTimeout(800);
  const tall = await p.evaluate(() => Math.max(document.documentElement.scrollHeight, ...[...document.querySelectorAll('*')].filter((e) => e.scrollHeight > e.clientHeight + 50 && /auto|scroll/.test(getComputedStyle(e).overflowY)).map((e) => e.scrollHeight)));
  ok(tall < 2250, `phone: Activity scrolls ${tall} px (under 2,250)`);
  await p.close();
}
await browser.close();
