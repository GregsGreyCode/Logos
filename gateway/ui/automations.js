// Automations (6 Dec): things Logos does at once when a phrase is said to an agent, without the agent thinking
// ("it's tea time": a 3 minute timer, then the speaker says "Your teas are ready"). gateway/automations.py says what
// one may be; gateway/automations_api.py runs them and answers this page.
// They live on the agent's Routines page: a section there (automationsSection) with one row each, reading as a
// sentence, with its switch; and a page of its own per automation (#/agents/<agent>/automations/<id>, or /new) to
// rename it, add and remove phrases, change each step, delete it, or make one by hand.
// The same rows as every Settings page (setting.js): one line each, a switch, a value with ›, or a small button.
import { h, api, getJSON, loading, emptyState, sheet, ask } from './util.js';
import { setRow, group, button, actionRow, valueButton, toggle, intro, blocks } from './setting.js';

const path = (agent) => `/api/v2/agents/${encodeURIComponent(agent)}/automations`;
const href = (agent, id = '') => `#/agents/${encodeURIComponent(agent)}/automations${id ? `/${encodeURIComponent(id)}` : ''}`;
const plural = (n, one) => `${n} ${one}${n === 1 ? '' : 's'}`;
// What the forms keep to until the server says (gateway/automations.py; the server checks again whatever is sent).
const LIMITS = { phrases: 8, steps: 6, name: 40, phrase: 80, say: 200, label: 40, timer_min: 5, timer_max: 43200 };

async function send(method, url, payload) {
  const r = await api(url, { method, body: payload }).catch(() => null);
  const out = r ? await r.json().catch(() => ({})) : {};
  return { ok: !!(r && r.ok), status: r ? r.status : 0, out };
}

// A length in words, as gateway/automations.py says it: "3 minutes", "1 hour, 1 minute and 30 seconds".
function span(seconds) {
  const s = Number(seconds) || 0;
  const parts = [[Math.floor(s / 3600), 'hour'], [Math.floor((s % 3600) / 60), 'minute'], [s % 60, 'second']]
    .filter(([n]) => n).map(([n, unit]) => plural(n, unit));
  return parts.length <= 1 ? (parts[0] || '0 seconds') : `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}`;
}
// One step in words: "3 minute tea timer", "say “Your teas are ready”" (gateway/automations.py step_words).
function stepWords(step) {
  if (step.kind === 'timer') {
    const s = Number(step.seconds) || 0, label = step.label ? `${step.label} ` : '';
    const unit = s % 3600 === 0 ? `${s / 3600} hour` : s % 60 === 0 && s < 7200 ? `${s / 60} minute` : s < 120 ? `${s} second` : '';
    return unit ? `${unit} ${label}timer` : `${label}timer of ${span(s)}`;
  }
  if (step.kind === 'say') return `say “${step.text || ''}”`;
  return 'a step';
}
function sentence(a) {
  const ps = ((a.trigger || {}).phrases || []).map((p) => `“${p}”`);
  const said = ps.length <= 1 ? (ps[0] || '…') : `${ps.slice(0, -1).join(', ')} or ${ps[ps.length - 1]}`;
  return `When someone says ${said}: ${(a.steps || []).map(stepWords).join(', then ') || '…'}`;
}
const madeBy = (a, agentName) => (a.by && a.by.kind === 'person' ? `Made by ${a.by.name}.` : `Made by ${agentName}, when someone asked.`);

// ── the section on the Routines page ─────────────────────────────────────────────────────────

export function automationsSection(agent) {
  const list = h('div', { class: 'rows au-list' }, loading('rows', 1));
  const msg = h('p', { class: 'when au-msg', role: 'status' });
  const sec = group('Automations', { list, cls: 'au-group', after: msg,
    note: `Done at once when the phrase is said to ${agent.display_name}, at the speaker or in its chat.` });

  function row(a) {
    const id = `au-on-${a.id}`;
    const sw = toggle({ id, label: `${a.name}: on or off`, checked: a.enabled, onChange: async (on, e) => {
      e.target.disabled = true;
      msg.textContent = 'Saving…';
      const { ok, out } = await send('PUT', `${path(agent.name)}/${encodeURIComponent(a.id)}`, { enabled: on });
      e.target.disabled = false;
      if (!ok) { e.target.checked = !on; msg.textContent = out.message || 'That did not save just now.'; return; }
      msg.textContent = on ? `“${a.name}” is on.` : `“${a.name}” is off: its phrase goes to ${agent.display_name} as any other words.`;
      draw(out.automations || []);
    } });
    return setRow({ title: a.name, short: a.sentence || sentence(a), keep: a.warnings || [], labelFor: id,
      cls: `au-row${a.enabled ? '' : ' au-off'}`, attrs: { 'data-id': a.id },
      control: h('span', { class: 'qc-btns' },
        h('a', { class: 'btn quiet small st-btn au-open', href: href(agent.name, a.id), 'aria-label': `Change “${a.name}”` }, 'Change'), sw) });
  }

  function draw(items) {
    list.replaceChildren(...items.map(row),
      actionRow({ title: 'New automation', short: 'A phrase, then what happens: a timer, a line said.', label: 'New', cls: 'au-new', btnCls: 'au-new-btn',
        btnAttrs: { 'aria-label': 'New automation' }, onClick: () => { location.hash = href(agent.name, 'new'); } }));
  }

  getJSON(path(agent.name)).then((d) => draw(d.automations || []))
    .catch(() => list.replaceChildren(h('p', { class: 'none' }, 'Automations could not be loaded just now.')));
  return sec;
}

// ── one automation (or a new one) ────────────────────────────────────────────────────────────

export async function automationView(root, agentName, sub) {
  let alive = true, close = null, data = null, agent = null;
  const isNew = sub === 'new';
  const id = isNew ? null : decodeURIComponent(sub || '');
  // A new one's parts, kept here until it is made.
  const draft = { name: '', enabled: true, trigger: { kind: 'phrase', phrases: [] }, steps: [] };
  const msg = h('p', { class: 'when', role: 'status' });
  const box = blocks({ cls: 'au-one' }, loading('rows', 4));
  const back = h('a', { href: `#/agents/${encodeURIComponent(agentName)}`, class: 'st-back au-back' }, '‹ Routines');
  root.replaceChildren(h('div', { class: 'page au-page' }, back, box));

  const limits = () => ({ ...LIMITS, ...((data && data.limits) || {}) });
  const cur = () => (isNew ? draft : (data.automations || []).find((a) => a.id === id));
  const agentLabel = () => (agent && agent.display_name) || agentName;

  try {
    const [agents, d] = await Promise.all([getJSON('/api/v2/agents').catch(() => ({ agents: [] })), getJSON(path(agentName))]);
    agent = (agents.agents || []).find((a) => a.name === agentName) || null;
    data = d;
  } catch (e) {
    box.replaceChildren(h('p', { class: 'none' }, 'Automations could not be loaded just now.'));
    return () => { alive = false; };
  }
  if (alive) draw();

  // Save one part: a new one keeps it in the draft; a saved one sends just that part.
  async function save(part, done) {
    if (isNew) { Object.assign(draft, part); draw(); msg.textContent = ''; return true; }
    msg.textContent = 'Saving…';
    const { ok, out } = await send('PUT', `${path(agentName)}/${encodeURIComponent(id)}`, part);
    if (!ok) { msg.textContent = out.message || 'That did not save just now.'; draw(); return false; }
    data = out;
    draw();
    msg.textContent = done || 'Saved.';
    return true;
  }

  // A small form in a sheet: fields, a note for what is wrong, Save and Cancel. `onSave` returns true (close) or
  // the words to show.
  function form(title, fields, onSave, saveLabel = 'Save') {
    const note = h('p', { class: 'when au-problem', role: 'status' });
    const f = h('form', { class: 'settings-form st-form au-form', 'aria-label': title, onsubmit: async (e) => {
      e.preventDefault();
      note.textContent = 'Saving…';
      const out = await onSave();
      if (out === true) { if (close) close(); return; }
      note.textContent = out || 'That did not save just now.';
    } }, ...fields,
    h('div', { class: 'row' }, h('button', { type: 'submit', class: 'btn' }, saveLabel),
      h('button', { type: 'button', class: 'btn quiet', onclick: () => { if (close) close(); } }, 'Cancel')));
    close = sheet({ title, onClose: () => { close = null; }, body: [f, note] });
    const first = f.querySelector('input, textarea');
    setTimeout(() => first && first.focus(), 0);
  }
  const field = (idAttr, label, input, hint = '') => [h('label', { for: idAttr, class: 'field-label' }, label), input,
    hint ? h('p', { class: 'when' }, hint) : null].filter(Boolean);

  function editName() {
    const a = cur();
    const input = h('input', { id: 'au-name', type: 'text', maxlength: limits().name, autocomplete: 'off', value: a.name || '' });
    form('Name', field('au-name', 'Name', input, 'How it is called on this page, for example “Tea time”.'), async () => {
      const name = input.value.trim();
      if (!name) return 'Give it a name.';
      return (await save({ name }, 'Saved: its name.')) || msg.textContent;
    });
  }

  function addPhrase() {
    const a = cur();
    const input = h('input', { id: 'au-phrase', type: 'text', maxlength: limits().phrase, autocomplete: 'off', spellcheck: 'false',
      placeholder: 'As it is said, for example “it’s tea time”' });
    form('Add a phrase', field('au-phrase', 'Phrase', input, 'Only the whole request starts it, never part of a longer sentence. Add the ways the speaker mishears it too.'), async () => {
      const text = input.value.trim();
      if (!text) return 'Type what is said to start it.';
      const have = a.trigger.phrases;
      if (have.some((p) => p.trim().toLowerCase() === text.toLowerCase())) return `“${text}” is one of its phrases already.`;
      return (await save({ trigger: { kind: 'phrase', phrases: [...have, text] } }, `Added “${text}”.`)) || msg.textContent;
    }, 'Add');
  }

  // A timer step: its length as minutes and seconds, and a short label.
  function editTimer(index) {
    const a = cur(), step = index == null ? { kind: 'timer', seconds: 180 } : a.steps[index];
    const mins = h('input', { id: 'au-min', type: 'number', min: '0', max: String(Math.floor(limits().timer_max / 60)), step: '1', inputmode: 'numeric', value: String(Math.floor(step.seconds / 60)) });
    const secs = h('input', { id: 'au-sec', type: 'number', min: '0', max: '59', step: '1', inputmode: 'numeric', value: String(step.seconds % 60) });
    const label = h('input', { id: 'au-label', type: 'text', maxlength: limits().label, autocomplete: 'off', value: step.label || '', placeholder: 'For example “tea”' });
    form(index == null ? 'Add a timer' : 'Timer', [...field('au-min', 'Minutes', mins), ...field('au-sec', 'Seconds', secs),
      ...field('au-label', 'Label (optional)', label, 'One to three words. It shows on the speaker and in the Timers card; “cancel the tea timer” cancels it.')], async () => {
      const total = (Number(mins.value) || 0) * 60 + (Number(secs.value) || 0);
      if (!Number.isInteger(total) || total < limits().timer_min || total > limits().timer_max) return `A timer here is between ${limits().timer_min} seconds and ${limits().timer_max / 3600} hours.`;
      const next = { kind: 'timer', seconds: total, ...(label.value.trim() ? { label: label.value.trim() } : {}) };
      const steps = index == null ? [...a.steps, next] : a.steps.map((s, i) => (i === index ? next : s));
      return (await save({ steps }, `Saved: ${stepWords(next)}.`)) || msg.textContent;
    }, index == null ? 'Add' : 'Save');
  }

  // A say step: its one line.
  function editSay(index) {
    const a = cur(), step = index == null ? { kind: 'say', text: '' } : a.steps[index];
    const input = h('input', { id: 'au-say', type: 'text', maxlength: limits().say, autocomplete: 'off', value: step.text || '', placeholder: 'For example “Your teas are ready”' });
    form(index == null ? 'Add a line to say' : 'Line to say', field('au-say', 'Line', input,
      'Plain words, as they should be heard. Said on the speaker that heard the phrase; in the chat, posted as a message.'), async () => {
      const text = input.value.trim();
      if (!text) return 'Type the line to say.';
      const next = { kind: 'say', text };
      const steps = index == null ? [...a.steps, next] : a.steps.map((s, i) => (i === index ? next : s));
      return (await save({ steps }, 'Saved: the line it says.')) || msg.textContent;
    }, index == null ? 'Add' : 'Save');
  }

  function phraseRow(p, a) {
    const last = !isNew && a.trigger.phrases.length === 1;
    const warn = (a.warnings || []).filter((w) => w.startsWith(`“${p.replace(/[.!?]+$/, '')}”`));
    return setRow({ title: `“${p}”`, keep: warn, cls: 'au-phrase', attrs: { 'data-phrase': p },
      control: button('Remove', async (e) => {
        e.currentTarget.disabled = true;
        await save({ trigger: { kind: 'phrase', phrases: a.trigger.phrases.filter((x) => x !== p) } }, `Removed “${p}”.`);
      }, { attrs: { 'aria-label': `Remove “${p}”`, disabled: last ? '' : null, title: last ? 'Its only phrase: delete the automation instead' : null } }) });
  }

  function stepRow(step, i, a) {
    const only = !isNew && a.steps.length === 1;
    const words = stepWords(step);
    const waits = step.kind === 'timer' && i < a.steps.length - 1 ? 'What follows waits for it; it does not ring.'
      : step.kind === 'timer' ? 'The last step: it rings like any timer.' : '';
    return setRow({ title: `${i + 1}. ${words.charAt(0).toUpperCase()}${words.slice(1)}`, short: waits, cls: `au-step au-step-${step.kind}`, attrs: { 'data-step': String(i) },
      control: h('span', { class: 'qc-btns' },
        button('Change', () => (step.kind === 'timer' ? editTimer(i) : editSay(i)), { cls: 'au-step-edit', attrs: { 'aria-label': `Change step ${i + 1}: ${words}` } }),
        button('Remove', async (e) => {
          e.currentTarget.disabled = true;
          await save({ steps: a.steps.filter((_, j) => j !== i) }, `Removed step ${i + 1}.`);
        }, { cls: 'au-step-x', attrs: { 'aria-label': `Remove step ${i + 1}: ${words}`, disabled: only ? '' : null, title: only ? 'Its only step: delete the automation instead' : null } })) });
  }

  function draw() {
    if (!alive || !data) return;
    const a = cur();
    if (!a) {
      box.replaceChildren(emptyState({ icon: 'bulb', heading: 'This automation is no longer here', text: 'It was deleted.',
        action: { label: 'Routines', href: `#/agents/${encodeURIComponent(agentName)}` } }));
      return;
    }
    const L = limits();
    const phrases = a.trigger.phrases || [];
    const parts = [
      isNew ? intro({ title: 'New automation', short: 'A phrase, then what happens when it is said.',
        more: `When the phrase is said to ${agentLabel()} at the speaker, or written in its chat, Logos does the steps at once, in order, without ${agentLabel()} thinking about it. Today a step is a timer or a line to say.` })
        : h('div', { class: 'au-head' }, h('h2', { class: 'qc-name au-name' }, a.name), h('p', { class: 'when au-sentence' }, a.sentence || sentence(a))),
      group('', { label: 'Name', cls: 'au-naming' },
        setRow({ title: 'Name', cls: 'au-name-row', control: valueButton({ value: a.name || (isNew ? 'From its first phrase' : ''), label: 'Name', cls: 'au-name-pick', onOpen: editName }) }),
        ...(isNew ? [] : [setRow({ title: 'On', labelFor: 'au-enabled', short: a.enabled ? '' : `Off: its phrase goes to ${agentLabel()} as any other words.`, cls: 'au-enabled',
          control: toggle({ id: 'au-enabled', label: 'On', checked: a.enabled, onChange: (on) => save({ enabled: on }, on ? 'It is on.' : 'It is off.') }) })])),
      group('When someone says', { cls: 'au-phrases', note: 'Any of these starts it. Only the whole request, never part of a longer sentence.' },
        ...phrases.map((p) => phraseRow(p, a)),
        actionRow({ title: 'Add a phrase', short: phrases.length >= L.phrases ? `At most ${L.phrases} phrases.` : 'Misheard wordings too.', label: 'Add', cls: 'au-add-phrase', btnCls: 'au-add-phrase-btn',
          btnAttrs: { disabled: phrases.length >= L.phrases ? '' : null }, onClick: addPhrase })),
      group('Then', { cls: 'au-steps', note: 'Done in order. A new step goes last.' },
        ...a.steps.map((s, i) => stepRow(s, i, a)),
        actionRow({ title: 'Add a timer', short: 'It shows on the speaker; what follows waits for it.', label: 'Add', cls: 'au-add-timer', btnCls: 'au-add-timer-btn',
          btnAttrs: { disabled: a.steps.length >= L.steps ? '' : null }, onClick: () => editTimer(null) }),
        actionRow({ title: 'Add a line to say', short: a.steps.length >= L.steps ? `At most ${L.steps} steps.` : 'Said on the speaker that heard the phrase.', label: 'Add', cls: 'au-add-say', btnCls: 'au-add-say-btn',
          btnAttrs: { disabled: a.steps.length >= L.steps ? '' : null }, onClick: () => editSay(null) })),
    ];
    if (isNew) {
      const ready = phrases.length && a.steps.length;
      parts.push(group('', { label: 'Make it', cls: 'au-make' }, actionRow({ title: 'Make the automation', short: ready ? sentence(a) : 'Add a phrase and at least one step first.',
        label: 'Make', cls: 'au-create', btnCls: 'au-create-btn', btnAttrs: { disabled: ready ? null : '' }, onClick: async (e) => {
          e.target.disabled = true;
          msg.textContent = 'Saving…';
          const { ok, out } = await send('POST', path(agentName), { ...(draft.name ? { name: draft.name } : {}), trigger: draft.trigger, steps: draft.steps });
          if (!ok) { msg.textContent = out.message || 'That did not save just now.'; e.target.disabled = false; return; }
          location.replace(href(agentName, out.id));
        } })));
    } else {
      parts.push(group('', { label: 'Delete', cls: 'au-end', note: madeBy(a, agentLabel()) }, actionRow({ title: 'Delete automation', short: 'Its phrases then go to the agent as any other words.',
        label: 'Delete', danger: true, cls: 'au-delete', btnAttrs: { 'aria-label': 'Delete automation' }, onClick: async (e) => {
          if (!await ask({ title: `Delete “${a.name}”?`, text: `${a.sentence || sentence(a)}. A timer it already started still finishes.`, yes: 'Delete', danger: true })) return;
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
