// Agent settings (story E6): an agent's personality, model and chat settings, for the people it belongs
// to (and whoever manages Logos). Reached from the agent's menu (Chat | Brain | Routines | Settings) and
// from its Routines page: #/agents/<name>/settings. The choices are kept on this machine, outside the
// public repo (gateway/agent_settings.py), each the moment it is made; "Restart now" in the banner at the top
// recreates the agent's sandbox from them, the same as scripts/logos-agent up. See docs/agent-settings.md.
import { h, api, getJSON, loading, when, ask, modelName, sheet, formSheet, isAdmin } from './util.js';
import { agentBar } from './agents-void.js';
import { setRow, group, actionRow, button, openRow, valueButton, choice, toggle, sidePanel, blocks, block, slot, OVERRULED } from './setting.js';
import { speakerVoices } from './speaker-voices.js';
import { reveal } from './settings-search.js';
import { yourMessages, agentColourRow } from './settings.js';
import { glanceRow } from './activity.js';

const n = (x) => Number(x || 0).toLocaleString();

// Lines removed and added between two texts (a longest common subsequence: souls are a few hundred lines).
export function lineDiff(a, b) {
  const x = a.replace(/\n+$/, '').split('\n'), y = b.replace(/\n+$/, '').split('\n');
  const L = Array.from({ length: x.length + 1 }, () => new Uint16Array(y.length + 1));
  for (let i = x.length - 1; i >= 0; i--) for (let j = y.length - 1; j >= 0; j--) L[i][j] = x[i] === y[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const out = [];
  let i = 0, j = 0;
  while (i < x.length || j < y.length) {
    if (i < x.length && j < y.length && x[i] === y[j]) { out.push([' ', x[i]]); i++; j++; }
    else if (j < y.length && (i === x.length || L[i][j + 1] >= L[i + 1][j])) { out.push(['+', y[j]]); j++; }
    else { out.push(['-', x[i]]); i++; }
  }
  return out;
}

function diffView(before, after) {
  const rows = lineDiff(before, after);
  if (!rows.some(([k]) => k !== ' ')) return h('p', { class: 'when' }, 'No changes.');
  // Unchanged lines far from a change fold into "…", so a one-line edit shows as a few lines.
  const near = rows.map((_, i) => rows.slice(Math.max(0, i - 2), i + 3).some(([k]) => k !== ' '));
  const out = [];
  rows.forEach(([k, t], i) => {
    if (k === ' ' && !near[i]) { if (out.length && out[out.length - 1] !== '…') out.push('…'); return; }
    out.push(h('div', { class: `diff-line${k === '+' ? ' add' : k === '-' ? ' del' : ''}` },
      h('span', { class: 'diff-mark', 'aria-label': k === '+' ? 'added' : k === '-' ? 'removed' : null }, k === ' ' ? '' : k), t || ' '));
  });
  return h('div', { class: 'diff', role: 'region', 'aria-label': 'What changes' },
    ...out.map((r) => (r === '…' ? h('div', { class: 'diff-line skip' }, '…') : r)));
}

// One of an agent's names as a row (its page's Chat group; the first-run setup's "Your agent", onboarding.js): the value
// with ›, its field in a form sheet whose Save keeps it at once. chat: the agent's settings' `chat` (changed here once
// kept); put(body, row): the caller's save, true when kept (it says why not on the row); fresh(): `chat` after it.
export function agentNameRow({ id, key, title, label, short, hint, locked, max, chat: c, put, fresh = () => ({}) }) {
  const shown = () => (c[key].value || '—');
  let row = null;
  const btn = valueButton({ value: shown(), label, disabled: !!locked, cls: `${id}-open`, onOpen: () => {
    const input = h('input', { type: 'text', id, maxlength: String(max), value: c[key].value, autocomplete: 'off' });
    formSheet({ title, cls: `${id}-sheet`, focus: input,
      body: h('div', { class: 'st-form' }, h('label', { for: id, class: 'field-label' }, label), input, hint ? h('p', { class: 'when' }, hint()) : null),
      onSave: async ({ msg }) => {
        if (!await put({ [key]: input.value }, row)) return (row.querySelector('.st-saved') || msg).textContent;
        c[key] = fresh()[key] || { ...c[key], value: input.value.trim() };
        btn.setValue(shown());
        return true;
      } });
  } });
  row = setRow({ title, short, keep: locked ? [locked] : [], control: btn, cls: `${id}-row` });
  row.opener = btn;
  if (locked) btn.dataset.off = '1';
  return row;
}

export async function agentSettingsView(root, name) {
  let alive = true, running = false;
  let poll = null, hideDone = null;
  root.replaceChildren(h('div', { class: 'page agents-page' }, h('h1', {}, 'Agent settings'), loading('cards', 3)));
  let v, agents = [];
  try {
    [v, agents] = await Promise.all([getJSON(`/api/v2/agents/${name}/settings`),
      getJSON('/api/v2/agents').then((d) => d.agents || []).catch(() => [])]);
  } catch (e) {
    root.replaceChildren(h('div', { class: 'page' }, h('h1', {}, 'Agent settings'),
      h('div', { class: 'notice' }, e.status === 404 ? 'Only the people this agent belongs to can change it.' : 'The settings could not be loaded just now.')));
    return () => {};
  }
  const agent = agents.find((a) => a.name === name)
    // Someone else's agent, for an admin: the list has only one's own, so whether it runs comes with its settings.
    || { name, display_name: v.display_name, can_power: v.can_power, state: v.state, stopped: v.state === 'stopped',
      restarting: v.state === 'restarting', running: v.state ? v.state === 'running' : undefined };
  document.title = `${v.display_name}: settings · Logos`;

  // Every change is kept the moment it is made, as on every other Settings page (3 Dec): a switch or a choice at
  // once, typed words with their sheet's Save. Each row says "Saved." for a moment. What only takes effect when the
  // agent restarts (its personality, model, window, voice note text: the server says, `pending`) brings the banner at
  // the top: "Saved. Applies when <agent> restarts · Restart now". A new name is used at once, so it brings none.
  const timers = new Map();
  function said(row, text = 'Saved.', bad = false) {
    if (!row) return;
    const box = row.querySelector(':scope > .st-main .st-text') || row.querySelector(':scope > .st-main') || row;
    let el = box.querySelector(':scope > .st-saved');
    if (!el) { el = h('span', { class: 'when st-saved', role: 'status', 'aria-live': 'polite' }); box.append(el); }
    el.textContent = text;
    el.classList.toggle('bad', bad);
    clearTimeout(timers.get(row));
    if (!bad) timers.set(row, setTimeout(() => { el.textContent = ''; }, 3000));
  }

  // One change, kept: PUT, then the page's numbers from the answer. A model change that must be agreed to asks first.
  // Returns true when kept; a refusal is said on the row.
  async function put(body, row) {
    if (running) { said(row, 'Not now: it is restarting. Change it again once it is back.', true); return false; }
    said(row, 'Saving…');
    let r = await api(`/api/v2/agents/${name}/settings`, { method: 'PUT', body }).catch(() => null);
    let d = r ? await r.json().catch(() => ({})) : {};
    if (r && r.status === 409 && d.error === 'confirm') {
      const text = (d.warnings || []).map((w) => w.text).join('\n\n');
      if (!await ask({ title: 'Change the model?', text, yes: 'Change it' })) { said(row, 'Not changed.', true); return false; }
      r = await api(`/api/v2/agents/${name}/settings`, { method: 'PUT', body: { ...body, confirm: true } }).catch(() => null);
      d = r ? await r.json().catch(() => ({})) : {};
    }
    if (!r || !r.ok) { said(row, d.message || 'Not saved: Logos did not answer.', true); return false; }
    v = { ...v, ...d };
    const warn = (d.warnings || []).filter((w) => !w.confirm).map((w) => w.text);
    modelNote.textContent = warn.join(' ');
    drawSoul();
    drawChanges();
    said(row, v.pending ? `Saved. Used when ${v.display_name} restarts.` : 'Saved.');
    banner();
    return true;
  }

  // ── Personality ───────────────────────────────────────────────────────────────────────────
  // The text is long and only wanted when it is changed: Edit opens it in a form sheet (util.js), Save keeps it.
  const soulRow = setRow({ title: 'Personality', short: v.soul.custom ? 'Your own version' : 'The default', cls: 'soul-row',
    control: button('Edit', () => editSoul(), { cls: 'soul-edit', attrs: { 'aria-haspopup': 'dialog' } }),
    more: `How ${v.display_name} talks and what it should keep in mind. The rules every agent follows (its brain, honesty, the tools it has) are added by Logos and stay the same.` });
  function editSoul() {
    const soul = h('textarea', { id: 'soul-text', class: 'soul-text', rows: '14', spellcheck: 'true', maxlength: String(v.soul.limit), 'aria-label': 'Personality and instructions' });
    soul.value = v.soul.text;
    const count = h('span', { class: 'when soul-count' });
    const preview = h('div', { class: 'soul-preview', hidden: true });
    const recount = () => {
      count.textContent = `${n(soul.value.length)} of ${n(v.soul.limit)} characters`;
      count.classList.toggle('bad', soul.value.length > v.soul.limit);
      if (!preview.hidden) preview.replaceChildren(diffView(v.soul.text, soul.value));
    };
    soul.addEventListener('input', recount);
    const previewBtn = h('button', { type: 'button', class: 'btn quiet small', onclick: () => {
      preview.hidden = !preview.hidden;
      previewBtn.textContent = preview.hidden ? 'Preview changes' : 'Hide preview';
      if (!preview.hidden) preview.replaceChildren(diffView(v.soul.text, soul.value));
    } }, 'Preview changes');
    recount();
    // Earlier versions: in the editor, where one is wanted (a row of its own stood beside "Changes", two histories).
    const kept = (v.soul.history || []).length;
    const versionsBtn = kept ? h('button', { type: 'button', class: 'btn quiet small soul-versions-btn', 'aria-haspopup': 'dialog', onclick: () => openHistory() }, `Earlier versions · ${kept}`) : null;
    formSheet({ title: 'Personality', cls: 'soul-sheet', focus: soul,
      body: h('div', { class: 'st-form soul-editor' }, soul, h('div', { class: 'row soul-tools' }, count, previewBtn, versionsBtn), preview),
      onSave: async ({ msg }) => (await put({ soul: soul.value }, soulRow)) || (soulRow.querySelector('.st-saved') || msg).textContent });
  }
  const resetRow = actionRow({ title: 'Back to the default', label: 'Reset', cls: 'soul-reset',
    onClick: async () => {
      if (!await ask({ title: 'Back to the default personality?', text: 'The one in use now is kept in the history, so you can restore it.', yes: 'Reset' })) return;
      await put({ soul_reset: true }, soulRow);
    } });

  function versionsList(close) {
    const rows = v.soul.history || [];
    if (!rows.length) return h('p', { class: 'when' }, 'None yet. The last 20 are kept.');
    return h('div', { class: 'rows' }, ...rows.map((r, i) => {
      const shown = h('div', { class: 'soul-old', hidden: true });
      const what = { edited: 'Edited', restored: 'Restored', default: 'The default' }[r.what] || r.what;
      return h('div', { class: 'row-item soul-version' },
        h('span', { class: 'row-main' }, `${what}${i === 0 && v.soul.custom ? ' · in use' : ''}`),
        h('span', { class: 'row-meta' }, [when(r.ts), r.by ? `by ${r.by}` : '', `${n(r.chars)} characters`].filter(Boolean).join(' · ')),
        h('div', { class: 'row' },
          h('button', { type: 'button', class: 'btn quiet small', onclick: async (e) => {
            if (!shown.hidden) { shown.hidden = true; e.target.textContent = 'Compare with the one in use'; return; }
            const d = await getJSON(`/api/v2/agents/${name}/settings/soul/${r.id}`).catch(() => null);
            shown.replaceChildren(d ? diffView(v.soul.text, d.text) : h('p', { class: 'when' }, 'That version could not be loaded.'));
            shown.hidden = false; e.target.textContent = 'Hide';
          } }, 'Compare with the one in use'),
          h('button', { type: 'button', class: 'btn quiet small', disabled: running || null, onclick: async () => {
            if (!await ask({ title: 'Restore this version?', text: 'It is used instead of the one in use now, which stays in the history.', yes: 'Restore' })) return;
            if (close) close();
            await put({ soul_restore: r.id }, soulRow);
          } }, 'Restore')),
        shown);
    }));
  }
  function openHistory() {
    let close = null;
    const box = h('div', { class: 'soul-history-list' });
    close = sheet({ title: 'Earlier versions', body: box });
    box.replaceChildren(versionsList(close));
  }
  function drawSoul() {
    const s = soulRow.querySelector('.st-short');
    if (s) s.textContent = v.soul.custom ? 'Your own version' : 'The default';
    resetRow.hidden = !v.soul.custom;
  }
  const personality = group('Personality', { label: 'Personality', cls: 'agent-soul' }, soulRow, resetRow,
    openRow({ title: 'Rules it follows', short: 'Those every agent has, and your household’s', href: `#/agents/${encodeURIComponent(name)}/settings/rules`, cls: 'agent-rules-row' }));

  // ── Changes (4 Dec): who changed what, and when, and who stopped or started it ───────────────────────────
  // The kind of change only, never the new text (gateway/agent_settings.py changes). Its other people are told too
  // (permission_notices.agent_change).
  const WHAT = { soul: 'Instructions', model: 'Model', display_name: 'Name', speaker_name: 'Name at the speaker',
    voice_echo: 'Voice note text', speaker_think: 'Thinking at the speaker', mail: 'Calendar events from email', subagents: 'Sub-agents',
    web_confirm: 'Ask after reading the web', house_rules: 'House rules', timezone: 'Timezone', session_reset: 'New conversation each day', consolidation: 'Nightly tidy-up' };
  const changeText = (r) => (r.action === 'stop' ? 'Stopped' : r.action === 'start' ? 'Started'
    : [...new Set((r.what || []).map((k) => WHAT[k] || 'Settings'))].join(', ') || 'Settings');
  const changeMeta = (r) => [when(r.ts), r.by_name || r.by ? `by ${r.by_name || r.by}` : ''].filter(Boolean).join(' · ');
  const changesRow = openRow({ title: 'Changes', short: 'None yet', cls: 'agent-changes', onOpen: () => {
    const rows = v.changes || [];
    sheet({ title: 'Changes', body: [h('p', { class: 'when' }, 'Its people are told when someone else changes it.'),
      rows.length ? h('div', { class: 'rows' }, ...rows.map((r) => h('div', { class: 'row-item agent-change' },
        h('span', { class: 'row-main' }, changeText(r)), h('span', { class: 'row-meta' }, changeMeta(r)))))
        : h('p', { class: 'when' }, 'None yet.')] });
  } });
  function drawChanges() {
    const r = (v.changes || [])[0];
    const s = changesRow.querySelector('.st-short');
    if (s) s.textContent = r ? `${changeText(r)} · ${changeMeta(r)}` : 'None yet';
  }
  const history = group('Changes', { label: 'Changes', cls: 'agent-history' }, changesRow);

  // ── Stop and Start (F12, 30 Nov; here since 7 Dec: it was a bare "Stop" at the top of Routines) ──────────────
  // Stopping keeps the agent (nothing is deleted) and it stays stopped, through restarts and updates, until someone
  // starts it. Admins for any agent, each person for their own; the server checks this too (can_power).
  const stopped = !!(agent.stopped || agent.state === 'stopped');
  // Down with nobody having stopped it (19 Dec: the "is not running" notification led here, to a page with no Start).
  const down = !stopped && agent.running === false;
  const startIt = stopped || down;
  const powerNote = h('p', { class: 'when', role: 'status' });
  const powerRow = agent.can_power && (startIt ? !agent.restarting : agent.running) ? actionRow({
    title: startIt ? `Start ${v.display_name}` : `Stop ${v.display_name}`, cls: 'agent-power',
    short: stopped ? 'Stopped: it does not answer or run its routines.'
      : down ? 'Not running: it cannot answer or run its routines. Starting it takes about a minute.'
      : 'It answers and runs its routines. Stopped, it does neither until started; nothing is deleted.',
    label: startIt ? 'Start' : 'Stop', danger: !startIt, onClick: async (e) => {
      const btn = e.currentTarget, action = startIt ? 'start' : 'stop';
      if (action === 'stop' && !await ask({ title: `Stop ${v.display_name}?`, yes: 'Stop', danger: true,
        text: `${v.display_name} will not answer or run its routines until it is started again. Nothing is deleted.` })) return;
      btn.disabled = true; btn.textContent = action === 'stop' ? 'Stopping…' : 'Starting…';
      const r = await api(`/api/v2/agents/${name}/${action}`, { method: 'POST' }).catch(() => null);
      let job = r ? await r.json().catch(() => ({})) : {};
      if (!r || !r.ok) { powerNote.textContent = job.message || 'That did not work just now.'; btn.disabled = false; btn.textContent = startIt ? 'Start' : 'Stop'; return; }
      for (let i = 0; i < 150 && alive && job.state === 'restarting'; i++) {     // up to five minutes
        await new Promise((ok) => setTimeout(ok, 2000));
        job = await getJSON(`/api/v2/agents/${name}/power`).catch(() => job);
      }
      if (!alive) return;
      alive = false;
      await agentSettingsView(root, name);
      const shown = root.querySelector('.agent-power-group [role="status"]');
      if (shown && job.message) shown.textContent = job.message;
    } }) : null;
  const power = powerRow ? group(startIt ? 'Not running' : 'Running', { label: 'Running', cls: 'agent-power-group', after: powerNote }, powerRow) : null;
  // No button to show: say what happens next instead.
  const downNote = down && !power ? h('div', { class: 'notice agent-down' }, agent.restarting
    ? `${v.display_name} is restarting. It answers again in a minute or so.`
    : `${v.display_name} is not running, so it can't answer. The Household Admin can start it again.`) : null;

  // ── Model ─────────────────────────────────────────────────────────────────────────────────
  const m = v.model;
  const modelNote = h('p', { class: 'when', role: 'status' });
  const choices = m.choices.length ? m.choices : [{ id: m.default, loaded: null, vision: m.vision, max_context: 0 }];
  const tagsOf = (c) => [c.loaded ? 'loaded' : c.loaded === false ? 'not loaded' : '', c.vision ? 'sees photos' : '',
    c.max_context && isAdmin() ? `up to ${n(c.max_context)} tokens` : ''].filter(Boolean).join(' · ');
  const canModel = m.local && m.server_up && !m.locked;
  // The window (10 Dec): 'auto' follows the window the model is loaded with; a number is a size someone picked.
  let modelV = m.default, windowV = m.auto ? 'auto' : m.context_length;
  const why = m.locked ? m.locked
    : !m.local ? 'It does not use the AI computer, so its model is not set here.'
      : !m.server_up ? 'The AI computer is not answering, so the models cannot be listed or changed now.' : '';
  // The window offered for a model: the sizes it takes, the one set kept when it can.
  const sizesFor = (id) => {
    const c = choices.find((x) => x.id === id) || {};
    return [...new Set([...m.context_choices, ...(m.auto ? [] : [m.context_length])])].sort((a, b) => a - b).filter((s) => !c.max_context || s <= c.max_context);
  };
  const sent = (w) => (w === 'auto' ? 'auto' : Number(w));
  const modelPick = choice({ name: 'model', id: 'model-pick', label: 'Model', value: modelV, disabled: !canModel,
    options: choices.map((c) => ({ value: c.id, label: `${modelName(c.id)}${c.id === m.definition.default ? ' (default)' : ''}`, short: tagsOf(c) })),
    onPick: async (id) => {
      const was = [modelV, windowV];
      const sizes = sizesFor(id);
      const win = windowV === 'auto' || sizes.includes(windowV) ? windowV : sizes[sizes.length - 1];
      if (await put({ model: { default: id, context_length: sent(win) } }, modelRow)) { modelV = id; windowV = win; }
      else [modelV, windowV] = was;
      modelPick.setValue(modelV); paintModel(); fillWindows();
    } });
  const modelRow = setRow({ title: 'Model', short: 'Writes its answers', cls: 'model-row', control: modelPick, keep: why ? [why] : [],
    more: 'The model on the AI computer that writes its answers. Loaded models answer at once; another one is loaded first, which takes a little while.' });
  const paintModel = () => { const s = modelRow.querySelector('.st-short'); if (s) s.textContent = tagsOf(choices.find((x) => x.id === modelV) || {}) || 'Writes its answers'; };
  const windowRow = setRow({ title: 'Context window', short: m.running ? `Running with ${n(m.running)} tokens${m.floor ? ` · fixed prompt ${n(m.floor.fixed)}` : ''}` : 'How much of a conversation it holds at once.', cls: 'window-row',
    more: ['Bigger remembers more of a long chat, but is slower and needs more of the AI computer’s memory.',
      m.floor ? `Its fixed prompt (rules, memory, skills, tools) is ${n(m.floor.fixed)} tokens${m.floor.estimated ? ', estimated' : ''}. It needs at least ${n(m.floor.context_min)}.` : 'Its fixed prompt (rules, memory, skills, tools) takes part of it.'] });
  let windowPick = null;
  // What the agent's fixed prompt says of a size (11 Dec): nothing is disabled, the line only tells.
  const tooSmall = (s) => (!m.floor || !s ? '' : s < m.floor.context_min ? 'Too small for this agent' : s < m.floor.context_comfortable ? 'Older messages summarised early' : '');
  function fillWindows() {
    const sizes = sizesFor(modelV);
    windowPick = choice({ name: 'window', id: 'model-window', label: 'Context window', value: String(windowV), disabled: !canModel || running,
      options: [...(m.auto_offered && modelV === m.default ? [{ value: 'auto', label: m.auto_now ? `Automatic (${n(m.auto_now)} tokens)` : 'Automatic',
        short: tooSmall(m.auto_now) || (m.loaded ? `Follows the model: ${n(m.loaded)} loaded` : 'Follows the model') }]
        : m.auto_offered ? [{ value: 'auto', label: 'Automatic', short: 'Follows the model' }] : []),
      ...sizes.map((s) => ({ value: String(s), label: `${n(s)} tokens`, short: tooSmall(s) }))],
      onPick: async (s) => {
        if (await put({ model: { default: modelV, context_length: sent(s) } }, windowRow)) windowV = sent(s);
        windowPick.setValue(String(windowV));
      } });
    if (!canModel) windowPick.dataset.off = '1';
    let ctl = windowRow.querySelector(':scope > .st-main > .st-control');
    if (!ctl) { ctl = h('div', { class: 'st-control' }); windowRow.querySelector(':scope > .st-main').append(ctl); }
    ctl.replaceChildren(windowPick);
  }
  paintModel();
  fillWindows();
  // Sub-agents (9 Dec; docs/subagents.md): shown to whoever manages Logos only (the server sends it to no one else).
  // Off unless switched on; in use after the restart, like the model.
  let subRow = null;
  if (v.subagents) {
    const subSw = toggle({ id: 'agent-subagents', label: 'Sub-agents', checked: !!v.subagents.value, disabled: !!v.subagents.locked,
      onChange: async (on) => { if (!await put({ subagents: on }, subRow)) subSw.input.checked = !on; } });
    if (v.subagents.locked) subSw.input.dataset.off = '1';
    subRow = setRow({ title: 'Sub-agents', labelFor: 'agent-subagents', short: 'Helpers it starts for part of a task.', cls: 'agent-subagents-row',
      keep: v.subagents.locked ? [v.subagents.locked] : [], control: subSw,
      more: ['Two at a time, three in a turn, 20 model requests each. They wait behind people and the house speaker.',
        'A turn that uses them takes longer.'] });
  }
  const model = group('Model', { label: 'Model', cls: 'agent-model', after: modelNote }, modelRow, ...(isAdmin() ? [windowRow] : []));

  // ── Chat ──────────────────────────────────────────────────────────────────────────────────
  const c = v.chat;
  // A name: the value with ›, its field in a form sheet (a dialog on a desktop) whose Save keeps it, at once.
  const nameRow = (o) => agentNameRow({ ...o, chat: c, put, fresh: () => v.chat });
  const nameR = nameRow({ id: 'chat-name', key: 'display_name', title: 'Name', label: 'Name', short: 'In Logos, and its name in chats.', max: 40,
    locked: c.display_name.locked, hint: () => `Default: ${c.display_name.default}.` });
  let echo = null, spkR = null;
  // Its name first on the page; how it sounds and listens under Voice; what it does on its own under Behaviour.
  const voiceRows = [], behaviourRows = subRow ? [subRow] : [];
  let echoRow = null;
  if (c.voice_echo) {
    const echoSw = toggle({ id: 'chat-echo', label: 'Show what it heard', checked: !!c.voice_echo.value, disabled: !!c.voice_echo.locked,
      onChange: async (on) => { if (!await put({ voice_echo: on }, echoRow)) echo.checked = !on; } });
    echo = echoSw.input;
    if (c.voice_echo.locked) echo.dataset.off = '1';
    echoRow = setRow({ title: 'Show what it heard', labelFor: 'chat-echo', short: 'The words of each voice note, before the answer.',
      keep: c.voice_echo.locked || [], control: echoSw });
    voiceRows.push(echoRow);
  }
  if (c.speaker_name) {
    spkR = nameRow({ id: 'chat-speaker', key: 'speaker_name', title: 'Name at the house speaker', label: 'Name at the house speaker', max: 20,
      short: 'The word that wakes the speaker for it.', locked: c.speaker_name.locked || (c.speaker_name.off ? OVERRULED : ''),
      hint: () => `The speaker wakes to "${(c.speaker_name.wake || [])[0] || `Hey ${c.speaker_name.value}`}". One or two words; "Hey" is added.` });
    voiceRows.push(spkR);
  }
  // Think before answering at the speaker (3 Dec): read by Logos on every turn, so it applies from the next
  // question, without a restart. Chats always think, as before.
  let thinkPick = null;
  if (c.speaker_think) {
    let thinkV = c.speaker_think.value, thinkRow = null;
    thinkPick = choice({ name: 'speaker-think', id: 'speaker-think', label: 'Think before answering at the speaker', value: thinkV,
      disabled: !!c.speaker_think.locked || !!(c.speaker_name && c.speaker_name.off),
      options: [{ value: 'asked', label: 'Only when asked', short: 'Fast; "think about it" makes it think' },
        { value: 'always', label: 'Always', short: 'Slower, every time' }],
      onPick: async (val) => {
        if (await put({ speaker_think: val }, thinkRow)) thinkV = val;
        thinkPick.setValue(thinkV);
      } });
    if (c.speaker_think.locked) thinkPick.dataset.off = '1';
    thinkRow = setRow({ title: 'Think before answering at the speaker', short: 'Thinking first is slower, and better for harder questions.',
      cls: 'speaker-think-row', keep: c.speaker_think.locked ? [c.speaker_think.locked] : [], control: thinkPick,
      more: ['Only when asked: it answers at once, in a sentence or two, unless you say "think about it" or "take your time" (in French "réfléchis bien" or "prends ton temps"); then it thinks first.',
        'Always: it thinks before every answer at the speaker. Slower, by a few seconds or more. Its answers in chats always think first, whatever is chosen here.'] });
    voiceRows.push(thinkRow);
  }
  // Ask after reading the web (10 Dec; docs/web-confirm.md): only for an agent that reads the
  // web. On unless switched off; in use after the restart.
  if (v.web_confirm) {
    let webRow = null;
    const webSw = toggle({ id: 'agent-web-confirm', label: 'Ask after reading the web', checked: !!v.web_confirm.value, disabled: !!v.web_confirm.locked,
      onChange: async (on) => { if (!await put({ web_confirm: on }, webRow)) webSw.input.checked = !on; } });
    if (v.web_confirm.locked) webSw.input.dataset.off = '1';
    webRow = setRow({ title: 'Ask after reading the web', labelFor: 'agent-web-confirm', short: 'Before it sends or changes things.', cls: 'agent-web-confirm-row',
      keep: v.web_confirm.locked ? [v.web_confirm.locked] : [], control: webSw,
      more: ['A web page can be written to steer an AI. After a search or a page, it asks you before messaging anyone, changing shared calendars, the house, scheduled jobs or files.',
        'Notes, your own calendar and adding to lists are not asked about.'] });
    behaviourRows.unshift(webRow);
  }
  // How the chat looks, here too (10 Dec: looked for in the chat's own settings before the main ones, "and she was
  // surprised it wasn't available from there"). Here it is this agent's own, over the one in Settings › Appearance.
  const lookNote = h('p', { class: 'when appearance-note', role: 'status' });
  // Its voices at the house speaker, changed here (speaker-voices.js): for an agent the speaker knows.
  const voiceNote = h('p', { class: 'when appearance-note agent-voice-note', role: 'status' });
  const voices = speakerVoices(voiceNote);
  const voiceSlot = slot();
  const nameGroup = group('', { label: 'Name', cls: 'agent-name' }, nameR);
  const voice = group('Voice', { label: 'Voice', cls: 'agent-voice', after: voiceNote }, ...voiceRows, ...voiceSlot.nodes);
  voice.hidden = !voiceRows.length;
  voices.load().then((d) => {
    const a = (d.agents || []).find((x) => x.name === name);
    if (!alive || !a) return;
    const draw = () => voiceSlot.fill(...voices.rows(a, draw));
    draw();
    voice.hidden = false;
  }).catch(() => {});
  const behaviour = behaviourRows.length ? group('Behaviour', { label: 'Behaviour', cls: 'agent-behaviour' }, ...behaviourRows) : null;
  // Its own block (11 Dec): the tiles are tall, and beside the other rows they made one column seven times the others.
  // Its colour, here too (it was only in Settings › Appearance › Colours, and looked for here): for those who may change it.
  const mine = agents.find((a) => a.name === name);
  const look = group('Chat look', { label: 'Chat look', cls: 'agent-look', after: lookNote },
    ...(mine ? [agentColourRow(mine, lookNote, 'Colour')] : []), ...yourMessages(lookNote, 'Only in this agent’s chat.', name, { inSheet: true }));
  // Day and night (16 Dec; they were lines in the agent's files): its clock, the hour a new conversation starts and
  // the nightly tidy-up of its brain. Sent to whoever manages Logos only; in use after the restart. (The raw
  // definition that stood here, several files' worth of yaml to read, is gone: what matters of it has a control.)
  let day = null;
  const dayEls = [];
  if (v.day) {
    const D = v.day, hh = (n) => `${String(n).padStart(2, '0')}:00`;
    let zones = [];
    try { zones = Intl.supportedValuesOf('timeZone'); } catch (e) { /* an old browser: the one it has */ }
    if (!zones.includes('UTC')) zones = ['UTC', ...zones];
    if (!zones.includes(D.timezone.value)) zones = [D.timezone.value, ...zones];
    let tzRow = null, tzV = D.timezone.value;
    const tzPick = choice({ name: 'agent-timezone', id: 'agent-timezone', label: 'Timezone', value: tzV, disabled: !!D.timezone.locked,
      options: zones.map((z) => ({ value: z, label: z.replace(/_/g, ' ') })),
      onPick: async (z) => { if (await put({ timezone: z }, tzRow)) tzV = z; else tzPick.setValue(tzV); } });
    tzRow = setRow({ title: 'Timezone', short: 'The clock for its day and its routines.', cls: 'agent-timezone-row', control: tzPick,
      keep: D.timezone.locked ? [D.timezone.locked] : [] });

    let resetRow2 = null, resetV = D.session_reset.on ? String(D.session_reset.hour) : 'off';
    const resetPick = choice({ name: 'agent-reset', id: 'agent-reset', label: 'New conversation each day', value: resetV, disabled: !!D.session_reset.locked,
      options: [{ value: 'off', label: 'Off' }, ...Array.from({ length: 24 }, (_, n) => ({ value: String(n), label: `After ${hh(n)}` }))],
      onPick: async (x) => {
        const body = { session_reset: x === 'off' ? { on: false, hour: D.session_reset.hour } : { on: true, hour: Number(x) } };
        if (await put(body, resetRow2)) resetV = x; else resetPick.setValue(resetV);
      } });
    resetRow2 = setRow({ title: 'New conversation each day', short: 'A fresh start at the first message after this hour.', cls: 'agent-reset-row', control: resetPick,
      keep: D.session_reset.locked ? [D.session_reset.locked] : [],
      more: ['Off: one conversation that keeps growing, and the oldest of it is dropped as the model’s window fills. What matters is in its brain either way.'] });

    // On or off and its time, in one small sheet: the row shows which.
    let tidyRow = null, tidy = { on: D.tidy.on, time: D.tidy.time };
    const tidyWords = () => (tidy.on ? (tidy.time || 'On') : 'Off');
    const tidyBtn = valueButton({ value: tidyWords(), label: 'Nightly tidy-up', cls: 'agent-tidy-open', disabled: !!D.tidy.locked, onOpen: () => {
      const on = h('input', { type: 'checkbox', id: 'agent-tidy-on', checked: tidy.on });
      const time = h('input', { type: 'time', id: 'agent-tidy-time', value: tidy.time || '03:00', step: '60', required: '', 'aria-label': 'Time' });
      const timeBox = h('div', { class: 'w-field' }, h('label', { for: 'agent-tidy-time', class: 'field-label' }, 'Each night at'), time);
      const show = () => { timeBox.hidden = !on.checked; time.disabled = !on.checked; };
      on.addEventListener('change', show); show();
      formSheet({ title: 'Nightly tidy-up', cls: 'agent-tidy-sheet',
        body: [h('label', { class: 'appearance-mode choice' }, on, h('span', {}, h('strong', {}, 'Tidy its brain each night'))), timeBox],
        onSave: async () => {
          const want = { on: on.checked, ...(on.checked && time.value ? { time: time.value } : {}) };
          if (!await put({ tidy: want }, tidyRow)) return (tidyRow.querySelector('.st-saved') || {}).textContent || 'Not saved.';
          tidy = { on: want.on, time: want.time || tidy.time };
          tidyBtn.setValue(tidyWords());
          return true;
        } });
    } });
    tidyRow = setRow({ title: 'Nightly tidy-up', short: 'Files what it learned that day into its brain.', cls: 'agent-tidy-row', control: tidyBtn,
      keep: D.tidy.locked ? [D.tidy.locked] : [],
      more: ['It uses the model for a few minutes: a time when nobody is chatting, and not the same minute as another agent’s.'] });
    dayEls.push(tzPick, resetPick, tidyBtn);
    day = group('Day and night', { label: 'Day and night', cls: 'agent-day' }, tzRow, resetRow2, tidyRow);
  }

  // ── The banner: saved, used once it restarts · Restart now ────────────────────────────────
  // At the top of the page, and on a phone it stays in view as the page scrolls. Restart now does what "Save and
  // restart" did: it asks, then waits for the agent to finish a reply it is writing, recreates it and shows how it went.
  const bannerText = h('p', { class: 'apply-status', role: 'status' });
  const restartBtn = h('button', { type: 'button', class: 'btn small apply-restart', onclick: () => restart() }, 'Restart now');
  // A restart asked for in Settings › Permissions that waits for the agent to be idle ("queued", 7 Dec: this page
  // showed nothing of it): said here, and it can be stopped by whoever may (the server checks; it says so if not).
  const stopWaitBtn = h('button', { type: 'button', class: 'btn small ghost apply-stop-wait', hidden: true, onclick: () => stopWait() }, 'Cancel');
  const bar = h('div', { class: 'apply-bar', hidden: true }, h('span', { class: 'apply-fill' }));
  const lines = h('pre', { class: 'apply-lines' });
  const linesBox = h('details', { class: 'routines-fold', hidden: true }, h('summary', {}, 'What it did'), lines);
  // A restart is a minute without replies: said where Restart now is offered, not behind an ⓘ.
  const restartNote = h('p', { class: 'apply-note' }, 'A restart means about a minute without replies.');
  const bannerEl = h('div', { class: 'apply-banner st-content', hidden: true, role: 'region', 'aria-label': 'Restart' },
    h('div', { class: 'apply-banner-main' }, bannerText, restartBtn, stopWaitBtn), restartNote, bar, linesBox);
  let job = v.apply || { state: 'idle' };
  // A restart that ended a while ago (Logos keeps the last one) is not news on a page opened later.
  if (['done', 'failed'].includes(job.state) && job.finished && Date.now() / 1000 - job.finished > 120) job = { state: 'idle' };
  function banner() {
    clearTimeout(hideDone);
    const state = job.state || 'idle';
    running = ['waiting', 'restarting'].includes(state);
    const queued = state === 'queued';
    const show = running || queued || v.pending || state === 'failed' || state === 'done';
    bannerEl.hidden = !show;
    bannerEl.dataset.state = state;
    stopWaitBtn.hidden = !queued;
    bannerEl.classList.toggle('busy', running || queued);
    bannerEl.classList.toggle('bad', state === 'failed');
    bannerEl.classList.toggle('good', state === 'done' && !v.pending);
    restartBtn.hidden = running || queued || !v.pending;
    restartNote.hidden = restartBtn.hidden;
    restartBtn.textContent = state === 'failed' ? 'Try again' : 'Restart now';
    bar.hidden = !running && !queued && state !== 'done';
    bar.classList.toggle('waiting', state === 'waiting' || queued);
    bar.firstChild.style.width = state === 'done' ? '100%' : state === 'restarting' ? `${Math.min(95, 5 + (job.seconds || 0) * 1.2)}%` : '5%';
    lines.textContent = (job.lines || []).join('\n');
    linesBox.hidden = !(job.lines || []).length;
    if (running) bannerText.textContent = `${job.message || ''} (${job.seconds || 0} s)`;
    else if (queued) bannerText.textContent = `Waiting for ${v.display_name} to be idle to restart, asked from Settings › Permissions.`;
    else if (state === 'failed') bannerText.textContent = job.message || 'It could not be restarted.';
    else if (state === 'done' && !v.pending) bannerText.textContent = job.message || `${v.display_name} is back, with the new settings.`;
    else bannerText.textContent = `Saved. Applies when ${v.display_name} restarts.`;
    for (const el of editable()) el.disabled = running || el.dataset.off === '1';
    // Back with the new settings: the banner says so for a moment, then goes (it stays while "What it did" is open).
    if (state === 'done' && !v.pending) hideDone = setTimeout(() => { if (!linesBox.open) { job = { state: 'idle' }; banner(); } }, 6000);
  }
  async function restart() {
    if (!await ask({ title: `Restart ${v.display_name}?`, text: 'It does not reply for about a minute. If it is writing a reply now, Logos waits for it to finish.', yes: 'Restart' })) return;
    const r = await api(`/api/v2/agents/${name}/settings/apply`, { method: 'POST' }).catch(() => null);
    const d = r ? await r.json().catch(() => ({})) : {};
    if (!r || r.status !== 202) { job = { state: 'failed', message: d.message || 'It could not be restarted just now.' }; banner(); return; }
    follow(d);
  }
  async function stopWait() {
    const r = await api('/api/v2/permissions/restart/cancel', { method: 'POST', body: { agent: v.name, ...(job.household ? { household: job.household } : {}) } }).catch(() => null);
    const d = r ? await r.json().catch(() => ({})) : {};
    if (!alive) return;
    if (r && r.ok) { follow({ state: 'idle' }); return; }
    if (r && r.status === 409) { follow(await getJSON(`/api/v2/agents/${name}/settings/apply`).catch(() => ({ state: 'idle' }))); return; }   // it began, or is over
    bannerText.textContent = d.message || 'That could not be stopped just now.';
  }
  // Progress: about a minute; the bar fills over 75 seconds and waits at the end.
  function follow(next) {
    job = next;
    if (job.state === 'done') v.pending = false;
    banner();
    clearTimeout(poll);
    if ((running || job.state === 'queued') && alive) poll = setTimeout(async () => {
      const got = await getJSON(`/api/v2/agents/${name}/settings/apply`).catch(() => job);
      if (alive) follow(got);
    }, 2000);
  }
  // Everything that changes a setting, held still while the agent restarts (not Earlier versions).
  const editable = () => [soulRow.querySelector('.soul-edit'), resetRow.button, modelPick, windowPick, nameR.opener, echo, spkR && spkR.opener, thinkPick, ...dayEls].filter(Boolean);
  for (const el of editable()) if (el.disabled) el.dataset.off = '1';
  if (!canModel) modelPick.dataset.off = '1';

  drawSoul();
  drawChanges();
  const title = h('h1', { class: 'agents-title visually-hidden' }, `${v.display_name}: settings`);   // the agent bar says it (UI review, 28 Nov)
  root.replaceChildren(h('div', { class: 'page agents-page agent-settings' }, agentBar(agent, 'settings', agents), title, bannerEl, downNote,
    h('div', { class: 'st-layout' }, h('div', { class: 'settings-cards' }, blocks(
      h('div', { class: 'agent-col' }, startIt ? power : null, nameGroup, personality, model, day, history, startIt ? null : power),
      h('div', { class: 'agent-col' }, voice, behaviour, look, isAdmin() ? block('agent-glance', glanceRow(name).el) : null))))));     // disk and prompt figures: whoever manages Logos only (13 Dec)
  // The longer words of the row pointed at or focused, beside the page on a desktop (setting.js).
  const lay = root.querySelector('.st-layout');
  lay.append(sidePanel(lay.firstChild, lay));
  if (job.state !== 'idle') follow(job); else banner();
  reveal(root);                // a Settings search result led here: its row, in view and highlighted
  return () => { alive = false; clearTimeout(poll); clearTimeout(hideDone); voices.stop(); };
}
