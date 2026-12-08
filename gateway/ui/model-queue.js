// The model's queue (8 Dec; GET /api/v2/models/queue, gateway/model_server.py queue_now): one reply at a time since
// 4 Dec, so this says what has the model now, who waits for it and what held it lately. On the Models page and in
// the Model queue widget. Whoever manages the models sees each agent's name; other people see the kind of work only.
import { h, getJSON, api, ask } from './util.js';

const KIND = { speaker: 'the house speaker', person: 'a message', scheduled: 'a scheduled job' };
const PHASE = { reading: 'reading the conversation', thinking: 'thinking', answering: 'answering' };
export const secs = (s) => (s < 90 ? `${Math.round(s)} s` : `${Math.round(s / 60)} min`);
const whose = (r) => (r.agent ? `${r.agent} · ${KIND[r.who] || r.who}` : (KIND[r.who] || r.who).replace(/^./, (c) => c.toUpperCase()));
const size = (r) => (r.est_tokens >= 1000 ? ` · about ${Math.round(r.est_tokens / 1000)}k tokens to read` : '');
const clock = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
const SLOW_S = 30;                      // a reply this long is what others waited behind

// Stop (whoever manages the models; 8 Dec: a long turn asked at the house speaker could not be stopped): asked first,
// then the model stops writing and the agent's turn ends with "Stopped.". took(d): the queue as it is afterwards.
function stopButton(r, took) {
  const what = `${r.agent ? `${r.agent}: ` : ''}${KIND[r.who] || r.who}`;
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
export function queueRows(d, { compact = false, lately = 6, took = null } = {}) {
  if (!d || !d.known) return [h('p', { class: 'when mdq-none' }, 'The queue could not be read just now.')];
  const out = [];
  if (d.off) out.push(h('p', { class: 'when mdq-off' }, 'The AI computer is off: messages wait until it is back.'));
  const running = d.running || [], waiting = d.waiting || [];
  const stop = (r) => (d.can_stop && took && r.id != null ? stopButton(r, took) : '');
  out.push(h('div', { class: 'mdq-now' }, ...(running.length ? running.map((r) => h('div', { class: `w-row mdq-run${r.seconds >= SLOW_S ? ' slow' : ''}` },
    h('span', { class: 'w-dot', 'aria-hidden': 'true' }),
    h('span', { class: 'w-name' }, whose(r), h('span', { class: 'when mdq-phase' }, ` · ${PHASE[r.phase] || 'working'}${r.phase === 'reading' && !compact ? size(r) : ''}`)),
    h('span', { class: 'w-meta' }, secs(r.seconds)), stop(r)))
    : [h('p', { class: 'when mdq-idle' }, d.off ? 'Nothing is running.' : 'Idle: the next request starts at once.')])));
  if (waiting.length) {
    out.push(h('p', { class: 'mdq-head' }, `In line (${waiting.length})`),
      h('div', { class: 'mdq-line' }, ...waiting.slice(0, compact ? 3 : 12).map((r, n) => h('div', { class: 'w-row mdq-wait' },
        h('span', { class: 'mdq-n', 'aria-hidden': 'true' }, `${n + 1}.`), h('span', { class: 'w-name' }, whose(r)),
        h('span', { class: 'w-meta' }, `waiting ${secs(r.seconds)}`), stop(r)))),
      compact && waiting.length > 3 ? h('p', { class: 'when' }, `and ${waiting.length - 3} more`) : '');
  }
  const recent = (d.recent || []).slice(0, lately);
  if (!compact && recent.length) {
    out.push(h('p', { class: 'mdq-head' }, 'Lately'),
      h('div', { class: 'mdq-recent' }, ...recent.map((r) => h('div', { class: `w-row mdq-done${r.seconds >= SLOW_S ? ' slow' : ''}` },
        h('span', { class: 'mdq-at' }, clock(r.ended)), h('span', { class: 'w-name' }, whose(r)),
        h('span', { class: 'w-meta' }, `${secs(r.seconds || 0)}${r.first_s >= 10 ? `, ${secs(r.first_s)} of it reading` : ''}${r.waited_s >= 5 ? ` · waited ${secs(r.waited_s)}` : ''}`)))));
  }
  return out;
}

// The Models page's card: asks every few seconds while the page shows. Returns { node, stop }.
export function queueCard() {
  const body = h('div', { class: 'mdq' }, h('p', { class: 'when' }, 'Loading…'));
  const node = h('section', { 'aria-label': 'The model now', class: 'mdq-section' }, h('div', { class: 'card' }, h('h2', {}, 'The model now'),
    h('p', { class: 'when' }, 'One reply at a time: the house speaker first, then messages in order, scheduled jobs last. A long reply holds the others until it ends.'), body));
  let alive = true, timer = null;
  const show = (d) => body.replaceChildren(...queueRows(d, { lately: 8, took: show }));
  async function look() {
    if (!alive) return;
    if (document.visibilityState === 'visible' && node.isConnected) {
      let d = null;
      try { d = await getJSON('/api/v2/models/queue'); } catch (e) { d = null; }
      if (!alive) return;
      if (!document.querySelector('.ask-panel')) show(d);      // not under an open "Stop this request?"
    }
    timer = setTimeout(look, 4000);
  }
  timer = setTimeout(look, 0);
  return { node, stop: () => { alive = false; clearTimeout(timer); } };
}
