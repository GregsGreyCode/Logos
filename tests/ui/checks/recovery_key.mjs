// Settings › Chats & devices › Make a new recovery key (4 Dec). First mx.js's own rotation against a fake crypto API
// (what the library is asked to do, and what it refuses); then the screen on a phone and a desktop: a yes first, the
// key shown once with Copy and Download, put in place only after "I have saved it", Cancel changing nothing, and the
// plain words when this device cannot or the server says no.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2] || '.';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

// 1. The logic (mx.js rotateRecoveryKey / recoveryCheck), with a fake crypto API.
{
  const page = await browser.newPage();
  await page.goto(`${BASE}/`); await page.waitForTimeout(1500);
  const r = await page.evaluate(async () => {
    const mx = await import('/ui/mx.js?real');
    const fake = ({ keys = true, backup = 'here', storedAfter = true, boom = null } = {}) => {
      const calls = { bootstrap: [], held: [] };
      let stored = false;
      return { calls, crypto: {
        getCrossSigningStatus: async () => ({ publicKeysOnDevice: true, privateKeysInSecretStorage: stored && storedAfter,
          privateKeysCachedLocally: { masterKey: keys, selfSigningKey: keys, userSigningKey: keys } }),
        getKeyBackupInfo: async () => (backup === 'none' ? null : { version: '3' }),
        getSessionBackupPrivateKey: async () => (backup === 'here' ? new Uint8Array(32) : null),
        bootstrapSecretStorage: async (o) => { calls.bootstrap.push({ ...o, key: await o.createSecretStorageKey() }); if (boom) throw new Error(boom); stored = true; },
      } };
    };
    const key = { privateKey: new Uint8Array(32).fill(9), encoded: 'EsTc test' };
    const run = async (opts, how = {}) => { const f = fake(opts); const held = [];
      try { const res = await mx.rotateRecoveryKey(f.crypto, key, { ...how, hold: (k) => held.push(k ? 'key' : null) }); return { res, calls: f.calls, held }; }
      catch (e) { return { err: e.code || e.message, calls: f.calls, held }; } };
    const plain = (x) => ({ ...x, calls: { bootstrap: x.calls.bootstrap.map((b) => ({ s: b.setupNewSecretStorage, b: b.setupNewKeyBackup, same: b.key === key })) } });
    return {
      ok: plain(await run({})), none: plain(await run({ backup: 'none' })), missing: plain(await run({ backup: 'missing' })),
      fresh: plain(await run({ backup: 'missing' }, { freshBackup: true })), nokeys: plain(await run({ keys: false })),
      notStored: plain(await run({ storedAfter: false })), boom: plain(await run({ boom: 'M_UNKNOWN: server down' })),
      check: await mx.recoveryCheck(fake({ backup: 'missing' }).crypto),
    };
  });
  ok(r.ok.res?.backup === 'kept' && JSON.stringify(r.ok.calls.bootstrap) === JSON.stringify([{ s: true, b: false, same: true }]),
    `logic: a new secret storage key, the existing backup's key kept under it (${JSON.stringify(r.ok)})`);
  ok(JSON.stringify(r.ok.held) === JSON.stringify(['key', null]), 'logic: the new key is lent to the library for the writes, then taken back');
  ok(r.none.res?.backup === 'new' && r.none.calls.bootstrap[0].b === true, 'logic: no backup on the server: one is started');
  ok(r.missing.err === 'backup_key_missing' && !r.missing.calls.bootstrap.length, 'logic: the backup key not here: refused, nothing written');
  ok(r.fresh.res?.backup === 'new' && r.fresh.calls.bootstrap[0].b === true, 'logic: ... unless a fresh backup is asked for');
  ok(r.nokeys.err === 'keys_missing' && !r.nokeys.calls.bootstrap.length, 'logic: this device without your chat keys: refused, nothing written');
  ok(r.notStored.err === 'not_stored', 'logic: keys not stored afterwards: said, not taken as done');
  ok(r.boom.err === 'M_UNKNOWN: server down' && JSON.stringify(r.boom.held) === JSON.stringify(['key', null]), 'logic: a server error comes through, and the key is taken back');
  ok(r.check.ok && r.check.backup === 'missing', 'logic: recoveryCheck says the backup key is missing');
  await page.close();
}

// 2. The screen.
for (const [tag, opts] of [['desktop', { viewport: { width: 1440, height: 900 } }],
  ['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }]]) {
  const ctx = await browser.newContext({ ...opts, acceptDownloads: true });
  await ctx.grantPermissions(['clipboard-read', 'clipboard-write'], { origin: BASE });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/settings/matrix`); await page.waitForTimeout(2500);
  const btn = page.locator('.mx-newkey');
  ok(await btn.isVisible() && (await page.locator('.mx-recovery').innerText()).includes('Make a new recovery key'), `${tag}: Make a new recovery key is in Chats & devices`);
  const b = await btn.boundingBox();
  ok(b && b.height >= 36 && b.x + b.width <= opts.viewport.width, `${tag}: its button is full-size and on the screen`);
  const status = page.locator('.mx-recovery [role=status]');
  const sheet = page.locator('.mx-key-sheet');

  // Asked first; then the key, once; Use only after "I have saved it".
  await btn.click(); await page.waitForTimeout(400);
  ok(/old recovery key stops working/.test(await page.locator('.ask-panel').innerText()), `${tag}: asks first, saying the old key stops working`);
  await page.locator('.ask-panel button[type=submit]').click(); await page.waitForTimeout(500);
  const shown = (await sheet.locator('.mx-new-key').innerText()).trim();
  ok(await sheet.isVisible() && /^EsTc /.test(shown), `${tag}: the new key is shown (${shown.slice(0, 9)}…)`);
  ok(await sheet.locator('button[type=submit]').isDisabled(), `${tag}: Use this key waits for "I have saved it"`);
  await sheet.locator('.mx-key-copy').click(); await page.waitForTimeout(200);
  ok(await page.evaluate(() => navigator.clipboard.readText()) === shown, `${tag}: Copy copies the key`);
  const dl = page.waitForEvent('download', { timeout: 3000 }).catch(() => null);
  await sheet.locator('.mx-key-download').click();
  const file = await dl;
  ok(file && file.suggestedFilename() === 'logos-recovery-key.txt', `${tag}: Download saves it as a text file`);
  const sb = await sheet.boundingBox();
  ok(sb && sb.x >= 0 && sb.x + sb.width <= opts.viewport.width && sb.y + sb.height <= opts.viewport.height + 1, `${tag}: the sheet fits the screen`);
  await page.screenshot({ path: `${out}/recovery-key-${tag}.png` });
  await sheet.locator('#mx-key-saved').check();
  await sheet.locator('button[type=submit]').click(); await page.waitForTimeout(500);
  const used = await page.evaluate(() => window.__mx.recovery.used);
  ok(used && used.encoded === shown && !used.freshBackup, `${tag}: Use puts that same key in place`);
  ok(await sheet.count() === 0 && /new recovery key is in use; the old one no longer works/.test(await status.innerText()), `${tag}: says it is in use`);

  // Cancel changes nothing.
  await page.evaluate(() => { window.__mx.recovery.used = null; });
  await btn.click(); await page.waitForTimeout(300); await page.locator('.ask-panel button[type=submit]').click(); await page.waitForTimeout(400);
  const second = (await sheet.locator('.mx-new-key').innerText()).trim();
  ok(second !== shown, `${tag}: each time a different key`);
  await sheet.locator('.ask-no').click(); await page.waitForTimeout(300);
  ok(!(await page.evaluate(() => window.__mx.recovery.used)) && /Nothing changed/.test(await status.innerText()), `${tag}: Cancel puts nothing in place, and says so`);

  // The server says no: said plainly, the sheet stays, the old key still works.
  await page.evaluate(() => { window.__mx.recovery.fail = new Error('M_LIMIT_EXCEEDED: Too many requests'); });
  await btn.click(); await page.waitForTimeout(300); await page.locator('.ask-panel button[type=submit]').click(); await page.waitForTimeout(400);
  await sheet.locator('#mx-key-saved').check(); await sheet.locator('button[type=submit]').click(); await page.waitForTimeout(400);
  ok(await sheet.isVisible() && /Could not put the new key in place: M_LIMIT_EXCEEDED.*old recovery key still works/.test(await sheet.innerText()), `${tag}: a failure is said plainly and the old key still works`);
  await sheet.locator('.ask-no').click(); await page.waitForTimeout(300);
  await page.evaluate(() => { window.__mx.recovery.fail = null; });

  // The backup key not on this device: a fresh backup only with the box ticked.
  await page.evaluate(() => { window.__mx.recovery.state = { ok: true, backup: 'missing' }; window.__mx.recovery.used = null; });
  await btn.click(); await page.waitForTimeout(300);
  ok(/new backup/.test(await page.locator('.ask-panel').innerText()) && await page.locator('.ask-panel #ask-check').count() === 1, `${tag}: backup key missing: asks about a new backup, with a box`);
  await page.locator('.ask-panel button[type=submit]').click(); await page.waitForTimeout(300);
  ok(await sheet.count() === 0 && /tick the box/.test(await status.innerText()), `${tag}: unticked, nothing is made`);
  await btn.click(); await page.waitForTimeout(300);
  await page.locator('.ask-panel #ask-check').check(); await page.locator('.ask-panel button[type=submit]').click(); await page.waitForTimeout(400);
  await sheet.locator('#mx-key-saved').check(); await sheet.locator('button[type=submit]').click(); await page.waitForTimeout(400);
  ok((await page.evaluate(() => window.__mx.recovery.used))?.freshBackup === true && /new message backup was started/.test(await status.innerText()), `${tag}: ticked, the key comes with a new backup`);

  // This device without your chat keys: told where to make it instead.
  await page.evaluate(() => { window.__mx.recovery.state = { ok: false, code: 'keys_missing', backup: 'none' }; window.__mx.recovery.used = null; });
  await btn.click(); await page.waitForTimeout(300);
  ok(/does not hold your chat keys/.test(await page.locator('.ask-panel').innerText()), `${tag}: a device without your chat keys says why it cannot`);
  await page.locator('.ask-panel button[type=submit]').click(); await page.waitForTimeout(200);
  ok(await sheet.count() === 0 && !(await page.evaluate(() => window.__mx.recovery.used)), `${tag}: ... and makes nothing`);
  ok(errs.length === 0, `${tag}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
