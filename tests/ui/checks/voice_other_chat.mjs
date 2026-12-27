// A voice message in one conversation, then another conversation opened before its words are ready (27 Dec: the recording was
// never sent). It is sent, where it was spoken, once; after a reload too.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME, args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] });
const base = `http://127.0.0.1:${process.env.PORT || 8779}/`;
async function open() {
  const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, permissions: ['microphone'] });
  const page = await ctx.newPage();
  const st = { n: 0, ready: false, fail: false, errs: [] };
  page.on('pageerror', (e) => st.errs.push(e.message));
  await page.route('**/api/v2/agents/gary/voice?job=1', (r) => { st.n += 1; return r.fulfill({ status: 202, json: { job: `job${st.n}` } }); });
  await page.route(/\/api\/v2\/agents\/gary\/voice\/job\d+$/, (r) => { const j = r.request().url().split('/').pop();
    return r.fulfill({ json: st.fail ? { state: 'failed', message: 'The voice service did not answer.' } : st.ready ? { state: 'done', text: `words of ${j}` } : { state: 'working' } }); });
  await page.goto(`${base}#/chat/gary/thread/new`); await page.waitForTimeout(2500);
  return { ctx, page, st };
}
const speak = async (page) => { await page.locator('.mic-btn').click(); await page.waitForTimeout(1500); await page.locator('.rec-done').click(); await page.waitForTimeout(700); };
const go = async (page, hash) => { await page.evaluate((x) => { location.hash = x; }, hash); await page.waitForTimeout(1500); };
const spoken = (page) => page.evaluate(() => window.__mx.sent.map((s) => s.at(-1)).filter((x) => x && x['org.logos.voice']).map((x) => ({ body: x.body, thread: (x['m.relates_to'] || {}).event_id || null })));
const all = (page) => page.evaluate(() => JSON.stringify(window.__mx.sent));

await Promise.all([(async () => {
  const { ctx, page, st } = await open();
  await go(page, '#/chat/gary');
  await speak(page);                                            // in the main conversation
  await go(page, '#/chat/gary/thread/new');                     // and away before the words are ready
  st.ready = true; await page.waitForTimeout(3500);
  const s = await spoken(page);
  ok(s.length === 1 && s[0].body === 'words of job1', `left before its words were ready: still sent, once (${await all(page)})`);
  ok(/thread\/new$/.test(page.url()), 'and you stay in the conversation you went to');
  await go(page, '#/chat/gary'); await page.waitForTimeout(1500);
  ok((await spoken(page)).length === 1, 'coming back does not send it again');
  ok(await page.evaluate(() => JSON.parse(localStorage.getItem('logos.voice.pending') || '[]').length) === 0, 'nothing is left waiting');
  // it fails after you left: said, with Try again
  st.ready = false; st.fail = false; await speak(page); await go(page, '#/chat/gary/thread/new'); st.fail = true;
  await page.waitForSelector('[data-notice^="voice-away"]', { timeout: 6000 }).catch(() => {});
  const card = page.locator('[data-notice^="voice-away"]');
  ok(/was not sent/.test(await card.textContent().catch(() => '')), 'words that could not be made after you left: said on the screen you are on');
  st.fail = false; st.ready = true; await card.locator('button', { hasText: 'Try again' }).click(); await page.waitForTimeout(3000);
  ok((await spoken(page)).length === 2, 'Try again sends it');
  ok(st.errs.length === 0, `no page errors ${st.errs.join('|')}`);
  await ctx.close();
})(), (async () => {
  // The page starts over meanwhile, and opens on another conversation: sent to the one it was spoken in.
  const { ctx, page, st } = await open();
  await go(page, '#/chat/gary'); await speak(page);
  await page.evaluate(() => { const k = 'logos.voice.pending', v = JSON.parse(localStorage.getItem(k)); v[0].conv = 't:$root9'; localStorage.setItem(k, JSON.stringify(v)); });
  st.ready = true; await page.reload(); await page.waitForTimeout(4500);
  const to = await page.evaluate(() => window.__mx.sent.map((s, i) => [s[1], window.__mx.sentIn[i]]).filter(([x]) => x['org.logos.voice']).map(([, t]) => t));
  ok(to.length === 1 && to[0] === '$root9', `after a reload, on another conversation: sent to its own (${JSON.stringify(to)})`);
  await ctx.close();
})(), (async () => {
  // Three left one after another in three conversations, all still being worked on; the last is ready first.
  const { ctx, page, st } = await open();
  const ready = new Set();
  await page.route(/\/api\/v2\/agents\/gary\/voice\/job\d+$/, (r) => { const j = r.request().url().split('/').pop();
    return r.fulfill({ json: ready.has(j) ? { state: 'done', text: `words of ${j}` } : { state: 'working' } }); });
  for (const hash of ['#/chat/gary', '#/chat/gary/thread/$one', '#/chat/gary/thread/$two']) { await go(page, hash); await speak(page); }
  ok(st.n === 3, `three recordings are being turned into words at the same time (${st.n})`);
  await go(page, '#/home');
  const to = () => page.evaluate(() => window.__mx.sent.map((s, i) => [s[1], window.__mx.sentIn[i]]).filter(([x]) => x['org.logos.voice']).map(([x, t]) => `${x.body} > ${t}`));
  ready.add('job3'); await page.waitForTimeout(3000);
  ok(JSON.stringify(await to()) === '["words of job3 > $two"]', `each goes as soon as it is ready, not in turn (${await to()})`);
  ready.add('job1'); ready.add('job2'); await page.waitForTimeout(3000);
  ok((await to()).sort().join() === 'words of job1 > null,words of job2 > $one,words of job3 > $two', `all three sent, each where it was spoken (${await to()})`);
  ok(st.errs.length === 0, `no page errors ${st.errs.join('|')}`);
  await ctx.close();
})(), (async () => {
  // Left while still recording: paused, kept for that conversation, and sent from there.
  const { ctx, page, st } = await open();
  st.ready = true;
  await go(page, '#/chat/gary');
  await page.locator('.mic-btn').click(); await page.waitForTimeout(2600);
  await go(page, '#/chat/gary/thread/$one');
  const card = page.locator('[data-notice^="voice-paused"]');
  ok(/Recording paused at 0:0[2-4]/.test(await card.textContent().catch(() => '')) && st.n === 0, `left while recording: paused, not sent, and said (${await card.textContent().catch(() => 'nothing')})`);
  ok(!(await page.locator('.rec-bar').isVisible()) && await page.locator('.mic-btn').isEnabled(), 'the other conversation has its own microphone, free');
  await speak(page); await page.waitForTimeout(1500);
  ok(st.n === 1, 'and can send a recording of its own meanwhile');
  ok(await page.evaluate(async () => (await import('/ui/util.js')).wouldLose()), 'the page does not start over by itself while one waits');
  await card.locator('button', { hasText: 'Go back' }).click(); await page.waitForTimeout(1500);
  const at = await page.locator('.rec-time').textContent();
  ok(/#\/chat\/gary$/.test(page.url()) && await page.locator('.rec-bar.paused').isVisible() && /^0:0[2-4]$/.test(at), `Go back: it is there, still paused, where it was (${at})`);
  ok(await card.count() === 0 || !(await card.isVisible()), 'and the card is gone');
  await page.locator('.rec-pause').click(); await page.waitForTimeout(1500);
  ok(await page.locator('.rec-bar.paused').count() === 0, 'it carries on');
  await page.locator('.rec-done').click(); await page.waitForTimeout(2500);
  const s = await spoken(page), secs = await page.evaluate(() => window.__mx.sent.map((x) => x[1]['org.logos.voice']).filter(Boolean).at(-1).seconds);
  ok(s.length === 2 && await page.evaluate(() => window.__mx.sentIn.at(-1)) === null && secs >= 3.4 && secs < 7, `sent as one message, in its own conversation, without the time away (${secs} s)`);
  // the microphone is taken away while it waits: what was recorded can still be sent
  await page.evaluate(() => { const g = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices); navigator.mediaDevices.getUserMedia = async (o) => (window.__stream = await g(o)); });
  await page.locator('.mic-btn').click(); await page.waitForTimeout(1800); await go(page, '#/chat/gary/thread/$one');
  await page.evaluate(() => window.__stream.getTracks().forEach((t) => t.stop())); await page.waitForTimeout(500);
  await go(page, '#/chat/gary'); await page.locator('.rec-done').click(); await page.waitForTimeout(2500);
  ok(st.n === 3 && (await spoken(page)).length === 3 && !(await page.locator('.rec-bar').isVisible()), 'the microphone taken away meanwhile: what was recorded is still sent');
  // thrown away from the card
  await page.locator('.mic-btn').click(); await page.waitForTimeout(1600); await go(page, '#/home');
  await card.locator('button', { hasText: 'Throw away' }).click(); await go(page, '#/chat/gary');
  ok(st.n === 3 && !(await page.locator('.rec-bar').isVisible()) && await card.count() === 0, 'Throw away: gone, nothing sent');
  ok(st.errs.length === 0, `no page errors ${st.errs.join('|')}`);
  await ctx.close();
})()]);
await browser.close();
