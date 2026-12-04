// The chat's "AI computer off" line goes by itself when the computer is back (1 Dec: on his phone it stayed
// until he closed the app). Off when the chat opens; the fake server flips to on; the line goes on its next look,
// on coming back to the screen (a phone that slept), and when an answer from the agent arrives.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;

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
  await page.goto(`${BASE}/#/chat/greg`);
  if (clock) { for (let i = 0; i < 30 && !(await page.locator(".model-line.down:not(.mx-identity-line)").first().isVisible().catch(() => false)); i++) { await page.clock.runFor(500); await page.waitForTimeout(150); } }
  else { await page.locator('.model-line.down:not(.mx-identity-line)').first().waitFor({ state: 'visible', timeout: 10000 }).catch(() => {}); await page.locator('.log .msg').first().waitFor({ timeout: 10000 }).catch(() => {}); await page.waitForTimeout(500); }
  return { page, s, errs };
}
const line = (page) => page.locator('.model-line.down:not(.mx-identity-line)').first();

// 1. By itself, while on screen: the next look (15 s) finds it on.
{
  const { page, s, errs } = await open({ clock: true });
  ok(await line(page).isVisible(), 'off: the line shows above the box');
  s.up = true;
  await page.clock.runFor(20000); await page.waitForTimeout(800); await page.clock.runFor(1000); await page.waitForTimeout(300);
  ok(await line(page).isHidden(), `back on: the line goes within about 15 s (${s.asked} looks)`);
  s.up = false; s.asked = 0;
  await page.clock.runFor(12000); await page.waitForTimeout(800); await page.clock.runFor(1000); await page.waitForTimeout(300);                  // the logo's own check (every 10 s) says off again: the line asks and shows
  ok(await line(page).isVisible(), 'off again: it comes back by itself');
  ok(errs.length === 0, `no page errors ${errs.join('|')}`);
  await page.close();
}
// 2. A phone that slept: no timer ran, coming back to the screen asks at once.
{
  const { page, s, errs } = await open();
  ok(await line(page).isVisible(), 'off: shown');
  s.up = true;
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await page.waitForTimeout(500);
  ok(await line(page).isHidden(), 'back on the screen: the line goes at once');
  ok(errs.length === 0, `no page errors ${errs.join('|')}`);
  await page.close();
}
// 3. An answer from the agent proves it is on, before any look.
{
  const { page, errs } = await open();
  ok(await line(page).isVisible(), 'off: shown');
  await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'Here is your answer.' }));
  await page.waitForTimeout(400);
  ok(await line(page).isHidden(), 'an answer from the agent: the line goes');
  await page.screenshot({ path: `${process.argv[2]}/ai-line-clears.png` });
  ok(errs.length === 0, `no page errors ${errs.join('|')}`);
  await page.close();
}
await browser.close();
