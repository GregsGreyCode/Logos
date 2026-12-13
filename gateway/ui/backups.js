// Settings › Backups (13 Dec; gateway/backups.py): the nightly backup at a glance, for whoever manages Logos. Whether
// it is fine, late or failing (one rule, the same as the Backups widget and Settings › Health), when it last worked
// and runs next, its size, which agents are in it and where it is kept (a warning in view when the folder is on the
// machine's own disk: one disk failure would lose Logos and its backup together); the machine backups (Proxmox) when Servers is
// set up; and that restoring is done on the server (docs/backups.md). A widget's or Health's Backups row opens it.
// Back up now (stage 2) starts the same run as the timer, at most once every ten minutes, and the page asks again until
// it ends. Alerts: the Backups widget's own line of Settings › Notifications (Alert, Quiet or Off), the one alert.
// Agents (stage 3, GET /api/v2/backups/agents): a row per person's agent, opening a small sheet with what of it last
// night's backup has, their finished exports (the export sheet) and the copies kept of it (whose Put back is on their
// page, or in the sheet of kept copies): only the screens that exist, and only as far as whoever looks may use them.
import { h, api, getJSON, clockTime, loading, emptyState, sheet } from './util.js';
import { getPref, setPref } from './prefs.js';
import { group, setRow, actionRow, openRow, valueButton, blocks, slot } from './setting.js';
import { holdPlace } from './models.js';
import { levelControl } from './settings.js';

const PATH = '/api/v2/backups';
const DOCS = 'https://github.com/GregsGreyCode/Logos/blob/main/docs/backups.md#restoring';
const WHERE_DOCS = 'https://github.com/GregsGreyCode/Logos/blob/main/docs/backups.md#where-the-backup-goes';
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
  if (d.state === 'ok') return d.where === 'same_disk' ? 'Fine · only on this machine' : 'Fine';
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

// Where the folder is (gateway/backups.py where): the machine's own disk is a warning, kept in view.
function whereRow(d) {
  const how = h('a', { href: WHERE_DOCS, target: '_blank', rel: 'noopener' }, 'Where the backup goes: docs/backups.md');
  if (d.where === 'same_disk') {
    return setRow({ title: 'On this machine’s own disk: a disk failure loses Logos and its backup together.',
      short: 'Point it at another disk or a network share.', cls: 'st-warn backups-where', attrs: { 'data-where': d.where },
      more: ['Set LOGOS_BACKUP_DIR in ~/.logos/.env to a folder on another disk or a NAS share, or copy this folder off the machine each night (restic, the NAS).', how] });
  }
  if (d.where === 'other_disk') {
    return setRow({ title: 'Where', short: 'On another disk in this machine', cls: 'backups-where', attrs: { 'data-where': d.where },
      more: ['A disk failure spares it, but not a fire, a theft or the machine itself: a copy off the machine is still worth having.', how] });
  }
  if (d.where === 'network') return setRow({ title: 'Where', short: 'On a network share', cls: 'backups-where', attrs: { 'data-where': d.where } });
  return null;
}

function glance(d) {
  const shy = d.state === 'ok' && d.where === 'same_disk';    // works, but only here: the warning colour, not a red mark
  const rows = [
    setRow({ title: 'Nightly backup', short: stateWords(d), cls: `backups-state health-row-${MARK[d.state] ? MARK[d.state][0] : 'warn'}${shy ? ' backups-only-here' : ''}`,
      attrs: { 'data-state': d.state }, control: mark(d.state) }),
    setRow({ title: 'Last backup', short: d.last_ok ? `${at(d.last_ok)} · ${age(d.age_h || 0)} ago` : 'None yet', cls: 'backups-last' }),
  ];
  if (d.next_run) rows.push(setRow({ title: 'Next run', short: at(d.next_run), cls: 'backups-next' }));
  if (d.bytes) rows.push(setRow({ title: 'Size', short: `${size(d.bytes)}${d.files ? ` · ${d.files} files` : ''}`, cls: 'backups-size' }));
  if ((d.agents || []).length) rows.push(setRow({ title: 'Agents included', short: d.agents.join(', '), cls: 'backups-agents' }));
  rows.push(setRow({ title: 'Folder', short: d.folder || '', cls: 'backups-folder',
    more: ['The nightly backup is one copy, replaced each night; keep older copies where it is copied to.'] }));
  const w = whereRow(d);
  if (w) rows.push(w);
  return group('At a glance', { label: 'At a glance', cls: 'backups-glance' }, ...rows);
}

function machines(d) {
  const list = d.machines || [];
  if (!list.length) return null;
  return group('Machine backups', { label: 'Machine backups', cls: 'backups-machines' },
    ...list.map((m) => setRow({ title: m.name, short: `${m.ran ? at(m.ran) : ''}${m.detail ? `${m.ran ? ' · ' : ''}${m.detail}` : ''}`,
      cls: 'backups-machine', attrs: { 'data-ok': String(!!m.ok) }, control: mark(m.ok ? 'ok' : 'failed') })));
}

// ── Agents ──
const WHY = { removed: 'Removed', import: 'Before an import', 'put back': 'Before a copy was put back' };
const day = (t) => new Date(t * 1000).toLocaleDateString([], { day: 'numeric', month: 'short' });
const ago = (t, now = Date.now() / 1000) => { const d = Math.floor((now - t) / 86400); return d < 1 ? 'today' : d === 1 ? 'yesterday' : `${d} days ago`; };
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);

export function partsWords(r) {
  const parts = r.parts || [];          // brain, memories, files, conversations: the words as they are
  if (!parts.length) return '';
  return cap(parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}` : parts[0]);
}

// The person's line: in the backup or not, then exports and kept copies when there are any.
export function agentLine(r) {
  const bits = [r.removed ? 'Removed' : (r.parts || []).length ? 'In the backup' : 'Not in the backup yet'];
  if ((r.exports || {}).count) bits.push(plural(r.exports.count, 'export'));
  const kept = (r.kept || []).filter((k) => k.why !== 'removed');
  if (r.removed && (r.kept || [])[0]) bits.push(`kept until ${day(r.kept[0].kept_until)}`);
  if (kept.length) bits.push(plural(kept.length, 'kept copy', 'kept copies'));
  return bits.join(' · ');
}

function agentSheet(r) {
  const whose = r.self ? 'Your agent' : `${r.display_name}’s agent`;
  let close = null;
  const go = (fn) => () => { if (close) close(); fn(); };
  const rows = [setRow({ title: 'Last backup', short: partsWords(r) || 'Not in it', cls: 'bk-agent-parts' })];
  const ex = r.exports || {};
  if (ex.count || (r.open && !r.removed)) {
    const short = ex.count ? `Newest made ${ago(ex.newest)} · the first goes ${day(ex.expires)}` : 'None now';
    rows.push(setRow({ title: 'Exports', short, cls: 'bk-agent-exports',
      more: ['Not in the nightly backup: each lasts a week and holds mail sign-ins.'],
      control: r.open ? valueButton({ value: String(ex.count || 0), label: 'Exports', cls: 'bk-exports-open', onOpen: go(async () => {
        const { exportSheet } = await import('./agent-export.js');
        exportSheet({ username: r.username, name: r.display_name, self: !!r.self });
      }) }) : null }));
  }
  for (const k of r.kept || []) {
    const where = k.in_backup ? 'in the backup' : 'not in the backup yet';
    let control = null;
    if (k.why === 'removed' && r.put_back === 'people') {
      control = valueButton({ value: 'Restore', label: 'Restore', cls: 'bk-kept-open', onOpen: go(() => { location.hash = `#/people/${encodeURIComponent(r.username)}`; }) });
    } else if (k.why !== 'removed' && r.put_back === 'copies') {
      control = valueButton({ value: 'Put back', label: 'Put back', cls: 'bk-kept-open', onOpen: go(async () => {
        const { copiesSheet } = await import('./agent-import.js');
        copiesSheet({ username: r.username, title: r.self ? 'Kept copies of your agent' : `Kept copies of ${r.display_name}’s agent` });
      }) });
    }
    rows.push(setRow({ title: WHY[k.why] || 'Kept copy', short: `Kept until ${day(k.kept_until)} · ${where}`,
      cls: 'bk-agent-kept', attrs: { 'data-in-backup': String(!!k.in_backup) }, control }));
  }
  close = sheet({ title: whose, body: h('div', { class: 'bk-agent-sheet stack' }, group('', { label: whose }, ...rows)) });
}

function agentsGroup(d) {
  const list = d.agents || [];
  if (!list.length) return null;
  return group('Agents', { label: 'Agents', cls: 'backups-agents-list' },
    ...list.map((r) => (r.username
      ? openRow({ title: r.display_name, short: agentLine(r), cls: 'bk-agent', attrs: { 'data-user': r.username }, onOpen: () => agentSheet(r) })
      : setRow({ title: r.display_name, short: (r.parts || []).length ? 'In the backup' : 'Not in the backup yet', cls: 'bk-agent bk-agent-shared', attrs: { 'data-agent': r.agent } }))));
}

function restore() {
  return group('Restoring', { label: 'Restoring', cls: 'backups-restore' },
    setRow({ title: 'Restoring', short: 'Restoring is done on the server.', cls: 'backups-restore-row',
      more: [h('a', { href: DOCS, target: '_blank', rel: 'noopener' }, 'How to restore: docs/backups.md')] }));
}

// The Backups widget's line of Settings › Notifications (homelab › widget:backups), as a row here; none when that
// line is not offered (the household has no homelab widgets).
function alertsGroup() {
  const note = h('p', { class: 'when appearance-note', role: 'status' });
  const g = slot();
  getJSON('/api/v2/notifications/settings').then((d) => {
    const line = (d.groups || []).flatMap((x) => x.widgets || []).find((x) => x.widget === 'backups');
    if (!line) return;
    const save = async (v) => {
      const ok = await setPref('notify_levels', { ...(getPref('notify_levels', {}) || {}), [line.id]: v });
      note.textContent = ok ? 'Saved: it follows you to your other devices.' : 'That could not be saved just now.';
    };
    g.fill(group('Alerts', { label: 'Alerts', cls: 'backups-alerts', after: note },
      setRow({ title: 'A backup fails or is late', short: 'A phone alert that opens this page.', cls: 'backups-alert-row',
        control: levelControl('backups-alert', 'Backups alert', line.levels, line.level, save) })));
  }).catch(() => {});
  return g;
}

export function backupsPage(body) {
  let alive = true, timer = null, seen = null;
  const page = slot(loading('rows', 5));
  const extra = slot();
  const msg = h('p', { class: 'when backups-msg', role: 'status' });
  const runBtn = actionRow({ title: 'Back up now', short: 'Runs the nightly backup now.', label: 'Back up now', cls: 'backups-run', btnCls: 'backups-run-btn',
    onClick: () => run() });
  runBtn.hidden = true;
  const alerts = alertsGroup();
  const agents = slot();
  body.replaceChildren(blocks({ cls: 'backups-page' }, ...page.nodes,
    group('', { label: 'Back up now', cls: 'backups-foot', after: msg }, runBtn), ...agents.nodes, ...extra.nodes, ...alerts.nodes));
  let agentsSeen = null;
  function loadAgents() {
    getJSON(`${PATH}/agents`).then((d) => {
      const key = JSON.stringify(d);
      if (!alive || key === agentsSeen) return;
      agentsSeen = key;
      holdPlace(body, () => agents.fill(agentsGroup(d)));
    }).catch(() => {});
  }

  function draw(d) {
    if (!alive) return;
    holdPlace(body, () => { page.fill(glance(d)); extra.fill(machines(d), restore()); });
    runBtn.hidden = !d.installed;
    const running = !!d.running;
    runBtn.button.disabled = running || d.wait_s > 0;
    runBtn.querySelector('.st-short').textContent = running ? 'Running: a few minutes.'
      : d.wait_s > 0 ? `Started a moment ago: again in ${Math.max(1, Math.round(d.wait_s / 60))} min.` : 'Runs the nightly backup now.';
    runBtn.dataset.state = running ? 'running' : d.wait_s > 0 ? 'waiting' : 'ready';
    if (!running) loadAgents();           // again once a run has ended: what it took
    const asked = d.asked || null;
    if (asked && asked.result === 'done') msg.textContent = `Done: backed up ${at(d.last_ok)}.`;
    else if (asked && asked.result === 'failed') msg.textContent = 'The backup failed. The server’s log says why.';
    else if (running && seen === 'asked') msg.textContent = 'Backing up…';
    clearTimeout(timer);
    if (running) timer = setTimeout(load, 3000);
    else if (d.wait_s > 0) timer = setTimeout(load, Math.min(d.wait_s, 60) * 1000 + 200);
  }
  function load() {
    return getJSON(PATH).then(draw, () => {
      if (!alive) return;
      page.fill(group('', { label: 'Backups' }, emptyState({ icon: 'lock', heading: 'Only whoever manages Logos can see this', action: { admin: true } })));
      runBtn.hidden = true;
    });
  }
  async function run() {
    msg.textContent = '';
    runBtn.button.disabled = true;
    const r = await api(`${PATH}/run`, { method: 'POST' }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    if (!r || (!r.ok && r.status !== 409)) msg.textContent = out.message || 'The backup could not start just now.';
    else { seen = 'asked'; msg.textContent = 'Backing up…'; }
    load();
  }
  load();
  return () => { alive = false; clearTimeout(timer); };
}
