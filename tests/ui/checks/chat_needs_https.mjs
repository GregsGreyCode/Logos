// Chat over plain http (12 Dec, a clean install opened at http://<address>:8091): the browser gives no Web Crypto
// (crypto.subtle) to a page that is not a secure context, so the first set-up made the identity, failed to store it
// under a recovery key, and still said "Connected and secure"; Use this key failed with "reading 'importKey'". Now:
// mx.js refuses to connect, set up, unlock or re-key with "Chat encryption needs HTTPS or localhost", media.js says
// the same, Settings › Chats & devices says so in place of its forms, and a set-up left half done (identity here, no
// recovery key) shows Finish set-up, not "Connected and secure".
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2] || '.';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
// 127.0.0.1 is a secure context; a page at a LAN address over http is not. This makes the page believe it is one.
const INSECURE = () => {
  Object.defineProperty(window, 'isSecureContext', { get: () => false });
  Object.defineProperty(Crypto.prototype, 'subtle', { get: () => undefined });
};
const PHONE = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 };
const DESK = { viewport: { width: 1280, height: 860 } };
const WORDS = 'Chat encryption needs HTTPS or localhost.';

// 1. The logic: every step that needs Web Crypto refuses with the reason, before asking the server anything.
{
  const ctx = await browser.newContext();
  await ctx.addInitScript(INSECURE);
  const page = await ctx.newPage();
  await page.goto(`${BASE}/`); await page.waitForTimeout(1500);
  const r = await page.evaluate(async () => {
    const mx = await import('/ui/mx.js?real');
    const media = await import('/ui/media.js');
    const why = async (f) => { try { await f(); return 'no error'; } catch (e) { return `${e.code || ''}|${e.message}`; } };
    return { secure: mx.secure(), words: mx.NEEDS_HTTPS,
      connect: await why(() => mx.connect('@sam:example.org', 'pw')), unlock: await why(() => mx.unlock('EsTc')),
      setUp: await why(() => mx.setUp('pw')), state: await why(() => mx.recoveryKeyState()),
      newKey: await why(() => mx.newRecoveryKey()), useKey: await why(() => mx.useRecoveryKey({ privateKey: new Uint8Array(32) })),
      decrypt: await why(() => media.decryptAttachment(new ArrayBuffer(4), { hashes: { sha256: 'x' } })),
      encrypt: await why(() => media.encryptAttachment(new ArrayBuffer(4))) };
  });
  ok(r.secure === false && r.words === WORDS, `logic: not a secure page is seen as such (${JSON.stringify(r.words)})`);
  for (const k of ['connect', 'unlock', 'setUp', 'state', 'newKey', 'useKey']) {
    ok(r[k] === `insecure|${WORDS}`, `logic: ${k} refuses with the reason (${r[k]})`);
  }
  ok(r.decrypt === `|${WORDS}` && r.encrypt === `|${WORDS}`, `logic: files in chats say the same, not "reading 'importKey'" (${r.decrypt}; ${r.encrypt})`);
  await ctx.close();
}
{
  const page = await browser.newPage();
  await page.goto(`${BASE}/`); await page.waitForTimeout(1000);
  ok(await page.evaluate(async () => (await import('/ui/mx.js?real')).secure()), 'logic: a secure page (127.0.0.1) is secure');
  await page.close();
}

// 2. The screens.
// A secure page that is not connected still gets the connect card (and no old web chats heading when there are none).
{
  const ctx = await browser.newContext(PHONE);
  await ctx.addInitScript(() => { try { localStorage.setItem('fake.mxNew', '1'); } catch (e) { /* about:blank */ } });
  const page = await ctx.newPage();
  await page.route('**/api/v2/agents/gary/conversations', (r) => r.fulfill({ json: { conversations: [] } }));
  await page.goto(`${BASE}/#/chat/gary`);
  ok(await until(() => page.locator('.connect-card').isVisible()), 'secure: the chat asks to connect this browser');
  ok(await page.locator('.chat-insecure').count() === 0 && !/old web chats/i.test(await page.locator('body').innerText()), 'secure: no https notice, no empty old web chats');
  await ctx.close();
}
for (const [tag, size] of [['phone', PHONE], ['desktop', DESK]]) {
  for (const [what, store] of [['not connected', { 'fake.mxNew': '1' }], ['connected', {}], ['no identity', { 'fake.mxNoIdentity': '1' }]]) {
    const ctx = await browser.newContext(size);
    await ctx.addInitScript(INSECURE);
    await ctx.addInitScript((s) => { try { for (const [k, v] of Object.entries(s)) localStorage.setItem(k, v); } catch (e) { /* about:blank */ } }, store);
    const page = await ctx.newPage();
    const errs = []; page.on('pageerror', (e) => errs.push(e.message));
    await page.goto(`${BASE}/#/settings/matrix`);
    ok(await until(() => page.locator('.mx-insecure').isVisible()), `${tag}: ${what}: the reason is shown`);
    ok((await page.locator('.mx-insecure').innerText()).includes(WORDS.slice(0, -1)), `${tag}: ${what}: in plain words`);
    ok(await page.locator('#mx-pass, #mx-key, .mx-this, .mx-setup, .mx-make').count() === 0,
      `${tag}: ${what}: no form, and not "Connected and secure"`);
    ok(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1), `${tag}: ${what}: fits`);
    if (what === 'not connected') {
      await page.screenshot({ path: `${out}/chat-needs-https-${tag}.png` });
      // 13 Dec: an agent's chat said only "Connect this browser … Settings › Chats & devices", never why it cannot be here.
      await page.goto(`${BASE}/#/chat/gary`);
      // 13 Dec (fresh install): the chat showed a connect card and "Old web chats (read only) · None": now the
      // Settings page's notice, in the same words, and nothing about old web chats when there are none.
      ok(await until(() => page.locator('.chat-insecure').isVisible()), `${tag}: the chat says why it cannot be here`);
      const said = await page.locator('.chat-insecure').innerText();
      ok(said.includes(WORDS.slice(0, -1)) && said.includes(await page.evaluate(async () => (await import('/ui/mx.js?real')).openHttps(true))),
        `${tag}: in the Settings page's words (${said.replace(/\s+/g, ' ')})`);
      ok(await page.locator('.connect-card').count() === 0, `${tag}: no connect card it cannot use`);
      ok(!/old web chats/i.test(await page.locator('main, #app, body').first().innerText()), `${tag}: nothing about old web chats when there are none`);
      await page.screenshot({ path: `${out}/chat-needs-https-chat-${tag}.png` });
    }
    ok(errs.length === 0, `${tag}: ${what}: no page errors ${errs.join('|')}`);
    await ctx.close();
  }
  // A secure page with a set-up left half done: Finish set-up (no password), then the key, then connected.
  {
    const ctx = await browser.newContext(size);
    await ctx.addInitScript(() => { try { localStorage.setItem('fake.mxKeyMissing', '1'); } catch (e) { /* about:blank */ } });
    const page = await ctx.newPage();
    const errs = []; page.on('pageerror', (e) => errs.push(e.message));
    await page.goto(`${BASE}/#/settings/matrix`);
    ok(await until(() => page.locator('.mx-setup').isVisible()), `${tag}: half set up: Finish set-up, not "Connected and secure"`);
    ok(/Finish set-up/.test(await page.locator('.mx-setup').innerText()) && await page.locator('#mx-pass').count() === 0,
      `${tag}: half set up: no password asked to finish`);
    ok(await page.locator('.mx-this').count() === 0, `${tag}: half set up: not called secure`);
    await page.screenshot({ path: `${out}/chat-needs-https-finish-${tag}.png` });
    await page.locator('.mx-setup').click();
    ok(await until(() => page.locator('.mx-first-key').isVisible()), `${tag}: half set up: the recovery key is made and shown`);
    await page.locator('#mx-key-saved').check(); await page.locator('.mx-key-done').click();
    ok(await until(() => page.locator('.mx-this').isVisible()), `${tag}: half set up: then connected and secure`);
    ok(errs.length === 0, `${tag}: half set up: no page errors ${errs.join('|')}`);
    await ctx.close();
  }
}
await browser.close();
