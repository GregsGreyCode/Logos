// A voice note in the Brain's request box (5 Dec): the chat's microphone beside the box; a recording is turned into
// words (the same voice job as the chat), the words show under the box ("You said: …") and go to the agent as the
// request. A typed draft in the box is left alone. Words picked up after a reload go back to the box they were spoken
// into: the chat does not send a Brain note, and the Brain does not take a chat's. Chrome's fake microphone feeds the
// real recorder; the voice job and the agent's reply are faked.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2] || 'out';
const PAGE = '#/brain/gary/projects/House/Kitchen%20refit/Quotes.md';
const SAID = 'The table is booked for half past seven.';
const browser = await chromium.launch({ executablePath: process.env.CHROME,
  args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] });
const errs = [];

async function open(hash, mob) {
  const ctx = await browser.newContext({ viewport: mob ? { width: 390, height: 844 } : { width: 1440, height: 900 }, isMobile: mob, hasTouch: mob,
    deviceScaleFactor: mob ? 2 : 1, permissions: ['microphone'] });
  const page = await ctx.newPage();
  const state = { posts: 0, gets: 0, asked: [] };
  page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/agents/gary/voice?job=1', (r) => { state.posts += 1; return r.fulfill({ status: 202, json: { job: 'bjob1' } }); });
  await page.route('**/api/v2/agents/gary/voice/bjob1', (r) => { state.gets += 1; return r.fulfill({ json: state.gets < 2 ? { state: 'working' } : { state: 'done', text: SAID } }); });
  await page.route('**/chat', (r) => {
    if (r.request().method() !== 'POST') return r.continue();
    state.asked.push(r.request().postDataJSON().message);
    return r.fulfill({ status: 200, headers: { 'Content-Type': 'text/event-stream' },
      body: `data: ${JSON.stringify({ type: 'message', content: 'Added to **Quotes**: the table is booked for 7:30.' })}\n\n` });
  });
  await page.goto(`${BASE}/${hash}`); await page.waitForTimeout(2500);
  return { page, ctx, state };
}

for (const mob of [true, false]) {
  const tag = mob ? 'phone' : 'desktop';
  const { page, ctx, state } = await open(PAGE, mob);
  const box = page.locator('.doc form.ask');
  const mic = box.locator('.mic-btn');
  ok(await mic.isVisible(), `${tag}: a microphone in the request box`);
  const [ta, m, go] = await Promise.all([box.locator('textarea'), mic, box.locator('.ask-go')].map((l) => l.boundingBox()));
  ok(m.x >= ta.x + ta.width && m.x + m.width <= go.x && Math.abs((m.y + m.height / 2) - (go.y + go.height / 2)) <= 3,
    `${tag}: it sits between the box and Add to brain, in line`);
  ok(go.x + go.width <= (mob ? 390 : 1440) - 8, `${tag}: nothing pushed off the edge`);
  await page.screenshot({ path: `${OUT}/brain-voice-${tag}.png` });
  await box.locator('textarea').fill('a typed draft');
  await mic.click(); await page.waitForTimeout(1800);
  ok(await box.locator('.rec-bar').isVisible() && await box.evaluate((f) => f.classList.contains('recording')) && !(await box.locator('textarea').isVisible()),
    `${tag}: a tap records: the strip takes the box's place`);
  await page.screenshot({ path: `${OUT}/brain-voice-recording-${tag}.png` });
  await box.locator('.rec-done').click(); await page.waitForTimeout(400);
  ok(/Turning it into words/.test(await box.locator('.result').innerText()), `${tag}: "Turning it into words…" while it is worked out`);
  await page.waitForTimeout(3500);
  ok(state.posts === 1, `${tag}: the recording went to be turned into words (${state.posts})`);
  const heard = box.locator('.ask-heard');
  ok(await heard.isVisible() && (await heard.innerText()).includes(SAID) && (await heard.innerText()).startsWith('You said'), `${tag}: what was heard shows under the box`);
  ok(state.asked.length === 1 && state.asked[0].endsWith(SAID) && state.asked[0].includes('Quotes.md'), `${tag}: the words went to the agent as the request, about this page`);
  ok(/Added to Quotes/.test(await box.locator('.result').innerText()), `${tag}: the agent's answer shows`);
  ok(await box.locator('textarea').inputValue() === 'a typed draft', `${tag}: the typed draft is left as it was`);
  await page.screenshot({ path: `${OUT}/brain-voice-heard-${tag}.png` });
  // typing a request afterwards: the old "You said" goes
  await box.locator('textarea').fill('Another thing'); await box.locator('.ask-go').click(); await page.waitForTimeout(800);
  ok(await heard.isHidden() && state.asked.length === 2 && state.asked[1].endsWith('Another thing'), `${tag}: a typed request still works, and hides the old "You said"`);
  await ctx.close();
}

// Words picked up after a reload go back to their own box: a Brain note is not sent in the chat.
{
  const { page, ctx, state } = await open('#/brain/gary', false);
  await page.evaluate(() => localStorage.setItem('logos.voice.pending', JSON.stringify([{ agent: 'gary', job: 'bjob1', at: Date.now(), kind: 'brain', seconds: 3, wave: [] }])));
  await page.goto(`${BASE}/#/chat/gary`); await page.waitForTimeout(2500);
  const kept = await page.evaluate(() => JSON.parse(localStorage.getItem('logos.voice.pending') || '[]').length);
  ok(state.gets === 0 && kept === 1, `the chat leaves a Brain note alone (${state.gets} asks, ${kept} kept)`);
  await page.goto(`${BASE}/${PAGE}`); await page.waitForTimeout(5000);
  ok(state.asked.length === 1 && state.asked[0].endsWith(SAID) && (await page.locator('.doc .ask-heard').innerText()).includes(SAID),
    'the Brain picks its note up after a reload and files it');
  await ctx.close();
}
ok(errs.length === 0, `no page errors ${errs.slice(0, 2).join('; ')}`);
await browser.close();
