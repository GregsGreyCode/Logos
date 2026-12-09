// A phone's round + can be moved (the Calendar's, a request, 6 Dec; every page's, 7 Dec; gateway/ui/add-move.js): hold it, drag it,
// and where it is let go is kept with the login ("calendar_add_at", the centre as fractions of the screen) and used again.
// A tap still opens the form; the release after a hold does not. It stays inside the screen, between the bars. Settings ›
// Layout puts it back. A computer's Add does not move. The Routines + is in the same place and moves the same way.
// Screenshots: $OUT/calendar-add-moved.png, $OUT/routines-add-moved.png. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

async function open(prefs = {}, viewport = { width: 412, height: 915 }, mobile = true) {
  const ctx = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: mobile ? 2 : 1 });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const put = { ...prefs }, sent = [];
  await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json();
    me.prefs = { ...(me.prefs || {}), ...put }; await r.fulfill({ json: me }); });
  await page.route('**/api/v2/me/prefs', (r) => { if (r.request().method() === 'PUT') { const b = r.request().postDataJSON(); sent.push(b); Object.assign(put, b); return r.fulfill({ json: { prefs: put } }); } return r.continue(); });
  return { page, errs, put, sent, ctx };
}
const centre = (page) => page.locator('.cal-add').evaluate((e) => { const r = e.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2, l: r.left, t: r.top, r: r.right, b: r.bottom }; });
const cal = async (page) => { await page.goto(`${BASE}/#/calendar`); await page.waitForSelector('.cal-add'); await page.waitForTimeout(700); };
const hold = async (page, from, to, steps = 8) => {
  await page.mouse.move(from.x, from.y); await page.mouse.down(); await page.waitForTimeout(650);
  await page.mouse.move(to.x, to.y, { steps }); await page.waitForTimeout(80);
};

// 1. A phone: a tap adds, a hold and a drag moves, and the place is saved
{
  const { page, errs, sent, ctx } = await open();
  await cal(page);
  const start = await centre(page);
  ok(Math.abs(412 - start.r - 16) <= 2, `until moved, Add is where it always is (${Math.round(start.l)}–${Math.round(start.r)})`);
  await page.locator('.cal-add').tap(); await page.waitForTimeout(400);
  ok(await page.locator('.cal-editor').count() === 1, 'a tap opens the form to add an event');
  await page.keyboard.press('Escape'); await page.waitForTimeout(500);
  if (await page.locator('.cal-editor').count()) { await page.goBack(); await page.waitForTimeout(500); }

  // a quick drag (no hold) moves nothing
  await page.mouse.move(start.x, start.y); await page.mouse.down(); await page.mouse.move(120, 400, { steps: 5 }); await page.mouse.up(); await page.waitForTimeout(200);
  const same = await centre(page);
  ok(Math.abs(same.x - start.x) < 1 && Math.abs(same.y - start.y) < 1 && sent.length === 0, 'a drag without holding first moves nothing');
  if (await page.locator('.cal-editor').count()) { await page.keyboard.press('Escape'); await page.waitForTimeout(400); }

  await hold(page, start, { x: 100, y: 500 });
  ok(await page.locator('.cal-add.moving').count() === 1, 'held, it comes loose (shown lifted)');
  const mid = await centre(page);
  ok(Math.abs(mid.x - 100) <= 2 && Math.abs(mid.y - 500) <= 2, `it follows the finger (${Math.round(mid.x)}, ${Math.round(mid.y)})`);
  await page.mouse.up(); await page.waitForTimeout(400);
  ok(await page.locator('.cal-add.moving').count() === 0 && await page.locator('.cal-editor').count() === 0, 'let go, it stays there and no form opens');
  const at = sent.length && sent[sent.length - 1].calendar_add_at;
  ok(sent.length === 1 && at && Math.abs(at.x - 100 / 412) < 0.01 && Math.abs(at.y - 500 / 915) < 0.01, `the place is saved with the login as fractions of the screen (${JSON.stringify(at)})`);
  await page.screenshot({ path: `${OUT}/calendar-add-moved.png` });
  await page.locator('.cal-add').tap(); await page.waitForTimeout(400);
  ok(await page.locator('.cal-editor').count() === 1, 'where it is now, a tap still adds');
  await page.keyboard.press('Escape'); await page.waitForTimeout(500);
  if (await page.locator('.cal-editor').count()) { await page.goBack(); await page.waitForTimeout(500); }

  // dragged off the screen, it stops inside it, between the bars
  const now = await centre(page);
  await hold(page, now, { x: -40, y: 2000 }); await page.mouse.up(); await page.waitForTimeout(300);
  const low = await centre(page);
  const bars = await page.evaluate(() => ({ top: document.querySelector('.topbar').getBoundingClientRect().bottom, bar: document.querySelector('.tabbar').getBoundingClientRect().top }));
  ok(low.l >= 8 - 1 && low.b <= bars.bar - 8 + 1, `dragged past the corner it stops inside the screen, over the bottom bar (${Math.round(low.l)}, ${Math.round(low.b)} of ${Math.round(bars.bar)})`);
  await hold(page, await centre(page), { x: 900, y: -300 }); await page.mouse.up(); await page.waitForTimeout(300);
  const high = await centre(page);
  ok(high.r <= 412 - 8 + 1 && high.t >= bars.top + 8 - 1, `and under the top bar (${Math.round(high.r)}, ${Math.round(high.t)} of ${Math.round(bars.top)})`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'nothing spills sideways');
  ok(errs.length === 0, `no page errors ${errs.join(' | ')}`);
  await ctx.close();
}

// 2. The saved place is used again, in proportion on another size of phone, also with Phone hand: Left
for (const [w, hgt, hand] of [[412, 915, null], [360, 780, 'left']]) {
  const { page, errs, ctx } = await open({ calendar_add_at: { x: 0.25, y: 0.5 }, ...(hand ? { hand } : {}) }, { width: w, height: hgt });
  await cal(page);
  const c = await centre(page);
  ok(Math.abs(c.x - 0.25 * w) <= 2 && Math.abs(c.y - 0.5 * hgt) <= 2, `${w} wide${hand ? ', left-handed' : ''}: it opens where it was left (${Math.round(c.x)}, ${Math.round(c.y)})`);
  ok(errs.length === 0, `${w}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}

// 3. Settings › Layout puts it back
{
  const { page, errs, sent, ctx } = await open({ calendar_add_at: { x: 0.25, y: 0.5 } });
  await page.goto(`${BASE}/#/settings/layout`); await page.waitForTimeout(1200);
  const row = page.locator('.st-row.cal-add-back');
  ok(await row.count() === 1, 'Settings › Layout has a row for the moved Add button');
  await row.locator('button', { hasText: 'Put back' }).tap(); await page.waitForTimeout(400);
  ok(sent.length === 1 && sent[0].calendar_add_at === null, 'Put back clears the saved place');
  await cal(page);
  const c = await centre(page);
  ok(Math.abs(412 - c.r - 16) <= 2, `and the button is in its usual corner again (${Math.round(c.l)}–${Math.round(c.r)})`);
  ok(errs.length === 0, `no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
{
  const { page, ctx } = await open();
  await page.goto(`${BASE}/#/settings/layout`); await page.waitForTimeout(1200);
  // 9 Dec: the row is always there (the switch for a place on each page sits under it); never moved, nothing to put back.
  ok(await page.locator('.st-row.cal-add-back button', { hasText: 'Put back' }).isDisabled() && /usual corner/.test(await page.locator('.st-row.cal-add-back').textContent()), 'never moved: the row says so and Put back is off');
  await ctx.close();
}

// 4. A computer: Add is in the header row and holding it moves nothing
{
  const { page, errs, sent, ctx } = await open({ calendar_add_at: { x: 0.25, y: 0.5 } }, { width: 1280, height: 800 }, false);
  await cal(page);
  const a = await centre(page);
  ok(await page.locator('.cal-add').evaluate((e) => getComputedStyle(e).position !== 'fixed' && !e.style.left), 'a computer: Add stays in the header row, whatever a phone saved');
  await hold(page, a, { x: 300, y: 500 }); await page.mouse.up(); await page.waitForTimeout(300);
  const b = await centre(page);
  ok(Math.abs(a.x - b.x) < 1 && Math.abs(a.y - b.y) < 1 && sent.length === 0, 'a computer: holding and dragging it moves nothing');
  ok(errs.length === 0, `no page errors ${errs.join(' | ')}`);
  await ctx.close();
}

// 5. Routines: its + opens where the Calendar's was left, a tap still opens New routine, and it moves the same way
{
  const { page, errs, sent, ctx } = await open({ calendar_add_at: { x: 0.25, y: 0.5 } });
  await page.goto(`${BASE}/#/agents`); await page.waitForSelector('.rc-card'); await page.waitForTimeout(700);
  const at = () => page.locator('.rc-new').evaluate((e) => { const r = e.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; });
  const c = await at();
  ok(Math.abs(c.x - 0.25 * 412) <= 2 && Math.abs(c.y - 0.5 * 915) <= 2, `Routines: the + is where it was left (${Math.round(c.x)}, ${Math.round(c.y)})`);
  await page.locator('.rc-new').tap(); await page.waitForTimeout(400);
  ok(await page.locator('.rc-kinds').count() === 1, 'Routines: a tap opens New routine');
  await page.keyboard.press('Escape'); await page.waitForTimeout(400);
  if (await page.locator('.rc-kinds').count()) { await page.goBack(); await page.waitForTimeout(400); }
  await hold(page, c, { x: 300, y: 300 });
  ok(await page.locator('.rc-new.moving').count() === 1, 'Routines: held, it comes loose');
  await page.mouse.up(); await page.waitForTimeout(400);
  const d = await at();
  ok(Math.abs(d.x - 300) <= 2 && Math.abs(d.y - 300) <= 2 && await page.locator('.rc-kinds').count() === 0, `Routines: let go, it stays there and nothing opens (${Math.round(d.x)}, ${Math.round(d.y)})`);
  const saved = sent.length && sent[sent.length - 1].calendar_add_at;
  ok(saved && Math.abs(saved.x - 300 / 412) < 0.01, `Routines: the one saved place moves with it (${JSON.stringify(saved)})`);
  await page.screenshot({ path: `${OUT}/routines-add-moved.png` });
  ok(errs.length === 0, `Routines: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
