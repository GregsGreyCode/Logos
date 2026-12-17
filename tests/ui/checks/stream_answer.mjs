// An answer written into the chat as it comes (docs/streaming.md; `streaming: true` in an agent's definition): the
// agent sends its first words as a message, then edits that message (Matrix m.replace) every second or two as more
// arrive. On the page that is one message that grows in its place: "is thinking" goes with the first words (the agent
// still counts as working: Stop stays), nothing else on the page is rebuilt for an edit, the chat stays at the end only
// if you were at the end, there is no "edited" under it, a table or a code block half written reads sensibly, no
// read receipt goes out per edit, and the chats list and Notifications count it once, saying what it says now.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const D = '!dm:test', G = '!group:test', HH = '@household-agent:test';
const INTRO = 'Tomorrow is a full day, so here it is in order. ' + Array.from({ length: 30 }, (_, i) => `Point ${i + 1} of the plan, said in a sentence of ordinary length.`).join('\n\n');
// What the agent has written so far, one edit after another: words, a table arriving row by row, a code block opening.
const STEPS = [
  'Tomorrow is a',
  'Tomorrow is a full day, so here it is in order.',
  INTRO,
  INTRO + '\n\n| Day | Plan |',
  INTRO + '\n\n| Day | Plan |\n|---|---|\n| Friday | The plumber at ni',
  INTRO + '\n\n| Day | Plan |\n|---|---|\n| Friday | The plumber at nine |\n| Saturday | Market |\n\nTo send:\n\n```\nHello, Friday at nine',
  INTRO + '\n\n| Day | Plan |\n|---|---|\n| Friday | The plumber at nine |\n| Saturday | Market |\n\nTo send:\n\n```\nHello, Friday at nine suits us.\n```\n\nThat is all of it.',
];

for (const [label, opts] of [['desktop', { viewport: { width: 1440, height: 900 } }], ['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }]]) {
  const ctx = await browser.newContext(opts); const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(BASE + '#/chat/gary'); await page.waitForSelector('.mx-turn'); await page.waitForTimeout(800);
  const thinking = () => page.locator('.mx-thinking').evaluate((el) => ({ shown: getComputedStyle(el).display !== 'none', working: !el.hidden }));
  const turns = () => page.locator('.log .mx-turn').count();
  const atEnd = () => page.locator('.log').evaluate((l) => l.scrollHeight - l.scrollTop - l.clientHeight);

  // You ask; the agent starts work.
  await page.evaluate((d) => { window.__mx.addMine(d, 'What is on tomorrow?', null); window.__mx.typing(d, true); }, D);
  await page.waitForTimeout(400);
  ok((await thinking()).shown, `${label}: before any words, the agent is shown thinking`);
  const before = await turns();

  // The first words arrive as a message.
  const id = await page.evaluate((d) => window.__mx.addEvent(d, { msgtype: 'm.text', body: 'Tomorrow' }), D);
  await page.waitForTimeout(400);
  const answer = page.locator(`.log .msg.assistant[data-ev="${id}"]`);
  ok(await turns() === before + 1 && (await answer.innerText()).includes('Tomorrow'), `${label}: the first words are a message`);
  let t = await thinking();
  ok(!t.shown && t.working, `${label}: "is thinking" goes as soon as the first words are there, and the agent still counts as working (${JSON.stringify(t)})`);
  ok(await page.locator('.send-btn').getAttribute('data-mode') === 'stop', `${label}: Stop stays while the answer is written`);

  // Every other message on the page is marked: an edit must leave them be (the page is not rebuilt for it).
  await page.evaluate((own) => { for (const el of document.querySelectorAll('.log .mx-turn')) if (!el.querySelector(`.msg[data-ev="${own}"]`)) el.__kept = true; }, id);
  const keptBefore = await page.evaluate(() => [...document.querySelectorAll('.log .mx-turn')].filter((el) => el.__kept).length);
  const receipts = await page.evaluate(() => (window.__mx.receipts || []).length);
  const bell = await page.evaluate(async () => (await (await import('/ui/notify.js')).countNew()).messages);

  // The edits: the message grows.
  let last = 0, grew = true, one = true, raw = [];
  for (const [i, body] of STEPS.entries()) {
    await page.evaluate(([d, ev, b]) => window.__mx.editEvent(d, ev, b), [D, id, body]);
    await page.waitForTimeout(350);
    // The edit's words come a few at a time (the smooth reveal, checks/stream_smooth.mjs): looked at once they are all there.
    for (let was = -1, n = (await answer.innerText()).length, k = 0; n !== was && k < 12; k++) { await page.waitForTimeout(250); was = n; n = (await answer.innerText()).length; }
    const now = (await answer.innerText()).length;
    grew = grew && now >= last && (i === 0 || i === 3 || now > last);      // (step 3 adds only a table's first row, held back)
    last = now;
    one = one && await turns() === before + 1;
    if (i === 3) raw.push(['a table header alone is not shown as a line of bars', !(await answer.innerText()).includes('| Day')]);
    if (i === 4) raw.push(['with its rule the table is a table, and the row half written waits', await answer.locator('.md-table table').count() === 1 && !(await answer.innerText()).includes('The plumber at ni')]);
    if (i === 5) raw.push(['a code block still open is shown as code', await answer.locator('pre code').count() === 1 && (await answer.locator('pre code').innerText()).includes('Hello, Friday at nine') && !(await answer.innerText()).includes('```')]);
    if (i === 2) { ok(await atEnd() < 4, `${label}: at the end of the chat, it stays at the end as the answer grows (${await atEnd()} px short)`);
      await page.screenshot({ path: `${OUT}/stream-answer-${label}-writing.png` }); }
  }
  ok(one, `${label}: one message on the page throughout (${await turns() - before} after ${STEPS.length} edits)`);
  ok(grew && (await answer.innerText()).includes('That is all of it.'), `${label}: its text grows to the whole answer`);
  for (const [what, fine] of raw) ok(fine, `${label}: ${what}`);
  ok(!(await answer.innerText()).includes('* Tomorrow') && !(await answer.innerText()).startsWith('*'), `${label}: the edit's "* " is not shown`);
  ok(!/edited/.test(await answer.locator('xpath=..').innerText()), `${label}: no "edited" under the agent's answer`);
  const kept = await page.evaluate(() => [...document.querySelectorAll('.log .mx-turn')].filter((el) => el.__kept).length);
  ok(kept === keptBefore && kept > 0, `${label}: the other messages were left as they were, not drawn again (${kept} of ${keptBefore})`);
  ok(await page.evaluate(() => (window.__mx.receipts || []).length) - receipts <= 1, `${label}: no read receipt per edit`);
  t = await thinking();
  ok(!t.shown, `${label}: no "is thinking" under the words while they come`);
  // As a page (chat-page.css): no bubble, the reading width, the table as wide as the answer, Copy on the code.
  const look = await answer.evaluate((el) => { const cs = getComputedStyle(el); return { border: cs.borderTopWidth, bg: cs.backgroundColor, copy: el.querySelectorAll('.mx-copy').length, folded: el.classList.contains('folded'),
    table: el.querySelector('.md-table table').getBoundingClientRect().width >= el.getBoundingClientRect().width - 4 }; });
  ok(look.border === '0px' && look.bg === 'rgba(0, 0, 0, 0)' && look.copy === 1 && look.table && !look.folded, `${label}: it is laid out as a page as any answer is (${JSON.stringify(look)})`);

  // Scrolled up to read: the next words do not pull the chat down.
  await page.locator('.log').evaluate((l) => { l.scrollTop = Math.max(0, l.scrollTop - 600); l.dispatchEvent(new Event('scroll')); });
  await page.waitForTimeout(200);
  const held = await page.locator('.log').evaluate((l) => l.scrollTop);
  await page.evaluate(([d, ev, b]) => window.__mx.editEvent(d, ev, b), [D, id, STEPS[STEPS.length - 1] + '\n\n' + Array.from({ length: 8 }, (_, i) => `And one more line, number ${i + 1}.`).join('\n\n')]);
  await page.waitForTimeout(400);
  const after = await page.locator('.log').evaluate((l) => l.scrollTop);
  ok(Math.abs(after - held) <= 2 && await atEnd() > 100, `${label}: scrolled up, the chat stays where you are reading (${held} → ${after})`);

  // Notifications: the answer is one new message, whatever the number of edits (this chat is on screen and read).
  const bellNow = await page.evaluate(async () => (await (await import('/ui/notify.js')).countNew()).messages);
  ok(bellNow - bell <= 1, `${label}: Notifications did not count the edits (${bell} → ${bellNow})`);

  // It stops: the agent is done. Nothing left of "thinking"; drawn afresh, it is still one message with no "edited".
  await page.evaluate((d) => window.__mx.typing(d, false), D);
  await page.waitForTimeout(300);
  t = await thinking();
  ok(!t.shown && !t.working && await page.locator('.send-btn').getAttribute('data-mode') !== 'stop', `${label}: done, the agent no longer counts as working`);
  await page.evaluate((d) => window.__mx.addMine(d, 'Thanks', null), D); await page.waitForTimeout(500);
  ok(await turns() === before + 2 && !/edited/.test(await answer.locator('xpath=..').innerText()) && (await answer.innerText()).includes('number 8'), `${label}: drawn afresh, still one message, whole, with no "edited"`);
  await page.screenshot({ path: `${OUT}/stream-answer-${label}.png` });

  // A pause in the writing while the agent still works (it went to look something up): "is thinking" comes back.
  await page.evaluate((d) => window.__mx.typing(d, true), D);
  const next = await page.evaluate((d) => window.__mx.addEvent(d, { msgtype: 'm.text', body: 'One moment' }), D);
  await page.waitForTimeout(400);
  ok(!(await thinking()).shown, `${label}: a new answer begins: no "is thinking"`);
  await page.waitForTimeout(4300);
  ok((await thinking()).shown, `${label}: nothing more for a few seconds and still working: "is thinking" is back`);
  await page.evaluate(([d, ev]) => { window.__mx.editEvent(d, ev, 'One moment. Done: it is booked.'); window.__mx.typing(d, false); }, [D, next]);
  await page.waitForTimeout(400);

  // A person's own edited message still says so (only an agent's does not).
  const mine = await page.evaluate((d) => { const ev = window.__mx.addMine(d, 'See you at ten', null); window.__mx.editEvent(d, ev, 'See you at eleven', '@gary:test'); return ev; }, D);
  await page.waitForTimeout(500);
  const own = page.locator(`.log .msg.user[data-ev="${mine}"]`);
  ok((await own.innerText()).includes('eleven') && /edited/.test(await own.locator('xpath=..').innerText()), `${label}: your own edited message still says "edited"`);

  // The chats list and Notifications, for an answer written in a chat that is not on screen (the household group):
  // one more unread, not one per edit, and the row says what the answer says now.
  await page.goto(BASE + '#/chat'); await page.waitForSelector('.void-group.with-pic', { state: 'attached' }); await page.waitForTimeout(800); await page.locator('.void-tab-groups').click({ timeout: 1500 }).catch(() => {}); await page.waitForTimeout(400);   // the Groups tab, where the list is tabbed
  const row = page.locator('.void-group.with-pic[data-room="!group:test"]');
  const unread = async () => Number(await row.locator('.void-unread').count() ? await row.locator('.void-unread').innerText() : 0);
  const u0 = await unread();
  const b0 = await page.evaluate(async () => (await (await import('/ui/notify.js')).unreadFromAgents([{ name: 'household', display_name: 'Household agent', matrix_id: '@household-agent:test' }])).length);
  await page.evaluate(async ([g, hh]) => {
    const ev = window.__mx.addEvent(g, { msgtype: 'm.text', body: 'The' }, hh);
    for (const b of ['The bins', 'The bins go out', 'The bins go out tonight, both of them.']) { await new Promise((r) => setTimeout(r, 150)); window.__mx.editEvent(g, ev, b, hh); }
  }, [G, HH]);
  await page.waitForTimeout(900);
  const items = await page.evaluate(async () => (await (await import('/ui/notify.js')).unreadFromAgents([{ name: 'household', display_name: 'Household agent', matrix_id: '@household-agent:test' }])).map((i) => i.text));
  ok(items.length - b0 === 1 && items.includes('The bins go out tonight, both of them.') && !items.some((x) => x.startsWith('*')), `${label}: Notifications lists the answer once, as it reads now (${b0} → ${items.length})`);
  await page.goto(BASE + '#/home'); await page.waitForTimeout(600); await page.goto(BASE + '#/chat'); await page.waitForSelector('.void-group.with-pic', { state: 'attached' }); await page.waitForTimeout(800); await page.locator('.void-tab-groups').click({ timeout: 1500 }).catch(() => {}); await page.waitForTimeout(400);   // the Groups tab, where the list is tabbed
  ok(await unread() - u0 === 1, `${label}: the chats list counts it as one unread message (${u0} → ${await unread()})`);
  ok((await row.locator('.void-group-last').innerText()).includes('The bins go out tonight, both of them.'), `${label}: and shows what it says now, not its first word (${await row.locator('.void-group-last').innerText()})`);
  ok(errs.length === 0, `${label}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
