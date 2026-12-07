// Quick commands of another household (7 Dec), for someone who manages two. At a desktop (1440) and a phone (412):
// the other household picked in Routines, its command's row links with ?household=; its page asks for that
// household's commands and house, a phrase added there lands in that household (not the person's own), and going back
// opens Routines with that household still picked; "New command from this" (Routines › Ready-made › Not understood)
// makes the command in that household too; a household not theirs is not loaded. Someone with one household: no
// ?household= anywhere (checks/quick_commands_edit.mjs). A small stand-in answers as gateway/fast_home_api.py does,
// one library per household. Made-up households and rooms. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const SEED = await (await fetch(`${BASE}/api/v2/quick-commands`)).json();
const HOUSE = await (await fetch(`${BASE}/api/v2/quick-commands/house`)).json();
const UNDERSTOOD = await (await fetch(`${BASE}/api/v2/understood`)).json();
const HOUSEHOLDS = [{ id: 'household', name: 'Household' }, { id: 'rivers', name: 'The Rivers' }];
const now = () => Math.floor(Date.now() / 1000);
const clone = (x) => JSON.parse(JSON.stringify(x));

for (const phone of [false, true]) {
  const n = phone ? 'phone' : 'desktop';
  const ctx = await browser.newContext(phone ? { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  const tap = (l) => (phone ? l.tap() : l.click());
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  const porch = { ...clone(SEED.commands.find((c) => c.how === 'off')), id: 'riv1', what: 'porch light', does: 'porch light · off',
    phrases: [{ key: 'porch off', phrase: 'porch off', source: 'you', uses: 0, at: now() - 600 }] };
  const libs = {
    household: { ...clone(SEED), household: 'household' },
    rivers: { ...clone(SEED), household: 'rivers', commands: [porch], heard: [{ key: 'porch lamp please', text: 'porch lamp please', count: 2, first: now() - 900, last: now() - 60 }],
      phrases: [], recent: [] },
  };
  const calls = [];
  await page.route('**/api/v2/quick-commands**', (r) => {
    const req = r.request(), url = new URL(req.url()), body = req.postData() ? JSON.parse(req.postData()) : null;
    const path = url.pathname.replace('/api/v2/quick-commands', ''), hid = url.searchParams.get('household') || 'household';
    calls.push([req.method(), path, url.searchParams.get('household'), body]);
    const lib = libs[hid];
    if (!lib) return r.fulfill({ status: 403, json: { error: 'no_household', message: "That is not your household's list." } });
    if (path === '/house') return r.fulfill({ json: HOUSE });
    if (req.method() === 'GET') return r.fulfill({ json: lib });
    if (path === '/check') return r.fulfill({ json: { key: body.text, problem: '' } });
    let m;
    if ((m = path.match(/^\/commands\/(\w+)\/phrases$/))) {
      const c = lib.commands.find((x) => x.id === m[1]);
      if (!c) return r.fulfill({ status: 404, json: { error: 'refused', message: 'That command is no longer there.' } });
      c.phrases.push({ key: body.text, phrase: body.text, source: 'you', uses: 0, at: now() });
      return r.fulfill({ json: { ...lib, id: c.id } });
    }
    if (path === '/commands') {
      const c = { ...clone(porch), id: `made${calls.length}`, what: 'bedroom light', how: 'on', does: 'bedroom light · on', action: 'on', entities: body.entities,
        phrases: body.phrases.map((t) => ({ key: t, phrase: t, source: 'you', uses: 0, at: now() })) };
      lib.commands.unshift(c);
      lib.heard = lib.heard.filter((x) => !body.phrases.includes(x.text));
      return r.fulfill({ json: { ...lib, id: c.id } });
    }
    return r.fulfill({ json: lib });
  });
  await page.route('**/api/v2/understood**', (r) => {
    const hid = new URL(r.request().url()).searchParams.get('household') || 'household';
    const lib = libs[hid] || libs.household;
    r.fulfill({ json: { ...UNDERSTOOD, household: lib.household, households: HOUSEHOLDS, commands: lib.commands, heard: lib.heard, blocked: [] } });
  });
  const row = (id) => page.locator(`.rc-say .rc-card[data-key="quick:${id}"]`);

  // Pick the other household in Routines: its commands, linked with its name.
  await page.goto(`${BASE}/#/agents?section=said`); await page.waitForSelector('.rc-household-pick', { timeout: 10000 });
  await page.selectOption('.rc-household-pick', 'rivers');
  ok(await until(async () => await row('riv1').count() === 1), `${n}: the other household picked, its command is listed`);
  const href = await row('riv1').locator('a.rc-open').getAttribute('href');
  ok(href === '#/settings/quick/riv1?household=rivers', `${n}: its row links with ?household= (${href})`);
  ok(await row(SEED.commands[0].id).count() === 0, `${n}: and not the person's own household's`);

  // Its page: that household's commands and house; a phrase added lands there.
  await tap(row('riv1').locator('a.rc-open')); await page.waitForSelector('.qc-phrase', { timeout: 8000 }); await page.waitForTimeout(400);
  ok(/porch off/.test(await page.locator('.qc-phrases').textContent()), `${n}: the page shows the other household's command`);
  const gets = calls.filter((c) => c[0] === 'GET' && (c[1] === '' || c[1] === '/house') && page.url().includes('riv1'));
  ok(gets.length >= 2 && gets.slice(-2).every((c) => c[2] === 'rivers'), `${n}: it asks for that household's commands and house`);
  const back = '#/agents?section=said&household=rivers';
  ok(await page.locator(phone ? `.topbar .topbar-back[href="${back}"]` : `.qc-back[href="${back}"]`).isVisible(), `${n}: the way back names the household`);
  await tap(page.locator('.qc-add-btn'));
  await page.locator('#qc-phrase').fill('porch lamp at night');
  await tap(page.getByRole('dialog').getByRole('button', { name: 'Add', exact: true })); await page.waitForTimeout(500);
  const add = calls.findLast((c) => c[1] === '/commands/riv1/phrases');
  ok(add && add[2] === 'rivers' && add[3].text === 'porch lamp at night', `${n}: the phrase is saved for that household`);
  ok(libs.rivers.commands[0].phrases.length === 2 && !JSON.stringify(libs.household).includes('porch lamp at night'), `${n}: it lands there, not in the person's own`);
  ok(calls.filter((c) => c[0] !== 'GET' && page.url().includes('riv1')).every((c) => c[2] === 'rivers'), `${n}: every call from the page names the household`);
  await page.screenshot({ path: `${OUT}/quick-household-command-${n}.png`, fullPage: phone });

  // Back: Routines, the other household still picked.
  await tap(page.locator(phone ? '.topbar .topbar-back' : '.qc-back')); await page.waitForSelector('.rc-household-pick', { timeout: 8000 });
  ok(await until(async () => await page.inputValue('.rc-household-pick') === 'rivers' && await row('riv1').count() === 1), `${n}: back in Routines, the household still picked`);
  ok(/porch lamp at night/.test(await row('riv1').textContent()), `${n}: and its row shows the new phrase`);

  // New command from this, from that household's Not understood.
  await page.goto(`${BASE}/#/agents?section=ready-made`); await page.waitForSelector('.rc-built .rc-heard', { timeout: 10000 });
  ok(await page.inputValue('.rc-household-pick') === 'rivers', `${n}: Ready-made opens on the household picked`);
  await tap(page.locator('.rc-built .rc-heard')); await page.waitForSelector('.qc-heard-sheet');
  ok(/porch lamp please/.test(await page.locator('.qc-heard-sheet').textContent()), `${n}: what was heard in that household`);
  await tap(page.locator('.qc-heard-row .qc-add-to')); await page.waitForTimeout(300);
  await tap(page.getByRole('dialog').locator('.qc-new-from .st-open')); await page.waitForSelector('.qc-create', { timeout: 8000 }); await page.waitForTimeout(400);
  ok(/#\/settings\/quick\/new\?/.test(page.url()) && new URL(page.url().replace('#', '')).searchParams.get('household') === 'rivers', `${n}: the new command's page names the household (${page.url().split('#')[1]})`);
  ok(/porch lamp please/.test(await page.locator('.qc-phrases').textContent()), `${n}: and starts with the words heard`);
  await tap(page.locator('.qc-lights .st-pick'));
  await tap(page.getByRole('dialog').locator('label.st-option[data-id="area.bedroom"]'));
  await tap(page.getByRole('dialog').getByRole('button', { name: 'Done' })); await page.waitForTimeout(300);
  await tap(page.locator('.qc-create-btn')); await page.waitForSelector('.qc-name', { timeout: 8000 }); await page.waitForTimeout(400);
  const made = calls.findLast((c) => c[0] === 'POST' && c[1] === '/commands');
  ok(made && made[2] === 'rivers' && made[3].phrases[0] === 'porch lamp please', `${n}: it is made in that household`);
  ok(libs.rivers.commands.length === 2 && libs.household.commands.length === SEED.commands.length, `${n}: the person's own household is untouched`);
  ok(/#\/settings\/quick\/made\d+\?household=rivers$/.test(page.url()), `${n}: its page opens, still naming the household (${page.url().split('#')[1]})`);

  // A household not theirs: nothing is loaded.
  await page.goto(`${BASE}/#/settings/quick/riv1?household=elsewhere`); await page.waitForTimeout(1500);
  ok(/could not be loaded/.test(await page.locator('.qc-one').textContent()) && await page.locator('.qc-phrase').count() === 0, `${n}: a household not theirs is not loaded`);
  ok(errs.length === 0, `${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await ctx.close();
}
await browser.close();
