// Agents › (agent) › Routines › Automations (6 Dec): what Logos does at once when a phrase is said to the agent.
// At a desktop (1440) and a phone (412): the section under the routines, one row each reading as a sentence, with its
// switch; an automation's own page (rename, phrases, steps, delete); a new one made by hand. Starts from serve.py's
// made-up automations (made by the real model); a small stand-in answers the changes as gateway/automations_api.py
// does. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const API = '/api/v2/agents/gary/automations';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const SEED = await (await fetch(`${BASE}${API}`)).json();
const clone = (x) => JSON.parse(JSON.stringify(x));
const span = (s) => (s % 60 === 0 ? `${s / 60} minute` : `${s} second`);
const words = (st) => (st.kind === 'timer' ? `${span(st.seconds)} ${st.label ? `${st.label} ` : ''}timer` : `say “${st.text}”`);
const sentence = (a) => `When someone says ${a.trigger.phrases.map((p) => `“${p}”`).join(' or ')}: ${a.steps.map(words).join(', then ')}`;

for (const phone of [false, true]) {
  const n = phone ? 'phone' : 'desktop';
  const width = phone ? 412 : 1440;
  const page = await browser.newPage(phone ? { viewport: { width, height: 915 }, isMobile: true, hasTouch: true } : { viewport: { width, height: 900 } });
  const tap = (l) => (phone ? l.tap() : l.click());
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  const state = clone(SEED);
  const calls = [];
  await page.route(`**${API}**`, (r) => {
    const req = r.request(), id = new URL(req.url()).pathname.replace(API, '').replace(/^\//, ''), body = req.postData() ? JSON.parse(req.postData()) : null;
    if (req.method() === 'GET') return r.fulfill({ json: state });
    calls.push([req.method(), id, body]);
    if (req.method() === 'POST') {
      if (body.steps.some((s) => s.kind === 'say' && /http/.test(s.text))) return r.fulfill({ status: 409, json: { error: 'refused', message: 'The line to say is plain words only: no links.' } });
      const a = { id: `anew${calls.length}`, name: body.name || 'Nap time', enabled: true, by: { kind: 'person', name: 'gary' }, at: 1, changed: 1, trigger: body.trigger, steps: body.steps, warnings: [] };
      a.sentence = sentence(a);
      state.automations.push(a);
      return r.fulfill({ json: { ...state, id: a.id } });
    }
    const a = state.automations.find((x) => x.id === id);
    if (!a) return r.fulfill({ status: 404, json: { error: 'gone' } });
    if (req.method() === 'DELETE') { state.automations = state.automations.filter((x) => x.id !== id); return r.fulfill({ json: { ...state, id } }); }
    Object.assign(a, body);
    a.sentence = sentence(a);
    return r.fulfill({ json: { ...state, id } });
  });
  const [tea, eggs] = SEED.automations;
  const fits = async (sel) => { const b = await page.locator(sel).first().boundingBox(); return b && b.x >= 0 && b.x + b.width <= width + 1; };

  // The Routines page: the routines stay, the section is under them.
  await page.goto(`${BASE}/#/agents/gary`); await page.waitForSelector('.au-row', { timeout: 10000 }); await page.waitForTimeout(400);
  ok(await page.locator('.routine', { hasText: 'Morning briefing' }).count() === 1, `${n}: the routines are still there`);
  ok((await page.locator('.au-group .st-h').textContent()) === 'Automations', `${n}: an Automations section`);
  const rb = await page.locator('.routine').first().boundingBox(), ab = await page.locator('.au-group').boundingBox();
  ok(rb && ab && ab.y > rb.y, `${n}: under the routines`);
  ok(await page.locator('.au-row').count() === 2, `${n}: one row each`);
  const teaRow = page.locator(`.au-row[data-id="${tea.id}"]`);
  ok((await teaRow.locator('.st-short').textContent()) === 'When someone says “it\'s tea time” or “tea time”: 3 minute tea timer, then say “Your teas are ready”', `${n}: a row reads as a sentence (${await teaRow.locator('.st-short').textContent()})`);
  ok(await teaRow.locator('input[role=switch]').isChecked() && !(await page.locator(`.au-row[data-id="${eggs.id}"] input[role=switch]`).isChecked()), `${n}: each has its switch, on or off`);
  ok(/also a quick command/.test(await page.locator(`.au-row[data-id="${eggs.id}"] .st-keep`).textContent()), `${n}: a phrase that is also a quick command is warned about`);
  ok(await fits('.au-group'), `${n}: the section fits the screen`);
  await page.screenshot({ path: `${OUT}/automations-list-${n}.png`, fullPage: phone });
  await teaRow.locator('.switch').click(); await page.waitForTimeout(400);
  ok(calls.some(([m, id, b]) => m === 'PUT' && id === tea.id && b.enabled === false) && /is off/.test(await page.locator('.au-msg').textContent()), `${n}: the switch turns one off and says so`);

  // Its own page: the name, the phrases, the steps, delete.
  await tap(teaRow.locator('.au-open')); await page.waitForSelector('.au-steps', { timeout: 8000 }); await page.waitForTimeout(300);
  ok((await page.locator('.au-name').textContent()) === 'Tea time' && await page.locator('.au-phrase').count() === 2 && await page.locator('.au-step').count() === 2, `${n}: its page has its name, phrases and steps`);
  ok(/1\. 3 minute tea timer/.test(await page.locator('.au-step').first().textContent()) && /does not ring/.test(await page.locator('.au-step').first().textContent()), `${n}: a timer with a step after it says it does not ring`);
  await tap(page.locator('.au-name-pick')); await page.waitForSelector('#au-name');
  await page.fill('#au-name', 'Tea'); await tap(page.locator('.au-form button[type=submit]')); await page.waitForTimeout(400);
  ok(calls.some(([m, , b]) => m === 'PUT' && b.name === 'Tea') && (await page.locator('.au-name').textContent()) === 'Tea', `${n}: renamed`);
  await tap(page.locator('.au-add-phrase-btn')); await page.waitForSelector('#au-phrase');
  await page.fill('#au-phrase', 'teatime'); await tap(page.locator('.au-form button[type=submit]')); await page.waitForTimeout(400);
  ok(await page.locator('.au-phrase').count() === 3 && calls.some(([m, , b]) => m === 'PUT' && b.trigger && b.trigger.phrases.length === 3), `${n}: a phrase added`);
  await tap(page.locator('.au-phrase[data-phrase="teatime"] button')); await page.waitForTimeout(400);
  ok(await page.locator('.au-phrase').count() === 2, `${n}: a phrase removed`);
  await tap(page.locator('.au-step-timer .au-step-edit')); await page.waitForSelector('#au-min');
  ok((await page.inputValue('#au-min')) === '3' && (await page.inputValue('#au-sec')) === '0' && (await page.inputValue('#au-label')) === 'tea', `${n}: the timer's length and label to change`);
  await page.fill('#au-min', '4'); await tap(page.locator('.au-form button[type=submit]')); await page.waitForTimeout(400);
  ok(calls.some(([m, , b]) => m === 'PUT' && b.steps && b.steps[0].seconds === 240 && b.steps[0].label === 'tea' && b.steps[1].text === 'Your teas are ready'), `${n}: the timer's length saved, the other step kept`);
  await tap(page.locator('.au-step-say .au-step-edit')); await page.waitForSelector('#au-say');
  await page.fill('#au-say', 'Tea is ready'); await tap(page.locator('.au-form button[type=submit]')); await page.waitForTimeout(400);
  ok(/say “Tea is ready”/i.test(await page.locator('.au-step-say').textContent()) && /4 minute tea timer, then say “Tea is ready”/.test(await page.locator('.au-sentence').textContent()), `${n}: the line changed, and the sentence follows`);
  ok(await fits('.au-one'), `${n}: its page fits the screen`);
  await page.screenshot({ path: `${OUT}/automations-one-${n}.png`, fullPage: phone });
  await tap(page.locator('.au-delete button')); await page.waitForSelector('.ask-panel');
  await tap(page.locator('.ask-panel button[type=submit]')); await page.waitForSelector('.au-row', { timeout: 8000 }); await page.waitForTimeout(400);
  ok(calls.some(([m, id]) => m === 'DELETE' && id === tea.id) && await page.locator('.au-row').count() === 1, `${n}: Delete asks, deletes, and goes back to Routines`);

  // A new one, by hand: nothing to make until it has a phrase and a step; a refusal is shown in its words.
  await tap(page.locator('.au-new-btn')); await page.waitForSelector('.au-create', { timeout: 8000 }); await page.waitForTimeout(300);
  ok(await page.locator('.au-create-btn').isDisabled(), `${n}: a new one cannot be made empty`);
  await tap(page.locator('.au-add-phrase-btn')); await page.waitForSelector('#au-phrase');
  await page.fill('#au-phrase', 'nap time'); await tap(page.locator('.au-form button[type=submit]')); await page.waitForTimeout(300);
  await tap(page.locator('.au-add-timer-btn')); await page.waitForSelector('#au-min');
  await page.fill('#au-min', '20'); await tap(page.locator('.au-form button[type=submit]')); await page.waitForTimeout(300);
  await tap(page.locator('.au-add-say-btn')); await page.waitForSelector('#au-say');
  await page.fill('#au-say', 'see http://example.org'); await tap(page.locator('.au-form button[type=submit]')); await page.waitForTimeout(300);
  ok(/When someone says “nap time”: 20 minute timer, then say/.test(await page.locator('.au-create').textContent()), `${n}: what it will do, as a sentence, before it is made`);
  await tap(page.locator('.au-create-btn')); await page.waitForTimeout(400);
  ok(/no links/.test(await page.locator('.au-one [role=status]').last().textContent()), `${n}: what Logos refuses is said in its words`);
  await tap(page.locator('.au-step-say .au-step-edit')); await page.waitForSelector('#au-say');
  await page.fill('#au-say', 'Wake up'); await tap(page.locator('.au-form button[type=submit]')); await page.waitForTimeout(300);
  await tap(page.locator('.au-create-btn')); await page.waitForSelector('.au-delete', { timeout: 8000 }); await page.waitForTimeout(300);
  const made = calls.filter(([m]) => m === 'POST').pop();
  ok(made && JSON.stringify(made[2]) === JSON.stringify({ trigger: { kind: 'phrase', phrases: ['nap time'] }, steps: [{ kind: 'timer', seconds: 1200 }, { kind: 'say', text: 'Wake up' }] }), `${n}: made with its phrase and steps (${made && JSON.stringify(made[2])})`);
  ok(/automations\/anew/.test(page.url()) && /Made by gary/.test(await page.locator('.au-end').textContent()), `${n}: then its own page, saying who made it`);
  await page.screenshot({ path: `${OUT}/automations-new-${n}.png`, fullPage: phone });
  ok(errs.length === 0, `${n}: no page errors ${errs.join(' | ')}`);
  await page.close();
}
await browser.close();
