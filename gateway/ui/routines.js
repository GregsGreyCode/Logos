// Routines that start when you say something (6 Dec): "it's tea time": a 3 minute timer, then the speaker says "Your
// teas are ready"; "movie time": a scene, the lamp off, then the agent is asked something. gateway/routines.py says
// what one may be; gateway/routines_api.py runs them and answers this page.
// A routine is what starts it, then steps, each done by Logos or by the agent. The Routines page (agents.js) groups
// them by how they start: "At a time" (the briefing, the digest, the agent's scheduled jobs: there before, unchanged)
// and "When you say" (these: whenYouSay below), one row each, reading as a sentence, with its switch. Each has a page
// of its own (#/agents/<agent>/routines/<id>, or /new) to rename it, add and remove phrases, add, change, reorder and
// remove steps, see its last runs, delete it, or make one by hand.
// The same rows as every Settings page (setting.js): one line each, a switch, a value with ›, or a small button.
import { h, api, getJSON, loading, emptyState, sheet, ask } from './util.js';
import { setRow, group, button, actionRow, valueButton, toggle, intro, blocks } from './setting.js';

const path = (agent) => `/api/v2/agents/${encodeURIComponent(agent)}/routines/spoken`;
const href = (agent, id = '') => `#/agents/${encodeURIComponent(agent)}/routines${id ? `/${encodeURIComponent(id)}` : ''}`;
const plural = (n, one) => `${n} ${one}${n === 1 ? '' : 's'}`;
// What the forms keep to until the server says (gateway/routines.py; the server checks again whatever is sent).
const LIMITS = { phrases: 8, steps: 8, name: 40, phrase: 80, say: 200, label: 40, ask: 300, item: 60, targets: 10,
  timer_min: 5, timer_max: 43200, wait_min: 5, wait_max: 3600 };
// The kinds of step, in the order "Add a step" offers them: what each is called, and one line of what it does.
const KINDS = [
  ['timer', 'A timer', 'It shows on the speaker; what follows waits for it.'],
  ['wait', 'A wait', 'A pause with nothing to see, then the next step.'],
  ['say', 'A line to say', 'Said on the speaker that heard the phrase.'],
  ['scene', 'A scene', 'One of the house’s scenes.'],
  ['lights', 'Lights', 'Rooms or lights on, off or to a brightness.'],
  ['list_add', 'An item on a list', 'One fixed item on a household list.'],
  ['ask_agent', 'Ask the agent', 'A request for the agent. It takes longer, and is the last step.'],
];
const KIND_NAME = { timer: 'Timer', wait: 'Wait', say: 'Say', scene: 'Scene', lights: 'Lights', list_add: 'List', ask_agent: 'Ask' };

async function send(method, url, payload) {
  const r = await api(url, { method, body: payload }).catch(() => null);
  const out = r ? await r.json().catch(() => ({})) : {};
  return { ok: !!(r && r.ok), status: r ? r.status : 0, out };
}

// A length in words, as gateway/routines.py says it: "3 minutes", "1 hour, 1 minute and 30 seconds".
function span(seconds) {
  const s = Number(seconds) || 0;
  const parts = [[Math.floor(s / 3600), 'hour'], [Math.floor((s % 3600) / 60), 'minute'], [s % 60, 'second']]
    .filter(([n]) => n).map(([n, unit]) => plural(n, unit));
  return parts.length <= 1 ? (parts[0] || '0 seconds') : `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}`;
}
const listLabel = (name) => (/\blists?$/i.test(name.trim()) ? `the ${name.trim().charAt(0).toLowerCase()}${name.trim().slice(1)}` : `the ${name.trim()} list`);
// One step in words (gateway/routines.py step_words): "3 minute tea timer", "set Cinema in the lounge".
function stepWords(step, agent = 'the agent') {
  if (step.kind === 'timer') {
    const s = Number(step.seconds) || 0, label = step.label ? `${step.label} ` : '';
    const unit = s % 3600 === 0 ? `${s / 3600} hour` : s % 60 === 0 && s < 7200 ? `${s / 60} minute` : s < 120 ? `${s} second` : '';
    return unit ? `${unit} ${label}timer` : `${label}timer of ${span(s)}`;
  }
  if (step.kind === 'wait') return `wait ${span(step.seconds)}`;
  if (step.kind === 'say') return `say “${step.text || ''}”`;
  if (step.kind === 'scene') return `set ${step.name || 'a scene'}${step.room ? ` in the ${step.room.toLowerCase()}` : ''}`;
  if (step.kind === 'lights') {
    const raw = step.what || 'the lights', what = /^(all|the) /.test(raw) ? raw : `the ${raw}`;
    return step.brightness != null ? `set ${what} to ${step.brightness}%` : `turn ${step.on ? 'on' : 'off'} ${what}`;
  }
  if (step.kind === 'list_add') return `add “${step.item || ''}” to ${listLabel(step.list || '')}`;
  if (step.kind === 'ask_agent') return `ask ${agent}: “${step.text || ''}” (${agent} does this part, so it takes longer)`;
  return 'a step';
}
function sentence(a, agent) {
  const ps = ((a.trigger || {}).phrases || []).map((p) => `“${p}”`);
  const said = ps.length <= 1 ? (ps[0] || '…') : `${ps.slice(0, -1).join(', ')} or ${ps[ps.length - 1]}`;
  return `When you say ${said}: ${(a.steps || []).map((s) => stepWords(s, agent)).join(', then ') || '…'}`;
}
const madeBy = (a, agentName) => (a.by && a.by.kind === 'person' ? `Made by ${a.by.name}.` : `Made by ${agentName}, when someone asked.`);
const byAgent = (step) => step.kind === 'ask_agent';
const strip = (steps) => steps.map(({ by, ...rest }) => rest);      // "by" is the server's to say, never sent back

// ── the "When you say" group on the Routines page ────────────────────────────────────────────

export function whenYouSay(agent) {
  const list = h('div', { class: 'rows ro-list' }, loading('rows', 1));
  const msg = h('p', { class: 'when ro-msg', role: 'status' });
  const sec = group('When you say', { list, cls: 'ro-group', after: msg,
    note: `Started by a phrase said to ${agent.display_name}, at the speaker or in its chat. Logos does the steps at once; a step for ${agent.display_name} says so.` });

  function row(a) {
    const id = `ro-on-${a.id}`;
    const sw = toggle({ id, label: `${a.name}: on or off`, checked: a.enabled, onChange: async (on, e) => {
      e.target.disabled = true;
      msg.textContent = 'Saving…';
      const { ok, out } = await send('PUT', `${path(agent.name)}/${encodeURIComponent(a.id)}`, { enabled: on });
      e.target.disabled = false;
      if (!ok) { e.target.checked = !on; msg.textContent = out.message || 'That did not save just now.'; return; }
      msg.textContent = on ? `“${a.name}” is on.` : `“${a.name}” is off: its phrase goes to ${agent.display_name} as any other words.`;
      draw(out.routines || []);
    } });
    return setRow({ title: a.name, short: a.sentence || sentence(a, agent.display_name), keep: a.warnings || [], labelFor: id,
      cls: `ro-row${a.enabled ? '' : ' ro-off'}`, attrs: { 'data-id': a.id },
      control: h('span', { class: 'qc-btns' },
        h('a', { class: 'btn quiet small st-btn ro-open', href: href(agent.name, a.id), 'aria-label': `Change “${a.name}”` }, 'Change'), sw) });
  }

  function draw(items) {
    list.replaceChildren(...items.map(row),
      actionRow({ title: 'New routine', short: 'A phrase, then what happens: a timer, a scene, a line said…', label: 'New', cls: 'ro-new', btnCls: 'ro-new-btn',
        btnAttrs: { 'aria-label': 'New routine that starts when you say something' }, onClick: () => { location.hash = href(agent.name, 'new'); } }));
  }

  getJSON(path(agent.name)).then((d) => draw(d.routines || []))
    .catch(() => list.replaceChildren(h('p', { class: 'none' }, 'These routines could not be loaded just now.')));
  return sec;
}

// ── one routine (or a new one) ───────────────────────────────────────────────────────────────

export async function routineView(root, agentName, sub) {
  let alive = true, close = null, data = null, agent = null, house = null;
  const isNew = sub === 'new';
  const id = isNew ? null : decodeURIComponent(sub || '');
  // A new one's parts, kept here until it is made.
  const draft = { name: '', enabled: true, trigger: { kind: 'phrase', phrases: [] }, steps: [] };
  const msg = h('p', { class: 'when', role: 'status' });
  const box = blocks({ cls: 'ro-one' }, loading('rows', 4));
  const back = h('a', { href: `#/agents/${encodeURIComponent(agentName)}`, class: 'st-back ro-back' }, '‹ Routines');
  root.replaceChildren(h('div', { class: 'page ro-page' }, back, box));

  const limits = () => ({ ...LIMITS, ...((data && data.limits) || {}) });
  const cur = () => (isNew ? draft : (data.routines || []).find((a) => a.id === id));
  const agentLabel = () => (data && data.agent) || (agent && agent.display_name) || agentName;
  // The scenes, rooms and lights, and lists a step may name (asked once, when a step that needs them is opened).
  const options = async () => {
    if (!house) house = await getJSON(`${path(agentName)}/options`).catch(() => ({ scenes: [], targets: [], lists: [], off: {} }));
    return house;
  };

  try {
    const [agents, d] = await Promise.all([getJSON('/api/v2/agents').catch(() => ({ agents: [] })), getJSON(path(agentName))]);
    agent = (agents.agents || []).find((a) => a.name === agentName) || null;
    data = d;
  } catch (e) {
    box.replaceChildren(h('p', { class: 'none' }, 'This routine could not be loaded just now.'));
    return () => { alive = false; };
  }
  if (alive) draw();

  // Save one part: a new one keeps it in the draft; a saved one sends just that part.
  async function save(part, done) {
    if (isNew) { Object.assign(draft, part); draw(); msg.textContent = ''; return true; }
    msg.textContent = 'Saving…';
    const { ok, out } = await send('PUT', `${path(agentName)}/${encodeURIComponent(id)}`, part.steps ? { ...part, steps: strip(part.steps) } : part);
    if (!ok) { msg.textContent = out.message || 'That did not save just now.'; draw(); return false; }
    data = out;
    draw();
    msg.textContent = done || 'Saved.';
    return true;
  }
  // A step put in its place: a changed one where it was; a new one last, but before a step for the agent (which
  // stays last).
  function withStep(a, index, next) {
    if (index != null) return a.steps.map((s, i) => (i === index ? next : s));
    const end = a.steps.length && byAgent(a.steps[a.steps.length - 1]) && !byAgent(next) ? a.steps.length - 1 : a.steps.length;
    return [...a.steps.slice(0, end), next, ...a.steps.slice(end)];
  }
  const saveStep = async (index, next, done) => (await save({ steps: withStep(cur(), index, next) }, done)) || msg.textContent;

  // One sheet at a time: opening one closes the one before it (the kinds of step, then that kind's form).
  function open(title, body) {
    const before = close;
    close = null;
    if (before) before();
    const mine = sheet({ title, onClose: () => { if (close === mine) close = null; }, body });
    close = mine;
  }

  // A small form in a sheet: fields, a note for what is wrong, Save and Cancel. `onSave` returns true (close) or
  // the words to show.
  function form(title, fields, onSave, saveLabel = 'Save') {
    const note = h('p', { class: 'when ro-problem', role: 'status' });
    const f = h('form', { class: 'settings-form st-form ro-form', 'aria-label': title, onsubmit: async (e) => {
      e.preventDefault();
      note.textContent = 'Saving…';
      const out = await onSave();
      if (out === true) { if (close) close(); return; }
      note.textContent = out || 'That did not save just now.';
    } }, ...fields,
    h('div', { class: 'row' }, h('button', { type: 'submit', class: 'btn' }, saveLabel),
      h('button', { type: 'button', class: 'btn quiet', onclick: () => { if (close) close(); } }, 'Cancel')));
    open(title, [f, note]);
    const first = f.querySelector('input, textarea, select');
    setTimeout(() => first && first.focus(), 0);
  }
  const field = (idAttr, label, input, hint = '') => [h('label', { for: idAttr, class: 'field-label' }, label), input,
    hint ? h('p', { class: 'when' }, hint) : null].filter(Boolean);
  const select = (idAttr, rows, chosen) => h('select', { id: idAttr },
    ...rows.map(([value, label]) => h('option', { value, selected: value === chosen ? '' : null }, label)));
  // Nothing to pick from: say why, in a sheet of its own.
  function cannot(title, why) {
    open(title, [h('p', { class: 'ro-cannot' }, why),
      h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn', onclick: () => { if (close) close(); } }, 'OK'))]);
  }
  const whyNot = (opts, kind, none) => (opts.off && opts.off[kind] ? `Not possible now: ${opts.off[kind]}.` : none);

  function editName() {
    const a = cur();
    const input = h('input', { id: 'ro-name', type: 'text', maxlength: limits().name, autocomplete: 'off', value: a.name || '' });
    form('Name', field('ro-name', 'Name', input, 'How it is called on this page, for example “Tea time”.'), async () => {
      const name = input.value.trim();
      if (!name) return 'Give it a name.';
      return (await save({ name }, 'Saved: its name.')) || msg.textContent;
    });
  }

  function addPhrase() {
    const a = cur();
    const input = h('input', { id: 'ro-phrase', type: 'text', maxlength: limits().phrase, autocomplete: 'off', spellcheck: 'false',
      placeholder: 'As it is said, for example “it’s tea time”' });
    form('Add a phrase', field('ro-phrase', 'Phrase', input, 'Only the whole request starts it, never part of a longer sentence. Add the ways the speaker mishears it too.'), async () => {
      const text = input.value.trim();
      if (!text) return 'Type what is said to start it.';
      const have = a.trigger.phrases;
      if (have.some((p) => p.trim().toLowerCase() === text.toLowerCase())) return `“${text}” is one of its phrases already.`;
      return (await save({ trigger: { kind: 'phrase', phrases: [...have, text] } }, `Added “${text}”.`)) || msg.textContent;
    }, 'Add');
  }

  // A timer or a wait: its length as minutes and seconds (a timer: a short label too).
  function editLength(kind, index) {
    const a = cur(), L = limits(), timer = kind === 'timer';
    const low = timer ? L.timer_min : L.wait_min, high = timer ? L.timer_max : L.wait_max;
    const step = index == null ? { kind, seconds: timer ? 180 : 30 } : a.steps[index];
    const mins = h('input', { id: 'ro-min', type: 'number', min: '0', max: String(Math.floor(high / 60)), step: '1', inputmode: 'numeric', value: String(Math.floor(step.seconds / 60)) });
    const secs = h('input', { id: 'ro-sec', type: 'number', min: '0', max: '59', step: '1', inputmode: 'numeric', value: String(step.seconds % 60) });
    const label = timer ? h('input', { id: 'ro-label', type: 'text', maxlength: L.label, autocomplete: 'off', value: step.label || '', placeholder: 'For example “tea”' }) : null;
    form(index == null ? (timer ? 'Add a timer' : 'Add a wait') : (timer ? 'Timer' : 'Wait'), [...field('ro-min', 'Minutes', mins), ...field('ro-sec', 'Seconds', secs),
      ...(timer ? field('ro-label', 'Label (optional)', label, 'One to three words. It shows on the speaker and in the Timers card; “cancel the tea timer” cancels it.')
        : [h('p', { class: 'when' }, 'Nothing is shown while it waits. To see it count down, use a timer.')])], async () => {
      const total = (Number(mins.value) || 0) * 60 + (Number(secs.value) || 0);
      if (!Number.isInteger(total) || total < low || total > high) return `A ${timer ? 'timer' : 'wait'} here is between ${low} seconds and ${plural(high / 3600, 'hour')}.`;
      const next = { kind, seconds: total, ...(timer && label.value.trim() ? { label: label.value.trim() } : {}) };
      return saveStep(index, next, `Saved: ${stepWords(next)}.`);
    }, index == null ? 'Add' : 'Save');
  }

  // A line to say, or a request for the agent: its words.
  function editWords(kind, index) {
    const a = cur(), asks = kind === 'ask_agent', who = agentLabel();
    const step = index == null ? { kind, text: '' } : a.steps[index];
    const input = h('input', { id: 'ro-text', type: 'text', maxlength: asks ? limits().ask : limits().say, autocomplete: 'off', value: step.text || '',
      placeholder: asks ? 'For example “tell me today’s calendar”' : 'For example “Your teas are ready”' });
    form(index == null ? (asks ? `Ask ${who}` : 'Add a line to say') : (asks ? `Ask ${who}` : 'Line to say'),
      field('ro-text', asks ? 'Request' : 'Line', input, asks
        ? `${who} gets this as if you had asked it there, and answers. This part is done by ${who}, not by Logos, so it takes longer. It is always the last step.`
        : 'Plain words, as they should be heard. Said on the speaker that heard the phrase; in the chat, posted as a message.'), async () => {
        const text = input.value.trim();
        if (!text) return asks ? 'Type what to ask.' : 'Type the line to say.';
        return saveStep(index, { kind, text }, asks ? 'Saved: what it asks.' : 'Saved: the line it says.');
      }, index == null ? 'Add' : 'Save');
  }

  async function editScene(index) {
    const a = cur(), opts = await options();
    if (!alive) return;
    if (!opts.scenes.length) { cannot('A scene', whyNot(opts, 'scene', `${agentLabel()} has no scenes of the house to set.`)); return; }
    const step = index == null ? null : a.steps[index];
    const pick = select('ro-scene', opts.scenes.map((s) => [s.id, s.room ? `${s.name} · ${s.room}` : s.name]), step ? step.scene : opts.scenes[0].id);
    form(index == null ? 'Add a scene' : 'Scene', field('ro-scene', 'Scene', pick, 'Set as the house has it, at once.'), async () => {
      const s = opts.scenes.find((x) => x.id === pick.value);
      if (!s) return 'Pick a scene.';
      const next = { kind: 'scene', scene: s.id, name: s.name, ...(s.room ? { room: s.room } : {}) };
      return saveStep(index, next, `Saved: ${stepWords(next)}.`);
    }, index == null ? 'Add' : 'Save');
  }

  async function editLights(index) {
    const a = cur(), opts = await options(), L = limits();
    if (!alive) return;
    if (!opts.targets.length) { cannot('Lights', whyNot(opts, 'lights', `${agentLabel()} has no lights of the house to switch.`)); return; }
    const step = index == null ? { on: true, entities: [] } : a.steps[index];
    const boxes = opts.targets.map((t) => {
      const cb = h('input', { type: 'checkbox', value: t.id, checked: step.entities.includes(t.id) ? '' : null });
      return [t, cb, h('label', { class: 'ro-target' }, cb, ' ', t.name, t.kind === 'room' ? h('span', { class: 'when' }, ' · room') : (t.room ? h('span', { class: 'when' }, ` · ${t.room}`) : null))];
    });
    const does = select('ro-does', [['on', 'On'], ['off', 'Off'], ['level', 'On, at a brightness']], step.brightness != null ? 'level' : step.on ? 'on' : 'off');
    const level = h('input', { id: 'ro-level', type: 'number', min: '1', max: '100', step: '1', inputmode: 'numeric', value: String(step.brightness != null ? step.brightness : 50) });
    const levelBox = h('div', { class: 'ro-level', hidden: does.value !== 'level' }, ...field('ro-level', 'Brightness (%)', level));
    does.addEventListener('change', () => { levelBox.hidden = does.value !== 'level'; });
    form(index == null ? 'Add lights' : 'Lights', [h('fieldset', { class: 'ro-targets' }, h('legend', { class: 'field-label' }, 'Rooms and lights'), ...boxes.map((b) => b[2])),
      ...field('ro-does', 'Turn them', does), levelBox], async () => {
      const picked = boxes.filter(([, cb]) => cb.checked).map(([t]) => t);
      if (!picked.length) return 'Pick at least one room or light.';
      if (picked.length > L.targets) return `At most ${L.targets} rooms and lights in one step.`;
      const b = Number(level.value);
      if (does.value === 'level' && (!Number.isInteger(b) || b < 1 || b > 100)) return 'Brightness is 1 to 100%.';
      if (does.value === 'level' && picked.some((t) => t.dimmable === false)) return 'A brightness is for lights only: a switch or a plug is just on or off.';
      const names = Object.fromEntries(picked.map((t) => [t.id, t.name]));
      const what = picked.map((t) => (t.kind === 'room' ? `${t.name.toLowerCase()} lights` : t.name.toLowerCase())).join(', ');
      const next = { kind: 'lights', entities: picked.map((t) => t.id), names, what, on: does.value !== 'off', ...(does.value === 'level' ? { brightness: b } : {}) };
      return saveStep(index, next, 'Saved: what it switches.');
    }, index == null ? 'Add' : 'Save');
  }

  async function editList(index) {
    const a = cur(), opts = await options();
    if (!alive) return;
    if (!opts.lists.length) { cannot('An item on a list', whyNot(opts, 'list_add', 'There is no household list to add to.')); return; }
    const step = index == null ? { list: opts.lists[0], item: '' } : a.steps[index];
    const pick = select('ro-list-pick', opts.lists.map((n) => [n, n]), step.list);
    const input = h('input', { id: 'ro-item', type: 'text', maxlength: limits().item, autocomplete: 'off', value: step.item || '', placeholder: 'For example “Check the oven”' });
    form(index == null ? 'Add an item on a list' : 'Item on a list', [...field('ro-list-pick', 'List', pick, 'A household list. Never a personal one: who starts a routine is not known.'),
      ...field('ro-item', 'Item', input)], async () => {
      const item = input.value.trim();
      if (!item) return 'Type the item to add.';
      const next = { kind: 'list_add', list: pick.value, item };
      return saveStep(index, next, `Saved: ${stepWords(next)}.`);
    }, index == null ? 'Add' : 'Save');
  }

  const EDIT = { timer: (i) => editLength('timer', i), wait: (i) => editLength('wait', i), say: (i) => editWords('say', i),
    ask_agent: (i) => editWords('ask_agent', i), scene: editScene, lights: editLights, list_add: editList };

  // "Add a step": the kinds, each one line; one opens its form.
  function addStep() {
    const a = cur(), who = agentLabel();
    const asked = a.steps.some(byAgent), waits = a.steps.some((s) => s.kind === 'timer' || s.kind === 'wait');
    const rows = KINDS.map(([kind, name, line]) => {
      const blocked = kind === 'ask_agent' ? (asked ? `It asks ${who} once already.` : waits ? `${who} can only be asked at once, not after a timer or a wait.` : '')
        : (asked && (kind === 'timer' || kind === 'wait') ? `Not with a step for ${who}: it is asked at once.` : '');
      const title = kind === 'ask_agent' ? `Ask ${who}` : name;
      const words = kind === 'ask_agent' ? `A request for ${who}. Done by ${who}, so it takes longer; always the last step.` : `${line} Done by Logos.`;
      return h('button', { type: 'button', class: `ro-kind ro-kind-${kind}`, disabled: blocked ? '' : null, onclick: () => EDIT[kind](null) },
        h('strong', {}, title), h('span', { class: 'when' }, blocked || words));
    });
    open('Add a step', [h('div', { class: 'ro-kinds' }, ...rows)]);
  }

  function phraseRow(p, a) {
    const last = !isNew && a.trigger.phrases.length === 1;
    const warn = (a.warnings || []).filter((w) => w.startsWith(`“${p.replace(/[.!?]+$/, '')}”`));
    return setRow({ title: `“${p}”`, keep: warn, cls: 'ro-phrase', attrs: { 'data-phrase': p },
      control: button('Remove', async (e) => {
        e.currentTarget.disabled = true;
        await save({ trigger: { kind: 'phrase', phrases: a.trigger.phrases.filter((x) => x !== p) } }, `Removed “${p}”.`);
      }, { attrs: { 'aria-label': `Remove “${p}”`, disabled: last ? '' : null, title: last ? 'Its only phrase: delete the routine instead' : null } }) });
  }

  function stepRow(step, i, a) {
    const only = !isNew && a.steps.length === 1, who = agentLabel();
    const words = stepWords(step, who).replace(/ \([^)]* does this part[^)]*\)$/, '');
    const doer = byAgent(step) ? `Done by ${who}, so it takes longer.` : 'Done by Logos.';
    const waits = step.kind === 'timer' && i < a.steps.length - 1 ? ' What follows waits for it; it does not ring.'
      : step.kind === 'timer' ? ' The last step: it rings like any timer.' : step.kind === 'wait' ? ' What follows waits for it.' : '';
    const move = async (to) => {
      const steps = a.steps.slice();
      steps.splice(to, 0, steps.splice(i, 1)[0]);
      await save({ steps }, `Step ${i + 1} is now step ${to + 1}.`);
    };
    return setRow({ title: `${i + 1}. ${words.charAt(0).toUpperCase()}${words.slice(1)}`, short: h('span', {}, h('span', { class: `ro-by ro-by-${byAgent(step) ? 'agent' : 'logos'}` }, doer), waits),
      cls: `ro-step ro-step-${step.kind}`, attrs: { 'data-step': String(i) },
      control: h('span', { class: 'qc-btns' },
        button('↑', () => move(i - 1), { cls: 'ro-step-up', attrs: { 'aria-label': `Move step ${i + 1} up`, title: 'Earlier', disabled: i === 0 ? '' : null } }),
        button('↓', () => move(i + 1), { cls: 'ro-step-down', attrs: { 'aria-label': `Move step ${i + 1} down`, title: 'Later', disabled: i === a.steps.length - 1 ? '' : null } }),
        button('Change', () => EDIT[step.kind](i), { cls: 'ro-step-edit', attrs: { 'aria-label': `Change step ${i + 1}: ${words}` } }),
        button('Remove', async (e) => {
          e.currentTarget.disabled = true;
          await save({ steps: a.steps.filter((_, j) => j !== i) }, `Removed step ${i + 1}.`);
        }, { cls: 'ro-step-x', attrs: { 'aria-label': `Remove step ${i + 1}: ${words}`, disabled: only ? '' : null, title: only ? 'Its only step: delete the routine instead' : null } })) });
  }

  // One run: when and where, then each step's outcome ("1 Scene: done · 2 Lights: failed, the house did not answer").
  function runRow(run) {
    const who = agentLabel();
    const when = new Date((run.at || 0) * 1000).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
    const said = { handed: `handed to ${who}` };
    const parts = (run.steps || []).map((s, i) => `${i + 1} ${s.kind === 'ask_agent' ? `Ask ${who}` : (KIND_NAME[s.kind] || 'Step')}: ${said[s.outcome] || s.outcome}${s.reason ? `, ${s.reason}` : ''}`);
    const bad = (run.steps || []).some((s) => s.outcome === 'failed' || s.outcome === 'skipped');
    return setRow({ title: `${when} · ${run.where === 'speaker' ? 'at the speaker' : run.where === 'chat' ? 'in the chat' : 'started'}`, short: parts.join(' · '),
      cls: `ro-run${bad ? ' ro-run-bad' : ''}`, attrs: { 'data-run': run.id } });
  }

  function draw() {
    if (!alive || !data) return;
    const a = cur();
    if (!a) {
      box.replaceChildren(emptyState({ icon: 'bulb', heading: 'This routine is no longer here', text: 'It was deleted.',
        action: { label: 'Routines', href: `#/agents/${encodeURIComponent(agentName)}` } }));
      return;
    }
    const L = limits(), who = agentLabel();
    const phrases = a.trigger.phrases || [];
    const full = a.steps.length >= L.steps;
    const parts = [
      isNew ? intro({ title: 'New routine', short: 'A phrase, then what happens when you say it.',
        more: `When the phrase is said to ${who} at the speaker, or written in its chat, the steps are done in order. Logos does them itself, at once; a step that asks ${who} something is done by ${who} and takes longer.` })
        : h('div', { class: 'ro-head' }, h('h2', { class: 'qc-name ro-name' }, a.name), h('p', { class: 'when ro-sentence' }, a.sentence || sentence(a, who))),
      group('', { label: 'Name', cls: 'ro-naming' },
        setRow({ title: 'Name', cls: 'ro-name-row', control: valueButton({ value: a.name || (isNew ? 'From its first phrase' : ''), label: 'Name', cls: 'ro-name-pick', onOpen: editName }) }),
        ...(isNew ? [] : [setRow({ title: 'On', labelFor: 'ro-enabled', short: a.enabled ? '' : `Off: its phrase goes to ${who} as any other words.`, cls: 'ro-enabled',
          control: toggle({ id: 'ro-enabled', label: 'On', checked: a.enabled, onChange: (on) => save({ enabled: on }, on ? 'It is on.' : 'It is off.') }) })])),
      group('When you say', { cls: 'ro-phrases', note: 'Any of these starts it. Only the whole request, never part of a longer sentence.' },
        ...phrases.map((p) => phraseRow(p, a)),
        actionRow({ title: 'Add a phrase', short: phrases.length >= L.phrases ? `At most ${L.phrases} phrases.` : 'Misheard wordings too.', label: 'Add', cls: 'ro-add-phrase', btnCls: 'ro-add-phrase-btn',
          btnAttrs: { disabled: phrases.length >= L.phrases ? '' : null }, onClick: addPhrase })),
      group('Then', { cls: 'ro-steps', note: 'Done in order. Each step says who does it.' },
        ...a.steps.map((s, i) => stepRow(s, i, a)),
        actionRow({ title: 'Add a step', short: full ? `At most ${L.steps} steps.` : 'A timer, a wait, a line to say, a scene, lights, a list item, a request.', label: 'Add', cls: 'ro-add-step', btnCls: 'ro-add-step-btn',
          btnAttrs: { disabled: full ? '' : null, 'aria-haspopup': 'dialog' }, onClick: addStep })),
    ];
    if (isNew) {
      const ready = phrases.length && a.steps.length;
      parts.push(group('', { label: 'Make it', cls: 'ro-make' }, actionRow({ title: 'Make the routine', short: ready ? sentence(a, who) : 'Add a phrase and at least one step first.',
        label: 'Make', cls: 'ro-create', btnCls: 'ro-create-btn', btnAttrs: { disabled: ready ? null : '' }, onClick: async (e) => {
          e.target.disabled = true;
          msg.textContent = 'Saving…';
          const { ok, out } = await send('POST', path(agentName), { ...(draft.name ? { name: draft.name } : {}), trigger: draft.trigger, steps: strip(draft.steps) });
          if (!ok) { msg.textContent = out.message || 'That did not save just now.'; e.target.disabled = false; return; }
          location.replace(href(agentName, out.id));
        } })));
    } else {
      const runs = a.runs || [];
      parts.push(group('Last runs', { cls: 'ro-runs', note: runs.length ? `The last ${plural(runs.length, 'time')} it started, newest first: what became of each step.` : 'It has not started yet.' },
        ...runs.map(runRow)));
      parts.push(group('', { label: 'Delete', cls: 'ro-end', note: madeBy(a, who) }, actionRow({ title: 'Delete routine', short: 'Its phrases then go to the agent as any other words.',
        label: 'Delete', danger: true, cls: 'ro-delete', btnAttrs: { 'aria-label': 'Delete routine' }, onClick: async (e) => {
          if (!await ask({ title: `Delete “${a.name}”?`, text: `${a.sentence || sentence(a, who)}. A timer it already started still finishes.`, yes: 'Delete', danger: true })) return;
          e.target.disabled = true;
          const { ok, out } = await send('DELETE', `${path(agentName)}/${encodeURIComponent(id)}`);
          if (!ok) { msg.textContent = out.message || 'That did not work just now.'; e.target.disabled = false; return; }
          location.hash = `#/agents/${encodeURIComponent(agentName)}`;
        } })));
    }
    box.replaceChildren(...parts, msg);
  }

  return () => { alive = false; if (close) close(); };
}
