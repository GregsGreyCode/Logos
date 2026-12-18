// Noticeboard screen: Notifications (what needs you, and what happened), and the Agent conversations log.
import { h, icon, ICONS, api, getJSON, when, none, loading, reveal, subpage, sheet } from './util.js';
import { getPref, setPref } from './prefs.js';
import { peek, keep } from './cache.js';
import { keepDraft } from './drafts.js';

const KIND = { fyi: 'FYI', question: 'Question', shared_change: 'Shared change', reminder: 'Reminder' };
const ASKS = { question: 'asks a question', shared_change: 'proposes a shared change', reminder: 'asks for a reminder' };

export function outcome(m) {
  if (m.kind === 'fyi') return ['Noted', 'plain'];
  if (m.status === 'open') return [m.to_mine && !m.from_own ? 'Waiting on you' : `Waiting on ${m.to_name}`, m.to_mine && !m.from_own ? 'wait' : 'plain'];
  if (m.status === 'expired') return ['Expired, no answer', 'bad'];
  const text = m.answer ? `: ${m.answer}` : '';
  if (m.status === 'replied') return [`Replied${text}`, 'plain'];
  return [`${m.status === 'accepted' ? 'Accepted' : 'Declined'}${text}`, m.status === 'accepted' ? 'good' : 'plain'];
}

// The menu's dots (11 Dec): a small dot on each screen in the side menu where something waits for you (`screens`: their
// names, as in the links' data-view). Notifications keeps its number. Under More, the More button shows one too (CSS).
// On a phone the same dot sits under the icon in the bottom bar (18 Dec); a tab that stands for other screens too
// (data-also: Chats for Agents and Brain) shows theirs.
export function setDots(screens) {
  const want = new Set(screens || []);
  for (const a of document.querySelectorAll('.nav-links a[data-view], .tabbar a[data-view]')) {
    const names = [a.dataset.view, ...String(a.dataset.also || '').split(' ').filter(Boolean)];
    const has = a.querySelector('.nav-dot'), on = a.dataset.view !== 'noticeboard' && names.some((n) => want.has(n));
    if (on && !has) a.append(Object.assign(document.createElement('span'), { className: 'nav-dot', role: 'img', ariaLabel: 'Something to look at', title: 'Something to look at' }));
    if (!on && has) has.remove();
  }
}

export function setBadge(n) {
  // What waits on you plus your agents' messages you have not read (notify.js countNew): the number alone, in the side menu
  // as in the tab bar (23 Nov: "1 new" wrapped into a lump on the desktop). New updates (brain changes and the like)
  // are not counted, so the badge says in its tooltip and label what it counts (UI review, 28 Nov: it read as "unread").
  const c = typeof n === 'number' ? { total: n } : (n || { total: 0 });
  const total = c.total ?? ((c.needs || 0) + (c.messages || 0));
  const parts = [c.needs ? `${c.needs} need${c.needs === 1 ? 's' : ''} you` : '',
    c.messages ? `${c.messages} unread message${c.messages === 1 ? '' : 's'}` : ''].filter(Boolean);
  const words = parts.length ? parts.join(', ') : `${total} to look at`;
  for (const el of document.querySelectorAll('.nb-badge')) {
    el.textContent = total ? (total > 99 ? '99+' : String(total)) : '';
    el.setAttribute('aria-label', total ? words : '');
    el.title = total ? words : '';
    el.hidden = !total;
  }
}

// No answer at all (no connection): the card's buttons work again and it says so (7 Dec review: they stayed greyed out).
function unreached(card, result, btn = null) {
  for (const b of card.querySelectorAll('button')) b.disabled = false;
  if (btn) btn.removeAttribute('aria-busy');
  if (result) result.textContent = 'Logos could not be reached. Try again.';
}

async function decide(m, decision, text, card, doing, reload, sent = null) {
  for (const b of card.querySelectorAll('button')) b.disabled = true;
  const r = await api(`/api/v2/noticeboard/${m.id}/answer`, { method: 'POST', body: { decision, text } }).catch(() => null);
  if (!r) { unreached(card, card.querySelector('.result')); return; }
  const d = await r.json().catch(() => ({}));
  window.dispatchEvent(new Event('logos:notify-changed'));       // the bell's number at once
  if (r.status === 409 && d.being_done) {
    // Already being done (1 Dec): someone accepted it before, and the agent has not answered yet. No second run; the
    // fresh list marks the card (being_done).
    card.querySelector('.result').textContent = d.message;
    reload();
    return;
  }
  if (!r.ok) {
    for (const b of card.querySelectorAll('button')) b.disabled = false;
    card.querySelector('.result').textContent = d.message || d.error || `Could not send (HTTP ${r.status}).`;
    return;
  }
  if (sent) sent();
  if (d.delegated) doing[m.id] = `${m.to_name} is doing this now and will answer when it is done.`;
  else if (d.when_read) {
    // When the asking agent will see the answer (household request, 30 Nov), for a moment before the card goes.
    card.querySelector('.result').textContent = `Sent. ${d.when_read}`;
    setTimeout(reload, 4000);
    return;
  }
  reload();
}

// One request waiting on the person, with its answer buttons. Shared by Noticeboard and Home.
// On Home it starts folded to one line (30 Nov: a long request "looks really weird on the dashboard"): who, when
// and the start of the text; a click opens it to the whole text and the answers. `open` starts it unfolded.
// A reminder or a shared change can also be answered in your own words (30 Nov: an agent asked for a reminder where a
// feature request was wanted): Reply closes it and the asking agent is told to ask that way next time.
export function requestCard(m, doing, reload, { open = true, onToggle = null } = {}) {
  const result = h('div', { class: 'result when', role: 'status' });
  const body = h('div', { class: 'req-body' });
  const toggle = h('button', { type: 'button', class: 'req-toggle', 'aria-expanded': String(open),
    title: `${ASKS[m.kind]} of ${m.to_name} · request ${m.id}` },
  h('span', { class: `dot ${m.from}`, 'aria-hidden': 'true' }),
  h('strong', {}, m.from_name),
  h('span', { class: 'req-kind' }, KIND[m.kind] || m.kind),
  h('span', { class: 'when' }, `${when(m.ts)}${m.urgent ? ' · urgent' : ''}`),
  h('span', { class: 'req-chev', 'aria-hidden': 'true' }, '›'));
  const textEl = h('div', { class: 'card-text' }, m.text);
  const el = h('div', { class: `card req${open ? ' open' : ''}` }, toggle, textEl, body);
  const setOpen = (v) => { el.classList.toggle('open', v); toggle.setAttribute('aria-expanded', String(v)); if (onToggle) onToggle(v); };
  toggle.addEventListener('click', () => setOpen(!el.classList.contains('open')));
  textEl.addEventListener('click', () => { if (!el.classList.contains('open')) setOpen(true); });
  // Being done: accepted (here, after a reload, or by someone else) and the agent has not answered yet. The server
  // refuses a second Accept while it runs (1 Dec), so no buttons; after 30 minutes without an answer they come back.
  const busy = doing[m.id] || (m.being_done
    ? `Being done… ${m.to_name} ${m.being_done.words} and will answer when it is done.` : '');
  if (busy) {
    body.append(h('div', { class: 'result' }, busy));
    return el;
  }
  if (m.kind === 'question') {
    const id = `a${m.id}`;
    const input = h('input', { id, type: 'text', placeholder: 'Your answer' });
    // Kept as it is typed (drafts.js): a refresh of the list or of the page puts it back.
    const kept = keepDraft(input, `nb:${m.id}:answer`);
    if (kept.restored && !open) setOpen(true);
    const sent = () => { kept.clear(); input.value = ''; };   // sent: nothing left to keep (nor to hold a redraw)
    body.append(h('label', { for: id, class: 'sr' }, 'Your answer'), input,
      h('div', { class: 'row' },
        h('button', { type: 'button', class: 'btn', onclick: () => {
          if (!input.value.trim()) { result.textContent = 'Type the answer to send, or decline.'; input.focus(); return; }
          decide(m, 'accepted', input.value, el, doing, reload, sent);
        } }, 'Send answer'),
        h('button', { type: 'button', class: 'btn quiet', onclick: () => decide(m, 'declined', input.value, el, doing, reload, sent) }, 'Decline')));
  } else {
    const id = `r${m.id}`;
    const reply = h('textarea', { id, rows: '2', placeholder: `Your reply to ${m.from_name}, e.g. "make this a feature request instead"` });
    reply.addEventListener('input', () => { result.textContent = ''; });
    const replyBox = h('div', { class: 'req-reply', hidden: true },
      h('label', { for: id, class: 'sr' }, `Your reply to ${m.from_name}`), reply,
      h('div', { class: 'row' },
        h('button', { type: 'button', class: 'btn', onclick: () => {
          if (!reply.value.trim()) { result.textContent = 'Type the reply to send.'; reply.focus(); return; }
          decide(m, 'replied', reply.value, el, doing, reload, () => { kept.clear(); reply.value = ''; });
        } }, 'Send reply'),
        h('button', { type: 'button', class: 'btn quiet', onclick: () => { replyBox.hidden = true; actions.hidden = false; result.textContent = ''; } }, 'Cancel')));
    const actions = h('div', { class: 'row' },
      h('button', { type: 'button', class: 'btn', onclick: () => decide(m, 'accepted', '', el, doing, reload, () => { kept.clear(); reply.value = ''; }) },
        m.kind === 'reminder' ? 'Accept and set reminder' : 'Accept and make the change'),
      h('button', { type: 'button', class: 'btn quiet', title: `Answer ${m.from_name} in your own words instead`,
        onclick: () => { actions.hidden = true; replyBox.hidden = false; reply.focus(); } }, 'Reply'),
      h('button', { type: 'button', class: 'btn quiet', onclick: () => decide(m, 'declined', '', el, doing, reload, () => { kept.clear(); reply.value = ''; }) }, 'Decline'));
    body.append(actions, replyBox);
    // Kept as it is typed (drafts.js); put back with its box open, so a refresh of the list or the page loses nothing.
    const kept = keepDraft(reply, `nb:${m.id}:reply`);
    if (kept.restored) { actions.hidden = true; replyBox.hidden = false; if (!open) setOpen(true); }
  }
  // When it expires only matters once it is close (within a day).
  const soon = m.expires_at && (new Date(m.expires_at).getTime() - Date.now()) < 86400000;
  body.append(result);                 // (append writes a null as the word "null": only what is there)
  if (soon) body.append(h('div', { class: 'when' }, `Expires ${when(m.expires_at).toLowerCase()}`));
  return el;
}

// A site an agent's sandbox refused (story E6): Allow once (an hour), Always allow, or Deny (asked again
// in a week at the soonest). Only the agent's own people get the question; the server checks that too.
// 28 Nov ("I can't gauge if it's safe"): the card says what the site is, who is really asking
// (a chat, a job, or the agent software in the background), whether it is needed, and offers to ask the
// agent why. One site asked by several agents at once is one card; it decides all of yours in it.
const DECIDED = { once: 'Allowed for an hour.', always: 'Always allowed.', deny: 'Denied. It will not ask again for a week.' };
const REC_CLASS = { needed: 'need', not_needed: 'no', ask: 'ask' };
export function whyText(i) {
  const at = new Date(i.ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  const site = i.port && Number(i.port) !== 443 ? `${i.host}:${i.port}` : i.host;
  return `Your sandbox stopped a connection to ${site} at ${at}. What were you trying to do, and do you need that site? `
    + 'Answer in one or two lines; do not try to reach it again for now.';
}
export function networkCard(i, reload) {
  const result = h('div', { class: 'result when', role: 'status' });
  const about = i.site || { known: false, domain: i.host, about: 'Not a site Logos knows.', rec: 'ask', recommend: 'Unknown: ask the agent', advice: '' };
  const agents = i.agents && i.agents.length ? i.agents : [{ agent: i.agent, who: i.who, rid: i.rid, asker: null }];
  const go = async (decision, btn) => {
    for (const b of el.querySelectorAll('button')) b.disabled = true;
    btn.setAttribute('aria-busy', 'true');
    const r = await api(`/api/v2/network/${encodeURIComponent(i.rid)}/${decision}`, { method: 'POST' }).catch(() => null);
    if (!r) { unreached(el, result, btn); return; }
    const d = await r.json().catch(() => ({}));
    btn.removeAttribute('aria-busy');
    if (!r.ok) {
      for (const b of el.querySelectorAll('button')) b.disabled = false;
      result.textContent = d.message || d.error || `Could not do that (HTTP ${r.status}).`;
      return;
    }
    result.textContent = d.message ? `${DECIDED[decision]} ${d.message}` : DECIDED[decision];
    setTimeout(reload, 1200);
  };
  const button = (decision, label, cls) => {
    const b = h('button', { type: 'button', class: cls, onclick: () => go(decision, b) }, label);
    return b;
  };
  // "Ask the agent why": the question goes into the agent's chat, which sends it when it opens.
  const askWhy = (a) => h('a', { class: 'btn small quiet net-why', href: `#/chat/${encodeURIComponent(a.agent)}`,
    onclick: async () => { const { handOver } = await import('./home.js'); handOver(a.agent, whyText(i)); } },
  agents.length > 1 ? `Ask ${a.who} why` : 'Ask the agent why');
  const said = (a) => (a.asker ? a.asker.text : 'The agent (what it was doing is not known)');
  // The same answer for every agent (the agent software's own fetch, as on 28 Nov) is said once.
  const same = agents.length > 1 && agents.every((a) => said(a) === said(agents[0]));
  const rows = same ? [{ ...agents[0], who: agents.length === 2 ? 'Both' : `All ${agents.length}` }] : agents;
  const askers = h('ul', { class: 'net-askers', 'aria-label': 'Who is asking' }, ...rows.map((a) => h('li', { class: `net-asker kind-${a.asker ? a.asker.kind : 'agent'}` },
    agents.length > 1 ? h('strong', {}, `${a.who}: `) : null, said(a))));
  const el = h('div', { class: 'card network-ask' },
    h('div', { class: 'card-head' }, h('span', { class: `dot ${i.agent}`, 'aria-hidden': 'true' }),
      h('strong', {}, i.title), h('span', { class: 'when' }, when(i.ts))),
    h('dl', { class: 'net-facts' },
      h('dt', {}, 'The site'),
      h('dd', {}, h('span', { class: 'net-about' }, about.about), ' ', h('span', { class: 'net-domain', title: i.host }, about.domain)),
      h('dt', {}, 'Who is asking'),
      h('dd', {}, askers),
      h('dt', {}, 'Logos says'),
      h('dd', {}, h('span', { class: `net-rec rec-${REC_CLASS[about.rec] || 'ask'}` }, about.recommend),
        about.advice ? h('span', { class: 'net-advice' }, ` ${about.advice}`) : null)),
    h('div', { class: 'row' }, button('once', 'Allow once', about.rec === 'not_needed' ? 'btn quiet' : 'btn'),
      [443, 80].includes(Number(i.port || 443)) ? button('always', 'Always allow', 'btn quiet') : null,   // web sites only (30 Nov)
      button('deny', 'Deny', about.rec === 'not_needed' ? 'btn' : 'btn quiet')),
    h('div', { class: 'row net-whys' }, ...agents.map(askWhy)),
    result);
  return el;
}

// An agent that asked to be called something else (28 Nov): nothing changes until one of its
// people taps Confirm here (gateway/agent_rename.py); the server checks the name again and that it is theirs.
export function renameCard(i, reload) {
  const result = h('div', { class: 'result when', role: 'status' });
  const go = async (decision, btn) => {
    for (const b of el.querySelectorAll('button')) b.disabled = true;
    btn.setAttribute('aria-busy', 'true');
    const r = await api(`/api/v2/agent-rename/${encodeURIComponent(i.rid)}/${decision}`, { method: 'POST' }).catch(() => null);
    if (!r) { unreached(el, result, btn); return; }
    const d = await r.json().catch(() => ({}));
    btn.removeAttribute('aria-busy');
    if (!r.ok) {
      for (const b of el.querySelectorAll('button')) b.disabled = false;
      result.textContent = d.message || d.error || `Could not do that (HTTP ${r.status}).`;
      return;
    }
    result.textContent = d.message || (decision === 'confirm' ? 'Renamed.' : 'It keeps its name.');
    setTimeout(reload, 2500);
  };
  const button = (decision, label, cls) => {
    const b = h('button', { type: 'button', class: cls, onclick: () => go(decision, b) }, label);
    return b;
  };
  const el = h('div', { class: 'card network-ask rename-ask' },
    h('div', { class: 'card-head' }, h('span', { class: `dot ${i.agent}`, 'aria-hidden': 'true' }),
      h('strong', {}, i.title), h('span', { class: 'when' }, when(i.ts))),
    h('div', { class: 'card-text' }, i.text),
    h('div', { class: 'row' }, button('confirm', 'Confirm', 'btn'), button('dismiss', 'Not now', 'btn quiet')),
    result);
  return el;
}

// A timer or alarm ringing now (2 Dec; gateway/timers_api.py): Stop here stops it on the speaker too, or one more
// minute. It leaves Notifications once stopped (or when it rings out after five minutes).
export function timerCard(i, reload) {
  const result = h('div', { class: 'result when', role: 'status' });
  const go = async (op, btn, body) => {
    for (const b of el.querySelectorAll('button')) b.disabled = true;
    btn.setAttribute('aria-busy', 'true');
    const r = await api(`/api/v2/timers/${encodeURIComponent(i.timer)}/${op}`, { method: 'POST', body: body || {} }).catch(() => null);
    btn.removeAttribute('aria-busy');
    if (!r || !r.ok) {
      result.textContent = r && r.status === 409 ? 'It has stopped already.' : 'Could not do that just now.';
      setTimeout(reload, 1500);
      return;
    }
    result.textContent = op === 'stop' ? 'Stopped.' : 'One more minute.';
    setTimeout(reload, 1200);
  };
  const button = (op, label, cls, body) => {
    const b = h('button', { type: 'button', class: cls, onclick: () => go(op, b, body) }, label);
    return b;
  };
  const el = h('div', { class: 'card network-ask timer-ask' },
    h('div', { class: 'card-head' }, h('span', { class: 'dot', 'aria-hidden': 'true' }),
      h('strong', {}, i.title), h('span', { class: 'when' }, when(i.ts))),
    h('div', { class: 'card-text' }, i.text),
    h('div', { class: 'row' }, button('stop', 'Stop', 'btn'), button('add', '+1 min', 'btn quiet', { seconds: 60 })),
    result);
  return el;
}

// F27: a homelab change an agent asked for. Nothing runs until an admin taps Approve here
// (gateway/homelab_gate.py checks again that they may); Deny drops it. Then it says what happened.
export function homelabCard(i, reload) {
  const result = h('div', { class: 'result when', role: 'status' });
  const go = async (decision, btn) => {
    for (const b of el.querySelectorAll('button')) b.disabled = true;
    btn.setAttribute('aria-busy', 'true');
    const r = await api(`/api/v2/homelab/${encodeURIComponent(i.rid)}/${decision}`, { method: 'POST' }).catch(() => null);
    if (!r) { unreached(el, result, btn); return; }
    const d = await r.json().catch(() => ({}));
    btn.removeAttribute('aria-busy');
    if (!r.ok) {
      if (r.status !== 404 && r.status !== 409) for (const b of el.querySelectorAll('button')) b.disabled = false;
      result.textContent = d.message || d.error || `Could not do that (HTTP ${r.status}).`;
      if (r.status === 404 || r.status === 409) setTimeout(reload, 2500);
      return;
    }
    result.textContent = d.message || (decision === 'approve' ? 'Approved.' : 'Denied.');
    setTimeout(reload, 2500);
  };
  const button = (decision, label, cls) => {
    const b = h('button', { type: 'button', class: cls, onclick: () => go(decision, b) }, label);
    return b;
  };
  const el = h('div', { class: 'card network-ask homelab-ask' },
    h('div', { class: 'card-head' }, h('span', { class: `dot ${i.agent}`, 'aria-hidden': 'true' }),
      h('strong', {}, i.title), h('span', { class: 'when' }, when(i.ts))),
    h('div', { class: 'card-text' }, i.text),
    h('div', { class: 'row' }, button('approve', 'Approve', 'btn'), button('deny', 'Deny', 'btn quiet')),
    result);
  return el;
}

// The Notifications tab (21 Nov; tidied 22 Nov): what needs you first, then one feed by day
// (Today, Yesterday, then weekdays), two lines a row. New since you last looked keeps its dot. Opening
// it marks everything seen.
const dayWord = (ts) => {
  const d = new Date(ts * 1000), today = new Date();
  const days = Math.round((new Date(today.toDateString()) - new Date(d.toDateString())) / 86400000);
  return days === 0 ? 'Today' : days === 1 ? 'Yesterday' : d.toLocaleDateString([], { weekday: 'long' });
};
const KIND_LABEL = { network: 'Network', network_done: 'Network', rename: 'Agent', rename_done: 'Agent', homelab: 'Homelab', homelab_done: 'Homelab', widget: 'Home widget', chat: 'Message', brain: 'Brain', ai: 'AI computer', advisor: 'Claude Advisor',
  budget: 'Claude Advisor', conflict: 'Brain', agent_down: 'Agent', agent_restarting: 'Agent', agent_outage: 'Agent', permissions: 'Permissions', skill_share: 'Skills' };
const hhmm = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
// Mute this kind (18 Dec), from the notification itself: the line of Settings › Notifications it belongs to, as a
// sheet of that line's own choices (a kind that cannot be Off offers only what it allows, with the reason in view).
// The server names the line of its own items (``group``); the page's own are named here. A shared change follows
// Agent conversations' Shared changes switch.
const SHARED = 'convo:shared_change';
const CLEARED_KEY = 'logos-nb-cleared', CLEARED_MOST = 400;
export const groupOf = (i) => i.group || (i.kind === 'chat' ? (i.speaker ? 'speaker_chat' : 'agent_messages')
  : i.kind === 'advisor' || i.kind === 'budget' ? 'requests' : i.kind === 'shared' ? SHARED : null);
async function muteSheet(i, reload) {
  const gid = groupOf(i);
  const [d, st] = await Promise.all([getJSON('/api/v2/notifications/settings').catch(() => null), import('./settings.js')]);
  const convos = (d && d.conversations) || [];
  const line = !d ? null : gid === SHARED ? convos.filter((c) => c.id === 'shared_change').map((c) => ({ ...c, levels: ['show', 'off'] }))[0]
    : (d.groups || []).flatMap((g) => [g, ...(g.widgets || []).map((w) => ({ ...w, name: `${g.name}: ${w.name}` }))]).find((x) => x.id === gid);
  if (!line) { location.hash = '#/settings/notifications'; return; }       // a line not offered here: the whole page
  let close = null;
  const note = h('p', { class: 'when nb-mute-note', role: 'status' });
  const save = (v) => (gid === SHARED
    ? setPref('conversations_off', [...new Set([...convos.filter((c) => c.level === 'off').map((c) => c.id).filter((id) => id !== 'shared_change'), ...(v === 'off' ? ['shared_change'] : [])])])
    : setPref('notify_levels', { ...(getPref('notify_levels', {}) || {}), [gid]: v }));
  const pick = async (v) => {
    if (v === line.level) { close(); return; }
    if (!(await save(v))) { note.textContent = 'That could not be saved just now.'; return; }
    close();
    reload();
  };
  const list = h('div', { class: 'settings-choices st-options nb-mute', role: 'radiogroup', 'aria-label': line.name },
    line.levels.map((v) => h('label', { class: 'st-option', onclick: () => { if (v === line.level) setTimeout(close, 0); } },
      h('input', { type: 'radio', name: 'nb-mute', value: v, checked: v === line.level ? '' : null, onchange: () => pick(v) }),
      h('span', { class: 'st-option-text' }, h('strong', {}, st.LEVEL[v][0]), h('span', { class: 'when block' }, st.LEVEL[v][1])),
      h('span', { class: 'st-tick', 'aria-hidden': 'true' }, '✓'))));
  const locked = line.locked ? h('p', { class: 'st-keep nb-mute-locked' }, `Cannot be turned off: ${line.locked.charAt(0).toLowerCase()}${line.locked.slice(1)}`) : null;
  close = sheet({ title: line.name, body: [list, locked, note].filter(Boolean) });
}
function feedRow(i, TYPES, onOpen, opens = null, reload = null) {
  // A message's title already says who wrote it, so its second line is just the words.
  const source = i.source || (i.kind === 'brain' ? `${i.who}'s brain` : i.kind === 'chat' ? '' : KIND_LABEL[i.kind] || '');
  const type = i.type || 'update';
  // Only Problem and Message carry a label: an Update needs none, and every "needs" row sits under the Needs you heading,
  // so a "Needs you" chip on it only repeated the heading (UI review, 28 Nov).
  const chip = type === 'problem' || type === 'message' ? h('span', { class: `feed-type type-${type}` }, TYPES[type] || type) : null;
  const time = i.kind === 'agent_down' ? 'Now' : i.dayOnly ? '' : hhmm(i.ts);
  const detail = i.text || '';
  const second = [i.outcome, source && source !== i.title ? source : '', detail].filter(Boolean).join(' · ');
  // A tap opens it in place (the whole text, and a way to go to it) and marks it read (22 Nov).
  const go = i.link ? h('a', { href: i.link, class: 'btn small feed-go' }, i.go || (i.kind === 'chat' ? 'Open the chat' : i.kind === 'brain' ? 'Open the page'
    : i.kind === 'logos-update' ? 'Update' : 'Open')) : null;
  // Logos suggests sharing a skill (skill_share): Not now sets the offer aside for good, for everyone, on every device.
  const notNow = i.dismiss ? h('button', { type: 'button', class: 'btn small quiet feed-dismiss', onclick: async (e) => {
    e.stopPropagation();
    e.currentTarget.disabled = true;
    await api('/api/v2/skills/share-offers/dismiss', { method: 'POST', body: i.dismiss }).catch(() => null);
    if (reload) reload();
  } }, 'Not now') : null;
  const mute = groupOf(i) && reload ? h('button', { type: 'button', class: 'btn small quiet feed-mute', onclick: (e) => { e.stopPropagation(); muteSheet(i, reload); } }, 'Mute…') : null;
  const row = h('div', { class: `feed-item type-${type} kind-${i.kind}${i.fresh ? ' fresh' : ''}${i.kind === 'ai' ? (i.up ? ' up' : ' down') : ''}`,
    role: 'button', tabindex: '0', 'aria-expanded': 'false' },
    h('span', { class: 'feed-dot', 'aria-hidden': 'true' }),
    h('span', { class: 'feed-body' },
      h('span', { class: 'feed-top' }, chip, h('strong', { class: 'feed-title' }, i.title), h('span', { class: 'when' }, time)),
      // A notification that is a few facts (the model test's proposal) says them one a line.
      Array.isArray(i.lines) && i.lines.length ? h('span', { class: 'feed-lines' }, i.lines.map((l) => h('span', {}, l)))
        : second ? h('span', { class: 'feed-text' }, second) : null,
      // The detail behind a summed line (16 Dec: the AI computer's off periods of the day), shown once opened.
      i.detail ? h('span', { class: 'feed-detail' }, i.detail) : null,
      h('span', { class: 'feed-more' }, i.dayOnly || !i.ts ? null : h('span', { class: 'when' }, when(i.ts)), h('span', { class: 'feed-acts' }, mute, notNow, go))),
    i.fresh ? h('span', { class: 'visually-hidden feed-new' }, ' (new)') : null);
  if (opens && opens.has(i.id)) { row.classList.add('open'); row.setAttribute('aria-expanded', 'true'); }     // still open after a refresh
  const toggle = (e) => {
    if (e.target.closest('a, button')) return;                    // the Open button goes on its own
    const open = row.classList.toggle('open');
    row.setAttribute('aria-expanded', String(open));
    if (opens) { if (open) opens.add(i.id); else opens.delete(i.id); }
    if (row.classList.contains('fresh')) { row.classList.remove('fresh'); row.querySelector('.feed-new')?.remove(); onOpen(i); }
  };
  row.addEventListener('click', toggle);
  row.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggle(e); } });
  return row;
}

// Agent conversations (30 Nov; first called "Between the agents"): everything your agents sent or received (/api/v2/noticeboard "log", answers
// folded into the requests they answer), newest first, by day. Each row: who to whom, what kind, how it ended and the
// answer; a long text is one line until clicked, as a request on Home. Chips show one agent's messages only.
const dayLabel = (ts) => {
  const d = new Date(ts * 1000), today = new Date();
  const days = Math.round((new Date(today.toDateString()) - new Date(d.toDateString())) / 86400000);
  return days < 7 ? dayWord(ts) : d.toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'long' });
};
function logRow(m, opens = null) {
  const [label, tone] = outcome(m);
  const status = label.split(':')[0];
  const toggle = h('button', { type: 'button', class: 'req-toggle', 'aria-expanded': 'false', title: `Message ${m.id}` },
    h('span', { class: `dot ${m.from}`, 'aria-hidden': 'true' }),
    h('strong', { class: 'nb-who' }, m.from_name, h('span', { class: 'nb-arrow', 'aria-hidden': 'true' }, ' → '), h('span', { class: 'sr' }, ' to '),
      h('span', { class: `dot ${m.to}`, 'aria-hidden': 'true' }), m.to_name),
    h('span', { class: 'req-kind' }, KIND[m.kind] || m.kind),
    h('span', { class: 'when' }, `${hhmm(m.ts)}${m.urgent ? ' · urgent' : ''}`),
    h('span', { class: 'req-chev', 'aria-hidden': 'true' }, '›'));
  const el = h('div', { class: 'card req nb-log-row', 'data-id': String(m.id) }, toggle,
    h('div', { class: 'card-text' }, m.text),
    h('div', { class: 'nb-outcome' }, h('span', { class: `nb-status ${tone}` }, status),
      m.answer ? h('span', { class: 'nb-answer' }, m.answer) : null,
      // Still waiting on the other agent: when it will see it, and how many wait ahead (household request, 30 Nov). Not on one that waits on you.
      m.wait && m.wait.text && m.status === 'open' && !(m.to_mine && !m.from_own) ? h('span', { class: 'nb-wait' }, m.wait.text) : null),
    h('div', { class: 'req-body' }, h('span', { class: 'when' },
      new Date(m.ts * 1000).toLocaleString([], { weekday: 'long', day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' }),
      m.status === 'open' && m.expires_at ? ` · expires ${when(m.expires_at).toLowerCase()}` : '')));
  const setOpen = (v) => {
    el.classList.toggle('open', v); toggle.setAttribute('aria-expanded', String(v));
    if (opens) { if (v) opens.add(m.id); else opens.delete(m.id); }
  };
  if (opens && opens.has(m.id)) setOpen(true);                 // still open after a refresh
  toggle.addEventListener('click', () => setOpen(!el.classList.contains('open')));
  el.addEventListener('click', (e) => { if (!e.target.closest('button') && !el.classList.contains('open')) setOpen(true); });
  return el;
}

// Live feeds (30 Nov): Notifications and Agent conversations refresh on their own, every 10 s while the page is
// seen (paused while the tab is hidden, at once when it is back, and when a push arrives); what arrived since the last
// look fades in, only that, and rows stay open or folded as they were. Nothing moves with Animations off.
const LIVE_MS = 10000;
const still = () => document.documentElement.dataset.anim === 'off';
function arrivals() {
  let seen = null;                          // every id shown so far (none before the first drawing: it fades as a whole)
  return (ids) => {
    const before = seen;
    seen = new Set([...(seen || []), ...ids]);
    return (id) => !!before && !before.has(id) && !still();
  };
}
function live(load) {
  let timer = null;
  const start = () => { if (!timer) timer = setInterval(load, LIVE_MS); };
  const stop = () => { clearInterval(timer); timer = null; };
  const onVis = () => { if (document.visibilityState === 'visible') { load(); start(); } else stop(); };
  const onPush = (e) => { if (e.data && e.data.type === 'logos-push' && document.visibilityState === 'visible') load(); };
  const sw = 'serviceWorker' in navigator ? navigator.serviceWorker : null;
  const onMail = () => load();                // a draft stopped waiting (mail-outbox.js, 14 Dec)
  document.addEventListener('visibilitychange', onVis);
  window.addEventListener('logos-mail-drafts', onMail);
  if (sw) sw.addEventListener('message', onPush);
  if (document.visibilityState === 'visible') start();
  return () => { stop(); document.removeEventListener('visibilitychange', onVis); window.removeEventListener('logos-mail-drafts', onMail); if (sw) sw.removeEventListener('message', onPush); };
}
// An answer being typed is not wiped by a refresh: that one waits for the next.
// (1 Dec: also with the cursor in it before the first letter, and words left in a box without the cursor.)
export const typing = (box) => { const a = document.activeElement;
  return (!!a && box.contains(a) && /^(INPUT|TEXTAREA)$/.test(a.tagName))
    || [...box.querySelectorAll('textarea, input[type="text"]')].some((el) => el.value.trim()); };

// The log's chips and days, on its own page (13 Dec: no longer a column beside Notifications).
// In pages (30 Nov): the newest 50, and the next 50 when you scroll near the end of the page; "Loading…" meanwhile, "That's everything" at the end. A refresh only adds what is
// new at the top and updates what changed; the pages already loaded and where you are stay put.
const LOG_PAGE = 50, NEAR_END = 300;
// ?m=<id> (14 Dec: a shared change in Notifications whose place is not known opens its request here): that row open, in view, once.
function logList(focus = null) {
  let filter = null, log = null, shown = false, drawn = '', more = false, fetching = false, top = null;
  const opens = new Set(focus ? [focus] : []);
  const chips = h('div', { class: 'void-filters nb-filters', role: 'group', 'aria-label': 'Show one agent' });
  const list = h('div', { class: 'feed-days' }, loading('rows', 6));
  const foot = h('p', { class: 'when nb-log-foot', role: 'status', hidden: true });
  const error = h('div', { class: 'notice', hidden: true });
  const box = () => document.scrollingElement;
  function draw(arrived = new Set()) {
    // An agent chip for each agent in the log, yours first
    const agents = new Map();
    for (const m of log) {
      for (const [id, name, mine] of [[m.from, m.from_name, m.from_mine], [m.to, m.to_name, m.to_mine]]) {
        if (!agents.has(id)) agents.set(id, { id, name, mine, n: 0 });
        agents.get(id).n += 1;
      }
    }
    if (filter && !agents.has(filter)) filter = null;
    const pick = (id) => { filter = id; draw(); nearEnd(); };
    const chip = (id, label, n, dot) => h('button', { type: 'button', class: `chip${filter === id ? ' on' : ''}`, 'aria-pressed': String(filter === id), onclick: () => pick(id) },
      dot ? h('span', { class: `dot ${id}`, 'aria-hidden': 'true' }) : null, label, h('span', { class: 'void-filter-n' }, String(n)));
    const sorted = [...agents.values()].sort((a, b) => (b.mine - a.mine) || a.name.localeCompare(b.name));
    chips.replaceChildren(...(sorted.length > 1 ? [chip(null, 'All', log.length, false), ...sorted.map((a) => chip(a.id, a.name, a.n, true))] : []));
    const rows = filter ? log.filter((m) => m.from === filter || m.to === filter) : log;
    const groups = [];
    for (const m of rows) {
      const d = dayLabel(m.ts);
      if (!groups.length || groups[groups.length - 1][0] !== d) groups.push([d, []]);
      groups[groups.length - 1][1].push(m);
    }
    if (!shown) { shown = true; reveal(list); }
    const row = (m) => { const el = logRow(m, opens); if (arrived.has(m.id) && !still()) el.classList.add('fade-up', 'nb-arrived'); return el; };
    // Where you are stays where it is when rows arrive above it.
    const sc = box(), at = sc.scrollTop, tall = sc.scrollHeight;
    list.replaceChildren(...(groups.length ? groups.map(([d, ms]) => h('section', { 'aria-label': d },
      h('h2', { class: 'label' }, d), h('div', { class: 'cards' }, ...ms.map(row))))
      : [none('No agent conversations yet.')]));
    if (arrived.size && at > 0) sc.scrollTop = at + (sc.scrollHeight - tall);
    const target = focus && list.querySelector(`.nb-log-row[data-id="${focus}"]`);
    if (target) { focus = null; requestAnimationFrame(() => target.scrollIntoView({ block: 'center' })); }
    foot.hidden = !log.length || (more && !fetching);
    foot.textContent = fetching ? 'Loading…' : 'That’s everything';
  }
  // The newest page: what is new goes on top, what changed is updated; older pages already here are kept.
  async function load() {
    try {
      const d = await getJSON(`/api/v2/noticeboard?limit=${LOG_PAGE}`);
      if (!list.isConnected) return;
      const page = d.log || [];
      error.hidden = true;
      const now = JSON.stringify(page);
      if (now === drawn && log) return;                   // nothing new: nothing redrawn
      drawn = now;
      let arrived = new Set();
      if (!log) { log = page; more = !!d.more; }
      else {
        const byId = new Map(page.map((m) => [m.id, m]));
        const oldest = page.length ? page[page.length - 1].id : Infinity;
        const kept = log.filter((m) => m.id < oldest || byId.has(m.id)).map((m) => byId.get(m.id) || m);
        const fresh = page.filter((m) => !log.some((x) => x.id === m.id));
        arrived = new Set(top === null ? [] : fresh.filter((m) => m.id > top).map((m) => m.id));
        log = [...fresh, ...kept].sort((a, b) => b.id - a.id);
        if (log.length <= page.length) more = !!d.more;
      }
      top = log.length ? log[0].id : top;
      keep('nb-log', log.slice(0, LOG_PAGE));
      draw(arrived);
      nearEnd();
    } catch (e) {
      error.hidden = false;
      error.textContent = 'Could not load the conversations just now.';
    }
  }
  // The next page, once you are near the end.
  async function older() {
    if (fetching || !more || !log || !log.length) return;
    fetching = true; draw();
    try {
      const d = await getJSON(`/api/v2/noticeboard?before=${log[log.length - 1].id}&limit=${LOG_PAGE}`);
      if (!list.isConnected) return;
      const have = new Set(log.map((m) => m.id));
      log = [...log, ...(d.log || []).filter((m) => !have.has(m.id))];
      more = !!d.more && (d.log || []).length > 0;
    } catch (e) { /* tried again on the next scroll */ }
    fetching = false;
    draw();
    nearEnd();
  }
  function nearEnd() {
    if (!list.isConnected || fetching || !more) return;
    const sc = box(), end = sc.scrollHeight - window.scrollY - window.innerHeight;
    if (end < NEAR_END || sc.scrollHeight <= sc.clientHeight) older();
  }
  const target = window;
  const onScroll = () => nearEnd();
  target.addEventListener('scroll', onScroll, { passive: true });
  const kept = peek('nb-log');
  if (kept && Array.isArray(kept.v)) { log = kept.v; top = log.length ? log[0].id : null; more = log.length >= LOG_PAGE; draw(); }
  return { nodes: [error, chips, list, foot], load, drop: () => target.removeEventListener('scroll', onScroll) };
}
async function logView(root, state) {
  // Opened from Settings › Notifications (13 Dec), and goes back there.
  const head = subpage({ title: 'Agent conversations', back: '#/settings/notifications', backLabel: 'Notification settings' });
  const focus = Number(new URLSearchParams(location.hash.split('?')[1] || '').get('m')) || null;
  const log = logList(focus);
  root.replaceChildren(h('div', { class: 'page notifications nb-log' }, head, ...log.nodes));
  if (state) state.refresh = log.load;                    // pulling down (app.js)
  await log.load();
  const stop = live(log.load);
  return () => { stop(); log.drop(); };
}

// Notifications' "⋯" (30 Nov): Mark all read and Notification settings in a small menu, at the right end of the
// first day's heading row on a desktop (2 Dec: left of it, it pushed "Today" off the list's left edge) and at the
// right of the top bar on a phone (as the Calendar puts its month there).
function moreMenu(items) {
  const btn = h('button', { type: 'button', class: 'nb-more-btn', 'aria-haspopup': 'menu', 'aria-expanded': 'false',
    'aria-label': 'More', title: 'More' }, '⋯');
  const list = h('div', { class: 'nb-more-list', role: 'menu', hidden: true }, ...items);
  const el = h('div', { class: 'nb-more' }, btn, list);
  const set = (v) => { list.hidden = !v; btn.setAttribute('aria-expanded', String(v)); };
  btn.addEventListener('click', (e) => { e.stopPropagation(); set(list.hidden); if (!list.hidden) list.querySelector('[role=menuitem]:not([disabled])')?.focus(); });
  list.addEventListener('click', (e) => { if (e.target.closest('[role=menuitem]')) set(false); });
  const away = (e) => { if (!el.contains(e.target)) set(false); };
  const esc = (e) => { if (e.key === 'Escape' && !list.hidden) { set(false); btn.focus(); } };
  document.addEventListener('click', away);
  document.addEventListener('keydown', esc);
  return { el, close: () => set(false), drop: () => { document.removeEventListener('click', away); document.removeEventListener('keydown', esc); el.remove(); } };
}

export async function noticeboardView(root, rest, state) {
  if (rest[0] === 'log') return logView(root, state);
  const { feed, markRead, markAllRead, countNew, TYPES, urgent } = await import('./notify.js');
  const opened = new Set();                 // read during this visit (kept new-looking until the server agrees)
  let lastItems = [];                       // the new ones drawn last, for Mark all read
  const readOne = async (i) => { opened.add(i.id); await markRead(i); countNew().then(setBadge).catch(() => {}); };
  const opens = new Set(), fresh = arrivals();
  let isNew = () => false, drawn = '';
  const row = (i) => {
    const el = feedRow(opened.has(i.id) ? { ...i, fresh: false } : i, TYPES, readOne, opens, () => load());
    if (isNew(i.id)) el.classList.add('fade-up', 'nb-arrived');
    return el;
  };
  let alive = true;
  // Pulling down clears what was read (18 Dec): a notification that is no longer new leaves the list at the next
  // pull, not while it is being looked at (the list refreshing by itself takes nothing away). What still needs the
  // person stays. ⋯ › Show read brings them back for this visit.
  // Kept on this device, so they stay away on coming back.
  let cleared = new Set(), showRead = false, last = null;
  try { cleared = new Set(JSON.parse(localStorage.getItem(CLEARED_KEY) || '[]')); } catch (e) { /* none kept */ }
  const doing = {};             // request id -> message shown while the agent acts on an acceptance
  const waitingBox = h('div', { class: 'cards' });
  const needsBox = h('div', { class: 'feed needs' });
  const needsLabel = h('h2', { class: 'label' }, 'Needs you');
  const waitSec = h('section', { 'aria-label': 'Needs you', hidden: true }, needsLabel, waitingBox, needsBox);
  const caught = h('p', { class: 'feed-caught', hidden: true }, '✓ All caught up');
  const allRead = h('button', { type: 'button', class: 'nb-more-item feed-allread', role: 'menuitem', disabled: true, onclick: async () => {
    allRead.disabled = true;
    await markAllRead(lastItems);
    countNew().then(setBadge).catch(() => {});             // the bell too (8 Dec: it kept its number)
    load();
  } }, 'Mark all read');
  const readToggle = h('button', { type: 'button', class: 'nb-more-item feed-showread', role: 'menuitem', hidden: true,
    onclick: () => { showRead = !showRead; if (last) draw(last); } }, 'Show read');
  const more = moreMenu([allRead, readToggle, h('a', { class: 'nb-more-item', role: 'menuitem', href: '#/settings/notifications' }, 'Notification settings')]);
  const days = h('div', { class: 'feed-days' }, loading('rows', 6));
  let shown = false, afterDraw = () => {};
  const error = h('div', { class: 'notice', hidden: true });
  const card = (m) => { const el = requestCard(m, doing, () => load()); if (isNew(`w${m.id}`)) el.classList.add('fade-up', 'nb-arrived'); return el; };

  // The last list seen is drawn at once, then the fresh one (23 Nov); live after that (LIVE_MS).
  async function load() {
    try {
      const f = await feed();
      if (!alive) return;
      const now = JSON.stringify([f.items, f.waiting]);
      error.hidden = true;
      if (now === drawn || typing(waitSec)) return;      // nothing new, or an answer is being typed: the next one
      drawn = now;
      keep('feed', { items: f.items, waiting: f.waiting });
      draw(f);
    } catch (e) {
      error.hidden = false;
      error.textContent = 'Could not load the notifications just now.';
    }
  }

  function draw({ items: raw, waiting }) {
    {
      // New stays new until you tap it, or Mark all read (22 Nov: opening the tab no longer clears all).
      const items = raw.map((i) => (opened.has(i.id) ? { ...i, fresh: false } : i));
      error.hidden = true;
      for (const id of Object.keys(doing)) if (!waiting.some((w) => String(w.id) === id)) delete doing[id];
      last = { items: raw, waiting };
      const needs = items.filter(urgent), others = items.filter((i) => !urgent(i));
      const rest = others.filter((i) => showRead || i.fresh || !cleared.has(i.id)).slice(0, 40);
      const hiddenRead = others.some((i) => !i.fresh && cleared.has(i.id));
      readToggle.hidden = !hiddenRead;
      readToggle.textContent = showRead ? 'Hide read' : 'Show read';
      isNew = fresh([...waiting.map((w) => `w${w.id}`), ...needs.map((i) => i.id), ...rest.map((i) => i.id)]);
      const toDo = waiting.length + needs.length;
      waitSec.hidden = !toDo;
      needsLabel.textContent = toDo ? `Needs you · ${toDo}` : 'Needs you';
      const asks = (i) => i.kind === 'network' || i.kind === 'rename' || i.kind === 'homelab' || i.kind === 'timer';  // answered on the card
      const askCard = { rename: renameCard, homelab: homelabCard, timer: timerCard };
      waitingBox.replaceChildren(...waiting.map(card), ...needs.filter(asks).map((i) => (askCard[i.kind] || networkCard)(i, load)));
      needsBox.replaceChildren(...needs.filter((i) => !asks(i)).map(row));
      caught.hidden = !!toDo || rest.some((i) => i.fresh);
      allRead.disabled = !items.some((i) => i.fresh);        // nothing new: nothing to mark
      lastItems = items.filter((i) => i.fresh);
      // By day, newest first.
      const groups = [];
      for (const i of rest) {
        const d = dayWord(i.ts);
        if (!groups.length || groups[groups.length - 1][0] !== d) groups.push([d, []]);
        groups[groups.length - 1][1].push(i);
      }
      if (!shown) { shown = true; reveal(days); }
      days.replaceChildren(...(groups.length ? groups.map(([d, list]) => h('section', { 'aria-label': d },
        h('div', { class: 'feed-day-head' }, h('h2', { class: 'label' }, d)), h('div', { class: 'feed' }, ...list.map(row)))) : [none(hiddenRead && !showRead ? 'Nothing new.' : 'Nothing this week.')]));
      afterDraw();
      setBadge({ needs: toDo, messages: items.filter((i) => !urgent(i) && i.type === 'message' && i.fresh).length });
    }
  }

  const page = h('div', { class: 'page notifications' },
    // A title like every screen's on a desktop (23 Nov); the phone's top bar names it.
    h('header', { class: 'page-band' }, h('h1', {}, 'Notifications')),
    // Only notifications (13 Dec): Agent conversations opens from Settings › Notifications; a request waiting on you shows here, under Needs you.
    h('div', { class: 'nb-main' }, error, h('div', { class: 'feed-head' }, caught), waitSec, days));
  root.replaceChildren(page);
  // ⋯: at the right of the top bar on a phone; on a wider screen at the right end of the first day's heading row ("Today"),
  // put back there each time the list is drawn (30 Nov: not at the end of the title band, where the column covered
  // its menu; 2 Dec: not before "Today" either, so every heading starts on the list's one left edge).
  const phone = matchMedia('(max-width: 599px)');
  const placeMore = (closing = true) => {
    const top = document.querySelector('.topbar'), bell = top && top.querySelector('.topbar-bell');
    if (closing) more.close();
    if (alive && phone.matches && top) { if (more.el.parentElement !== top) top.insertBefore(more.el, bell); return; }
    const head = days.querySelector('.feed-day-head');
    if (head) { if (head.lastChild !== more.el) head.append(more.el); }
    else if (days.firstChild !== more.el) days.prepend(more.el);
  };
  afterDraw = () => placeMore(false);
  placeMore();
  phone.addEventListener('change', placeMore);
  // Pulling down (app.js): the fresh list, without what had been read; and the updates still new have now been seen,
  // so their rings go (they leave at the next pull). A message stays new until it is read.
  if (state) state.refresh = async () => {
    const wasRead = (i) => !urgent(i) && (!i.fresh || opened.has(i.id));
    const gone = new Set(last ? last.items.filter(wasRead).map((i) => i.id) : []);
    const seen = last ? last.items.filter((i) => !urgent(i) && !wasRead(i) && i.type !== 'message').slice(0, 100) : [];
    if (seen.length) {
      for (const i of seen) opened.add(i.id);
      await api('/api/v2/notifications/read', { method: 'POST', body: { ids: seen.map((i) => i.id) } }).catch(() => {});
      countNew().then(setBadge).catch(() => {});
    }
    await load();
    if (!last) return;
    cleared = new Set([...cleared, ...gone]);
    try { localStorage.setItem(CLEARED_KEY, JSON.stringify([...cleared].slice(-CLEARED_MOST))); } catch (e) { /* kept for this visit only */ }
    showRead = false;
    draw(last);
  };
  const kept = peek('feed');
  if (kept && kept.v && Array.isArray(kept.v.items)) draw(kept.v);
  await load();
  const stop = live(load);
  // Looking at Notifications takes away the phone notifications that lead here (1 Dec), now and on coming back.
  // And on the person's other phones (18 Dec): the server takes back every alert it still has out for them.
  const clearPhone = () => { if (document.visibilityState !== 'visible') return;
    import('./push.js').then((p) => p.clearLinked('#/noticeboard')).catch(() => {});
    api('/api/v2/push/looked', { method: 'POST' }).catch(() => {}); };
  clearPhone();
  document.addEventListener('visibilitychange', clearPhone);
  return () => { alive = false; stop(); document.removeEventListener('visibilitychange', clearPhone); phone.removeEventListener('change', placeMore); more.drop(); };
}
