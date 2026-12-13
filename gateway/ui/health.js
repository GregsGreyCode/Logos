// Settings › Health (4 Dec; gateway/health.py): logos doctor's checks in plain words, for whoever manages Logos. One row
// a check (Backups, Model server, Disk, Agents…), each ok, warn or fail, when they were last checked, and Check now
// (at most once a minute). Nothing of the doctor's own text is shown: the words are made on the server from its
// statuses and numbers. A phone alert when a check turns red is the Notifications kind "Logos health", Quiet until
// switched on here.
import { h, api, getJSON, when, loading, emptyState } from './util.js';
import { getPref, setPref } from './prefs.js';
import { intro, group, setRow, openRow, actionRow, blocks, slot, toggle } from './setting.js';

const PATH = '/api/v2/health';
const MARK = { ok: '✓', warn: '!', fail: '✗', skip: '–' };
const WORD = { ok: 'OK', warn: 'Needs a look', fail: 'Failing', skip: 'Not used here' };

// The row of the Settings list: "All fine", "1 failing"… ({value, problem}, as settings.js statusOf).
export function healthSummary() {
  return getJSON(PATH).then((d) => {
    const c = d.counts || {};
    if (!d.ran_at) return { value: 'Not checked yet', problem: null };
    if (c.fail) return { value: `${c.fail} failing`, problem: `Health: ${c.fail} check${c.fail === 1 ? '' : 's'} failing` };
    if (c.warn) return { value: `${c.warn} to look at`, problem: null };
    return { value: 'All fine', problem: null };
  });
}

function mark(status) {
  return h('span', { class: `health-mark health-${status}`, role: 'img', 'aria-label': WORD[status] || status, title: WORD[status] || status }, MARK[status] || '?');
}

// Backups opens its own page (Settings › Backups, 13 Dec): its mark sits before the ›.
export function healthRows(d) {
  return (d.rows || []).map((r) => {
    const cls = `health-row health-row-${r.status}`, attrs = { 'data-id': r.id, 'data-status': r.status };
    if (r.id === 'backups') {
      const row = openRow({ title: r.title, short: r.text, href: '#/settings/backups', cls, attrs });
      row.querySelector('.st-caret').before(mark(r.status));
      return row;
    }
    return setRow({ title: r.title, short: r.text, keep: r.hint ? [r.hint] : [], cls, attrs, control: mark(r.status) });
  });
}

export function healthPage(body) {
  let alive = true, timer = null;
  const msg = h('p', { class: 'when health-msg', role: 'status' });
  const list = slot(loading('rows', 4));
  const checkBtn = actionRow({ title: 'Check now', short: 'Runs every check again.', label: 'Check now', cls: 'health-run', btnCls: 'health-run-btn',
    onClick: () => run() });
  const levels = () => ({ ...(getPref('notify_levels', {}) || {}) });
  const alerts = toggle({ id: 'health-alerts', label: 'Tell me when something fails', checked: levels().health === 'alert',
    onChange: async (on, e) => {
      e.target.disabled = true;
      const ok = await setPref('notify_levels', { ...levels(), health: on ? 'alert' : 'quiet' });
      e.target.disabled = false;
      aNote.textContent = ok ? (on ? 'Saved: a phone alert when a check turns red.' : 'Saved: no alert.') : 'That could not be saved just now.';
      if (!ok) e.target.checked = !on;
    } });
  const aNote = h('p', { class: 'when appearance-note', role: 'status' });
  body.replaceChildren(blocks({ cls: 'health-page' },
    intro({ title: 'Health', short: 'Logos checks itself: backups, the AI computer, the disk, the agents.',
      keep: ['Plain words only: no addresses, keys or messages.'],
      more: ['The checks only read: nothing is changed, and the agents are not disturbed.',
        'For the details of a check, run logos doctor on the server.'] }),
    ...list.nodes,
    group('', { label: 'Check now', cls: 'health-foot', after: msg }, checkBtn),
    group('Alerts', { label: 'Alerts', after: aNote },
      setRow({ title: 'Tell me when something fails', short: 'A phone alert when a check turns red.',
        labelFor: 'health-alerts', cls: 'health-alerts-row', control: alerts }))));

  function draw(d) {
    if (!alive) return;
    const rows = healthRows(d);
    const ran = d.ran_at ? `Last checked ${when(d.ran_at).replace(/^(\d)/, 'at $1')}${d.by === 'app' ? '' : ' (scheduled)'}` : 'Not checked yet';
    list.fill(group('Checks', { label: 'Checks', cls: 'health-checks', note: d.running ? 'Checking now…' : ran },
      ...(rows.length ? rows : [setRow({ title: 'Not checked yet', short: 'Press Check now, or wait for the next scheduled check.', cls: 'health-none' })])));
    checkBtn.button.disabled = !!d.running || d.wait_s > 0;
    checkBtn.querySelector('.st-short').textContent = d.running ? 'Running: about a minute at most.'
      : d.wait_s > 0 ? `Checked a moment ago: again in ${d.wait_s} s.` : `Runs every check again. Also every ${d.every_h || 6} hours by itself.`;
    clearTimeout(timer);
    if (d.running) timer = setTimeout(load, 2500);
    else if (d.wait_s > 0) timer = setTimeout(load, Math.min(d.wait_s, 60) * 1000 + 200);
  }
  function load() {
    return getJSON(PATH).then(draw, () => {
      if (!alive) return;
      list.fill(group('', { label: 'Checks' }, emptyState({ icon: 'lock', heading: 'Only whoever manages Logos can see this', action: { admin: true } })));
      checkBtn.hidden = true;
    });
  }
  async function run() {
    msg.textContent = '';
    checkBtn.button.disabled = true;
    const r = await api(`${PATH}/run`, { method: 'POST' }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    if (!r || (!r.ok && r.status !== 409)) msg.textContent = out.message || 'The checks could not start just now.';
    load();
  }
  load();
  return () => { alive = false; clearTimeout(timer); };
}
