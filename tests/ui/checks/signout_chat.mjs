// Signing out of Logos and chat on this device (4 Dec: it used to disconnect chat at every sign out, and signing back
// in on your own phone needed the chat password and recovery key). Ask (chat kept unless ticked), keep, or disconnect:
// Settings › Chats & devices › When I sign out of Logos.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

async function run(name, viewport, pref, tick) {
  const ctx = await browser.newContext({ viewport, isMobile: viewport.width < 600, hasTouch: viewport.width < 600 });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  let loggedOut = false, mxOut = false;
  await page.route('**/auth/logout', (r) => { loggedOut = true; r.fulfill({ json: { ok: true } }); });
  await page.route('**/login', (r) => r.fulfill({ contentType: 'text/html', body: '<p id="login">login</p>' }));
  await page.goto(`${base}/#/home`); await page.waitForTimeout(1800);
  const id = await page.evaluate(async (pref) => {
    const me = await (await fetch('/api/v2/me')).json();
    const id = me.matrix_id || (me.me && me.me.matrix_id);
    localStorage.setItem(`logos-mx-session:${id}`, JSON.stringify({ userId: id, accessToken: 'test', deviceId: 'D' }));
    const prefs = await import('/ui/prefs.js').catch(() => import('./prefs.js'));
    if (pref) await prefs.setPref('signout_chat', pref);
    return id;
  }, pref);
  ok(!!id, `${name}: a chat session is saved on this device`);
  await page.evaluate(() => document.querySelector('.logout-btn').click()); await page.waitForTimeout(500);
  const asked = await page.locator('#ask-check').count();
  if (!pref || pref === 'ask') {
    ok(asked === 1, `${name}: signing out asks about chat on this device`);
    ok(!(await page.locator('#ask-check').isChecked()), `${name}: the box starts unticked (chat is kept)`);
    const box = await page.locator('.ask-check').boundingBox();
    ok(box && box.x >= 0 && box.x + box.width <= viewport.width + 1, `${name}: the tick box fits`);
    await page.screenshot({ path: `${process.argv[2]}/${viewport.width < 600 ? '' : 'desk/'}signout-chat-${name.replace(/ /g, '-')}.png` });
    if (tick) await page.locator('#ask-check').check();
    await page.locator('dialog[open] button[type=submit], .ask-layer button[type=submit]').first().click();
  } else ok(asked === 0, `${name}: no question with the choice "${pref}"`);
  await page.waitForTimeout(900);
  const said = await page.evaluate(() => ({ forgot: sessionStorage.getItem('mx-forgot'), rested: sessionStorage.getItem('mx-rested') })).catch(() => ({}));
  const kept = said.rested === '1' && said.forgot !== '1'; mxOut = said.forgot === '1';
  const drop = pref === 'drop' || tick;
  ok(loggedOut, `${name}: signed out of Logos`);
  ok(kept === !drop && mxOut === !!drop, `${name}: chat ${drop ? 'disconnected and its session forgotten' : 'still connected here'} (kept ${kept}, chat sign-out sent ${mxOut})`);
  ok(!errs.length, `${name}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await run('phone ask', { width: 390, height: 844 }, '', false);
await run('desktop ask ticked', { width: 1440, height: 900 }, 'ask', true);
await run('phone keep', { width: 390, height: 844 }, 'keep', false);
await run('desktop drop', { width: 1440, height: 900 }, 'drop', false);

// Cancel leaves you signed in.
{
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  let out = false; await page.route('**/auth/logout', (r) => { out = true; r.fulfill({ json: {} }); });
  await page.goto(`${base}/#/home`); await page.waitForTimeout(1800);
  await page.evaluate(async () => { const me = await (await fetch('/api/v2/me')).json(); const id = me.matrix_id || me.me.matrix_id;
    localStorage.setItem(`logos-mx-session:${id}`, JSON.stringify({ userId: id, accessToken: 'test' }));
    const prefs = await import('/ui/prefs.js'); await prefs.setPref('signout_chat', 'ask'); });
  await page.evaluate(() => document.querySelector('.logout-btn').click()); await page.waitForTimeout(400);
  await page.locator('.ask-no').click(); await page.waitForTimeout(500);
  ok(!out, 'cancel: still signed in');
}
await browser.close();
