// Settings › Quick commands (1 Dec): light commands done at once. A row in Settings saying On or Off; its page has
// the switch, the commands (7 Dec: a row to Routines › Built in, where they are listed; each one's own page is
// checks/quick_commands_edit.mjs), the last
// quick commands (Undo while it can, who did it), and the phrases left to the agent with Remove.
// Generic rooms and made-up people. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const now = () => Math.floor(Date.now() / 1000);

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  const page = await browser.newPage(phone ? { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const tap = (l) => (phone ? l.tap() : l.click());
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  let state = {
    household: 'household', enabled: true, house: true, window_s: 120,
    recent: [{ id: 'a1', at: now() - 20, phrase: 'turn off the kitchen lights', does: 'kitchen lights off', who: 'sam', agent: 'household', undone: false, can_undo: true },
             { id: 'a0', at: now() - 900, phrase: 'hall on', does: 'hall light on', who: '', agent: 'household', undone: false, can_undo: false }],
    commands: [{ id: 'c1', what: 'lounge lights', how: 'off', does: 'lounge lights · off', action: 'off', brightness: null, entities: ['area.lounge'], names: {}, agent: 'household',
      source: 'learned', uses: 3, at: now() - 3600, phrases: [{ key: 'make it dark in lounge', phrase: 'make it dark in the lounge', source: 'learned', uses: 3, at: now() - 3600 }] }],
    heard: [],
    phrases: [{ key: 'make it dark in lounge', phrase: 'make it dark in the lounge', source: 'learned', does: 'lounge lights · off', uses: 3, at: now() - 3600, command: 'c1' },
              { key: 'turn on counter', phrase: 'turn on counter', source: 'blocked', does: 'goes to the agent', uses: 0, at: now() - 60 }],
  };
  const calls = [];
  await page.route('**/api/v2/quick-commands**', (r) => {
    const req = r.request(), url = new URL(req.url()), body = req.postData() ? JSON.parse(req.postData()) : null;
    if (req.method() !== 'GET') calls.push([req.method(), url.pathname, body]);
    if (url.pathname.endsWith('/undo')) {
      state = { ...state, recent: state.recent.map((a) => a.id === body.id ? { ...a, undone: true, can_undo: false } : a) };
      return r.fulfill({ json: { ...state, done: true, message: 'Put back: kitchen lights on.' } });
    }
    if (url.pathname.endsWith('/forget')) state = { ...state, phrases: state.phrases.filter((p) => p.key !== body.key) };
    if (url.pathname.endsWith('/house')) return r.fulfill({ json: { targets: [], reachable: true } });
    if (req.method() === 'PUT') state = { ...state, enabled: body.enabled };
    return r.fulfill({ json: state });
  });

  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1800);
  const row = page.locator('a.set-row[href="#/settings/quick"]');
  ok(await row.count() === 1 && /Quick commands/.test(await row.textContent()), `${n}: a Quick commands row in Settings`);
  ok(/On/.test(await row.locator('.set-value').textContent()), `${n}: it says whether they are on`);
  await tap(row); await page.waitForTimeout(1200);
  ok(page.url().endsWith('#/settings/quick'), `${n}: the row opens its page`);
  const sw = page.locator('#qc-on');
  ok(await sw.isChecked(), `${n}: the switch shows they are on`);
  const recent = page.locator('.qc-recent .qc-row');
  ok(await recent.count() === 2, `${n}: the last quick commands are listed`);
  const first = page.locator('.qc-row[data-id="a1"]');
  ok(/kitchen lights off/.test(await first.textContent()) && /sam/.test(await first.textContent()) && /turn off the kitchen lights/.test(await first.textContent()),
    `${n}: what it did, the words, and who`);
  ok(await first.locator('button', { hasText: 'Undo' }).count() === 1 && await page.locator('.qc-row[data-id="a0"] button').count() === 0,
    `${n}: Undo only while it still can`);
  // 7 Dec: the commands are listed in Routines › Built in (checks/routines_built_in.mjs); here, one row that goes there.
  ok(await page.locator('.qc-commands .qc-command').count() === 0 && await page.locator('.qc-commands .qc-to-routines a[href="#/agents?section=built-in"]').count() === 1
    && /1 command · in Routines › Built in/.test(await page.locator('.qc-commands').textContent()), `${n}: the commands are a row that goes to Routines, saying how many`);
  ok(/Undone twice/.test(await page.locator('.qc-blocked .qc-row[data-key="turn on counter"]').textContent()), `${n}: a phrase undone twice is left to the agent`);
  const wide = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
  ok(wide, `${n}: no sideways scroll`);
  if (phone) ok(await page.locator('.topbar .topbar-back[href="#/settings"]').isVisible(), `${n}: a back arrow to Settings`);
  await page.screenshot({ path: `${OUT}/quick-commands-${n}.png`, fullPage: phone });

  await tap(first.locator('button', { hasText: 'Undo' })); await page.waitForTimeout(500);
  ok(calls.at(-1)[1].endsWith('/undo') && calls.at(-1)[2].id === 'a1', `${n}: Undo sends which one`);
  ok(/Put back/.test(await page.locator('[role="status"].when').last().textContent()) && await first.locator('button').count() === 0
    && /undone/.test(await first.textContent()), `${n}: it says it was put back, and the row says undone`);

  await tap(page.locator('.qc-row[data-key="turn on counter"] button', { hasText: 'Remove' })); await page.waitForTimeout(500);
  ok(calls.at(-1)[1].endsWith('/forget') && await page.locator('.qc-row[data-key="turn on counter"]').count() === 0, `${n}: Remove gives a phrase back to quick commands`);

  await tap(page.locator('label.switch').first()); await page.waitForTimeout(500);
  ok(calls.at(-1)[0] === 'PUT' && calls.at(-1)[2].enabled === false && !(await sw.isChecked()), `${n}: the switch turns them off`);
  ok(/agent does every request/.test(await page.locator('[role="status"].when').last().textContent()), `${n}: and says what that means`);

  // A household without Home Assistant: the switch cannot be turned on, and it says why.
  state = { ...state, house: false, recent: [], phrases: [], commands: [] };
  await page.reload(); await page.waitForTimeout(1500);
  ok(await page.locator('#qc-on').isDisabled() && /not on for your household/.test(await page.locator('[role="status"].when').last().textContent()),
    `${n}: without Home Assistant it says so`);
  ok(/None yet/.test(await page.locator('.qc-recent').textContent()), `${n}: nothing done yet says so`);
  ok(errs.length === 0, `${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await page.close();
}

// 7 Dec review: turning the window across the phone/desktop line drew the page again and left the old page's
// 20-second poll running for good, and the new one's after leaving Settings.
{
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await page.clock.install();
  let gets = 0;
  await page.route('**/api/v2/quick-commands**', (r) => {
    if (r.request().method() === 'GET' && new URL(r.request().url()).pathname === '/api/v2/quick-commands') gets += 1;
    return r.fulfill({ json: { household: 'household', enabled: true, house: true, window_s: 120, recent: [], commands: [], heard: [], phrases: [] } });
  });
  await page.goto(`${BASE}/#/settings/quick`); await page.waitForSelector('#qc-on', { timeout: 10000 });
  await page.setViewportSize({ width: 412, height: 915 }); await page.waitForTimeout(800);
  await page.setViewportSize({ width: 1440, height: 900 }); await page.waitForTimeout(800);
  await page.evaluate(() => { location.hash = '#/home'; }); await page.waitForTimeout(1200);
  const before = gets;
  for (let i = 0; i < 3; i++) { await page.clock.runFor(21000); await page.waitForTimeout(200); }
  ok(gets === before, `after two flips and leaving, Quick commands no longer asks (${gets - before} more)`);
  await page.close();
}
await browser.close();
