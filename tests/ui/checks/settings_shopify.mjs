// Settings › Shopify (gateway/shopify_settings.py): a row in the list; a form with API key, Client secret (a password
// field) and an optional Profile address; Test makes one check and saves nothing; Save keeps it and the secret is never
// shown again ("Saved" and Remove instead); Remove asks first. At a phone and a desktop size.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const SECRET = 'shpss_made_up_secret_value';

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const state = () => page.evaluate(() => fetch('/__shopify').then((r) => r.json()));
  await page.goto(`${BASE}/__shopify?reset=1`);
  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1800);
  const link = page.locator('.set-row[href="#/settings/shopify"]');
  ok(await link.count() === 1 && /Not connected/.test(await link.innerText()), `${n}: Settings lists Shopify, not connected`);

  await page.goto(`${BASE}/#/settings/shopify`); await page.waitForTimeout(1500);
  const status = page.locator('.shopify-state');
  ok(/Not connected · works without a key/.test(await status.innerText()), `${n}: the status says it works without a key`);
  ok(await page.locator('#shopify-secret').getAttribute('type') === 'password', `${n}: the client secret is a password field`);
  ok(await page.locator('label[for="shopify-key"]').innerText() === 'API key' && await page.locator('label[for="shopify-secret"]').innerText() === 'Client secret', `${n}: the two fields are named as Shopify names them`);
  ok(/Profile address/.test(await page.locator('label[for="shopify-profile"]').innerText()) && await page.locator('#shopify-profile').getAttribute('placeholder') === 'Built-in', `${n}: the profile address is optional and says built-in`);
  await status.locator('.st-info').click();
  ok(/Agents › New identity: copy its API key and client secret/.test(await page.locator('.shopify-status, .st-panel').evaluateAll((els) => els.map((e) => e.textContent).join(' '))), `${n}: the one-line ⓘ says where to get the key`);
  await page.screenshot({ path: `${OUT}/settings_shopify_empty_${n}.png` });

  await page.fill('#shopify-key', 'key-made-up'); await page.fill('#shopify-secret', SECRET);
  await page.click('#shopify-test'); await page.waitForTimeout(500);
  ok(/Connected/.test(await page.locator('.shopify-msg').innerText()), `${n}: Test says Connected`);
  let s = await state();
  ok(s.posts.length === 1 && s.posts[0].test && s.saved === false, `${n}: Test saves nothing`);

  await page.click('#shopify-save'); await page.waitForTimeout(700);
  s = await state();
  ok(s.saved && s.api_key === 'key-made-up' && s.posts.some((p) => !p.test && p.client_secret === '<secret>'), `${n}: Save sent the key and the secret`);
  ok(await page.locator('#shopify-secret').count() === 0 && /Saved/.test(await page.locator('.shopify-remove').innerText()), `${n}: the secret field is gone: it says Saved`);
  ok(!(await page.content()).includes(SECRET) && !(await page.locator('input').evaluateAll((els) => els.map((e) => e.value).join('|'))).includes(SECRET), `${n}: the secret is nowhere on the page`);
  ok(/Connected/.test(await page.locator('.shopify-state').innerText()) && await page.locator('.shopify-remove button', { hasText: 'Remove' }).count() === 1, `${n}: it says Connected and offers Remove`);
  await page.screenshot({ path: `${OUT}/settings_shopify_saved_${n}.png` });

  await page.locator('.shopify-remove button', { hasText: 'Remove' }).click(); await page.waitForTimeout(300);
  ok(/Remove the Shopify key/.test(await page.locator('.ask-layer').innerText()), `${n}: Remove asks first`);
  await page.locator('.ask-layer button', { hasText: 'Remove' }).click(); await page.waitForTimeout(700);
  s = await state();
  ok(!s.saved && await page.locator('#shopify-secret').count() === 1 && /Not connected/.test(await page.locator('.shopify-state').innerText()), `${n}: Remove clears it and the secret field is back`);
  ok(errs.length === 0, `${n}: no page errors${errs.length ? ` (${errs.join('; ')})` : ''}`);
  await ctx.close();
}
await browser.close();
