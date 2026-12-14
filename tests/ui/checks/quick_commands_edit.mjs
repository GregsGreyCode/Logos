// Quick commands, edited by hand (3 Dec: "commands understand multiple wordings", and the wordings the speaker
// mishears added by hand). At a desktop (1440) and a phone (412): the commands one row each (7 Dec: in Routines › When
// you say, a command's own page still #/settings/quick/<id> and going back there); one opened, a phrase added, a phrase
// that already means something else refused with the reason, a phrase removed, the brightness changed; a new command
// made from something heard at the speaker, and something heard added to a command (7 Dec: from the "Not understood"
// sheet at the end of Routines › Ready-made); a command deleted. Starts from serve.py's made-up commands (made by the real library); a small stand-in for the
// server answers the changes as gateway/fast_home_api.py does. Generic rooms only. Honours $PORT.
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
const BUILT = '#/agents?section=said';
const clone = (x) => JSON.parse(JSON.stringify(x));
// The library's skeleton (gateway/fast_home.skeleton), enough for these words.
const skel = (t) => t.toLowerCase().replace(/[^a-z0-9 ]+/g, ' ').split(/\s+/).filter((w) => w && !['the', 'a', 'an', 'my', 'our', 'please', 'just'].includes(w))
  .map((w) => (w === 'lights' ? 'light' : w === 'lamps' ? 'lamp' : w)).join(' ');
const how = (c) => (c.action === 'off' ? 'off' : c.action === 'brightness' ? `on, ${c.brightness}%` : 'on');

for (const phone of [false, true]) {
  const n = phone ? 'phone' : 'desktop';
  const page = await browser.newPage(phone ? { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const tap = (l) => (phone ? l.tap() : l.click());
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  const state = clone(SEED);
  const calls = [];
  const relabel = (c) => { c.how = how(c); c.does = `${c.what} · ${c.how}`; };
  const owner = (key) => state.commands.find((c) => c.phrases.some((p) => p.key === key));
  const problem = (text, id) => {
    const k = skel(text);
    const o = owner(k);
    if (o) return o.id === id ? `“${text}” is already one of this command's phrases.` : `“${text}” already does something else: ${o.what} · ${o.how}.`;
    if (k === 'kitchen light off') return `“${text}” already means the kitchen lights off, without a command.`;
    return '';
  };
  const add = (c, text) => { c.phrases.push({ key: skel(text), phrase: text, source: 'you', uses: 0, at: Date.now() / 1000 }); state.heard = state.heard.filter((x) => x.key !== skel(text)); };
  await page.route('**/api/v2/quick-commands**', (r) => {
    const req = r.request(), path = new URL(req.url()).pathname.replace('/api/v2/quick-commands', ''), body = req.postData() ? JSON.parse(req.postData()) : null;
    if (req.method() === 'GET') return r.fulfill({ json: path === '/house' ? HOUSE : state });
    calls.push([req.method(), path, body]);
    // 8 Dec: words Logos understands by itself are refused with the kind they are ("understood": "lights").
    const kindOf = (why) => (/without a command/.test(why) ? { understood: 'lights' } : {});
    const no = (message, status = 409) => r.fulfill({ status, json: { error: 'refused', message, ...kindOf(message) } });
    let m;
    if (path === '/check') return r.fulfill({ json: { key: skel(body.text), problem: problem(body.text), ...kindOf(problem(body.text)) } });
    if ((m = path.match(/^\/commands\/(\w+)\/phrases$/))) {
      const c = state.commands.find((x) => x.id === m[1]);
      const why = problem(body.text, m[1]);
      if (why) return no(why);
      add(c, body.text);
      return r.fulfill({ json: { ...state, id: c.id } });
    }
    if ((m = path.match(/^\/commands\/(\w+)\/delete$/))) { state.commands = state.commands.filter((x) => x.id !== m[1]); return r.fulfill({ json: state }); }
    if ((m = path.match(/^\/commands\/(\w+)$/))) {
      const c = state.commands.find((x) => x.id === m[1]);
      Object.assign(c, { entities: body.entities, action: !body.on ? 'off' : body.brightness ? 'brightness' : 'on', brightness: body.on ? body.brightness : null });
      relabel(c);
      return r.fulfill({ json: { ...state, id: c.id } });
    }
    if (path === '/commands') {
      for (const t of body.phrases) { const why = problem(t); if (why) return no(why); }
      const t = HOUSE.targets.filter((x) => body.entities.includes(x.id));
      const c = { id: `cnew${calls.length}`, what: t.map((x) => `${x.name.toLowerCase()} light${x.lights === 1 ? '' : 's'}`).join(' and '), entities: body.entities,
        names: {}, action: !body.on ? 'off' : body.brightness ? 'brightness' : 'on', brightness: body.brightness, agent: '', source: 'you', uses: 0, at: Date.now() / 1000, phrases: [] };
      relabel(c);
      body.phrases.forEach((p) => add(c, p));
      state.commands.unshift(c);
      return r.fulfill({ json: { ...state, id: c.id } });
    }
    if (path === '/forget') { for (const c of state.commands) c.phrases = c.phrases.filter((p) => p.key !== body.key); return r.fulfill({ json: state }); }
    if (path === '/heard/forget') { state.heard = body.key ? state.heard.filter((x) => x.key !== body.key) : []; return r.fulfill({ json: state }); }
    return r.fulfill({ json: state });
  });
  // Routines › When you say lists the commands this stand-in holds.
  await page.route('**/api/v2/understood', (r) => r.fulfill({ json: { ...UNDERSTOOD, commands: state.commands, heard: state.heard,
    blocked: state.phrases.filter((p) => p.source === 'blocked') } }));
  // What the speaker heard and did not understand: a sheet from the end of Routines › Ready-made (7 Dec).
  const openHeard = async () => {
    await page.goto(`${BASE}/#/agents?section=ready-made`); await page.waitForSelector('.rc-built .rc-card', { timeout: 10000 }); await page.waitForTimeout(400);
    await tap(page.locator('.rc-built .rc-heard')); await page.waitForSelector('.qc-heard-sheet', { timeout: 8000 }); await page.waitForTimeout(300);
  };
  const quickCard = (id) => page.locator(`.rc-say .rc-card[data-key="quick:${id}"]`);
  const toRoutines = async () => { await page.goto(`${BASE}/${BUILT}`); await page.waitForSelector('.rc-say .rc-quick', { timeout: 10000 }); await page.waitForTimeout(400); for (let i = 0; i < 4 && await page.locator('.rc-showall').count(); i++) { await page.locator('.rc-showall').first().click(); await page.waitForTimeout(150); } };
  const desk = SEED.commands.find((c) => c.phrases.length === 5);
  const lounge = SEED.commands.find((c) => c.how === 'off');
  const status = () => page.locator('.settings-body [role="status"].when').last().textContent();

  // The list (Routines › When you say): each command one card, what it does and its other phrases.
  await toRoutines();
  const rows = page.locator('.rc-say .rc-quick');
  ok(await rows.count() === SEED.commands.length, `${n}: the commands are listed, one card each (${await rows.count()})`);
  const deskRow = quickCard(desk.id);
  ok(/Office lights on, 80%/.test(await deskRow.textContent()) && /“the disk lights on” \(\+4 more\)/.test(await deskRow.textContent()), `${n}: a row says its phrases and what it does`);
  const oneLine = await rows.evaluateAll((rs) => rs.every((r) => r.querySelector('.rc-name').getBoundingClientRect().height < 30));
  ok(oneLine, `${n}: each command's title is one line`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${n}: no sideways scroll on Routines`);
  await page.locator('.rc-group.rc-say').screenshot({ path: `${OUT}/quick-edit-list-${n}.png` });
  // Routines › Ready-made ends with what the speaker heard (7 Dec; Settings › Quick commands had it).
  await openHeard();
  ok(await page.locator('.qc-heard .qc-heard-row').count() === SEED.heard.length && /3 times/.test(await page.locator('.qc-heard').textContent()),
    `${n}: what the speaker heard and did not understand, with how often`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${n}: no sideways scroll`);
  await page.screenshot({ path: `${OUT}/quick-edit-heard-${n}.png` });
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);

  // One command: its phrases, what it does.
  await toRoutines();
  await tap(deskRow.locator('.rc-open')); await page.waitForSelector('.qc-phrase', { timeout: 8000 }); await page.waitForTimeout(400);
  ok(page.url().endsWith(`#/settings/quick/${desk.id}`), `${n}: the card opens the command's page`);
  ok(await page.locator('.qc-phrases .qc-phrase').count() === 5 && /the disk lights on/.test(await page.locator('.qc-phrases').textContent()), `${n}: its phrases, the misheard one too`);
  ok(/Office/.test(await page.locator('.qc-lights .st-pick').textContent()) && await page.locator('#qc-cmd-on').isChecked(), `${n}: what it does: the lights, on`);
  if (phone) ok(await page.locator(`.topbar .topbar-back[href="${BUILT}"]`).isVisible(), `${n}: a back arrow to Routines`);
  else ok(await page.locator(`.qc-back[href="${BUILT}"]`).isVisible(), `${n}: a way back to all the commands, in Routines`);
  await page.screenshot({ path: `${OUT}/quick-edit-command-${n}.png`, fullPage: phone });

  // Add a phrase.
  await tap(page.locator('.qc-add-btn'));
  await page.locator('#qc-phrase').fill('the desk lamps on');
  await tap(page.getByRole('dialog').getByRole('button', { name: 'Add', exact: true })); await page.waitForTimeout(500);
  ok(calls.at(-1)[1] === `/commands/${desk.id}/phrases` && calls.at(-1)[2].text === 'the desk lamps on', `${n}: Add sends the phrase`);
  ok(await page.locator('.qc-phrases .qc-phrase').count() === 6 && await page.getByRole('dialog').count() === 0, `${n}: the phrase is added, the sheet closes`);
  // One that means something else already: refused, and it says which.
  await tap(page.locator('.qc-add-btn'));
  await page.locator('#qc-phrase').fill('lounge to sleep');
  await tap(page.getByRole('dialog').getByRole('button', { name: 'Add', exact: true })); await page.waitForTimeout(500);
  const why = await page.locator('.qc-problem').textContent();
  ok(/already does something else/.test(why) && /lounge lights · off/.test(why), `${n}: a phrase another command has is refused, saying which (${why})`);
  ok(await page.locator('.qc-phrases .qc-phrase').count() === 6, `${n}: and nothing is added`);
  ok(await page.locator('.qc-known').isHidden(), `${n}: another command's phrase lists nothing more`);
  // 8 Dec: words Logos already understands by itself are refused too, and the sheet lists what that kind understands.
  await page.locator('#qc-phrase').fill('kitchen light off');
  await tap(page.getByRole('dialog').getByRole('button', { name: 'Add', exact: true })); await page.waitForTimeout(700);
  ok(/already means the kitchen lights off/.test(await page.locator('.qc-problem').textContent()), `${n}: words understood already are refused, saying what they mean`);
  const known = await page.locator('.qc-known').innerText().catch(() => '');
  ok(/Lights: understood already/.test(known) && /turn off \{light\}/.test(known) && /dim \{light\}/.test(known) && await page.locator('.qc-known .bi-sentences li').count() === 6,
    `${n}: and the sheet lists what Lights understands (${known.replace(/\n/g, ' | ')})`);
  await page.screenshot({ path: `${OUT}/quick-known-${n}.png` });
  ok(await page.locator('.qc-phrases .qc-phrase').count() === 6, `${n}: nothing is added by it`);
  await tap(page.getByRole('dialog').getByRole('button', { name: 'Cancel' })); await page.waitForTimeout(300);
  // Remove one.
  await tap(page.locator('.qc-phrase[data-key="work mode"] button', { hasText: 'Remove' })); await page.waitForTimeout(500);
  ok(calls.at(-1)[1] === '/forget' && calls.at(-1)[2].key === 'work mode' && await page.locator('.qc-phrase[data-key="work mode"]').count() === 0, `${n}: Remove takes a phrase off`);
  // The brightness: a dropdown on a desktop, a sheet on a phone.
  if (phone) {
    await tap(page.locator('.qc-bright .st-pick'));
    await tap(page.getByRole('dialog').locator('label.st-option', { hasText: '60%' }));
  } else {
    await page.locator('.qc-bright select').selectOption('60');
  }
  await page.waitForTimeout(600);
  ok(calls.at(-1)[0] === 'PUT' && calls.at(-1)[2].brightness === 60 && calls.at(-1)[2].on === true && calls.at(-1)[2].entities.length === desk.entities.length,
    `${n}: the brightness is saved with what else it does`);
  ok(/on, 60%/.test(await page.locator('.qc-name').textContent()) && /60%/.test(await status()), `${n}: the page says the new brightness`);
  // 8 Dec: what was saved is said in view, wherever the page is scrolled to (it was the page's last line).
  const inView = () => page.evaluate(() => {
    const e = document.querySelector('.qc-msg'), b = e.getBoundingClientRect(), bar = document.querySelector('.tabbar');
    const floor = bar && getComputedStyle(bar).display !== 'none' && getComputedStyle(bar).position === 'fixed' ? bar.getBoundingClientRect().top : innerHeight;
    return !!e.textContent && b.height > 0 && b.top >= 0 && b.bottom <= floor && b.left >= 0 && b.right <= innerWidth;
  });
  await page.evaluate(() => window.scrollTo(0, 0)); await page.waitForTimeout(100);
  ok(await inView(), `${n}: "Saved" is in view with the page at its top`);
  await page.screenshot({ path: `${OUT}/quick-saved-${n}.png` });

  // Back to the list: the change shows. Then something heard, made a new command.
  await toRoutines();
  ok(/Office lights on, 60%/.test(await quickCard(desk.id).textContent()) && /\+\d/.test(await quickCard(desk.id).textContent()),
    `${n}: the list shows the change (${(await quickCard(desk.id).textContent()).slice(0,140)})`);
  await openHeard();
  const disc = page.locator('.qc-heard-row', { hasText: 'turn on the disc lamp' });
  await tap(disc.locator('.qc-add-to')); await page.waitForTimeout(300);
  ok(await page.getByRole('dialog').locator('.qc-pick').count() === state.commands.length, `${n}: Add to… offers the commands, in the same sheet`);
  await tap(page.getByRole('dialog').locator('.qc-new-from .st-open')); await page.waitForSelector('.qc-create', { timeout: 8000 }); await page.waitForTimeout(400);
  // (7 Dec: the words in the address; one household, so no ?household=.)
  ok(page.url().endsWith('#/settings/quick/new?phrase=turn%20on%20the%20disc%20lamp') && /turn on the disc lamp/.test(await page.locator('.qc-phrases').textContent()),
    `${n}: New command from this starts with the words heard (${page.url().split('#')[1]})`);
  ok(await page.locator('.qc-create-btn').isDisabled(), `${n}: it cannot be made before the lights are picked`);
  await tap(page.locator('.qc-lights .st-pick')); await page.waitForTimeout(300);
  // 8 Dec: Done is in view before any scrolling, however long the list (it was under the list), and waits for a pick.
  const doneAt = await page.evaluate(() => {
    const b = document.querySelector('.qc-lights-sheet .fs-save').getBoundingClientRect(), l = document.querySelector('.qc-lights-sheet .fs-body');
    return { seen: b.top >= 0 && b.bottom <= innerHeight && b.height > 0, scrolls: getComputedStyle(l).overflowY === 'auto' };
  });
  ok(doneAt.seen && doneAt.scrolls && await page.locator('.qc-lights-sheet .fs-save').isDisabled(), `${n}: the lights sheet's Done is in view, the list scrolling under it, off until one is picked`);
  await tap(page.getByRole('dialog').locator('label.st-option[data-id="area.bedroom"]'));
  await page.screenshot({ path: `${OUT}/quick-lights-${n}.png` });
  await tap(page.getByRole('dialog').getByRole('button', { name: 'Done' })); await page.waitForTimeout(300);
  ok(/Bedroom/.test(await page.locator('.qc-lights .st-pick').textContent()) && !(await page.locator('.qc-create-btn').isDisabled()), `${n}: the lights picked, it can be made`);
  await tap(page.locator('.qc-create-btn')); await page.waitForSelector('.qc-name', { timeout: 8000 }); await page.waitForTimeout(400);
  const made = calls.find((c) => c[0] === 'POST' && c[1] === '/commands');
  ok(made && made[2].phrases[0] === 'turn on the disc lamp' && made[2].entities[0] === 'area.bedroom' && made[2].on === true, `${n}: it is made with the words heard and the lights picked`);
  ok(/#\/settings\/quick\/cnew/.test(page.url()) && /Bedroom light · on/.test(await page.locator('.qc-name').textContent()), `${n}: and its page opens`);
  ok(/^Made: it is done at once from now on\.$/.test(await page.locator('.qc-msg').textContent()) && await inView(), `${n}: which says it was made, in view`);
  await page.screenshot({ path: `${OUT}/quick-made-${n}.png` });

  // Something heard, added to a command there is.
  await openHeard();
  ok(await page.locator('.qc-heard-row', { hasText: 'disc lamp' }).count() === 0, `${n}: made a phrase, it leaves the heard list`);
  await tap(page.locator('.qc-heard-row', { hasText: 'lounch lights off' }).locator('.qc-add-to')); await page.waitForTimeout(300);
  await tap(page.getByRole('dialog').locator(`.qc-pick[data-id="${lounge.id}"] .st-open`)); await page.waitForTimeout(500);
  ok(calls.at(-1)[1] === `/commands/${lounge.id}/phrases` && calls.at(-1)[2].text === 'lounch lights off', `${n}: Add to… adds it to the command picked`);
  ok(/now does lounge lights · off/.test(await page.locator('.qc-heard-sheet ~ [role="status"], .pick-body [role="status"]').last().textContent())
    && await page.locator('.qc-heard-row').count() === 0, `${n}: it says so, and leaves the heard list`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  ok(await page.locator('.rc-built .rc-heard').count() === 0, `${n}: with nothing heard, Ready-made has no "Not understood" line`);
  await toRoutines();
  // (7 Dec: a row shows two phrases and how many more; the search finds every one.)
  ok(/\+\d/.test(await quickCard(lounge.id).locator('.rc-line').textContent()), `${n}: the list counts it`);
  await page.fill('.rc-search', 'lounch'); await page.waitForTimeout(300);
  ok(await quickCard(lounge.id).count() === 1 && await page.locator('.rc-card').count() === 1, `${n}: the list shows it, found by the search`);
  await page.fill('.rc-search', ''); await page.waitForTimeout(200);

  // Delete the new command: red, last, asked first.
  const made_id = state.commands[0].id;
  await page.goto(`${BASE}/#/settings/quick/${made_id}`); await page.waitForSelector('.qc-delete', { timeout: 8000 }); await page.waitForTimeout(300);
  const last = await page.evaluate(() => { const rs = [...document.querySelectorAll('.qc-one .st-row')]; return rs.at(-1).classList.contains('qc-delete'); });
  ok(last && /st-danger/.test(await page.locator('.qc-delete button').getAttribute('class')), `${n}: Delete command is red, and last`);
  await tap(page.locator('.qc-delete button'));
  await tap(page.getByRole('dialog').getByRole('button', { name: 'Delete' }));
  ok(await until(() => calls.at(-1)[1] === `/commands/${made_id}/delete` && page.url().endsWith(BUILT)), `${n}: Delete removes it and goes back to the list`);
  ok(await until(async () => await page.locator('.rc-say .rc-quick').count() > 0 && await quickCard(made_id).count() === 0), `${n}: it is gone from the list`);
  ok(errs.length === 0, `${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await page.close();
}
await browser.close();
