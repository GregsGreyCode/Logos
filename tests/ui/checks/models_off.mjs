// Models › Local model when the model server does not answer (7 Dec): a card like the others, set apart from
// "Replies this week" below it, saying in plain words why (the AI computer's watcher named a game), never the
// error's name.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const URL = `http://127.0.0.1:${process.env.PORT || 8779}/#/models`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const TEXT = 'The AI computer is running a game (somegame), so its model server is stopped. The agents answer again when the game is closed.';

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/models/local', async (r) => {
    const res = await r.fetch(); const d = await res.json();
    const s = d.servers[0];
    d.servers = [{ server: s.server, want: s.want, up: false, hardware: s.hardware, off: 'game', title: 'Busy with a game', error: TEXT, error_kind: 'URLError', advice: [] }];
    await r.fulfill({ json: d });
  });
  await page.goto(URL); await page.waitForTimeout(2200);
  const sec = page.locator('section[aria-label^="Local model on"]');
  const card = sec.locator('.card');
  ok(await card.count() === 1 && await sec.locator('.notice').count() === 0, `${n}: the off state is a card, not a bare notice`);
  ok((await card.locator('h2').textContent()) === 'Busy with a game', `${n}: its heading says why`);
  ok((await card.textContent()).includes(TEXT), `${n}: the reason in plain words`);
  ok(!(await sec.textContent()).includes('URLError'), `${n}: the error's name is not shown`);
  const a = await card.boundingBox(), b = await page.locator('section[aria-label="Replies this week"] .card').boundingBox();
  ok(b.y - (a.y + a.height) >= 12, `${n}: a gap before "Replies this week" (${Math.round(b.y - (a.y + a.height))} px)`);
  ok(Math.abs(a.width - b.width) <= 1 && Math.abs(a.x - b.x) <= 1, `${n}: as wide as the card below (${Math.round(a.width)} vs ${Math.round(b.width)} px)`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll`);
  ok(!errs.length, `${n}: no page errors ${errs.join('; ')}`);
  await page.screenshot({ path: `${OUT}/models-off-${n}.png` });
  await ctx.close();
}
await browser.close();
