// Agent settings (story E6): an agent's personality, model and chat settings, for the people it belongs
// to (and whoever manages Logos). Reached from the agent's menu (Chat | Brain | Routines | Settings) and
// from its Routines page: #/agents/<name>/settings. The choices are kept on this machine, outside the
// public repo (gateway/agent_settings.py); "Save and restart" recreates the agent's sandbox from them,
// the same as scripts/logos-agent up. See docs/agent-settings.md.
import { h, api, getJSON, loading, when, ask, modelName, sheet } from './util.js';
import { agentBar } from './agents-void.js';
import { setRow, intro, group, actionRow, button, openRow, valueButton, choice, toggle, sidePanel, blocks } from './setting.js';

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

export async function agentSettingsView(root, name) {
  let alive = true, ready = false, running = false;
  let poll = null;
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
  const agent = agents.find((a) => a.name === name) || { name, display_name: v.display_name };
  document.title = `${v.display_name}: settings · Logos`;


  // The page (Greg, 3 Dec): one line at the top, then groups of rows as on every Settings page; the longer words behind
  // ⓘ on a phone, in the side panel on a desktop (setting.js). What costs memory and the restart's minute stay in view.
  // ── Personality ───────────────────────────────────────────────────────────────────────────
  const soul = h('textarea', { id: 'soul-text', class: 'soul-text', rows: '14', spellcheck: 'true', maxlength: String(v.soul.limit), 'aria-label': 'Personality and instructions' });
  soul.value = v.soul.text;
  const count = h('span', { class: 'when soul-count' });
  const preview = h('div', { class: 'soul-preview', hidden: true });
  const soulNote = h('p', { class: 'when', role: 'status' });
  const recount = () => {
    count.textContent = `${n(soul.value.length)} of ${n(v.soul.limit)} characters`;
    count.classList.toggle('bad', soul.value.length > v.soul.limit);
    if (!preview.hidden) preview.replaceChildren(diffView(v.soul.text, soul.value));
    dirty();
  };
  soul.addEventListener('input', recount);
  const showPreview = () => {
    preview.hidden = !preview.hidden;
    previewBtn.textContent = preview.hidden ? 'Preview changes' : 'Hide preview';
    if (!preview.hidden) preview.replaceChildren(diffView(v.soul.text, soul.value));
  };
  const previewBtn = h('button', { type: 'button', class: 'btn quiet small', onclick: showPreview }, 'Preview changes');
  const resetBtn = h('button', { type: 'button', class: 'btn quiet small danger-text', onclick: async () => {
    if (!await ask({ title: 'Back to the default personality?', text: 'The one in use now is kept in the history, so you can restore it.', yes: 'Reset' })) return;
    await save({ soul_reset: true }, soulNote, 'Back to the default.');
  } }, 'Reset to default');
  // The editor opens under its row with Edit: the text is long, and only wanted when it is changed.
  const editor = h('div', { class: 'st-form soul-editor', hidden: true },
    soul, h('div', { class: 'row soul-tools' }, count, previewBtn, resetBtn), preview, soulNote);
  const editBtn = button('Edit', () => {
    editor.hidden = !editor.hidden;
    editBtn.textContent = editor.hidden ? 'Edit' : 'Close';
    editBtn.setAttribute('aria-expanded', String(!editor.hidden));
    if (!editor.hidden) soul.focus({ preventScroll: true });
  }, { cls: 'soul-edit', attrs: { 'aria-expanded': 'false', 'aria-controls': 'soul-text' } });
  const soulRow = setRow({ title: 'Personality', short: v.soul.custom ? 'Your own version' : 'The default', cls: 'soul-row', control: editBtn, after: editor,
    more: `How ${v.display_name} talks and what it should keep in mind. The rules every agent follows (its brain, honesty, the tools it has) are added by Logos and stay the same.` });
  const soulShort = () => soulRow.querySelector('.st-short');
  const historyRow = openRow({ title: 'Earlier versions', short: 'None yet', cls: 'soul-history', onOpen: () => openHistory() });

  function versionsList(close) {
    const rows = v.soul.history || [];
    if (!rows.length) return h('p', { class: 'when' }, 'None yet: each saved version is kept here (the last 20).');
    return h('div', { class: 'rows' }, ...rows.map((r, i) => {
      const shown = h('div', { class: 'soul-old', hidden: true });
      const what = { edited: 'Edited', restored: 'Restored', default: 'The default' }[r.what] || r.what;
      return h('div', { class: 'row-item soul-version' },
        h('span', { class: 'row-main' }, `${what}${i === 0 && v.soul.custom ? ' · in use' : ''}`),
        h('span', { class: 'row-meta' }, [when(r.ts), r.by ? `by ${r.by}` : '', `${n(r.chars)} characters`].filter(Boolean).join(' · ')),
        h('div', { class: 'row' },
          h('button', { type: 'button', class: 'btn quiet small', onclick: async (e) => {
            if (!shown.hidden) { shown.hidden = true; e.target.textContent = 'Compare with the text above'; return; }
            const d = await getJSON(`/api/v2/agents/${name}/settings/soul/${r.id}`).catch(() => null);
            shown.replaceChildren(d ? diffView(soul.value, d.text) : h('p', { class: 'when' }, 'That version could not be loaded.'));
            shown.hidden = false; e.target.textContent = 'Hide';
          } }, 'Compare with the text above'),
          h('button', { type: 'button', class: 'btn quiet small', disabled: running || null, onclick: async () => {
            if (!await ask({ title: 'Restore this version?', text: 'It replaces the text above. The one in use now stays in the history.', yes: 'Restore' })) return;
            if (close) close();
            await save({ soul_restore: r.id }, soulNote, 'Restored.');
          } }, 'Restore')),
        shown);
    }));
  }
  function openHistory() {
    let close = null;
    const box = h('div', { class: 'soul-history-list' });
    close = sheet({ title: 'Earlier versions', body: [h('p', { class: 'when' }, 'Compare one with the text in use, or restore it.'), box] });
    box.replaceChildren(versionsList(close));
  }
  function drawSoul() {
    const s = soulShort();
    if (s) s.textContent = v.soul.custom ? 'Your own version' : 'The default';
    resetBtn.hidden = !v.soul.custom;
    const k = (v.soul.history || []).length;
    const hs = historyRow.querySelector('.st-short');
    if (hs) hs.textContent = k ? `${k} kept` : 'None yet';
  }
  const personality = group('Personality', { label: 'Personality', cls: 'agent-soul' }, soulRow, historyRow);

  // ── Model ─────────────────────────────────────────────────────────────────────────────────
  const m = v.model;
  const modelNote = h('p', { class: 'when', role: 'status' });
  const choices = m.choices.length ? m.choices : [{ id: m.default, loaded: null, vision: m.vision, max_context: 0 }];
  const tagsOf = (c) => [c.loaded ? 'loaded' : c.loaded === false ? 'not loaded' : '', c.vision ? 'sees photos' : '',
    c.max_context ? `up to ${n(c.max_context)} tokens` : ''].filter(Boolean).join(' · ');
  const canModel = m.local && m.server_up && !m.locked;
  let modelV = m.default, windowV = m.context_length;
  const why = m.locked ? m.locked
    : !m.local ? 'This agent does not use the local model server, so its model is not changed here.'
      : !m.server_up ? 'The AI computer is not answering, so the models cannot be listed or changed now.' : '';
  const modelPick = choice({ name: 'model', id: 'model-pick', label: 'Model', value: modelV, disabled: !canModel,
    options: choices.map((c) => ({ value: c.id, label: `${modelName(c.id)}${c.id === m.definition.default ? ' (default)' : ''}`, short: tagsOf(c) })),
    onPick: (id) => { modelV = id; paintModel(); fillWindows(); } });
  const modelRow = setRow({ title: 'Model', short: 'Writes its answers', cls: 'model-row', control: modelPick, keep: why ? [why] : [],
    more: 'The model on the AI computer that writes its answers. Loaded models answer at once; another one is loaded first, which takes a little while.' });
  const paintModel = () => { const s = modelRow.querySelector('.st-short'); if (s) s.textContent = tagsOf(choices.find((x) => x.id === modelV) || {}) || 'Writes its answers'; };
  const windowRow = setRow({ title: 'Context window', short: 'How much of a conversation it holds at once.', cls: 'window-row',
    keep: 'Bigger remembers more, but is slower and needs more graphics memory.',
    more: ['How much of a conversation it can hold at once, in tokens.',
      'Bigger remembers more of a long chat but needs more graphics memory and is slower. Its rules and memory take about 8,000 tokens.'] });
  let windowPick = null;
  function fillWindows() {
    const c = choices.find((x) => x.id === modelV) || {};
    const sizes = [...new Set([...m.context_choices, m.context_length])].sort((a, b) => a - b)
      .filter((s) => !c.max_context || s <= c.max_context);
    if (!sizes.includes(windowV)) windowV = sizes[sizes.length - 1];
    windowPick = choice({ name: 'window', id: 'model-window', label: 'Context window', value: String(windowV), disabled: !canModel || running,
      options: sizes.map((s) => ({ value: String(s), label: `${n(s)} tokens${s === m.definition.context_length ? ' (default)' : ''}` })),
      onPick: (s) => { windowV = Number(s); dirty(); } });
    let ctl = windowRow.querySelector(':scope > .st-main > .st-control');
    if (!ctl) { ctl = h('div', { class: 'st-control' }); windowRow.querySelector(':scope > .st-main').append(ctl); }
    ctl.replaceChildren(windowPick);
    dirty();
  }
  paintModel();
  fillWindows();
  const model = group('Model', { label: 'Model', cls: 'agent-model', after: modelNote }, modelRow, windowRow);

  // ── Chat ──────────────────────────────────────────────────────────────────────────────────
  const c = v.chat;
  // A name: the value with ›, its field in a sheet (a dialog on a desktop); the page's Save keeps it.
  const nameRow = (input, { title, label, short, hint, locked }) => {
    const btn = valueButton({ value: input.value || '—', label, disabled: !!locked, cls: `${input.id}-open`, onOpen: () => {
      sheet({ title, body: h('div', { class: 'st-form' }, h('label', { for: input.id, class: 'field-label' }, label), input,
        hint ? h('p', { class: 'when' }, hint) : null),
      onClose: () => { btn.setValue(input.value.trim() || '—'); dirty(); } });
      setTimeout(() => input.focus(), 0);
    } });
    input.addEventListener('input', () => { btn.setValue(input.value.trim() || '—'); dirty(); });
    const row = setRow({ title, short, keep: locked ? [locked] : [], control: btn });
    row.opener = btn;
    return row;
  };
  const dn = h('input', { type: 'text', id: 'chat-name', maxlength: '40', value: c.display_name.value, disabled: c.display_name.locked ? '' : null });
  const nameR = nameRow(dn, { title: 'Name', label: 'Name', short: 'In Logos, and its name in chats.', locked: c.display_name.locked,
    hint: `Shown in Logos and as its name in chats. Default: ${c.display_name.default}.` });
  let echo = null, spk = null, echoSw = null, spkR = null;
  const chatRows = [nameR];
  if (c.voice_echo) {
    echoSw = toggle({ id: 'chat-echo', label: 'Show what it heard', checked: !!c.voice_echo.value, disabled: !!c.voice_echo.locked, onChange: () => dirty() });
    echo = echoSw.input;
    chatRows.push(setRow({ title: 'Show what it heard', labelFor: 'chat-echo', short: 'The words of each voice note, before the answer.',
      more: 'The words of each voice note, before the answer, so you can tell it heard you right.', keep: c.voice_echo.locked || [], control: echoSw }));
  }
  if (c.speaker_name) {
    spk = h('input', { type: 'text', id: 'chat-speaker', maxlength: '20', value: c.speaker_name.value, disabled: c.speaker_name.locked ? '' : null });
    spkR = nameRow(spk, { title: 'Name at the house speaker', label: 'Name at the house speaker', short: 'The word that wakes the speaker for it.', locked: c.speaker_name.locked,
      hint: `The speaker wakes to "${(c.speaker_name.wake || [])[0] || `Hey ${c.speaker_name.value}`}". One or two words; "Hey" is added.` });
    chatRows.push(spkR);
  }
  chatRows.push(openRow({ title: 'Speaker voice', short: 'In Settings › Speaker', href: '#/settings/speaker', cls: 'speaker-link' }));
  const chat = group('Chat', { label: 'Chat', cls: 'agent-chat' }, ...chatRows);

  // ── Save, and restart ─────────────────────────────────────────────────────────────────────
  const status = h('p', { class: 'apply-status', role: 'status' });
  const bar = h('div', { class: 'apply-bar', hidden: true }, h('span', { class: 'apply-fill' }));
  const lines = h('pre', { class: 'apply-lines' });
  const linesBox = h('details', { class: 'routines-fold st-content', hidden: true }, h('summary', {}, 'What it did'), lines);
  const saveRow = actionRow({ title: 'Save', short: 'Kept, and used when it next restarts.', label: 'Save', onClick: () => saveAll(false), cls: 'apply-save' });
  // A restart means a minute without replies: a warning, so in view.
  const goRow = actionRow({ title: 'Restart', short: 'Changes are used once it restarts.', label: 'Save and restart', onClick: () => saveAll(true), cls: 'apply-go',
    keep: 'A restart means about a minute without replies.',
    more: `Changes are used once ${v.display_name} restarts. That takes about a minute, and it does not reply meanwhile; `
      + 'if it is writing a reply, Logos waits for it to finish first. Its memory, brain and chats are kept.' });
  const saveBtn = saveRow.button, goBtn = goRow.button;
  const apply = group('Apply', { label: 'Apply', cls: 'apply-card', after: [status, bar, linesBox] }, goRow, saveRow);

  // What changed on the page since it was loaded or saved.
  function changes() {
    const out = {};
    const vm = v.model, vc = v.chat;
    if (soul.value !== v.soul.text) out.soul = soul.value;
    if (canModel && (modelV !== vm.default || Number(windowV) !== vm.context_length)) out.model = { default: modelV, context_length: Number(windowV) };
    if (!vc.display_name.locked && dn.value.trim() !== vc.display_name.value) out.display_name = dn.value;
    if (echo && !vc.voice_echo.locked && echo.checked !== vc.voice_echo.value) out.voice_echo = echo.checked;
    if (spk && !vc.speaker_name.locked && spk.value.trim() !== vc.speaker_name.value) out.speaker_name = spk.value;
    return out;
  }
  function dirty() {
    if (!ready) return;
    const k = Object.keys(changes()).length;
    saveBtn.disabled = running || !k;
    goBtn.disabled = running;
    goBtn.textContent = k ? 'Save and restart' : 'Restart';
    if (!running) status.textContent = k ? `${k === 1 ? 'One change' : `${k} changes`} not saved yet.` : v.pending ? 'Saved, but not in use until the agent restarts.' : '';
    status.classList.toggle('attention', !running && (k > 0 || v.pending));
  }

  async function put(body, note) {
    let r = await api(`/api/v2/agents/${name}/settings`, { method: 'PUT', body }).catch(() => null);
    let d = r ? await r.json().catch(() => ({})) : {};
    if (r && r.status === 409 && d.error === 'confirm') {
      const text = (d.warnings || []).map((w) => w.text).join('\n\n');
      if (!await ask({ title: 'Change the model?', text, yes: 'Change it' })) { note.textContent = 'Not changed.'; return false; }
      r = await api(`/api/v2/agents/${name}/settings`, { method: 'PUT', body: { ...body, confirm: true } }).catch(() => null);
      d = r ? await r.json().catch(() => ({})) : {};
    }
    if (!r || !r.ok) { note.textContent = d.message || 'Not saved: Logos did not answer.'; return false; }
    v = { ...v, ...d };
    soul.value = v.soul.text;
    drawSoul(); recount();
    const warn = (d.warnings || []).filter((w) => !w.confirm).map((w) => w.text);
    modelNote.textContent = warn.join(' ');
    return true;
  }
  async function save(body, note, done) {
    if (await put(body, note)) { note.textContent = done; dirty(); }
  }
  async function saveAll(restart) {
    const body = changes();
    if (Object.keys(body).length) {
      status.textContent = 'Saving…';
      if (!await put(body, status)) return;
      status.textContent = 'Saved.';
    }
    if (!restart) { dirty(); return; }
    if (!await ask({ title: `Restart ${v.display_name}?`, text: 'It does not reply for about a minute. If it is writing a reply now, Logos waits for it to finish.', yes: 'Restart' })) { dirty(); return; }
    const r = await api(`/api/v2/agents/${name}/settings/apply`, { method: 'POST' }).catch(() => null);
    const d = r ? await r.json().catch(() => ({})) : {};
    if (!r || r.status !== 202) { status.textContent = d.message || 'It could not be restarted just now.'; return; }
    follow(d);
  }

  // Everything that changes a setting, held still while the agent restarts (not Earlier versions, not Apply).
  const editable = () => [soul, previewBtn, resetBtn, editBtn, modelPick, windowPick, nameR.opener, dn, echo, spk, spkR && spkR.opener].filter(Boolean);
  // Progress: about a minute; the bar fills over 75 seconds and waits at the end.
  function follow(job) {
    running = ['waiting', 'restarting'].includes(job.state);
    bar.hidden = !running && job.state !== 'done';
    bar.classList.toggle('waiting', job.state === 'waiting');
    bar.firstChild.style.width = job.state === 'done' ? '100%' : job.state === 'restarting' ? `${Math.min(95, 5 + (job.seconds || 0) * 1.2)}%` : '5%';
    if (job.state !== 'idle') {
      status.textContent = `${job.message || ''}${running ? ` (${job.seconds || 0} s)` : ''}`;
      status.classList.toggle('bad', job.state === 'failed');
      status.classList.toggle('good', job.state === 'done');
    }
    lines.textContent = (job.lines || []).join('\n');
    linesBox.hidden = !(job.lines || []).length;
    for (const el of editable()) el.disabled = running || (el.dataset.off === '1');
    saveBtn.disabled = goBtn.disabled = running;
    if (running && alive) poll = setTimeout(async () => {
      const next = await getJSON(`/api/v2/agents/${name}/settings/apply`).catch(() => job);
      if (!alive) return;
      if (next.state === 'done') v.pending = false;
      follow(next);
    }, 2000);
    else if (job.state === 'done' || job.state === 'failed') { running = false; for (const el of editable()) el.disabled = el.dataset.off === '1'; dirty(); status.textContent = job.message || ''; }
  }

  for (const el of editable()) if (el.disabled) el.dataset.off = '1';
  ready = true;
  drawSoul(); recount();
  const title = h('h1', { class: 'agents-title visually-hidden' }, `${v.display_name}: settings`);   // the agent bar says it (UI review, 28 Nov)
  root.replaceChildren(h('div', { class: 'page agents-page agent-settings' }, agentBar(agent, 'settings', agents), title,
    h('div', { class: 'st-layout' }, h('div', { class: 'settings-cards' }, blocks(
      intro({ title: v.display_name, short: v.shared ? 'Shared: everyone it belongs to can change these.' : `What ${v.display_name} is like, and how it answers.`,
        more: `Its personality, the model that writes its answers, and how it shows in chats. Changes are used once ${v.display_name} restarts.` }),
      personality, model, chat, apply)))));
  // The longer words of the row pointed at or focused, beside the page on a desktop (setting.js).
  const lay = root.querySelector('.st-layout');
  lay.append(sidePanel(lay.firstChild, lay));
  if (v.apply && v.apply.state !== 'idle') follow(v.apply);
  return () => { alive = false; clearTimeout(poll); };
}
