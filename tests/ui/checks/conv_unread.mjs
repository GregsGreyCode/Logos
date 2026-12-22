// A conversation with something you have not seen says so (9 Dec: "if i'm up to date with luna in my main chat but if
// i've got unread messages in my daily question conversation, i would like it visible ... a little notification icon next
// to the conversation title in the chats column"). A count at the end of its row in the Chats column on a desktop (22 Dec: where
// the time was, so it is plain there is something to open), a dot on the phone's chips: for a reply from the agent in a conversation you are not in, and for Main when you are in another one.
// Not for the one on screen, not for your own messages, not for anything from before this began. Opening it clears the
// dot, here and after a reload (the marks are kept on the chat server), and marks from another device are followed.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const D = '!dm:test', ME = '@gary:test';

// ── Desktop: the Chats column ──
{
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const rows = () => page.locator('.convs .conv-link').evaluateAll((els) => els.map((e) => ({ title: e.querySelector('.conv-title').textContent, dot: !!e.querySelector('.conv-new'), on: e.getAttribute('aria-current') === 'true' })));
  const dots = async () => (await rows()).filter((r) => r.dot).map((r) => r.title);
  // Conversations from before this began: listed by the server, the agent's reply the last word in each.
  await page.goto(BASE + '#/chat/household'); await page.waitForTimeout(1500);
  const old = await page.evaluate(() => window.__mx.addListedThread('!dm:test', 'Course help', null, 3, 3));
  await page.goto(BASE + '#/chat/gary'); await page.waitForTimeout(1500);
  ok((await rows()).some((r) => r.title === 'Course help') && (await dots()).length === 0, `nothing from before this began has a dot (${JSON.stringify(await rows())})`);

  const ids = await page.evaluate(() => ({ daily: window.__mx.addThread('!dm:test', 'Daily question', 'What made you smile today?'), trip: window.__mx.addThread('!dm:test', 'Holiday ideas', 'Sure.') }));
  await page.waitForTimeout(600);
  ok(JSON.stringify(await dots()) === JSON.stringify(['Holiday ideas', 'Daily question']), `a reply in a conversation you are not in gives it a dot (${(await dots()).join(' | ')})`);
  // In the list the mark is a count where the row's time was (22 Dec), like an agent row's; a read row keeps its time.
  const geo = await page.locator('.conv-link.unread').first().evaluate((e) => { const t = e.querySelector('.conv-title').getBoundingClientRect(), n = e.querySelector('.conv-new'), d = n.getBoundingClientRect(), row = e.getBoundingClientRect();
    return { after: d.left >= t.right - 1, inRow: d.right <= row.right + 1, w: d.width, h: d.height, text: n.textContent, label: n.getAttribute('aria-label'), when: !!e.querySelector('.when'), mid: Math.abs((d.top + d.bottom) / 2 - (t.top + t.bottom) / 2) }; });
  ok(geo.after && geo.inRow && geo.w >= 18 && geo.h >= 18 && geo.mid <= 4 && geo.text === '1' && geo.label === '1 new message' && !geo.when, `a count sits at the end of the row in place of its time and is read out as "1 new message" (${JSON.stringify(geo)})`);
  ok(await page.locator('.convs .conv-link:not(.unread) .when').count() >= 1 && await page.locator('.convs .conv-link:not(.unread) .conv-new').count() === 0, 'a row with nothing new keeps its time and has no count');
  await page.evaluate(([d, id]) => { window.__mx.addReply(d, id, 'Or the first snow?'); window.__mx.addReply(d, id, 'Take your time.'); }, [D, ids.daily]); await page.waitForTimeout(500);
  ok(await page.locator('.convs .conv-link', { hasText: 'Daily question' }).locator('.conv-new').innerText() === '3', 'two more replies there: the count says 3');
  ok(!(await rows()).find((r) => r.title === 'Main conversation').dot, 'the conversation on screen has none');
  await page.screenshot({ path: `${OUT}/conv_unread_desktop.png` });

  // Your own message there (from your phone, say) is not news; the agent's next reply is.
  await page.evaluate(([d, id, me]) => window.__mx.addReply(d, id, 'Seeing the sea', me), [D, ids.trip, ME]); await page.waitForTimeout(500);
  ok(JSON.stringify(await dots()) === JSON.stringify(['Daily question']), `after your own message in it, no dot (${(await dots()).join(' | ')})`);
  await page.evaluate(([d, id]) => window.__mx.addReply(d, id, 'Lovely. Portugal?'), [D, ids.trip]); await page.waitForTimeout(500);
  ok((await dots()).includes('Holiday ideas'), 'the agent answering again brings it back');

  // Open one: its dot goes, the other stays; a message arriving in Main meanwhile gives Main one.
  await page.goto(`${BASE}#/chat/gary/thread/${encodeURIComponent(ids.daily)}`); await page.waitForTimeout(1200);
  ok(JSON.stringify(await dots()) === JSON.stringify(['Holiday ideas']), `opening a conversation clears its dot only (${(await dots()).join(' | ')})`);
  await page.evaluate((d) => window.__mx.addEvent(d, { msgtype: 'm.text', body: 'The plumber confirmed Friday.' }), D); await page.waitForTimeout(500);
  ok((await dots()).includes('Main conversation'), 'a message in Main while you are in another conversation gives Main a dot');
  ok(await page.evaluate(() => (window.__mx.accountSaved || []).some(([r, t, c]) => r === '!dm:test' && t === 'logos.seen' && c.floor > 0 && Object.keys(c.at).length > 0)), 'what you have seen is kept on the chat server');

  // A reload: the marks are still on the server.
  await page.reload(); await page.waitForTimeout(1800);
  // (the stand-in makes its messages afresh on a reload, so only the kept marks are checked)
  ok(await page.evaluate(() => { const c = JSON.parse(localStorage.getItem('fake.accountData'))['!dm:test|logos.seen']; return c && c.floor > 0; }), 'the marks are still there after a reload');

  // Seen on another device: the dot goes here without a reload.
  await page.goto(BASE + '#/chat/gary'); await page.waitForTimeout(1200);
  const again = await page.evaluate(() => window.__mx.addThread('!dm:test', 'Boiler quote', 'It is 240.')); await page.waitForTimeout(500);
  ok((await dots()).includes('Boiler quote'), 'a new conversation with a reply has a dot');
  await page.evaluate(([d, id]) => { const c = JSON.parse(localStorage.getItem('fake.accountData'))[`${d}|logos.seen`]; window.__mx.seenElsewhere(d, { ...c, at: { ...c.at, [id]: Date.now() + 100000 } }); }, [D, again]);
  await page.waitForTimeout(500);
  ok(!(await dots()).includes('Boiler quote'), 'read on another device, the dot goes here too');
  ok(errs.length === 0, `desktop: no page errors ${errs.join('|')}`);
  await page.close();
}

// ── Phone: the chips ──
{
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(BASE + '#/chat/gary'); await page.waitForTimeout(2000);
  const id = await page.evaluate(() => window.__mx.addThread('!dm:test', 'Daily question', 'What made you smile today?')); await page.waitForTimeout(700);
  const chips = () => page.locator('.mx-topics .mx-chip').evaluateAll((els) => els.map((e) => ({ t: e.querySelector('.chip-text').textContent, dot: !!e.querySelector('.conv-new'), w: e.getBoundingClientRect().width,
    inside: (() => { const d = e.querySelector('.conv-new'); if (!d) return true; const a = d.getBoundingClientRect(), b = e.getBoundingClientRect(); return a.left >= b.left && a.right <= b.right; })() })));
  let c = await chips();
  ok(c.find((x) => x.t === 'Daily question')?.dot && !c.find((x) => x.t === 'Main').dot, `phone: the chip of a conversation with a reply has a dot, Main has none (${JSON.stringify(c.map((x) => [x.t, x.dot]))})`);
  ok(c.every((x) => x.inside), 'phone: the dot is inside its chip');
  const listDot = () => page.locator('.mx-chips .mx-chip.panel .conv-new').count();
  ok(await listDot() === 1 && /new messages/.test(await page.locator('.mx-chips .mx-chip.panel').getAttribute('aria-label')), 'phone: ☰ has a dot too, for a chip scrolled out of the row (10 Dec)');
  await page.screenshot({ path: `${OUT}/conv_unread_phone.png` });
  await page.goto(`${BASE}#/chat/gary/thread/${encodeURIComponent(id)}`); await page.waitForTimeout(1200);
  c = await chips();
  ok(!c.some((x) => x.dot), 'phone: opened, the dot is gone');
  ok(await listDot() === 0, 'phone: and the one on ☰');
  ok(errs.length === 0, `phone: no page errors ${errs.join('|')}`);
  await page.close();
}
await browser.close();
