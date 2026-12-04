// Settings › Speaker › Private requests (4 Dec; gateway/speaker_private.py, gateway/ui/speaker-private.js): "Private
// requests go to my chat with Home", on to begin with, saved as your own option; your own chat with Home: invited, with
// Join (through this browser's chat), at a phone and a desktop size.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const puts = [];
  page.on('request', (r) => { if (r.method() === 'PUT' && r.url().includes('/me/prefs')) puts.push(r.postData() || ''); });
  await page.goto(`${BASE}/api/v2/speaker/private?reset=1`);
  await page.goto(`${BASE}/#/settings/speaker`); await page.waitForTimeout(2200);
  const sec = page.locator('section.speaker-private');
  ok(await sec.count() === 1 && await sec.isVisible(), `${n}: Settings › Speaker has "Private requests"`);
  const text = await sec.innerText();
  ok(/Private requests go to my chat with Home/.test(text), `${n}: the switch, named for Home`);
  ok(await page.locator('#speaker-private').isChecked(), `${n}: on to begin with`);
  const chat = sec.locator('.speaker-private-chat');
  ok(await chat.getAttribute('data-state') === 'invited' && /Until you join/.test(await chat.innerText()), `${n}: your own chat with Home: invited, until then the household's chat`);
  const box = await sec.boundingBox();
  ok(box && box.width <= w, `${n}: it fits the screen (${box && Math.round(box.width)})`);
  await sec.scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${OUT}/speaker-private-${n}.png` });

  // Join: through this browser's chat
  await chat.locator('button', { hasText: 'Join' }).click(); await page.waitForTimeout(800);
  const joined = await page.evaluate(() => (window.__mx && window.__mx.joined) || []);
  ok(joined.includes('!own:test'), `${n}: Join joins your own chat with Home (${joined})`);

  // Off: saved as your own option, the chat row goes
  await sec.locator('.speaker-private-row .st-control').click(); await page.waitForTimeout(600);
  ok(puts.some((p) => p.includes('"speaker_private":"off"')), `${n}: switching it off is saved`);
  ok(await sec.locator('.speaker-private-chat').count() === 0, `${n}: off: no chat row`);
  ok(/everything you ask Home goes to the household/.test(await sec.innerText()), `${n}: off: says where everything goes`);
  ok(errs.length === 0, `${n}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
