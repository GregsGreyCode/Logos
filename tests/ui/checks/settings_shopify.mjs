// Settings › Shopify (gateway/shopify_settings.py): a row in the list; the page is how it stands and the key, typed in a
// sheet (API key, Client secret as a password field, an optional Profile address); Test makes one check and saves
// nothing; Save keeps it and the secret is never shown again ("Saved", Change and Remove); Remove asks first.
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
  ok(await page.locator('.settings-body input').count() === 0 && /None/.test(await page.locator('.shopify-key-row').innerText()), `${n}: no field on the page: the key is a row, None`);
  await status.locator('.st-info').click();
  ok(/work without a key, through Shopify’s free service/.test(await page.locator('.shopify-status, .st-panel').evaluateAll((els) => els.map((e) => e.textContent).join(' '))), `${n}: the ⓘ says what a key is for`);
  await page.locator('.shopify-edit').click(); await page.waitForSelector('.shopify-sheet #shopify-key');
  ok(await page.locator('#shopify-secret').getAttribute('type') === 'password', `${n}: the client secret is a password field`);
  ok(await page.locator('label[for="shopify-key"]').innerText() === 'API key' && await page.locator('label[for="shopify-secret"]').innerText() === 'Client secret', `${n}: the two fields are named as Shopify names them`);
  ok(/Profile address/.test(await page.locator('label[for="shopify-profile"]').innerText()) && await page.locator('#shopify-profile').getAttribute('placeholder') === 'Built-in', `${n}: the profile address is optional and says built-in`);
  ok(/Agents › New identity: copy its API key and client secret/.test(await page.locator('.shopify-sheet .shopify-where').innerText()) && /Blank uses the profile published with Logos/.test(await page.locator('.shopify-profile-help').innerText()), `${n}: the sheet says where to get the key, and what a blank profile means`);
  await page.screenshot({ path: `${OUT}/settings_shopify_empty_${n}.png` });

  await page.fill('#shopify-key', 'key-made-up'); await page.fill('#shopify-secret', SECRET);
  await page.click('#shopify-test'); await page.waitForTimeout(500);
  ok(/Connected/.test(await page.locator('.shopify-test-msg').innerText()), `${n}: Test says Connected`);
  let s = await state();
  ok(s.posts.length === 1 && s.posts[0].test && s.saved === false, `${n}: Test saves nothing`);

  await page.click('.shopify-sheet .fs-save'); await page.waitForTimeout(700);
  s = await state();
  ok(s.saved && s.api_key === 'key-made-up' && s.posts.some((p) => !p.test && p.client_secret === '<secret>'), `${n}: Save sent the key and the secret`);
  ok(await page.locator('.shopify-sheet').count() === 0 && /Saved/.test(await page.locator('.shopify-key-row').innerText()) && /Change/.test(await page.locator('.shopify-edit').innerText()), `${n}: the sheet closes: the key says Saved, with Change`);
  ok(!(await page.content()).includes(SECRET) && !(await page.locator('input').evaluateAll((els) => els.map((e) => e.value).join('|'))).includes(SECRET), `${n}: the secret is nowhere on the page`);
  ok(/Connected/.test(await page.locator('.shopify-state').innerText()) && await page.locator('.shopify-remove button', { hasText: 'Remove' }).count() === 1, `${n}: it says Connected and offers Remove`);
  await page.screenshot({ path: `${OUT}/settings_shopify_saved_${n}.png` });

  await page.locator('.shopify-remove button', { hasText: 'Remove' }).click(); await page.waitForTimeout(300);
  ok(/Remove the Shopify key/.test(await page.locator('.ask-layer').innerText()), `${n}: Remove asks first`);
  await page.locator('.ask-layer button', { hasText: 'Remove' }).click(); await page.waitForTimeout(700);
  s = await state();
  ok(!s.saved && await page.locator('.shopify-remove').count() === 0 && /None/.test(await page.locator('.shopify-key-row').innerText()) && /Not connected/.test(await page.locator('.shopify-state').innerText()), `${n}: Remove clears it: None, with Add`);
  ok(errs.length === 0, `${n}: no page errors${errs.length ? ` (${errs.join('; ')})` : ''}`);
  await ctx.close();
}
await browser.close();
