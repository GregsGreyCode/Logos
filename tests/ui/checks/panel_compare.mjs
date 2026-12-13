// The side panel's Compare (13 Dec, docs/panels.md): a message with two or more offer cards, tapped on a wide screen,
// opens the person's Compare in a column beside the chat instead of the popup. Columns come from Logos's own record of each
// offer; pictures only from /api/v2/shop/offers/…/img; Buy and See it go through /open; an expired offer says so; the
// grip resizes the column and the width is remembered; edits are sent, a clash (409) keeps the person's edit.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const D = '!dm:test';
const id = (c) => 'of_' + c.repeat(24);
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await ctx.newPage();
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
const post = (path, body) => page.evaluate(([p, b]) => fetch(p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) }).then((r) => r.json()), [path, body]);
await page.goto(BASE + '#/chat/gary'); await post('/__panels', { reset: true }); await page.waitForSelector('.mx-turn'); await page.waitForTimeout(600);
const add = (body) => page.evaluate(([d, b]) => window.__mx.addEvent(d, { msgtype: 'm.text', body: b }), [D, body]);
const requests = [];
page.on('request', (r) => requests.push(r.method() + ' ' + r.url()));
const ev = await add(`Two kettles.\n\n[Kettle](#/buy/${id('a')})\n\n[Teapot](#/buy/${id('2')})\n\n[Old](#/buy/${id('f')})`);
await page.waitForTimeout(800);
const msg = page.locator(`.log .msg[data-ev="${ev}"]`);
ok(await msg.locator('.md-offer').count() === 3, 'the message shows three cards');
await page.evaluate(() => { window.__opened = []; window.open = (u) => { window.__opened.push(u); return null; }; });
await msg.locator('.md-offer').first().locator('.md-offer-main').click();
await page.waitForSelector('.panel-col .pc-col');
ok(await page.locator('.ask-panel[role=dialog]').count() === 0, 'tapping a card opens no popup');
ok(await page.locator('.panel-col').count() === 1, 'Compare is a column beside the chat');
await page.waitForTimeout(800);
const cols = await page.locator('.pc-col').count();
ok(cols === 2, `a column for each offer in the message that can be compared (${cols})`);
const w = await page.locator('.panel-col').evaluate((e) => e.getBoundingClientRect().width);
ok(Math.abs(w - 640) < 2, `Compare opens 640 px wide (${w})`);
const chatW = await page.locator('.chat').first().evaluate((e) => e.getBoundingClientRect().width);
ok(chatW >= 520, `the chat keeps at least 520 px (${Math.round(chatW)})`);
const firstText = (await page.locator('.pc-col').first().innerText()).replace(/\s+/g, ' ');
ok(/Example Kettle 1\.7 l/.test(firstText) && /£24\.99/.test(firstText) && /Delivery £3\.95/.test(firstText), `a column is the record of its offer (${firstText.slice(0, 80)})`);
await page.waitForFunction(() => [...document.querySelectorAll('.pc-pic img')].filter((i) => i.getAttribute('src')).length >= 2);
const srcs = await page.locator('.pc-pic img').evaluateAll((l) => l.map((i) => i.getAttribute('src')).filter(Boolean));
ok(srcs.length >= 2 && srcs.every((s) => /^blob:/.test(s)), 'pictures are blob: addresses');
const imgReqs = requests.filter((r) => /\/img\//.test(r));
ok(imgReqs.length > 0 && imgReqs.every((r) => /\/api\/v2\/shop\/offers\/of_[0-9a-f]{24}\/img\/\d\?w=\d+$/.test(r)), 'pictures come only from /api/v2/shop/offers/…/img');
const outside = requests.filter((r) => !r.includes('127.0.0.1') && !r.startsWith('GET data:') && !r.includes('blob:'));
ok(outside.length === 0, `nothing asked of another host (${outside.slice(0, 2)})`);
// Buy and See it
const open = async (label, to) => {
  const before = (await page.evaluate(() => fetch('/__shop_open').then((r) => r.json()))).to;
  await page.locator('.pc-col').first().getByRole('button', { name: label }).click();
  await page.waitForFunction(() => window.__opened.length > 0);
  return page.evaluate(() => fetch('/__shop_open').then((r) => r.json()));
};
const buy = await open(/Buy at shop/);
ok(buy.to === 'checkout' && (await page.evaluate(() => window.__opened.at(-1))).startsWith('https://example-goods.test/checkouts'), 'Buy at shop asks /open for checkout and opens the shop');
await page.evaluate(() => { window.__opened = []; });
await page.locator('.pc-col').first().getByRole('button', { name: /See it/ }).click();
await page.waitForFunction(() => window.__opened.length > 0);
ok((await page.evaluate(() => fetch('/__shop_open').then((r) => r.json()))).to === 'page', 'See it asks /open for the shop page');
// Details: the existing sheet
await page.locator('.pc-col').first().getByRole('button', { name: 'Details' }).click();
await page.waitForSelector('.ask-panel .shop-buy');
await page.keyboard.press('Escape'); await page.waitForTimeout(300);
ok(await page.locator('.panel-col').count() === 1, 'Details opens the offer sheet over the panel, and closing it leaves the panel');
// a note is sent after a pause
const note = page.locator('.pc-col').first().locator('.pc-note');
await note.fill('Quiet one'); 
await page.waitForTimeout(1000);
let st = await post('/__panels', {});
const pn = st.panels[0];
ok(pn.data.offers[0].note === 'Quiet one' && pn.v === 2, `the note was sent as one edit (v${pn.v})`);
// the agent changes another offer meanwhile: the poll shows it
await post('/__panels', { agent_edit: { id: pn.id, ops: [{ op: 'set', id: id('2'), pick: true }], what: 'Changed the suggested offer' } });
await page.waitForSelector('.pc-suggested', { timeout: 8000 });
ok(/Teapot/.test(await page.locator('.pc-col.pick').innerText()), 'a change by the agent shows within a few seconds, on its column');
ok(/Changed by Gary's agent/.test(await page.locator('.panel-by').innerText()), 'the header says who changed it');
// a clash: the agent edits the note the person is about to change
await post('/__panels', { agent_edit: { id: pn.id, ops: [{ op: 'set', id: id('a'), note: 'Agent note' }] } });
await note.fill('Mine'); await page.waitForTimeout(1200);
st = await post('/__panels', {});
ok(st.panels[0].data.offers[0].note === 'Mine', "on a clash the person's own edit stands");
// grip
await page.screenshot({ path: `${OUT}/panel_compare_desktop.png` });
const grip = page.locator('.col-grip.for-panel');
ok(await grip.isVisible(), 'the panel has a grip');
const gb = await grip.boundingBox();
await page.mouse.move(gb.x + 4, gb.y + 300); await page.mouse.down(); await page.mouse.move(gb.x + 144, gb.y + 300, { steps: 6 }); await page.mouse.up();
let w2 = await page.locator('.panel-col').evaluate((e) => e.getBoundingClientRect().width);
ok(w2 > 490 && w2 < 510, `dragging the grip right makes the panel narrower (${Math.round(w2)})`);
await page.mouse.move(gb.x + 144, gb.y + 300); await page.mouse.down(); await page.mouse.move(gb.x - 500, gb.y + 300, { steps: 6 }); await page.mouse.up();
ok(await page.locator('.panel-col').evaluate((e) => e.getBoundingClientRect().width) <= 0.45 * 1440 + 1, 'it cannot be made wider than 45% of the window');
w2 = await page.locator('.panel-col').evaluate((e) => e.getBoundingClientRect().width);
ok(await page.evaluate(() => localStorage.getItem('logos.col.panel')) === String(Math.round(w2)), 'the width is remembered');
await page.reload(); await page.waitForSelector('.panel-col .pc-col');
ok(Math.abs(await page.locator('.panel-col').evaluate((e) => e.getBoundingClientRect().width) - w2) < 2, 'after a reload the panel is open again, at that width');
// an expired offer, in a Compare made another way and opened by a link (?panel= is read once and taken out of the address)
const other = await post('/api/v2/panels', { room: D, thread: '', kind: 'compare', from_event: '$other', offers: [id('a'), id('f'), id('3')] });
await page.goto(BASE + `#/chat/gary?panel=${other.id}`); await page.waitForSelector('.panel-col .pc-col'); await page.waitForTimeout(800);
ok(!/panel=/.test(page.url()), 'the link is read once and the address is cleaned');
ok(await page.locator('.pc-col').count() === 3 && /This offer has expired\. Ask again\./.test(await page.locator('.pc-col').nth(1).innerText()), 'an expired offer says so');
await page.evaluate(() => { const d = document.documentElement; d.dataset.look = 'amber'; d.dataset.mode = 'dark'; d.dataset.theme = 'dark'; });
await page.waitForTimeout(300); await page.screenshot({ path: `${OUT}/panel_compare_amber.png` });
await page.evaluate(() => { const d = document.documentElement; d.dataset.look = 'glass'; });
await page.locator('.pc-col').nth(1).locator('.pc-remove').click(); await page.waitForTimeout(900);
ok(await page.locator('.pc-col').count() === 2, 'Remove takes a column away');
// versions and undo
await page.locator('.panel-more button').click();
await page.getByRole('menuitem', { name: 'Versions' }).click();
await page.waitForSelector('.panel-version');
ok(await page.locator('.panel-version').count() >= 2 && await page.locator('.pv-now').count() === 1, 'Versions lists the changes, the current one marked');
await page.locator('.panel-version .pv-restore').first().click(); await page.waitForSelector('.pc-col');
await page.waitForTimeout(500);
ok(await page.locator('.pc-col').count() === 3, 'Restore goes back to a version (the column is back)');
await page.locator('.panel-x').click();
ok(await page.locator('.panel-col').count() === 0 && await page.evaluate(() => !localStorage.getItem(Object.keys(localStorage).find((k) => k.startsWith('logos.panel.')) || 'x')), '✕ closes the column and it stays closed');
// A reply in sections (13 Dec: a 12-offer reply fell back to the popup, as a Compare holds at most 6): a tap compares
// the card's own section; a long list compares the 6 around the card tapped.
const sec = (cs) => cs.map((c) => `- **Item ${c}**\n\n  [${c}](#/buy/${id(c)})`).join('\n\n');
const ev2 = await add(`**Brooches:**\n\n${sec(['a', 'b'])}\n\n**Earrings:**\n\n${sec(['c', 'd', 'e', '2', '3'])}\n\nAll current.`);
await page.waitForTimeout(1500);
await page.locator(`.msg[data-ev="${ev2}"] .md-offer[data-offer="${id('c')}"] .md-offer-main`).click();
await page.waitForSelector('.panel-col .pc-col'); await page.waitForTimeout(600);
ok(await page.locator('.pc-col').count() === 5 && await page.locator('.ask-panel[role=dialog]').count() === 0, `a tap in the second section compares that section (${await page.locator('.pc-col').count()})`);
await page.locator('.panel-x').click();
const ev3 = await add(`Seven:\n\n${sec(['a', 'b', 'c', 'd', 'e', '2', '3'])}`);
await page.waitForTimeout(1500);
await page.locator(`.msg[data-ev="${ev3}"] .md-offer[data-offer="${id('3')}"] .md-offer-main`).click();
await page.waitForSelector('.panel-col .pc-col'); await page.waitForTimeout(600);
ok(await page.locator('.pc-col').count() === 6 && await page.locator('.ask-panel[role=dialog]').count() === 0, `seven cards: a Compare of 6, no popup (${await page.locator('.pc-col').count()})`);
await page.locator('.panel-x').click();
ok(errs.length === 0, `no page errors ${errs.slice(0, 2)}`);
await browser.close();
