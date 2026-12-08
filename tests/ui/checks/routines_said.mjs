// The builder of a routine that starts when you say something (7 Dec; gateway/ui/routines.js), at a phone (412) and a
// desktop (1440): a title saying what is made; the phrase typed in place, more ways added inline; steps added with
// their buttons and edited where they are (a wait's length, a line to say); Save only once there is a phrase and a
// complete step, in the top bar on a phone; a template that fills it and saves nothing; the rule that asking the agent
// is last, once and not after a wait, kept by greyed buttons with the reason behind ⓘ; a scene picked in a small
// sheet; leaving with changes asks first; changing a saved one. A small stand-in answers the changes as
// gateway/routines_api.py does, from serve.py's made-up routines. Screenshots: $OUT/routines-said-*.png. Honours $PORT.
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
const clone = (x) => JSON.parse(JSON.stringify(x));
// As the gateway: a step for the agent is the last one; a line to say has no links.
const refusal = (steps) => {
  const asks = steps.map((s, i) => (s.kind === 'ask_agent' ? i : -1)).filter((i) => i >= 0);
  if (asks.length && asks[0] !== steps.length - 1) return 'Asking the agent is the last step: what it answers ends the routine.';
  if (steps.some((s) => s.kind === 'say' && /http/.test(s.text))) return 'The line to say: plain words only, no links, tags or formatting.';
  return '';
};

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop', width = phone ? 412 : 1440;
  const page = await browser.newPage(phone ? { viewport: { width, height: 915 }, isMobile: true, hasTouch: true } : { viewport: { width, height: 900 } });
  const tap = (l) => (phone ? l.tap() : l.click());
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const state = clone(SEED), calls = [];
  await page.route(`**${API}**`, (r) => {
    const req = r.request(), id = new URL(req.url()).pathname.replace(API, '').replace(/^\//, ''), body = req.postData() ? JSON.parse(req.postData()) : null;
    if (req.method() === 'GET') return r.fulfill({ json: id === 'options' ? HOUSE : state });
    calls.push([req.method(), id, body]);
    const why = body && body.steps ? refusal(body.steps) : '';
    if (why) return r.fulfill({ status: 409, json: { error: 'refused', message: why } });
    if (req.method() === 'POST') return r.fulfill({ json: { ...state, id: 'anew0000001' } });
    const a = state.routines.find((x) => x.id === id);
    if (!a) return r.fulfill({ status: 404, json: { error: 'gone' } });
    Object.assign(a, body);
    return r.fulfill({ json: { ...state, id } });
  });
  const save = page.locator(phone ? '.topbar-save' : '.subpage-head .rb-save');
  const fresh = async (hash) => { await page.goto('about:blank'); await page.goto(`${BASE}/${hash}`); await page.waitForSelector('.rb-chain', { timeout: 10000 }); await page.waitForTimeout(300); };
  const sent = (pred) => calls.some(([m, id, b]) => pred(m, id, b || {}));

  // A new one: its title, the phrase first and typed in place, Save off until it could be made.
  await fresh('#/agents/gary/routines/new');
  const title = phone ? await page.locator('#screen-name').textContent() : await page.locator('.subpage-head h1').textContent();
  ok(title === 'New spoken routine', `${n}: a title saying what is made (${title})`);
  ok(await save.isVisible() && await save.isDisabled(), `${n}: Save is ${phone ? 'in the top bar' : 'at the head of the page'}, off while empty`);
  const order = await page.$$eval('.rb-body .rb-h, .rb-body .rb-label', (els) => els.map((e) => e.textContent));
  ok(order.indexOf('When I say') < order.indexOf('Then') && order.indexOf('Then') < order.indexOf('Name (optional)'), `${n}: reads as a sentence: when I say, then, the name last (${order})`);
  await page.fill('.rb-phrase', 'nap time');
  ok(await save.isDisabled(), `${n}: a phrase alone cannot be saved`);
  await tap(page.locator('.rb-add-phrase'));
  ok(await page.locator('.rb-phrase').count() === 2 && await page.evaluate(() => document.activeElement.classList.contains('rb-phrase')), `${n}: another way to say it, typed in place`);
  await page.locator('.rb-phrase').nth(1).fill('nap');
  ok(await page.locator('.rb-trigger .st-info').count() === 1 && !(await page.locator('.rb-trigger').innerText()).includes('Misheard'), `${n}: misheard wordings are behind ⓘ`);
  // The step buttons are the step kinds.
  const kinds = await page.$$eval('.rb-kind', (els) => els.map((e) => e.textContent.replace('+ ', '')));
  ok(kinds.join('|') === "Timer|Wait|Say|Scene|Lights|List|Ask Gary's agent", `${n}: the step kinds are the buttons (${kinds})`);
  await tap(page.locator('.rb-kind-wait'));
  await page.fill('.rb-step-wait .rb-num', '3'); await page.selectOption('.rb-step-wait .rb-unit', '60');
  await tap(page.locator('.rb-kind-say'));
  ok(await save.isDisabled() && await page.evaluate(() => document.activeElement.classList.contains('rb-text')), `${n}: a Say step waits for its words, typed where it is`);
  await page.locator('.rb-step-say .rb-text').fill('Wake up');
  ok(await save.isEnabled(), `${n}: Save is on once there is a phrase and a step`);
  ok(/When you say “nap time” or “nap”: wait 3 minutes, then say “Wake up”/.test(await page.locator('.rb-reads').textContent()), `${n}: what it will do, as a sentence`);
  // Asking the agent: not after a wait, with why behind ⓘ.
  ok(await page.locator('.rb-kind-ask_agent').isDisabled(), `${n}: asking the agent is greyed after a wait`);
  await tap(page.locator('.rb-add .st-info'));
  ok(/not after a timer or a wait/.test(await page.locator('.rb-add .st-more').innerText()), `${n}: and ⓘ says why`);
  await page.screenshot({ path: `${OUT}/routines-said-new-${n}.png`, fullPage: true });
  await tap(page.locator('.rb-step-wait .rb-remove'));
  ok(await page.locator('.rb-kind-ask_agent').isEnabled(), `${n}: without the wait it may ask the agent`);
  await tap(page.locator('.rb-kind-ask_agent'));
  await page.locator('.rb-step-ask_agent .rb-text').fill('what is the weather');
  ok(await page.locator('.rb-kind-wait').isDisabled() && await page.locator('.rb-kind-timer').isDisabled() && await page.locator('.rb-kind-ask_agent').isDisabled(), `${n}: then no timer, no wait, no second ask`);
  await tap(page.locator('.rb-kind-say'));
  const kindsNow = await page.$$eval('.rb-step', (els) => els.map((e) => e.className.match(/rb-step-(\w+)/g).pop()));
  ok(kindsNow.join() === 'rb-step-say,rb-step-say,rb-step-ask_agent', `${n}: a step added after goes before the agent's, which stays last (${kindsNow})`);
  ok(await page.locator('.rb-step-ask_agent .rb-up').isDisabled() && await page.locator('.rb-step[data-step="1"] .rb-down').isDisabled(), `${n}: nothing moves past the agent's step`);
  await tap(page.locator('.rb-step[data-step="1"] .rb-remove'));
  await tap(save); await page.waitForTimeout(500);
  const made = calls.filter(([m]) => m === 'POST').pop();
  ok(made && JSON.stringify(made[2]) === JSON.stringify({ name: 'Nap time', trigger: { kind: 'phrase', phrases: ['nap time', 'nap'] },
    steps: [{ kind: 'say', text: 'Wake up' }, { kind: 'ask_agent', text: 'what is the weather' }] }), `${n}: saved with its phrases and steps, named from the first phrase (${made && JSON.stringify(made[2])})`);
  ok(/#\/agents$/.test(page.url()), `${n}: then back to Routines`);

  // No templates offered as chips (7 Dec: "a bit force-fed"); one opened by its address fills it; nothing is saved.
  const before = calls.length;
  await fresh('#/agents/gary/routines/new');
  ok(await page.locator('.rb-template, .rb-templates').count() === 0, `${n}: a new routine offers no templates to pick`);
  await fresh('#/agents/gary/routines/new?t=tea');
  ok(await page.inputValue('.rb-phrase') === 'tea time' && await page.locator('.rb-step-wait').count() === 1 && await page.inputValue('.rb-step-wait .rb-num') === '3'
    && await page.inputValue('.rb-step-wait .rb-unit') === '60' && await page.inputValue('.rb-step-say .rb-text') === 'Your teas are ready', `${n}: Tea time: wait 3 minutes, then say “Your teas are ready”`);
  ok(calls.length === before && await save.isEnabled(), `${n}: nothing saved until Save`);
  await page.screenshot({ path: `${OUT}/routines-said-template-${n}.png`, fullPage: true });
  // Goodnight: its scene is to pick, in a small sheet; Save waits for it.
  await fresh('#/agents/gary/routines/new?t=goodnight');
  ok(await page.locator('.ask-panel').count() === 0 && await save.isDisabled() && /Pick a scene/.test(await page.locator('.rb-step-scene').innerText()), `${n}: Goodnight asks for its scene before it can be saved`);
  await tap(page.locator('.rb-step-scene .rb-pick')); await page.waitForSelector('#rb-scene');
  await page.selectOption('#rb-scene', 'scene.kitchen_bright'); await tap(page.locator('.form-sheet .fs-save')); await page.waitForTimeout(300);
  ok(/Bright · Kitchen/.test(await page.locator('.rb-step-scene').innerText()) && await save.isEnabled(), `${n}: the scene picked, Save on`);
  // Leaving with changes asks first.
  await tap(page.locator(phone ? '.topbar-back' : '.rb-cancel')); await page.waitForSelector('.fs-discard');
  await tap(page.locator('.fs-discard button:not([type=submit])')); await page.waitForTimeout(300);
  ok(/routines\/new/.test(page.url()) && await page.inputValue('.rb-phrase') === 'goodnight', `${n}: Keep editing keeps it`);
  await tap(page.locator(phone ? '.topbar-back' : '.subpage-back')); await page.waitForSelector('.fs-discard');
  await tap(page.locator('.fs-discard button[type=submit]')); await page.waitForTimeout(500);
  ok(/#\/agents$/.test(page.url()) && calls.length === before, `${n}: Discard leaves, nothing saved`);

  // A saved one: its name as the title, Save only once changed, a refusal shown in Logos's words.
  const [tea] = SEED.routines;
  await fresh(`#/agents/gary/routines/${tea.id}`);
  ok((phone ? await page.locator('#screen-name').textContent() : await page.locator('.subpage-head h1').textContent()) === 'Tea time' && await save.isDisabled(), `${n}: its name is the title; Save off until something changes`);
  ok(await page.locator('.rb-template').count() === 0 && await page.locator('.rb-runs').count() === 1 && await page.locator('.rb-delete').count() === 1, `${n}: no templates; its last runs and Delete`);
  await page.locator('.rb-step-say .rb-text').fill('see http://example.org');
  await tap(save); await page.waitForTimeout(400);
  ok(/no links/.test(await page.locator('.rb-msg').textContent()), `${n}: what Logos refuses is said in its words`);
  await page.locator('.rb-step-say .rb-text').fill('Tea is ready');
  await tap(save); await page.waitForTimeout(400);
  ok(sent((m, id, b) => m === 'PUT' && id === tea.id && b.steps && b.steps[1].text === 'Tea is ready' && b.steps[0].kind === 'timer' && !('by' in b.steps[0])), `${n}: the change is saved, the other step kept`);
  // 8 Dec: back on the list, the routine's card says "Saved", in view (the list used to open with nothing said).
  await page.waitForSelector('.rc-card', { timeout: 8000 }); await page.waitForTimeout(300);
  const savedAt = await page.evaluate((key) => {
    const c = [...document.querySelectorAll('.rc-card')].find((x) => x.dataset.key === key), s = c && c.querySelector('.rc-saved');
    if (!s) return null;
    const b = s.getBoundingClientRect();
    return { text: s.textContent, seen: b.height > 0 && b.top >= 0 && b.bottom <= innerHeight };
  }, `say:gary:${tea.id}`);
  ok(/#\/agents$/.test(page.url()) && savedAt && savedAt.text === 'Saved' && savedAt.seen, `${n}: after Save the list opens with "Saved" on that routine, in view (${JSON.stringify(savedAt)})`);
  await page.screenshot({ path: `${OUT}/routines-said-saved-${n}.png` });
  await page.waitForTimeout(4200);
  ok(await page.locator('.rc-saved').count() === 0, `${n}: and it goes after a few seconds`);
  ok(errs.length === 0, `${n}: no page errors ${errs.join(' | ')}`);
  await page.close();
}
await browser.close();
