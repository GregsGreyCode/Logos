// One-tap correction (4 Dec): what speech-to-text heard shows word by word in the chat (the agent's 🎙️ "…" echo of a
// voice note, your own voice message's transcript). A tap on a word opens Fix a word (a form sheet, Save in view): what
// was heard, how it is written, Always or Just here. Always adds the pair to Household words, with Undo; Just here
// changes only the screen. "Fix a word" is also in the message's actions. Phone and desktop. Made-up names.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  const page = await browser.newPage(phone ? { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 } : { viewport: { width: 1440, height: 900 } });
  const tap = (l) => (phone ? l.tap() : l.click());
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const posts = [];
  await page.route('**/api/v2/household-words/fix', (r) => {
    const body = JSON.parse(r.request().postData());
    posts.push(body);
    if (body.word === 'Nope') return r.fulfill({ status: 400, json: { error: 'refused', message: '“Sam” is a household word itself, so it is never changed.' } });
    return r.fulfill({ json: body.undo ? { undone: true } : { created: true, moved_from: '', word: body.word } });
  });
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/chat/gary`); await page.waitForTimeout(2500);
  await page.evaluate(() => {
    window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'Ask Zoey about Sunday lunch', 'org.logos.voice': { seconds: 3 } }, '@gary:test');
    window.__mx.addEvent('!dm:test', { msgtype: 'm.notice', body: '🎙️ "Tell Leena the soup is ready"' }, '@gary-agent:test');
  });
  await page.waitForTimeout(800);
  const echo = page.locator('.mx-turn', { hasText: 'What it heard' }).last();
  ok(await echo.count() === 1 && await echo.evaluate((e) => e.classList.contains('agent')), `${n}: the echo shows as what the agent heard`);
  ok(!(await echo.innerText()).includes('🎙️'), `${n}: without the raw 🎙️ "…" wrapping`);
  ok(await echo.locator('button.mx-w').count() === 6, `${n}: each word of it can be tapped`);
  ok(await page.locator('.mx-turn.me .mx-voice-words button.mx-w', { hasText: 'Zoey' }).count() === 1, `${n}: so can the words of your own voice message`);
  ok(await page.locator('.mx-turn.me .mx-voice-tip').innerText().catch(() => '') === 'Tap a word to fix how it is written', `${n}: a line under a voice message just sent says its words can be tapped (15 Dec)`);
  await echo.screenshot({ path: `${OUT}/chat-fix-echo-${n}.png` });

  // Always.
  await tap(echo.locator('button.mx-w', { hasText: 'Leena' })); await page.waitForTimeout(300);
  const form = page.locator('form.form-sheet[aria-label="Fix a word"]');
  ok(await form.isVisible(), `${n}: a tap on a word opens Fix a word`);
  ok(await form.locator('input[type="text"]').nth(0).inputValue() === 'Leena', `${n}: with the word heard`);
  ok(await form.locator('.fs-save').isDisabled(), `${n}: Save is greyed until the spelling changes`);
  ok(await form.locator('input[value="always"]').isChecked(), `${n}: Always is chosen at first`);
  ok(/Kept in Settings › Household words/.test(await form.innerText()), `${n}: Always says where the fix is kept`);
  await form.locator('input[type="text"]').nth(1).fill('Lina');
  const save = form.locator('.fs-save');
  ok(!(await save.isDisabled()) && await save.isVisible() && await save.evaluate((b) => { const r = b.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; }),
    `${n}: Save is on and in view`);
  await page.screenshot({ path: `${OUT}/chat-fix-sheet-${n}.png` });
  await tap(save); await page.waitForTimeout(600);
  ok(JSON.stringify(posts.at(-1)) === '{"heard":"Leena","word":"Lina"}', `${n}: Always sends what was heard and the spelling`);
  ok(await form.count() === 0, `${n}: the sheet closes`);
  ok(/Tell Lina the soup/.test(await echo.innerText()), `${n}: the words shown change at once`);
  ok(await page.locator('.mx-voice-tip').count() === 0 && await page.evaluate(() => localStorage.getItem('logos.tip.fixword')) === 'done', `${n}: once a word was tapped, that line is gone for good`);
  const status = page.locator('.mx-note');
  ok(/Saved: “Leena” is written “Lina” from the next voice note/.test(await status.innerText()), `${n}: it says what it saved and when it applies`);
  await page.screenshot({ path: `${OUT}/chat-fix-saved-${n}.png` });
  await tap(status.locator('button', { hasText: 'Undo' })); await page.waitForTimeout(600);
  ok(posts.at(-1).undo === true && posts.at(-1).created === true && posts.at(-1).heard === 'Leena', `${n}: Undo takes it back`);
  ok(/Tell Leena the soup/.test(await echo.innerText()) && /Undone/.test(await status.innerText()), `${n}: and the words shown are as heard again`);

  // A refusal shows in the sheet, which stays open.
  await tap(echo.locator('button.mx-w', { hasText: 'soup' })); await page.waitForTimeout(300);
  await form.locator('input[type="text"]').nth(1).fill('Nope');
  await tap(form.locator('.fs-save')); await page.waitForTimeout(500);
  ok(await form.isVisible() && /never changed/.test(await form.locator('.fs-msg').innerText()), `${n}: a refusal is said in the sheet`);

  // Just here: nothing sent.
  const before = posts.length;
  await form.locator('input[type="text"]').nth(1).fill('soupe');
  await tap(form.locator('input[value="here"]'));
  await tap(form.locator('.fs-save')); await page.waitForTimeout(500);
  ok(posts.length === before && /Tell Leena the soupe is ready/.test(await echo.innerText()), `${n}: Just here changes the screen only`);

  // Fix a word from the message's actions.
  await echo.locator('.mx-speaker-label').dispatchEvent('click'); await page.waitForTimeout(400);   // a tap beside the words
  const act = page.locator('.mx-picker .mx-fix');
  ok(await act.count() === 1, `${n}: Fix a word is among the message's actions`);
  await tap(act); await page.waitForTimeout(300);
  ok(await form.isVisible() && await form.locator('input[type="text"]').nth(0).inputValue() === '', `${n}: it opens the sheet to type the word`);
  await tap(form.locator('.fs-cancel')); await page.waitForTimeout(300);
  // An ordinary reply has no such action.
  await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'Done, Lina knows.' }, '@gary-agent:test'));
  await page.waitForTimeout(600);
  await tap(page.locator('.mx-turn', { hasText: 'Done, Lina knows.' }).last().locator('.msg')); await page.waitForTimeout(400);
  ok(await page.locator('.mx-picker .mx-fix').count() === 0 && await page.locator('.mx-turn', { hasText: 'Done, Lina knows.' }).last().locator('button.mx-w').count() === 0,
    `${n}: an ordinary reply is not made of word buttons, nor has Fix a word`);
  const wide = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
  ok(wide, `${n}: no sideways scroll`);
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await page.close();
}
await browser.close();
