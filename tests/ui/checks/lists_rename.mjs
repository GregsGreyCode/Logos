// Renaming a list (9 Dec: "users to be able to edit list titles (personal and shared lists)"). The pencil at the foot of
// an open card, on every list, opens a sheet with the name in it; Save gives the same list the new name, its items as
// they were, still open and in its place in your order, and still on (or off) your Home. A name another list of that
// kind has, and a household list Home Assistant will not let Logos rename, say why in the sheet and change nothing.
// Phone and desktop. Made-up lists from serve.py. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  const ctx = await browser.newContext({ viewport: phone ? { width: 390, height: 844 } : { width: 1440, height: 900 }, isMobile: phone, hasTouch: phone });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const tap = (l) => (phone ? l.tap() : l.click());
  // Your prefs as the server keeps them: every list open, an order of your own, Video games on your Home.
  const prefs = { lists_open: ['personal/Video games', 'shared/Shopping list', 'shared/To do'],
    lists_order: ['shared/To do', 'personal/Video games', 'shared/Shopping list'], lists_home: { 'personal/Video games': true } };
  await page.route('**/api/v2/me/prefs', async (r) => { Object.assign(prefs, JSON.parse(r.request().postData() || '{}')); r.fulfill({ json: {} }); });
  await page.route('**/api/v2/me', async (r) => { const me = await (await r.fetch()).json(); me.prefs = { ...me.prefs, ...prefs }; await r.fulfill({ json: me }); });
  await page.request.get(`${BASE}/api/v2/lists?reset=1`);
  const card = (name) => page.locator(`.list-card[aria-label="${name}"]`);
  const names = () => page.locator('.list-card').evaluateAll((els) => els.map((e) => e.getAttribute('aria-label')));
  const texts = (name) => card(name).locator('.list-text > span:first-child').allTextContents();
  const sheet = () => page.locator('.lists-dialog');
  const save = () => sheet().locator('button[type="submit"]');
  await page.goto(`${BASE}/#/lists`); await page.waitForTimeout(1600);

  ok(await page.locator('.list-card .list-rename').count() === 3, `${n}: every list has a Rename, yours and the household's`);
  const pen = card('Video games').locator('.list-rename');
  const pb = await pen.boundingBox();
  ok(pb && pb.width >= (phone ? 44 : 36) && pb.height >= (phone ? 44 : 36), `${n}: Rename is big enough to tap (${pb && Math.round(pb.width)} px)`);
  const fb = await card('Video games').locator('.list-foot').boundingBox(), db = await card('Video games').locator('.list-delete').boundingBox();
  ok(pb.x + pb.width <= db.x + 1 && pb.y >= fb.y - 1 && pb.y + pb.height <= fb.y + fb.height + 1, `${n}: it sits at the card's foot, before the bin`);

  // A list of your own
  const before = await texts('Video games');
  await tap(pen); await page.waitForTimeout(400);
  ok(await sheet().locator('input').inputValue() === 'Video games', `${n}: the sheet opens with the name in it`);
  await sheet().locator('input').fill('To play'); await tap(save()); await page.waitForTimeout(700);
  ok(await sheet().count() === 0 && await card('To play').count() === 1 && await card('Video games').count() === 0, `${n}: Save renames it`);
  ok(same(await texts('To play'), before) && before.length === 3, `${n}: its items are as they were (${before.join(', ')})`);
  ok(await card('To play').locator('.list-body').isVisible(), `${n}: it is still open`);
  ok(same(await names(), ['To do', 'To play', 'Shopping list']), `${n}: and in its place in your order (${(await names()).join(', ')})`);
  ok(prefs.lists_open.includes('personal/To play') && !prefs.lists_open.includes('personal/Video games')
    && same(prefs.lists_order, ['shared/To do', 'personal/To play', 'shared/Shopping list'])
    && prefs.lists_home['personal/To play'] === true && !('personal/Video games' in prefs.lists_home), `${n}: open, order and on Home are kept under the new name`);
  ok(/“Video games” is “To play” now/.test(await page.locator('.lists-msg').innerText()), `${n}: the page says so`);
  await page.reload(); await page.waitForTimeout(1500);
  ok(same(await names(), ['To do', 'To play', 'Shopping list']) && await card('To play').locator('.list-body').isVisible(), `${n}: the same after a reload`);

  // A household list
  await tap(card('To do').locator('.list-rename')); await page.waitForTimeout(400);
  await sheet().locator('input').fill('Jobs'); await page.keyboard.press('Enter'); await page.waitForTimeout(700);
  ok(await card('Jobs').count() === 1 && await card('Jobs').getAttribute('data-key') === 'shared/Jobs' && same(await texts('Jobs'), ['Fix the shelf']), `${n}: a household list is renamed too, items kept`);

  // A name another list of that kind has: said in the sheet, nothing changed
  await tap(card('Jobs').locator('.list-rename')); await page.waitForTimeout(400);
  await sheet().locator('input').fill('shopping list'); await tap(save()); await page.waitForTimeout(600);
  ok(await sheet().count() === 1 && /already a list called/.test(await sheet().innerText()), `${n}: a name already taken is refused in the sheet`);
  await sheet().locator('input').fill(''); await page.waitForTimeout(100);
  await sheet().locator('.fs-cancel').click(); await page.waitForTimeout(300);
  if (await page.getByRole('button', { name: 'Discard' }).count()) { await page.getByRole('button', { name: 'Discard' }).click(); await page.waitForTimeout(300); }
  ok(await sheet().count() === 0 && await card('Jobs').count() === 1, `${n}: Cancel leaves it as it was`);

  // One Home Assistant will not let Logos rename: why, in the sheet
  await tap(card('Shopping list').locator('.list-rename')); await page.waitForTimeout(400);
  await sheet().locator('input').fill('Food'); await tap(save()); await page.waitForTimeout(600);
  ok(/can't be renamed here/.test(await sheet().innerText()) && /Home Assistant app/.test(await sheet().innerText()), `${n}: a list that can't be renamed says why and where it can be`);
  await page.screenshot({ path: `${OUT}/lists_rename_${n}.png` });
  ok(!errs.length, `${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await ctx.close();
}
await browser.close();
