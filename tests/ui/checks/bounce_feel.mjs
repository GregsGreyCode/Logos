// A bounce the person made (a circle thrown, or knocked by a throw, still flying well above its drift speed) has a soft sound and a
// short buzz that grow with the impact (bounce-feel.js); the idle drift bounces make neither. Settings › Appearance › Agents screen has a
// switch for each (Bounce sound, Bounce vibration; saved as bounce_sound / bounce_buzz); with Still motion nothing is made. AudioContext
// and navigator.vibrate are stubbed to count what the page asks for. Page time is the controlled clock's.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { clockOn, freeze, tick, calmCss } from '../clock.mjs';
import { withPrefs } from '../prefs.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

async function open(prefs = {}, motion = null) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.addInitScript(() => {
    window.__tock = 0; window.__buzz = []; window.__ctx = 0;
    navigator.vibrate = (ms) => { window.__buzz.push(ms); return true; };
    const node = () => ({ connect() {}, frequency: { setValueAtTime() {}, exponentialRampToValueAtTime() {} }, gain: { setValueAtTime() {}, linearRampToValueAtTime() {}, exponentialRampToValueAtTime() {} }, start() { window.__tock += 1; }, stop() {} });
    window.AudioContext = class { constructor() { window.__ctx += 1; this.state = 'running'; this.currentTime = 0; this.destination = {}; } resume() { return Promise.resolve(); } createOscillator() { return node(); } createGain() { return node(); } };
  });
  await withPrefs(page, prefs);
  await page.route('**/api/v2/agents', async (r) => { const res = await r.fetch(); const d = await res.json();
    for (const a of d.agents || []) { a.voice = true; a.running = true; a.model_up = true; a.model_loaded = true; } await r.fulfill({ json: d }); });
  await clockOn(page);
  await page.goto(`${BASE}/#/chat`); await new Promise((r) => setTimeout(r, 2800));
  await page.locator('.void-field > .agent-mark').first().waitFor({ timeout: 30000 });
  await freeze(page);
  if (motion) await page.evaluate((m) => { document.documentElement.dataset.motion = m; }, motion);
  return { ctx, page, errs };
}
const counts = (page) => page.evaluate(() => ({ tock: window.__tock, buzz: window.__buzz.slice(), ctx: window.__ctx }));
const centre = async (page, i) => { await calmCss(page); return page.evaluate((i) => { const e = document.querySelectorAll('.void-field > .agent-mark')[i].querySelector('.mark-top').getBoundingClientRect(); return { x: e.left + e.width / 2, y: e.top + e.height / 2 }; }, i); };
const stage = (page) => page.evaluate(() => { const r = document.querySelector('.void-field').getBoundingClientRect(); return { x: r.left, y: r.top, W: r.width, H: r.height, r: document.querySelector('.void-field .mark-top').offsetWidth / 2 }; });
const seed = async (page, put) => {
  await page.evaluate((put) => { const f = document.querySelector('.void-field'); f.dataset.seed = JSON.stringify(put); window.dispatchEvent(new Event('resize')); }, put);
  await page.waitForTimeout(150);
};
// Others parked along the floor; circle 0 either drifting into the left wall (idle) or thrown at it with a mouse swipe.
async function scenario(page, kind) {
  const names = await page.$$eval('.void-field > .agent-mark', (els) => els.map((e) => e.dataset.agent)), g = await stage(page);
  const park = Object.fromEntries(names.slice(1).map((m, q, a) => [m, [g.r + 8 + (q / Math.max(a.length - 1, 1)) * (g.W - 2 * g.r - 16), g.H - g.r - 8, 0.02, 0.02]]));
  const y = g.r + 8 + 60;
  if (kind === 'idle') {
    await seed(page, { [names[0]]: [g.r + 8 + 12, y, -10, 0], ...park });              // 12 px from the left wall at 10 px/s: it bounces within 1.5 s
    const b0 = await counts(page), x0 = (await centre(page, 0)).x; await page.waitForTimeout(3400);
    const x1 = (await centre(page, 0)).x;
    return { ...(await counts(page)), b0, turned: x1 > x0 + 8 };                       // it met the wall and went the other way (the ring and squash are agents_bounce's)
  }
  await seed(page, { [names[0]]: [g.r + 8 + 220, y, 9, 7], ...park });
  const c = await centre(page, 0);
  await page.mouse.move(c.x, c.y); await page.mouse.down();
  for (let i = 1; i <= 3; i += 1) { await page.mouse.move(c.x - 150 * i / 3, c.y); await page.waitForTimeout(22); }
  await page.mouse.up();
  await page.waitForTimeout(700);                                                      // the throw reaches the left wall and bounces
  return { ...(await counts(page)), b0: { tock: 0, buzz: [] } };
}

{ const { ctx, page, errs } = await open();
  const idle = await scenario(page, 'idle');
  ok(idle.tock === 0 && idle.buzz.length === 0, `idle drift bounce: no sound (${idle.tock}) and no buzz (${idle.buzz.length})`);
  ok(idle.turned, 'the idle circle did bounce off the wall (so the silence is the rule, not a missed bounce)');
  ok(idle.ctx === 0, 'idle drift bounce: the audio context is not even made');
  const hard = await scenario(page, 'throw');
  ok(hard.tock >= 1 && hard.buzz.length >= 1, `a thrown circle's bounce: sound ${hard.tock}, buzz ${hard.buzz.length}`);
  ok(hard.tock === hard.buzz.length && hard.ctx === 1, `one sound and one buzz per bounce, one shared audio context (${hard.tock}, ${hard.buzz.length}, ${hard.ctx})`);
  ok(hard.buzz.every((ms) => ms >= 15 && ms <= 40), `buzz lengths within 15 to 40 ms (${hard.buzz.join(', ')})`);
  ok(hard.buzz.length <= 6, `no more than the rate limit allows in 0.7 s (${hard.buzz.length})`);
  ok(errs.length === 0, 'no page errors'); await ctx.close(); }

{ const { ctx, page } = await open({ bounce_sound: 'off' });
  const r = await scenario(page, 'throw');
  ok(r.tock === 0 && r.buzz.length >= 1, `Bounce sound off: buzz only (sound ${r.tock}, buzz ${r.buzz.length})`); await ctx.close(); }
{ const { ctx, page } = await open({ bounce_buzz: 'off' });
  const r = await scenario(page, 'throw');
  ok(r.tock >= 1 && r.buzz.length === 0, `Bounce vibration off: sound only (sound ${r.tock}, buzz ${r.buzz.length})`); await ctx.close(); }
{ const { ctx, page } = await open({ bounce_sound: 'off', bounce_buzz: 'off' });
  const r = await scenario(page, 'throw');
  ok(r.tock === 0 && r.buzz.length === 0, `both off: nothing (${r.tock}, ${r.buzz.length})`); await ctx.close(); }
{ const { ctx, page } = await open({}, 'still');
  const r = await scenario(page, 'throw');
  ok(r.tock === 0 && r.buzz.length === 0, `motion Still: nothing (${r.tock}, ${r.buzz.length})`); await ctx.close(); }

// Settings › Appearance › Agents screen: the two rows, saved when switched.
{ const { ctx, page } = await open();
  const sent = [];
  await page.route('**/api/v2/me/prefs', (r) => { if (r.request().method() !== 'PUT') return r.continue(); sent.push(r.request().postDataJSON()); return r.fulfill({ json: { ok: true } }); });
  await page.goto(`${BASE}/#/settings/appearance`); await page.locator('#set-bounce-sound').waitFor({ timeout: 30000 });
  const group = page.locator('.agents-screen-group');
  const titles = await group.locator('.st-title').allTextContents().catch(() => []);
  ok(await page.locator('#set-bounce-sound').count() === 1 && await page.locator('#set-bounce-buzz').count() === 1, 'Settings › Appearance has Bounce sound and Bounce vibration');
  ok(titles.join('|').includes('Agent movement') && titles.join('|').indexOf('Bounce sound') > titles.join('|').indexOf('Agent movement'), `they follow Agent movement in Agents screen (${titles.join(' | ')})`);
  ok(await page.locator('#set-bounce-sound').isChecked() && await page.locator('#set-bounce-buzz').isChecked(), 'both are on by default');
  await page.locator('label.switch:has(#set-bounce-sound)').click(); await page.waitForTimeout(300);
  await page.locator('label.switch:has(#set-bounce-buzz)').click(); await page.waitForTimeout(300);
  ok(sent.some((b) => b.bounce_sound === 'off') && sent.some((b) => b.bounce_buzz === 'off'), `switching saves both (${JSON.stringify(sent)})`);
  await page.locator('label.switch:has(#set-bounce-sound)').click(); await page.waitForTimeout(300);
  ok(sent.some((b) => b.bounce_sound === 'on'), 'switching back saves on');
  await ctx.close(); }
{ const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } }); const page = await ctx.newPage();
  await page.addInitScript(() => { Object.defineProperty(Navigator.prototype, 'vibrate', { value: undefined, configurable: true }); try { delete navigator.vibrate; } catch (e) { /* kept */ } });
  await page.goto(`${BASE}/#/settings/appearance`); await page.locator('#set-bounce-sound').waitFor({ timeout: 30000 });
  ok(await page.locator('#set-bounce-buzz').count() === 0, 'with no vibrate in the browser the vibration row is not drawn');
  await ctx.close(); }
await browser.close();
