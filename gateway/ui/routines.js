// A routine that starts when you say something (6 Dec; rebuilt 7 Dec): "tea time": wait 3 minutes, then the speaker
// says "Your teas are ready". gateway/routines.py says what one may be; gateway/routines_api.py runs them and answers
// this page. The list of every routine is routines-home.js; this is the builder, the same screen for a new one and
// for changing one (#/agents/<agent>/routines/new, or /<id>).
// 7 Dec, from the owner's phone: the old page was settings rows, each part behind an Add button and a sheet, with more
// explanation than routine. Now it reads as the sentence it makes: "When I say" and the phrase typed in place, "Then"
// and the steps as a chain, each edited where it is, a row of step buttons under them, the name last (it defaults to
// the first phrase). Nothing is saved until Save (in the top bar on a phone), and leaving with changes asks first.
// The rules the server keeps (a step for the agent is the last, once, and not after a timer or a wait) are kept here
// too, by greying the button and saying why behind ⓘ, rather than refusing after Save.
import { h, api, getJSON, loading, emptyState, ask, subpage, formSheet, discardChanges, icon, ICONS } from './util.js';
import { tip, toggle } from './setting.js';

const path = (agent) => `/api/v2/agents/${encodeURIComponent(agent)}/routines/spoken`;
export const builderHref = (agent, id = 'new', template = '') =>
  `#/agents/${encodeURIComponent(agent)}/routines/${encodeURIComponent(id)}${template ? `?t=${encodeURIComponent(template)}` : ''}`;
const LIST = '#/agents';
const plural = (n, one) => `${n} ${one}${n === 1 ? '' : 's'}`;
// What the builder keeps to until the server says (gateway/routines.py; the server checks again whatever is sent).
const LIMITS = { phrases: 8, steps: 8, name: 40, phrase: 80, say: 200, label: 40, ask: 300, item: 60, targets: 10,
  timer_min: 5, timer_max: 43200, wait_min: 5, wait_max: 3600 };
const WAITS = ['timer', 'wait'];

// Three to start from (7 Dec). Only kinds of step that exist; a scene or lights step is left for you to pick, since
// what the house has is not known here. Nothing is saved until Save.
export const TEMPLATES = [
  { key: 'tea', name: 'Tea time', phrases: ['tea time'], steps: [{ kind: 'wait', seconds: 180 }, { kind: 'say', text: 'Your teas are ready' }] },
  { key: 'goodnight', name: 'Goodnight', phrases: ['goodnight'], steps: [{ kind: 'scene' }, { kind: 'say', text: 'Goodnight, sleep well' }] },
  { key: 'leaving', name: 'Leaving the house', phrases: ['I’m leaving'], steps: [{ kind: 'lights', on: false, entities: [], names: {} }, { kind: 'say', text: 'Bye, see you later' }] },
];

// ── words ────────────────────────────────────────────────────────────────────────────────────

// A length, short: "3 min", "45 s", "1 h 30 min".
export function shortSpan(seconds) {
  const s = Number(seconds) || 0;
  return [[Math.floor(s / 3600), 'h'], [Math.floor((s % 3600) / 60), 'min'], [s % 60, 's']].filter(([n]) => n).map(([n, u]) => `${n} ${u}`).join(' ') || '0 s';
}
// A length in words, as gateway/routines.py says it: "3 minutes", "1 hour, 1 minute and 30 seconds".
function span(seconds) {
  const s = Number(seconds) || 0;
  const parts = [[Math.floor(s / 3600), 'hour'], [Math.floor((s % 3600) / 60), 'minute'], [s % 60, 'second']]
    .filter(([n]) => n).map(([n, unit]) => plural(n, unit));
  return parts.length <= 1 ? (parts[0] || '0 seconds') : `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}`;
}
const listLabel = (name) => (/\blists?$/i.test(String(name).trim()) ? `the ${String(name).trim().charAt(0).toLowerCase()}${String(name).trim().slice(1)}` : `the ${String(name).trim()} list`);
const lightsWhat = (step) => { const raw = step.what || 'the lights'; return /^(all|the) /.test(raw) ? raw : `the ${raw}`; };
// One step, short, for a card on the list: "wait 3 min", "say “Your teas are ready”", "Relax scene".
export function stepShort(step, agent = 'the agent') {
  switch (step.kind) {
    case 'timer': return `${shortSpan(step.seconds)} ${step.label ? `${step.label} ` : ''}timer`;
    case 'wait': return `wait ${shortSpan(step.seconds)}`;
    case 'say': return `say “${step.text || ''}”`;
    case 'scene': return `${step.name || 'a'} scene`;
    case 'lights': return step.brightness != null ? `${lightsWhat(step)} to ${step.brightness}%` : `${lightsWhat(step)} ${step.on ? 'on' : 'off'}`;
    case 'list_add': return `“${step.item || ''}” on ${listLabel(step.list || '')}`;
    case 'ask_agent': return `ask ${agent} “${step.text || ''}”`;
    default: return 'a step';
  }
}
// One step in a sentence (gateway/routines.py step_words): "wait 3 minutes", "set Relax in the lounge".
function stepWords(step, agent) {
  switch (step.kind) {
    case 'timer': return `a ${span(step.seconds)} ${step.label ? `${step.label} ` : ''}timer`;
    case 'wait': return `wait ${span(step.seconds)}`;
    case 'say': return `say “${step.text || '…'}”`;
    case 'scene': return step.scene ? `set ${step.name}${step.room ? ` in the ${step.room.toLowerCase()}` : ''}` : 'set a scene';
    case 'lights': return !(step.entities || []).length ? 'switch some lights'
      : step.brightness != null ? `set ${lightsWhat(step)} to ${step.brightness}%` : `turn ${step.on ? 'on' : 'off'} ${lightsWhat(step)}`;
    case 'list_add': return `add “${step.item || '…'}” to ${step.list ? listLabel(step.list) : 'a list'}`;
    case 'ask_agent': return `ask ${agent} “${step.text || '…'}”`;
    default: return 'a step';
  }
}
const phrasesOf = (a) => ((a.trigger || {}).phrases || []);
const quote = (ps) => (ps.length <= 1 ? `“${ps[0] || '…'}”` : `${ps.slice(0, -1).map((p) => `“${p}”`).join(', ')} or “${ps[ps.length - 1]}”`);
const defaultName = (phrase) => { const w = String(phrase || '').trim().replace(/[.!?]+$/, '').slice(0, LIMITS.name); return w ? w.charAt(0).toUpperCase() + w.slice(1) : ''; };
const strip = (steps) => steps.map(({ by, ...rest }) => JSON.parse(JSON.stringify(rest)));    // "by" is the server's to say
const clone = (x) => JSON.parse(JSON.stringify(x));

async function send(method, url, payload) {
  const r = await api(url, { method, body: payload }).catch(() => null);
  const out = r ? await r.json().catch(() => ({})) : {};
  return { ok: !!(r && r.ok), status: r ? r.status : 0, out };
}

// ── the builder ──────────────────────────────────────────────────────────────────────────────

export async function routineView(root, agentArg, sub) {
  let alive = true, agentName = agentArg;
  const isNew = sub === 'new';
  const id = isNew ? null : decodeURIComponent(sub || '');
  let data = null, mine = [], house = null, saving = false;
  const draft = { name: '', enabled: true, phrases: [''], steps: [] };
  let first = '';                                       // the draft as it was opened: changed is "not this"
  let fromTemplate = '';                                // ... and as the last template left it
  const snap = () => JSON.stringify(draft);
  const dirty = () => snap() !== first;
  const L = () => ({ ...LIMITS, ...((data && data.limits) || {}) });
  const who = () => (data && data.agent) || ((mine.find((a) => a.name === agentName) || {}).display_name) || agentName;

  const title = isNew ? 'New spoken routine' : 'Routine';
  const head = subpage({ title, back: LIST, backLabel: 'Routines' });
  const msg = h('p', { class: 'when rb-msg', role: 'status' });
  const body = h('div', { class: 'rb-body' }, loading('rows', 4));
  const page = h('div', { class: 'page ro-page rb-page' }, head, msg, body);
  root.replaceChildren(page);

  // Save: in the top bar on a phone, at the head of the page on a wider screen; Cancel beside it there.
  const saveTop = h('button', { type: 'button', class: 'btn small topbar-save rb-save', disabled: '' }, 'Save');
  const saveHead = h('button', { type: 'button', class: 'btn rb-save', disabled: '' }, 'Save');
  const cancel = h('button', { type: 'button', class: 'btn quiet rb-cancel' }, 'Cancel');
  head.append(h('span', { class: 'rb-head-actions' }, cancel, saveHead));
  const bar = document.querySelector('.topbar');
  if (bar) bar.insertBefore(saveTop, bar.querySelector('.topbar-bell'));
  document.documentElement.classList.add('in-builder');      // the bell steps aside for Save and the title (routines.css)
  const gone = () => { saveTop.remove(); document.documentElement.classList.remove('in-builder'); };
  for (const b of [saveTop, saveHead]) b.addEventListener('click', () => save());

  // Leaving with changes asks first (the back arrows, Cancel). Back from the phone's own gesture is not caught.
  const leave = async (e) => {
    if (e) e.preventDefault();
    if (saving || !dirty() || await discardChanges()) { first = snap(); location.hash = LIST; }
  };
  cancel.addEventListener('click', () => leave());
  const backs = [...document.querySelectorAll('.topbar .topbar-back'), head.querySelector('.subpage-back')].filter(Boolean);
  for (const b of backs) b.addEventListener('click', leave);

  // ── what is wrong, if anything ──
  const said = () => draft.phrases.map((p) => p.trim()).filter(Boolean);
  function stepProblem(s) {
    const l = L();
    if (s.kind === 'wait' && !(Number.isInteger(s.seconds) && s.seconds >= l.wait_min && s.seconds <= l.wait_max)) return `A wait is ${l.wait_min} seconds to ${plural(l.wait_max / 3600, 'hour')}.`;
    if (s.kind === 'timer' && !(Number.isInteger(s.seconds) && s.seconds >= l.timer_min && s.seconds <= l.timer_max)) return `A timer is ${l.timer_min} seconds to ${l.timer_max / 3600} hours.`;
    if ((s.kind === 'say' || s.kind === 'ask_agent') && !String(s.text || '').trim()) return s.kind === 'say' ? 'Type what it says.' : `Type what to ask ${who()}.`;
    if (s.kind === 'scene' && !s.scene) return 'Pick a scene.';
    if (s.kind === 'lights' && !(s.entities || []).length) return 'Pick the lights.';
    if (s.kind === 'list_add' && !(s.list && String(s.item || '').trim())) return 'Pick a list and type the item.';
    return '';
  }
  function problem() {
    if (!said().length) return 'Type what you say to start it.';
    if (!draft.steps.length) return 'Add at least one step.';
    const i = draft.steps.findIndex((s) => stepProblem(s));
    return i >= 0 ? `Step ${i + 1}: ${stepProblem(draft.steps[i])}` : '';
  }
  // Save is on when the routine could be made (and, for one already made, something changed).
  function refresh() {
    const why = problem();
    const may = !saving && !why && (isNew || dirty());
    for (const b of [saveTop, saveHead]) { b.disabled = !may; b.title = why || ''; b.setAttribute('aria-disabled', String(!may)); }
    const line = body.querySelector('.rb-reads');
    if (line) line.textContent = `${said().length ? `When you say ${quote(said())}` : 'When you say …'}: ${draft.steps.map((s) => stepWords(s, who())).join(', then ') || '…'}.`;
    const name = body.querySelector('#rb-name');
    if (name) name.placeholder = defaultName(said()[0]) || 'From the first phrase';
  }

  function useTemplate(t, quiet = false) {
    Object.assign(draft, { name: t.name, phrases: t.phrases.slice(), steps: clone(t.steps) });
    fromTemplate = snap();
    if (!quiet) { draw(); msg.textContent = `${t.name}: change anything, then Save.`; }
  }

  // ── the parts ──
  const field = (cls, label, input) => h('label', { class: `rb-field ${cls}` }, h('span', { class: 'rb-label' }, label), input);

  function phrasesPart() {
    const l = L();
    const rows = draft.phrases.map((p, i) => {
      const input = h('input', { type: 'text', class: 'rb-phrase', maxlength: String(l.phrase), autocomplete: 'off', spellcheck: 'false', value: p,
        placeholder: i ? 'Another way to say it' : 'tea time', 'aria-label': i ? `Another way to say it (${i + 1})` : 'What you say' });
      input.addEventListener('input', () => { draft.phrases[i] = input.value; refresh(); });
      input.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); if (draft.phrases.length < l.phrases && input.value.trim()) addPhrase(); } });
      const x = draft.phrases.length > 1 ? h('button', { type: 'button', class: 'icon-btn rb-x', 'aria-label': `Remove “${p || 'this'}”`, title: 'Remove',
        onclick: () => { draft.phrases.splice(i, 1); draw(); } }, icon(ICONS.close)) : null;
      return h('div', { class: 'rb-phrase-row' }, input, x);
    });
    const more = tip('Ways to say it', 'Say it to the agent at a speaker, or write it in its chat. Only the whole request starts it, never part of a longer sentence.',
      'If the speaker often mishears it (“tee time”), add that too: any of these starts it.');
    const add = h('button', { type: 'button', class: 'linkish rb-add-phrase', disabled: draft.phrases.length >= l.phrases ? '' : null, onclick: () => addPhrase() },
      draft.phrases.length >= l.phrases ? `At most ${l.phrases} ways` : '+ Another way to say it');
    return h('section', { class: 'rb-node rb-trigger', 'aria-label': 'When I say' },
      h('h2', { class: 'rb-h' }, 'When I say'), ...rows, h('div', { class: 'rb-row-tools' }, add, more.btn), more.more);
  }
  function addPhrase() {
    draft.phrases.push('');
    draw();
    const all = body.querySelectorAll('.rb-phrase');
    if (all.length) all[all.length - 1].focus();
  }

  // A length: a number and its unit, typed in place.
  function lengthInput(s, units) {
    const pick = units.slice().reverse().find(([, n]) => s.seconds % n === 0 && s.seconds >= n) || units[0];
    const num = h('input', { type: 'number', class: 'rb-num', min: '1', step: '1', inputmode: 'numeric', value: String(Math.round(s.seconds / pick[1])), 'aria-label': 'How long' });
    const unit = h('select', { class: 'rb-unit', 'aria-label': 'Unit' }, ...units.map(([w, n]) => h('option', { value: String(n), selected: n === pick[1] ? '' : null }, w)));
    const set = () => { s.seconds = Math.round((Number(num.value) || 0) * Number(unit.value)); refresh(); };
    num.addEventListener('input', set); unit.addEventListener('change', set);
    return h('span', { class: 'rb-len' }, num, unit);
  }
  const textInput = (s, max, placeholder, label) => {
    const input = h('input', { type: 'text', class: 'rb-text', maxlength: String(max), autocomplete: 'off', value: s.text || '', placeholder, 'aria-label': label });
    input.addEventListener('input', () => { s.text = input.value; refresh(); });
    return input;
  };
  const pickButton = (s, i, words, empty) => h('button', { type: 'button', class: `rb-pick${words ? '' : ' rb-pick-empty'}`, onclick: () => PICK[s.kind](i) },
    h('span', {}, words || empty), h('span', { class: 'rb-chev', 'aria-hidden': 'true' }, '›'));

  const KIND = { timer: 'Timer', wait: 'Wait', say: 'Say', scene: 'Scene', lights: 'Lights', list_add: 'List', ask_agent: 'Ask' };
  function stepEditor(s, i) {
    const l = L();
    switch (s.kind) {
      case 'wait': return [lengthInput(s, [['seconds', 1], ['minutes', 60]])];
      case 'timer': {
        const label = h('input', { type: 'text', class: 'rb-text rb-label-in', maxlength: String(l.label), autocomplete: 'off', value: s.label || '', placeholder: 'Label, e.g. tea (optional)', 'aria-label': 'Timer label (optional)' });
        label.addEventListener('input', () => { if (label.value.trim()) s.label = label.value.trim(); else delete s.label; refresh(); });
        return [lengthInput(s, [['seconds', 1], ['minutes', 60], ['hours', 3600]]), label];
      }
      case 'say': return [textInput(s, l.say, 'What it says', `Step ${i + 1}: what it says`)];
      case 'ask_agent': return [textInput(s, l.ask, `What to ask ${who()}`, `Step ${i + 1}: what to ask ${who()}`)];
      case 'scene': return [pickButton(s, i, s.scene ? `${s.name}${s.room ? ` · ${s.room}` : ''}` : '', 'Pick a scene')];
      case 'lights': return [pickButton(s, i, (s.entities || []).length ? stepWords(s, who()).replace(/^./, (c) => c.toUpperCase()) : '', 'Pick the lights')];
      case 'list_add': return [pickButton(s, i, s.list && s.item ? `“${s.item}” on ${listLabel(s.list)}` : '', 'Pick a list and item')];
      default: return [];
    }
  }
  const move = (i, to) => { const st = draft.steps; st.splice(to, 0, st.splice(i, 1)[0]); draw(); };
  function stepRow(s, i) {
    const n = draft.steps.length, last = n - 1, agentStep = s.kind === 'ask_agent';
    const askLast = n && draft.steps[last].kind === 'ask_agent';
    // A step for the agent stays last: it cannot go up, and nothing goes down past it.
    const upOff = i === 0 || agentStep, downOff = i === last || (askLast && i === last - 1);
    const tool = (label, glyph, off, fn, cls) => h('button', { type: 'button', class: `icon-btn rb-tool ${cls}`, 'aria-label': label, title: label, disabled: off ? '' : null, onclick: fn }, glyph);
    return h('li', { class: `rb-node rb-step rb-step-${s.kind}${agentStep ? ' rb-by-agent' : ''}`, 'data-step': String(i) },
      h('span', { class: 'rb-dot', 'aria-hidden': 'true' }, String(i + 1)),
      h('div', { class: 'rb-step-main' },
        h('span', { class: 'rb-step-kind' }, agentStep ? `Ask ${who()}` : KIND[s.kind], agentStep ? h('span', { class: 'rb-who' }, ` · ${who()} does this, so it takes longer`) : null),
        h('div', { class: 'rb-edit' }, ...stepEditor(s, i))),
      h('div', { class: 'rb-tools' },
        tool(`Move step ${i + 1} up`, '↑', upOff, () => move(i, i - 1), 'rb-up'),
        tool(`Move step ${i + 1} down`, '↓', downOff, () => move(i, i + 1), 'rb-down'),
        tool(`Remove step ${i + 1}`, icon(ICONS.close), false, () => { draft.steps.splice(i, 1); draw(); }, 'rb-remove')));
  }

  // The step buttons: each kind the server knows, greyed with the reason when it cannot be added here.
  function why(kind) {
    const st = draft.steps, l = L(), a = who();
    if (st.length >= l.steps) return `At most ${l.steps} steps.`;
    const hasAsk = st.some((s) => s.kind === 'ask_agent'), hasWait = st.some((s) => WAITS.includes(s.kind));
    if (kind === 'ask_agent' && hasAsk) return `It asks ${a} once already.`;
    if (kind === 'ask_agent' && hasWait) return `${a} can only be asked straight away, not after a timer or a wait.`;
    if (WAITS.includes(kind) && hasAsk) return `Not with a step for ${a}: it is asked straight away.`;
    const off = house && house.off && house.off[kind === 'list_add' ? 'list_add' : kind];
    if (off) return `Not possible now: ${off}.`;
    if (house && kind === 'scene' && !house.scenes.length) return `${a} has no scenes of the house to set.`;
    if (house && kind === 'lights' && !house.targets.length) return `${a} has no lights of the house to switch.`;
    if (house && kind === 'list_add' && !house.lists.length) return 'There is no household list to add to.';
    return '';
  }
  const NEW = { timer: () => ({ kind: 'timer', seconds: 180 }), wait: () => ({ kind: 'wait', seconds: 60 }), say: () => ({ kind: 'say', text: '' }),
    scene: () => ({ kind: 'scene' }), lights: () => ({ kind: 'lights', on: true, entities: [], names: {} }), list_add: () => ({ kind: 'list_add' }),
    ask_agent: () => ({ kind: 'ask_agent', text: '' }) };
  function addStep(kind) {
    const st = draft.steps, next = NEW[kind]();
    // A new step goes last, but before a step for the agent (which stays last).
    const at = st.length && st[st.length - 1].kind === 'ask_agent' && kind !== 'ask_agent' ? st.length - 1 : st.length;
    st.splice(at, 0, next);
    draw();
    const row = body.querySelector(`.rb-step[data-step="${at}"]`);
    const focus = row && row.querySelector('input');
    if (focus) focus.focus();
    else if (['scene', 'lights', 'list_add'].includes(kind)) PICK[kind](at);
  }
  function addPart() {
    const reasons = [];
    const kinds = ['timer', 'wait', 'say', 'scene', 'lights', 'list_add', 'ask_agent'].map((kind) => {
      const no = why(kind), name = kind === 'ask_agent' ? `Ask ${who()}` : KIND[kind];
      if (no) reasons.push(`${name}: ${no}`);
      return h('button', { type: 'button', class: `rb-kind rb-kind-${kind}`, disabled: no ? '' : null, title: no || null, onclick: () => addStep(kind) },
        h('span', { 'aria-hidden': 'true' }, '+ '), name);
    });
    const more = tip('Steps', 'Done in order. Logos does each one at once, except asking the agent: the agent does that, so it takes longer, and it is always the last step.',
      'A timer shows on the speaker and the next step waits for it; a wait does the same with nothing to see.', ...reasons);
    return h('section', { class: 'rb-add', 'aria-label': 'Add a step' },
      h('div', { class: 'rb-add-head' }, h('span', { class: 'rb-label' }, 'Add a step'), more.btn), more.more,
      h('div', { class: 'rb-kinds' }, ...kinds));
  }

  function agentPart() {
    // Only when there is a choice: a new routine, and more than one agent of yours to hear it.
    if (!isNew || mine.length < 2) return null;
    const pick = h('select', { id: 'rb-agent', class: 'rb-select' }, ...mine.map((a) => h('option', { value: a.name, selected: a.name === agentName ? '' : null }, a.display_name)));
    pick.addEventListener('change', async () => {
      const was = agentName;
      agentName = pick.value;
      try { await loadAgent(agentName); } catch (e) { agentName = was; pick.value = was; msg.textContent = 'That agent could not be asked just now.'; return; }
      history.replaceState(history.state, '', builderHref(agentName));
      draw();
    });
    return field('rb-agent-field', 'Heard by', pick);
  }
  function namePart() {
    const input = h('input', { id: 'rb-name', type: 'text', class: 'rb-text', maxlength: String(L().name), autocomplete: 'off', value: draft.name || '' });
    input.addEventListener('input', () => { draft.name = input.value; refresh(); });
    return field('rb-name-field', 'Name (optional)', input);
  }

  // One run: when and where, then how each step went.
  function runRow(run) {
    const d = new Date((run.at || 0) * 1000);
    const at = `${d.getDate()} ${d.toLocaleDateString('en-GB', { month: 'short' })} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
    const where = run.where === 'speaker' ? 'at the speaker' : run.where === 'chat' ? 'in the chat' : '';
    const words = { handed: `handed to ${who()}`, 'not reached': 'not reached' };
    const bad = (run.steps || []).some((s) => s.outcome === 'failed' || s.outcome === 'skipped');
    return h('li', { class: `rb-run${bad ? ' rb-run-bad' : ''}`, 'data-run': run.id },
      h('strong', {}, `${at}${where ? ` · ${where}` : ''}`),
      h('span', { class: 'when' }, (run.steps || []).map((s, i) => `${i + 1} ${s.kind === 'ask_agent' ? 'Ask' : KIND[s.kind] || 'Step'}: ${words[s.outcome] || s.outcome}${s.reason ? `, ${s.reason}` : ''}`).join(' · ')));
  }
  function savedPart() {
    if (isNew) return [];
    const a = (data.routines || []).find((x) => x.id === id) || {};
    const on = toggle({ id: 'rb-on', label: 'On', checked: draft.enabled, onChange: (v) => { draft.enabled = v; refresh(); } });
    const runs = a.runs || [];
    const del = h('button', { type: 'button', class: 'btn danger rb-delete', onclick: async () => {
      if (!await ask({ title: `Delete “${a.name}”?`, text: 'Its phrases then go to the agent as any other words. A timer it already started still finishes.', yes: 'Delete', danger: true })) return;
      del.disabled = true;
      const { ok, out } = await send('DELETE', `${path(agentName)}/${encodeURIComponent(id)}`);
      if (!ok) { msg.textContent = out.message || 'That did not work just now.'; del.disabled = false; return; }
      first = snap(); location.hash = LIST;
    } }, 'Delete routine');
    const by = a.by && a.by.kind === 'person' ? `Made by ${a.by.name}.` : `Made by ${who()}, when someone asked.`;
    return [
      h('div', { class: 'rb-on-row' }, h('label', { for: 'rb-on', class: 'rb-label' }, 'On'), h('span', { class: 'when' }, draft.enabled ? '' : `Off: its phrase goes to ${who()} as any other words.`), on),
      h('section', { class: 'rb-runs', 'aria-label': 'Last runs' }, h('h2', { class: 'rb-h' }, 'Last runs'),
        runs.length ? h('ol', { class: 'rb-run-list' }, ...runs.slice(0, 5).map(runRow)) : h('p', { class: 'when' }, 'It has not run yet.')),
      h('div', { class: 'rb-end' }, h('p', { class: 'when' }, by), del),
    ];
  }

  function draw() {
    if (!alive) return;
    const warn = isNew ? [] : (((data.routines || []).find((x) => x.id === id) || {}).warnings || []);
    body.replaceChildren(...[                                 // (replaceChildren would print a null)
      isNew ? h('section', { class: 'rb-templates', 'aria-label': 'Start from' }, h('span', { class: 'rb-label' }, 'Start from'),
        h('div', { class: 'rb-chips' }, ...TEMPLATES.map((t) => h('button', { type: 'button', class: 'act-chip rb-template', 'data-template': t.key, onclick: async () => {
          // Asked only when something typed would be lost (not when one template replaces another untouched).
          if (dirty() && snap() !== fromTemplate && !await ask({ title: `Start from ${t.name}?`, text: 'What you typed here is replaced.', yes: 'Replace' })) return;
          useTemplate(t);
        } }, t.name)))) : null,
      h('div', { class: 'rb-chain' },
        phrasesPart(),
        h('h2', { class: 'rb-h rb-then' }, 'Then'),
        draft.steps.length ? h('ol', { class: 'rb-steps' }, ...draft.steps.map(stepRow)) : h('p', { class: 'when rb-none' }, 'No steps yet: add one below.')),
      addPart(),
      ...warn.map((w) => h('p', { class: 'notice rb-warn' }, w)),
      h('p', { class: 'rb-reads', 'aria-live': 'polite' }),
      agentPart(),
      namePart(),
      ...savedPart()].filter(Boolean));
    refresh();
  }

  // ── a scene, lights or a list: picked from what the house has, in a small sheet ──
  const options = async () => {
    if (!house) house = await getJSON(`${path(agentName)}/options`).catch(() => ({ scenes: [], targets: [], lists: [], off: {} }));
    return house;
  };
  const select = (idAttr, rows, chosen) => h('select', { id: idAttr }, ...rows.map(([value, label]) => h('option', { value, selected: value === chosen ? '' : null }, label)));
  const label = (idAttr, words, el) => [h('label', { for: idAttr, class: 'field-label' }, words), el];
  function pickSheet(title, fields, ok, sheetReady) {
    formSheet({ title, body: fields, save: 'Done', ready: sheetReady, cls: 'rb-sheet', onSave: async () => {
      const out = ok();
      if (out === true) { draw(); return true; }
      return out;
    } });
  }
  function cannot(title, words) { formSheet({ title, body: [h('p', { class: 'ro-cannot' }, words)], save: 'OK', ready: () => true, onSave: async () => true }); }
  const PICK = {
    async scene(i) {
      const s = draft.steps[i], o = await options();
      if (!alive) return;
      if (!o.scenes.length) { cannot('A scene', why('scene') || `${who()} has no scenes of the house to set.`); return; }
      const pick = select('rb-scene', o.scenes.map((x) => [x.id, x.room ? `${x.name} · ${x.room}` : x.name]), s.scene || o.scenes[0].id);
      pickSheet('Scene', label('rb-scene', 'Scene', pick), () => {
        const x = o.scenes.find((y) => y.id === pick.value);
        if (!x) return 'Pick a scene.';
        draft.steps[i] = { kind: 'scene', scene: x.id, name: x.name, ...(x.room ? { room: x.room } : {}) };
        return true;
      }, () => true);
    },
    async lights(i) {
      const s = draft.steps[i], o = await options();
      if (!alive) return;
      if (!o.targets.length) { cannot('Lights', why('lights') || `${who()} has no lights of the house to switch.`); return; }
      const boxes = o.targets.map((t) => {
        const cb = h('input', { type: 'checkbox', value: t.id, checked: (s.entities || []).includes(t.id) ? '' : null });
        return [t, cb, h('label', { class: 'ro-target' }, cb, ' ', t.name, t.kind === 'room' ? h('span', { class: 'when' }, ' · room') : (t.room ? h('span', { class: 'when' }, ` · ${t.room}`) : null))];
      });
      const does = select('rb-does', [['on', 'On'], ['off', 'Off'], ['level', 'On, at a brightness']], s.brightness != null ? 'level' : s.on ? 'on' : 'off');
      const level = h('input', { id: 'rb-level', type: 'number', min: '1', max: '100', step: '1', inputmode: 'numeric', value: String(s.brightness != null ? s.brightness : 50) });
      const levelBox = h('div', { class: 'ro-level', hidden: does.value !== 'level' }, ...label('rb-level', 'Brightness (%)', level));
      does.addEventListener('change', () => { levelBox.hidden = does.value !== 'level'; });
      pickSheet('Lights', [h('fieldset', { class: 'ro-targets' }, h('legend', { class: 'field-label' }, 'Rooms and lights'), ...boxes.map((b) => b[2])),
        ...label('rb-does', 'Turn them', does), levelBox], () => {
        const picked = boxes.filter(([, cb]) => cb.checked).map(([t]) => t);
        if (!picked.length) return 'Pick at least one room or light.';
        if (picked.length > L().targets) return `At most ${L().targets} rooms and lights in one step.`;
        const b = Number(level.value);
        if (does.value === 'level' && (!Number.isInteger(b) || b < 1 || b > 100)) return 'Brightness is 1 to 100%.';
        if (does.value === 'level' && picked.some((t) => t.dimmable === false)) return 'A brightness is for lights only: a switch or a plug is just on or off.';
        draft.steps[i] = { kind: 'lights', entities: picked.map((t) => t.id), names: Object.fromEntries(picked.map((t) => [t.id, t.name])),
          what: picked.map((t) => (t.kind === 'room' ? `${t.name.toLowerCase()} lights` : t.name.toLowerCase())).join(', '),
          on: does.value !== 'off', ...(does.value === 'level' ? { brightness: b } : {}) };
        return true;
      }, () => boxes.some(([, cb]) => cb.checked));
    },
    async list_add(i) {
      const s = draft.steps[i], o = await options();
      if (!alive) return;
      if (!o.lists.length) { cannot('A list', why('list_add') || 'There is no household list to add to.'); return; }
      const pick = select('rb-list', o.lists.map((n) => [n, n]), s.list || o.lists[0]);
      const item = h('input', { id: 'rb-item', type: 'text', maxlength: String(L().item), autocomplete: 'off', value: s.item || '', placeholder: 'For example “Check the oven”' });
      pickSheet('Add to a list', [...label('rb-list', 'List (a household one)', pick), ...label('rb-item', 'Item', item)], () => {
        if (!item.value.trim()) return 'Type the item to add.';
        draft.steps[i] = { kind: 'list_add', list: pick.value, item: item.value.trim() };
        return true;
      }, () => !!item.value.trim());
    },
  };

  async function save() {
    if (saving || problem() || (!isNew && !dirty())) return;
    saving = true; refresh();
    msg.textContent = 'Saving…';
    const phrases = [...new Map(said().map((p) => [p.toLowerCase(), p])).values()];
    const payload = { name: draft.name.trim() || defaultName(phrases[0]), trigger: { kind: 'phrase', phrases }, steps: strip(draft.steps) };
    if (!isNew) payload.enabled = draft.enabled;
    const { ok, out } = await send(isNew ? 'POST' : 'PUT', isNew ? path(agentName) : `${path(agentName)}/${encodeURIComponent(id)}`, payload);
    saving = false;
    if (!ok) {
      msg.textContent = out.message || 'That did not save just now.';
      msg.scrollIntoView({ block: 'nearest' });
      refresh();
      return;
    }
    first = snap();
    location.hash = LIST;
  }

  // Loaded last: everything above is defined by then.
  async function loadAgent(name) {
    const d = await getJSON(path(name));
    data = d;
    house = null;
    getJSON(`${path(name)}/options`).then((o) => { if (alive && agentName === name) { house = o; draw(); } }).catch(() => {});
    return d;
  }
  try {
    const [agents] = await Promise.all([getJSON('/api/v2/agents').catch(() => ({ agents: [] })), loadAgent(agentName)]);
    mine = agents.agents || [];
  } catch (e) {
    body.replaceChildren(h('p', { class: 'none' }, 'This routine could not be loaded just now.'));
    return () => { alive = false; gone(); };
  }
  if (!alive) return () => {};
  if (!isNew) {
    const a = (data.routines || []).find((x) => x.id === id);
    if (!a) {
      body.replaceChildren(emptyState({ icon: 'bulb', heading: 'This routine is no longer here', text: 'It was deleted.', action: { label: 'Routines', href: LIST } }));
      gone(); saveHead.remove(); cancel.remove();
      return () => { alive = false; };
    }
    Object.assign(draft, { name: a.name, enabled: a.enabled, phrases: phrasesOf(a).slice(), steps: strip(a.steps || []) });
    const t = document.getElementById('screen-name');
    if (t) t.textContent = a.name;
    head.querySelector('h1').textContent = a.name;
    document.title = `${a.name} · Logos`;
  }
  first = snap();
  const asked = new URLSearchParams(location.hash.split('?')[1] || '').get('t');
  if (isNew && asked) { const t = TEMPLATES.find((x) => x.key === asked); if (t) useTemplate(t, true); }
  draw();

  return () => { alive = false; gone(); };
}
