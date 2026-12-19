// Agent answers as a page (9 Dec, a preview: "the big agent companies have stopped presenting it like a chat box ...
// more of a useful documentation style layout"). Off unless chosen (Settings › Appearance › Answers as a page): then
// an agent's answer has no bubble and the full reading width, headings, a wide table, code with Copy, and is never
// folded; your own message stays a bubble. Off: as it was.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const RICH = '# Boiler quotes\n\nThree came back. The short version: **the middle one**.\n\n## Compared\n\n| Firm | Price | Starts |\n|---|---|---|\n| North Heating | £2,400 | January |\n| Hill & Sons | £2,150 | February |\n| Warmly | £2,900 | next week |\n\n## What to send\n\n```\nHello, we would like to go ahead with the quote of 2 December.\n```\n\n> Hill & Sons need a deposit.\n\n' + Array.from({ length: 14 }, (_, i) => `${i + 1}. A further point about the work, number ${i + 1}.`).join('\n');
for (const [label, opts] of [['desktop', { viewport: { width: 1440, height: 900 } }], ['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }]]) {
  const ctx = await browser.newContext(opts); const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(BASE + '#/chat/gary'); await page.waitForSelector('.mx-turn');
  await page.evaluate((body) => { window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'Which boiler quote?' }, '@gary:test'); window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body }); }, RICH);
  await page.waitForTimeout(700);
  // Something said after it, so the long answer is no longer the fresh last word (which never folds).
  await page.evaluate(() => { const r = window.__mx; r.addEvent('!dm:test', { msgtype: 'm.text', body: 'Thanks' }, '@gary:test'); r.addEvent('!dm:test', { msgtype: 'm.text', body: 'Any time.' }); });
  await page.waitForTimeout(700);
  const rich = page.locator('.mx-turn.agent .msg.assistant', { hasText: 'Boiler quotes' });
  const look = () => rich.evaluate((el) => { const cs = getComputedStyle(el); return { w: el.getBoundingClientRect().width, border: cs.borderTopWidth, bg: cs.backgroundColor, folded: el.classList.contains('folded'), copy: el.querySelectorAll('.mx-copy').length, h1: parseFloat(getComputedStyle(el.querySelector('h2')).fontSize) }; });
  ok(await page.evaluate(() => document.documentElement.dataset.chat) === 'page', `${label}: answers are a page without choosing it`);
  await page.evaluate(() => { document.documentElement.dataset.chat = 'bubbles'; });      // the old way, to compare against
  await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'And another.' }));
  await page.waitForTimeout(700);
  const before = await look();
  ok(before.folded && before.copy === 0 && before.border !== '0px', `${label}: off, an answer is a bubble as before (folded when long)`);
  await page.evaluate(() => { document.documentElement.dataset.chat = 'page'; });
  await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'One more thing.' }));   // drawn again
  await page.waitForTimeout(700);
  const after = await look();
  ok(!after.folded && after.border === '0px' && after.bg === 'rgba(0, 0, 0, 0)', `${label}: as a page, the answer has no bubble and is not folded`);
  ok(after.w > before.w && after.h1 >= 20, `${label}: it has the reading width (${Math.round(before.w)} → ${Math.round(after.w)} px) and real headings`);
  ok(after.copy === 1 && await rich.locator('.md-table table').evaluate((t) => t.getBoundingClientRect().width >= t.closest('.msg').getBoundingClientRect().width - 4), `${label}: code has Copy, the table is as wide as the answer`);
  // 19 Dec: words to send somewhere else come in a quote, with Copy under it: the quote's words alone, as shown.
  await page.evaluate(() => { Clipboard.prototype.writeText = function (t) { window.__copied = t; return Promise.resolve(); };
    window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'Here is a message for the group:\n\n> Hi all, **dinner** is at ours on Friday.\n>\n> Bring nothing, 7 pm.\n\nWant it shorter?' }); });
  await page.waitForTimeout(700);
  const said = page.locator('.mx-turn.agent .msg.assistant', { hasText: 'message for the group' });
  ok(await said.locator('.mx-said-copy').count() === 1 && await rich.locator('.mx-said-copy').count() === 1 && await rich.locator('.mx-copy').count() === 1, `${label}: each quote in an answer has one Copy of its own`);
  const fits = await said.evaluate((el) => { const b = el.querySelector('.mx-said-copy').getBoundingClientRect(), q = el.querySelector('blockquote').getBoundingClientRect(); return b.top >= q.bottom - 1 && b.height >= 28 && b.right <= innerWidth; });
  if (opts.hasTouch) await said.locator('.mx-said-copy').tap(); else await said.locator('.mx-said-copy').click();
  await page.waitForTimeout(150);
  const copied = await page.evaluate(() => window.__copied);
  ok(fits && copied === 'Hi all, dinner is at ours on Friday.\n\nBring nothing, 7 pm.', `${label}: Copy is under the quote and takes its words alone (${JSON.stringify(copied)})`);
  ok(await said.locator('.mx-said-copy').innerText() === 'Copied' && await page.locator('.mx-picker').count() === 0, `${label}: it says Copied, and the reactions row does not open`);
  await said.screenshot({ path: `${OUT}/chat-said-copy-${label}.png` });
  // The same day: a draft set between two rules (*** above and below) has Copy too; sections with headings do not.
  await page.evaluate(() => { window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'What next?' }, '@gary:test');
    window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'Here is a draft for the seller:\n\n***\n\nHi there,\n\nThe sleeve is too tight.\n\nI would like a partial refund.\n\n***\n\nYou can paste this straight in. Want an amount in it?' });
    window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'Thanks' }, '@gary:test');
    window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'The plan in parts.\n\n---\n\n## One\n\nFirst part.\n\n---\n\n## Two\n\nSecond part.\n\n---\n\nThat is all.' }); });
  await page.waitForTimeout(700);
  const ruled = page.locator('.mx-turn.agent .msg.assistant', { hasText: 'draft for the seller' });
  ok(await ruled.locator('.mx-said-copy').count() === 1 && await page.locator('.mx-turn.agent .msg.assistant', { hasText: 'The plan in parts' }).locator('.mx-said-copy').count() === 0, `${label}: words between two rules have Copy; sections with headings have none`);
  if (opts.hasTouch) await ruled.locator('.mx-said-copy').tap(); else await ruled.locator('.mx-said-copy').click();
  await page.waitForTimeout(150);
  const ruledCopy = await page.evaluate(() => window.__copied);
  ok(ruledCopy === 'Hi there,\n\nThe sleeve is too tight.\n\nI would like a partial refund.', `${label}: it takes the words between the rules alone (${JSON.stringify(ruledCopy)})`);
  await ruled.screenshot({ path: `${OUT}/chat-ruled-copy-${label}.png` });
  const mine = await page.locator('.mx-turn.me .msg.user', { hasText: 'Which boiler quote?' }).evaluate((el) => ({ w: el.getBoundingClientRect().width, right: innerWidth - el.getBoundingClientRect().right }));
  ok(mine.w < after.w / 1.5, `${label}: your own message stays a small bubble`);
  // Your own messages (9 Dec): a heading over the answer by default, or quiet, or the bubble; chosen in Settings.
  const mineLook = () => page.locator('.mx-turn.me .msg.user', { hasText: 'Which boiler quote?' }).evaluate((el) => { const cs = getComputedStyle(el), r = el.getBoundingClientRect(), a = document.querySelector('.mx-turn.agent .msg.assistant').getBoundingClientRect();
    return { border: cs.borderTopWidth, bg: cs.backgroundColor, size: parseFloat(cs.fontSize), left: Math.round(r.left - a.left), right: Math.round(a.right - r.right) }; });
  const head = await mineLook();
  ok(await page.evaluate(() => document.documentElement.dataset.mine) === 'heading' && head.border === '0px' && head.bg === 'rgba(0, 0, 0, 0)' && head.right <= 2 && head.left > 40 && head.size >= 18, `${label}: your message is a heading on the right, no box (${JSON.stringify(head)})`);
  await page.evaluate(() => { document.documentElement.dataset.mine = 'quiet'; });
  const quiet = await mineLook();
  ok(quiet.border === '0px' && quiet.bg !== 'rgba(0, 0, 0, 0)' && quiet.right <= 2 && quiet.left > 40, `${label}: quiet: on the right, a tint, no border`);
  await page.evaluate(() => { document.documentElement.dataset.mine = 'bubble'; });
  const bub = await mineLook();
  ok(bub.border !== '0px' && bub.right <= 2, `${label}: bubble: the box on the right as before`);
  // Every look: drawn, inside the answer's column, nothing wider than the screen; all of them on the right (10 Dec: yours on the right, the agent's on the left).
  for (const k of ['accent', 'tint', 'outline', 'pill', 'bar', 'note', 'rule', 'band', 'quote', 'label']) {
    await page.evaluate((v) => { document.documentElement.dataset.mine = v; }, k);
    const m = await mineLook();
    const leftOnes = ['rule', 'band'].includes(k);        // as wide as the column, their words at its right
    ok(m.left >= -2 && m.right >= -2 && (leftOnes ? m.left <= 2 : m.left > 40) && await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: ${k} is drawn in the column (${JSON.stringify(m)})`);
    if (label === 'desktop') await page.locator('.mx-turn.me', { hasText: 'Which boiler quote?' }).screenshot({ path: `${OUT}/mine-${k}.png` });
  }
  await page.evaluate(() => { document.documentElement.dataset.mine = 'heading'; });
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: nothing wider than the screen`);
  await page.screenshot({ path: `${OUT}/chat-page-${label}.png` });
  ok(!errs.length, `${label}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
// A big answer folds once it is old (six hours) and something was said after it; a tap opens it. A fresh one never does.
{
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  await page.goto(BASE + '#/chat/gary'); await page.waitForSelector('.mx-turn');
  const BIG = '# The whole plan\n\n' + Array.from({ length: 60 }, (_, i) => `Step ${i + 1}: something to do for the move, in a sentence of its own.`).join('\n\n');
  await page.evaluate((body) => { const r = window.__mx; r.addEvent('!dm:test', { msgtype: 'm.text', body }, undefined, 8 * 60); r.addEvent('!dm:test', { msgtype: 'm.text', body: body.replace('whole plan', 'fresh plan') }); r.addEvent('!dm:test', { msgtype: 'm.text', body: 'Thanks' }, '@gary:test'); }, BIG);
  await page.waitForTimeout(800);
  const old = page.locator('.mx-turn.agent .msg.assistant', { hasText: 'The whole plan' }), fresh = page.locator('.mx-turn.agent .msg.assistant', { hasText: 'The fresh plan' });
  const folded = (l) => l.evaluate((e) => e.classList.contains('folded'));
  ok(await folded(old) && !(await folded(fresh)), 'a big answer from eight hours ago is folded; the same answer just now is whole');
  const h0 = (await old.boundingBox()).height;
  await old.click({ position: { x: 60, y: 30 } }); await page.waitForTimeout(500);
  const again = page.locator('.mx-turn.agent .msg.assistant', { hasText: 'The whole plan' });
  ok(!(await folded(again)) && (await again.boundingBox()).height > h0 + 200, 'a tap opens it');
  await page.close();
}
// About 1000 px wide the Chats column opens on the right, under the corner buttons: "+ New chat" stays clear of them.
{
  const page = await browser.newPage({ viewport: { width: 1000, height: 700 } });
  await page.goto(BASE + '#/chat/gary'); await page.waitForSelector('.side .col-head .mx-new'); await page.waitForTimeout(400);
  const hit = await page.evaluate(() => { const n = document.querySelector('.side .col-head .mx-new').getBoundingClientRect();
    return [...document.querySelectorAll('.avatar-btn, .agent-bar button, .chat-head button')].filter((b) => b.getBoundingClientRect().bottom <= 70).some((b) => { const r = b.getBoundingClientRect(); return r.width && n.left < r.right && r.left < n.right && n.top < r.bottom && r.top < n.bottom; }); });
  const top = await page.evaluate(() => Math.round(document.querySelector('.side .col-head').getBoundingClientRect().top));
  ok(!hit && top >= 60, `1000 px: the Chats head starts below the page's head (${top} px), "+ New chat" clear of the corner buttons`);
  await page.close();
}
// The switch, in Settings › Appearance.
{
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  await page.goto(BASE + '#/settings/appearance'); await page.waitForSelector('.chat-mine-row');
  ok(await page.locator('#set-chat-page').count() === 0, 'settings: no switch for answers as a page any more');
  const prev = page.locator('.chat-style-group .mine-preview:not(.mine-sample)');
  ok(await prev.getAttribute('data-mine') === 'heading', 'settings: Your messages starts as Heading, with a picture of it');
  await page.locator('.chat-mine-row select').selectOption('quiet');
  await page.waitForFunction(() => document.documentElement.dataset.mine === 'quiet');
  ok(await prev.getAttribute('data-mine') === 'quiet', 'settings: picking Quiet changes it at once, and the picture');
  // 11 Dec: with a mouse every style is shown as it looks, to click
  const tiles = page.locator('.chat-style-group .mine-tile');
  ok(await tiles.count() === 13 && await page.locator('.mine-tile[aria-checked="true"]').getAttribute('data-value') === 'quiet', 'settings: every style is a tile showing how it looks, the chosen one marked');
  await page.locator('.mine-tile[data-value="band"]').click();
  await page.waitForFunction(() => document.documentElement.dataset.mine === 'band');
  ok(await page.locator('.chat-mine-row select').inputValue() === 'band' && await page.locator('.mine-tile[aria-checked="true"]').getAttribute('data-value') === 'band', 'settings: clicking a tile chooses it, and the dropdown follows');
  await page.locator('.chat-mine-row select').selectOption('quiet');
  await page.waitForFunction(() => document.documentElement.dataset.mine === 'quiet');
  await page.screenshot({ path: `${OUT}/chat-mine-settings.png` });
}
// A phone (10 Dec): the list shows every way as it looks, so none has to be chosen to be seen.
{
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  const page = await ctx.newPage();
  await page.goto(BASE + '#/settings/appearance'); await page.waitForSelector('.chat-mine-row');
  await page.locator('#set-chat-mine-pick').tap(); await page.waitForSelector('.st-options .mine-sample');
  const seen = await page.locator('.st-options .st-option').evaluateAll((rows) => rows.map((r) => [r.querySelector('input').value, r.querySelector('.mine-sample')?.dataset.mine, !!r.querySelector('.when')]));
  ok(seen.length === 13 && seen.every(([v, shown, words]) => v === shown && !words), 'phone: each option in the list shows its own look, in place of words about it');
  const looks = await page.locator('.st-options .mine-sample .mp-q').evaluateAll((qs) => qs.map((q) => { const c = getComputedStyle(q); return [c.backgroundColor, c.borderTopWidth, c.borderRightWidth, c.borderBottomWidth, c.fontSize, c.fontStyle, c.fontWeight, c.borderRadius, c.textAlign, c.alignSelf, c.color].join('|'); }));
  ok(new Set(looks).size >= 11, `phone: the samples really differ (${new Set(looks).size} of 13 distinct)`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'phone: the list is no wider than the screen');
  await page.waitForTimeout(500); await page.screenshot({ path: `${OUT}/chat-mine-list-phone.png` });
  await page.locator('.st-option', { has: page.locator('input[value="band"]') }).tap();
  await page.waitForFunction(() => document.documentElement.dataset.mine === 'band');
  ok(await page.locator('.chat-style-group > .mine-preview, .chat-style-group .mine-preview:not(.mine-sample)').first().getAttribute('data-mine') === 'band', 'phone: tapping one chooses it and closes the list');
  await ctx.close();
}
// The same choice in the agent's own settings (10 Dec: looked for there first), for every agent's chat, with the way to the rest.
for (const [tag, opts] of [['desktop', { viewport: { width: 1280, height: 900 } }], ['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }]]) {
  const ctx = await browser.newContext(opts); const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(BASE + '#/agents/gary/settings'); await page.waitForSelector('.agent-look .chat-mine-row');
  // 13 Dec (density): one row naming the style, its button opening the gallery (the pictures are there).
  ok(await page.locator('.agent-look .chat-mine-row button').count() === 1 && await page.locator('.agent-look a[href="#/settings/appearance"]').count() === 0, `${tag}: the agent's settings have Your messages, opening its pictures, and no row that only leads to Appearance (11 Dec)`);
  await page.locator('.agent-look .chat-mine-row button').click(); await page.waitForSelector('.mine-sheet .mine-tile');
  await page.locator('.mine-sheet .mine-tile[data-value="pill"]').click();
  await page.waitForFunction(() => document.documentElement.dataset.mine === 'pill');
  ok(await page.locator('.mine-sheet .mine-tile[aria-checked="true"]').getAttribute('data-value') === 'pill', `${tag}: choosing there changes the chat's look at once, and marks the picture`);
  await page.keyboard.press('Escape'); await page.waitForFunction(() => !document.querySelector('.mine-sheet'));
  await page.locator('.agent-look .chat-mine-row').scrollIntoViewIfNeeded(); await page.waitForTimeout(900);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1) && errs.length === 0, `${tag}: nothing wider than the screen, no page errors ${errs.join(' | ')}`);
  await page.screenshot({ path: `${OUT}/agent-settings-chat-look-${tag}.png` });
  await page.goto(BASE + '#/settings/appearance'); await page.waitForSelector('.chat-mine-row');
  ok(await page.locator('.chat-style-group .mine-preview:not(.mine-sample)').getAttribute('data-mine') === 'heading', `${tag}: Settings › Appearance keeps the general choice (the agent's is its own: checks/chat_mine_per_agent.mjs)`);
  await ctx.close();
}
// 11 Dec: Appearance has one Chat section, and in it the size of the words: yours and the agents', apart.
for (const [label, opts] of [['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }], ['desktop', { viewport: { width: 1440, height: 900 } }]]) {
  const ctx = await browser.newContext(opts); const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const sent = [];
  await ctx.route('**/api/v2/me/prefs', (r) => { if (r.request().method() !== 'PUT') return r.continue(); sent.push(r.request().postDataJSON()); return r.fulfill({ json: {} }); });
  await page.goto(`${BASE}#/settings/appearance`); await page.waitForSelector('.text-size-row');
  const heads = await page.locator('.st-group .st-h').allTextContents();
  ok(heads.filter((t) => /^Chat$/.test(t.trim())).length === 1 && !/In each conversation/.test(await page.locator('.main').innerText()), `${label}: Appearance has one Chat section (${heads.join(', ')})`);
  ok(await page.locator('.chat-style-group .text-size-row').count() === 2 && await page.locator('.chat-style-group #set-thinking').count() === 1 && await page.locator('.chat-style-group #set-debug').count() === 1,
    `${label}: with Your text, Agents' text, Show thinking and Debug details in it`);
  const pickSize = async (pref, name) => {
    const c = page.locator(`[data-choice="${pref}"], select[name="${pref}"]`).first();
    if (opts.isMobile) { await c.tap(); await page.locator('.st-option', { hasText: name }).tap(); } else await c.selectOption(name.toLowerCase());
    await page.waitForTimeout(400);
  };
  await pickSize('text_mine', 'Large'); await pickSize('text_agent', 'Small');
  ok(await page.evaluate(() => document.documentElement.dataset.textMine === 'large' && document.documentElement.dataset.textAgent === 'small'), `${label}: choosing a size applies at once`);
  ok(sent.some((b) => b.text_mine === 'large') && sent.some((b) => b.text_agent === 'small'), `${label}: and is saved with your login`);
  await page.screenshot({ path: `${process.argv[2]}/text-size-settings-${label}.png`, fullPage: true });
  await page.goto(`${BASE}#/chat/gary`); await page.waitForSelector('.mx-turn.agent .msg.assistant');
  const z = await page.evaluate(() => { const g = (q) => { const e = document.querySelector(q); return e ? Number(getComputedStyle(e).zoom) : null; };
    return [g('.mx-turn.me .msg.user'), g('.mx-turn.agent .msg.assistant')]; });
  ok(z[0] > 1.1 && z[1] < 0.95, `${label}: in a chat your words are larger and the agent's smaller (${z.join(', ')})`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: no sideways scroll`);
  await page.screenshot({ path: `${process.argv[2]}/text-size-chat-${label}.png` });
  ok(!errs.length, `${label}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
