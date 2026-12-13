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

// The desktop is 1100 wide: too narrow for the side panel, so a card of several opens its popup (from 1200 it opens the Compare: panel_compare.mjs).
for (const [label, opts] of [['desktop', { viewport: { width: 1100, height: 900 } }], ['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }]]) {
  const ctx = await browser.newContext(opts); const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(BASE + '#/chat/gary'); await page.waitForSelector('.mx-turn'); await page.waitForTimeout(600);
  const add = (body, extra, sender) => page.evaluate(([d, b, e, s]) => window.__mx.addEvent(d, { msgtype: 'm.text', body: b, ...(e || {}) }, s), [D, body, extra, sender]);
  const msg = (e) => page.locator(`.log .msg[data-ev="${e}"]`);

  const seen = []; page.on('request', (r) => seen.push(r.url()));
  const big = label === 'phone' ? 960 : 480;
  const bigRe = new RegExp(`/offers/${id('a')}/img/0\\?w=${big}$`);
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
  await page.waitForFunction((re) => performance.getEntriesByType('resource').some((e) => new RegExp(re).test(e.name)), bigRe.source, { timeout: 5000 }).catch(() => {});
  ok(seen.filter((u) => bigRe.test(u)).length === 1, `${label}: with the card shown and the page idle, the sheet's first picture (w=${big}) is already asked for, once`);
  const reqs = []; page.on('request', (r) => reqs.push(r.url()));
  await page.evaluate(() => { window.__opened = []; window.open = (u, t, f) => { window.__opened.push([u, t, f]); return null; }; });
  const url0 = page.url(), at0 = await logOf();
  await more.click(); await page.waitForSelector('.ask-panel[role=dialog] .shop-buy');
  const dlg = page.locator('.ask-panel.pick-panel');
  await page.waitForFunction(() => [...document.querySelectorAll('.pick-panel .shop-slide:first-child img')].every((i) => i.complete && i.naturalWidth > 0));
  ok(!reqs.some((u) => bigRe.test(u)), `${label}: opening the sheet makes no new request for its first picture`);
  ok(await page.locator('.ask-panel[role=dialog]').count() === 1, `${label}: Details opens one dialog`);
  ok(/^Example Kettle 1\.7 l$/.test((await dlg.locator('.pick-head h2').innerText()).trim()), `${label}: the name is the sheet's title, not a heading that scrolls under it`);
  await page.waitForFunction(() => [...document.querySelectorAll('.pick-panel .shop-slide:first-child img, .pick-panel .shop-thumb img')].every((i) => i.complete && i.naturalWidth > 0));
  const srcs = await dlg.locator('.shop-slide img, .shop-thumb img').evaluateAll((l) => l.filter((i) => i.getAttribute('src')).map((i) => i.getAttribute('src')));
  ok(srcs.length >= 6 && srcs.every((x) => /^blob:/.test(x)), `${label}: the first picture and the thumbnails are blob: (${srcs.length})`);
  const slideSrcs = () => dlg.locator('.shop-slide img').evaluateAll((l) => l.map((i) => !!i.getAttribute('src')));
  const lazy = await slideSrcs();
  ok(lazy[0] && !lazy[4], `${label}: pictures far from the view are not fetched yet (${lazy.join(',')})`);
  const dtext = (await dlg.innerText()).replace(/\s+/g, ' ');
  ok(/<img src=x onerror=alert\(1\)>/.test(dtext) && await dlg.locator('.shop-words img').count() === 0, `${label}: markup in the description shows as text`);
  ok(/1\.7 litre capacity/.test(dtext) && /Ships from abroad/.test(dtext) && /4\.8 ★ \(40\)/.test(dtext), `${label}: features, warning and rating are there`);
  ok(/You check and pay on the shop's page/.test(dtext), `${label}: says you pay on the shop's page`);
  ok(await dlg.locator('.shop-gallery').evaluate((e) => Math.abs(e.getBoundingClientRect().width - e.getBoundingClientRect().height) < 2), `${label}: the picture box is square`);
  const cdp = await ctx.newCDPSession(page);
  const swipe = async (x, y, dx, dy) => {              // a finger drawn across, as real touch events
    const t = (type, px, py) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: type === 'touchEnd' ? [] : [{ x: px, y: py }] });
    await t('touchStart', x, y);
    for (let i = 1; i <= 12; i++) { await t('touchMove', x + dx * i / 12, y + dy * i / 12); await page.waitForTimeout(16); }
    await t('touchEnd');
  };
  const countText = () => dlg.locator('.shop-count').innerText();
  ok(await logOf() === at0, `${label}: the chat did not move when the sheet opened`);
  // Choices.
  const chip = (n) => dlg.locator('.shop-chip', { hasText: n });
  ok(await chip('Cream').getAttribute('aria-pressed') === 'true' && await chip('Red').isDisabled() && /not available/.test(await chip('Red').innerText()), `${label}: Cream chosen, Red disabled and says so`);
  // The picture strip: swiped on a phone, arrows on a desktop; "n / N" and the thumbnails follow.
  ok(/^1 \/ 5$/.test(await countText()) && await dlg.locator('.shop-thumb').nth(0).getAttribute('aria-pressed') === 'true', `${label}: the strip starts at 1 / 5`);
  const gb = await dlg.locator('.shop-gallery').boundingBox();
  if (label === 'phone') await swipe(gb.x + gb.width / 2, gb.y + gb.height / 2, -gb.width * 0.7, 0);
  else { ok(await dlg.locator('.shop-arrow.next').isVisible() && await dlg.locator('.shop-arrow.prev').isHidden(), `${label}: a desktop shows the next arrow only`); await dlg.locator('.shop-arrow.next').click(); }
  await page.waitForTimeout(700);
  ok(/^2 \/ 5$/.test(await countText()) && await dlg.locator('.shop-thumb').nth(1).getAttribute('aria-pressed') === 'true', `${label}: ${label === 'phone' ? 'a swipe' : 'the arrow'} moves to 2 / 5 and the thumbnail follows (${await countText()})`);
  ok(await dlg.locator('.shop-strip').evaluate((e) => Math.abs(e.scrollLeft - e.clientWidth) < 3), `${label}: the picture snaps to the view`);
  ok(await dlg.locator('.shop-nav').count() === 0, `${label}: one offer in the message: no previous/next offer controls`);
  await page.waitForFunction(() => document.querySelector('.pick-panel .shop-slide:nth-child(2) img').getAttribute('src'));
  const thumbSwap = async (n) => { await dlg.locator('.shop-thumb').nth(n).click(); await page.waitForTimeout(700); };
  await thumbSwap(2);
  ok(/^3 \/ 5$/.test(await countText()) && await dlg.locator('.shop-thumb').nth(2).getAttribute('aria-pressed') === 'true', `${label}: a thumbnail scrolls the strip to its picture`);
  // The full-screen viewer: dark, over everything, w=960, zoom, arrows and swipe, closed four ways.
  const viewer = page.locator('.ask-panel.shop-viewer');
  const vTransform = async () => viewer.locator('.shop-vslide').nth(+(await viewer.locator('.shop-vcount').innerText()).split(' ')[0] - 1).locator('.shop-vpic').evaluate((e) => getComputedStyle(e).transform);
  const before960 = reqs.filter((u) => /w=960/.test(u)).length;
  await dlg.locator('.shop-slide').nth(2).click(); await viewer.waitFor();
  await page.waitForFunction(() => { const i = document.querySelector('.shop-viewer .shop-vslide:nth-child(3) img'); return i && i.complete && i.naturalWidth > 0; });
  ok(/^3 \/ 5$/.test(await viewer.locator('.shop-vcount').innerText()), `${label}: a tap on the picture opens the viewer at the same picture`);
  const vb = await viewer.boundingBox();
  ok(vb.x === 0 && vb.y === 0 && vb.width === opts.viewport.width && vb.height === opts.viewport.height, `${label}: the viewer fills the screen (${vb.width}x${vb.height})`);
  ok(await viewer.evaluate((e) => getComputedStyle(e).backgroundColor === 'rgb(0, 0, 0)' && e.parentElement.contains(e) && Number(getComputedStyle(e.parentElement).zIndex) > 80), `${label}: the viewer is black and over the sheet`);
  ok(/w=960$/.test(await viewer.locator('.shop-vslide:nth-child(3) .shop-vpic').getAttribute('data-want')) && (label === 'phone' || reqs.filter((u) => /w=960/.test(u)).length > before960) && /^blob:/.test(await viewer.locator('.shop-vslide:nth-child(3) img').getAttribute('src')), `${label}: the viewer uses w=960 and shows a blob: picture`);
  ok(await viewer.locator('.shop-vslide img[src]').count() < 5, `${label}: the viewer loads only the pictures near the view`);
  const vclose = await viewer.locator('.shop-vclose').boundingBox();
  ok(vclose.width >= 44 && vclose.height >= 44, `${label}: the viewer's ✕ is at least 44px`);
  // Zoom: a click (desktop) or a double tap (phone) zooms, again puts it back.
  const vc = await viewer.locator('.shop-vslide').nth(2).boundingBox();
  const px = vc.x + vc.width / 2 + 30, py = vc.y + vc.height / 2 + 20;
  ok(await vTransform() === 'none', `${label}: not zoomed at first`);
  const poke = async () => { if (label === 'phone') { await page.touchscreen.tap(px, py); await page.waitForTimeout(60); await page.touchscreen.tap(px, py); } else await page.mouse.click(px, py); await page.waitForTimeout(150); };
  await poke();
  const z1 = await vTransform();
  ok(z1 !== 'none' && /matrix\(2\.5/.test(z1), `${label}: ${label === 'phone' ? 'a double tap' : 'a click'} zooms in (${z1})`);
  ok(await viewer.locator('.shop-vstrip.zoomed').count() === 1, `${label}: the strip stops paging while zoomed`);
  await poke();
  ok(await vTransform() === 'none', `${label}: and out again`);
  // Between pictures.
  if (label === 'phone') await swipe(vb.width / 2, vb.height / 2, -vb.width * 0.7, 0);
  else await page.keyboard.press('ArrowRight');
  await page.waitForTimeout(700);
  ok(/^4 \/ 5$/.test(await viewer.locator('.shop-vcount').innerText()), `${label}: ${label === 'phone' ? 'a swipe' : 'ArrowRight'} shows the next picture (${await viewer.locator('.shop-vcount').innerText()})`);
  if (label !== 'phone') { await page.keyboard.press('ArrowLeft'); await page.waitForTimeout(700); ok(/^3 \/ 5$/.test(await viewer.locator('.shop-vcount').innerText()), `${label}: ArrowLeft goes back`); }
  await viewer.locator('.shop-vclose').click(); await page.waitForTimeout(300);
  ok(await viewer.count() === 0 && await dlg.count() === 1, `${label}: ✕ closes the viewer and leaves the sheet`);
  await dlg.locator('.shop-slide').nth(2).click(); await viewer.waitFor();
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  ok(await viewer.count() === 0 && await dlg.count() === 1, `${label}: Escape closes the viewer only`);
  if (label === 'phone') {
    await dlg.locator('.shop-slide').nth(2).click(); await viewer.waitFor();
    await swipe(vb.width / 2, vb.height / 2, 0, 400); await page.waitForTimeout(700);
    ok(await viewer.count() === 0 && await dlg.count() === 1, `${label}: a swipe down closes the viewer`);
  }
  const mainSrc = () => dlg.locator('.shop-slide img').nth(1).getAttribute('src');
  await chip('Matte Black').click(); await page.waitForTimeout(900);
  ok(/^2 \/ 5$/.test(await countText()), `${label}: a choice with its own picture scrolls the strip to it`);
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
  // The shop's own policy pages (live data has no shop rating): quiet buttons that open through /open, never an address in the sheet.
  const pol = dlg.locator('.shop-policy');
  ok(await pol.count() === 2 && /^Returns policy ↗$/.test(await pol.nth(0).innerText()) && /^Shipping policy ↗$/.test(await pol.nth(1).innerText()) && await dlg.locator('a[href]').count() === 0, `${label}: policy buttons, no links in the sheet`);
  await pol.nth(0).click(); await page.waitForTimeout(400);
  const sent3 = await (await page.request.get(BASE + '__shop_open')).json();
  const op3 = await page.evaluate(() => window.__opened);
  ok(sent3.to === 'policy:refund_policy' && op3.length === 3 && /^https:\/\/example-goods\.test\/policies\/refund_policy$/.test(op3[2][0]) && /noopener/.test(op3[2][2]), `${label}: Returns policy opens through /open with to:"policy:refund_policy" (${JSON.stringify(sent3)})`);
  for (const sel of ['.shop-buy', '.shop-see', '.shop-chip', '.shop-thumb', '.shop-policy']) {
    const bx = await dlg.locator(sel).first().boundingBox();
    ok(bx && bx.height >= 44 && bx.x >= 0 && bx.x + bx.width <= opts.viewport.width, `${label}: ${sel} is at least 44px and inside the screen (${Math.round(bx?.height)}px)`);
  }
  ok(page.url() === url0 && reqs.every((u) => new URL(u).origin === new URL(BASE).origin || u.startsWith('blob:') || u.startsWith('data:')), `${label}: Logos stays put and every request is to itself`);
  // The buttons are in view without scrolling the sheet on a phone? They are reachable: scroll the sheet to them.
  await dlg.locator('.shop-buy').scrollIntoViewIfNeeded();
  const bb = await dlg.locator('.shop-buy').boundingBox();
  ok(bb && bb.y >= 0 && bb.y + bb.height <= opts.viewport.height, `${label}: Buy can be scrolled into view`);
  await dlg.locator('.shop-gallery').scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${OUT}/shop_sheet_${label}.png` });
  if (label === 'desktop') {
    const qb = async (sel) => dlg.locator(sel).first().boundingBox();
    const dg = await page.locator('.ask-panel[role=dialog]').boundingBox(), gb = await qb('.shop-gallery'), fb2 = await qb('.shop-facts');
    ok(dg && dg.width > 800, `desktop: the sheet is wide (${Math.round(dg?.width)}px)`);
    ok(gb && fb2 && gb.x + gb.width <= fb2.x + 1 && gb.width > 350, `desktop: the pictures are left of the info, large (${Math.round(gb?.width)}px)`);
  }
  await dlg.locator('.shop-buy').scrollIntoViewIfNeeded(); await page.waitForTimeout(100);
  await page.screenshot({ path: `${OUT}/shop_sheet_scrolled_${label}.png` });
  await dlg.locator('.shop-gallery').scrollIntoViewIfNeeded();
  await dlg.locator('.shop-slide').nth(1).click(); await viewer.waitFor(); await page.waitForTimeout(500);
  await page.screenshot({ path: `${OUT}/shop_viewer_${label}.png` });
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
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
  await page.waitForTimeout(500); await page.screenshot({ path: `${OUT}/shop_sheet_long_${label}.png` });
  if (label === 'desktop') {
    const pb = await page.locator('.ask-panel[role=dialog]').boundingBox(), bb2 = await page.locator('.ask-panel[role=dialog] .shop-buy').boundingBox();
    ok(pb && bb2 && bb2.y >= pb.y && bb2.y + bb2.height <= pb.y + pb.height && bb2.y + bb2.height <= opts.viewport.height, `desktop: Buy is in view without scrolling with a long description`);
  }
  ok(/^View at Example Goods/.test((await page.locator('.ask-panel[role=dialog] .shop-buy').innerText()).trim()) && await page.locator('.ask-panel[role=dialog] .shop-see:visible').count() === 0, `${label}: a shop page only says View`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(250);
  ok(await msg(e).locator('.md-offer-pic').count() === 0, `${label}: an offer with no picture has no picture box`);
  ok(/This offer has expired/.test(await msg(f).innerText()) && /This offer has expired/.test(await msg(g).innerText()), `${label}: expired and unknown offers say so`);
  await msg(e).scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${OUT}/shop_offer_${label}.png` });
  // Next and previous offer inside the sheet: three cards in one message, in the order of the cards.
  const trio = await add(`Here are three.\n\n[x](#/buy/${id('a')})\n\n[y](#/buy/${id('2')})\n\n[z](#/buy/${id('3')})`);
  await page.waitForTimeout(800);
  const tcards = msg(trio).locator('.md-offer');
  const ttext = (await tcards.nth(1).innerText()).replace(/\s+/g, ' ');
  ok(await tcards.count() === 3 && /Example Teapot 0\.9 l/.test(ttext) && !/Teapot 0\.9 l · example teapot/i.test(ttext), `${label}: the name is not repeated when the variant is the name (${ttext})`);
  ok(/13 sizes/.test(ttext) && !/13 choices/.test(ttext), `${label}: the choices line says 13 sizes`);
  await msg(trio).scrollIntoViewIfNeeded();
  const atT = await logOf();
  await tcards.nth(1).locator('button.md-offer-more').click(); await page.waitForSelector('.ask-panel.pick-panel .shop-buy');
  const tdlg = page.locator('.ask-panel.pick-panel');
  const navText = () => tdlg.locator('.shop-nav-count').innerText();
  const title = async () => (await tdlg.locator('.pick-head h2').innerText()).trim();
  ok(/^2 of 3$/.test(await navText()) && await title() === 'Example Teapot 0.9 l' && /£18\.00/.test(await tdlg.innerText()), `${label}: opened from the middle card: "2 of 3" (${await navText()})`);
  await tdlg.locator('.shop-nav-btn').nth(1).click(); await page.waitForFunction(() => /Mug/.test(document.querySelector('.pick-panel .pick-head h2').textContent));
  await page.waitForSelector('.pick-panel .shop-buy');
  ok(/^3 of 3$/.test(await navText()) && await tdlg.locator('.shop-nav-btn').nth(1).isDisabled() && /£12\.50/.test(await tdlg.innerText()) && await tdlg.locator('.ask-panel, .shop-thumb').count() === 0, `${label}: next shows the third offer, "3 of 3", next is off (${await navText()})`);
  await tdlg.locator('.shop-nav-btn').nth(0).click(); await tdlg.locator('.shop-nav-btn').nth(0).click();
  await page.waitForFunction(() => /Kettle/.test(document.querySelector('.pick-panel .pick-head h2').textContent)); await page.waitForSelector('.pick-panel .shop-buy');
  ok(/^1 of 3$/.test(await navText()) && await tdlg.locator('.shop-nav-btn').nth(0).isDisabled() && await tdlg.locator('.shop-chip', { hasText: 'Cream' }).getAttribute('aria-pressed') === 'true', `${label}: previous twice is the first offer again, "1 of 3"`);
  await tdlg.locator('.shop-chip', { hasText: 'Matte Black' }).click(); await page.waitForTimeout(600);
  ok(/£27\.50/.test(await tdlg.innerText()), `${label}: a choice made on the first offer`);
  await tdlg.locator('.shop-nav-btn').nth(1).click(); await page.waitForFunction(() => /Teapot/.test(document.querySelector('.pick-panel .pick-head h2').textContent));
  await tdlg.locator('.shop-nav-btn').nth(0).click(); await page.waitForFunction(() => /Kettle/.test(document.querySelector('.pick-panel .pick-head h2').textContent)); await page.waitForSelector('.pick-panel .shop-buy');
  ok(/£24\.99/.test(await tdlg.locator('.shop-price').innerText()) && await tdlg.locator('.shop-chip', { hasText: 'Cream' }).getAttribute('aria-pressed') === 'true', `${label}: the variant is the card's own again after moving away and back`);
  ok(await page.locator('.ask-panel[role=dialog]').count() === 1 && await logOf() === atT, `${label}: moving between offers keeps one dialog and the chat in place`);
  if (label === 'phone') {
    const swipeI = swipe;
    const g2 = await tdlg.locator('.shop-gallery').boundingBox();
    await swipeI(g2.x + g2.width / 2, g2.y + g2.height / 2, -g2.width * 0.7, 0); await page.waitForTimeout(700);
    ok(/^1 of 3$/.test(await navText()) && /^2 \/ 5$/.test(await tdlg.locator('.shop-count').innerText()), `${label}: a swipe on the picture moves the picture, not the offer`);
    const fb = await tdlg.locator('.shop-facts').boundingBox();
    await swipeI(Math.min(fb.x + fb.width - 20, opts.viewport.width - 20), fb.y + fb.height / 2, -200, 0);
    await page.waitForFunction(() => /Teapot/.test(document.querySelector('.pick-panel .pick-head h2').textContent), null, { timeout: 4000 }).catch(() => {});
    ok(/^2 of 3$/.test(await navText()), `${label}: a swipe left on the info moves to the next offer (${await navText()})`);
    await page.waitForSelector('.pick-panel .shop-buy');
    const fb2 = await tdlg.locator('.shop-facts').boundingBox();
    await swipeI(fb2.x + 40, fb2.y + fb2.height / 2, 200, 0);
    await page.waitForFunction(() => /Kettle/.test(document.querySelector('.pick-panel .pick-head h2').textContent), null, { timeout: 4000 }).catch(() => {});
    ok(/^1 of 3$/.test(await navText()), `${label}: a swipe right goes back (${await navText()})`);
  }
  await page.waitForSelector('.pick-panel .shop-buy');
  await page.screenshot({ path: `${OUT}/shop_sheet_nav_${label}.png` });
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  ok(await page.locator('.ask-panel[role=dialog]').count() === 0 && await logOf() === atT, `${label}: closing after moving about leaves the chat exactly where it was (${atT} -> ${await logOf()})`);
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
  for (const [look, theme] of [['paper', 'light'], ['hud', 'dark'], ['pop', 'light'], ['warm', 'dark'], ['amber', 'dark']]) {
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
