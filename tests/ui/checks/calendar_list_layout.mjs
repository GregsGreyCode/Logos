// The Calendar's List (Greg, 2 Dec): on a wide screen the days in rows, read left to right then down (two to a row at
// 1920, three at 2560, one column at 1440 and on a phone), the days in a row the same width and top; a span beside the
// range (2 weeks · 4 weeks · 3 months, four weeks unless chosen) that sets the range, its title and what ‹ › step by,
// kept with your login (it survives a reload); on a phone it fits. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2] || '.';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const pad = (n) => String(n).padStart(2, '0');
const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const today = iso(new Date());
const plusDays = (k, n) => { const d = new Date(`${k}T12:00:00`); d.setDate(d.getDate() + n); return iso(d); };
const plusMonths = (k, n) => { const d = new Date(`${k}T12:00:00`); const day = d.getDate(); d.setDate(1); d.setMonth(d.getMonth() + n);
  d.setDate(Math.min(day, new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate())); return iso(d); };

// The person's prefs as the server keeps them: what is PUT comes back with /api/v2/me, after a reload too.
async function withPrefs(ctx, saved) {
  await ctx.route('**/api/v2/me/prefs', async (r) => {
    if (r.request().method() === 'PUT') Object.assign(saved, JSON.parse(r.request().postData() || '{}'));
    r.fulfill({ json: { ok: true } });
  });
  await ctx.route('**/api/v2/me', async (r) => {
    const res = await r.fetch(); const me = await res.json();
    me.prefs = { ...me.prefs, ...saved };
    r.fulfill({ response: res, json: me });
  });
}
const cards = (page) => page.$$eval('.cal-agenda > .cal-col', (els) => els.map((e) => { const r = e.getBoundingClientRect();
  return { day: e.dataset.day, x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) }; }));
// Drawn: the list is there (with days, when it should have them) and nothing is loading (4 Dec: a fixed 1.3 s found no days on a
// busy machine).
const drawn = async (page, days = false) => { await page.locator(days ? '.cal-agenda > .cal-col' : '.cal-agenda').first().waitFor({ state: days ? 'visible' : 'attached', timeout: 15000 });
  await until(async () => !(await page.locator('.cal-body .loading').count()), 15000); };
const hashIs = (page, want) => until(async () => (await page.evaluate(() => location.hash)) === want);
for (const [w, hgt, per] of [[1920, 1080, 2], [2560, 1440, 3], [1440, 900, 1], [1280, 800, 1]]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt } });
  const saved = {}; await withPrefs(ctx, saved);
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/calendar/list/${today}`); await drawn(page, true);
  const c = await cards(page);
  const row0 = c.filter((k) => Math.abs(k.y - c[0].y) < 2);
  const sorted = c.every((k, i) => i === 0 || k.day > c[i - 1].day);
  if (per === 1) ok(c.length >= 3 && new Set(c.map((k) => k.x)).size === 1, `${w}: one column (${c.length} days)`);
  else {
    ok(row0.length === per && row0.every((k, i) => i === 0 || k.x > row0[i - 1].x), `${w}: ${per} days to a row (${row0.length} in the first)`);
    const next = c[per];
    ok(next && Math.abs(next.x - c[0].x) < 2 && next.y > c[0].y + c[0].h - 2, `${w}: the next row starts under the first day (reading order)`);
    ok(sorted, `${w}: the days in date order, left to right then down, as the page reads`);
    ok(new Set(c.map((k) => k.w)).size === 1, `${w}: the days are the same width (${[...new Set(c.map((k) => k.w))]})`);
    const rows = {}; for (const k of c) (rows[k.y] ||= []).push(k.h);
    ok(Object.values(rows).every((hs) => new Set(hs).size === 1), `${w}: the days in a row are as tall as each other, tops in line`);
    ok(await page.locator(`.cal-agenda > .cal-col.today[data-day="${today}"]`).count() === 1 && c[0].day === today, `${w}: today first, marked`);
    const aside = await page.locator('.cal-aside-month').boundingBox();
    ok(aside && aside.x > Math.max(...c.map((k) => k.x + k.w)), `${w}: the month beside them stays on the right`);
    // Its day heading still opens that day's card over the month.
    await page.locator('.cal-agenda > .cal-col').nth(1).locator('.cal-col-head').click();
    ok(await until(async () => (await page.evaluate(() => location.hash)).startsWith(`#/calendar/month/${c[1].day}`) && await page.locator('.cal-day-popup').isVisible()), `${w}: a day's heading opens its card over the month`);
    await page.keyboard.press('Escape');
  }
  if (w === 1920) {
    await page.goto(`${BASE}/#/calendar/list/${today}`); await drawn(page, true);
    const span = page.locator('.cal-span');
    ok(await span.isVisible() && (await span.locator('[aria-checked="true"]').innerText()).trim() === '4 weeks', `${w}: the span is there, 4 weeks unless chosen`);
    // (Greg, 3 Dec: one design at every width) first over the days, under the calendars, at their left edge
    const kb = await page.locator('.cal-keyrow').boundingBox(), sb = await span.boundingBox(), ab = await page.locator('.cal-agenda').boundingBox();
    ok(sb.y >= kb.y + kb.height - 1 && sb.y + sb.height <= ab.y + 1 && Math.abs(sb.x - ab.x) < 2, `${w}: first over the days, under the calendars`);
    const t4 = await page.locator('.cal-title').textContent(), n4 = await page.locator('.cal-agenda > .cal-col').last().getAttribute('data-day');
    const asked = []; page.on('request', (r) => { if (r.url().includes('/api/v2/calendar?')) asked.push(new URL(r.url()).search); });
    await span.locator('[data-span="3m"]').click();
    await until(async () => (await page.locator('.cal-title').textContent()).trim() !== t4.trim()); await drawn(page);
    ok(asked.length === new Set(asked).size, `${w}: 3 months asks no month twice (${asked.length} asked: ${asked.join(' ')})`);
    const t3 = (await page.locator('.cal-title').textContent()).trim();
    const end3 = plusDays(plusMonths(today, 3), -1);
    const words = (k, o) => new Date(`${k}T12:00:00`).toLocaleDateString([], o);
    ok(t3 !== t4 && t3.includes(words(end3, { day: 'numeric', month: 'short' })), `${w}: 3 months runs to ${end3} (${t3})`);
    ok(await page.locator('.cal-step[aria-label="Next 3 months"]').count() === 1, `${w}: › says "Next 3 months"`);
    ok(saved.calendar_list === '3m', `${w}: the choice is saved with your login (${JSON.stringify(saved)})`);
    ok((await page.locator('.cal-agenda > .cal-col').last().getAttribute('data-day')) >= n4 && !(await page.locator('.cal-body .loading').count()), `${w}: it lists past the 4 weeks, drawn from what is kept`);
    await page.screenshot({ path: `${OUT}/desk/calendar-list-${w}-3m.png` });
    await page.locator('.cal-step[aria-label="Next 3 months"]').click();
    ok(await hashIs(page, `#/calendar/list/${plusMonths(today, 3)}`), `${w}: › steps 3 months (${await page.evaluate(() => location.hash)})`);
    await page.locator('.cal-step[aria-label="Previous 3 months"]').click(); await hashIs(page, `#/calendar/list/${today}`); await drawn(page);
    await span.locator('[data-span="2w"]').click();
    await page.locator('.cal-step[aria-label="Next 2 weeks"]').waitFor({ timeout: 8000 }).catch(() => {}); await drawn(page);
    const t2 = (await page.locator('.cal-title').textContent()).trim();
    ok(t2.includes(words(plusDays(today, 13), { day: 'numeric' })) && await page.locator('.cal-step[aria-label="Next 2 weeks"]').count() === 1, `${w}: 2 weeks (${t2})`);
    await page.locator('.cal-step[aria-label="Next 2 weeks"]').click();
    ok(await hashIs(page, `#/calendar/list/${plusDays(today, 14)}`), `${w}: › steps 2 weeks`);
    // A reload: the choice comes back from the login.
    await page.reload(); await drawn(page);
    ok((await page.locator('.cal-span [aria-checked="true"]').innerText()).trim() === '2 weeks' && await page.locator('.cal-step[aria-label="Next 2 weeks"]').count() === 1, `${w}: the choice survives a reload`);
    await page.locator('.cal-views button', { hasText: 'Month' }).click();
    ok(await until(() => page.locator('.cal-span').isHidden()), `${w}: no span in Month`);
  }
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${w}: nothing sideways`);
  ok(!errs.length, `${w}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}

// Phone: one column; the span on its own row over the days (under Month · List and the calendars), inside the screen.
{
  const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
  const saved = {}; await withPrefs(ctx, saved);
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/calendar/list/${today}`); await drawn(page, true);
  const c = await cards(page);
  ok(c.length >= 3 && new Set(c.map((k) => k.x)).size === 1, `phone: one column (${c.length} days)`);
  const fit = await page.evaluate(() => { const s = document.querySelector('.cal-span'), v = document.querySelector('.cal-views');
    const r = s.getBoundingClientRect(), t = v.getBoundingClientRect();
    const k = document.querySelector('.cal-keyrow').getBoundingClientRect(), a = document.querySelector('.cal-agenda').getBoundingClientRect();
    return { inside: r.left >= 0 && r.right <= innerWidth, below: r.top >= t.bottom - 1 && r.top >= k.bottom - 1 && r.bottom <= a.top + 1, buttons: [...s.children].every((b) => b.scrollWidth <= b.clientWidth + 1 && b.getBoundingClientRect().height >= 30) }; });
  ok(fit.inside && fit.below && fit.buttons, `phone: the span fits, over the days, no word cut (${JSON.stringify(fit)})`);
  await page.locator('.cal-span [data-span="3m"]').tap();
  ok(await until(async () => /–/.test(await page.locator('.cal-title').textContent()) && saved.calendar_list === '3m'), `phone: 3 months chosen (${await page.locator('.cal-title').textContent()})`);
  ok(await page.$eval('.cal-title-text', (t) => t.scrollWidth <= t.clientWidth + 1), `phone: the 3 months' range is not cut short`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'phone: nothing sideways');
  await page.screenshot({ path: `${OUT}/calendar-list-phone.png` });
  ok(!errs.length, `phone: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
