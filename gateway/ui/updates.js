// Updates screen (any admin: whoever manages Logos, or a household's admin; 4 Dec): what is new on the branch this machine follows (main or v2), and "Update now".
// The update runs as its own job on the server (scripts/logos-deploy), so it carries on
// while it restarts this dashboard; this screen keeps asking how it is going.
// Laid out like the rest of Settings: one status line with one button, then small lists: the changes waiting, what
// will restart, the steps, and the recent updates (the newest first, with its log). An update is said by how many
// changes it brought, never by a commit id: those are on hover and in the log.
// Going back a version and the log are for whoever manages Logos only: the server leaves them out for a household
// admin (no `back`, no `output`, `can_go_back: false`), so those rows are not drawn.
import { h, api, getJSON, icon, ICONS, dialog, can } from './util.js';
import { pager, pageOf, clampPage, dayPages } from './pager.js';
import { blocks } from './setting.js';

// A time from the server, whatever its shape: epoch seconds, epoch milliseconds or ISO text (the test
// fixture had seconds, read as milliseconds: "21 Jan 1970").
export function toDate(v) {
  if (v === null || v === undefined || v === '') return null;
  if (typeof v === 'number' || /^\d+(\.\d+)?$/.test(String(v))) {
    const n = Number(v);
    return new Date(n < 1e11 ? n * 1000 : n);
  }
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? null : d;
}

// "30 Nov 21:35" (with the year when it is not this one)
export function absolute(v) {
  const d = toDate(v);
  if (!d) return '';
  const opts = { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' };
  if (d.getFullYear() !== new Date().getFullYear()) opts.year = 'numeric';
  return d.toLocaleString([], opts);
}

// "5 minutes ago", "yesterday", "3 days ago"; older than a week: the date.
export function relative(v) {
  const d = toDate(v);
  if (!d) return '';
  const s = (Date.now() - d.getTime()) / 1000;
  if (s < 0 || s > 7 * 86400) return absolute(v);
  const rtf = new Intl.RelativeTimeFormat([], { numeric: 'auto' });
  if (s < 60) return 'just now';
  if (s < 3600) return rtf.format(-Math.floor(s / 60), 'minute');
  if (s < 86400) return rtf.format(-Math.floor(s / 3600), 'hour');
  return rtf.format(-Math.floor(s / 86400), 'day');
}

const short = (sha) => String(sha || '').slice(0, 7);
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const SHOWN = 10;                        // changes waiting, to a page: whole days (dayPages), a bigger day on its own
const dayOfChange = (c) => (c.at ? new Date(c.at * 1000).toDateString() : null);

// "3 changes", "nothing new", "went back 2 changes"; the commit ids when the server could not count.
function brought(x) {
  const n = x.changes;
  if (typeof n !== 'number') return x.before && x.after ? `${short(x.before)} → ${short(x.after)}` : '';
  return n === 0 ? 'nothing new' : n < 0 ? `went back ${plural(-n, 'change')}` : plural(n, 'change');
}

const RESULT = {
  done: ['Finished', 'ok'],
  problems: ['Had problems', 'bad'],
  failed: ['Failed', 'bad'],
};

// One row of a list, as every Settings row (setting.js, 3 Dec): a mark and the words, a quiet value on the right,
// and (Recent updates) a small button after it. Nothing here is a setting: no switch, no choice.
function line({ glyph = null, mark = null, name, value = '', title = null, cls = '', control = null }) {
  const m = mark || (glyph ? icon(ICONS[glyph]) : null);
  return h('div', { class: `st-row upd-row${cls ? ` ${cls}` : ''}` },
    h('div', { class: 'st-main' },
      h('div', { class: 'st-text' }, h('div', { class: 'st-head' }, m ? h('span', { class: 'upd-mark' }, m) : null,
        h('span', { class: 'st-title set-name' }, name))),
      value || control ? h('div', { class: 'st-control upd-value' }, value ? h('span', { class: 'st-value set-value', title }, value) : null, control) : null));
}
// A group's heading, an optional short line under it, and its rows between hairlines (setting.js's .st-group look).
const group = (title, rows, extra = [], note = '') => [h('h2', { class: 'st-h' }, title),
  note ? h('p', { class: 'when st-hnote' }, note) : '', h('div', { class: 'st-list' }, ...rows), ...extra].filter(Boolean);
const dot = (kind) => h('span', { class: `upd-dot ${kind}`, 'aria-hidden': 'true' });

// "Rebuild the agent image (several minutes)" -> ["Rebuild the agent image", "several minutes"]
function splitStep(s) {
  const m = /^(.*?)\s*\(([^)]*)\)\s*$/.exec(String(s || ''));
  return m ? [m[1], m[2]] : [String(s || ''), ''];
}

export async function updatesView(root, _args, state, embedded = false) {
  if (!can('updates')) {
    root.replaceChildren(h('div', { class: 'empty' }, h('h1', {}, 'Updates'),
      h('p', {}, 'Only an admin can update Logos: whoever manages it, or a household admin.')));
    return null;
  }
  let alive = true;
  let timer = null;
  let wasRunning = false;
  let busy = false;              // a button was pressed and its answer is not back yet
  let last = null;               // the last answer, to draw again after a button
  let names = {};                // agent name -> display name
  getJSON('/api/v2/agents').then((d) => {
    for (const a of [...(d.agents || []), ...(d.others || [])]) names[a.name] = a.display_name || a.name;
    if (last && alive) render(last);
  }).catch(() => {});

  const top = h('section', { class: 'st-group upd-top', 'aria-label': 'Update status' });
  const note = h('p', { class: 'when upd-note', role: 'status' });
  const newBox = h('section', { class: 'st-group upd-new', 'aria-label': "What's new" });
  const restartBox = h('section', { class: 'st-group upd-restart', 'aria-label': 'What will restart' });
  const stepsBox = h('section', { class: 'st-group upd-steps', 'aria-label': 'Steps' });
  const lastBox = h('section', { class: 'st-group upd-last', 'aria-label': 'Last update' });
  const histBox = h('section', { class: 'st-group upd-history', 'aria-label': 'Recent updates' });

  // The log: one box kept across refreshes, so it stays open and keeps its scroll while an update runs.
  let logOpen = false;
  const pre = h('pre', { class: 'upd-log-text', tabindex: '0', 'aria-label': 'Update log' });
  const copied = h('span', { class: 'when', role: 'status' });
  const copyBtn = h('button', { type: 'button', class: 'btn quiet small upd-copy', onclick: async () => {
    try { await navigator.clipboard.writeText(pre.textContent); copied.textContent = 'Copied.'; } catch (e) { copied.textContent = 'Could not copy: select the text instead.'; }
    setTimeout(() => { copied.textContent = ''; }, 2500);
  } }, 'Copy');
  const logBox = h('div', { class: 'upd-log st-content', id: 'upd-log', hidden: true }, pre, h('div', { class: 'upd-log-bar' }, copied, copyBtn));
  // The log: a row with a small Show / Hide button; the log itself opens under the rows.
  const logBtn = h('button', { type: 'button', class: 'btn quiet small st-btn upd-log-toggle', 'aria-expanded': 'false', 'aria-controls': 'upd-log',
    onclick: () => { logOpen = !logOpen; showLog(); } }, 'Show');
  const toggle = line({ glyph: 'doc', name: 'Log', control: logBtn, cls: 'upd-log-row' });
  function showLog() {
    logBtn.setAttribute('aria-expanded', String(logOpen));
    logBtn.textContent = logOpen ? 'Hide' : 'Show';
    logBtn.setAttribute('aria-label', logOpen ? 'Hide the log' : 'Show the log');
    logBox.hidden = !logOpen;
  }
  function setLog(text) {
    if (pre.textContent === text) return;
    const atEnd = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 24;
    pre.textContent = text;
    if (atEnd) pre.scrollTop = pre.scrollHeight;     // follow a running update, unless scrolled back to read
  }

  function button(label, primary, onclick) {
    return h('button', { type: 'button', class: `btn small st-btn${primary ? '' : ' quiet'}`, disabled: busy || null, onclick }, label);
  }
  const checkAgain = () => button('Check again', false, async () => {
    busy = true; note.textContent = 'Checking…'; if (last) render(last);
    await refresh(true, true); note.textContent = '';
  });
  const updateNow = () => button('Update now', true, async () => {
    busy = true; note.textContent = 'Starting…'; if (last) render(last);
    const r = await api('/api/v2/updates', { method: 'POST' }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    note.textContent = r && r.ok ? '' : (out.error || 'Could not start the update.');
    busy = false;
    // Update now is "hitting update": once the new version runs, this page starts over on What's new (app.js).
    if (r && r.ok) window.dispatchEvent(new CustomEvent('logos:update-started'));
    refresh(false);
  });

  // Going back (30 Nov): "Go back" on an earlier version; never past a bigger change (a migration, a new
  // data format: gateway/rollback_guard.py). Then, in its place, "Can't go back" with the reason on hover, and
  // on a tap under the row. Returns [control, reason line] (either may be '').
  function backControl(opt, sha, label) {
    if (!opt) return ['', ''];
    if (opt.ok) {
      return [h('button', { type: 'button', class: 'btn quiet small st-btn upd-back', disabled: busy || null,
        title: `Go back to version ${short(sha)}`, 'aria-label': `${label} (${short(sha)})`,
        onclick: () => confirmBack(sha) }, label), ''];
    }
    const why = opt.reason || "Can't go back past a bigger change.";
    const more = (opt.reasons || []).slice(1);
    const whyLine = h('p', { class: 'when upd-why', hidden: true }, why, ...more.map((m) => h('span', { class: 'upd-why-more' }, m)));
    const btn = h('button', { type: 'button', class: 'btn quiet small st-btn upd-noback', title: [why, ...more].join('\n'),
      'aria-expanded': 'false', onclick: () => {
        whyLine.hidden = !whyLine.hidden; btn.setAttribute('aria-expanded', String(!whyLine.hidden));
      } }, h('span', { class: 'upd-lock', 'aria-hidden': 'true' }, icon(ICONS.lock)), h('span', { class: 'upd-noback-text' }, "Can't go back"));
    return [btn, whyLine];
  }

  // The confirm sheet: what going back undoes and exactly what restarts, from logos-deploy's own plan.
  function confirmBack(sha) {
    const body = h('div', { class: 'upd-sheet' }, h('p', { class: 'when' }, 'Checking what would change…'));
    const msg = h('p', { class: 'when upd-sheet-msg', role: 'status' });
    const go = h('button', { type: 'submit', class: 'btn', disabled: true }, 'Go back');
    let plan = null;
    const d = dialog({ label: `Go back to ${short(sha)}`, form: true, cls: 'upd-back-panel', onsubmit: async (e) => {
      e.preventDefault();
      if (!plan) return;
      go.disabled = true; msg.textContent = 'Starting…';
      const r = await api('/api/v2/updates', { method: 'POST', body: { to: plan.after } }).catch(() => null);
      const out = r ? await r.json().catch(() => ({})) : {};
      if (!r || !r.ok) { msg.textContent = out.error || 'Could not go back.'; go.disabled = false; return; }
      d.close();
      refresh(false);
    } },
    h('h2', {}, `Go back to version ${short(sha)}?`), body, msg,
    h('div', { class: 'row' }, go, h('button', { type: 'button', class: 'btn quiet', onclick: () => d.close() }, 'Cancel')));
    getJSON(`/api/v2/updates/back?to=${encodeURIComponent(sha)}`).then((p) => {
      if (p.refused) { body.replaceChildren(h('p', { class: 'notice upd-refused' }, p.refused)); go.hidden = true; return; }
      plan = p;
      const commits = p.commits || [];
      const undo = commits.slice(0, 5).map((c) => h('li', {}, c.title || c.subject || ''));
      if (commits.length > 5) undo.push(h('li', { class: 'when' }, `and ${commits.length - 5} more`));
      const pp = p.plan || {};
      const restarts = [];
      if (pp.dashboard) restarts.push(['The dashboard', 'a few seconds']);
      if (pp.image) restarts.push(['The agent image is rebuilt', 'several minutes']);
      if (pp.package) restarts.push(['Logos itself is reinstalled', 'a minute or so']);
      for (const a of pp.agents || []) restarts.push([names[a] || a, 'about a minute without replies']);
      body.replaceChildren(
        h('p', {}, `This takes off ${plural(commits.length, 'change')}, newest first:`),
        h('ul', { class: 'upd-undo' }, ...undo),
        h('p', { class: 'upd-sheet-head' }, restarts.length ? 'What restarts:' : 'Nothing restarts; only background services that changed are updated.'),
        restarts.length ? h('ul', { class: 'upd-sheet-restarts' }, ...restarts.map(([n, v]) => h('li', {}, h('span', {}, n), h('span', { class: 'when' }, v)))) : '',
        h('p', { class: 'when' }, 'Brains, memory and chat sign-ins are kept. The next "Update now" brings these changes back.'));
      go.disabled = false;
    }).catch(() => { body.replaceChildren(h('p', { class: 'notice' }, 'Could not check that version. Try again in a moment.')); go.hidden = true; });
  }

  function version(d) {
    const v = state.me.version || {};
    const commit = v.commit || short((d.plan || {}).before || (d.status || {}).after);
    if (!commit) return '';
    const day = v.date ? absolute(v.date) : '';
    if (v.release) return `Logos ${v.release}${day ? ` · ${day}` : ''}`;
    return day ? `Logos of ${day}` : `Logos ${short(commit)}`;
  }

  function renderTop(d) {
    const p = d.plan;
    const s = d.status || {};
    const commits = (p && p.commits) || [];
    let kind = 'ok'; let title = ''; let sub = ''; let btn = null;
    if (d.running) {
      const steps = s.steps || [];
      const at = typeof s.step === 'number' ? Math.min(s.step, steps.length) : null;
      kind = 'busy';
      title = at === null || !steps.length ? 'Updating…' : `Updating… step ${at + 1} of ${steps.length + 1}`;
      sub = 'You can leave this screen. The dashboard may go quiet for a few seconds.';
    } else if (!p) {
      kind = 'busy'; title = 'Checking for updates…'; sub = version(d);
    } else if (p.refused) {
      kind = 'bad'; title = 'Cannot update this machine'; sub = version(d); btn = checkAgain();
    } else if (commits.length) {
      kind = 'wait'; title = `${plural(commits.length, 'change')} waiting`; sub = `Now running ${version(d)}`; btn = updateNow();
    } else if (s.state === 'problems' || s.state === 'failed') {
      kind = 'bad'; title = s.state === 'failed' ? 'Last update failed' : 'Last update had problems';
      sub = `${version(d)} · ${d.can_go_back === false ? 'whoever manages Logos can read what went wrong' : 'the log below says what went wrong'}`; btn = checkAgain();
    } else {
      title = 'Up to date'; sub = version(d); btn = checkAgain();
    }
    // After an update with problems: back to what ran before it (when that is allowed), under the status line.
    let backRow = '';
    if (!d.running && (s.state === 'problems' || s.state === 'failed') && s.before && (d.back || {})[s.before]) {
      const [ctrl, why] = backControl(d.back[s.before], s.before, 'Go back to the previous version');
      backRow = h('div', { class: 'st-row upd-prev' },
        h('div', { class: 'st-main' }, h('div', { class: 'st-text' }, h('div', { class: 'st-head' }, h('strong', { class: 'st-title' }, 'Previous version')),
          h('span', { class: 'when st-short' }, 'What ran before the last update')), h('div', { class: 'st-control' }, ctrl)), why);
    }
    // The status is a row as every Settings row: its mark and title, one short line, the button on the right.
    top.className = `st-group upd-top ${kind}`;
    top.replaceChildren(
      h('div', { class: 'st-list' },
        h('div', { class: 'st-row upd-status' },
          h('div', { class: 'st-main' },
            h('div', { class: 'st-text upd-status-text' },
              h('div', { class: 'st-head' }, kind === 'busy' ? h('span', { class: 'upd-spin', 'aria-hidden': 'true' }) : dot(kind), h('strong', { class: 'st-title' }, title)),
              sub ? h('span', { class: 'when st-short' }, sub) : ''),
            btn ? h('div', { class: 'st-control' }, btn) : '')),
        backRow),
      // Why this machine cannot update is a warning: it stays in view.
      p && p.refused && !d.running ? h('p', { class: 'notice upd-refused st-content' }, p.refused) : '',
      note,
      // What changed for everyone is its own page (Settings › What's new): linked while nothing waits (it lists what
      // is installed, not what Update now would bring).
      d.running || commits.length ? '' : h('p', { class: 'when upd-whatsnew st-content' }, h('a', { href: '#/settings/whatsnew' }, "See what's new")));
  }

  let newPage = 0, lastNew = null;
  function renderNew(d) {
    lastNew = d;
    const commits = (!d.running && d.plan && d.plan.commits) || [];
    newBox.hidden = !commits.length;
    restartBox.hidden = !commits.length;
    if (!commits.length) { newBox.replaceChildren(); restartBox.replaceChildren(); return; }
    // Ten to a page (pager.js, 11 Dec: it was the first ten and "and 2 more", the rest never shown).
    const breaks = dayPages(commits, dayOfChange, SHOWN);
    newPage = clampPage(newPage, commits.length, breaks);
    const rows = pageOf(commits, newPage, breaks).map((c) => line({ mark: dot('new'), name: c.title || c.subject || '', cls: 'upd-change' }));
    newBox.replaceChildren(...group('Waiting', rows, [pager({ total: commits.length, size: breaks, page: newPage, label: 'Changes waiting', top: () => newBox,
      onPage: (to) => { newPage = to; if (lastNew) renderNew(lastNew); } })]));

    const p = d.plan.plan || {};
    const r = [];
    if (p.dashboard) r.push(line({ glyph: 'globe', name: 'The dashboard', value: 'a few seconds' }));
    if (p.image) r.push(line({ glyph: 'chip', name: 'The agent image is rebuilt', value: 'several minutes' }));
    if (p.package) r.push(line({ glyph: 'file', name: 'Logos itself is reinstalled', value: 'a minute or so' }));
    for (const a of p.agents || []) r.push(line({ glyph: 'agents', name: names[a] || a, value: 'about a minute without replies' }));
    r.push(line({ glyph: 'gear', name: 'Background services', value: 'only those that changed' }));
    // An update is for the whole of Logos: it restarts these for everyone, in every household (said to whoever presses it).
    const all = (p.agents || []).length ? `Each agent listed stops answering for about a minute, for everyone who uses it, in every household. ` : '';
    restartBox.replaceChildren(...group('What will restart', r, [], `${all}Brains, memory and chat sign-ins are kept.`));
  }

  function renderSteps(d) {
    const s = d.status || {};
    const steps = d.running ? (s.steps || []) : [];
    stepsBox.hidden = !steps.length;
    if (!steps.length) { stepsBox.replaceChildren(); return; }
    const at = typeof s.step === 'number' ? s.step : -1;
    const all = [...steps, 'Check that everything answers'];
    stepsBox.replaceChildren(...group('Steps', all.map((text, i) => {
      const st = i < at ? 'done' : i === at ? 'now' : 'todo';
      const [name, value] = splitStep(text);
      const mark = st === 'done' ? h('span', { class: 'upd-tick' }, icon(ICONS.check)) : st === 'now' ? h('span', { class: 'upd-spin', 'aria-hidden': 'true' }) : h('span', { class: 'upd-ring', 'aria-hidden': 'true' });
      const row = line({ mark, name, value, cls: `upd-step ${st}` });
      if (st === 'now') row.setAttribute('aria-current', 'step');
      return row;
    })));
  }

  // While an update runs: its log, under "This update". Afterwards the update is the first of Recent updates.
  function renderLast(d) {
    const hasLog = d.output && d.output.length;
    const s = d.status;
    setLog([s && s.before && s.after && s.before !== s.after ? `Version ${short(s.before)} → ${short(s.after)}` : '', ...(d.output || [])].filter(Boolean).join('\n'));
    lastBox.hidden = !(d.running && hasLog);
    if (lastBox.hidden) { lastBox.replaceChildren(); return; }
    lastBox.replaceChildren(...group('This update', [toggle], [logBox]));
  }

  function renderHistory(d) {
    const s = d.running ? null : d.status;
    let rows = (d.history || []).filter((x) => x && (x.finished || x.started));
    // An install whose history has not the last update yet: it is still the first row.
    if (s && (s.finished || s.started) && !(rows[0] && rows[0].after === s.after && rows[0].before === s.before)) rows = [s, ...rows];
    const hasLog = !d.running && d.output && d.output.length;
    histBox.hidden = d.running || !rows.length;
    if (histBox.hidden) { histBox.replaceChildren(); return; }
    const back = d.back || {};
    const list = rows.flatMap((x, i) => {
      const [label, kind] = RESULT[x.state] || ['', 'unknown'];
      const at = x.finished || x.started;
      const [ctrl, why] = i === 0 ? ['', ''] : backControl(back[x.after], x.after, 'Go back');
      // An update that went wrong says so beside its date; the right says what it brought.
      const row = line({ mark: dot(kind), name: [relative(at), kind === 'bad' ? ` · ${label.toLowerCase()}` : '', x.by ? h('span', { class: 'when upd-by' }, ` · ${x.by}`) : ''], value: brought(x),
        title: [absolute(at), x.state ? (RESULT[x.state] || [x.state])[0] : 'Result not recorded', x.by ? `started by ${x.by}` : '',
          x.before && x.after ? `${short(x.before)} → ${short(x.after)}` : ''].filter(Boolean).join(' · '),
        cls: `upd-past ${kind}${i === 0 ? ' upd-result' : ''}${ctrl ? ' upd-backable' : ''}`, control: ctrl || null });
      if (typeof x.changes !== 'number') { const v = row.querySelector('.set-value'); if (v) v.classList.add('upd-ids'); }
      if (why) row.append(why);          // the reason, under the row, on a tap
      return [row];
    });
    if (hasLog) list.splice(1, 0, toggle);            // the newest update's log, under its row
    const err = s && s.error ? h('p', { class: 'notice upd-error st-content' }, s.error) : '';
    histBox.replaceChildren(...group('Recent updates', list, [err, hasLog ? logBox : ''].filter(Boolean)));
  }

  function render(d) {
    last = d;
    renderTop(d); renderNew(d); renderSteps(d); renderLast(d); renderHistory(d);
  }

  async function refresh(check = true, fresh = false) {
    clearTimeout(timer);
    let d;
    try {
      d = await getJSON(`/api/v2/updates${check ? '?check=1' : ''}${check && fresh ? '&fresh=1' : ''}`);
    } catch (e) {
      // The dashboard restarting mid-update: try again shortly.
      if (alive) timer = setTimeout(() => refresh(false), 2000);
      return;
    }
    if (!alive) return;
    busy = false;
    // A progress poll does not check; keep what the last check said so the page does not jump.
    if (!check && !d.plan && last && last.plan && !d.running) d.plan = last.plan;
    if (!check && !d.back && last && last.back && !d.running) d.back = last.back;
    render(d);
    if (d.running) { wasRunning = true; timer = setTimeout(() => refresh(false), 2000); }
    else if (wasRunning) {                       // finished: show what is left; a new version: app.js starts over on What's new
      wasRunning = false; refresh(true, true);
      window.dispatchEvent(new CustomEvent('logos:update-finished'));
    }
  }

  const parts = [top, newBox, restartBox, stepsBox, lastBox, histBox];
  for (const b of parts.slice(1)) b.hidden = true;
  showLog();
  renderTop({ status: null, plan: null, running: false });
  const box = blocks({ cls: 'upd' }, ...parts);       // setting.js: the page's blocks, in columns on a wide screen
  // Inside Settings (ST1) it is a section, not a screen of its own.
  if (embedded) root.replaceChildren(box);
  else root.replaceChildren(h('div', { class: 'page' }, h('header', {}, h('h1', {}, 'Updates')), box));
  await refresh(true);
  return () => { alive = false; clearTimeout(timer); };
}
