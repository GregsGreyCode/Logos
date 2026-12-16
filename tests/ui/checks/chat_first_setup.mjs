// First-time chat set-up (12 Dec: a clean install's admin had no chat account, and a new account has no encryption identity
// or recovery key, so Settings asked for a key that did not exist). First mx.js's own set-up against a fake crypto API
// (what the library is asked to do, the chat password given only when the server asks, an existing identity never
// replaced); then the screens on a phone and a desktop: no chat account yet (made with the Logos password, then
// connected and set up in one go), an account with no identity yet, a device connected before the set-up, the key shown
// once with Copy and Download and Done only after "I have saved it"; then the chat page saying why nothing would happen.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2] || '.';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

// 1. The logic (mx.js setUpIdentity, passwordAuth), with a fake crypto API.
{
  const page = await browser.newPage();
  await page.goto(`${BASE}/`); await page.waitForTimeout(1500);
  const r = await page.evaluate(async () => {
    const mx = await import('/ui/mx.js?real');
    const fake = ({ identity = false, local = false, inStorage = false, storedAfter = true } = {}) => {
      const calls = { cross: [], storage: [] };
      let stored = inStorage;
      const key = { privateKey: new Uint8Array(32).fill(5), encodedPrivateKey: 'EsTc made' };
      return { calls, key, crypto: {
        userHasCrossSigningKeys: async (u, fetch) => { calls.asked = [u, fetch]; return identity; },
        getCrossSigningStatus: async () => ({ publicKeysOnDevice: identity, privateKeysInSecretStorage: stored,
          privateKeysCachedLocally: { masterKey: local, selfSigningKey: local, userSigningKey: local } }),
        createRecoveryKeyFromPassphrase: async () => key,
        bootstrapCrossSigning: async (o) => { calls.cross.push(o); identity = true; local = true; },
        bootstrapSecretStorage: async (o) => { calls.storage.push({ ...o, key: await o.createSecretStorageKey() }); if (storedAfter) stored = true; },
      } };
    };
    const run = async (opts) => { const f = fake(opts); const held = [];
      try { const res = await mx.setUpIdentity(f.crypto, '@sam:example.org', 'pw', { hold: (k) => held.push(k ? 'key' : null) });
        return { res: res.encoded, cross: f.calls.cross.length, auth: typeof f.calls.cross[0]?.authUploadDeviceSigningKeys, asked: f.calls.asked,
          storage: f.calls.storage.map((s) => ({ s: s.setupNewSecretStorage, b: s.setupNewKeyBackup, same: s.key === f.key })), held }; }
      catch (e) { return { err: e.code || e.message, cross: f.calls.cross.length, storage: f.calls.storage.length }; } };
    // The server asking for the password (401 with flows), and not.
    const uia = async (password, first) => { const tries = [];
      const make = async (auth) => { tries.push(auth); if (tries.length === 1 && first) throw first; return 'done'; };
      try { return { res: await mx.passwordAuth('@sam:example.org', password)(make), tries }; } catch (e) { return { err: e.code || e.message, tries }; } };
    const ask = Object.assign(new Error('Unauthorized'), { httpStatus: 401, data: { session: 'S1', flows: [{ stages: ['m.login.password'] }] } });
    return {
      fresh: await run({}), there: await run({ identity: true }), half: await run({ identity: true, local: true }),
      done: await run({ identity: true, local: true, inStorage: true }), notStored: await run({ storedAfter: false }),
      uiaNone: await uia('pw', null), uiaAsk: await uia('pw', ask), uiaNoPw: await uia('', ask),
      uiaOther: await uia('pw', Object.assign(new Error('M_FORBIDDEN'), { httpStatus: 403 })),
    };
  });
  ok(r.fresh.res === 'EsTc made' && r.fresh.cross === 1 && r.fresh.auth === 'function' && JSON.stringify(r.fresh.asked) === '["@sam:example.org",true]',
    `logic: no identity on the server: one is made here, asking the server first (${JSON.stringify(r.fresh)})`);
  ok(JSON.stringify(r.fresh.storage) === JSON.stringify([{ s: true, b: true, same: true }]), 'logic: secret storage locked with the new key, and a message backup started');
  ok(JSON.stringify(r.fresh.held) === JSON.stringify(['key', null]), 'logic: the key is lent to the library for the writes, then taken back');
  ok(r.there.err === 'has_identity' && !r.there.cross && !r.there.storage, 'logic: an account with an identity is never set up again (agents would ignore it)');
  ok(r.half.res === 'EsTc made' && r.half.cross === 0 && r.half.storage.length === 1, 'logic: an identity made here by a set-up that stopped: only the key is added');
  ok(r.done.err === 'has_identity', 'logic: ... but one already saved with a key is left alone');
  ok(r.notStored.err === 'not_stored', 'logic: keys not stored afterwards: said, not taken as done');
  ok(r.uiaNone.res === 'done' && r.uiaNone.tries.length === 1 && r.uiaNone.tries[0] === null, 'logic: a server that asks no password gets none');
  ok(r.uiaAsk.res === 'done' && r.uiaAsk.tries[1]?.type === 'm.login.password' && r.uiaAsk.tries[1]?.session === 'S1'
    && r.uiaAsk.tries[1]?.password === 'pw' && r.uiaAsk.tries[1]?.identifier?.user === '@sam:example.org', 'logic: a server that asks gets the chat password, in its session');
  ok(r.uiaNoPw.err === 'password_needed', 'logic: asked with no password at hand: says the password is needed');
  ok(r.uiaOther.err === 'M_FORBIDDEN' && r.uiaOther.tries.length === 1, 'logic: any other refusal comes through as it is');
  // The real library throws from getPendingEvents with its default ordering (found on the test VM, 12 Dec): every 10 s
  // and inside Send's error handling, so a failed send said nothing.
  const pend = await page.evaluate(async () => {
    const { pendingOf } = await import('/ui/chat-mx.js');
    const ev = { id: 1 };
    return { throws: pendingOf({ getPendingEvents: () => { throw new Error('Cannot call getPendingEvents with pendingEventOrdering == chronological'); } }),
      some: pendingOf({ getPendingEvents: () => [ev] }).length, none: pendingOf({}) };
  });
  ok(Array.isArray(pend.throws) && !pend.throws.length && pend.some === 1 && Array.isArray(pend.none), 'logic: a library that will not list pending messages counts as none, never an error');
  await page.close();
}

// 2. The screens.
const PHONE = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 };
const DESK = { viewport: { width: 1280, height: 860 } };
async function open(size, { account = true, connected = true, identity = true } = {}) {
  const ctx = await browser.newContext({ ...size, acceptDownloads: true });
  await ctx.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: BASE });
  if (!account) await ctx.addCookies([{ name: 'fake_chat_account', value: 'none', url: BASE }]);
  await ctx.addInitScript(({ connected, identity }) => { try {
    if (!connected) localStorage.setItem('fake.mxNew', '1');
    if (!identity) localStorage.setItem('fake.mxNoIdentity', '1');
  } catch (e) { /* about:blank */ } }, { connected, identity });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  return { ctx, page, errs };
}
const fits = (page) => page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1);
async function saveKey(page, tag, what) {
  ok(await until(() => page.locator('.mx-first-key').isVisible()), `${tag}: ${what}: the key step comes`);
  const key = (await page.locator('.mx-first-key .mx-new-key').innerText()).trim();
  ok(/^EsTc /.test(key), `${tag}: ${what}: the new recovery key is shown (${key.slice(0, 9)}…)`);
  ok(/Save this key/.test(await page.locator('.st-blocks, main').first().innerText()), `${tag}: ${what}: says to save it`);
  ok(await page.locator('.mx-key-done').isDisabled(), `${tag}: ${what}: Done waits for "I have saved it"`);
  await page.locator('.mx-first-key .mx-key-copy').click(); await page.waitForTimeout(200);
  ok(await page.evaluate(() => navigator.clipboard.readText()) === key, `${tag}: ${what}: Copy copies the key`);
  const dl = page.waitForEvent('download', { timeout: 3000 }).catch(() => null);
  await page.locator('.mx-first-key .mx-key-download').click();
  const file = await dl;
  ok(file && file.suggestedFilename() === 'logos-recovery-key.txt', `${tag}: ${what}: Download saves it as a text file`);
  ok(await fits(page), `${tag}: ${what}: nothing wider than the screen`);
  await page.screenshot({ path: `${out}/chat-first-setup-key-${tag}-${what.replace(/\W+/g, '-')}.png` });
  await page.locator('#mx-key-saved').check();
  await page.locator('.mx-key-done').click();
  await until(() => page.locator('.mx-this').isVisible());
  const here = await page.locator('section.mx-here').innerText();
  ok(/Connected/.test(await page.locator('.mx-this').innerText()) && !/verified device|@\w+:/.test(here) && /When I sign out of Logos/.test(here) && /Disconnect this device/.test(here),
    `${tag}: ${what}: Done: this device says Connected, with what is its own under it, and no account id`);
  ok(await page.locator('.mx-devices .mx-device.here').count() === 0 && await page.locator('.st-h', { hasText: /^Recovery key$/ }).count() === 0, `${tag}: ${what}: this device is not listed twice, and the recovery key's row has no heading of its own`);
}

for (const [tag, size] of [['phone', PHONE], ['desktop', DESK]]) {
  await fetch(`${BASE}/__chat_account?reset=1`).catch(() => {});
  // No chat account yet (the setup page's admin): made with the Logos password, connected and set up in one go.
  {
    const { ctx, page, errs } = await open(size, { account: false, connected: false, identity: false });
    await page.goto(`${BASE}/#/settings/matrix`);
    await until(() => page.locator('.mx-make').isVisible());
    ok(/no chat account yet/i.test(await page.locator('main').innerText()), `${tag}: no account: says there is none yet`);
    await page.screenshot({ path: `${out}/chat-first-setup-make-${tag}.png` });
    await page.locator('#mx-pass').fill('wrong'); await page.locator('.mx-make').click();
    ok(await until(async () => /not your Logos password/.test(await page.locator('.mx-connect [role=status]').innerText())),
      `${tag}: no account: a wrong password is said plainly`);
    await page.locator('#mx-pass').fill('gary long password'); await page.locator('.mx-make').click();
    await saveKey(page, tag, 'new account');
    const st = await page.evaluate(() => ({ connects: window.__mx.connects, setUps: window.__mx.setUps }));
    const made = await (await fetch(`${BASE}/__chat_account`)).json();
    ok(made.made.at(-1)?.pw === 'gary long password', `${tag}: no account: made with the Logos password`);
    ok(st.connects?.at(-1) === 'gary long password' && st.setUps?.at(-1) === 'gary long password', `${tag}: no account: then connected and set up with it, nothing asked again`);
    ok(await page.evaluate(() => document.querySelector('#mx-pass') === null), `${tag}: no account: the password is not left on the page`);
    ok(errs.length === 0, `${tag}: no account: no page errors ${errs.join('|')}`);
    await ctx.close();
  }
  // An account with no identity yet (registered by hand, or before this): Connect, then set up there and then.
  {
    const { ctx, page, errs } = await open(size, { connected: false, identity: false });
    await page.goto(`${BASE}/#/settings/matrix`);
    await until(() => page.locator('#mx-pass').isVisible());
    ok(await page.locator('.mx-make').count() === 0, `${tag}: an account: Connect, not make`);
    await page.locator('#mx-pass').fill('chat password'); await page.locator('form button[type=submit]').click();
    await saveKey(page, tag, 'no identity');
    ok((await page.evaluate(() => window.__mx.setUps))?.at(-1) === 'chat password', `${tag}: no identity: set up with the chat password just typed`);
    ok(errs.length === 0, `${tag}: no identity: no page errors ${errs.join('|')}`);
    await ctx.close();
  }
  // Connected before, never set up (the clean install's admin): set up with the chat password; a failure is said.
  {
    const { ctx, page, errs } = await open(size, { identity: false });
    await page.goto(`${BASE}/#/settings/matrix`);
    await until(() => page.locator('.mx-setup').isVisible());
    ok(!/recovery key/i.test(await page.locator('.mx-connect').innerText()), `${tag}: connected, no identity: no recovery key asked for`);
    await page.screenshot({ path: `${out}/chat-first-setup-setup-${tag}.png` });
    await page.evaluate(() => { window.__mx.setUpFail = Object.assign(new Error('M_FORBIDDEN: Invalid password'), { code: 'x' }); });
    await page.locator('#mx-pass').fill('typo'); await page.locator('.mx-setup').click();
    ok(await until(async () => /Could not set up: M_FORBIDDEN/.test(await page.locator('main').innerText())) && await page.locator('.mx-setup').isVisible(),
      `${tag}: connected, no identity: a failure is said, and it can be tried again`);
    await page.locator('#mx-pass').fill('chat password'); await page.locator('.mx-setup').click();
    await saveKey(page, tag, 'connected before');
    ok(errs.length === 0, `${tag}: connected before: no page errors ${errs.join('|')}`);
    await ctx.close();
  }
  // An account with an identity: the recovery key, as before.
  {
    const { ctx, page } = await open(size, { connected: false });
    await page.goto(`${BASE}/#/settings/matrix`);
    await until(() => page.locator('#mx-pass').isVisible());
    await page.locator('#mx-pass').fill('chat password'); await page.locator('form button[type=submit]').click();
    await until(() => page.locator('#mx-key').isVisible());
    ok(!(await page.evaluate(() => window.__mx.setUps)), `${tag}: an identity already: the recovery key is asked for, nothing made`);
    await ctx.close();
  }
}

// 3. The chat page: a device not set up says so, with the way to fix it; Send with no chat yet says what to do.
{
  const { ctx, page, errs } = await open(DESK, { identity: false });
  await ctx.route('**/api/v2/agents', async (r) => { const res = await r.fetch(); const d = await res.json();
    for (const a of d.agents) if (a.name === 'gary') a.matrix_id = '@gary-new-agent:test';
    return r.fulfill({ json: d }); });
  await page.goto(`${BASE}/#/chat/gary`);
  await until(() => page.locator('.mx-setup-line').isVisible());
  const line = page.locator('.mx-setup-line');
  ok(/not set up for chat yet/.test(await line.innerText()) && await line.locator('a[href="#/settings/matrix"]').count() === 1,
    'chat: a device not set up says agents will not answer it, with a link to set it up');
  await until(() => page.locator('text=Start the conversation').first().isVisible());
  await page.locator('textarea').first().fill('hello');
  await page.locator('.send-btn').click(); await page.waitForTimeout(300);
  ok(/No chat with .* yet: press Start the conversation first/.test(await page.locator('.mx-note').innerText()), 'chat: Send with no chat yet says what to do');
  await page.screenshot({ path: `${out}/chat-first-setup-chat.png` });
  ok(errs.length === 0, `chat: no page errors ${errs.join('|')}`);
  await ctx.close();
}
{
  const { ctx, page } = await open(DESK);
  await page.goto(`${BASE}/#/chat/gary`); await page.waitForTimeout(2500);
  ok(await page.locator('.mx-setup-line').isHidden(), 'chat: a device that is set up shows no such line');
  await ctx.close();
}
await browser.close();
