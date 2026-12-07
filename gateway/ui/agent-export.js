// Export an agent (7 Dec; gateway/agent_export_api.py, docs/agent-export.md): a person's agent as one encrypted
// file they can take to another Logos. One sheet, the same from People (whoever manages Logos, for anyone) and from
// Settings › Your account (for yourself): the files already made (download, delete), then a passphrase typed twice
// and "Make the file", then how far it is. The passphrase goes to the server once and is kept nowhere.
import { h, api, getJSON, sheet, revealable } from './util.js';

const size = (n) => (n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n >= 1e6 ? `${(n / 1e6).toFixed(n < 1e7 ? 1 : 0)} MB` : `${Math.max(1, Math.round(n / 1e3))} kB`);
const day = (t) => new Date(t * 1000).toLocaleDateString([], { day: 'numeric', month: 'short' });

// `username`: whose agent; `name`: their name; `self`: it is your own.
export function exportSheet({ username, name, self = false }) {
  const enc = encodeURIComponent(username);
  const base = `/api/v2/people/${enc}/exports`;
  const whose = self ? 'your' : `${name}’s`;
  const body = h('div', { class: 'ax-body stack' }, h('p', { class: 'when' }, 'Loading…'));
  const note = h('p', { class: 'when ax-note', role: 'status' });
  let alive = true, timer = null, typed = false;

  function made(list) {
    if (!list.length) return null;
    return h('section', { class: 'ax-made', 'aria-label': 'Files made' }, h('h3', {}, 'Files made'),
      h('ul', { class: 'plain-list ax-list' }, list.map((e) => h('li', { class: 'ax-file' },
        h('div', { class: 'ax-file-what' }, h('strong', {}, `${day(e.created)} · ${size(e.bytes)}`),
          h('span', { class: 'when' }, `${e.by ? `Made by ${e.by}. ` : ''}Deleted from this Logos on ${day(e.expires)}.`)),
        h('div', { class: 'row' },
          h('a', { class: 'btn', href: `${base}/${e.id}/download`, download: '' }, 'Download'),
          h('button', { type: 'button', class: 'btn quiet', onclick: async (ev) => {
            if (ev.target.dataset.armed !== '1') { ev.target.dataset.armed = '1'; ev.target.textContent = 'Press again to delete'; return; }
            const r = await api(`${base}/${e.id}`, { method: 'DELETE' });
            note.textContent = r.ok ? 'Deleted.' : 'Could not delete it.';
            load();
          } }, 'Delete'))))));
  }

  function form(d) {
    const one = h('input', { id: 'ax-pass', type: 'password', autocomplete: 'new-password', placeholder: `At least ${d.min_passphrase} characters` });
    const two = h('input', { id: 'ax-pass2', type: 'password', autocomplete: 'new-password' });
    const msg = h('p', { class: 'when ax-msg', role: 'alert' });
    for (const el of [one, two]) el.addEventListener('input', () => { typed = !!(one.value || two.value); });
    return h('form', { class: 'form ax-form', 'aria-label': 'Make a file', onsubmit: async (ev) => {
      ev.preventDefault();
      if (one.value.length < d.min_passphrase) { msg.textContent = `Choose a passphrase of at least ${d.min_passphrase} characters.`; one.focus(); return; }
      if (one.value !== two.value) { msg.textContent = 'The two passphrases are not the same.'; two.focus(); return; }
      msg.textContent = '';
      const r = await api(base, { method: 'POST', body: { passphrase: one.value } });
      const out = await r.json().catch(() => ({}));
      if (!r.ok) { msg.textContent = out.message || 'That did not work.'; return; }
      typed = false; note.textContent = '';
      load();
    } },
    h('h3', {}, 'Make a file'),
    h('p', { class: 'when' }, `Everything ${whose} agent knows goes into one file: its brain and memories, its conversations, the photos and `
      + `documents sent to it, its skills, and ${self ? 'your' : 'their'} own calendars, lists, voice profile and mailbox connection. `
      + 'Nothing changes here: the agent stays as it is.'),
    h('p', { class: 'notice ax-warn' }, 'The file is locked with a passphrase you choose now. The passphrase is kept nowhere: without it the file cannot be opened, '
      + 'by anyone, ever. Whoever has both the file and the passphrase can read all of it.'),
    h('label', { for: 'ax-pass', class: 'field-label' }, 'Passphrase'), revealable(one),
    h('label', { for: 'ax-pass2', class: 'field-label' }, 'The passphrase again'), revealable(two),
    msg, h('div', { class: 'row' }, h('button', { type: 'submit', class: 'btn primary' }, 'Make the file')));
  }

  function draw(d) {
    const job = d.job || {};
    const parts = [];
    if (job.state === 'running') {
      parts.push(h('section', { class: 'ax-running', 'aria-label': 'Making the file', 'aria-live': 'polite' }, h('h3', {}, 'Making the file…'),
        h('p', {}, job.label || 'Working'), h('p', { class: 'when' }, 'With many photos this takes a while. You can close this and come back.')));
    } else {
      if (job.state === 'failed') parts.push(h('p', { class: 'notice ax-failed', role: 'alert' }, job.error || 'The export could not be made.'));
      if (job.state === 'done') parts.push(h('p', { class: 'notice ax-done', role: 'status' }, 'The file is ready. Download it, then delete it here once it is safely elsewhere.'));
    }
    const list = made(d.exports || []);
    if (list) parts.push(list);
    if (job.state !== 'running') parts.push(d.can ? form(d) : h('p', { class: 'when ax-why' }, d.why_not || 'It cannot be exported just now.'));
    parts.push(note);
    body.replaceChildren(...parts);
  }

  async function load() {
    clearTimeout(timer);
    let d;
    try { d = await getJSON(base); } catch (e) {
      body.replaceChildren(h('p', { class: 'notice' }, e.status === 403 ? 'Only they, or whoever manages Logos, can export their agent.' : 'Could not load this.'));
      return;
    }
    if (!alive) return;
    const running = (d.job || {}).state === 'running';
    if (!typed || running) draw(d);                  // a passphrase being typed is not wiped by a reload
    if (running) timer = setTimeout(() => { if (alive) load(); }, 2000);
  }

  const close = sheet({ title: self ? 'Export your agent' : `Export ${name}’s agent`, body, onClose: () => { alive = false; clearTimeout(timer); } });
  load();
  return close;
}
