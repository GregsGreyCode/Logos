// Settings › Speaker › Tests (7 Dec): each change to how the house speaker wakes, hears, understands and answers,
// behind a switch, and whether it helps. For whoever manages Logos and the speaker's household admins (rbac
// "voice_tuning"); gateway/speaker_tests.py keeps the switches and counts the results. Numbers only: each row says
// how many requests of the last 7 days were made with it on and off, and the share that worked first time.
import { h, api, getJSON, can, loading } from './util.js';
import { setRow, group, blocks, slot, toggle, openRow, actionRow } from './setting.js';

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
  return `On ${res.on.n} (${pct(res.on.first, res.on.n)}) · Off ${res.off.n} (${pct(res.off.first, res.off.n)})${filled}`;
}
const clock = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

export function speakerTestsPage(body) {
  let alive = true, data = null;
  const note = h('p', { class: 'when appearance-note', role: 'status' });
  const box = slot(loading('rows', 6));
  body.replaceChildren(blocks({ cls: 'speaker-tests-page' }, ...box.nodes, note));

  async function send(path, init, what) {
    note.textContent = '';
    const r = await api(path, init).catch(() => null);
    const got = r ? await r.json().catch(() => ({})) : {};
    if (r && r.ok && got.switches) { data = got; draw(); note.textContent = what; return true; }
    note.textContent = got.message || 'That did not change just now.';
    draw();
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
      const rows = [setRow({ title: s.label, short: s.on ? `On until ${clock(s.until)} · ${data.clips} kept` : `${data.clips} kept`,
        more: s.tip, cls: 'speaker-test speaker-test-timed', attrs: { ...attrs, 'data-on': String(!!s.on) },
        control: toggle({ label: s.label, checked: !!s.on, onChange: (v) => flip(s, v) }) })];
      if (data.clips) {
        rows.push(actionRow({ title: 'Kept recordings', short: `${data.clips}`, label: 'Delete', danger: true,
          cls: 'speaker-test-clips', onClick: () => send(`${URL}/clips/delete`, { method: 'POST' }, 'Deleted.') }));
      }
      return rows;
    }
    return setRow({ title: s.label, short: counts(res), more: [s.tip, s.default ? 'On before these tests.' : 'Off before these tests.'],
      cls: 'speaker-test', attrs: { ...attrs, 'data-on': String(!!s.on) },
      control: toggle({ label: s.label, checked: !!s.on, onChange: (v) => flip(s, v) }) });
  }

  function draw() {
    if (!alive || !data) return;
    const r = data.results || {};
    const summary = group('Results', { cls: 'speaker-tests-results', label: 'Results' },
      setRow({ title: 'Last 7 days', short: r.requests ? `${r.requests} requests, ${pct(r.first || 0, r.requests)} worked first time` : 'No requests yet', more: [FIRST_TIME,
        'Each row below: requests made with it on and with it off, and the share that worked first time.'],
      cls: 'speaker-tests-summary' }));
    const groups = (data.groups || []).map((g) => group(g.name, { cls: `speaker-tests-${g.id}`, label: g.name },
      ...data.switches.filter((s) => s.group === g.id).flatMap(row)));
    box.fill(summary, ...groups);
  }

  getJSON(URL).then((d) => { if (!alive) return; if (d && d.switches) { data = d; draw(); } else throw new Error('no'); })
    .catch(() => { if (alive) box.fill(group('', setRow({ title: 'Tests', short: 'Only your household’s admin can see these.' }))); });
  return () => { alive = false; };
}
