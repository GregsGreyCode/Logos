// Live feeds (30 Nov): Notifications and Agent conversations (its own page since 13 Dec) refresh on their own (every 10 s while seen, paused
// while the tab is hidden, at once when it is back). Only what arrived since fades in; open rows stay open.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
import { withPrefs } from '../prefs.mjs';
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const now = Date.now() / 1000;
const NAMES = { gary: "Alex's agent", bela: "Sam's agent", household: 'Household agent' };
// 14 Dec: Notifications shows only a shared change that was made (agents' other messages stay in the log), so these are those.
const msg = (id, ago, from, to, text, status, answer = null, kind = 'shared_change') => ({ id, ts: now - ago, from, to, from_name: NAMES[from], to_name: NAMES[to],
  kind, text, urgent: false, status, answer, to_mine: to !== 'bela', from_mine: from !== 'bela' });
const start = () => [
  msg(12, 600, 'bela', 'household', 'Add Saturday dinner at seven to the household calendar, with a note to bring something for the table this time', 'accepted', 'Done'),
  msg(11, 4000, 'gary', 'household', 'Add the bin days to the household calendar', 'accepted', 'Done'),
  msg(10, 90000, 'household', 'bela', 'The boiler service is booked for Thursday', 'delivered', null, 'fyi'),
];
const LIVE = 10000 + 1500;

async function open(opts, hash) {
  const { animations, ...ctxOpts } = opts;
  const ctx = await browser.newContext(ctxOpts);
  if (animations) await withPrefs(ctx, { animations });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const s = { log: start(), calls: 0 };
  await page.route(/\/api\/v2\/noticeboard(\?.*)?$/, (r) => { s.calls += 1; r.fulfill({ json: { waiting: [], log: s.log } }); });
  await page.goto(`${base}/${hash}`); await page.waitForTimeout(2500);
  return { ctx, page, s, errs };
}
const arrive = (s) => s.log.unshift(msg(13, 5, 'gary', 'household', 'Add Movie night on Friday to the household calendar', 'accepted', 'Done'));

// A desktop, Notifications: the list refreshes; only the new rows fade in; open rows stay open.
{
  const { ctx, page, s, errs } = await open({ viewport: { width: 1440, height: 900 } }, '#/noticeboard');
  const rows = page.locator('.feed-days .feed-item');
  ok(await page.locator('.nb-arrived').count() === 0, 'desk: nothing marked as arrived on the first drawing');
  const feedRow = page.locator('.feed-days .feed-item', { hasText: 'Saturday dinner' });
  await feedRow.click(); await page.waitForTimeout(200);
  ok(await feedRow.getAttribute('aria-expanded') === 'true', 'desk: a notification opened');
  const n = await rows.count();
  arrive(s);
  await page.waitForTimeout(LIVE);
  const feedNew = await rows.evaluateAll((rs) => rs.filter((r) => r.classList.contains('nb-arrived')).map((r) => r.textContent));
  ok(await rows.count() === n + 1 && feedNew.length === 1 && feedNew[0].includes('Movie night'), `desk: the new notification without a pull, and only it fades in (${feedNew.length})`);
  ok(await page.locator('.feed-days .feed-item', { hasText: 'Saturday dinner' }).getAttribute('aria-expanded') === 'true', 'desk: the open notification is still open');
  // A hidden tab asks for nothing; back on it, it refreshes at once.
  await page.evaluate(() => { Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'hidden' }); document.dispatchEvent(new Event('visibilitychange')); });
  const before = s.calls;
  await page.waitForTimeout(LIVE);
  ok(s.calls === before, `desk: nothing asked while the tab is hidden (${s.calls - before})`);
  await page.evaluate(() => { Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'visible' }); document.dispatchEvent(new Event('visibilitychange')); });
  await page.waitForTimeout(800);
  ok(s.calls > before, 'desk: back on the tab, it refreshes at once');
  ok(errs.length === 0, `desk: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}

// A desktop, Agent conversations: only the new conversation fades in; an open one stays open.
{
  const { ctx, page, s, errs } = await open({ viewport: { width: 1440, height: 900 } }, '#/noticeboard/log');
  const rows = page.locator('.nb-log-row');
  ok(await rows.count() === 3, `desk log: three conversations to start (${await rows.count()})`);
  await rows.first().locator('.req-toggle').click();
  await page.evaluate(() => { document.querySelector('.nb-log-row').dataset.mark = '1'; });
  await page.waitForTimeout(LIVE);
  ok(await page.locator('.nb-log-row[data-mark="1"]').count() === 1, 'desk log: with nothing new, nothing is redrawn');
  arrive(s);
  await page.waitForTimeout(LIVE);
  const arrived = await rows.evaluateAll((rs) => rs.map((r) => r.classList.contains('fade-up') && r.classList.contains('nb-arrived')));
  ok(JSON.stringify(arrived) === JSON.stringify([true, false, false, false]), `desk log: only the new conversation fades in (${arrived})`);
  ok(await page.locator('.nb-log-row', { hasText: 'Saturday dinner' }).getAttribute('class').then((c) => c.includes('open')), 'desk log: the open conversation is still open');
  ok(errs.length === 0, `desk log: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}

// A phone, the log on its own page: refreshes without pulling down.
{
  const { ctx, page, s, errs } = await open({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }, '#/noticeboard/log');
  const rows = page.locator('.nb-log-row');
  ok(await rows.count() === 3, 'phone log: three to start');
  arrive(s);
  await page.waitForTimeout(LIVE);
  ok(await rows.count() === 4 && await rows.first().evaluate((r) => r.classList.contains('nb-arrived')), `phone log: the new one appears and fades in, no pull needed (${await rows.count()})`);
  await page.screenshot({ path: `${process.argv[2]}/live-log-phone.png` });
  ok(errs.length === 0, `phone log: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}

// Animations off: it still refreshes, nothing fades.
{
  const { ctx, page, s } = await open({ viewport: { width: 1440, height: 900 }, reducedMotion: 'reduce', animations: 'off' }, '#/noticeboard/log');
  arrive(s);
  await page.waitForTimeout(LIVE);
  ok(await page.locator('.nb-log-row').count() === 4, 'Animations off: refreshed');
  ok(await page.locator('.nb-arrived, .feed-item.fade-up, .nb-log-row.fade-up').count() === 0, 'Animations off: nothing fades in');
  await ctx.close();
}
await browser.close();
