// Settings › Quick commands (Greg, 1 Dec): light commands Logos does at once, without the agent
// (gateway/fast_home_api.py). The switch for the household, the household's quick commands, what the speaker heard
// and did not understand, the last few it did (Undo while it still can). Anyone in the household sees and changes them.
// 3 Dec (Greg: "commands understand multiple wordings", and the wordings the speaker mishears added by hand): each
// command is one line, what it does and how many phrases; its own page (#/settings/quick/<id>) has the phrases that
// do it (each removable, "Add a phrase" checked as the speaker's words are), what it does (lights and rooms, on or
// off, brightness), and Delete. "Heard but not understood": one tap makes it a phrase of a command, or a new one.
// 3 Dec: a command may set one of the house's scenes instead ("What it does" › Does: Lights or Scene), and the agent
// may have taught one that adds a fixed item to a household list ("we're out of milk"): shown like the others, its
// phrases editable, what it does said in words (delete it to change that).
// The same rows as every Settings page (setting.js): one line each, a switch, a value with ›, or a small button.
import { h, api, getJSON, when, loading, emptyState, sheet, ask } from './util.js';
import { setRow, group, button, actionRow, openRow, valueButton, toggle, choice, intro, blocks, overrule } from './setting.js';

const PATH = '/api/v2/quick-commands';
const HREF = '#/settings/quick';
const SOURCE = { learned: 'Learnt from the agent', corrected: 'Corrected by you', you: 'Added by you', blocked: 'Undone twice' };
const LEVELS = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100];
let handOn = '';                    // "New command from this": the words heard, for the new command's page

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const title = (c) => `${c.what.charAt(0).toUpperCase()}${c.what.slice(1)} · ${c.how}`;

async function send(method, path, payload) {
  const r = await api(path, { method, body: payload }).catch(() => null);
  const out = r ? await r.json().catch(() => ({})) : {};
  return { ok: !!(r && r.ok), status: r ? r.status : 0, out };
}

// The title of a command's page, for the phone's top bar.
export function quickTitle(sub) {
  return sub === 'new' ? 'New quick command' : 'Quick command';
}

export function quickCommandsPage(body, sub = '', wide = false) {
  if (sub === 'new') return commandPage(body, null, wide);
  if (sub) return commandPage(body, decodeURIComponent(sub), wide);
  return listPage(body);
}

// ── the list ─────────────────────────────────────────────────────────────────────────────────

function listPage(body) {
  let alive = true, data = null, timer = null, close = null;
  const msg = h('p', { class: 'when', role: 'status' });
  const sw = toggle({ id: 'qc-on', label: 'Quick commands', onChange: async (on, e) => {
    e.target.disabled = true;
    await change('PUT', PATH, { enabled: on }, on ? 'Quick commands are on.' : 'Quick commands are off: the agent does every request.');
    e.target.disabled = !!(data && data.lowered);
  } });
  const sw_ = sw.input;
  const commands = h('div', { class: 'rows qc-commands' }, loading('rows', 2));
  const heard = h('div', { class: 'rows qc-heard' }, loading('rows', 1));
  const recent = h('div', { class: 'rows qc-recent' }, loading('rows', 2));
  const blocked = h('div', { class: 'rows qc-blocked' });
  const heardGroup = group('Heard but not understood', { list: heard, cls: 'qc-heard-group',
    note: 'Said at the speaker, sounded like a light command. Kept here for 30 days.' });
  const blockedGroup = group('Left to the agent', { list: blocked, cls: 'qc-blocked-group', note: 'Undone twice, so the agent does these.' });
  body.replaceChildren(blocks(
    group('', { label: 'Quick commands' },
      setRow({ title: 'Quick commands', labelFor: 'qc-on', cls: 'qc-switch', short: 'Simple light commands done at once, without the agent.',
        more: ['Simple light commands (“kitchen lights off”, “dim the lounge”, “is the hall light on?”) are done at once, at the speaker and in the chat, without waiting for the agent. Say “undo” or “no, the lounge” within two minutes to put one right.',
          'A command below does one thing with any of its phrases: add the ways the speaker mishears it too (“the disk lights”).',
          h('p', { id: 'qc-on-help' }, 'Off: the agent works out every request itself, a little slower.')],
        control: sw })),
    group('Commands', { list: commands, cls: 'qc-commands-group' }),
    heardGroup,
    group('Last quick commands', { list: recent }),
    blockedGroup,
    msg));

  async function change(method, path, payload, done) {
    msg.textContent = 'Saving…';
    const { ok, out } = await send(method, path, payload);
    // An answer to a change is the list alone: whether the house is on, and whether Permissions overrules, stay as loaded.
    if (out.commands) { data = { ...out, house: out.house ?? (data || {}).house, lowered: out.lowered ?? (data || {}).lowered }; draw(); }
    if (!ok) { msg.textContent = out.message || 'That did not work just now.'; return false; }
    msg.textContent = out.message || done;
    return true;
  }

  function commandRow(c) {
    const n = c.phrases.length;
    return openRow({ title: title(c), short: [plural(n, 'phrase'), c.uses ? `used ${plural(c.uses, 'time')}` : ''].filter(Boolean).join(' · '),
      href: `${HREF}/${encodeURIComponent(c.id)}`, cls: 'qc-command', attrs: { 'data-id': c.id }, label: `${title(c)}: ${plural(n, 'phrase')}` });
  }

  // "Add to…": a sheet with the commands to add it to, and a new one.
  function addTo(item) {
    const note = h('p', { class: 'when', role: 'status' });
    const pick = (c) => openRow({ title: title(c), short: plural(c.phrases.length, 'phrase'), cls: 'qc-pick', attrs: { 'data-id': c.id },
      onOpen: async (e) => {
        e.currentTarget.disabled = true;
        note.textContent = 'Adding…';
        const { ok, out } = await send('POST', `${PATH}/commands/${encodeURIComponent(c.id)}/phrases`, { text: item.text });
        if (!ok) { note.textContent = out.message || 'That did not work just now.'; e.currentTarget.disabled = false; return; }
        data = out; draw();
        msg.textContent = `“${item.text}” now does ${c.what} · ${c.how}.`;
        if (close) close();
      } });
    const fresh = openRow({ title: 'New command from this', short: 'Pick what it does', cls: 'qc-new-from',
      onOpen: () => { handOn = item.text; if (close) close(); location.hash = `${HREF}/new`; } });
    close = sheet({ title: `“${item.text}”`, onClose: () => { close = null; },
      body: h('div', { class: 'st-details' }, h('p', { class: 'when' }, 'Make it one of the ways a command is said:'),
        group('', { label: 'Add to a command' }, ...(data.commands || []).map(pick), fresh), note) });
  }

  function heardRow(item) {
    return setRow({ title: `“${item.text}”`, short: `${plural(item.count, 'time')} · ${when(item.last)}`, cls: 'qc-heard-row', attrs: { 'data-key': item.key },
      control: h('span', { class: 'qc-btns' },
        button('Add to…', () => addTo(item), { cls: 'qc-add-to', attrs: { 'aria-label': `Add “${item.text}” to a command` } }),
        button('✕', async (e) => {
          e.currentTarget.disabled = true;
          await change('POST', `${PATH}/heard/forget`, { key: item.key }, 'Taken off the list.');
        }, { cls: 'qc-heard-x', attrs: { 'aria-label': `Take “${item.text}” off the list`, title: 'Take it off the list' } })) });
  }

  function recentRow(a) {
    const said = [when(a.at), a.who, a.undone ? 'undone' : ''].filter(Boolean).join(' · ');
    return setRow({ title: a.does, short: `“${a.phrase}” · ${said}`, cls: 'qc-row', attrs: { 'data-id': a.id },
      control: a.can_undo ? button('Undo', async (e) => {
        e.target.disabled = true;
        if (!await change('POST', `${PATH}/undo`, { id: a.id }, 'Put back.')) e.target.disabled = false;
      }, { attrs: { 'aria-label': `Undo ${a.does}` } }) : null });
  }

  function blockedRow(p) {
    return setRow({ title: `“${p.phrase}”`, short: SOURCE.blocked, cls: 'qc-row', attrs: { 'data-key': p.key },
      control: button('Remove', async (e) => {
        e.target.disabled = true;
        if (!await change('POST', `${PATH}/forget`, { key: p.key }, 'Removed: done at once again.')) e.target.disabled = false;
      }, { danger: true, attrs: { 'aria-label': `Remove ${p.phrase}` } }) });
  }

  function draw() {
    if (!data || !alive) return;
    // Quick commands turned off in Settings › Permissions for every agent of the household that has the lights: the
    // household's own switch then does nothing, so it shows off and greyed, and what was chosen here is kept.
    overrule(sw, !!data.lowered, { value: data.enabled, disabled: !data.house,
      text: 'Turned off in Settings › Permissions by whoever manages Logos, for every agent here: the agents do every request themselves until it is turned back on there. What was chosen here is kept.' });
    if (!data.house) msg.textContent = 'Home Assistant is not on for your household, so there are no quick commands.';
    const cmds = data.commands || [];
    commands.replaceChildren(...cmds.map(commandRow),
      actionRow({ title: 'New command', short: 'Pick the lights, then the words that do it.', label: 'New', cls: 'qc-new', btnCls: 'qc-new-btn',
        btnAttrs: { 'aria-label': 'New command', disabled: data.house ? null : '' }, onClick: () => { handOn = ''; location.hash = `${HREF}/new`; } }));
    const hs = data.heard || [];
    heardGroup.hidden = !hs.length;
    heard.replaceChildren(...hs.map(heardRow), ...(hs.length ? [actionRow({ title: 'Clear the list', short: plural(hs.length, 'thing') + ' heard', label: 'Clear', danger: true, cls: 'qc-clear',
      onClick: async (e) => { e.target.disabled = true; await change('POST', `${PATH}/heard/forget`, {}, 'Cleared.'); } })] : []));
    recent.replaceChildren(...(data.recent.length ? data.recent.map(recentRow)
      : [emptyState({ icon: 'bulb', heading: 'None yet', text: 'Light commands done at once show here for a while.' })]));
    const bs = (data.phrases || []).filter((p) => p.source === 'blocked');
    blockedGroup.hidden = !bs.length;
    blocked.replaceChildren(...bs.map(blockedRow));
  }

  const load = () => getJSON(PATH).then((d) => { data = d; draw(); })
    .catch(() => commands.replaceChildren(h('p', { class: 'none' }, 'Quick commands could not be loaded just now.')));
  load();
  timer = setInterval(() => { if (alive && !close && document.visibilityState === 'visible') load(); }, 20000);   // Undo goes when the window ends
  return () => { alive = false; clearInterval(timer); if (close) close(); };
}

// ── one command (or a new one) ───────────────────────────────────────────────────────────────

function commandPage(body, id, wide) {
  let alive = true, close = null, data = null, house = null;
  const isNew = id === null;
  // A new command's choices, kept here until it is made.
  const draft = { kind: 'lights', scene: '', entities: [], on: true, brightness: null, phrases: handOn ? [handOn] : [] };
  handOn = '';
  const msg = h('p', { class: 'when', role: 'status' });
  const box = blocks({ cls: 'qc-one' }, loading('rows', 4));
  body.replaceChildren(...(wide ? [h('a', { href: HREF, class: 'st-back qc-back' }, '‹ All quick commands')] : []), box);

  const cmd = () => (isNew ? null : (data.commands || []).find((c) => c.id === id));
  const targets = () => (house && house.targets) || [];
  const nameOf = (eid, c) => ((targets().find((t) => t.id === eid) || {}).name || (c && c.names[eid]) || eid);
  const scenes = () => (house && house.scenes) || [];
  const sceneText = (id, c) => {
    const sc = scenes().find((x) => x.id === id);
    if (sc) return sc.room ? `${sc.name} · ${sc.room}` : sc.name;
    return (c && c.names && c.names[id]) || (id ? id : 'Pick…');
  };

  Promise.all([getJSON(PATH), getJSON(`${PATH}/house`).catch(() => ({ targets: [], reachable: false }))]).then(([d, hs]) => {
    data = d; house = hs;
    if (alive) draw();
  }).catch(() => box.replaceChildren(h('p', { class: 'none' }, 'Quick commands could not be loaded just now.')));

  // What it does now: the saved command's, or the draft's.
  function now() {
    const c = cmd();
    if (!c) return draft;
    if (c.action === 'scene') return { kind: 'scene', scene: c.scene || '', entities: [], on: true, brightness: null };
    if (String(c.action).startsWith('list_')) return { kind: 'list', entities: [], on: true, brightness: null };
    return { kind: 'lights', entities: c.entities, on: c.action !== 'off', brightness: c.action === 'brightness' ? c.brightness : null };
  }
  // What is sent to save it: a scene, or the lights with on and brightness.
  const payload = (w) => (w.kind === 'scene' ? { scene: w.scene } : { scene: null, entities: w.entities, on: w.on, brightness: w.on ? w.brightness : null });

  async function save(next, done) {
    if (isNew) { Object.assign(draft, next); draw(); return true; }
    const was = now();
    msg.textContent = 'Saving…';
    const { ok, out } = await send('PUT', `${PATH}/commands/${encodeURIComponent(id)}`, payload({ ...was, ...next }));
    if (!ok) { msg.textContent = out.message || 'That did not save just now.'; draw(); return false; }
    data = out;
    if (out.id && out.id !== id) { location.replace(`${HREF}/${encodeURIComponent(out.id)}`); return true; }   // the same as another: one now
    draw();
    msg.textContent = done || 'Saved.';
    return true;
  }

  // The lights and rooms, ticked: in a sheet.
  function pickLights() {
    const chosen = new Set(now().entities);
    const list = h('div', { class: 'settings-choices st-options qc-targets', role: 'group', 'aria-label': 'Lights and rooms' },
      targets().map((t) => h('label', { class: 'st-option', 'data-id': t.id },
        h('input', { type: 'checkbox', value: t.id, checked: chosen.has(t.id) ? '' : null,
          onchange: (e) => { if (e.target.checked) chosen.add(t.id); else chosen.delete(t.id); } }),
        h('span', { class: 'st-option-text' }, h('strong', {}, t.name),
          h('span', { class: 'when block' }, t.kind === 'room' ? `Room · ${plural(t.lights, 'light')}` : (t.room || 'Light'))),
        h('span', { class: 'st-tick', 'aria-hidden': 'true' }, '✓'))));
    const note = h('p', { class: 'when', role: 'status' });
    const done = h('button', { type: 'button', class: 'btn qc-lights-done', onclick: async () => {
      if (!chosen.size) { note.textContent = 'Pick at least one.'; return; }
      const keep = targets().map((t) => t.id).filter((x) => chosen.has(x));
      if (close) close();
      await save({ kind: 'lights', entities: keep }, 'Saved: the lights it switches.');
    } }, 'Done');
    close = sheet({ title: 'Which lights', onClose: () => { close = null; },
      body: [targets().length ? list : h('p', { class: 'none' }, 'The house could not be asked just now: try again in a moment.'), note, h('div', { class: 'row' }, done)] });
  }

  // The scene it sets: one of the house's, by room, in a sheet.
  function pickScene() {
    const chosen = now().scene;
    const list = h('div', { class: 'settings-choices st-options qc-scenes', role: 'radiogroup', 'aria-label': 'Scenes' },
      scenes().map((sc) => h('label', { class: 'st-option', 'data-id': sc.id },
        h('input', { type: 'radio', name: 'qc-scene', value: sc.id, checked: sc.id === chosen ? '' : null,
          onchange: async () => { if (close) close(); await save({ kind: 'scene', scene: sc.id }, `Saved: it sets ${sc.name}.`); } }),
        h('span', { class: 'st-option-text' }, h('strong', {}, sc.name), h('span', { class: 'when block' }, sc.room || 'Scene')),
        h('span', { class: 'st-tick', 'aria-hidden': 'true' }, '✓'))));
    close = sheet({ title: 'Which scene', onClose: () => { close = null; },
      body: [scenes().length ? list : h('p', { class: 'none' }, 'The house has no scenes this command could set.')] });
  }

  // "Add a phrase": typed, checked as the speaker's words are (the same normalisation), in a sheet.
  function addPhrase() {
    const input = h('input', { id: 'qc-phrase', type: 'text', maxlength: 80, autocomplete: 'off', spellcheck: 'false',
      placeholder: 'As it is said, or as the speaker hears it' });
    const note = h('p', { class: 'when qc-problem', role: 'status' });
    const form = h('form', { class: 'settings-form st-form qc-phrase-form', 'aria-label': 'Add a phrase', onsubmit: async (e) => {
      e.preventDefault();
      const text = input.value.trim();
      if (!text) { note.textContent = 'Type what is said to the speaker.'; input.focus(); return; }
      note.textContent = 'Checking…';
      if (isNew) {
        const { ok, out } = await send('POST', `${PATH}/check`, { text });
        const dup = draft.phrases.some((p) => p.trim().toLowerCase() === text.toLowerCase());
        if (!ok || out.problem || dup) { note.textContent = dup ? `“${text}” is on the list already.` : (out.problem || 'That could not be checked just now.'); return; }
        draft.phrases.push(text);
        if (close) close();
        draw();
        msg.textContent = `Added “${text}”.`;
        return;
      }
      const { ok, out } = await send('POST', `${PATH}/commands/${encodeURIComponent(id)}/phrases`, { text });
      if (!ok) { note.textContent = out.message || 'That did not save just now.'; input.focus(); return; }
      data = out;
      if (close) close();
      draw();
      msg.textContent = `Added “${text}”: it does this from now on.`;
    } },
    h('label', { for: 'qc-phrase', class: 'field-label' }, 'Phrase'), input,
    h('p', { class: 'when' }, 'Misheard wordings too, as the speaker writes them (“the disk lights”).'),
    h('div', { class: 'row' }, h('button', { type: 'submit', class: 'btn' }, 'Add'),
      h('button', { type: 'button', class: 'btn quiet', onclick: () => { if (close) close(); } }, 'Cancel')));
    close = sheet({ title: 'Add a phrase', onClose: () => { close = null; }, body: [form, note] });
    setTimeout(() => input.focus(), 0);
  }

  function phraseRow(p, last) {
    const facts = [p.uses ? `Used ${plural(p.uses, 'time')}` : '', SOURCE[p.source] || ''].filter(Boolean).join(' · ');
    return setRow({ title: `“${p.phrase}”`, short: facts, cls: 'qc-phrase', attrs: { 'data-key': p.key },
      control: button('Remove', async (e) => {
        e.currentTarget.disabled = true;
        if (isNew) { draft.phrases = draft.phrases.filter((x) => x !== p.phrase); draw(); return; }
        msg.textContent = 'Saving…';
        const { ok, out } = await send('POST', `${PATH}/forget`, { key: p.key });
        if (!ok) { msg.textContent = out.message || 'That did not work just now.'; draw(); return; }
        data = out; draw();
        msg.textContent = `Removed “${p.phrase}”.`;
      }, { attrs: { 'aria-label': `Remove “${p.phrase}”`, disabled: last ? '' : null, title: last ? 'Its only phrase: delete the command instead' : null } }) });
  }

  function draw() {
    if (!alive || !data) return;
    const c = cmd();
    if (!isNew && !c) {
      box.replaceChildren(emptyState({ icon: 'bulb', heading: 'This command is no longer here', text: 'It was deleted, or made one with another.',
        action: { label: 'All quick commands', href: HREF } }));
      return;
    }
    const w = now();
    if (isNew) w.kind = draft.kind;
    const names = w.entities.map((e) => nameOf(e, c));
    const lightsText = names.length ? names.join(', ') : 'Pick…';
    // A light renamed or gone: the command waits for the lights to be picked again (the agent answers meanwhile).
    const known = new Set(targets().map((t) => t.id));
    const stale = !isNew && house && house.reachable && w.entities.some((e) => !known.has(e) || (c.names[e] && c.names[e] !== nameOf(e, null)));
    const lights = setRow({ title: 'Lights', cls: 'qc-lights', keep: stale ? 'A light here was renamed or removed: pick them again.' : [],
      control: valueButton({ value: lightsText, label: 'Lights', cls: 'qc-lights-pick', onOpen: pickLights, disabled: !targets().length }) });
    const on = toggle({ id: 'qc-cmd-on', label: 'Turns them on', checked: w.on,
      onChange: (v) => save({ on: v, brightness: v ? w.brightness : null }, v ? 'Saved: it turns them on.' : 'Saved: it turns them off.') });
    const levels = [...new Set([...LEVELS, ...(w.brightness ? [w.brightness] : [])])].sort((a, b) => a - b);
    const bright = choice({ name: 'qc-brightness', label: 'Brightness', value: w.brightness ? String(w.brightness) : '',
      disabled: !w.on, onPick: (v) => save({ brightness: v ? Number(v) : null }, v ? `Saved: ${v}%.` : 'Saved: as bright as they were.'),
      options: [{ value: '', label: 'As they were', short: 'On, at the brightness they had' }, ...levels.map((n) => ({ value: String(n), label: `${n}%` }))] });
    // Lights or a scene (3 Dec): what kind of thing it does. A list command keeps what the agent taught it.
    const kindPick = choice({ name: 'qc-kind', label: 'Does', value: w.kind === 'scene' ? 'scene' : 'lights',
      disabled: !scenes().length && w.kind !== 'scene',
      onPick: (v) => {
        if (isNew) { draft.kind = v; draw(); return; }
        if (v === 'scene') pickScene(); else pickLights();
        draw();
      },
      options: [{ value: 'lights', label: 'Lights', short: 'Switch lights and rooms' }, { value: 'scene', label: 'A scene', short: 'Set one of the house’s scenes' }] });
    const sceneRow = setRow({ title: 'Scene', cls: 'qc-scene',
      keep: !isNew && house && house.reachable && w.scene && !scenes().some((x) => x.id === w.scene) ? 'This scene was renamed or removed: pick it again.' : [],
      control: valueButton({ value: w.scene ? sceneText(w.scene, c) : 'Pick…', label: 'Scene', cls: 'qc-scene-pick', onOpen: pickScene, disabled: !scenes().length }) });
    const does = w.kind === 'list'
      ? [setRow({ title: c.what.charAt(0).toUpperCase() + c.what.slice(1), short: 'A list command, as the agent did it. Delete it to change what it does.', cls: 'qc-list' })]
      : [setRow({ title: 'Does', labelFor: null, cls: 'qc-kind', control: kindPick }),
        ...(w.kind === 'scene' ? [sceneRow] : [lights,
          setRow({ title: 'Turns them on', labelFor: 'qc-cmd-on', short: w.on ? '' : 'Off: this command turns them off.', cls: 'qc-on', control: on }),
          setRow({ title: 'Brightness', short: w.on ? '' : 'Only when it turns them on.', cls: 'qc-bright', control: bright })])];
    const phrases = isNew ? draft.phrases.map((p) => ({ key: p, phrase: p, uses: 0, source: 'you' })) : c.phrases;
    const parts = [
      ...(isNew ? [intro({ title: 'New quick command', short: 'Pick what it does, then the words that do it.',
        more: 'Any of its phrases does it at once, at the speaker and in the chat, without the agent. Add the ways the speaker mishears it too.' })]
        : [h('h2', { class: 'qc-name' }, title(c))]),
      group('Phrases', { cls: 'qc-phrases', note: 'Any of these does it.' },
        ...phrases.map((p) => phraseRow(p, !isNew && phrases.length === 1)),
        actionRow({ title: 'Add a phrase', short: 'Misheard wordings too.', label: 'Add', cls: 'qc-add', btnCls: 'qc-add-btn', onClick: addPhrase })),
      group('What it does', { cls: 'qc-does' }, ...does),
    ];
    if (isNew) {
      const ready = (draft.kind === 'scene' ? draft.scene : w.entities.length) && draft.phrases.length;
      parts.push(group('', { label: 'Make it', cls: 'qc-make' }, actionRow({ title: 'Make the command', short: ready ? 'Done at once from now on.' : `Pick the ${draft.kind === 'scene' ? 'scene' : 'lights'} and add a phrase first.`,
        label: 'Make', cls: 'qc-create', btnCls: 'qc-create-btn', btnAttrs: { disabled: ready ? null : '' }, onClick: async (e) => {
          e.target.disabled = true;
          msg.textContent = 'Saving…';
          const { ok, out } = await send('POST', `${PATH}/commands`, { ...payload(draft), phrases: draft.phrases });
          if (!ok) { msg.textContent = out.message || 'That did not save just now.'; e.target.disabled = false; return; }
          location.replace(`${HREF}/${encodeURIComponent(out.id)}`);
        } })));
    } else {
      parts.push(group('', { label: 'Delete', cls: 'qc-end' }, actionRow({ title: 'Delete command', short: plural(c.phrases.length, 'phrase') + ' go with it.',
        label: 'Delete', danger: true, cls: 'qc-delete', btnAttrs: { 'aria-label': 'Delete command' }, onClick: async (e) => {
          if (!await ask({ title: 'Delete this command?', text: `${title(c)}, and its ${plural(c.phrases.length, 'phrase')}. The agent does these again.`, yes: 'Delete', danger: true })) return;
          e.target.disabled = true;
          const { ok, out } = await send('POST', `${PATH}/commands/${encodeURIComponent(id)}/delete`, {});
          if (!ok) { msg.textContent = out.message || 'That did not work just now.'; e.target.disabled = false; return; }
          location.hash = HREF;
        } })));
    }
    box.replaceChildren(...parts, msg);
  }

  return () => { alive = false; if (close) close(); };
}

// "On" / "Off": the row's value in Settings.
export async function quickCommandsSummary() {
  const d = await getJSON(PATH);
  return !d.house ? 'Not available' : d.enabled ? 'On' : 'Off';
}
