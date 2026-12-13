// Brain phase 2 (5 Dec): editing a page, on a phone and a desktop alike.
//   - Plain markdown (what the agent writes is what you edit), in the body font. A phone gets the whole screen:
//     Close · the title and whether it is saved · Write | Preview, and a toolbar riding on the keyboard (Undo, Redo,
//     Heading, Bold, Bullet, To-do, [[ ]] link a page, ⋯ for the rest). A desktop keeps the page's place, a toolbar on
//     top and the preview beside the text.
//   - Saves as you type: two seconds after the last key, when the app goes to the background, and on Close. Every
//     key is also kept on this device until the server has it (a closed tab or a lost signal loses nothing; the page
//     offers the unsaved words back next time).
//   - A page that changed underneath (the agent, another device) is merged on the server; when both changed the same
//     lines a sheet shows both and asks what to keep (Keep both, Keep mine, Keep theirs). Nothing is lost either way:
//     the history has both.
//   - While the editor is open the brain holds a note saying so; the agent's rules tell it to leave that page alone.
// Also here: ticking a to-do on the page itself (the same safe save, one line), and a page's history.
import { h, api, getJSON, markdown, icon, ICONS, noteTitle, sheet, dialog, when } from './util.js';
import { tip } from './setting.js';
// The editor's own icons (24-unit stroke paths, as util.js ICONS)
const EI = {
  undo: ['M9 14 4 9l5-5', 'M4 9h10.5a5.5 5.5 0 0 1 0 11H11'],
  redo: ['m15 14 5-5-5-5', 'M20 9H9.5a5.5 5.5 0 0 0 0 11H13'],
  bullet: ['M9 6h11', 'M9 12h11', 'M9 18h11', 'M4.5 6h.01', 'M4.5 12h.01', 'M4.5 18h.01'],
  todo: ['M4 4h16v16H4z', 'm8 12 3 3 5-6'],
  history: ['M3 12a9 9 0 1 0 3-6.7L3 8', 'M3 3v5h5', 'M12 7v5l3 2'],
};
const bi = (n) => icon(EI[n]);

const AUTOSAVE_MS = 2000;
const BEAT_MS = 60000;               // "someone is editing" is said again this often (the note lasts 5 minutes)
const RETRY_MS = 15000;              // offline: tried again this often (and at once when the connection returns)
const DRAFT_DAYS = 14;
const phone = () => window.matchMedia('(max-width: 599px)').matches;

// ── words kept on this device until saved (with the text they started from, so a later save can merge) ─────────
const dkey = (agent, path) => `logos-draft:brain-page:${agent}:${path}`;
export function readPageDraft(agent, path) {
  try {
    const d = JSON.parse(localStorage.getItem(dkey(agent, path)) || 'null');
    if (!d || typeof d.text !== 'string' || typeof d.base !== 'string' || Date.now() - (d.at || 0) > DRAFT_DAYS * 864e5) return null;
    return d;
  } catch (e) { return null; }
}
export function dropPageDraft(agent, path) { try { localStorage.removeItem(dkey(agent, path)); } catch (e) { /* fine */ } }
function keepPageDraft(agent, path, text, base, version) {
  try { localStorage.setItem(dkey(agent, path), JSON.stringify({ text, base, version: version || '', at: Date.now() })); } catch (e) { /* full: kept in the box only */ }
}

// The clashes settled one way for all: 'both' (yours first), 'mine' or 'theirs' (as brain_merge.resolve).
export function resolveParts(parts, choice) {
  return parts.map((p) => ('text' in p ? p.text : choice === 'mine' ? p.mine : choice === 'theirs' ? p.theirs : p.mine + p.theirs)).join('');
}

const whoWord = (who, agent) => (!who ? 'someone' : who === 'agent' ? agent.display_name : who);
const ordinal = (n) => `${n}${n % 100 >= 11 && n % 100 <= 13 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10] || 'th'}`;

// ── the editor ──────────────────────────────────────────────────────────────────────────────────────────────────
// page: { path, title, text, version, key, agent_managed }. draft: what readPageDraft gave (its words come back).
// mount: where a desktop shows it (the page's column). linkFor(path): how links render in the preview. pages(): the
// brain's pages, for the link picker. onClose({ text, version }): the editor is gone (saved, or kept as a draft).
// Returns { leave() } (leaving the screen: saved, then gone).
// idSuffix: makes the box's id its own when several pages are kept open at once (tabs). ownLeave: the caller closes the
// editor itself (a tab is not left when the address changes inside the Brain); else a change of address leaves it.
export function openEditor({ agent, base, page, draft = null, mount, linkFor, pages = () => [], onClose = () => {}, idSuffix = '', ownLeave = false }) {
  const onPhone = phone();
  const areaId = `page-text${idSuffix}`;
  let baseText = draft ? draft.base : page.text;       // what the server has, as far as this editor knows
  let baseVersion = draft ? (draft.version || null) : page.version;
  let saving = null, timer = null, retry = null, beat = null, gone = false, sheetOpen = false, lastSaved = 0;

  const area = h('textarea', { id: areaId, class: 'editor be-text', spellcheck: 'true', autocapitalize: 'sentences',
    'aria-label': `${noteTitle(page.title)}: the page's text` });
  area.value = draft ? draft.text : page.text;
  const preview = h('div', { class: 'preview be-preview', 'aria-label': 'Preview' });
  const state = h('span', { class: 'be-state', role: 'status', 'aria-live': 'polite' });
  const note = h('p', { class: 'be-note when', role: 'status', 'aria-live': 'polite', hidden: true });
  // The server keeps a page ending in a newline: a box without the last one is not a change.
  const nz = (t) => (t && !t.endsWith('\n') ? `${t}\n` : t);
  const dirty = () => nz(area.value) !== nz(baseText);

  function setState(kind, words = '') {
    state.dataset.state = kind;
    // (a phone's title has room for a few words only)
    state.replaceChildren(...(kind === 'saved' ? [icon(ICONS.check), ' Saved'] : [{
      unsaved: 'Not saved yet', saving: 'Saving…', offline: onPhone ? 'Offline: not saved' : 'Not saved yet: offline',
      clash: onPhone ? 'Not saved yet' : 'Not saved yet: pick what to keep', error: words || 'Not saved',
    }[kind] || words]));
  }
  let noteTimer = null;
  function say(words, ms = 6000, action = null) {
    clearTimeout(noteTimer);
    note.replaceChildren(words, ...(action ? [' ', action] : []));
    note.hidden = false;
    if (ms) noteTimer = setTimeout(() => { note.hidden = true; }, ms);
  }
  const paint = () => { if (!preview.hidden || !onPhone) preview.replaceChildren(...markdown(area.value, { link: linkFor(page.path) })); };

  // ── saving ─────────────────────────────────────────────────────────────────────────────────────────────────
  // Put text in the box, keeping the cursor where it was relative to the words around it.
  function putText(text) {
    if (text === area.value) return;
    const old = area.value, at = area.selectionStart;
    let pre = 0;
    while (pre < at && pre < text.length && old[pre] === text[pre]) pre++;
    let post = 0;
    while (post < old.length - at && post < text.length - pre && old[old.length - 1 - post] === text[text.length - 1 - post]) post++;
    const cursor = pre === at ? at : text.length - (old.length - at);
    area.value = text;
    const c = Math.max(0, Math.min(text.length, cursor));
    try { area.setSelectionRange(c, c); } catch (e) { /* not focused */ }
    keep();
    paint();
  }
  let keepT = null;
  const keep = () => { clearTimeout(keepT); keepT = null; if (dirty()) keepPageDraft(agent.name, page.path, area.value, baseText, baseVersion); else dropPageDraft(agent.name, page.path); };

  function later() { clearTimeout(timer); timer = setTimeout(() => save(), AUTOSAVE_MS); }

  async function save({ editing = true } = {}) {
    clearTimeout(timer); timer = null;
    if (saving) { await saving; return dirty() ? save({ editing }) : true; }
    if (sheetOpen) return false;
    if (!dirty()) { keep(); setState('saved'); return true; }
    saving = put(editing);
    try { return await saving; } finally { saving = null; }
  }

  async function put(editing, tries = 0) {
    const sent = area.value;
    setState('saving');
    let r, out;
    try {
      r = await api(`${base}/page`, { method: 'PUT', body: { path: page.path, text: sent, base_text: baseText, base_version: baseVersion || undefined, editing } });
      out = await r.json().catch(() => ({}));
    } catch (e) {
      keep(); setState('offline');
      clearTimeout(retry); retry = setTimeout(() => { if (!gone) save(); }, RETRY_MS);
      return false;
    }
    clearTimeout(retry);
    if (r.ok) {
      lastSaved = Date.now();
      if (out.merged) {
        if (area.value === sent) { baseText = out.text; baseVersion = out.version; putText(out.text); }
        else { baseText = nz(sent); baseVersion = null; }     // typed meanwhile: the next save merges theirs in again
        say(`Merged with a change made meanwhile (by ${agent.display_name} or on another device).`);
      } else { baseText = nz(sent); baseVersion = out.version; }
      keep();
      if (dirty()) { setState('unsaved'); if (!gone) later(); } else setState('saved');
      page.text = baseText; page.version = baseVersion || page.version;
      return !dirty();
    }
    keep();
    if (r.status === 409 && out.error === 'conflict') {
      if (area.value !== sent && tries < 2) return put(editing, tries + 1);    // typed meanwhile: ask with that
      setState('clash');
      const choice = await clash(out);
      if (!choice) { setState('clash'); return false; }
      baseText = out.theirs_text; baseVersion = out.version;
      putText(resolveParts(out.parts, choice));
      return put(editing, tries + 1);
    }
    if (r.status === 404) { setState('error', onPhone ? 'Not saved' : 'Not saved: this page is gone'); say('This page was moved or deleted. Your words are kept on this device: copy them somewhere before you close.', 0); return false; }
    setState('error', 'Not saved');
    say(out.message || 'Could not save.', 0);
    return false;
  }

  // ── the clash sheet ───────────────────────────────────────────────────────────────────────────────────────
  function clash(out) {
    return new Promise((done) => {
      sheetOpen = true;
      let picked = null;
      const rows = out.parts.filter((p) => 'mine' in p);
      const show = (t) => (t.trim() ? t.replace(/\n$/, '') : '(nothing: removed)');
      const where = (p) => {
        const many = (p.mine.match(/\n/g) || []).length > 1 || (p.theirs.match(/\n/g) || []).length > 1;
        return p.heading ? `${p.heading}, ${many ? 'from the ' : ''}${ordinal(p.nth || 1)} line` : `${many ? 'From the' : 'The'} ${ordinal(p.line)} line`;
      };
      const pick = (c) => () => { picked = c; d.close(); };
      const d = dialog({ label: 'This page changed while you were editing', cls: 'be-clash', beforeClose: () => !!picked,
        onClose: () => { sheetOpen = false; done(picked); } },
      h('h2', {}, 'This page changed while you were editing'),
      h('p', { class: 'when' }, `${agent.display_name} or someone else changed the same lines as you. Nothing is lost: pick what to keep.`),
      h('div', { class: 'be-clash-list' }, ...rows.slice(0, 6).map((p) => h('div', { class: 'be-clash-item' },
        h('div', { class: 'be-clash-where' }, where(p)),
        h('div', { class: 'be-clash-mine' }, h('span', { class: 'be-clash-who' }, 'Yours'), h('pre', {}, show(p.mine))),
        h('div', { class: 'be-clash-theirs' }, h('span', { class: 'be-clash-who' }, 'Theirs'), h('pre', {}, show(p.theirs))))),
      rows.length > 6 ? h('p', { class: 'when' }, `…and ${rows.length - 6} more places.`) : null),
      h('button', { type: 'button', class: 'btn be-keep-both', onclick: pick('both') }, 'Keep both'),
      h('div', { class: 'row be-clash-row' },
        h('button', { type: 'button', class: 'btn quiet be-keep-mine', onclick: pick('mine') }, 'Keep mine'),
        h('button', { type: 'button', class: 'btn quiet be-keep-theirs', onclick: pick('theirs') }, 'Keep theirs')));
      d.panel.querySelector('.be-keep-both').focus({ preventScroll: true });
    });
  }

  // ── typing helpers: each goes through the browser's own undo ───────────────────────────────────────────────
  function insert(text, s = area.selectionStart, e = area.selectionEnd) {
    area.focus();
    area.setSelectionRange(s, e);
    let ok = false;
    try { ok = document.execCommand('insertText', false, text); } catch (err) { ok = false; }
    if (!ok || area.value.slice(s, s + text.length) !== text) {
      area.setRangeText(text, s, e, 'end');
      area.dispatchEvent(new Event('input', { bubbles: true }));
    }
    area.setSelectionRange(s + text.length, s + text.length);
  }
  const wrapIn = (mark) => () => {
    const s = area.selectionStart, e = area.selectionEnd;
    const picked = area.value.slice(s, e);
    if (picked.startsWith(mark) && picked.endsWith(mark) && picked.length >= mark.length * 2) {
      insert(picked.slice(mark.length, picked.length - mark.length), s, e);
      area.setSelectionRange(s, e - mark.length * 2);
      return;
    }
    const words = picked || 'text';
    insert(`${mark}${words}${mark}`, s, e);
    area.setSelectionRange(s + mark.length, s + mark.length + words.length);
  };
  const MARKS = /^(\s*)(#{1,6}\s+|[-*+]\s+\[[ xX]\]\s+|[-*+]\s+|\d+[.)]\s+|>\s?)/;
  const prefix = (mark) => () => {
    const v = area.value, s = area.selectionStart, e = area.selectionEnd;
    const from = v.lastIndexOf('\n', s - 1) + 1;
    const end = v.indexOf('\n', Math.max(e - (e > s && v[e - 1] === '\n' ? 1 : 0), s));
    const to = end === -1 ? v.length : end;
    const lines = v.slice(from, to).split('\n');
    const all = lines.filter((l) => l.trim()).every((l) => l.replace(/^\s*/, '').startsWith(mark.trim()) && (MARKS.exec(l) || [])[2]?.trim() === mark.trim());
    const out = lines.map((l, i) => {
      if (!l.trim() && lines.length > 1) return l;
      const m = MARKS.exec(l);
      const lead = m ? m[1] : (l.match(/^\s*/) || [''])[0];
      const rest = m ? l.slice(m[0].length) : l.slice(lead.length);
      if (all) return lead + rest;
      return lead + (mark === '1. ' ? `${i + 1}. ` : mark) + rest;
    }).join('\n');
    insert(out, from, to);
    if (s === e) { const c = from + out.length; area.setSelectionRange(c, c); }
  };
  // Enter in a list starts the next item; Enter on an empty item ends the list.
  area.addEventListener('beforeinput', (e) => {
    if (e.inputType !== 'insertLineBreak' && e.inputType !== 'insertParagraph') return;
    const v = area.value, s = area.selectionStart;
    if (s !== area.selectionEnd) return;
    const from = v.lastIndexOf('\n', s - 1) + 1;
    const line = v.slice(from, s);
    const m = line.match(/^(\s*)([-*+]|\d+[.)])\s+(\[[ xX]\]\s+)?/);
    if (!m) return;
    e.preventDefault();
    if (!line.slice(m[0].length).trim() && !v.slice(s, (v.indexOf('\n', s) + 1 || v.length + 1) - 1).trim()) {
      insert('', from, s);                                     // an empty item: the list ends here
      return;
    }
    const marker = /\d/.test(m[2]) ? `${parseInt(m[2], 10) + 1}${m[2].slice(-1)}` : m[2];
    insert(`\n${m[1]}${marker} ${m[3] ? '[ ] ' : ''}`);
  });

  // [[ ]]: pick a page, its link goes in
  function linkPicker() {
    const at = [area.selectionStart, area.selectionEnd];
    const q = h('input', { type: 'search', class: 'be-pick-q', 'aria-label': 'Find a page', placeholder: 'Find a page', autocomplete: 'off' });
    const list = h('div', { class: 'be-pick-list' });
    const all = pages().filter((p) => p.path !== page.path);
    const titles = new Map();
    for (const p of all) titles.set(p.title.toLowerCase(), (titles.get(p.title.toLowerCase()) || 0) + 1);
    const draw = () => {
      const w = q.value.trim().toLowerCase();
      const found = all.filter((p) => !w || p.title.toLowerCase().includes(w) || p.path.toLowerCase().includes(w)).slice(0, 40);
      list.replaceChildren(...(found.length ? found.map((p) => h('button', { type: 'button', class: 'be-pick-row', onclick: () => {
        close();
        const target = titles.get(p.title.toLowerCase()) > 1 ? p.path.replace(/\.md$/i, '') : p.title;
        insert(`[[${target}]]`, at[0], at[1]);
      } }, h('strong', {}, noteTitle(p.title)), h('span', { class: 'bt-where' }, p.folder || 'Brain'))) : [h('p', { class: 'none' }, 'No page by that name.')]));
    };
    q.addEventListener('input', draw);
    draw();
    const close = sheet({ title: 'Link a page', body: [q, list] });
    setTimeout(() => q.focus(), 50);
  }

  // Tidy formatting: the local model fixes headings, lists and spacing (never the words); Undo takes it back.
  async function tidy() {
    let s = area.selectionStart, e = area.selectionEnd;
    if (s === e) { s = 0; e = area.value.length; }
    say(s === 0 && e === area.value.length ? 'Tidying the whole page…' : 'Tidying the selected text…', 0);
    const r = await api(`${base}/reformat`, { method: 'POST', body: { text: area.value.slice(s, e) } }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    if (!r || !r.ok) { say(out.message || 'Could not tidy that.'); return; }
    insert(out.text, s, e);
    say('Tidied. Undo takes it back.');
  }

  const restore = (text) => { putText(text); setState('unsaved'); later(); say('The earlier version is back in the editor: it saves in a moment.'); };
  const cmd = (name) => () => { area.focus(); try { document.execCommand(name); } catch (e) { /* not supported */ } };
  const tool = (label, title, fn, cls = '') => h('button', { type: 'button', class: `tool${cls ? ` ${cls}` : ''}`, title, 'aria-label': title,
    onmousedown: (e) => e.preventDefault(), onclick: fn }, label);
  function more() {
    const item = (label, fn) => h('button', { type: 'button', class: 'be-more-item', onclick: () => { close(); fn(); } }, label);
    const close = sheet({ title: 'More', body: [h('div', { class: 'be-more-list' },
      item('Numbered list', prefix('1. ')), item('Quote', prefix('> ')), item('Code', wrapIn('`')),
      item('Tidy formatting', tidy), item('History of this page', () => showHistory({ agent, base, page, restore })))] });
  }
  const undoBtn = tool(bi('undo'), 'Undo', cmd('undo'), 'be-undo');
  const redoBtn = tool(bi('redo'), 'Redo', cmd('redo'), 'be-redo');
  const toolbar = h('div', { class: 'toolbar be-tools', role: 'toolbar', 'aria-label': 'Formatting' },
    ...(onPhone ? [undoBtn, redoBtn, h('span', { class: 'be-sep', 'aria-hidden': 'true' })] : []),
    h('div', { class: 'seg', role: 'group', 'aria-label': 'Format the selection' },
      tool('H', 'Heading', prefix('## ')), tool(h('b', {}, 'B'), 'Bold', wrapIn('**')), tool(bi('bullet'), 'Bullet list', prefix('- ')),
      tool(bi('todo'), 'To-do item', prefix('- [ ] ')), tool('[[ ]]', 'Link a page', linkPicker, 'be-link'),
      ...(onPhone ? [] : [tool('1.', 'Numbered list', prefix('1. ')), tool('Code', 'Code', wrapIn('`'))])),
    ...(onPhone ? [tool('⋯', 'More: numbered list, quote, code, tidy, history', more, 'be-more')]
      : [undoBtn, redoBtn, tool('Tidy formatting', 'Let the AI fix headings, lists and spacing, never what the notes say.', tidy, 'accent'),
        tool('History', 'Who changed this page, and earlier versions', () => showHistory({ agent, base, page, restore }))]));

  // ── what the editor looks like ─────────────────────────────────────────────────────────────────────────────
  const closeBtn = h('button', { type: 'button', class: onPhone ? 'be-close' : 'btn small be-done', onclick: () => leave(true) }, onPhone ? 'Close' : 'Done');
  const about = page.key ? `A key page: ${agent.display_name} reads it to know how to work with you. It cannot be emptied.`
    : page.agent_managed ? `${agent.display_name} writes here too; your changes are kept.` : '';
  let root;
  if (onPhone) {
    const writeTab = h('button', { type: 'button', class: 'be-tab', 'aria-pressed': 'true' }, 'Write');
    const viewTab = h('button', { type: 'button', class: 'be-tab', 'aria-pressed': 'false' }, 'Preview');
    const view = (on) => {
      writeTab.setAttribute('aria-pressed', String(!on)); viewTab.setAttribute('aria-pressed', String(on));
      area.hidden = on; preview.hidden = !on; toolbar.hidden = on;
      if (on) { area.blur(); paint(); } else area.focus();
    };
    writeTab.addEventListener('click', () => view(false));
    viewTab.addEventListener('click', () => view(true));
    preview.hidden = true;
    root = h('div', { class: 'be be-phone', role: 'dialog', 'aria-modal': 'true', 'aria-label': `Editing ${noteTitle(page.title)}` },
      h('div', { class: 'be-head' }, closeBtn,
        h('div', { class: 'be-title' }, h('strong', {}, noteTitle(page.title)), state),
        h('div', { class: 'be-tabs', role: 'group', 'aria-label': 'Write or preview' }, writeTab, viewTab)),
      about ? h('p', { class: 'be-about' }, about) : null,
      h('div', { class: 'be-body' }, area, preview), note, toolbar);
    document.body.append(root);
    document.documentElement.classList.add('be-open');
  } else {
    // A narrow pane (a pane beside another, a narrow window) shows Write | Preview, as a phone does, instead of the preview
    // beside the text: brain.css switches it on with a container query on the pane.
    const wTab = h('button', { type: 'button', class: 'be-tab', 'aria-pressed': 'true' }, 'Write');
    const vTab = h('button', { type: 'button', class: 'be-tab', 'aria-pressed': 'false' }, 'Preview');
    const swap = (v) => { root.dataset.view = v; wTab.setAttribute('aria-pressed', String(v === 'write')); vTab.setAttribute('aria-pressed', String(v === 'preview')); if (v === 'preview') paint(); };
    wTab.addEventListener('click', () => { swap('write'); area.focus({ preventScroll: true }); });
    vTab.addEventListener('click', () => swap('preview'));
    root = h('div', { class: 'be be-desk', 'data-view': 'write' },
      h('div', { class: 'doc-head editing' }, h('h1', {}, noteTitle(page.title)), h('span', { class: 'doc-state' }, 'Editing'), state,
        h('div', { class: 'doc-actions' }, closeBtn)),
      about ? h('p', { class: 'be-about' }, about) : null,
      h('div', { class: 'be-switch' }, h('div', { class: 'be-tabs', role: 'group', 'aria-label': 'Write or preview' }, wTab, vTab)),
      toolbar,
      h('div', { class: 'edit-split' },
        h('div', {}, h('label', { for: areaId, class: 'label' }, 'Markdown'), area),
        h('div', {}, h('div', { class: 'label' }, 'How it will look'), preview)),
      note,
      (() => { const t = tip('Saving', `If ${agent.display_name} changes this page meanwhile, both changes are kept; when you both changed the same lines you pick what to keep.`);
        return [h('p', { class: 'when be-saves' }, 'Saves as you type. ', t.btn), t.more]; })());
    mount.replaceChildren(root);
  }

  // The toolbar sits on top of the on-screen keyboard: the editor is fitted to what is visible.
  const vv = window.visualViewport;
  const fit = () => {
    if (!onPhone || !vv) return;
    root.style.top = `${Math.max(0, vv.offsetTop)}px`;
    root.style.height = `${vv.height}px`;
  };
  if (vv) { vv.addEventListener('resize', fit); vv.addEventListener('scroll', fit); fit(); }

  // ── life ────────────────────────────────────────────────────────────────────────────────────────────────────
  area.addEventListener('input', () => {
    setState('unsaved'); paint(); later();
    clearTimeout(keepT); keepT = setTimeout(keep, 300);
  });
  area.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); save(); }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'b') { e.preventDefault(); wrapIn('**')(); }
  });
  const editing = (open) => api(`${base}/editing`, { method: 'POST', body: { path: page.path, open } }).catch(() => {});
  editing(true);
  beat = setInterval(() => { if (!gone && Date.now() - lastSaved > BEAT_MS / 2) editing(true); }, BEAT_MS);
  const hidden = () => { if (document.visibilityState === 'hidden') { keep(); save(); } };
  const online = () => { if (dirty()) save(); };
  const away = () => leave(false);
  document.addEventListener('visibilitychange', hidden);
  window.addEventListener('online', online);
  if (!ownLeave) window.addEventListener('hashchange', away);

  async function leave(byClose) {
    if (gone) return;
    gone = true;
    clearTimeout(timer); clearTimeout(retry); clearInterval(beat); clearTimeout(keepT);
    keep();
    document.removeEventListener('visibilitychange', hidden);
    window.removeEventListener('online', online);
    window.removeEventListener('hashchange', away);
    if (vv) { vv.removeEventListener('resize', fit); vv.removeEventListener('scroll', fit); }
    if (byClose) { closeBtn.disabled = true; }
    const ok = await save({ editing: false });
    editing(false);
    if (onPhone) { root.remove(); document.documentElement.classList.remove('be-open'); }
    onClose({ text: baseText, version: baseVersion, saved: ok, kept: !ok && dirty() });
  }

  if (draft) { setState('unsaved'); say(`Your changes from ${when(Math.round((draft.at || Date.now()) / 1000))} are back.`); later(); } else setState('saved');
  paint();
  area.focus({ preventScroll: true });
  const c = area.value.length < 200 ? area.value.length : 0;       // a new or short page: carry on at its end
  area.setSelectionRange(c, c);
  return { leave: () => leave(false), save, area };
}

// ── history: who changed the page, and each earlier version (to look at, or bring back) ──────────────────────
export async function showHistory({ agent, base, page, restore }) {
  const body = h('div', { class: 'be-hist' }, h('p', { class: 'when' }, 'Loading…'));
  const close = sheet({ title: 'History', body });
  let d;
  try { d = await getJSON(`${base}/history?path=${encodeURIComponent(page.path)}`); } catch (e) { body.replaceChildren(h('p', { class: 'none' }, 'The history could not be read.')); return; }
  if (!d.changes.length) { body.replaceChildren(h('p', { class: 'none' }, 'No history yet.')); return; }
  body.replaceChildren(
    ...d.changes.map((c, i) => h('button', { type: 'button', class: 'be-hist-row', onclick: async () => {
      let was;
      try { was = await getJSON(`${base}/page?path=${encodeURIComponent(c.path || page.path)}&rev=${c.rev}`); } catch (e) { return; }
      body.replaceChildren(
        h('button', { type: 'button', class: 'bt-text-btn be-hist-back', onclick: () => { close(); showHistory({ agent, base, page, restore }); } }, '‹ All changes'),
        h('p', { class: 'when' }, `As it was ${when(c.when)}, after ${whoWord(c.who, agent)}'s change.`),
        h('div', { class: 'be-hist-page doc-body' }, ...markdown(was.text)),
        i === 0 ? h('p', { class: 'when' }, 'This is the latest saved version.')
          : h('button', { type: 'button', class: 'btn be-restore', onclick: () => { close(); restore(was.text); } }, 'Bring this version back'));
    } },
    h('strong', {}, whoWord(c.who, agent)), h('span', { class: 'bt-where' }, when(c.when)),
    h('span', { class: 'be-hist-n' }, [c.added ? `+${c.added}` : '', c.removed ? `−${c.removed}` : ''].filter(Boolean).join(' ') || 'no lines'))));
}

// ── to-dos ticked on the page itself ───────────────────────────────────────────────────────────────────────────
// A to-do line as the page view draws one (util.js markdown: "- [ ] words", also numbered, nested or quoted).
const TODO = /^((?:\s{0,3}>\s?)*\s*(?:[-*+]|\d+[.)])\s+\[)( |x|X)(\]\s+)(.*)$/;
export function todoLines(text) {
  const out = [];
  let fence = false;
  String(text).split('\n').forEach((l, i) => {
    if (/^\s*```/.test(l)) { fence = !fence; return; }
    if (!fence && TODO.test(l)) out.push(i);
  });
  return out;
}
const letters = (s) => String(s).normalize('NFKD').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '');

// The k-th to-do of the page ticked or unticked; null when the line is not the one shown (``shown``: its words).
export function toggleTodo(text, k, shown) {
  const lines = String(text).split('\n');
  const at = todoLines(text)[k];
  if (at === undefined) return null;
  const m = lines[at].match(TODO);
  const plain = m[4].replace(/!?\[\[([^\]|]+)\|([^\]]+)\]\]/g, '$2').replace(/!?\[\[([^\]]+)\]\]/g, '$1').replace(/\[([^\]]*)\]\([^)]*\)/g, '$1');
  const want = letters(plain).slice(0, 24), got = letters(shown);
  if (want && !got.startsWith(want) && !want.startsWith(got.slice(0, want.length))) return null;
  const done = m[2] === ' ';
  lines[at] = `${m[1]}${done ? 'x' : ' '}${m[3]}${m[4]}`;
  return { text: lines.join('\n'), done };
}

// Make the to-do boxes drawn under `el` tickable. from: how many to-dos of the page come before `el`'s first one.
// onTick(k, shownWords, li) does the saving.
export function armTodos(el, from, onTick) {
  el.querySelectorAll('li.todo').forEach((li, j) => {
    const box = li.querySelector(':scope > .box');
    if (!box || box.dataset.armed) return;
    box.dataset.armed = '1';
    const words = () => [...li.childNodes].filter((n) => n !== box && !(n.nodeType === 1 && /^(UL|OL)$/.test(n.tagName))).map((n) => n.textContent).join('').trim();
    const sync = () => {
      const done = li.classList.contains('done');
      box.setAttribute('aria-checked', String(done));
      box.setAttribute('aria-label', `${done ? 'Done' : 'To do'}: ${words()}`);
    };
    box.setAttribute('role', 'checkbox');
    box.setAttribute('tabindex', '0');
    box.classList.add('tickable');
    sync();
    const go = async (e) => {
      e.preventDefault();
      if (box.getAttribute('aria-busy') === 'true') return;
      box.setAttribute('aria-busy', 'true');
      const ok = await onTick(from + j, words(), li);
      box.removeAttribute('aria-busy');
      if (ok) { const done = !li.classList.contains('done'); li.classList.toggle('done', done); box.textContent = done ? '☑' : '☐'; sync(); }
    };
    box.addEventListener('click', go);
    box.addEventListener('keydown', (e) => { if (e.key === ' ' || e.key === 'Enter') go(e); });
  });
}
