// Settings › Speaker › Tests (7 Dec): each change to how the house speaker wakes, hears, understands and answers,
// behind a switch, and whether it helps. For whoever manages Logos and the speaker's household admins (rbac
// "voice_tuning"); gateway/speaker_tests.py keeps the switches and counts the results. Numbers only: each row says
// how many requests of the last 7 days were made with it on and off, and the share that worked first time.
import { h, api, getJSON, can, loading, sheet, ask } from './util.js';
import { setRow, group, blocks, slot, toggle, openRow, actionRow, button } from './setting.js';
import { speakerSpeed } from './speaker-speed.js';

const URL = '/api/v2/speaker/tests';
const FIRST_TIME = 'Worked first time: done or answered, and not asked again from the same speaker within 30 seconds. '
  + 'A “didn’t catch that”, a failure or a request not answered counts as not first time.';

// On the Speaker page: the way in, for whoever may change the tests.
export function speakerTestsLink() {
  if (!can('voice_tuning')) return null;
  return group('', { cls: 'speaker-tests-link', label: 'Tests' },
    openRow({ title: 'Tests', short: 'Switch each change on or off, and compare', href: '#/settings/speaker/tests', cls: 'speaker-tests-open' }));
}

const pct = (part, n) => (n ? `${Math.round((100 * part) / n)}%` : '–');
// "On 12 (75%) · Off 3 (33%)": requests with it on and off, and the share that worked first time.
function counts(res) {
  if (!res || (!res.on.n && !res.off.n)) return 'No requests yet';
  // 8 Dec, gap_free_start: how many had their start filled in from the wake, and by how much on average.
  const filled = res.filled && res.filled.n ? ` · start filled in ${res.filled.n} (${res.filled.s} s)` : '';
  // 16 Dec, the TV switches: how many requests it acted on.
  const used = res.used && res.used.n ? ` · acted on ${res.used.n}` : '';
  return `On ${res.on.n} (${pct(res.on.first, res.on.n)}) · Off ${res.off.n} (${pct(res.off.first, res.off.n)})${filled}${used}`;
}
const clock = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
const MODE = `${URL}/test-mode`;
const CLIPS = `${URL}/clips`;
const clockS = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
const minsLeft = (until) => Math.max(1, Math.ceil((until - Date.now() / 1000) / 60));
const quoted = (w) => (w ? `“${w}”` : 'No words');
const secs = (s) => (s == null ? '' : `${Number(s).toFixed(1)} s`);

// 13 Dec, test mode: one stretch of sound it heard. Which name, and which spotter: the first (it would have woken)
// or only the second, more willing one (the words then did not have the name).
function namesLine(r) {
  if (r.wake) return `Would wake: ${r.wake}${r.wake_by === 'second' ? ' (second check)' : ''}`;
  if ((r.second || []).length) return `Second spotter only: ${r.second.join(', ')}`;
  if ((r.spotter || []).length) return `Spotter: ${r.spotter.join(', ')}`;
  return 'No name';
}
function heardRow(r) {
  const loud = r.loud == null ? '' : `${Math.round(r.loud)} dB${r.room == null ? '' : `, room ${Math.round(r.room)}`}`;
  return setRow({ title: quoted(r.heard), short: [r.t ? clockS(r.t) : r.at, secs(r.s), loud, namesLine(r)].filter(Boolean).join(' · '),
    cls: 'st-listen-heard', attrs: { 'data-key': `h${r.t || r.at}` } });
}
// 31 Dec: recorded commands are kept for days, so an older one says its day too; the newest are listed.
const SHOWN = 20;
const clipTitle = (c) => { if (!c.t) return c.id; const d = new Date(c.t * 1000);
  return d.toDateString() === new Date().toDateString() ? clockS(c.t) : `${d.toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' })}, ${clockS(c.t)}`; };
const HOW = { spotter: 'Spotter', 'second check': 'Second check', 'second check turned it down': 'Second check said no' };
const clipHow = (c) => [c.source === 'stt' ? 'Unclear speech' : c.source === 'command' ? 'Command' : [HOW[c.how] || c.how, c.phrase].filter(Boolean).join(': '), secs(c.seconds)].filter(Boolean).join(' · ');
const clipShort = (c) => [quoted(c.heard), clipHow(c)].join(' · ');
// The rows in view keep their place when the list is drawn again (new rows come in at the top while test mode is on).
function keepPlace(el, draw) {
  const rows = [...el.querySelectorAll('[data-key]')];
  const anchor = rows.find((r) => { const t = r.getBoundingClientRect().top; return t >= 0 && t < innerHeight; });
  const key = anchor && anchor.dataset.key, was = anchor ? anchor.getBoundingClientRect().top : 0;
  draw();
  const again = key ? el.querySelector(`[data-key="${CSS.escape(key)}"]`) : null;
  if (!again) return;
  const by = again.getBoundingClientRect().top - was;
  if (Math.abs(by) >= 1) window.scrollBy(0, by);
}

// The Models page (Manage): one card into Speaker › Tests, for whoever may open it, when a speaker is set up.
export async function speakerTestsCard() {
  if (!can('voice_tuning')) return null;
  let m;
  try { m = await getJSON(`${MODE}?rows=0`); } catch (e) { return null; }
  if (!m || !m.speaker) return null;
  const line = m.on ? `Test mode on, ${minsLeft(m.until)} min left` : `${m.switches_on} of ${m.switches} switches on`;
  const node = h('section', { 'aria-label': 'Speaker' }, h('div', { class: 'card m-speaker' },
    h('p', { class: 'label' }, 'Speaker'),
    h('div', { class: 'st-list' }, openRow({ title: 'Speaker tests', short: line, href: '#/settings/speaker/tests', cls: 'm-speaker-open' }))));
  node.dataset.summary = line;
  return node;
}

export function speakerTestsPage(body) {
  let alive = true, data = null;
  const note = h('p', { class: 'when appearance-note', role: 'status' });
  const box = slot(loading('rows', 6));
  // Last: how fast it answered (speaker-speed.js), numbers beside the switches they are judged with.
  body.replaceChildren(blocks({ cls: 'speaker-tests-page' }, ...box.nodes, note, ...speakerSpeed().nodes));

  async function send(path, init, what) {
    note.textContent = '';
    const r = await api(path, init).catch(() => null);
    const got = r ? await r.json().catch(() => ({})) : {};
    if (r && r.ok && got.switches) { data = got; refresh(); note.textContent = what; return true; }
    note.textContent = got.message || 'That did not change just now.';
    refresh();
    return false;
  }
  const flip = (s, on) => send(URL, { method: 'PUT', body: { id: s.id, on } }, `${s.label}: ${on ? 'on' : 'off'}.`);

  function row(s) {
    const res = (data.results.switches || {})[s.id];
    const attrs = { 'data-test': s.id };
    if (s.kind === 'info') {
      return setRow({ title: s.label, short: 'Always on', more: s.tip, cls: 'speaker-test speaker-test-info', attrs });
    }
    if (s.kind === 'ha') {
      const short = !s.known ? 'No speaker is set up in Home Assistant.'
        : s.on === null ? 'Could not be read from Home Assistant.' : (s.on ? 'On' : 'Off');
      return setRow({ title: s.label, short, more: s.tip, cls: 'speaker-test speaker-test-ha', attrs,
        control: s.known && s.on !== null ? toggle({ label: s.label, checked: s.on, onChange: (v) => flip(s, v) }) : null });
    }
    if (s.kind === 'timed') {
      const rows = [setRow({ title: s.label, short: s.on ? `On until ${clock(s.until)} · ${s.kept ?? data.clips} kept` : `${s.kept ?? data.clips} kept`,
        more: s.tip, cls: 'speaker-test speaker-test-timed', attrs: { ...attrs, 'data-on': String(!!s.on) },
        control: toggle({ label: s.label, checked: !!s.on, onChange: (v) => flip(s, v) }) })];
      return rows;
    }
    return setRow({ title: s.label, short: counts(res), more: [s.tip, s.default ? 'On before these tests.' : 'Off before these tests.'],
      cls: 'speaker-test', attrs: { ...attrs, 'data-on': String(!!s.on) },
      control: toggle({ label: s.label, checked: !!s.on, onChange: (v) => flip(s, v) }) });
  }

  // ── Listening tests (13 Dec): wake word test mode, and the kept recordings to listen to ──────────────
  let mode = null, kept = null, listen = null, poll = null, close = null;
  const listenNote = h('p', { class: 'when', role: 'status' });
  async function loadListen() {
    const [m, k] = await Promise.all([getJSON(MODE).catch(() => null), getJSON(CLIPS).catch(() => null)]);
    if (!alive) return;
    mode = m; kept = k;
    drawListen();
  }
  async function switchMode(on) {
    listenNote.textContent = '';
    const r = await api(MODE, { method: 'POST', body: { on } }).catch(() => null);
    const got = r ? await r.json().catch(() => ({})) : {};
    if (r && r.ok && 'on' in got) { mode = got; listenNote.textContent = on ? 'Test mode on.' : 'Test mode off.'; }
    else listenNote.textContent = got.message || 'That did not change just now.';
    drawListen();
  }
  function modeRows() {
    if (!mode) return [setRow({ title: 'Test mode', short: 'Could not be read just now.', cls: 'st-listen-mode' })];
    if (!mode.set_up) return [setRow({ title: 'Test mode', short: 'The speaker’s wake words are not set up.', cls: 'st-listen-mode' })];
    const rows = [setRow({ title: 'Test mode', short: mode.on ? `On · ${minsLeft(mode.until)} min left · names wake nothing` : 'Off',
      more: [`For ${mode.minutes} minutes no name wakes the speaker, and each stretch of sound it hears is listed here: when, how long, how loud, the words heard and which name was spotted.`,
        'Kept in memory only, and forgotten when test mode ends.'],
      cls: 'st-listen-mode', attrs: { 'data-on': String(!!mode.on) },
      control: button(mode.on ? 'Stop' : 'Start', (ev) => { ev.target.disabled = true; switchMode(!mode.on); }, { cls: 'st-listen-switch' }) })];
    if (!mode.on) return rows;
    if (mode.problem) rows.push(setRow({ title: mode.problem, cls: 'st-listen-problem st-warn' }));
    else if (!mode.rows.length) rows.push(setRow({ title: 'Nothing heard yet', cls: 'st-listen-empty' }));
    rows.push(...mode.rows.map(heardRow));
    return rows;
  }
  function clipRows() {
    const clips = (kept && kept.clips) || [];
    const commands = clips.filter((c) => c.source === 'command');
    const hidden = new Set(commands.slice(SHOWN));
    const rows = [];
    if (clips.length) {
      rows.push(actionRow({ title: 'Kept recordings', short: hidden.size ? `${clips.length} · newest ${SHOWN} commands shown` : `${clips.length}`, label: 'Delete all', danger: true, cls: 'speaker-test-clips',
        onClick: async () => {
          if (!await ask({ title: 'Delete every kept recording?', yes: 'Delete', danger: true })) return;
          if (await send(`${URL}/clips/delete`, { method: 'POST' }, 'Deleted.')) { kept = { clips: [], problem: '' }; drawListen(); }
        } }));
    }                                   // none kept: no row (a status nobody can change is not a setting)
    if (kept && kept.problem) rows.push(setRow({ title: kept.problem, cls: 'st-warn st-kept-problem' }));
    rows.push(...clips.filter((c) => !hidden.has(c)).map((c) => openRow({ title: clipTitle(c), short: clipShort(c), cls: 'st-kept', attrs: { 'data-id': c.id, 'data-key': c.id },
      label: `${clipTitle(c)}: ${c.heard || 'no words'}`, onOpen: () => clipSheet(c) })));
    return rows;
  }
  function clipSheet(c) {
    const note = h('p', { class: 'when', role: 'status' });
    const audio = h('audio', { preload: 'none', src: `${CLIPS}/${encodeURIComponent(c.id)}/audio`, class: 'st-kept-audio' });
    const play = actionRow({ title: 'Listen', label: '▶ Play', btnCls: 'st-kept-play', btnAttrs: { 'aria-label': `Play ${c.t ? clockS(c.t) : ''}` },
      onClick: () => {
        const b = play.button;
        if (audio.paused) { audio.play().catch(() => { note.textContent = 'Could not play it.'; b.textContent = '▶ Play'; }); b.textContent = '■ Stop'; }
        else { audio.pause(); audio.currentTime = 0; b.textContent = '▶ Play'; }
      } });
    audio.addEventListener('ended', () => { play.button.textContent = '▶ Play'; });
    const del = actionRow({ title: 'Delete', short: 'Only this recording.', label: 'Delete', danger: true, cls: 'st-kept-delete',
      onClick: async (ev) => {
        ev.target.disabled = true;
        const r = await api(`${CLIPS}/${encodeURIComponent(c.id)}`, { method: 'DELETE' }).catch(() => null);
        const got = r ? await r.json().catch(() => ({})) : {};
        if (r && r.ok && got.clips) {
          kept = got;
          if (data) {
            const cmds = got.clips.filter((x) => x.source === 'command').length;
            data.clips = got.clips.length - cmds;
            for (const s of data.switches) if (s.kind === 'timed') s.kept = s.id === 'record_commands' ? cmds : data.clips;
          }
          if (close) close(); listenNote.textContent = 'Deleted.'; refresh(); drawListen();
        } else { ev.target.disabled = false; note.textContent = got.message || 'That did not work.'; }
      } });
    close = sheet({ title: c.t ? clipTitle(c) : 'Recording', onClose: () => { close = null; audio.pause(); },
      body: h('div', { class: 'st-details st-kept-details' }, h('p', { class: 'st-kept-heard' }, quoted(c.heard)),
        h('p', { class: 'when' }, clipHow(c)), group('', { label: 'What to do with it' }, play, del), audio, note) });
  }
  function listenGroup() {
    listen = group('Listening tests', { cls: 'speaker-tests-listening', label: 'Listening tests' }, ...modeRows(), ...clipRows());
    listen.append(listenNote);
    return listen;
  }
  function drawListen() {
    if (!alive) return;
    if (!listen || !listen.isConnected) { draw(); }
    else keepPlace(listen, () => listen.list.replaceChildren(...modeRows(), ...clipRows()));
    clearInterval(poll); poll = null;
    if (mode && mode.on) {
      poll = setInterval(async () => {
        if (document.visibilityState !== 'visible') return;
        const m = await getJSON(MODE).catch(() => null);
        if (!alive || !m) return;
        mode = m;
        if (!m.on) { drawListen(); return; }        // ran out: the list is forgotten
        // In place: the time left, and the rows heard (the Stop button stays the same button under a finger).
        keepPlace(listen, () => {
          const [modeRow, ...fresh] = modeRows();
          const old = listen.list.querySelector('.st-listen-mode');
          const short = old && old.querySelector('.st-short');
          if (short) short.textContent = modeRow.querySelector('.st-short').textContent;
          const gone = [...listen.list.querySelectorAll('.st-listen-heard, .st-listen-empty, .st-listen-problem')];
          if (old) old.after(...fresh);
          gone.forEach((el) => el.remove());
        });
      }, 5000);
    }
  }

  // What changed, in the rows already there. Drawing the page again on each tap threw a phone to another section (1 Jan),
  // and took the focus from the switch. Only when a row's shape changes (Home Assistant's own, now unread) is it all drawn.
  function refresh() {
    if (!alive || !data) return;
    const pairs = data.switches.map((s) => [document.querySelector(`.speaker-tests-page [data-test="${CSS.escape(s.id)}"]`), row(s)].flat());
    const input = (el) => el.querySelector('input[role="switch"]');
    if (pairs.some(([old, now]) => !old || !input(old) !== !input(now))) { draw(); return; }
    const words = (old, now) => { const a = old.querySelector('.st-short'), b = now.querySelector('.st-short'); if (a && b) a.textContent = b.textContent; };
    for (const [old, now] of pairs) {
      words(old, now);
      if (input(old)) input(old).checked = input(now).checked;
      if (now.dataset.on != null) old.dataset.on = now.dataset.on;
    }
    const sum = document.querySelector('.speaker-tests-page .speaker-tests-summary');
    if (sum) words(sum, summaryRow());
  }

  function summaryRow() {
    const r = data.results || {};
    return setRow({ title: 'Last 7 days', short: r.requests ? `${r.requests} requests, ${pct(r.first || 0, r.requests)} worked first time` : 'No requests yet', more: [FIRST_TIME,
      'Each row below: requests made with it on and with it off, and the share that worked first time.'],
    cls: 'speaker-tests-summary' });
  }

  function draw() {
    if (!alive || !data) return;
    const summary = group('Results', { cls: 'speaker-tests-results', label: 'Results' }, summaryRow());
    const groups = (data.groups || []).map((g) => group(g.name, { cls: `speaker-tests-${g.id}`, label: g.name },
      ...data.switches.filter((s) => s.group === g.id).flatMap(row)));
    box.fill(listenGroup(), summary, ...groups);      // test mode first: it is the one thing here that is started
  }

  getJSON(URL).then((d) => { if (!alive) return; if (d && d.switches) { data = d; draw(); loadListen(); } else throw new Error('no'); })
    .catch(() => { if (alive) box.fill(group('', setRow({ title: 'Tests', short: 'Only your household’s admin can see these.' }))); });
  return () => { alive = false; clearInterval(poll); if (close) close(); };
}
