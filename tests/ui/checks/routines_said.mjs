// Agents › (agent) › Routines, grouped by how a routine starts (6 Dec): "At a time" (what was there, unchanged) and
// "When you say" (a phrase, then steps Logos does at once; gateway/ui/routines.js). At a desktop (1440) and a phone
// (412): the two groups; a row reading as a sentence, with its switch; a routine's own page (rename, phrases, each
// step saying who does it, change, move, remove, add one of every kind with its picker, last runs, delete); a new one
// made by hand. Starts from serve.py's made-up routines (made by the real model); a small stand-in answers the
// changes as gateway/routines_api.py does. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const API = '/api/v2/agents/gary/routines/spoken';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const SEED = await (await fetch(`${BASE}${API}`)).json();
const HOUSE = await (await fetch(`${BASE}${API}/options`)).json();
const WHO = SEED.agent;
const clone = (x) => JSON.parse(JSON.stringify(x));
const span = (s) => (s % 60 === 0 ? `${s / 60} minute` : `${s} second`);
// As gateway/routines.py step_words, for the kinds this check makes.
const words = (st) => (st.kind === 'timer' ? `${span(st.seconds)} ${st.label ? `${st.label} ` : ''}timer`
  : st.kind === 'wait' ? `wait ${st.seconds} seconds`
    : st.kind === 'say' ? `say “${st.text}”`
      : st.kind === 'scene' ? `set ${st.name}${st.room ? ` in the ${st.room.toLowerCase()}` : ''}`
        : st.kind === 'lights' ? (st.brightness != null ? `set the ${st.what} to ${st.brightness}%` : `turn ${st.on ? 'on' : 'off'} the ${st.what}`)
          : st.kind === 'list_add' ? `add “${st.item}” to the ${st.list.toLowerCase()}`
            : `ask ${WHO}: “${st.text}” (${WHO} does this part, so it takes longer)`);
const sentence = (a) => `When you say ${a.trigger.phrases.map((p) => `“${p}”`).join(' or ')}: ${a.steps.map(words).join(', then ')}`;
// As the gateway: a step for the agent is the last one, once, and not after a timer or a wait.
const refusal = (steps) => {
  const asks = steps.map((s, i) => (s.kind === 'ask_agent' ? i : -1)).filter((i) => i >= 0);
  if (asks.length && asks[0] !== steps.length - 1) return 'Asking the agent is the last step: what it answers ends the routine.';
  if (steps.some((s) => s.kind === 'say' && /http/.test(s.text))) return 'The line to say: plain words only, no links, tags or formatting.';
  return '';
};
const kept = (steps) => steps.map((s) => ({ ...s, by: s.kind === 'ask_agent' ? 'agent' : 'logos' }));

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
    if (req.method() === 'GET') return r.fulfill({ json: id === 'options' ? HOUSE : state });
    calls.push([req.method(), id, body]);
    const why = body && body.steps ? refusal(body.steps) : '';
    if (why) return r.fulfill({ status: 409, json: { error: 'refused', message: why } });
    if (req.method() === 'POST') {
      const a = { id: `anew${calls.length}`, name: body.name || 'Nap time', enabled: true, by: { kind: 'person', name: 'gary' }, at: 1, changed: 1,
        trigger: body.trigger, steps: kept(body.steps), warnings: [], runs: [] };
      a.sentence = sentence(a);
      state.routines.push(a);
      return r.fulfill({ json: { ...state, id: a.id } });
    }
    const a = state.routines.find((x) => x.id === id);
    if (!a) return r.fulfill({ status: 404, json: { error: 'gone' } });
    if (req.method() === 'DELETE') { state.routines = state.routines.filter((x) => x.id !== id); return r.fulfill({ json: { ...state, id } }); }
    Object.assign(a, body, body.steps ? { steps: kept(body.steps) } : {});
    a.sentence = sentence(a);
    return r.fulfill({ json: { ...state, id } });
  });
  const [tea, eggs, movie] = SEED.routines;
  const fits = async (sel) => { const b = await page.locator(sel).first().boundingBox(); return b && b.x >= 0 && b.x + b.width <= width + 1; };
  const sent = (pred) => calls.some(([m, id, b]) => pred(m, id, b || {}));
  const submit = async () => { await tap(page.locator('.ro-form button[type=submit]')); await page.waitForTimeout(400); };
  const add = async (kind, field) => { await tap(page.locator('.ro-add-step-btn')); await tap(page.locator(`.ro-kind-${kind}`)); await page.waitForSelector(field); };

  // The Routines page: two groups by how a routine starts; what was there is still there, under "At a time".
  await page.goto(`${BASE}/#/agents/gary`); await page.waitForSelector('.ro-row', { timeout: 10000 }); await page.waitForTimeout(400);
  const heads = await page.$$eval('.routines .st-h, .agents-page .st-h', (els) => [...new Set(els.map((e) => e.textContent))]);
  ok(JSON.stringify(heads) === JSON.stringify(['At a time', 'When you say']), `${n}: grouped by how they start (${heads})`);
  ok(await page.locator('.routine', { hasText: 'Morning briefing' }).count() === 1 && await page.locator('.routines-fold').count() === 1, `${n}: the routines that were there are still there`);
  ok(/Done by Gary's agent/.test(await page.locator('.ro-at-a-time').textContent()), `${n}: "At a time" says who does them`);
  const at = await page.locator('.ro-at-a-time').boundingBox(), first = await page.locator('.routine').first().boundingBox(), say = await page.locator('.ro-group').boundingBox();
  // (7 Dec: on a wide window the two are side by side, "At a time" on the left; one under the other otherwise.)
  ok(at && first && say && at.y < first.y && (say.x > first.x + first.width - 1 ? at.x < say.x : first.y < say.y), `${n}: "At a time" first, then "When you say"`);
  ok(!/automation/i.test(await page.locator('.agents-page').innerText()), `${n}: they are all called routines`);
  ok(await page.locator('.ro-row').count() === 3, `${n}: one row each`);
  const teaRow = page.locator(`.ro-row[data-id="${tea.id}"]`);
  ok((await teaRow.locator('.st-short').textContent()) === 'When you say “it\'s tea time” or “tea time”: 3 minute tea timer, then say “Your teas are ready”', `${n}: a row reads as a sentence (${await teaRow.locator('.st-short').textContent()})`);
  ok(/then ask Gary's agent: “what is on tonight” \(Gary's agent does this part, so it takes longer\)/.test(await page.locator(`.ro-row[data-id="${movie.id}"] .st-short`).textContent()), `${n}: a step for the agent says so, by its name`);
  ok(await teaRow.locator('input[role=switch]').isChecked() && !(await page.locator(`.ro-row[data-id="${eggs.id}"] input[role=switch]`).isChecked()), `${n}: each has its switch, on or off`);
  ok(/also a quick command/.test(await page.locator(`.ro-row[data-id="${eggs.id}"] .st-keep`).textContent()), `${n}: a phrase that is also a quick command is warned about`);
  ok(await fits('.ro-group'), `${n}: the group fits the screen`);
  await page.screenshot({ path: `${OUT}/routines-said-list-${n}.png`, fullPage: true });
  await teaRow.locator('.switch').click(); await page.waitForTimeout(400);
  ok(sent((m, id, b) => m === 'PUT' && id === tea.id && b.enabled === false) && /is off/.test(await page.locator('.ro-msg').textContent()), `${n}: the switch turns one off and says so`);

  // One with a scene, lights and a step for the agent: who does each step, and its last runs.
  await tap(page.locator(`.ro-row[data-id="${movie.id}"] .ro-open`)); await page.waitForSelector('.ro-steps', { timeout: 8000 }); await page.waitForTimeout(300);
  const rows = await page.$$eval('.ro-step', (els) => els.map((e) => e.querySelector('.st-title').textContent));
  ok(JSON.stringify(rows) === JSON.stringify(['1. Set Relax in the lounge', '2. Turn off the kitchen light', '3. Ask Gary\'s agent: “what is on tonight”']), `${n}: its steps in order (${rows})`);
  const by = await page.$$eval('.ro-step .ro-by', (els) => els.map((e) => e.textContent));
  ok(JSON.stringify(by) === JSON.stringify(['Done by Logos.', 'Done by Logos.', 'Done by Gary\'s agent, so it takes longer.']), `${n}: each step says who does it (${by})`);
  ok(await page.locator('.ro-run').count() === 2, `${n}: its last runs`);
  const runs = await page.$$eval('.ro-run', (els) => els.map((e) => e.textContent));
  ok(/in the chat/.test(runs[0]) && /1 Scene: done · 2 Lights: done · 3 Ask Gary's agent: handed to Gary's agent/.test(runs[0]), `${n}: a run says where, and what became of each step (${runs[0]})`);
  ok(/at the speaker/.test(runs[1]) && /2 Lights: failed, the house refused it or did not answer/.test(runs[1]) && await page.locator('.ro-run-bad').count() === 1, `${n}: a step that failed says why`);
  // Moving: a step for the agent stays last (the gateway refuses, in its words); two of Logos's swap.
  await tap(page.locator('.ro-step[data-step="2"] .ro-step-up')); await page.waitForTimeout(400);
  ok(/Asking the agent is the last step/.test(await page.locator('.ro-one [role=status]').last().textContent()), `${n}: the agent's step cannot be moved from the end`);
  ok(await page.locator('.ro-step[data-step="0"] .ro-step-up').isDisabled() && await page.locator('.ro-step[data-step="2"] .ro-step-down').isDisabled(), `${n}: no up on the first, no down on the last`);
  await tap(page.locator('.ro-step[data-step="1"] .ro-step-up')); await page.waitForTimeout(400);
  ok(sent((m, id, b) => m === 'PUT' && id === movie.id && b.steps && b.steps[0].kind === 'lights' && b.steps[1].kind === 'scene' && !('by' in b.steps[0]))
    && /^1\. Turn off the kitchen light/.test(await page.locator('.ro-step').first().locator('.st-title').textContent()), `${n}: a step moved up`);
  // Adding: the kinds on offer; a scene, lights and a list item from what the house has; each goes before the agent's step.
  await tap(page.locator('.ro-add-step-btn')); await page.waitForSelector('.ro-kinds');
  const kinds = await page.$$eval('.ro-kind strong', (els) => els.map((e) => e.textContent));
  ok(JSON.stringify(kinds) === JSON.stringify(['A timer', 'A wait', 'A line to say', 'A scene', 'Lights', 'An item on a list', 'Ask Gary\'s agent']), `${n}: every kind of step on offer (${kinds})`);
  ok(await page.locator('.ro-kind-ask_agent').isDisabled() && await page.locator('.ro-kind-timer').isDisabled() && /Done by Logos/.test(await page.locator('.ro-kind-scene').textContent()), `${n}: what cannot go with a step for the agent is greyed, with why`);
  await page.screenshot({ path: `${OUT}/routines-said-kinds-${n}.png` });
  await tap(page.locator('.ro-kind-scene')); await page.waitForSelector('#ro-scene');
  const scenes = await page.$$eval('#ro-scene option', (els) => els.map((e) => e.textContent));
  ok(scenes.length === HOUSE.scenes.length && scenes.includes('Bright · Kitchen'), `${n}: the house's scenes to pick from (${scenes})`);
  await page.selectOption('#ro-scene', 'scene.kitchen_bright'); await submit();
  ok(sent((m, id, b) => m === 'PUT' && b.steps && b.steps.length === 4 && b.steps[2].scene === 'scene.kitchen_bright' && b.steps[3].kind === 'ask_agent'), `${n}: a scene added, before the agent's step`);
  await add('lights', '.ro-targets');
  ok(await page.locator('.ro-target').count() === HOUSE.targets.length, `${n}: the rooms and lights to pick from`);
  await page.locator('.ro-target', { hasText: 'Office' }).first().locator('input').check();
  await page.selectOption('#ro-does', 'level'); await page.fill('#ro-level', '40'); await submit();
  ok(sent((m, id, b) => m === 'PUT' && b.steps && b.steps.some((s) => s.kind === 'lights' && s.entities[0] === 'area.office' && s.on === true && s.brightness === 40)), `${n}: lights added, at a brightness`);
  await add('list_add', '#ro-item');
  ok((await page.$$eval('#ro-list-pick option', (els) => els.map((e) => e.textContent))).join() === 'Shopping list,To do', `${n}: the household's lists to pick from`);
  await page.fill('#ro-item', 'Popcorn'); await submit();
  ok(/Add “Popcorn” to the shopping list/.test(await page.locator('.ro-step-list_add .st-title').textContent()), `${n}: an item on a list added`);
  ok(await fits('.ro-one'), `${n}: its page fits the screen`);
  await page.screenshot({ path: `${OUT}/routines-said-one-${n}.png`, fullPage: true });

  // The tea one: rename, phrases, the timer's length, the line; delete.
  await page.goto(`${BASE}/#/agents/gary/routines/${tea.id}`); await page.waitForSelector('.ro-steps', { timeout: 8000 }); await page.waitForTimeout(300);
  ok((await page.locator('.ro-name').textContent()) === 'Tea time' && await page.locator('.ro-phrase').count() === 2 && await page.locator('.ro-step').count() === 2, `${n}: its page has its name, phrases and steps`);
  ok(/1\. 3 minute tea timer/.test(await page.locator('.ro-step').first().textContent()) && /does not ring/.test(await page.locator('.ro-step').first().textContent()), `${n}: a timer with a step after it says it does not ring`);
  ok(/has not started yet/.test(await page.locator('.ro-runs').textContent()), `${n}: no runs yet, said plainly`);
  await tap(page.locator('.ro-name-pick')); await page.waitForSelector('#ro-name');
  await page.fill('#ro-name', 'Tea'); await submit();
  ok(sent((m, id, b) => m === 'PUT' && b.name === 'Tea') && (await page.locator('.ro-name').textContent()) === 'Tea', `${n}: renamed`);
  await tap(page.locator('.ro-add-phrase-btn')); await page.waitForSelector('#ro-phrase');
  await page.fill('#ro-phrase', 'teatime'); await submit();
  ok(await page.locator('.ro-phrase').count() === 3 && sent((m, id, b) => m === 'PUT' && b.trigger && b.trigger.phrases.length === 3), `${n}: a phrase added`);
  await tap(page.locator('.ro-phrase[data-phrase="teatime"] button')); await page.waitForTimeout(400);
  ok(await page.locator('.ro-phrase').count() === 2, `${n}: a phrase removed`);
  await tap(page.locator('.ro-step-timer .ro-step-edit')); await page.waitForSelector('#ro-min');
  ok((await page.inputValue('#ro-min')) === '3' && (await page.inputValue('#ro-sec')) === '0' && (await page.inputValue('#ro-label')) === 'tea', `${n}: the timer's length and label to change`);
  await page.fill('#ro-min', '4'); await submit();
  ok(sent((m, id, b) => m === 'PUT' && b.steps && b.steps[0].seconds === 240 && b.steps[0].label === 'tea' && b.steps[1].text === 'Your teas are ready'), `${n}: the timer's length saved, the other step kept`);
  await tap(page.locator('.ro-step-say .ro-step-edit')); await page.waitForSelector('#ro-text');
  await page.fill('#ro-text', 'Tea is ready'); await submit();
  ok(/say “Tea is ready”/i.test(await page.locator('.ro-step-say').textContent()) && /4 minute tea timer, then say “Tea is ready”/.test(await page.locator('.ro-sentence').textContent()), `${n}: the line changed, and the sentence follows`);
  await tap(page.locator('.ro-step-say .ro-step-x')); await page.waitForTimeout(400);
  ok(await page.locator('.ro-step').count() === 1 && await page.locator('.ro-step-x').isDisabled(), `${n}: a step removed; the only one left cannot be`);
  await tap(page.locator('.ro-delete button')); await page.waitForSelector('.ask-panel');
  await tap(page.locator('.ask-panel button[type=submit]')); await page.waitForSelector('.ro-row', { timeout: 8000 }); await page.waitForTimeout(400);
  ok(sent((m, id) => m === 'DELETE' && id === tea.id) && await page.locator('.ro-row').count() === 2, `${n}: Delete asks, deletes, and goes back to Routines`);

  // A new one, by hand: nothing to make until it has a phrase and a step; a refusal is shown in its words.
  await tap(page.locator('.ro-col-add:visible, .ro-new-btn:visible').first()); await page.waitForSelector('.ro-create', { timeout: 8000 }); await page.waitForTimeout(300);
  ok(await page.locator('.ro-create-btn').isDisabled(), `${n}: a new one cannot be made empty`);
  await tap(page.locator('.ro-add-phrase-btn')); await page.waitForSelector('#ro-phrase');
  await page.fill('#ro-phrase', 'nap time'); await submit();
  await add('wait', '#ro-min');
  ok(await page.locator('#ro-label').count() === 0, `${n}: a wait has a length and no label`);
  await page.fill('#ro-min', '0'); await page.fill('#ro-sec', '45'); await submit();
  await add('say', '#ro-text');
  await page.fill('#ro-text', 'see http://example.org'); await submit();
  ok(/When you say “nap time”: wait 45 seconds, then say/.test(await page.locator('.ro-create').textContent()), `${n}: what it will do, as a sentence, before it is made`);
  await tap(page.locator('.ro-create-btn')); await page.waitForTimeout(400);
  ok(/no links/.test(await page.locator('.ro-one [role=status]').last().textContent()), `${n}: what Logos refuses is said in its words`);
  await tap(page.locator('.ro-step-say .ro-step-edit')); await page.waitForSelector('#ro-text');
  await page.fill('#ro-text', 'Wake up'); await submit();
  await tap(page.locator('.ro-create-btn')); await page.waitForSelector('.ro-delete', { timeout: 8000 }); await page.waitForTimeout(300);
  const made = calls.filter(([m]) => m === 'POST').pop();
  ok(made && JSON.stringify(made[2]) === JSON.stringify({ trigger: { kind: 'phrase', phrases: ['nap time'] }, steps: [{ kind: 'wait', seconds: 45 }, { kind: 'say', text: 'Wake up' }] }), `${n}: made with its phrase and steps (${made && JSON.stringify(made[2])})`);
  ok(/routines\/anew/.test(page.url()) && /Made by gary/.test(await page.locator('.ro-end').textContent()), `${n}: then its own page, saying who made it`);
  // And a step for the agent, on one without a wait: asked last, and the page says it takes longer.
  await page.goto(`${BASE}/#/agents/gary/routines/${eggs.id}`); await page.waitForSelector('.ro-steps', { timeout: 8000 }); await page.waitForTimeout(300);
  await tap(page.locator('.ro-add-step-btn')); await page.waitForSelector('.ro-kinds');
  ok(await page.locator('.ro-kind-ask_agent').isDisabled() && /not after a timer or a wait/.test(await page.locator('.ro-kind-ask_agent').textContent()), `${n}: the agent cannot be asked after a timer, and the page says so`);
  await page.screenshot({ path: `${OUT}/routines-said-new-${n}.png`, fullPage: true });
  ok(errs.length === 0, `${n}: no page errors ${errs.join(' | ')}`);
  await page.close();
}
await browser.close();
