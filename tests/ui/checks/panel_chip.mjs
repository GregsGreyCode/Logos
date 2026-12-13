// The chip an agent leaves for a panel it made (13 Dec, docs/panels.md "The agent's panels"): a notice from the agent with
// org.logos.panel draws a chip (kind, title from Logos, ›); a tap opens the panel; on a wide screen a fresh newest chip opens
// it by itself; an old chip, a chip from the page's first draw and any chip on a phone never do; a chip from anyone but an
// agent, or with an id of the wrong shape, is only its words.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const D = '!dm:test';
const id = (c) => 'of_' + c.repeat(24);
const pid = (n) => 'pn_' + n.repeat(24);
const errs = [];
const open = async (width, height = 900, mobile = false) => {
  const ctx = await browser.newContext({ viewport: { width, height }, ...(mobile ? { isMobile: true, hasTouch: true, deviceScaleFactor: 2 } : {}) });
  const page = await ctx.newPage();
  page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(BASE + '#/chat/gary'); await page.waitForSelector('.mx-turn'); await page.waitForTimeout(600);
  return page;
};
const post = (page, body) => page.evaluate((b) => fetch('/__panels', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) }).then((r) => r.json()), body);
const make = (page, n, title) => post(page, { make: { id: pid(n), title, offers: [id('a'), id('2')] } });
const chip = (page, f, sender, ago) => page.evaluate(([d, f, s, a]) => window.__mx.addChip(d, f, s, a), [D, f, sender, ago]);

// ── a wide screen
let page = await open(1440);
await post(page, { reset: true });
await make(page, 'a', 'Kettles'); await make(page, 'b', 'Teapots'); await make(page, 'c', 'Older');
// a chip already in the chat when the page was drawn is not opened by itself: draw it, then reload to see
await page.evaluate((c) => localStorage.setItem('fake.chip', c), pid('c'));
await page.reload(); await page.waitForSelector('.mx-turn'); await page.waitForTimeout(900);
ok(await page.locator('.mx-panel-chip').count() === 1, 'a chip is drawn for the agent\'s notice');
ok(await page.locator('.panel-col').count() === 0, 'a chip already there when the page was drawn does not open the panel');
await page.evaluate(() => localStorage.removeItem('fake.chip'));
await post(page, { make: { id: pid('c'), title: 'Older', offers: [id('a'), id('2')] } });
await page.waitForFunction(() => document.querySelector('.mx-panel-chip-title')?.textContent === 'Older', null, { timeout: 5000 }).catch(() => {});
const first = page.locator('.mx-panel-chip').first();
ok((await first.innerText()).replace(/\s+/g, ' ').includes('Comparison') && (await first.innerText()).includes('›'), 'it shows the kind and ›');
ok(await first.evaluate((e) => e.getBoundingClientRect().height >= 44), 'it is big enough to tap');
await first.click();
await page.waitForSelector('.panel-col .pc-col');
ok(await page.locator('.panel-col').getAttribute('data-panel') === null && await page.locator('.panel[data-panel="' + pid('c') + '"]').count() === 1, 'a tap opens that panel beside the chat');
await page.locator('.panel-x').click(); await page.waitForTimeout(400);
// a fresh chip arriving now opens its panel by itself
await chip(page, { id: pid('a'), title: 'Kettles' });
await page.waitForSelector(`.panel[data-panel="${pid('a')}"] .pc-col`, { timeout: 5000 }).catch(() => {});
ok(await page.locator(`.panel[data-panel="${pid('a')}"]`).count() === 1, 'a fresh newest chip opens its panel by itself at 1440');
await page.screenshot({ path: `${OUT}/panel_chip_1440.png` });
await page.locator('.panel-x').click(); await page.waitForTimeout(400);
// a chip that arrives but is old (a quarter of an hour): no auto-open
await chip(page, { id: pid('b'), title: 'Teapots' }, undefined, 15);
await page.waitForTimeout(1000);
ok(await page.locator('.panel-col').count() === 0, 'a chip older than two minutes does not open by itself');
// not the newest: an older one landing after a newer one
await chip(page, { id: pid('b'), title: 'Teapots', v: 2 });
await page.waitForTimeout(600);
await page.waitForSelector(`.panel[data-panel="${pid('b')}"]`, { timeout: 4000 }).catch(() => {});
await page.locator('.panel-x').click().catch(() => {}); await page.waitForTimeout(300);
// an update shows when
const upd = page.locator('.mx-panel-chip', { hasText: 'Updated' });
ok(await upd.count() >= 1, 'a chip with v above 1 says "Updated hh:mm"');
// the wrong senders and shapes
const before = await page.locator('.mx-panel-chip').count();
await chip(page, { id: pid('a'), title: 'Forged' }, '@bela:test');
await chip(page, { id: 'pn_short', title: 'Short' });
await chip(page, { id: '../../x', title: 'Path' });
await page.waitForTimeout(900);
ok(await page.locator('.mx-panel-chip').count() === before, 'a chip from a person, or with an id of the wrong shape, is not a chip');
ok(await page.locator('.panel-col').count() === 0, 'and opens nothing');
const asked = await page.evaluate(() => fetch('/__panels').then((r) => r.json()));
ok(!asked.asked.some((a) => /Short|\.\./.test(JSON.stringify(a))), 'nothing outside the id shape is fetched');

// ── 1920: the chats column stays with the panel, so the chat's top bar is gone and its side panel's button is on its row (13 Dec)
page = await open(1920, 1000);
await post(page, { reset: true }); await make(page, 'a', 'Kettles');
const pb = page.locator('#rooms-rail .rail-panel-btn');
ok(await pb.isHidden(), '1920: no side-panel button while the chat has no panel');
await chip(page, { id: pid('a'), title: 'Kettles' });
await page.waitForSelector(`.panel[data-panel="${pid('a')}"] .pc-col`, { timeout: 5000 }).catch(() => {});
const ab = await pb.boundingBox(), mb = await page.locator('#rooms-rail .rail-acts details.agent-menu > summary').boundingBox();
ok(await pb.isVisible() && await pb.getAttribute('aria-pressed') === 'true' && ab.width >= 43.5 && ab.height >= 43.5 && ab.x + ab.width <= mb.x && Math.abs(ab.y - mb.y) <= 2, '1920: with a panel open the row has its button, next to the ⋯, 44 px, pressed');
await page.screenshot({ path: `${OUT}/wide/panel-chip-rail-1920.png` });
await pb.click(); await page.waitForTimeout(400);
ok(await page.locator('.panel-col').count() === 0 && await pb.isVisible() && await pb.getAttribute('aria-pressed') === 'false', '1920: the button closes the panel and stays (the chat has one)');
await pb.click(); await page.waitForSelector(`.panel[data-panel="${pid('a')}"] .pc-col`, { timeout: 5000 }).catch(() => {});
ok(await page.locator('.panel-col').count() === 1 && await pb.getAttribute('aria-pressed') === 'true', '1920: and opens it again');

// ── 1280 with a panel: the column is tucked for it and the bar is back
page = await open(1280, 900);
await post(page, { reset: true }); await make(page, 'a', 'Kettles');
await chip(page, { id: pid('a'), title: 'Kettles' });
await page.waitForSelector(`.panel[data-panel="${pid('a')}"] .pc-col`, { timeout: 5000 }).catch(() => {});
await page.waitForTimeout(500);
ok(await page.locator('#rooms-rail').isHidden() && await page.locator('.chat-head .agent-menu:visible').count() === 1, '1280: the panel needs the room: the column is tucked and the bar is back');
await page.screenshot({ path: `${OUT}/wide/panel-chip-rail-1280.png` });

// ── a phone: the chip is there, a tap opens the sheet, nothing opens by itself
page = await open(390, 844, true);
await post(page, { reset: true }); await make(page, 'a', 'Kettles');
await chip(page, { id: pid('a'), title: 'Kettles' });
await page.waitForSelector('.mx-panel-chip'); await page.waitForTimeout(900);
ok(await page.locator('.panel-sheet, .panel-col').count() === 0, 'a fresh chip on a phone does not open the panel by itself');
await page.locator('.mx-panel-chip').click();
await page.waitForSelector('.panel-sheet .pc-col');
ok(true, 'a tap opens the sheet');
await page.waitForTimeout(600); await page.screenshot({ path: `${OUT}/panel_chip_phone.png` });
await page.keyboard.press('Escape'); await page.waitForTimeout(300);

// ── a window just under 1200 px: a sheet too
page = await open(1100, 900);
await post(page, { reset: true }); await make(page, 'a', 'Kettles');
await chip(page, { id: pid('a'), title: 'Kettles' });
await page.waitForSelector('.mx-panel-chip'); await page.waitForTimeout(900);
ok(await page.locator('.panel-sheet, .panel-col').count() === 0, 'nor under 1200 px');
ok(errs.length === 0, `no page errors ${errs.slice(0, 2)}`);
await browser.close();
