// Quick commands (1 Dec): light commands Logos does at once, without the agent (gateway/fast_home_api.py). Anyone in
// the household sees and changes them.
// 3 Dec ("commands understand multiple wordings", and the wordings the speaker mishears added by hand): a command's own
// page (#/settings/quick/<id>) has the phrases that do it (each removable, "Add a phrase" checked as the speaker's words
// are), what it does (lights and rooms, on or off, brightness), and Delete.
// 3 Dec: a command may set one of the house's scenes instead ("What it does" › Does: Lights or Scene), and the agent
// may have taught one that adds a fixed item to a household list ("we're out of milk"): its phrases editable, what it
// does said in words (delete it to change that).
// 7 Dec: Settings › Quick commands is no longer a page. The commands are rows of Routines › When you say (built-in.js
// quickItems); what the speaker heard and did not understand, and the phrases left to the agent, are sheets opened
// from the end of Routines › Ready-made (heardSheet, leftSheet); the last ones done, with Undo, are on the agent's
// Activity page (justDone). The household's own on/off switch is gone: Settings › Permissions' Quick commands cell,
// per agent, is the one off switch. A command's own page stays here, and goes back to Routines.
import { h, api, getJSON, when, loading, emptyState, sheet, formSheet, ask } from './util.js';
import { setRow, group, button, actionRow, openRow, valueButton, toggle, choice, blocks } from './setting.js';

const PATH = '/api/v2/quick-commands';
const HREF = '#/settings/quick';
// Where the household's commands are listed (7 Dec: Routines › When you say), and where a command's page goes back to.
export const QUICK_LIST_HREF = '#/agents?section=said';
// Someone who manages several households (7 Dec): a command's page works on the household picked in Routines, named
// in its address (#/settings/quick/<id>?household=<id>, …/new?household=<id>&phrase=…), and every call it makes names
// it too; going back, Routines opens with it still picked. Everyone else: no ?household=, the server's own choice.
const hashQuery = () => new URLSearchParams(location.hash.split('?')[1] || '');
const withHousehold = (url, hid) => (hid ? `${url}${url.includes('?') ? '&' : '?'}household=${encodeURIComponent(hid)}` : url);
export const quickCommandHref = (id, hid = '') => withHousehold(`${HREF}/${encodeURIComponent(id)}`, hid);
export const quickListHref = (hid = hashQuery().get('household') || '') => withHousehold(QUICK_LIST_HREF, hid);
const SOURCE = { learned: 'Learnt from the agent', corrected: 'Corrected by you', you: 'Added by you', blocked: 'Undone twice',
  retry: 'Learnt from a retry' };   // retry: 7 Dec, a request said again in words done at once
const LEVELS = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100];

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const title = (c) => `${c.what.charAt(0).toUpperCase()}${c.what.slice(1)} · ${c.how}`;

async function send(method, path, payload) {
  const r = await api(path, { method, body: payload }).catch(() => null);
  const out = r ? await r.json().catch(() => ({})) : {};
  return { ok: !!(r && r.ok), status: r ? r.status : 0, out };
}

// The title of a command's page, for the phone's top bar.
export function quickTitle(sub) {
  return sub === 'new' ? 'New household phrase' : 'Household phrase';
}

// A command's own page, or a new one (#/settings/quick/<id>, /new). #/settings/quick alone goes to Routines (app.js).
export function quickCommandsPage(body, sub = '', wide = false) {
  if (!sub) { location.replace(QUICK_LIST_HREF); return () => {}; }
  return commandPage(body, sub === 'new' ? null : decodeURIComponent(sub), wide);
}

// ── heard and not understood; left to the agent (7 Dec: sheets from Routines › Ready-made) ─────────────────────
// `ctx`: { url(path): the address, for the household picked there; household: that household's id when the person
// manages several, else ''; data(): its { heard, blocked, commands }; done(out): the page takes the lists an answer
// brings }.
function changer(ctx, note, redraw) {
  return async (method, path, payload, done) => {
    note.textContent = 'Saving…';
    const { ok, out } = await send(method, ctx.url(path), payload);
    if (out.commands) ctx.done(out);
    note.textContent = !ok ? (out.message || 'That did not work just now.') : (out.message || done);
    redraw();
    return ok;
  };
}

// Said at the speaker, sounded like a light command, not understood: Add to… (a command's phrase, or a new command
// from it, picked in the same sheet), ✕, Clear.
export function heardSheet(ctx) {
  const box = h('div', { class: 'st-details qc-heard-sheet' });
  const note = h('p', { class: 'when', role: 'status' });
  let picking = null, close = null;
  const change = changer(ctx, note, () => draw());
  const row = (item) => setRow({ title: `“${item.text}”`, short: `${plural(item.count, 'time')} · ${when(item.last)}`, cls: 'qc-heard-row', attrs: { 'data-key': item.key },
    control: h('span', { class: 'qc-btns' },
      button('Add to…', () => { picking = item; note.textContent = ''; draw(); }, { cls: 'qc-add-to', attrs: { 'aria-label': `Add “${item.text}” to a command` } }),
      button('✕', async (e) => {
        e.currentTarget.disabled = true;
        await change('POST', '/heard/forget', { key: item.key }, 'Taken off the list.');
      }, { cls: 'qc-heard-x', attrs: { 'aria-label': `Take “${item.text}” off the list`, title: 'Take it off the list' } })) });
  function pickFor(item) {
    const pick = (c) => openRow({ title: title(c), short: plural(c.phrases.length, 'phrase'), cls: 'qc-pick', attrs: { 'data-id': c.id },
      onOpen: async (e) => {
        e.currentTarget.disabled = true;
        picking = null;
        await change('POST', `/commands/${encodeURIComponent(c.id)}/phrases`, { text: item.text }, `“${item.text}” now does ${c.what} · ${c.how}.`);
      } });
    const fresh = openRow({ title: 'New command from this', short: 'Pick what it does', cls: 'qc-new-from',
      onOpen: () => { if (close) close(); location.hash = withHousehold(`${HREF}/new?phrase=${encodeURIComponent(item.text)}`, ctx.household || ''); } });
    return [h('p', { class: 'when' }, `Make “${item.text}” one of the ways a command is said:`),
      group('', { label: 'Add to a command' }, ...(ctx.data().commands || []).map(pick), fresh),
      h('div', { class: 'row' }, button('Back', () => { picking = null; draw(); }, { cls: 'qc-pick-back' }))];
  }
  function draw() {
    const hs = ctx.data().heard || [];
    if (picking) { box.replaceChildren(...pickFor(picking)); return; }
    box.replaceChildren(hs.length ? group('', { list: h('div', { class: 'rows qc-heard' }), label: 'Not understood' }, ...hs.map(row),
      actionRow({ title: 'Clear the list', short: `${plural(hs.length, 'thing')} heard`, label: 'Clear', danger: true, cls: 'qc-clear',
        onClick: async (e) => { e.target.disabled = true; await change('POST', '/heard/forget', {}, 'Cleared.'); } }))
      : h('p', { class: 'when' }, 'Nothing here now.'));
  }
  draw();
  close = sheet({ title: 'Not understood', body: [h('p', { class: 'when' }, 'Said at the speaker, sounded like a light command. Kept 30 days.'), box, note] });
  return close;
}

// Undone twice, so the agent does them: Remove makes one a quick command again.
export function leftSheet(ctx) {
  const box = h('div', { class: 'st-details qc-left-sheet' });
  const note = h('p', { class: 'when', role: 'status' });
  const change = changer(ctx, note, () => draw());
  const row = (p) => setRow({ title: `“${p.phrase}”`, short: SOURCE.blocked, cls: 'qc-row qc-left-row', attrs: { 'data-key': p.key },
    control: button('Remove', async (e) => {
      e.target.disabled = true;
      await change('POST', '/forget', { key: p.key }, 'Removed: done at once again.');
    }, { danger: true, attrs: { 'aria-label': `Remove ${p.phrase}` } }) });
  function draw() {
    const bs = ctx.data().blocked || [];
    box.replaceChildren(bs.length ? group('', { list: h('div', { class: 'rows qc-blocked' }), label: 'Left to your agent' }, ...bs.map(row))
      : h('p', { class: 'when' }, 'Nothing here now.'));
  }
  draw();
  return sheet({ title: 'Left to your agent', body: [h('p', { class: 'when' }, 'Undone twice, so your agent does these.'), box, note] });
}

// ── just done (7 Dec: the agent's Activity page) ─────────────────────────────────────────────────────────────
// The last few done for this person's household in the last day, Undo on each while it can be. Hidden when none.
const JUST_SHOWN = 3;
export function justDone() {
  let alive = true, data = null;
  const list = h('ul', { class: 'qc-just-list' });
  const note = h('p', { class: 'when qc-just-note', role: 'status' });
  const el = h('section', { class: 'card qc-just', 'aria-label': 'Just done', hidden: true }, h('h2', {}, 'Just done'), list, note);
  const fresh = (a) => a.can_undo || Date.now() / 1000 - a.at < 86400;
  function draw() {
    const rs = ((data && data.house && data.recent) || []).filter(fresh).slice(0, JUST_SHOWN);
    el.hidden = !rs.length && !note.textContent;
    list.replaceChildren(...rs.map((a) => h('li', { class: 'qc-just-row', 'data-id': a.id },
      h('span', { class: 'qc-just-text' }, h('strong', {}, a.does.charAt(0).toUpperCase() + a.does.slice(1)),
        h('span', { class: 'when' }, [`“${a.phrase}”`, when(a.at), a.who, a.undone ? 'undone' : ''].filter(Boolean).join(' · '))),
      a.can_undo ? button('Undo', async (e) => {
        e.target.disabled = true;
        const { ok, out } = await send('POST', `${PATH}/undo`, { id: a.id });
        if (out.recent) data = { ...data, recent: out.recent };
        note.textContent = !ok ? (out.message || 'That did not work just now.') : (out.message || 'Put back.');
        draw();
      }, { cls: 'qc-undo', attrs: { 'aria-label': `Undo ${a.does}` } }) : null)));
  }
  const load = () => getJSON(PATH).then((d) => { if (alive) { data = d; draw(); } }).catch(() => {});
  load();
  // Undo goes when its window ends: asked again every 20 seconds while there is one to undo, else with the page.
  const timer = setInterval(() => {
    if (alive && document.visibilityState === 'visible' && ((data && data.recent) || []).some((a) => a.can_undo)) load();
  }, 20000);
  return { el, refresh: load, stop: () => { alive = false; clearInterval(timer); } };
}

// ── one command (or a new one) ───────────────────────────────────────────────────────────────

// A command just made says so on its own page, which opens next (8 Dec: nothing said it had worked).
let flash = null;

function commandPage(body, id, wide) {
  let alive = true, close = null, data = null, house = null;
  const isNew = id === null;
  const hid = hashQuery().get('household') || '';
  const at = (path = '') => withHousehold(`${PATH}${path}`, hid);
  const back = quickListHref(hid);
  // A new command's choices, kept here until it is made ("New command from this": the words heard, in the address).
  const heard = isNew ? hashQuery().get('phrase') : '';
  const draft = { kind: 'lights', scene: '', entities: [], on: true, brightness: null, phrases: heard ? [heard] : [] };
  // What just happened ("Saved: 80%."), at the bottom of the screen wherever the page is scrolled to (setting.css; 8 Dec:
  // it was the last line of the page, out of sight on a phone). A success goes after a few seconds; a problem stays.
  const msg = h('p', { class: 'when qc-msg', role: 'status' });
  let msgTimer = 0;
  const tell = (text, stay = false) => {
    clearTimeout(msgTimer);
    msg.textContent = text;
    if (text && !stay) msgTimer = setTimeout(() => { msg.textContent = ''; }, 6000);
  };
  const box = blocks({ cls: 'qc-one' }, loading('rows', 4));
  body.replaceChildren(...(wide ? [h('a', { href: back, class: 'st-back qc-back' }, '‹ Routines')] : []), box);

  const cmd = () => (isNew ? null : (data.commands || []).find((c) => c.id === id));
  const targets = () => (house && house.targets) || [];
  const nameOf = (eid, c) => ((targets().find((t) => t.id === eid) || {}).name || (c && c.names[eid]) || eid);
  const scenes = () => (house && house.scenes) || [];
  const sceneText = (id, c) => {
    const sc = scenes().find((x) => x.id === id);
    if (sc) return sc.room ? `${sc.name} · ${sc.room}` : sc.name;
    return (c && c.names && c.names[id]) || (id ? id : 'Pick…');
  };

  Promise.all([getJSON(at()), getJSON(at('/house')).catch(() => ({ targets: [], reachable: false }))]).then(([d, hs]) => {
    data = d; house = hs;
    if (alive) draw();
  }).catch(() => box.replaceChildren(h('p', { class: 'none' }, 'Household phrases could not be loaded just now.')));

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
    tell('Saving…', true);
    const { ok, out } = await send('PUT', at(`/commands/${encodeURIComponent(id)}`), payload({ ...was, ...next }));
    if (!ok) { tell(out.message || 'That did not save just now.', true); draw(); return false; }
    data = out;
    if (out.id && out.id !== id) { location.replace(quickCommandHref(out.id, hid)); return true; }   // the same as another: one now
    draw();
    tell(done || 'Saved.');
    return true;
  }

  // The lights and rooms, ticked: in a sheet with Cancel and Done always in view (8 Dec: Done was under the whole list,
  // out of sight until scrolled to, in a house with many rooms).
  function pickLights() {
    if (!targets().length) {
      close = sheet({ title: 'Which lights', onClose: () => { close = null; }, body: [h('p', { class: 'none' }, 'The house could not be asked just now: try again in a moment.')] });
      return;
    }
    const chosen = new Set(now().entities);
    const list = h('div', { class: 'settings-choices st-options qc-targets', role: 'group', 'aria-label': 'Lights and rooms' },
      targets().map((t) => h('label', { class: 'st-option', 'data-id': t.id },
        h('input', { type: 'checkbox', value: t.id, checked: chosen.has(t.id) ? '' : null,
          onchange: (e) => { if (e.target.checked) chosen.add(t.id); else chosen.delete(t.id); } }),
        h('span', { class: 'st-option-text' }, h('strong', {}, t.name),
          h('span', { class: 'when block' }, t.kind === 'room' ? `Room · ${plural(t.lights, 'light')}` : (t.room || 'Light'))),
        h('span', { class: 'st-tick', 'aria-hidden': 'true' }, '✓'))));
    const form = formSheet({ title: 'Which lights', body: [list], save: 'Done', cls: 'qc-lights-sheet', ready: () => chosen.size > 0,
      onClose: () => { close = null; },
      onSave: async () => {
        const keep = targets().map((t) => t.id).filter((x) => chosen.has(x));
        save({ kind: 'lights', entities: keep }, 'Saved: the lights it switches.');
        return true;
      } });
    close = form.close;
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
    // Words Logos already understands by itself are refused (8 Dec: "it tells the user this but doesn't show which
    // phrases are included"): under the reason, what that kind understands, as Routines › Ready-made lists it.
    const known = h('div', { class: 'qc-known', hidden: '' });
    let asked = 0;
    const showKnown = async (kind) => {
      const n = ++asked;
      known.hidden = true;
      if (!kind) return;
      const [u, bi] = await Promise.all([getJSON(withHousehold('/api/v2/understood', hid)).catch(() => null), import('./built-in.js')]);
      const k = u && (u.kinds || []).find((x) => x.id === kind);
      if (n !== asked || !k) return;
      known.replaceChildren(h('h3', { class: 'bi-h' }, `${k.title}: understood already`),
        h('ul', { class: 'bi-list bi-sentences' }, ...k.sentences.map((s) => h('li', { 'data-id': s.id }, bi.said(s.say)))));
      known.hidden = false;
    };
    const form = h('form', { class: 'settings-form st-form qc-phrase-form', 'aria-label': 'Add a phrase', onsubmit: async (e) => {
      e.preventDefault();
      const text = input.value.trim();
      if (!text) { note.textContent = 'Type what is said to the speaker.'; input.focus(); return; }
      note.textContent = 'Checking…';
      showKnown('');
      if (isNew) {
        const { ok, out } = await send('POST', at('/check'), { text });
        const dup = draft.phrases.some((p) => p.trim().toLowerCase() === text.toLowerCase());
        if (!ok || out.problem || dup) { note.textContent = dup ? `“${text}” is on the list already.` : (out.problem || 'That could not be checked just now.'); if (!dup) showKnown(out.understood); return; }
        draft.phrases.push(text);
        if (close) close();
        draw();
        tell(`Added “${text}”.`);
        return;
      }
      const { ok, out } = await send('POST', at(`/commands/${encodeURIComponent(id)}/phrases`), { text });
      if (!ok) { note.textContent = out.message || 'That did not save just now.'; showKnown(out.understood); input.focus(); return; }
      data = out;
      if (close) close();
      draw();
      tell(`Added “${text}”: it does this from now on.`);
    } },
    h('label', { for: 'qc-phrase', class: 'field-label' }, 'Phrase'), input,
    h('p', { class: 'when' }, 'Misheard wordings too, as the speaker writes them (“the disk lights”).'),
    h('div', { class: 'row' }, h('button', { type: 'submit', class: 'btn' }, 'Add'),
      h('button', { type: 'button', class: 'btn quiet', onclick: () => { if (close) close(); } }, 'Cancel')));
    close = sheet({ title: 'Add a phrase', onClose: () => { close = null; }, body: [form, note, known] });
    setTimeout(() => input.focus(), 0);
  }

  function phraseRow(p, last) {
    const facts = [p.uses ? `Used ${plural(p.uses, 'time')}` : '', SOURCE[p.source] || ''].filter(Boolean).join(' · ');
    return setRow({ title: `“${p.phrase}”`, short: facts, cls: 'qc-phrase', attrs: { 'data-key': p.key },
      control: button('Remove', async (e) => {
        e.currentTarget.disabled = true;
        if (isNew) { draft.phrases = draft.phrases.filter((x) => x !== p.phrase); draw(); return; }
        tell('Saving…', true);
        const { ok, out } = await send('POST', at('/forget'), { key: p.key });
        if (!ok) { tell(out.message || 'That did not work just now.', true); draw(); return; }
        data = out; draw();
        tell(`Removed “${p.phrase}”.`);
      }, { attrs: { 'aria-label': `Remove “${p.phrase}”`, disabled: last ? '' : null, title: last ? 'Its only phrase: delete the command instead' : null } }) });
  }

  function draw() {
    if (!alive || !data) return;
    const c = cmd();
    if (!isNew && !c) {
      box.replaceChildren(emptyState({ icon: 'bulb', heading: 'This command is no longer here', text: 'It was deleted, or made one with another.',
        action: { label: 'Routines', href: back } }));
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
      ...(isNew ? [] : [h('h2', { class: 'qc-name' }, title(c))]),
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
          tell('Saving…', true);
          const { ok, out } = await send('POST', at('/commands'), { ...payload(draft), phrases: draft.phrases });
          if (!ok) { tell(out.message || 'That did not save just now.', true); e.target.disabled = false; return; }
          flash = { id: out.id, text: 'Made: it is done at once from now on.' };
          location.replace(quickCommandHref(out.id, hid));
        } })));
    } else {
      parts.push(group('', { label: 'Delete', cls: 'qc-end' }, actionRow({ title: 'Delete command', short: plural(c.phrases.length, 'phrase') + ' go with it.',
        label: 'Delete', danger: true, cls: 'qc-delete', btnAttrs: { 'aria-label': 'Delete command' }, onClick: async (e) => {
          if (!await ask({ title: 'Delete this command?', text: `${title(c)}, and its ${plural(c.phrases.length, 'phrase')}. The agent does these again.`, yes: 'Delete', danger: true })) return;
          e.target.disabled = true;
          const { ok, out } = await send('POST', at(`/commands/${encodeURIComponent(id)}/delete`), {});
          if (!ok) { tell(out.message || 'That did not work just now.', true); e.target.disabled = false; return; }
          location.hash = back;
        } })));
    }
    box.replaceChildren(...parts, msg);
    if (flash && flash.id === id) { tell(flash.text); flash = null; }
  }

  return () => { alive = false; clearTimeout(msgTimer); if (close) close(); };
}
