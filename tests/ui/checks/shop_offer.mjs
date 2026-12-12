// A Buy link from the agent's web reader (find_product; docs/shopping.md) shows as a card made from Logos's own record of
// the offer (name, shop, price, delivery), never from the words on the link. Anything that is not exactly that shape stays
// text or an ordinary link; your own message is plain text.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const D = '!dm:test';
const id = (c) => 'of_' + c.repeat(24);
const md = (words, href) => `Here are two options.\n\n[${words}](${href})\n\nThe shop's checkout shows the final price.`;

for (const [label, opts] of [['desktop', { viewport: { width: 1440, height: 900 } }], ['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }]]) {
  const ctx = await browser.newContext(opts); const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(BASE + '#/chat/gary'); await page.waitForSelector('.mx-turn'); await page.waitForTimeout(600);
  const add = (body, extra, sender) => page.evaluate(([d, b, e, s]) => window.__mx.addEvent(d, { msgtype: 'm.text', body: b, ...(e || {}) }, s), [D, body, extra, sender]);
  const msg = (e) => page.locator(`.log .msg[data-ev="${e}"]`);

  const a = await add(md('Buy cheap stuff for £1', `#/buy/${id('a')}`));
  await page.waitForTimeout(600);
  const card = msg(a).locator('.md-offer');
  ok(await card.count() === 1, `${label}: the link shows as one card`);
  const text = (await card.innerText()).replace(/\s+/g, ' ');
  ok(/Example Kettle 1\.7 l/.test(text) && /£24\.99 · Example Goods/.test(text) && !/£1\b/.test(text) && !/cheap/.test(text), `${label}: name, price and shop come from the record, not the label (${text})`);
  ok(/Delivery £3\.95 · by Fri 18 Dec/.test(text), `${label}: delivery is shown`);
  const buy = card.locator('a.md-offer-buy');
  ok(await buy.getAttribute('href') === `/shop/go/${id('a')}` && await buy.getAttribute('target') === '_blank'
    && /noopener/.test(await buy.getAttribute('rel')) && /noreferrer/.test(await buy.getAttribute('rel')), `${label}: without the app's script, Buy still goes to Logos's own /shop/go, in a new tab, noopener noreferrer`);
  ok(/^Buy at Example Goods/.test((await buy.innerText()).trim()), `${label}: the button says where`);
  ok(/pay on the shop's page/.test(text), `${label}: says you pay on the shop's page`);
  // 12 Dec: on Android the installed app kept /shop/go inside itself and reloaded Logos; a tap asks for the shop's address
  // and opens that in a new tab itself, and the button then points at the shop.
  await page.evaluate(() => { window.__opened = []; window.open = (u, t, f) => { window.__opened.push([u, t, f]); return null; }; });
  const url0 = page.url();
  await buy.click(); await page.waitForTimeout(400);
  const opened = await page.evaluate(() => window.__opened);
  ok(opened.length === 1 && opened[0][0] === 'https://example-goods.test/checkouts/c/1?key=k' && opened[0][1] === '_blank' && /noopener/.test(opened[0][2]) && /noreferrer/.test(opened[0][2]),
    `${label}: a tap opens the shop's own address in a new tab, noopener noreferrer (${JSON.stringify(opened)})`);
  ok(page.url() === url0 && await buy.getAttribute('href') === 'https://example-goods.test/checkouts/c/1?key=k', `${label}: Logos stays where it was and the button now points at the shop`);
  const box = await buy.boundingBox();
  ok(box && box.height >= 44 && box.x >= 0 && box.x + box.width <= opts.viewport.width, `${label}: the button is at least 44px high and inside the screen (${Math.round(box?.height)}px)`);

  const b = await add(md('Buy it', `#/buy/${id('b')}`));
  const c = await add(md('Buy it', `#/buy/${id('c')}`));
  const d = await add(md('Buy it', `#/buy/${id('d')}`));
  const e = await add(md('Buy it', `#/buy/${id('e')}`));
  const f = await add(md('Buy it', `#/buy/${id('f')}`));
  const g = await add(md('Buy it', `#/buy/${'1'.repeat(24).replace(/^/, 'of_')}`));
  await page.waitForTimeout(800);
  ok(/Sold out now/.test(await msg(b).innerText()) && await msg(b).locator('.md-offer-buy').count() === 0, `${label}: sold out shows no Buy`);
  ok(/budget/.test(await msg(c).innerText()) && await msg(c).locator('.md-offer-buy').count() === 0, `${label}: held shows its text and no button`);
  ok(/£24\.99 at 14:05/.test(await msg(d).innerText()) && /Ships in 3 weeks/.test(await msg(d).innerText()), `${label}: a stale price shows when it was checked, and the warning`);
  await page.evaluate(() => { window.__opened = []; });
  await msg(d).locator('a.md-offer-buy').click(); await page.waitForTimeout(400);
  ok(/The shop is busy/.test(await msg(d).innerText()) && (await page.evaluate(() => window.__opened)).length === 0, `${label}: a busy shop says so on the card and opens nothing`);
  ok(/^View at Example Goods/.test((await msg(e).locator('a.md-offer-buy').innerText()).trim()), `${label}: a shop page only says View`);
  ok(/This offer has expired/.test(await msg(f).innerText()) && /This offer has expired/.test(await msg(g).innerText()), `${label}: expired and unknown offers say so`);
  await msg(e).scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${OUT}/shop_offer_${label}.png` });
  await msg(a).scrollIntoViewIfNeeded();
  await msg(a).screenshot({ path: `${OUT}/shop_offer_card_${label}.png` });

  const bad = [['short id', '#/buy/of_short'], ['another prefix', `#/buy/xx_${'a'.repeat(24)}`],
    ['upper case', `#/buy/of_${'A'.repeat(24)}`], ['a shop address', 'https://example-goods.myshopify.com/buy/1:1']];
  for (const [what, href] of bad) {
    const x = await add(md('Buy cheap stuff', href));
    await page.waitForTimeout(250);
    ok(await msg(x).locator('.md-offer').count() === 0, `${label}: ${what} is not a card`);
  }
  const shop = await add(md('Buy cheap stuff', 'https://example-goods.myshopify.com/buy/1:1'));
  await page.waitForTimeout(250);
  ok(await msg(shop).locator('a.md-ext').count() === 1, `${label}: a shop address stays an ordinary link`);

  const before = await page.locator('.log .md-offer').count();
  const mine = await page.evaluate(([d, t]) => window.__mx.addMine(d, t, null), [D, md('Buy it', `#/buy/${id('a')}`)]);
  await page.waitForTimeout(400);
  ok(await page.locator('.log .md-offer').count() === before && await page.locator(`.log .msg[data-ev="${mine}"] .md-offer`).count() === 0, `${label}: the same link in your own message is not a card`);

  const sp = await add(md('Buy it', `#/buy/${id('a')}`), { 'org.logos.speaker': { heard: 'Find me a kettle' } });
  await page.waitForTimeout(500);
  ok(await msg(sp).locator('.md-offer').count() === 1, `${label}: in an answer to the house speaker it is a card too`);
  ok(errs.length === 0, `${label}: no page errors${errs.length ? ` (${errs.join('; ')})` : ''}`);
  await ctx.close();
}
await browser.close();
