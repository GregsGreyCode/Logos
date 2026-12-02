// Pause and carry on in a voice message (Greg, 2 Dec): the time holds while paused, the dot stops blinking, the message
// is one recording, and its length leaves out the time sat paused. Chrome's fake microphone feeds the real recorder.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME,
  args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] });

for (const mob of [true, false]) {
  const tag = mob ? 'phone' : 'desktop';
  const ctx = await browser.newContext({ viewport: mob ? { width: 412, height: 915 } : { width: 1440, height: 900 }, isMobile: mob, hasTouch: mob, permissions: ['microphone'] });
  const page = await ctx.newPage();
  const errs = [], posts = []; let gets = 0;
  page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/agents/greg/voice?job=1', (r) => { posts.push(r.request().postDataBuffer()?.length || 0); return r.fulfill({ status: 202, json: { job: 'job1' } }); });
  await page.route('**/api/v2/agents/greg/voice/job1', (r) => { gets += 1; return r.fulfill({ json: gets < 2 ? { state: 'working' } : { state: 'done', text: 'One message, with a pause in it.' } }); });
  await page.route('**/api/v2/home', async (r) => { const res = await r.fetch(); const d = await res.json(); if (d.agent) Object.assign(d.agent, { matrix: true, voice: true }); await r.fulfill({ json: d }); });
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/chat/greg`); await page.waitForTimeout(2500);

  await page.locator('form.composer .mic-btn').click(); await page.waitForTimeout(2300);
  const pause = page.locator('.rec-bar .rec-pause');
  ok(await pause.isVisible() && (await pause.getAttribute('aria-label')) === 'Pause the recording', `${tag}: a Pause button in the recording strip`);
  await pause.click(); await page.waitForTimeout(200);
  const held = await page.locator('.rec-time').textContent();
  ok(await page.locator('.rec-bar.paused').count() === 1 && (await pause.getAttribute('aria-pressed')) === 'true'
    && (await pause.getAttribute('aria-label')) === 'Carry on recording', `${tag}: paused, it says so and offers Carry on (${held})`);
  ok(await page.locator('.rec-dot').evaluate((e) => getComputedStyle(e).animationName) === 'none', `${tag}: the dot stops blinking`);
  await page.screenshot({ path: `${OUT}/voice-paused-${tag}.png`, clip: mob ? { x: 0, y: 760, width: 412, height: 155 } : undefined });
  await page.waitForTimeout(2500);
  ok(await page.locator('.rec-time').textContent() === held, `${tag}: the time holds while paused (${held})`);
  await pause.click(); await page.waitForTimeout(1600);
  ok(await page.locator('.rec-bar.paused').count() === 0 && await page.locator('.rec-time').textContent() !== held, `${tag}: Carry on: it records again and the time moves on (${await page.locator('.rec-time').textContent()})`);
  await page.locator('.rec-done').click(); await page.waitForTimeout(3800);
  ok(posts.length === 1 && posts[0] > 500, `${tag}: one recording is sent (${posts[0]} bytes)`);
  const spoken = await page.evaluate(() => window.__mx.sent.map(([, c]) => c).filter((c) => c['org.logos.voice']).at(-1));
  const secs = spoken && spoken['org.logos.voice'].seconds;
  ok(spoken && spoken.body === 'One message, with a pause in it.' && secs >= 3 && secs < 5, `${tag}: as one message, its length without the pause (${secs} s, about 4 recorded, 2.5 paused)`);
  ok(errs.length === 0, `${tag}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
