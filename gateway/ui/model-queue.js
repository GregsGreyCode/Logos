// The model's queue (8 Dec; GET /api/v2/models/queue, gateway/model_server.py queue_now): one reply at a time since
// 4 Dec, so this says what has the model now, who waits for it and what held it lately. On the Models page and in
// the Model queue widget. Whoever manages the models sees each agent's name; other people see the kind of work only.
import { h, getJSON, api, ask } from './util.js';
import { tip } from './setting.js';
import { peek, keep } from './cache.js';
import { pager, clampPage } from './pager.js';

// sub (9 Dec): a sub-agent's request, a child run an agent's turn started (docs/subagents.md). It waits with scheduled jobs.
export const KIND = { speaker: 'the house speaker', person: 'a message', scheduled: 'a scheduled job', sub: 'a sub-agent', test: 'the model test' };
const PHASE = { reading: 'reading the conversation', thinking: 'thinking', answering: 'answering' };
export const secs = (s) => (s < 90 ? `${Math.round(s)} s` : `${Math.round(s / 60)} min`);
const subOf = (r) => (r.agent ? `${r.agent} › sub-agent` : 'Sub-agent');
const whose = (r) => (r.who === 'sub' ? subOf(r) : r.agent ? `${r.agent} · ${KIND[r.who] || r.who}` : (KIND[r.who] || r.who).replace(/^./, (c) => c.toUpperCase()));
const size = (r) => (r.est_tokens >= 1000 ? ` · about ${Math.round(r.est_tokens / 1000)}k tokens to read` : '');
const clock = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
const SLOW_S = 30;                      // a reply this long is what others waited behind

// Stop (whoever manages the models; 8 Dec: a long turn asked at the house speaker could not be stopped): asked first,
// then the model stops writing and the agent's turn ends with "Stopped.". took(d): the queue as it is afterwards.
function stopButton(r, took) {
  const what = r.who === 'sub' ? subOf(r) : `${r.agent ? `${r.agent}: ` : ''}${KIND[r.who] || r.who}`;
  const b = h('button', { type: 'button', class: 'btn quiet small mdq-stop', 'aria-label': `Stop ${what}`, onclick: async () => {
    if (!await ask({ title: 'Stop this request?', text: `${what.replace(/^./, (c) => c.toUpperCase())}. The model stops and the agent answers only “Stopped.” Nothing is undone that it already did.`, yes: 'Stop', danger: true })) return;
    b.disabled = true;
    const res = await api('/api/v2/models/queue/stop', { method: 'POST', body: { id: r.id } }).catch(() => null);
    const out = res && res.ok ? await res.json().catch(() => null) : null;
    if (out && took) took(out); else b.disabled = false;
  } }, 'Stop');
  return b;
}

// The rows for one answer of /api/v2/models/queue. compact (a small widget): now and the line, not what ran lately.
// took: given, each running or waiting request gets a Stop button when this person may stop it.
export function queueRows(d, { compact = false, lately = 6, took = null, from = 0 } = {}) {
  if (!d || !d.known) return [h('p', { class: 'when mdq-none' }, 'The queue could not be read just now.')];
  const out = [];
  // 8 Dec: what is kept for later (gateway/waiting_work.py), one list for every agent: the AI computer off, or on but busy.
  const parkedN = d.parked_n || 0;
  if (d.off) out.push(h('p', { class: 'when mdq-off' }, parkedN ? 'The AI computer is off.'
    : 'The AI computer is off. A chat message sent now is answered when it is back; a scheduled job that fails runs again the same day.'));
  const running = d.running || [], waiting = d.waiting || [];
  const stop = (r) => (d.can_stop && took && r.id != null ? stopButton(r, took) : '');
  out.push(h('div', { class: 'mdq-now' }, ...(running.length ? running.map((r) => h('div', { class: `w-row mdq-run${r.seconds >= SLOW_S ? ' slow' : ''}` },
    h('span', { class: 'w-dot', 'aria-hidden': 'true' }),
    h('span', { class: 'w-name' }, whose(r), h('span', { class: 'when mdq-phase' }, ` · ${PHASE[r.phase] || 'working'}${r.phase === 'reading' && !compact ? size(r) : ''}`)),
    h('span', { class: 'w-meta' }, secs(r.seconds)), stop(r)))
    : [h('p', { class: 'when mdq-idle' }, d.kept ? 'Checking…' : d.off ? 'Nothing is running.' : 'Idle: the next request starts at once.')])));
  if (waiting.length) {
    out.push(h('p', { class: 'mdq-head' }, `In line (${waiting.length})`),
      h('div', { class: 'mdq-line' }, ...waiting.slice(0, compact ? 3 : 12).map((r, n) => h('div', { class: 'w-row mdq-wait' },
        h('span', { class: 'mdq-n', 'aria-hidden': 'true' }, `${n + 1}.`), h('span', { class: 'w-name' }, whose(r)),
        h('span', { class: 'w-meta' }, `waiting ${secs(r.seconds)}`), stop(r)))),
      compact && waiting.length > 3 ? h('p', { class: 'when' }, `and ${waiting.length - 3} more`) : '');
  }
  if (parkedN) out.push(...parkedRows(d, compact));
  const recent = (d.recent || []).slice(from, from + lately);
  if (!compact && recent.length) {
    out.push(h('p', { class: 'mdq-head' }, 'Lately'),
      h('div', { class: 'mdq-recent' }, ...recent.map((r) => h('div', { class: `w-row mdq-done${r.seconds >= SLOW_S ? ' slow' : ''}` },
        h('span', { class: 'mdq-at' }, clock(r.ended)), h('span', { class: 'w-name' }, whose(r)),
        h('span', { class: 'w-meta' }, `${secs(r.seconds || 0)}${r.first_s >= 10 ? `, ${secs(r.first_s)} of it reading` : ''}${r.waited_s >= 5 ? ` · waited ${secs(r.waited_s)}` : ''}`)))));
  }
  return out;
}

// Kept for later (11 Dec: not only while the AI computer is off): a row each (who, what, since when, when it is tried). A small widget, or someone who
// may not see the agents' names, gets the count only, by kind.
const KINDS = { message: ['message', 'messages'], job: ['scheduled job', 'scheduled jobs'], noticeboard: ['noticeboard check', 'noticeboard checks'] };
export const parkedWords = (d) => {
  const k = d.parked_kinds || {};
  const parts = Object.keys(KINDS).filter((x) => k[x]).map((x) => `${k[x]} ${KINDS[x][k[x] === 1 ? 0 : 1]}`);
  return parts.join(', ') || `${d.parked_n}`;
};
function parkedRows(d, compact) {
  const n = d.parked_n || 0, rows = d.parked || [];
  const head = h('p', { class: 'mdq-head mdq-parked-head' }, `Kept for later (${n})`);
  if (compact || !rows.length) return [head, h('p', { class: 'when mdq-parked-n' }, `${parkedWords(d)}, tried again ${d.off ? 'when the AI computer is back' : 'when the model is free'}.`)];
  // 9 Dec: the agents tell Logos themselves; one not heard from for half an hour has its rows as last told, said so.
  return [head, h('div', { class: 'mdq-parked' }, ...rows.map((r) => h('div', { class: `w-row mdq-park mdq-park-${r.kind}${r.quiet ? ' mdq-quiet' : ''}` },
    h('span', { class: 'mdq-at' }, `since ${clock(r.since)}`),
    h('span', { class: 'w-name' }, `${r.agent} · ${r.what}`),
    h('span', { class: 'w-meta' }, r.quiet ? `not heard from this agent since ${clock(r.heard)}` : r.next)))),
  d.parked_more ? h('p', { class: 'when' }, `and ${d.parked_more} more`) : ''];
}

// The pipeline (8 Dec): the same queue as a picture. Each request is a chip in its kind's colour (the house speaker,
// a message, a scheduled job) that moves from the line into the model and out to done, where its colour drains away
// and older ones fade. A picture only (aria-hidden): the rows under it say the same in words.
const TONE = { speaker: 'spk', person: 'msg', scheduled: 'job', sub: 'sub', test: 'job' };
const SHORT = { speaker: 'Speaker', person: 'Message', scheduled: 'Scheduled job', sub: 'Sub-agent', test: 'Model test' };
const PHASES = ['reading', 'thinking', 'answering'];
export function pipeline() {
  const lane = (cls) => h('div', { class: `mdp-lane ${cls}` });
  const lanes = { wait: lane('mdp-wait'), run: lane('mdp-run'), done: lane('mdp-done') };
  const col = (cap, el, cls = '') => h('div', { class: `mdp-col ${cls}` }, h('span', { class: 'mdp-cap' }, cap), el);
  const arrow = () => h('span', { class: 'mdp-arrow' }, '→');
  const node = h('div', { class: 'mdp', 'aria-hidden': 'true' }, col('In line', lanes.wait), arrow(), col('The model', lanes.run, 'mdp-mid'), arrow(), col('Done', lanes.done));
  const chips = new Map();
  const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches || document.documentElement.dataset.anim === 'off';
  function update(d) {
    if (!d || !d.known) return;
    const was = new Map();
    for (const [k, el] of chips) if (el.isConnected) was.set(k, el.getBoundingClientRect());
    const seen = new Set(), fresh = new Set();
    const put = (r, where, state, n, extra) => {
      const key = r.key != null ? `k${r.key}` : `${state}${n}`;
      let el = chips.get(key);
      if (!el) { el = h('div', {}); chips.set(key, el); fresh.add(key); }
      seen.add(key);
      el.className = `mdp-chip ${TONE[r.who] || 'msg'} ${state}`;
      el.style.setProperty('--age', String(n));
      el.replaceChildren(h('span', { class: 'mdp-dot' }), h('span', { class: 'mdp-who' }, r.who === 'sub' ? subOf(r) : r.agent || SHORT[r.who] || 'Message'), ...extra);
      if (where.children[n] !== el) where.insertBefore(el, where.children[n] || null);
    };
    (d.waiting || []).slice(0, 6).forEach((r, n) => put(r, lanes.wait, 'wait', n, [h('span', { class: 'mdp-t' }, secs(r.seconds))]));
    const running = (d.running || []).slice(0, 2);
    running.forEach((r, n) => put(r, lanes.run, 'run', n, [h('span', { class: 'mdp-t' }, secs(r.seconds)),
      h('span', { class: 'mdp-pips' }, ...PHASES.map((p) => h('span', { class: p === r.phase ? 'now' : PHASES.indexOf(p) < PHASES.indexOf(r.phase) ? 'on' : '' }))),
      h('span', { class: 'mdp-phase' }, r.phase || 'working')]));
    (d.recent || []).slice(0, 5).forEach((r, n) => put(r, lanes.done, 'done', n, [h('span', { class: 'mdp-t' }, r.status === 'stopped' ? 'stopped' : secs(r.seconds || 0))]));
    for (const [k, el] of chips) if (!seen.has(k)) { el.remove(); chips.delete(k); }
    lanes.run.classList.toggle('busy', running.length > 0);
    lanes.run.classList.toggle('off', !!d.off);
    lanes.run.dataset.idle = d.off ? 'off' : 'idle';
    if (running[0]) lanes.run.dataset.tone = TONE[running[0].who] || 'msg';
    if (still()) return;
    for (const [k, el] of chips) {                      // each chip glides from where it was to where it is now
      const a = was.get(k), b = el.getBoundingClientRect();
      if (fresh.has(k)) el.animate([{ opacity: 0, transform: 'translateX(-14px) scale(.9)' }, { opacity: 1, transform: 'none' }], { duration: 450, easing: 'ease-out' });
      else if (a && (Math.abs(a.left - b.left) > 1 || Math.abs(a.top - b.top) > 1)) {
        el.animate([{ transform: `translate(${a.left - b.left}px, ${a.top - b.top}px)` }, { transform: 'none' }], { duration: 700, easing: 'cubic-bezier(.2,.8,.2,1)' });
      }
    }
  }
  return { node, update };
}

// The Models page's card: asks every few seconds while the page shows. Returns { node, stop }.
export const QUEUE_WHY = 'One reply at a time: the house speaker first, then messages in order, scheduled jobs and sub-agents last. A long reply holds the others until it ends.';
// bare (13 Dec, the Live tab): only the picture, rows and pager, for a panel that has its own title, ⓘ and sub-line; onData(d) is told each answer.
export function queueCard({ bare = false, onData = null } = {}) {
  const body = h('div', { class: 'mdq' }, h('p', { class: 'when' }, 'Loading…'));
  const pipe = pipeline();
  // 8 Dec: the rule is behind the ⓘ, and "Lately" is three rows until more is asked for (the card is short).
  const about = bare ? null : tip('the queue', QUEUE_WHY);
  const more = h('button', { type: 'button', class: 'linkish small mdq-more', hidden: true });
  const node = bare ? h('section', { 'aria-label': 'The model now', class: 'mdq-section' }, pipe.node, body, more)
    : h('section', { 'aria-label': 'The model now', class: 'mdq-section' }, h('div', { class: 'card' }, h('h2', {}, 'The model now ', about.btn), about.more, pipe.node, body, more));
  // "Show more" (9 Dec): all that was kept, ten to a page, with older and newer.
  const PAGE = 10;
  let page = 0;
  const pages = h('div', { class: 'mdq-pages' });
  more.after(pages);
  let alive = true, timer = null, all = false, last = null, keptAt = 0;
  const show = (d) => {
    last = d; pipe.update(d);
    const n = ((d && d.recent) || []).length;
    page = clampPage(page, n, PAGE);
    body.replaceChildren(...queueRows(d, all ? { lately: PAGE, from: page * PAGE, took: show } : { lately: 3, took: show }));
    more.hidden = n <= 3; more.textContent = all ? 'Show fewer' : `Show ${n - 3} more`;
    // Drawn again only when it says something else: the queue is asked every few seconds, and an arrow keeps its focus.
    const want = all ? `${n}/${page}` : '';
    if (pages.dataset.at !== want) {
      pages.dataset.at = want;
      pages.replaceChildren(...(all ? [pager({ total: n, size: PAGE, page, label: 'Lately', names: ['Newer', 'Older'], top: () => body.querySelector('.mdq-recent') || body,
        onPage: (to) => { page = to; show(last); } })] : []));
    }
    // Folded to one line on the Models page (board.js): that line follows the queue too, not only the minute's redraw.
    const line = node.parentElement && node.parentElement.querySelector(':scope > .arr-fold-row .arr-fold-sum');
    if (line && summary()) line.textContent = summary();
  };
  more.onclick = () => { all = !all; page = 0; show(last); };
  // The last answer is kept on this device (9 Dec: "maybe we cache the model now widget?"): the card opens on what
  // ran lately straight away, not on "Loading…". What was running then may be over, so only the finished ones are
  // drawn from the copy, and the line for now says "Checking…" until the first fresh answer, a moment later.
  const KEY = 'models.queue';
  const kept = peek(KEY);
  if (kept && kept.v && kept.v.known && Date.now() - kept.t < 24 * 3600 * 1000) show({ ...kept.v, running: [], waiting: [], parked: [], parked_n: 0, off: false, kept: true });
  // One line, for the block folded: who has the model and how many wait.
  const summary = () => {
    const d = last;
    if (!d || d.kept) return 'Reading the queue…';
    if (!d.known) return 'The queue could not be read just now';
    const run = (d.running || [])[0], wait = (d.waiting || []).length;
    const parked = d.parked_n ? ` · ${d.parked_n} kept for later` : '';
    if (d.off) return `The AI computer is off${parked}`;
    return `${run ? `${whose(run)}, ${secs(run.seconds)}` : 'Idle'}${wait ? ` · ${wait} in line` : ''}${parked}`;
  };
  async function look() {
    if (!alive) return;
    if (document.visibilityState === 'visible' && node.isConnected) {
      let d = null;
      try { d = await getJSON('/api/v2/models/queue'); } catch (e) { d = null; }
      if (!alive) return;
      if (d && d.known && Date.now() - keptAt > 20000) { keptAt = Date.now(); keep(KEY, d); }
      if (!document.querySelector('.ask-panel')) { show(d); if (onData) onData(d); }      // not under an open "Stop this request?"
    }
    timer = setTimeout(look, 2500);
  }
  timer = setTimeout(look, 0);
  return { node, summary, stop: () => { alive = false; clearTimeout(timer); } };
}
