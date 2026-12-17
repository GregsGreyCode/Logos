// A phone's round + is never painted anywhere but its place (a bug report, 17 Dec: "on Lists the plus button spawns in the
// wrong place and then moves to the user defined place"). The Lists page faded in with a transform on a box that held the
// button, so the fixed + was placed against that box until the fade ended, then jumped. Here every animation frame of the
// + is recorded from the page opening (cold at its address, and by the tab bar from Home): with a saved place each frame
// that shows it has it there (within 1 px); with none, it is in its corner and wholly above the tab bar, also with the
// left hand. A hold and drag still moves and saves it; a computer's + is in the header row. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const PAGES = { lists: ['.lists-new', '#/lists'], calendar: ['.cal-add', '#/calendar'], routines: ['.rc-new', '#/agents'] };

async function open(prefs, viewport, mobile, pg) {
  const ctx = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile });
  const page = await ctx.newPage();
  const put = { ...prefs }, sent = [];
  await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json(); me.prefs = { ...(me.prefs || {}), ...put }; await r.fulfill({ json: me }); });
  await page.route('**/api/v2/me/prefs', (r) => { if (r.request().method() === 'PUT') { const b = r.request().postDataJSON(); sent.push(b); Object.assign(put, b); return r.fulfill({ json: { prefs: put } }); } return r.continue(); });
  await page.addInitScript((sel) => {
    window.__f = [];
    const loop = () => {
      const e = document.querySelector(sel);
      if (e) {
        const r = e.getBoundingClientRect(), cs = getComputedStyle(e), bar = document.querySelector('.tabbar');
        window.__f.push({ cx: r.left + r.width / 2, cy: r.top + r.height / 2, b: r.bottom, vis: cs.visibility !== 'hidden' && cs.display !== 'none' && +cs.opacity > 0 && r.width > 0, bar: bar && bar.getBoundingClientRect().height ? bar.getBoundingClientRect().top : innerHeight });
      }
      requestAnimationFrame(loop);
    };
    loop();
  }, PAGES[pg][0]);
  return { page, ctx, sent };
}
const frames = (page) => page.evaluate(() => { const f = window.__f.filter((x) => x.vis); return f; });

for (const [vw, vh] of [[412, 915], [360, 740]]) {
  for (const pg of Object.keys(PAGES)) for (const how of ['cold', 'tab']) for (const [label, prefs] of [['saved', { calendar_add_at: { x: 0.2, y: 0.5 } }], ['none', {}], ['none, left hand', { hand: 'left' }]]) {
    const { page, ctx } = await open(prefs, { width: vw, height: vh }, true, pg);
    if (how === 'cold') await page.goto(`${BASE}/${PAGES[pg][1]}`);
    else {
      await page.goto(`${BASE}/#/home`); await page.waitForTimeout(1200);
      await page.evaluate(() => { window.__f.length = 0; });
      const link = page.locator(`.tabbar a[href="${PAGES[pg][1]}"]`);
      if (await link.count()) await link.first().tap(); else await page.evaluate((h) => { location.hash = h; }, PAGES[pg][1]);
    }
    await page.waitForSelector(PAGES[pg][0]); await page.waitForTimeout(1500);
    const f = await frames(page);
    const n = `${pg} ${vw}px ${how}, ${label}`;
    ok(f.length > 5, `${n}: the button was seen (${f.length} frames)`);
    if (label === 'saved') {
      const bad = f.filter((x) => Math.abs(x.cx - 0.2 * vw) > 1 || Math.abs(x.cy - 0.5 * vh) > 1);
      ok(bad.length === 0, `${n}: every frame has it at its saved place${bad.length ? ` (first off: ${Math.round(bad[0].cx)},${Math.round(bad[0].cy)})` : ''}`);
    } else {
      const left = label.includes('left');
      const bad = f.filter((x) => x.b > x.bar - 8 + 1 || (left ? x.cx - 28 > 17 : vw - (x.cx + 28) > 17) || Math.abs(x.cx - f[f.length - 1].cx) > 1 || Math.abs(x.cy - f[f.length - 1].cy) > 1);
      ok(bad.length === 0, `${n}: every frame has it in its ${left ? 'left' : 'right'} corner, above the tab bar${bad.length ? ` (first off: ${Math.round(bad[0].cx)},${Math.round(bad[0].cy)} bottom ${Math.round(bad[0].b)} bar ${Math.round(bad[0].bar)})` : ''}`);
    }
    await ctx.close();
  }
}

// A hold and a drag still moves it and keeps the place (Lists), and it is there again on the next opening
{
  const { page, ctx, sent } = await open({}, { width: 412, height: 915 }, true, 'lists');
  await page.goto(`${BASE}/#/lists`); await page.waitForSelector('.lists-new'); await page.waitForTimeout(1200);
  const c = await page.locator('.lists-new').evaluate((e) => { const r = e.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; });
  await page.mouse.move(c.x, c.y); await page.mouse.down(); await page.waitForTimeout(650); await page.mouse.move(100, 500, { steps: 8 }); await page.mouse.up(); await page.waitForTimeout(400);
  const at = sent.length && sent[sent.length - 1].calendar_add_at;
  ok(at && Math.abs(at.x - 100 / 412) < 0.01 && Math.abs(at.y - 500 / 915) < 0.01, `Lists: hold and drag moves it and saves the place (${JSON.stringify(at)})`);
  await page.evaluate(() => { window.__f.length = 0; location.hash = '#/home'; }); await page.waitForTimeout(800);
  await page.evaluate(() => { window.__f.length = 0; location.hash = '#/lists'; }); await page.waitForTimeout(1500);
  const f = await frames(page);
  ok(f.length > 3 && f.every((x) => Math.abs(x.cx - 100) <= 1 && Math.abs(x.cy - 500) <= 1), 'Lists: opened again, every frame has it where it was put');
  await ctx.close();
}

// A computer: the + stays in the header row, not floating, and does not move with a saved place
{
  const { page, ctx } = await open({ calendar_add_at: { x: 0.2, y: 0.5 } }, { width: 1440, height: 900 }, false, 'lists');
  await page.goto(`${BASE}/#/lists`); await page.waitForSelector('.lists-new'); await page.waitForTimeout(1200);
  const r = await page.locator('.lists-new').evaluate((e) => ({ pos: getComputedStyle(e).position, inHead: !!e.closest('header.page-band'), placed: e.classList.contains('placed'), left: e.style.left }));
  ok(r.pos !== 'fixed' && r.inHead && !r.placed && r.left === '', 'desktop: New list is in the header row, unmoved by a saved place');
  await ctx.close();
}
await browser.close();
