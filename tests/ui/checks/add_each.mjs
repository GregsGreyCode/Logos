// A phone's round +, 9 Dec: Lists has one too (New list), in the same place and moved the same way; and "A place on
// each page" (Settings › Layout) lets each page's + be moved on its own ("add_each", "add_at_pages"), each one moved
// with its own Put back, and Put all back for the lot. Off, one place for all, as before (checks/add_move.mjs).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const W = 412, H = 915;
async function open(prefs = {}) {
  const ctx = await browser.newContext({ viewport: { width: W, height: H }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const put = { ...prefs }, sent = [];
  await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json(); me.prefs = { ...(me.prefs || {}), ...put }; await r.fulfill({ json: me }); });
  await page.route('**/api/v2/me/prefs', (r) => { if (r.request().method() === 'PUT') { const b = r.request().postDataJSON(); sent.push(b); Object.assign(put, b); return r.fulfill({ json: { prefs: put } }); } return r.continue(); });
  return { page, errs, put, sent, ctx };
}
const centre = (page, sel) => page.locator(sel).evaluate((e) => { const r = e.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width, r: r.right }; });
const go = async (page, hash, sel) => { await page.goto(`${BASE}/#/${hash}`); await page.waitForSelector(sel); await page.waitForTimeout(700); };
const drag = async (page, from, to) => { await page.mouse.move(from.x, from.y); await page.mouse.down(); await page.waitForTimeout(650); await page.mouse.move(to.x, to.y, { steps: 8 }); await page.waitForTimeout(80); await page.mouse.up(); await page.waitForTimeout(400); };

// 1. Lists has the round +, where the others are; a tap makes a new list; one place for all moves it too.
{
  const { page, errs, ctx } = await open();
  await go(page, 'lists', '.lists-new');
  const c = await centre(page, '.lists-new');
  ok(Math.round(c.w) === 56 && Math.abs(W - c.r - 16) <= 2, `Lists: a round + in the bottom corner (${Math.round(c.w)} px, ${Math.round(W - c.r)} from the edge)`);
  await go(page, 'calendar', '.cal-add');
  const cal = await centre(page, '.cal-add');
  ok(Math.abs(cal.x - c.x) <= 2 && Math.abs(cal.y - c.y) <= 2, 'Lists: in the same place as the Calendar’s');
  await go(page, 'lists', '.lists-new');
  await page.locator('.lists-new').tap(); await page.waitForTimeout(400);
  ok(await page.locator('.lists-dialog').count() === 1, 'Lists: a tap opens New list');
  ok(!errs.length, `no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
{
  const { page, ctx } = await open({ calendar_add_at: { x: 0.25, y: 0.5 } });
  await go(page, 'lists', '.lists-new');
  const c = await centre(page, '.lists-new');
  ok(Math.abs(c.x - 0.25 * W) <= 2 && Math.abs(c.y - 0.5 * H) <= 2, `one place for all: Lists’ + is where the + was put (${Math.round(c.x)}, ${Math.round(c.y)})`);
  await ctx.close();
}
// 2. A place on each page: the Calendar's stays where it was put, Lists' is moved on its own.
{
  const { page, sent, errs, ctx } = await open({ add_each: true, add_at_pages: { calendar: { x: 0.25, y: 0.5 } }, calendar_add_at: { x: 0.7, y: 0.3 } });
  await go(page, 'calendar', '.cal-add');
  const cal = await centre(page, '.cal-add');
  ok(Math.abs(cal.x - 0.25 * W) <= 2 && Math.abs(cal.y - 0.5 * H) <= 2, 'each page: the Calendar’s + is at its own place');
  await go(page, 'lists', '.lists-new');
  const start = await centre(page, '.lists-new');
  ok(Math.abs(W - start.r - 16) <= 2, 'each page: Lists’ + is in its corner, not where the Calendar’s is');
  await drag(page, start, { x: 90, y: 300 });
  const last = sent[sent.length - 1] || {};
  ok(last.add_at_pages && last.add_at_pages.calendar && Math.abs(last.add_at_pages.lists.x - 90 / W) < 0.01 && !('calendar_add_at' in last), `each page: moving Lists’ + keeps its own place and leaves the Calendar’s (${JSON.stringify(last)})`);
  ok(await page.locator('.lists-dialog').count() === 0, 'each page: letting go opens nothing');
  await go(page, 'calendar', '.cal-add');
  const again = await centre(page, '.cal-add');
  ok(Math.abs(again.x - cal.x) <= 2 && Math.abs(again.y - cal.y) <= 2, 'each page: the Calendar’s did not move');
  ok(!errs.length, `no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
// 3. Settings › Layout: the switch, and putting back one or all.
{
  const { page, sent, put, errs, ctx } = await open({ calendar_add_at: { x: 0.25, y: 0.5 } });
  await go(page, 'settings/layout', '.add-each-row');
  ok(/You moved it/.test(await page.locator('.cal-add-back').textContent()) && await page.locator('.add-page-back').count() === 0, 'settings: one place, moved: one Put back');
  await page.locator('#set-add-each').evaluate((el) => (el.closest('label') || el).click()); await page.waitForTimeout(500);
  ok(put.add_each === true && Object.keys(put.add_at_pages || {}).sort().join() === 'calendar,lists,routines', `settings: turned on, each page starts from where the + was (${JSON.stringify(put.add_at_pages)})`);
  ok(await page.locator('.add-page-back').count() === 3 && /Put all back/.test(await page.locator('.cal-add-back').textContent()), 'settings: a Put back for each page moved, and Put all back');
  await page.locator('.add-page-back[data-page="lists"] button', { hasText: 'Put back' }).tap(); await page.waitForTimeout(400);
  ok(!('lists' in put.add_at_pages) && put.add_at_pages.calendar && await page.locator('.add-page-back').count() === 2, 'settings: one page’s + put back, the others stay');
  const allBack = page.locator('.cal-add-back button', { hasText: /^Put (all )?back$/ });
  await allBack.tap(); await page.waitForTimeout(400);
  ok(Object.keys(put.add_at_pages).length === 0 && put.calendar_add_at === null && await page.locator('.add-page-back').count() === 0 && await allBack.isDisabled(), 'settings: Put all back clears every place');
  ok(!errs.length, `no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
