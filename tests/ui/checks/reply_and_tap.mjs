// Reply and tap-to-react (28 Nov): a tap or click on a message brings its emoji row (not only ☺ or a long
// press), which has Copy and Reply; Reply puts a "Replying to …" strip above the box, ✕ drops it, and the message
// sent carries m.in_reply_to with the quote shown above it. On a desktop and a phone.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
// Narrow the new looks with ONLY_LOOKS=blueprint,clay (the old five always run).
const ONLY = process.env.ONLY_LOOKS ? process.env.ONLY_LOOKS.split(',') : null;
const keepLook = (l) => !ONLY || ['glass', 'hud', 'warm', 'paper', 'pop'].includes(l) || ONLY.includes(l);
const out = process.argv[2] || '.';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
for (const [tag, opts] of [['desktop', { viewport: { width: 1440, height: 900 } }],
  ['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }]]) {
  const page = await (await browser.newContext(opts)).newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/chat/gary`); await page.waitForTimeout(2500);
  const msg = page.locator('.log .msg.assistant').last();
  if (tag === 'phone') await msg.tap({ position: { x: 20, y: 12 } }); else await msg.click({ position: { x: 20, y: 12 } });
  await page.waitForTimeout(400);
  ok(await page.locator('.mx-picker').isVisible(), `${tag}: a tap on a message brings its emoji row`);
  ok(await page.locator('.mx-picker .mx-reply').isVisible() && await page.locator('.mx-picker button', { hasText: '👍' }).isVisible(),
    `${tag}: the row has the emoji and Reply`);
  await page.locator('.mx-picker .mx-reply').click(); await page.waitForTimeout(300);
  const bar = page.locator('.mx-reply-bar');
  ok(await bar.isVisible() && /Replying to/.test(await bar.innerText()), `${tag}: Replying to … above the box`);
  ok(await page.evaluate(() => document.activeElement?.id?.startsWith('chat-input')), `${tag}: the box has the focus`);
  if (tag === 'desktop') {
    const b = await bar.boundingBox(), box = await page.locator('.composer').boundingBox();
    ok(b && box && b.y + b.height <= box.y + 2, `${tag}: the strip sits right above the box`);
  }
  await page.locator('.mx-reply-x').click(); await page.waitForTimeout(200);
  ok(await bar.isHidden(), `${tag}: ✕ drops the reply`);
  // Enter sends with a real keyboard; on a phone it makes a new line and only Send sends (1 Dec, via Luna).
  const box = page.locator('.composer textarea').first();
  const sendIt = () => (tag === 'phone' ? page.locator('form.composer .send-btn').first().tap() : box.press('Enter'));
  if (tag === 'phone') {
    const before = (await page.evaluate(() => window.__mx.sent.length));
    await box.fill('two'); await box.press('Enter'); await box.pressSequentially('lines'); await page.waitForTimeout(400);
    ok(await page.evaluate(() => window.__mx.sent.length) === before && await box.inputValue() === 'two\nlines', `${tag}: Enter makes a new line, nothing sent`);
    ok(await box.getAttribute('enterkeyhint') === 'enter', `${tag}: the keyboard shows a return key, not Send`);
    await box.fill('');
  } else {
    // Shift+Enter and Alt+Enter make a new line and send nothing (2 Dec).
    const before = (await page.evaluate(() => window.__mx.sent.length));
    await box.fill('one'); await box.press('Shift+Enter'); await box.pressSequentially('two');
    await box.press('Alt+Enter'); await box.pressSequentially('three'); await page.waitForTimeout(400);
    ok(await page.evaluate(() => window.__mx.sent.length) === before && await box.inputValue() === 'one\ntwo\nthree',
      `${tag}: Shift+Enter and Alt+Enter make new lines, nothing sent (${JSON.stringify(await box.inputValue())})`);
    await box.fill('');
  }
  // 19 Dec: words selected inside one message have Reply under them; the reply quotes those words alone.
  {
    const before = await page.evaluate(() => window.__mx.sent.length);
    await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'Two things.\n\nFirst, the plumber can come on Tuesday morning.\n\nSecond, the invoice for the roof is still open.' }));
    await page.waitForTimeout(800);
    const pick = (text) => page.evaluate((t) => { const ps = [...document.querySelectorAll('.log .msg.assistant p')].filter((p) => p.textContent.includes(t)); const p = ps[ps.length - 1];
      const r = document.createRange(); r.selectNodeContents(p); const s = getSelection(); s.removeAllRanges(); s.addRange(r); }, text);
    ok(await page.locator('.mx-part-reply').isHidden(), `${tag}: nothing selected, no Reply floating`);
    await pick('the invoice for the roof'); await page.waitForTimeout(300);
    const pb = page.locator('.mx-part-reply');
    const place = await page.evaluate(() => { const b = document.querySelector('.mx-part-reply').getBoundingClientRect(), r = getSelection().getRangeAt(0).getBoundingClientRect(), l = document.querySelector('.log').getBoundingClientRect();
      return { shown: b.width > 0, under: b.top >= r.bottom, inLog: b.bottom <= l.bottom + 1 && b.top >= l.top, inScreen: b.left >= 0 && b.right <= innerWidth }; });
    ok(place.shown && place.inLog && place.inScreen, `${tag}: selected words in a message have Reply by them, on screen (${JSON.stringify(place)})`);
    await page.screenshot({ path: `${out}/reply-part-${tag}.png` });
    if (tag === 'phone') await pb.tap(); else await pb.click();
    await page.waitForTimeout(300);
    ok(await bar.isVisible() && (await bar.innerText()).includes('Second, the invoice for the roof is still open.') && !(await bar.innerText()).includes('plumber'), `${tag}: Replying to … shows the selected words alone`);
    ok(await pb.isHidden() && await page.evaluate(() => String(getSelection()) === '' && document.activeElement?.id?.startsWith('chat-input')), `${tag}: the button goes, the box has the focus`);
    await page.locator('.composer textarea').first().fill('paid it yesterday');
    await sendIt(); await page.waitForTimeout(1200);
    const [, c] = await page.evaluate((n) => window.__mx.sent[n], before);
    ok(/^> [^\n:]+: Second, the invoice for the roof is still open\.\n\npaid it yesterday$/.test(c.body) && c['m.relates_to']?.['m.in_reply_to']?.event_id, `${tag}: the agent gets that part as the quote, as a reply to the message (${JSON.stringify(c.body)})`);
    const q = page.locator('.log .msg.user').last().locator('.mx-quote-text');
    ok(await q.innerText() === 'Second, the invoice for the roof is still open.', `${tag}: the reply shows the part it answers as its quote`);
    // Words selected across two messages, or none: no button.
    await page.evaluate(() => { const ms = document.querySelectorAll('.log .msg[data-ev]'); const r = document.createRange(); r.setStart(ms[0], 0); r.setEnd(ms[ms.length - 1], 1); const s = getSelection(); s.removeAllRanges(); s.addRange(r); });
    await page.waitForTimeout(500);
    ok(await pb.isHidden(), `${tag}: a selection across messages has no Reply`);
    await page.evaluate(() => getSelection().removeAllRanges()); await page.waitForTimeout(400);
  }
  // 19 Dec: an agent's answer written before each step of its work arrives as several messages: shown once.
  {
    const A = "I've added the link for the hoop earrings to the page in my brain.";
    const count = () => page.locator('.log .msg.assistant', { hasText: "I've added the link for the hoop earrings" }).count();
    await page.evaluate((a) => { const m = window.__mx; m.addEvent('!dm:test', { msgtype: 'm.text', body: 'add this link please' }, '@gary:test'); m.addEvent('!dm:test', { msgtype: 'm.text', body: a }); }, A);
    await page.waitForTimeout(600);
    const second = await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: "I've added" }));
    await page.waitForTimeout(600);
    ok(await count() === 1 && (await page.locator('.log .msg.assistant').last().locator('p').last().innerText()) === A, `${tag}: a message that so far only repeats the one before is not drawn`);
    await page.evaluate(([id, a]) => window.__mx.editEvent('!dm:test', id, a), [second, A]); await page.waitForTimeout(600);
    ok(await count() === 1, `${tag}: the same words twice are shown once`);
    await page.evaluate((a) => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: a.replace('brain.', "brain, and logged it in today's inbox.") }), A);
    await page.waitForTimeout(600);
    ok(await count() === 1 && /and logged it in today's inbox\.$/.test(await page.locator('.log .msg.assistant').last().locator('p').last().innerText()), `${tag}: said again with more after it: only the fuller one is shown`);
    await page.evaluate(() => { const m = window.__mx; m.addEvent('!dm:test', { msgtype: 'm.text', body: 'Let me look at the calendar first.' }); m.addEvent('!dm:test', { msgtype: 'm.text', body: 'You are free on Thursday afternoon.' }); });
    await page.waitForTimeout(600);
    ok(await page.locator('.log .msg.assistant', { hasText: 'Let me look at the calendar first.' }).count() === 1 && await page.locator('.log .msg.assistant', { hasText: 'You are free on Thursday' }).count() === 1, `${tag}: two different messages in a row are both shown`);
  }
  // Send a reply to an earlier message (not the one just above) and see its quote.
  const earlier = page.locator('.log .msg.user').first();
  await earlier.click({ position: { x: 10, y: 10 } }); await page.waitForTimeout(300);
  await page.locator('.mx-picker .mx-reply').click(); await page.waitForTimeout(200);
  await page.locator('.composer textarea').first().fill('answering that one');
  await sendIt(); await page.waitForTimeout(1200);
  const mine = page.locator('.log .msg.user').last();
  ok(await mine.locator('.mx-quote').isVisible(), `${tag}: the reply shows a quote of the message it answers`);
  ok((await mine.innerText()).includes('answering that one') && !(await mine.innerText()).includes('> <'), `${tag}: no "> <name>" text in the reply`);
  ok(await bar.isHidden(), `${tag}: the strip goes once sent`);
  // "> Name: the whole quote", so hermes tells the agent which message. Never "> <@…>": mautrix strips that form.
  const sent = await page.evaluate(() => window.__mx.sent[window.__mx.sent.length - 1][1]);
  ok(/^> [^<\n][^\n]*: /.test(sent.body) && sent.body.endsWith('\n\nanswering that one') && !sent.body.includes('…'),
    `${tag}: sent with the author's name and the whole quote (${JSON.stringify(sent.body).slice(0, 80)})`);
  ok(sent['m.relates_to']?.['m.in_reply_to']?.event_id, `${tag}: and m.in_reply_to`);
  // A person's reply to the message just above shows its quote too (2 Dec: it looked like a new message). Only
  // an agent's answer to the message just above (it marks every answer so) shows none.
  // On its own words, under its quote: your message has no padding round it now (9 Dec), so its top left is the quote.
  { const mine = page.locator('.log .msg.user').last(); const box = await mine.boundingBox(); await mine.click({ position: { x: box.width - 10, y: box.height - 8 } }); } await page.waitForTimeout(300);
  await page.locator('.mx-picker .mx-reply').click(); await page.waitForTimeout(200);
  await page.locator('.composer textarea').first().fill('and this one');
  await sendIt(); await page.waitForTimeout(1200);
  ok(await page.locator('.log .msg.user').last().locator('.mx-quote').isVisible(), `${tag}: a reply to the message just above shows its quote`);
  // In your own bubble the quote's line and box show (5 Dec: the line was the accent colour on an accent bubble, so
  // nothing set the quote apart). Just sent, and for a reply of yours that comes from the server (as after a reload);
  // in every look. A tap on it shows the message it answers, as on an agent's.
  const firstId = await page.locator('.log .msg.user').first().getAttribute('data-ev');
  await page.evaluate((id) => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'a reply of mine from the server',
    'm.relates_to': { 'm.in_reply_to': { event_id: id } } }, '@gary:test'), firstId);
  await page.waitForTimeout(600);
  const fromServer = page.locator('.log .msg.user', { hasText: 'a reply of mine from the server' });
  ok(await fromServer.locator('.mx-quote').isVisible(), `${tag}: a reply of yours from the server shows its quote`);
  // The line is the bubble's text colour, but in Terminal HUD and Paper & ink the accent, as on an agent's quote.
  const quoteShows = () => page.evaluate(() => [...document.querySelectorAll('.log .msg.user .mx-quote')].every((q) => {
    const accentLook = ['hud', 'paper'].includes(document.documentElement.dataset.look);
    const probe = document.createElement('i'); probe.style.color = 'var(--accent)'; q.closest('.msg').append(probe);
    const accent = getComputedStyle(probe).color; probe.remove();
    const lineWanted = accentLook ? accent : getComputedStyle(q.closest('.msg')).color;
    const s = getComputedStyle(q), b = getComputedStyle(q.closest('.msg'));
    const boxAlpha = Number((s.backgroundColor.match(/[\d.]+(?=\)$)/) || [1])[0]);
    return q.offsetHeight > 20 && parseFloat(s.borderLeftWidth) >= 3 && s.borderLeftColor !== b.backgroundColor
      && s.borderLeftColor === lineWanted && s.backgroundColor !== b.backgroundColor && boxAlpha >= 0.15; }));
  const lookNow = await page.evaluate(() => { const d = document.documentElement.dataset; return [d.look, d.theme, d.mode]; });
  for (const [look, theme] of [['glass', 'dark'], ['glass', 'light'], ['hud', 'dark'], ['warm', 'light'], ['warm', 'dark'], ['paper', 'light'], ['paper', 'dark'], ['pop', 'light'], ['pop', 'dark'], ['blueprint', 'dark'], ['broadsheet', 'light'], ['clay', 'light'], ['clay', 'dark'], ['contrast', 'light'], ['contrast', 'dark'], ['amber', 'dark']].filter(([l]) => keepLook(l))) {
    await page.evaluate(([l, t]) => { const d = document.documentElement; d.dataset.look = l; d.dataset.theme = t; d.dataset.mode = t; }, [look, theme]); await page.waitForTimeout(150);
    ok(await quoteShows(), `${tag}: ${look} ${theme}: the quote in your own bubble has a line and a box that show on it`);
  }
  await page.evaluate(([l, t, m]) => { const d = document.documentElement; d.dataset.look = l; d.dataset.theme = t; d.dataset.mode = m; }, lookNow);
  await fromServer.locator('.mx-quote').click(); await page.waitForTimeout(200);
  ok(await page.locator('.log .msg.user').first().evaluate((el) => el.classList.contains('flash')), `${tag}: a tap on your own quote shows the message it answers`);
  // A reply to a message further back than the page holds (10 Dec): its words are fetched, not "an earlier message".
  const farId = await page.evaluate(() => { const had = new Set(Object.keys(window.__mx.far)); window.__mx.addFarThread('!dm:test', 'What was your first job?', '@gary:test', 0, 0);
    const id = Object.keys(window.__mx.far).find((k) => !had.has(k));
    window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'That sounds like hard work.', 'm.relates_to': { 'm.in_reply_to': { event_id: id } } }); return id; });
  const farQuote = page.locator('.log .msg.assistant', { hasText: 'That sounds like hard work.' }).locator('.mx-quote-text');
  await farQuote.filter({ hasText: 'What was your first job?' }).waitFor({ timeout: 4000 }).catch(() => {});
  ok(!!farId && (await farQuote.textContent()) === 'What was your first job?', `${tag}: a reply to a message further back shows that message's words (${await farQuote.textContent().catch(() => 'no quote')})`);
  // A voice message of your own is all words, each a button (a tap fixes it): on a phone a hold on a word still
  // brings the row, so it can be replied to (6 Dec); the Fix sheet does not open with it.
  if (tag === 'phone') {
    await page.keyboard.press('Escape');
    await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'Book the dentist and ask about Sunday', 'org.logos.voice': { seconds: 3 } }, '@gary:test'));
    await page.waitForTimeout(800);
    const word = page.locator('.mx-turn.me .mx-voice-words button.mx-w', { hasText: 'dentist' });
    const at = await word.boundingBox();
    const ev = { pointerType: 'touch', pointerId: 7, isPrimary: true, bubbles: true, clientX: at.x + 5, clientY: at.y + 5 };
    await word.dispatchEvent('pointerdown', ev); await page.waitForTimeout(600);
    const again = page.locator('.mx-turn.me .mx-voice-words button.mx-w', { hasText: 'dentist' });
    await again.dispatchEvent('pointerup', ev); await page.waitForTimeout(300);
    ok(await page.locator('.mx-picker .mx-reply').isVisible(), `${tag}: a hold on a word of your own voice message brings its row`);
    ok(await page.locator('input[id^="fx-heard-"]').count() === 0, `${tag}: and no Fix sheet`);
    await page.locator('.mx-picker .mx-reply').click(); await page.waitForTimeout(200);
    ok(/Book the dentist/.test(await bar.innerText()), `${tag}: Reply quotes your own voice message`);
    await page.locator('.mx-reply-x').click();
    await again.tap(); await page.waitForTimeout(400);
    ok(await page.locator('input[id^="fx-heard-"]').isVisible(), `${tag}: a tap on the word still opens Fix a word`);
    // A voice message sent as a reply: the quote is drawn from the message it answers, not written again in its words.
    await page.keyboard.press('Escape');
    await page.evaluate((id) => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: '> Finn: What was your first job?\n\nA paper round, I think', 'org.logos.voice': { seconds: 3 },
      'm.relates_to': { 'm.in_reply_to': { event_id: id } } }, '@gary:test'), farId);
    await page.waitForTimeout(800);
    const spoken = page.locator('.mx-turn.me', { has: page.locator('.mx-voice-words') }).last();
    ok((await spoken.locator('.mx-voice-words').textContent()) === 'A paper round, I think', `${tag}: a voice reply's words leave out the quoted line (${await spoken.locator('.mx-voice-words').textContent()})`);
    ok(await spoken.locator('.mx-quote').count() === 1, `${tag}: and its quote is the box above`);
  }
  await page.waitForTimeout(1300);
  if (tag === 'desktop') await page.screenshot({ path: `${out}/desk/reply_and_tap.png` });
  ok(!errs.length, `${tag}: no page errors (${errs.join('; ').slice(0, 120)})`);
}
await browser.close();
