// 16 Dec: the AI computer's off periods are one line a day ("AI computer was off 3 times · 5.2 h in all"), each span
// shown once the row is opened; one still going on is its own live line; items shaped as before 16 Dec (an off and
// an on event) still make one row, and nothing breaks.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
const midnight = new Date(); midnight.setHours(0, 0, 0, 0);
const t0 = midnight.getTime() / 1000, now = Date.now() / 1000, h = 3600;
const at = (x) => Math.min(t0 + x, now - 60);               // early in the morning the test's times stay in the past
const spans = [[at(60), at(120)], [at(180), at(240)], [at(300), at(360)]];
await page.route('**/api/v2/notifications', async (route) => { const r = await route.fetch(); const d = await r.json();
  d.items = d.items.filter((i) => i.kind !== 'ai');
  d.items.unshift(
    { id: 'ai:live', kind: 'ai', type: 'problem', up: false, ts: now - 120, title: 'AI computer is off', text: 'Messages wait until it is back.' },
    { id: 'ai-day:today', kind: 'ai', type: 'update', up: true, ts: spans[2][1], spans, off_s: 180, title: 'AI computer was off 3 times', text: '3 min in all' },
    // as before 16 Dec, two days ago: an off event and its return
    { id: 'ai:1', kind: 'ai', type: 'update', up: false, ts: t0 - 2 * 86400 + 10 * h, title: 'AI computer off', text: 'It came back on.' },
    { id: 'ai:2', kind: 'ai', type: 'update', up: true, ts: t0 - 2 * 86400 + 11 * h, title: 'AI computer back on', text: 'The agents answer again.' });
  await route.fulfill({ json: d }); });
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/noticeboard`); await page.waitForTimeout(2200);
const day = page.locator('.feed-days .feed-item', { hasText: 'AI computer was off 3 times' });
ok(await day.count() === 1, 'one line for the day\'s three off periods');
ok(/in all/.test(await day.locator('.feed-text').innerText()), `it says how long in all (${await day.locator('.feed-text').innerText()})`);
ok(!(await day.locator('.feed-detail').isVisible()), 'the spans stay folded');
await day.click(); await page.waitForTimeout(300);
const detail = await day.locator('.feed-detail').innerText().catch(() => '');
ok(await day.locator('.feed-detail').isVisible() && detail.split(',').length === 3, `opened, each span shows (${detail})`);
ok(await page.locator('.feed-days .feed-item.type-problem', { hasText: 'AI computer is off' }).count() === 1, 'one still going on is its own live line');
const needs = await page.locator('section[aria-label="Needs you"] .feed-item').allInnerTexts();
ok(!needs.some((t) => t.includes('AI computer')), 'none of it is under Needs you');
ok(await page.locator('.feed-days .feed-item', { hasText: /^AI computer was off$/ }).count() + await page.locator('.feed-days .feed-item .feed-title', { hasText: /^AI computer was off$/ }).count() >= 1, 'an older off-and-on pair is still one row');
ok(await page.locator('.feed-days .feed-item', { hasText: 'AI computer back on' }).count() === 0, 'no row for its return alone');
await page.screenshot({ path: `${process.argv[2]}/ai-off-one-line.png` });
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
