// Quick commands, after Settings › Quick commands was dissolved (7 Dec). At a phone (412) and a desktop (1440):
// Settings keeps one row, "Commands and wordings · In Routines", going to Routines › When you say, and old links to
// #/settings/quick land there; there is no household switch anywhere (Settings › Permissions' Quick commands cell is
// the one off switch: checks/permissions_edit.mjs, tests/unit/test_fast_home.py). The last quick commands done, with
// Undo while it can, are a "Just done" card on your own agent's Activity (not on another person's agent, and not
// when there is none). What the speaker heard and did not understand (Add to…, ✕, Clear) and the phrases left to the
// agent (Remove) are two muted lines at the end of Routines › Ready-made, each opening a sheet, shown only when
// there are some; someone who manages two households works on the one picked. Generic rooms and made-up people.
// Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const UNDERSTOOD = await (await fetch(`${BASE}/api/v2/understood`)).json();
const now = () => Math.floor(Date.now() / 1000);

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  const page = await browser.newPage(phone ? { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const tap = (l) => (phone ? l.tap() : l.click());
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  let state = {
    household: 'household', house: true, window_s: 120,
    recent: [{ id: 'a1', at: now() - 20, phrase: 'turn off the kitchen lights', does: 'kitchen lights off', who: 'sam', agent: 'household', undone: false, can_undo: true },
             { id: 'a0', at: now() - 900, phrase: 'hall on', does: 'hall light on', who: '', agent: 'household', undone: false, can_undo: false }],
    commands: [{ id: 'c1', what: 'lounge lights', how: 'off', does: 'lounge lights · off', action: 'off', brightness: null, entities: ['area.lounge'], names: {}, agent: 'household',
      source: 'learned', uses: 3, at: now() - 3600, phrases: [{ key: 'make it dark in lounge', phrase: 'make it dark in the lounge', source: 'learned', uses: 3, at: now() - 3600 }] }],
    heard: [{ key: 'disc lamp on', text: 'the disc lamp on', count: 3, first: now() - 7200, last: now() - 600 },
            { key: 'porch lamp', text: 'porch lamp', count: 1, first: now() - 300, last: now() - 300 }],
    phrases: [{ key: 'make it dark in lounge', phrase: 'make it dark in the lounge', source: 'learned', does: 'lounge lights · off', uses: 3, at: now() - 3600, command: 'c1' },
              { key: 'turn on counter', phrase: 'turn on counter', source: 'blocked', does: 'goes to the agent', uses: 0, at: now() - 60 }],
  };
  const calls = [];
  await page.route('**/api/v2/quick-commands**', (r) => {
    const req = r.request(), url = new URL(req.url()), body = req.postData() ? JSON.parse(req.postData()) : null;
    if (req.method() !== 'GET') calls.push([req.method(), url.pathname, body, url.searchParams.get('household')]);
    if (url.pathname.endsWith('/undo')) {
      state = { ...state, recent: state.recent.map((a) => a.id === body.id ? { ...a, undone: true, can_undo: false } : a) };
      return r.fulfill({ json: { ...state, done: true, message: 'Put back: kitchen lights on.' } });
    }
    if (url.pathname.endsWith('/heard/forget')) state = { ...state, heard: body.key ? state.heard.filter((x) => x.key !== body.key) : [] };
    else if (url.pathname.endsWith('/forget')) state = { ...state, phrases: state.phrases.filter((p) => p.key !== body.key) };
    const m = url.pathname.match(/\/commands\/(\w+)\/phrases$/);
    if (m) {
      state = { ...state, heard: state.heard.filter((x) => x.text !== body.text),
        commands: state.commands.map((c) => (c.id === m[1] ? { ...c, phrases: [...c.phrases, { key: body.text, phrase: body.text, source: 'you', uses: 0, at: now() }] } : c)) };
    }
    if (url.pathname.endsWith('/house')) return r.fulfill({ json: { targets: [], reachable: true } });
    if (req.method() === 'PUT' && url.pathname === '/api/v2/quick-commands') return r.fulfill({ status: 405, body: '' });
    return r.fulfill({ json: state });
  });
  await page.route('**/api/v2/understood**', (r) => r.fulfill({ json: { ...UNDERSTOOD, commands: state.commands, heard: state.heard,
    blocked: state.phrases.filter((p) => p.source === 'blocked') } }));

  // Settings: one row, to Routines; the old page's address goes there too; no switch anywhere.
  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1800);
  const row = page.locator('a.set-row[href="#/agents?section=said"]');
  ok(await row.count() === 1 && /Commands and wordings/.test(await row.textContent()) && /In Routines/.test(await row.locator('.set-value').textContent()),
    `${n}: Settings keeps one row, “Commands and wordings · In Routines”`);
  ok(await page.locator('a.set-row[href="#/settings/quick"]').count() === 0, `${n}: and no Quick commands page`);
  await tap(row); await page.waitForTimeout(1200);
  ok(page.url().endsWith('#/agents?section=said') && await page.locator('.rc-say .rc-quick').count() === 1, `${n}: the row opens Routines › When you say, with the commands`);
  await page.goto(`${BASE}/#/settings/quick`); await page.waitForTimeout(1500);
  ok(page.url().endsWith('#/agents?section=said') && await page.locator('.rc-group.rc-say').count() === 1, `${n}: an old link to Settings › Quick commands lands there (${page.url().split('#')[1]})`);
  ok(await page.locator('#qc-on').count() === 0 && !/Quick commands are (on|off)/.test(await page.locator('body').innerText()), `${n}: no household switch`);

  // Activity › Just done: the last ones done for the household, Undo while it can.
  await page.goto(`${BASE}/#/agents/gary/activity`); await page.waitForSelector('.qc-just:not([hidden])', { timeout: 10000 }); await page.waitForTimeout(400);
  const just = page.locator('.qc-just');
  ok(await just.locator('h2').textContent() === 'Just done' && await just.locator('.qc-just-row').count() === 2, `${n}: Activity has a Just done card with the last ones`);
  const first = just.locator('.qc-just-row[data-id="a1"]');
  ok(/Kitchen lights off/.test(await first.textContent()) && /sam/.test(await first.textContent()) && /“turn off the kitchen lights”/.test(await first.textContent()),
    `${n}: what it did, the words, and who`);
  ok(await first.locator('button', { hasText: 'Undo' }).count() === 1 && await just.locator('.qc-just-row[data-id="a0"] button').count() === 0, `${n}: Undo only while it still can`);
  const top = await page.evaluate(() => { const j = document.querySelector('.qc-just').getBoundingClientRect().top, d = document.querySelector('.act-digest');
    return d ? j < d.getBoundingClientRect().top : true; });
  ok(top, `${n}: near the top, above What failed and why`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${n}: no sideways scroll`);
  await page.screenshot({ path: `${OUT}/quick-just-done-${n}.png` });
  await tap(first.locator('button', { hasText: 'Undo' })); await page.waitForTimeout(500);
  ok(calls.at(-1)[1].endsWith('/undo') && calls.at(-1)[2].id === 'a1', `${n}: Undo sends which one`);
  ok(/Put back/.test(await just.locator('.qc-just-note').textContent()) && await first.locator('button').count() === 0 && /undone/.test(await first.textContent()),
    `${n}: it says it was put back, and the row says undone`);
  await page.goto(`${BASE}/#/agents/bela/activity`); await page.waitForTimeout(2200);
  ok(await page.locator('.qc-just:not([hidden])').count() === 0, `${n}: not on another person's agent`);

  // Routines › Ready-made ends with two muted lines, each a sheet.
  await page.goto(`${BASE}/#/agents?section=ready-made`); await page.waitForSelector('.rc-built .rc-card', { timeout: 10000 }); await page.waitForTimeout(400);
  const lines = await page.locator('.rc-built .rc-more-line').evaluateAll((ls) => ls.map((l) => [l.className.split(' ')[1], l.firstChild.textContent, l.querySelector('.rc-count').textContent]));
  ok(JSON.stringify(lines) === JSON.stringify([['rc-heard', 'Not understood', '2'], ['rc-left', 'Left to your agent', '1']]), `${n}: “Not understood (2)” and “Left to your agent (1)” (${JSON.stringify(lines)})`);
  const last = await page.locator('.rc-built .rc-group-body').evaluate((b) => b.lastElementChild.className);
  ok(/rc-more-lines/.test(last), `${n}: at the end of the section`);
  await page.locator('.rc-group.rc-built').screenshot({ path: `${OUT}/quick-ready-made-lines-${n}.png` });
  await tap(page.locator('.rc-heard')); await page.waitForSelector('.qc-heard-sheet');
  ok(await page.locator('.qc-heard-row').count() === 2 && /3 times/.test(await page.locator('.qc-heard-sheet').textContent()), `${n}: the sheet lists what was heard, with how often`);
  await page.screenshot({ path: `${OUT}/quick-heard-sheet-${n}.png` });
  await tap(page.locator('.qc-heard-row[data-key="porch lamp"] .qc-heard-x')); await page.waitForTimeout(400);
  ok(calls.at(-1)[1].endsWith('/heard/forget') && calls.at(-1)[2].key === 'porch lamp' && await page.locator('.qc-heard-row').count() === 1, `${n}: ✕ takes one off the list`);
  await tap(page.locator('.qc-heard-row .qc-add-to')); await page.waitForTimeout(300);
  ok(await page.locator('.qc-heard-sheet .qc-pick').count() === 1 && await page.locator('.qc-heard-sheet .qc-new-from').count() === 1, `${n}: Add to… offers the commands and a new one, in the sheet`);
  await tap(page.locator('.qc-heard-sheet .qc-pick[data-id="c1"] .st-open')); await page.waitForTimeout(400);
  ok(calls.at(-1)[1] === '/api/v2/quick-commands/commands/c1/phrases' && calls.at(-1)[2].text === 'the disc lamp on', `${n}: picking one adds the words to it`);
  ok(/Nothing here now/.test(await page.locator('.qc-heard-sheet').textContent()), `${n}: and the list is empty`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  ok(await page.locator('.rc-built .rc-heard').count() === 0 && await page.locator('.rc-built .rc-left').count() === 1, `${n}: the empty line goes; the other stays`);
  await tap(page.locator('.rc-left')); await page.waitForSelector('.qc-left-sheet');
  ok(/Undone twice/.test(await page.locator('.qc-left-row[data-key="turn on counter"]').textContent()), `${n}: a phrase undone twice is left to the agent`);
  await tap(page.locator('.qc-left-row[data-key="turn on counter"] button', { hasText: 'Remove' })); await page.waitForTimeout(400);
  ok(calls.at(-1)[1].endsWith('/forget') && calls.at(-1)[2].key === 'turn on counter' && await page.locator('.qc-left-row').count() === 0, `${n}: Remove gives a phrase back to quick commands`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  ok(await page.locator('.rc-built .rc-more-lines').count() === 0, `${n}: nothing left: no lines`);
  ok(calls.every((c) => c[3] === null), `${n}: one household: no ?household= on the calls`);

  // Someone who manages two households: the calls name the one picked.
  state = { ...state, heard: [{ key: 'porch lamp', text: 'porch lamp', count: 1, first: now() - 300, last: now() - 300 }] };
  await page.unroute('**/api/v2/understood**');
  await page.route('**/api/v2/understood**', (r) => r.fulfill({ json: { ...UNDERSTOOD, household: 'household', households: [{ id: 'household', name: 'Household' }, { id: 'rivers', name: 'The Rivers' }],
    commands: state.commands, heard: state.heard, blocked: [] } }));
  await page.goto('about:blank'); await page.goto(`${BASE}/#/agents?section=ready-made`); await page.waitForSelector('.rc-heard', { timeout: 10000 });
  await tap(page.locator('.rc-heard')); await page.waitForSelector('.qc-heard-sheet');
  await tap(page.locator('.qc-clear button')); await page.waitForTimeout(400);
  ok(calls.at(-1)[1].endsWith('/heard/forget') && calls.at(-1)[3] === 'household' && !calls.at(-1)[2].key, `${n}: Clear, for the household picked (${calls.at(-1)[3]})`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  ok(!/quick command/i.test(await page.locator('.rc-page').innerText()), `${n}: the Routines page still never says “quick command”`);
  ok(errs.length === 0, `${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await page.close();
}

// Nothing done lately: no Just done card. And its 20-second check stops when Activity is left (7 Dec review of the
// old page: its poll ran on after leaving).
{
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await page.clock.install();
  let gets = 0, recent = [];
  await page.route('**/api/v2/quick-commands**', (r) => {
    if (r.request().method() === 'GET' && new URL(r.request().url()).pathname === '/api/v2/quick-commands') gets += 1;
    return r.fulfill({ json: { household: 'household', house: true, window_s: 120, recent, commands: [], heard: [], phrases: [] } });
  });
  await page.goto(`${BASE}/#/agents/gary/activity`); await page.waitForSelector('.activity-top', { timeout: 10000 }); await page.waitForTimeout(800);
  ok(await page.locator('.qc-just:not([hidden])').count() === 0, 'nothing done lately: no Just done card');
  recent = [{ id: 'b1', at: Math.floor(Date.now() / 1000), phrase: 'hall on', does: 'hall light on', who: '', agent: 'gary', undone: false, can_undo: true }];
  await page.goto('about:blank'); await page.goto(`${BASE}/#/agents/gary/activity`); await page.waitForSelector('.qc-just:not([hidden])', { timeout: 10000 });
  await page.evaluate(() => { location.hash = '#/home'; }); await page.waitForTimeout(1200);
  const before = gets;
  for (let i = 0; i < 3; i++) { await page.clock.runFor(21000); await page.waitForTimeout(200); }
  ok(await until(async () => true) && gets === before, `after leaving Activity, Just done no longer asks (${gets - before} more)`);
  await page.close();
}
await browser.close();
