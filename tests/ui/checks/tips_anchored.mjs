// First-visit tips on a computer (7 Dec): each card sits beside what it is about, with a pointer, never over it and
// never off the window; what it is about is ringed while the card is up, and no longer once it moves on. A card with
// nothing to point at stays in the corner. A phone is as it was (first_visit_tips.mjs). Screenshots: $OUT/tipd-*.png.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const SCREENS = [['home', '#/home'], ['agents', '#/chat'], ['chat', '#/chat/gary'], ['notifications', '#/noticeboard'], ['routines', '#/agents/gary'],
  ['calendar', '#/calendar'], ['lists', '#/lists'], ['brain', '#/brain'], ['vault', '#/agents/gary/vault'], ['settings', '#/settings']];

const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
const st = { seen: [] };
await page.route('**/api/v2/me', async (route) => { const r = await route.fetch(); const d = await r.json(); d.prefs.tips_seen = st.seen; await route.fulfill({ json: d }); });
await page.route('**/api/v2/me/prefs', async (route) => { const b = JSON.parse(route.request().postData()); if (b.tips_seen) st.seen = b.tips_seen; await route.fulfill({ json: { ok: true } }); });
await page.goto(`${BASE}/#/settings/tips`); await page.waitForTimeout(1500);
const card = page.locator('.tip-card');
let anchored = 0, cornered = 0;
for (const [name, hash] of SCREENS) {
  await page.evaluate((h) => { location.hash = h; }, hash); await page.waitForTimeout(2200);
  if (!await card.count()) { ok(false, `${name}: a card on the first visit`); continue; }
  for (let n = 0; n < 6; n += 1) {
    await page.waitForTimeout(350);
    const f = await page.evaluate(() => {
      const c = document.querySelector('.tip-card'), t = document.querySelector('.tip-target');
      const b = (el) => { const r = el.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height, r: r.right, b: r.bottom }; };
      return { title: c.querySelector('.tip-title').textContent, cls: c.className, card: b(c), target: t ? b(t) : null, targets: document.querySelectorAll('.tip-target').length,
        W: innerWidth, H: innerHeight, outline: t ? getComputedStyle(t).outlineStyle : '' };
    });
    const c = f.card, t = f.target, where = `${name} "${f.title}"`;
    ok(c.x >= 0 && c.y >= 0 && c.r <= f.W + 1 && c.b <= f.H + 1, `${where}: the card is inside the window`);
    if (t) {
      anchored += 1;
      const side = (f.cls.match(/tip-(below|above|right|left|inside)/) || [])[1];
      ok(f.cls.includes('tip-anchored') && !!side, `${where}: beside what it is about (${side})`);
      ok(f.targets === 1 && f.outline === 'solid', `${where}: that one thing is ringed`);
      const apart = c.y >= t.b || c.b <= t.y || c.x >= t.r || c.r <= t.x;
      ok(side === 'inside' || apart, `${where}: the card does not cover it`);
      if (side === 'below') ok(c.y - t.b <= 20, `${where}: just under it (${Math.round(c.y - t.b)} px)`);
      if (side === 'above') ok(t.y - c.b <= 20, `${where}: just over it (${Math.round(t.y - c.b)} px)`);
    } else {
      cornered += 1;
      ok(!f.cls.includes('tip-anchored') && f.W - c.r <= 30 && f.H - c.b <= 30, `${where}: nothing to point at, so in the corner`);
    }
    await page.screenshot({ path: `${OUT}/tipd-${name}-${n + 1}.png` });
    if (await card.getByRole('button', { name: 'Got it' }).count()) { await card.getByRole('button', { name: 'Got it' }).click(); break; }
    await card.getByRole('button', { name: 'Next' }).click();
  }
  await page.waitForTimeout(250);
  ok(await card.count() === 0 && await page.locator('.tip-target').count() === 0, `${name}: after Got it, no card and no ring`);
}
ok(anchored >= 18, `most cards have something to point at (${anchored} beside it, ${cornered} in the corner)`);

// The card follows what it is about when the page scrolls
st.seen = []; await page.reload(); await page.waitForTimeout(1500);
await page.evaluate(() => { location.hash = '#/lists'; }); await page.waitForTimeout(2200);
if (await card.count()) {
  const gap = () => page.evaluate(() => { const c = document.querySelector('.tip-card').getBoundingClientRect(), t = document.querySelector('.tip-target').getBoundingClientRect(); return Math.round(c.top - t.bottom); });
  const g1 = await gap();
  await page.mouse.wheel(0, 60); await page.waitForTimeout(400);
  const g2 = await gap();
  ok(g1 === g2 || Math.abs(g1 - g2) <= 1 || !(await card.getAttribute('class')).includes('tip-below'), `scrolling keeps the card with it (${g1} then ${g2} px)`);
}
ok(!errs.length, `no page errors ${errs.join('; ')}`);
await browser.close();
