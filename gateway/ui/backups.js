// Settings › Backups (13 Dec; gateway/backups.py): the nightly backup at a glance, for whoever manages Logos. Whether
// it is fine, late or failing (one rule, the same as the Backups widget and Settings › Health), when it last worked
// and runs next, its size, which agents are in it and where it is kept; the machine backups (Proxmox) when Servers is
// set up; and that restoring is done on the server (docs/backups.md). A widget's or Health's Backups row opens it.
import { h, getJSON, clockTime, loading, emptyState } from './util.js';
import { group, setRow, blocks, slot } from './setting.js';
import { holdPlace } from './models.js';

const PATH = '/api/v2/backups';
const DOCS = 'https://github.com/GregsGreyCode/Logos/blob/main/docs/backups.md#restoring';
// Each state as Health marks its rows (setting.css .health-mark).
const MARK = { ok: ['ok', '✓', 'Fine'], late: ['warn', '!', 'Late'], failed: ['fail', '✗', 'Failing'], never: ['warn', '!', 'Not run yet'] };

function mark(state) {
  const [cls, glyph, word] = MARK[state] || MARK.never;
  return h('span', { class: `health-mark health-${cls}`, role: 'img', 'aria-label': word, title: word }, glyph);
}
const age = (hours) => (hours < 1 ? 'less than an hour' : hours < 48 ? `${Math.round(hours)} h` : `${Math.floor(hours / 24)} days`);
const size = (bytes) => (bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : bytes >= 1e6 ? `${Math.round(bytes / 1e6)} MB` : `${Math.max(1, Math.round(bytes / 1e3))} kB`);
// "today at 01:30", "tomorrow at 01:30", "yesterday at …", within a week "Monday at …", else "4 Dec at …".
export function at(ts, now = new Date()) {
  const d = new Date(ts * 1000);
  const days = Math.round((new Date(d.toDateString()) - new Date(now.toDateString())) / 86400000);
  const day = { 0: 'today', 1: 'tomorrow', [-1]: 'yesterday' }[days]
    || (Math.abs(days) < 7 ? d.toLocaleDateString([], { weekday: 'long' }) : d.toLocaleDateString([], { day: 'numeric', month: 'short' }));
  return `${day} at ${clockTime(ts)}`;
}

// The words for the state: ok and never as they are, late and failed with how long it has been (a warning: in view).
export function stateWords(d) {
  if (d.state === 'ok') return 'Fine';
  if (d.state === 'never') return d.installed ? 'No backup has finished yet' : 'Not set up on this machine';
  if (d.last_failed) return 'The last run failed';
  return `${d.state === 'late' ? 'Late' : 'Failing'}: none for ${age(d.age_h || 0)}`;
}

// The row of the Settings list ({value, problem}, as settings.js statusOf).
export function backupsSummary() {
  return getJSON(PATH).then((d) => {
    if (d.state === 'failed') return { value: 'Failing', problem: `Backups: ${stateWords(d).toLowerCase()}` };
    return { value: { ok: 'Fine', late: 'Late', never: d.installed ? 'Not run yet' : 'Not set up' }[d.state] || '', problem: null };
  });
}

function glance(d) {
  const rows = [
    setRow({ title: 'Nightly backup', short: stateWords(d), cls: `backups-state health-row-${MARK[d.state] ? MARK[d.state][0] : 'warn'}`,
      attrs: { 'data-state': d.state }, control: mark(d.state) }),
    setRow({ title: 'Last backup', short: d.last_ok ? `${at(d.last_ok)} · ${age(d.age_h || 0)} ago` : 'None yet', cls: 'backups-last' }),
  ];
  if (d.next_run) rows.push(setRow({ title: 'Next run', short: at(d.next_run), cls: 'backups-next' }));
  if (d.bytes) rows.push(setRow({ title: 'Size', short: `${size(d.bytes)}${d.files ? ` · ${d.files} files` : ''}`, cls: 'backups-size' }));
  if ((d.agents || []).length) rows.push(setRow({ title: 'Agents included', short: d.agents.join(', '), cls: 'backups-agents' }));
  rows.push(setRow({ title: 'Folder', short: d.folder || '', cls: 'backups-folder',
    more: ['The nightly backup is one copy, replaced each night; keep older copies where it is copied to.'] }));
  return group('At a glance', { label: 'At a glance', cls: 'backups-glance' }, ...rows);
}

function machines(d) {
  const list = d.machines || [];
  if (!list.length) return null;
  return group('Machine backups', { label: 'Machine backups', cls: 'backups-machines' },
    ...list.map((m) => setRow({ title: m.name, short: `${m.ran ? at(m.ran) : ''}${m.detail ? `${m.ran ? ' · ' : ''}${m.detail}` : ''}`,
      cls: 'backups-machine', attrs: { 'data-ok': String(!!m.ok) }, control: mark(m.ok ? 'ok' : 'failed') })));
}

function restore() {
  return group('Restoring', { label: 'Restoring', cls: 'backups-restore' },
    setRow({ title: 'Restoring', short: 'Restoring is done on the server.', cls: 'backups-restore-row',
      more: [h('a', { href: DOCS, target: '_blank', rel: 'noopener' }, 'How to restore: docs/backups.md')] }));
}

export function backupsPage(body) {
  let alive = true;
  const page = slot(loading('rows', 5));
  body.replaceChildren(blocks({ cls: 'backups-page' }, ...page.nodes));

  function draw(d) {
    if (!alive) return;
    holdPlace(body, () => page.fill(glance(d), machines(d), restore()));
  }
  getJSON(PATH).then(draw, () => {
    if (!alive) return;
    page.fill(group('', { label: 'Backups' }, emptyState({ icon: 'lock', heading: 'Only whoever manages Logos can see this', action: { admin: true } })));
  });
  return () => { alive = false; };
}
