// Bring in an agent file (10 Dec; gateway/agent_import_api.py, docs/agent-export.md): the file made with Export on
// another Logos, put into a person's own agent here.
//
// TWO things are exported, each a settings row (setting.js setRow), for Settings › Your account and for the set-up
// walkthrough alike:
//
//     importRow(state, { fresh = false, username, name, onDone } = {})
//     copiesRow(state, { username, name } = {})       the copies kept of the agent as it was (at the end of this file)
//
//   state      the app's state: state.me.username is whose agent, unless `username` says otherwise
//   fresh      the caller's own words for the row: true in set-up ("Bring your agent"), false in Settings. It only
//              changes the row's title. Whether the agent really is new is the server's answer, never this.
//   username   someone else's agent (only whoever manages Logos may), with `name` for the sheet's title
//   onDone     called with the result once something was brought in
//
// GET /api/v2/people/<username>/imports?look=1 answers `fresh` (whether their agent is still new) for a caller that
// wants to know before showing the row; the row itself does not ask.
// The row is hidden until the server says an agent file can be brought in for that person (they have an agent of
// their own, and it has been started), so a caller can append it without asking first. Its button opens one sheet:
// the file and its passphrase, then what is in the file with a switch for each part, then Import. An agent that
// already has conversations or notes of its own asks once more, naming the copy that is kept. The passphrase stays
// in this sheet's memory until it closes and is sent with each of the two steps; the file is sent once.
import { h, api, getJSON, sheet, revealable, ask } from './util.js';
import { setRow, valueButton, toggle } from './setting.js';

const size = (n) => (n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n >= 1e6 ? `${(n / 1e6).toFixed(n < 1e7 ? 1 : 0)} MB` : `${Math.max(1, Math.round(n / 1e3))} kB`);
const day = (t) => new Date(t * 1000).toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' });
const COPIES_CHANGED = 'logos:agent-copies';

function importSheet({ username, title, onDone }) {
  const base = `/api/v2/people/${encodeURIComponent(username)}/imports`;
  const body = h('div', { class: 'ai-body stack' }, h('p', { class: 'when' }, 'Loading…'));
  let alive = true, timer = null;
  let sent = null;            // { file, id }: the file already on the server
  let passphrase = '';
  let opened = null;          // what the server said is in it
  const show = (...kids) => body.replaceChildren(...kids.flat().filter(Boolean));

  // 1. The file and its passphrase.
  function pick(status, message = '') {
    const file = h('input', { id: 'ai-file', type: 'file', accept: '.logos-agent' });
    const pass = h('input', { id: 'ai-pass', type: 'password', autocomplete: 'off' });
    const msg = h('p', { class: 'when ai-msg', role: 'alert' }, message);
    const go = h('button', { type: 'submit', class: 'btn primary' }, 'Open');
    if (sent) pass.value = passphrase;
    show(h('form', { class: 'form ai-form', 'aria-label': 'The file', onsubmit: async (ev) => {
      ev.preventDefault();
      const chosen = file.files[0] || (sent && sent.file);
      if (!chosen) { msg.textContent = 'Choose the file.'; return; }
      if (!pass.value) { msg.textContent = 'Type its passphrase.'; pass.focus(); return; }
      if (status.max_bytes && chosen.size > status.max_bytes) { msg.textContent = 'There is not enough room on this Logos for that file.'; return; }
      go.disabled = true;
      try {
        if (!sent || sent.file !== chosen) {
          msg.textContent = 'Sending the file…';
          const r = await api(base, { method: 'POST', raw: chosen, headers: { 'Content-Type': 'application/octet-stream' } });
          const out = await r.json().catch(() => ({}));
          if (!r.ok) { msg.textContent = out.message || 'The file could not be sent.'; return; }
          sent = { file: chosen, id: out.upload.id };
        }
        msg.textContent = 'Opening it…';
        const r = await api(`${base}/${sent.id}/open`, { method: 'POST', body: { passphrase: pass.value } });
        const out = await r.json().catch(() => ({}));
        if (!r.ok) {
          if (out.error === 'no_file') sent = null;
          msg.textContent = out.message || 'The file could not be opened.';
          if (out.error === 'wrong_passphrase') pass.focus();
          return;
        }
        passphrase = pass.value; opened = out;
        if (alive) parts();
      } catch (e) { msg.textContent = 'The file could not be sent.'; } finally { go.disabled = false; }
    } },
    h('label', { for: 'ai-file', class: 'field-label' }, 'File'), file,
    sent ? h('p', { class: 'when ai-sent' }, `${sent.file.name} is here already.`) : null,
    h('label', { for: 'ai-pass', class: 'field-label' }, 'Passphrase'), revealable(pass),
    msg, h('div', { class: 'row' }, go)));
  }

  // 2. What is in it: a switch for each part, then Import.
  function parts(message = '') {
    const from = opened.from || {};
    const switches = new Map();
    const rows = opened.parts.map((p) => {
      const sw = toggle({ label: p.what, checked: p.can && !p.credential, disabled: !p.can });
      switches.set(p.name, sw.input);
      return setRow({ title: p.what, short: `${size(p.bytes)} · ${p.does}`, cls: `ai-part ai-part-${p.name}`, control: sw,
        keep: p.can ? [] : [p.why_not] });
    });
    const msg = h('p', { class: 'when ai-msg', role: 'alert' }, message);
    const go = h('button', { type: 'button', class: 'btn primary ai-go' }, 'Import');
    go.addEventListener('click', async () => {
      const chosen = opened.parts.filter((p) => switches.get(p.name).checked).map((p) => p.name);
      if (!chosen.length) { msg.textContent = 'Choose at least one part.'; return; }
      let replace = false;
      const start = () => api(`${base}/${opened.id}/apply`, { method: 'POST', body: { passphrase, parts: chosen, replace } });
      const sure = () => ask({ title: 'Replace what this agent has?', cls: 'ai-sure', danger: true, yes: 'Replace',
        text: `This agent already has conversations or notes of its own. A copy of it as it is now is kept for ${opened.keep_days} days.` });
      if (opened.needs_replace) { if (!await sure()) return; replace = true; }
      go.disabled = true;
      try {
        let r = await start();
        let out = await r.json().catch(() => ({}));
        if (r.status === 409 && out.error === 'needs_replace' && !replace) {       // it was written in since the file was opened
          if (!await sure()) return;
          replace = true; r = await start(); out = await r.json().catch(() => ({}));
        }
        if (!r.ok) { msg.textContent = out.message || 'That did not work.'; return; }
        if (alive) load();
      } finally { go.disabled = false; }
    });
    show(h('section', { class: 'ai-parts', 'aria-label': 'What is in the file' },
      h('h3', {}, `${from.agent_display_name || 'An agent'}, ${from.display_name || from.username || 'someone'}’s`),
      h('p', { class: 'when ai-from' }, `Made on ${day(from.created || 0)} · ${size(opened.bytes)}`),
      h('div', { class: 'ai-list' }, rows)),
    h('p', { class: 'when ai-stops' }, 'The agent stops while this runs: a reply in progress is lost.'),
    msg, h('div', { class: 'row' }, go,
      h('button', { type: 'button', class: 'btn quiet ai-other', onclick: () => { sent = null; opened = null; passphrase = ''; load(); } }, 'Another file')));
  }

  // 3. How far it is, and how it ended.
  function running(job) {
    show(h('section', { class: 'ai-running', 'aria-label': 'Bringing it in', 'aria-live': 'polite' },
      h('h3', {}, job.kind === 'import_put_back' ? 'Putting the agent back…' : 'Bringing it in…'), h('p', {}, job.label || 'Working')));
  }
  function done(job) {
    const res = job.result || {};
    const copy = res.copy || {};
    show(h('section', { class: 'ai-done', 'aria-label': 'Done' }, h('h3', {}, 'Done'),
      h('ul', { class: 'plain-list ai-results' }, (res.parts || []).map((p) => h('li', {}, h('strong', {}, p.what || p.name), h('span', { class: 'when' }, ` ${p.result}`)))),
      (res.notes || []).map((n) => h('p', { class: 'notice' }, n)),
      copy.delete_after ? h('p', { class: 'when ai-copy' }, `A copy of the agent as it was is kept until ${day(copy.delete_after)}.`) : null));
    if (job.kind === 'import') window.dispatchEvent(new CustomEvent(COPIES_CHANGED, { detail: username }));     // a copy was kept: its row counts again
    if (onDone && job.kind === 'import') onDone(res);
  }

  async function load() {
    clearTimeout(timer);
    let d;
    try { d = await getJSON(base); } catch (e) {
      show(h('p', { class: 'notice' }, e.status === 403 ? 'Only they, or whoever manages Logos, can bring a file into their agent.' : 'Could not load this.'));
      return;
    }
    if (!alive) return;
    const job = d.job || {};
    if (job.state === 'running') { running(job); timer = setTimeout(() => { if (alive) load(); }, 2000); return; }
    if (job.state === 'done' && opened) { opened = null; sent = null; passphrase = ''; done(job); return; }
    const failed = job.state === 'failed' && opened ? (job.error || 'It could not be brought in.') : '';
    if (!d.can) { show(h('p', { class: 'when ai-why' }, d.why_not || 'Nothing can be brought in just now.')); return; }
    if (opened && (failed || d.upload)) parts(failed); else pick(d, failed);
  }

  const close = sheet({ title, body, onClose: () => { alive = false; clearTimeout(timer); passphrase = ''; } });
  load();
  return close;
}

export function importRow(state, { fresh = false, username = null, name = '', onDone = null } = {}) {
  const who = username || state.me.username;
  const mine = who === state.me.username;
  const btn = valueButton({ value: 'Import', label: 'Agent from another Logos', cls: 'acc-import-pick',
    onOpen: () => importSheet({ username: who, title: mine ? 'Bring in an agent file' : `Bring a file into ${name || who}’s agent`, onDone }) });
  const row = setRow({ title: fresh ? 'Bring your agent' : 'Agent from another Logos', short: 'The file made with Export there.', cls: 'acc-import', control: btn });
  row.hidden = true;
  getJSON(`/api/v2/people/${encodeURIComponent(who)}/imports`)
    .then((d) => { row.hidden = !(d.can || d.job || d.upload); }).catch(() => {});
  return row;
}

// The copies kept (10 Dec): before an import replaces anything, and before a copy is put back, the agent as it is
// then is copied and kept for 30 days. One row, hidden while there is none (and while bringing in is switched off:
// the server answers no then), whose button opens one sheet: each copy with when it was made, its size and when it
// goes, Put back (asked once: the agent stops, and what it has now is copied first) and Delete (pressed twice).
const moment = (t) => new Date(t * 1000).toLocaleString([], { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
const WHY = { import: 'Before an import', 'put back': 'Before a copy was put back' };

export function copiesSheet({ username, title, onClose }) {
  const base = `/api/v2/people/${encodeURIComponent(username)}/imports`;
  const body = h('div', { class: 'ai-body ai-copies stack' }, h('p', { class: 'when' }, 'Loading…'));
  const note = h('p', { class: 'when ai-note', role: 'status' });
  let alive = true, timer = null;
  let KEEP = 30;              // days, as the server says
  let asked = null;           // the copy this sheet asked to put back: its job's end is shown here, an older one's is not

  function list(copies) {
    if (!copies.length) return h('p', { class: 'when ai-none' }, 'No copies are kept.');
    return h('ul', { class: 'plain-list ax-list ai-copy-list', 'aria-label': 'Kept copies' }, copies.map((c) => h('li', { class: 'ax-file ai-kept' },
      h('div', { class: 'ax-file-what' }, h('strong', {}, `${moment(c.made)} · ${size(c.bytes || 0)}`),
        h('span', { class: 'when' }, `${WHY[c.why] ? `${WHY[c.why]}. ` : ''}Deleted on ${day(c.delete_after)}.`)),
      h('div', { class: 'row' },
        h('button', { type: 'button', class: 'btn ai-back', onclick: async (ev) => {
          const yes = await ask({ title: 'Put this copy back?', cls: 'ai-back-sure', danger: true, yes: 'Put back',
            text: `The agent stops while this runs: a reply in progress is lost. What it has now is copied first and kept for ${KEEP} days.` });
          if (!yes) return;
          ev.target.disabled = true; note.textContent = '';
          const r = await api(`${base}/copies/${c.id}/restore`, { method: 'POST' }).catch(() => null);
          const out = r ? await r.json().catch(() => ({})) : {};
          if (!r || !r.ok) { note.textContent = out.message || 'That did not work.'; ev.target.disabled = false; if (r && r.status === 404) load(); return; }
          asked = c;
          load();
        } }, 'Put back'),
        h('button', { type: 'button', class: 'btn quiet ai-forget', onclick: async (ev) => {
          if (ev.target.dataset.armed !== '1') { ev.target.dataset.armed = '1'; ev.target.textContent = 'Press again to delete'; return; }
          const r = await api(`${base}/copies/${c.id}`, { method: 'DELETE' }).catch(() => null);
          const out = r && !r.ok ? await r.json().catch(() => ({})) : {};
          note.textContent = r && r.ok ? 'Deleted.' : (out.message || 'Could not delete it.');
          load();
        } }, 'Delete')))));
  }

  function draw(d) {
    const job = d.job || {};
    KEEP = d.keep_days || KEEP;
    const parts = [];
    if (job.state === 'running') {
      parts.push(h('section', { class: 'ai-running', 'aria-label': 'Working', 'aria-live': 'polite' },
        h('h3', {}, job.kind === 'import_put_back' ? 'Putting the agent back…' : 'Bringing a file in…'), h('p', {}, job.label || 'Working')));
    } else {
      if (asked && job.kind === 'import_put_back' && job.state === 'failed') {
        parts.push(h('p', { class: 'notice ai-failed', role: 'alert' }, job.error || 'The copy could not be put back.'));
      }
      if (asked && job.kind === 'import_put_back' && job.state === 'done') {
        const kept = (job.result || {}).copy || {};
        parts.push(h('section', { class: 'ai-done', 'aria-label': 'Done', role: 'status' }, h('h3', {}, 'Done'),
          h('p', {}, `The agent is as it was on ${moment(asked.made)}.`),
          ((job.result || {}).notes || []).map((n) => h('p', { class: 'notice' }, n)),
          kept.delete_after ? h('p', { class: 'when ai-copy' }, `What it had just before is kept until ${day(kept.delete_after)}.`) : null));
      }
      parts.push(list(d.copies || []));
    }
    parts.push(note);
    body.replaceChildren(...parts.flat().filter(Boolean));
  }

  async function load() {
    clearTimeout(timer);
    let d;
    try { d = await getJSON(base); } catch (e) {
      body.replaceChildren(h('p', { class: 'notice' }, e.status === 403 ? 'Only they, or whoever manages Logos, can see the copies of their agent.' : 'Could not load this.'));
      return;
    }
    if (!alive) return;
    draw(d);
    if ((d.job || {}).state === 'running') timer = setTimeout(() => { if (alive) load(); }, 2000);
  }

  const close = sheet({ title, body, onClose: () => { alive = false; clearTimeout(timer); if (onClose) onClose(); } });
  load();
  return close;
}

export function copiesRow(state, { username = null, name = '' } = {}) {
  const who = username || state.me.username;
  const mine = who === state.me.username;
  const btn = valueButton({ value: '', label: 'Kept copies', cls: 'acc-copies-pick',
    onOpen: () => copiesSheet({ username: who, title: mine ? 'Kept copies of your agent' : `Kept copies of ${name || who}’s agent`, onClose: look }) });
  const row = setRow({ title: 'Kept copies', short: 'The agent as it was before an import.', cls: 'acc-copies', control: btn });
  row.hidden = true;
  function look() {
    getJSON(`/api/v2/people/${encodeURIComponent(who)}/imports`).then((d) => {
      const n = (d.copies || []).length;
      btn.setValue(String(n));
      row.hidden = !n && !((d.job || {}).kind === 'import_put_back' && d.job.state === 'running');
    }).catch(() => { row.hidden = true; });
  }
  look();
  const changed = (ev) => { if (!row.isConnected) window.removeEventListener(COPIES_CHANGED, changed); else if (ev.detail === who) look(); };
  window.addEventListener(COPIES_CHANGED, changed);
  return row;
}
