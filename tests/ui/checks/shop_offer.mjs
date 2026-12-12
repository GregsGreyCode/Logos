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
  ok(/Example Kettle 1\.7 l/.test(text) && /£24\.99 £29\.99 · Example Goods/.test(text) && !/£1\b/.test(text) && !/cheap/.test(text), `${label}: name, price and shop come from the record, not the label (${text})`);
  ok(/Delivery £3\.95 · by Fri 18 Dec/.test(text) && /4\.8 ★ \(40\) · 2 colours/.test(text), `${label}: delivery, rating and choices are shown`);
  ok(await card.locator('.md-offer-buy').count() === 0 && await card.locator('a[href]').count() === 0, `${label}: no Buy on the card`);
  const pic = card.locator('.md-offer-pic img');
  await page.waitForFunction((el) => el && el.complete && el.naturalWidth > 0, await pic.elementHandle());
  ok(/^blob:/.test(await pic.getAttribute('src')), `${label}: the thumbnail is a blob: address`);
  const more = card.locator('button.md-offer-more');
  const box = await more.boundingBox();
  ok(box && box.height >= 44 && box.x >= 0 && box.x + box.width <= opts.viewport.width, `${label}: Details is at least 44px high and inside the screen (${Math.round(box?.height)}px)`);
  const logOf = () => page.evaluate(() => { const l = document.querySelector('.log'); return l ? l.scrollTop : -1; });
  await msg(a).scrollIntoViewIfNeeded();
  const reqs = []; page.on('request', (r) => reqs.push(r.url()));
  await page.evaluate(() => { window.__opened = []; window.open = (u, t, f) => { window.__opened.push([u, t, f]); return null; }; });
  const url0 = page.url(), at0 = await logOf();
  await more.click(); await page.waitForSelector('.ask-panel[role=dialog] .shop-buy');
  const dlg = page.locator('.ask-panel[role=dialog]');
  ok(await dlg.count() === 1, `${label}: Details opens one dialog`);
  await page.waitForFunction(() => [...document.querySelectorAll('.ask-panel[role=dialog] img')].every((i) => i.complete && i.naturalWidth > 0));
  const srcs = await dlg.locator('img').evaluateAll((l) => l.map((i) => i.getAttribute('src')));
  ok(srcs.length === 4 && srcs.every((x) => /^blob:/.test(x)), `${label}: the main picture and three thumbnails are blob: (${srcs.length})`);
  const dtext = (await dlg.innerText()).replace(/\s+/g, ' ');
  ok(/<img src=x onerror=alert\(1\)>/.test(dtext) && await dlg.locator('.shop-words img').count() === 0, `${label}: markup in the description shows as text`);
  ok(/1\.7 litre capacity/.test(dtext) && /Ships from abroad/.test(dtext) && /4\.8 ★ \(40\)/.test(dtext), `${label}: features, warning and rating are there`);
  ok(/You check and pay on the shop's page/.test(dtext), `${label}: says you pay on the shop's page`);
  ok(await dlg.locator('.shop-main').evaluate((e) => Math.abs(e.getBoundingClientRect().width - e.getBoundingClientRect().height) < 2), `${label}: the main picture box is square`);
  ok(await logOf() === at0, `${label}: the chat did not move when the sheet opened`);
  // Choices.
  const chip = (n) => dlg.locator('.shop-chip', { hasText: n });
  ok(await chip('Cream').getAttribute('aria-pressed') === 'true' && await chip('Red').isDisabled() && /not available/.test(await chip('Red').innerText()), `${label}: Cream chosen, Red disabled and says so`);
  const mainSrc = () => dlg.locator('.shop-main img').getAttribute('src');
  const s0 = await mainSrc();
  await dlg.locator('.shop-thumb').nth(2).click(); await page.waitForTimeout(300);
  ok(await mainSrc() !== s0 && await dlg.locator('.shop-thumb').nth(2).getAttribute('aria-pressed') === 'true', `${label}: a thumbnail swaps the main picture`);
  await chip('Matte Black').click(); await page.waitForTimeout(500);
  const t2 = (await dlg.innerText()).replace(/\s+/g, ' ');
  ok(/£27\.50/.test(t2) && /Only a few left/.test(t2) && /£4\.95/.test(t2) && await chip('Matte Black').getAttribute('aria-pressed') === 'true', `${label}: Matte Black updates price, stock and delivery`);
  // Buy and See it name the variant they were shown.
  await dlg.locator('.shop-buy').click(); await page.waitForTimeout(400);
  const op = await page.evaluate(() => window.__opened);
  const sent = await (await page.request.get(BASE + '__shop_open')).json();
  ok(op.length === 1 && op[0][0] === 'https://example-goods.test/checkouts/c/1?key=k' && op[0][1] === '_blank' && /noopener/.test(op[0][2]) && /noreferrer/.test(op[0][2]), `${label}: Buy opens the checkout in a new tab, noopener noreferrer (${JSON.stringify(op)})`);
  ok(sent.variant === '222' && sent.to === 'checkout', `${label}: Buy sends the chosen variant (${JSON.stringify(sent)})`);
  await dlg.locator('.shop-see').click(); await page.waitForTimeout(400);
  const sent2 = await (await page.request.get(BASE + '__shop_open')).json();
  ok(sent2.variant === '222' && sent2.to === 'page' && (await page.evaluate(() => window.__opened)).length === 2, `${label}: See it sends to:"page" (${JSON.stringify(sent2)})`);
  for (const sel of ['.shop-buy', '.shop-see', '.shop-chip', '.shop-thumb']) {
    const bx = await dlg.locator(sel).first().boundingBox();
    ok(bx && bx.height >= 44 && bx.x >= 0 && bx.x + bx.width <= opts.viewport.width, `${label}: ${sel} is at least 44px and inside the screen (${Math.round(bx?.height)}px)`);
  }
  ok(page.url() === url0 && reqs.every((u) => new URL(u).origin === new URL(BASE).origin || u.startsWith('blob:') || u.startsWith('data:')), `${label}: Logos stays put and every request is to itself`);
  // The buttons are in view without scrolling the sheet on a phone? They are reachable: scroll the sheet to them.
  await dlg.locator('.shop-buy').scrollIntoViewIfNeeded();
  const bb = await dlg.locator('.shop-buy').boundingBox();
  ok(bb && bb.y >= 0 && bb.y + bb.height <= opts.viewport.height, `${label}: Buy can be scrolled into view`);
  await dlg.locator('.shop-main').scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${OUT}/shop_sheet_${label}.png` });
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  ok(await page.locator('.ask-panel[role=dialog]').count() === 0 && await logOf() === at0, `${label}: Escape closes it and the chat has not moved`);
  // A tap on the card body, and Enter, open it too; a redraw keeps the card without asking again.
  await card.locator('.md-offer-main').scrollIntoViewIfNeeded(); const at2 = await logOf();
  const mb = await card.locator('.md-offer-main').boundingBox();       // a tap at its middle (click() may scroll to find a clear spot)
  await page.mouse.click(mb.x + mb.width / 2, mb.y + mb.height / 2); await page.waitForSelector('.ask-panel[role=dialog]');
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  await card.locator('.md-offer-main').evaluate((e) => e.focus({ preventScroll: true })); await page.keyboard.press('Enter'); await page.waitForSelector('.ask-panel[role=dialog]');
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  const at1 = await logOf();
  ok(await page.locator('.ask-panel[role=dialog]').count() === 0 && at1 === at2, `${label}: the card body opens it by tap and by Enter (${at2} -> ${at1})`);
  // Red is refused if it gets through, and the sheet says so.
  await page.evaluate(() => { window.__opened = []; });

  const b = await add(md('Buy it', `#/buy/${id('b')}`));
  const c = await add(md('Buy it', `#/buy/${id('c')}`));
  const d = await add(md('Buy it', `#/buy/${id('d')}`));
  const e = await add(md('Buy it', `#/buy/${id('e')}`));
  const f = await add(md('Buy it', `#/buy/${id('f')}`));
  const g = await add(md('Buy it', `#/buy/${'1'.repeat(24).replace(/^/, 'of_')}`));
  await page.waitForTimeout(800);
  ok(/Sold out now/.test(await msg(b).innerText()), `${label}: sold out shows its line`);
  ok(/budget/.test(await msg(c).innerText()), `${label}: held shows its text`);
  for (const [x, what] of [[b, 'sold out'], [c, 'held']]) {
    await msg(x).locator('button.md-offer-more').click(); await page.waitForSelector('.ask-panel[role=dialog] .shop-facts');
    ok(await page.locator('.ask-panel[role=dialog] .shop-buy:visible').count() === 0, `${label}: the ${what} sheet has no Buy`);
    await page.keyboard.press('Escape'); await page.waitForTimeout(250);
  }
  ok(/£24\.99 at 14:05/.test(await msg(d).innerText()) && /Ships in 3 weeks/.test(await msg(d).innerText()), `${label}: a stale price shows when it was checked, and the warning`);
  await page.evaluate(() => { window.__opened = []; });
  await msg(d).locator('button.md-offer-more').click(); await page.waitForSelector('.ask-panel[role=dialog] .shop-buy:visible');
  await page.locator('.ask-panel[role=dialog] .shop-buy').click(); await page.waitForTimeout(400);
  ok(/The shop is busy/.test(await page.locator('.ask-panel[role=dialog] .shop-msg').innerText()) && (await page.evaluate(() => window.__opened)).length === 0, `${label}: a busy shop says so in the sheet and opens nothing`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(250);
  await msg(e).locator('button.md-offer-more').click(); await page.waitForSelector('.ask-panel[role=dialog] .shop-buy:visible');
  ok(/^View at Example Goods/.test((await page.locator('.ask-panel[role=dialog] .shop-buy').innerText()).trim()) && await page.locator('.ask-panel[role=dialog] .shop-see:visible').count() === 0, `${label}: a shop page only says View`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(250);
  ok(await msg(e).locator('.md-offer-pic').count() === 0, `${label}: an offer with no picture has no picture box`);
  ok(/This offer has expired/.test(await msg(f).innerText()) && /This offer has expired/.test(await msg(g).innerText()), `${label}: expired and unknown offers say so`);
  await msg(e).scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${OUT}/shop_offer_${label}.png` });
  // A redraw of the chat (here: the whole log drawn again) keeps the place and shows the card at once.
  await msg(a).scrollIntoViewIfNeeded();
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
  // Other looks, light and dark: the card and the sheet keep their picture, text and buttons.
  for (const [look, theme] of [['paper', 'light'], ['hud', 'dark'], ['pop', 'light'], ['warm', 'dark']]) {
    await page.evaluate(([l, t]) => { const d = document.documentElement; d.dataset.look = l; d.dataset.theme = t; d.dataset.mode = t; }, [look, theme]);
    await page.waitForTimeout(200);
    await msg(a).locator('button.md-offer-more').click(); await page.waitForSelector('.ask-panel[role=dialog] .shop-buy:visible');
    await page.waitForTimeout(300);
    const c = await page.evaluate(() => { const q = (s) => getComputedStyle(document.querySelector(s));
      return [q('.ask-panel .shop-buy').backgroundColor, q('.ask-panel').backgroundColor, q('.ask-panel .shop-chip').color, q('.ask-panel .shop-chip').backgroundColor]; });
    ok(c[0] !== c[1] && c[2] !== c[3], `${look} ${theme}: ${label}: Buy and the chips stand out from the sheet (${c.join(' | ')})`);
    await page.screenshot({ path: `${OUT}/shop_sheet_${label}_${look}.png` });
    await page.keyboard.press('Escape'); await page.waitForTimeout(250);
    await msg(a).scrollIntoViewIfNeeded();
    await msg(a).screenshot({ path: `${OUT}/shop_offer_card_${label}_${look}.png` });
  }
  ok(errs.length === 0, `${label}: no page errors${errs.length ? ` (${errs.join('; ')})` : ''}`);
  await ctx.close();
}
await browser.close();
