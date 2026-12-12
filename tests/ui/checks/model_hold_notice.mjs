// A model test on its own (11 Dec, "Test now" with "Agents wait"): the model is held for the test until a set time, and
// everyone can see why their agent is not answering, where "the AI computer is off" is said: the chat's line above the
// box, the "is thinking" line of a message that waits, the logo on every screen (Home too), and Settings' list of what
// needs attention. It goes by itself when the hold ends.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const until = Math.floor(Date.now() / 1000) + 2 * 3600;
const d = new Date(until * 1000), hm = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });   // the device's own clock style
const HOLD_WORDS = `Being tested until ${hm} \u00b7 answered after`;

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob, deviceScaleFactor: mob ? 2 : 1 });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const s = { held: true };
  const now = () => (s.held ? until : null);
  await page.route('**/api/v2/activity', (route) => route.fulfill({ json: { working: [], model_up: true, testing_until: now() } }));
  await page.route('**/api/v2/model?*', (route) => route.fulfill({ json: { model_up: true, off_since: null, testing_until: now() } }));
  await page.route('**/api/v2/home', async (route) => { const j = await (await route.fetch()).json(); await route.fulfill({ json: { ...j, testing_until: now() } }); });
  await page.route('**/api/v2/models/progress', (route) => route.fulfill({ json: { live: [], waiting: [{ who: 'person', seconds: 30 }], model_server_off: false, hold_until: now() } }));
  const box = page.locator('form.composer'), ph = () => page.locator('.composer textarea').getAttribute('placeholder');

  // Home: the logo says it (as it says the AI computer is off), not greyed: the computer is on.
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(1500);
  const logo = await page.evaluate(() => { const el = document.querySelector('.logo'); return { ai: el && el.dataset.ai, off: document.documentElement.classList.contains('ai-off') }; });
  ok(logo.ai === `Model being tested until ${hm} · replies after` && logo.off === false, `${n}: Home: the logo says the model is being tested, and until when (${logo.ai})`);

  // The chat: the line above the box.
  await page.goto(`${BASE}/#/chat/gary`);
  await page.locator("form.composer[data-ai='testing']").waitFor({ state: 'attached', timeout: 10000 }).catch(() => {});
  await page.locator('.log .msg').first().waitFor({ timeout: 10000 }).catch(() => {}); await page.waitForTimeout(500);
  ok(await box.getAttribute('data-ai') === 'testing' && await ph() === HOLD_WORDS, `${n}: the box says why no answer comes, and until when (${await ph()})`);
  ok(await page.evaluate(() => !document.querySelector('.log .model-line, .model-line.down:not(.mx-identity-line):not(.mx-setup-line)')), `${n}: no line above the box`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll`);
  await page.screenshot({ path: `${OUT}/model-hold-chat-${n}.png` });

  // Settings: in what needs attention, where "the AI computer is off" would stand.
  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1500);
  const body = await page.locator('main, #view, body').first().innerText();
  ok(body.includes(`The model is being tested until ${hm}: the agents reply after`), `${n}: Settings lists it under what needs attention`);
  await page.screenshot({ path: `${OUT}/model-hold-settings-${n}.png` });

  // The hold ends: the next look says so and the line goes by itself.
  await page.goto(`${BASE}/#/chat/gary`);
  await page.locator("form.composer[data-ai='testing']").waitFor({ state: 'attached', timeout: 10000 }).catch(() => {});
  s.held = false;
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await page.waitForTimeout(900);
  ok(!(await box.getAttribute('data-ai')) && /^Message/.test(await ph()), `${n}: the hold over: the box is itself again`);
  const after = await page.evaluate(() => document.querySelector('.logo').dataset.ai);
  ok(after === 'AI computer on', `${n}: and the logo says the AI computer is on (${after})`);
  // ...and the AI computer really off still says its own words
  await page.unroute('**/api/v2/activity'); await page.unroute('**/api/v2/model?*');
  await page.route('**/api/v2/activity', (route) => route.fulfill({ json: { working: [], model_up: false, testing_until: until } }));
  await page.route('**/api/v2/model?*', (route) => route.fulfill({ json: { model_up: false, off_since: null, testing_until: until } }));
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await page.waitForTimeout(900);
  ok(await box.getAttribute('data-ai') === 'off' && /AI computer off/.test(await ph()), `${n}: off is said as off, whatever else (${await ph()})`);
  ok(errs.length === 0, `${n}: no page errors${errs.length ? ': ' + errs.join('; ') : ''}`);
  await ctx.close();
}
await browser.close();
