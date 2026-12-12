// The chat's "AI computer off" line goes by itself when the computer is back (1 Dec: on his phone it stayed
// until he closed the app). Off when the chat opens; the fake server flips to on; the line goes on its next look,
// on coming back to the screen (a phone that slept), and when an answer from the agent arrives.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;

// The off notice is the box itself (12 Dec): the form's data-ai and its placeholder, no line above it.
const isOff = (page) => page.evaluate(() => document.querySelector('form.composer')?.dataset.ai === 'off');
const noLine = (page) => page.evaluate(() => !document.querySelector('.log .model-line, .model-line.down:not(.mx-identity-line):not(.mx-setup-line)'));
async function open({ clock = false } = {}) {
  const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const s = { up: false, asked: 0 };
  await page.route('**/api/v2/agents', async (route) => { const d = await (await route.fetch()).json();
    for (const a of [...(d.agents || []), ...(d.others || [])]) a.model_up = s.up;
    await route.fulfill({ json: d }); });
  await page.route('**/api/v2/model?*', (route) => { s.asked += 1; route.fulfill({ json: { model_up: s.up, off_since: null } }); });
  await page.route('**/api/v2/activity', (route) => route.fulfill({ json: { working: [], model_up: s.up } }));
  if (clock) await page.clock.install();
  await page.goto(`${BASE}/#/chat/gary`);
  if (clock) { for (let i = 0; i < 30 && !(await isOff(page)); i++) { await page.clock.runFor(500); await page.waitForTimeout(150); } }
  else { await page.locator("form.composer[data-ai='off']").waitFor({ state: 'attached', timeout: 10000 }).catch(() => {}); await page.locator('.log .msg').first().waitFor({ timeout: 10000 }).catch(() => {}); await page.waitForTimeout(500); }
  return { page, s, errs };
}

// 1. By itself, while on screen: the next look (15 s) finds it on.
{
  const { page, s, errs } = await open({ clock: true });
  ok(await isOff(page) && /AI computer off/.test(await page.locator('.composer textarea').getAttribute('placeholder')), 'off: the box says so in its placeholder');
  ok(await noLine(page), 'off: no line above the box');
  s.up = true;
  await page.clock.runFor(20000); await page.waitForTimeout(800); await page.clock.runFor(1000); await page.waitForTimeout(300);
  ok(!(await isOff(page)) && /^Message/.test(await page.locator('.composer textarea').getAttribute('placeholder')), `back on: the box is itself again within about 15 s (${s.asked} looks)`);
  s.up = false; s.asked = 0;
  await page.clock.runFor(12000); await page.waitForTimeout(800); await page.clock.runFor(1000); await page.waitForTimeout(300);                  // the logo's own check (every 10 s) says off again: the line asks and shows
  ok(await isOff(page), 'off again: it comes back by itself');
  ok(errs.length === 0, `no page errors ${errs.join('|')}`);
  await page.close();
}
// 2. A phone that slept: no timer ran, coming back to the screen asks at once.
{
  const { page, s, errs } = await open();
  ok(await isOff(page), 'off: shown');
  s.up = true;
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await page.waitForTimeout(500);
  ok(!(await isOff(page)), 'back on the screen: the notice goes at once');
  ok(errs.length === 0, `no page errors ${errs.join('|')}`);
  await page.close();
}
// 3. An answer from the agent proves it is on, before any look.
{
  const { page, errs } = await open();
  ok(await isOff(page), 'off: shown');
  await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'Here is your answer.' }));
  await page.waitForTimeout(400);
  ok(!(await isOff(page)), 'an answer from the agent: the notice goes');
  await page.screenshot({ path: `${process.argv[2]}/ai-line-clears.png` });
  ok(errs.length === 0, `no page errors ${errs.join('|')}`);
  await page.close();
}
await browser.close();
