// "Make mine" is all or nothing (4 Dec: on Home Assistant's built-in Shopping list it made a personal copy and the
// shared list stayed, so there were two). A household list that can't leave Home Assistant ("movable": false from the
// house service) has no "Make mine" but "Copy to mine", which says why and keeps the shared list; one that can says
// plainly that it leaves Home Assistant, and leaves no copy behind. Phone and desktop. Made-up lists from serve.py
// (Shopping list is the built-in one). Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const eventually = async (f) => { for (let i = 0; i < 50; i++) { if (await f()) return true; await new Promise((r) => setTimeout(r, 100)); } return false; };

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  const ctx = await browser.newContext(phone ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const tap = (l) => (phone ? l.tap() : l.click());
  await page.request.get(`${BASE}/api/v2/lists?reset=1`);
  const card = (name, mine) => page.locator(`.list-card[aria-label="${name}"]:has(.list-owner.${mine ? 'person' : 'household'})`);
  const msg = () => page.locator('.lists-msg').textContent();
  await page.goto(`${BASE}/#/lists`); await page.waitForTimeout(1600);

  // The built-in Shopping list: no "Make mine", but "Copy to mine", saying why
  const shop = card('Shopping list', false);
  ok(await shop.locator('.list-move').count() === 0, `${n}: the built-in Shopping list is not offered "Make mine"`);
  const copy = shop.locator('.list-copy');
  ok(await copy.isVisible() && (await copy.textContent()) === 'Copy to mine'
    && /built-in shopping list/.test(await copy.getAttribute('title')), `${n}: it has "Copy to mine", which says why`);
  const box = await copy.boundingBox();
  const foot = await shop.locator('.list-foot').boundingBox();
  ok(box && foot && box.x >= foot.x - 1 && box.x + box.width <= foot.x + foot.width + 1 && box.height <= 48,
    `${n}: it fits the card's foot on one line (${box && Math.round(box.width)}×${box && Math.round(box.height)})`);
  await page.screenshot({ path: `${OUT}/lists-copy-to-mine-${n}.png` });
  await tap(copy); await page.waitForTimeout(400);
  const say = (await page.locator('.ask-panel').innerText()).replace(/\s+/g, ' ');
  ok(/Copy “Shopping list” to your lists\?/.test(say) && /can't be made yours: it's Home Assistant's built-in shopping list/.test(say)
    && /stays as it is/.test(say), `${n}: copying asks first and says the list stays (${say.slice(0, 160)})`);
  ok(await page.locator('.ask-panel button.danger[type="submit"]').count() === 0, `${n}: not in red: nothing is taken away`);
  await page.locator('.ask-panel button[type="submit"]').click();
  ok(await eventually(async () => await card('Shopping list', true).count() === 1), `${n}: a copy of your own is made`);
  ok(await card('Shopping list', false).count() === 1 && /copied to your lists/.test(await msg()), `${n}: the household's stays, and it says so`);

  // A list that can leave Home Assistant: the words say it does, and no copy is left behind
  await tap(card('To do', false).locator('.list-move')); await page.waitForTimeout(400);
  const ask = (await page.locator('.ask-panel').innerText()).replace(/\s+/g, ' ');
  ok(/it leaves Home Assistant/.test(ask) && !/if it can/.test(ask), `${n}: "Make mine" says plainly it leaves Home Assistant`);
  await page.locator('.ask-panel button[type="submit"]').click();
  ok(await eventually(async () => await card('To do', true).count() === 1 && await card('To do', false).count() === 0),
    `${n}: To do is yours, and the household's is gone (no copy left behind)`);
  ok(errs.length === 0, `${n}: no page errors ${errs.join('; ')}`);
  await ctx.close();
}
await browser.close();
