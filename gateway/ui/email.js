// Email (9 Dec, Beta): your mail as a mail page. A list of conversations on the left (Needs you: drafts to send and
// emails that may need an answer; Inbox: the last two weeks), the one you pick on the right: every email of it as it
// reads, and under it the reply your agent drafted, to change, discard or send right there, or a way to ask your
// agent for one. On a phone the list and the conversation are two screens. Several drafts can be ticked and sent
// together; each still waits its "Wait before sending" with Undo, and one to a new address is left to open.
// Read as you, from the mail service's copy of your own mailboxes (GET /api/v2/mail/inbox, …/inbox/{id}); nobody
// else's screen can ask. The inboxes themselves stay in Settings › Email. Other kinds of messages can join the list.
import { h, api, getJSON, loading, when, emptyState, icon, ICONS } from './util.js';
import { draftPane, clock } from './mail-outbox.js';
import { handOver } from './home.js';

const WIDE = '(min-width: 900px)';
const READY = new Set(['saved', 'failed']);
const ago = (iso) => { const t = Date.parse(iso); return Number.isFinite(t) ? when(t / 1000) : ''; };
const post = (path, body) => api(`/api/v2/mail/outbox/${path}`, body ? { method: 'POST', body } : { method: 'POST' }).catch(() => null);
const enc = encodeURIComponent;
// What was read last, kept while the page is open in this window: coming back to the list shows it at once.
let kept = null, tab = 'needs';
const title = () => h('h1', {}, 'Email', h('span', { class: 'beta-tag' }, 'Beta'));

export function emailView(root, rest) {
  let alive = true, timer = null, said = '', busy = false, pane = null, shown = '';
  const picked = new Set();
  let sel = '';
  try { sel = rest && rest[0] && rest[1] ? `${rest[0]}/${decodeURIComponent(rest[1])}` : ''; } catch (e) { sel = ''; }
  const wide = () => matchMedia(WIDE).matches;
  const listBox = h('div', { class: 'em-list', role: 'list' });
  const readBox = h('section', { class: 'em-read', 'aria-label': 'Conversation' });
  const tabsBox = h('div', { class: 'em-tabs', role: 'tablist', 'aria-label': 'Which emails' });
  const bulk = h('div', { class: 'em-bulk' });
  const page = h('div', { class: 'page email-page' }, title(), loading('rows', 5));
  root.replaceChildren(page);
  const again = (ms) => { clearTimeout(timer); timer = setTimeout(load, ms); };

  // One list of things to open: a draft (with the conversation it answers, when it is a reply) or a conversation.
  function items(d) {
    const drafts = d.drafts, convs = d.convs;
    const ofDraft = new Map(convs.filter((c) => c.draft).map((c) => [c.draft, c]));
    const open = drafts.filter((x) => x.state !== 'sent');
    const row = (x) => { const c = ofDraft.get(x.key); return { id: c ? `c/${c.id}` : `d/${x.key}`, draft: x, conv: c || null,
      who: x.new_email || !c ? `To ${x.to || 'nobody yet'}` : c.from, subject: x.subject || (c && c.subject) || '', date: (c && c.date) || x.saved, snippet: c ? c.snippet : '' }; };
    const plain = (c) => ({ id: `c/${c.id}`, draft: null, conv: c, who: c.from, subject: c.subject, date: c.date, snippet: c.snippet });
    const withDraft = new Set(open.map((x) => x.key));
    const needs = [...open.map(row), ...convs.filter((c) => c.suggestion !== 'no' && !withDraft.has(c.draft)).map(plain)];
    const inbox = convs.map((c) => { const x = c.draft && open.find((y) => y.key === c.draft); return x ? row(x) : plain(c); });
    const sent = drafts.filter((x) => x.state === 'sent').map((x) => ({ id: `s/${x.key}`, draft: x, conv: null, who: `To ${x.to || ''}`, subject: x.subject, date: x.sent, snippet: '' }));
    return { needs, inbox, sent };
  }

  async function sendPicked() {
    if (busy) return;
    busy = true; said = ''; drawList();
    let sent = 0; const left = [];
    for (const key of [...picked]) {
      const v = await getJSON(`/api/v2/mail/outbox/${enc(key)}`).catch(() => null);
      const r = v ? await post(`${enc(key)}/send`, { version: v.version }) : null;
      if (r && r.ok) { sent += 1; picked.delete(key); continue; }
      const e = r ? await r.json().catch(() => ({})) : {};
      left.push(e.code === 'confirm_outside' ? 'a new address to check' : (e.message || 'could not be sent'));
    }
    busy = false;
    said = [sent ? `${sent} on ${sent === 1 ? 'its' : 'their'} way.` : '', left.length ? `${left.length} not sent: open ${left.length === 1 ? 'it' : 'each'} (${[...new Set(left)].join('; ')}).` : ''].filter(Boolean).join(' ');
    shown = '';
    load();
  }

  function go(id) {
    sel = id;
    try { history[wide() ? 'replaceState' : 'pushState'](history.state, '', `#/email/${id.slice(0, 1)}/${enc(id.slice(2))}`); } catch (e) { /* stays */ }
    draw();
  }
  function back() { sel = ''; try { history.replaceState(history.state, '', '#/email'); } catch (e) { /* stays */ } shown = ''; draw(); }

  function drawList() {
    const d = kept; if (!d) return;
    const all = items(d);
    const parts = [['needs', 'Needs you', all.needs.length], ['inbox', 'Inbox', 0], ['sent', 'Sent', 0]].filter(([id]) => id !== 'sent' || all.sent.length);
    if (!parts.some(([id]) => id === tab)) tab = 'needs';
    tabsBox.replaceChildren(...parts.map(([id, name, n]) => h('button', { type: 'button', role: 'tab', class: 'em-tab', 'data-tab': id, 'aria-selected': String(tab === id),
      onclick: () => { tab = id; drawList(); } }, name, n ? h('span', { class: 'em-count' }, String(n)) : null)));
    const list = all[tab];
    const ready = list.filter((it) => it.draft && READY.has(it.draft.state)).map((it) => it.draft.key);
    for (const k of [...picked]) if (!ready.includes(k)) picked.delete(k);
    bulk.replaceChildren(...(ready.length || said ? [
      ready.length > 1 ? h('label', { class: 'em-all' }, h('input', { type: 'checkbox', class: 'em-all-box', ...(picked.size === ready.length ? { checked: '' } : {}),
        onchange: (e) => { if (e.target.checked) ready.forEach((k) => picked.add(k)); else picked.clear(); drawList(); } }), 'All drafts') : null,
      h('span', { class: 'when em-said', role: 'status' }, said),
      ready.length ? h('button', { type: 'button', class: 'btn small em-send', ...(picked.size && !busy ? {} : { disabled: '' }), onclick: sendPicked }, busy ? 'Sending…' : picked.size ? `Send ${picked.size}` : 'Send ticked') : null,
    ].filter(Boolean) : []));
    bulk.hidden = !bulk.children.length;
    listBox.replaceChildren(...(list.length ? list.map((it) => {
      const x = it.draft;
      const chip = !x ? (it.conv.suggestion === 'reply' ? ['Needs a reply', 'need'] : it.conv.suggestion === 'maybe' ? ['May need a reply', 'maybe'] : null)
        : x.state === 'sent' ? [`Sent ${ago(x.sent).toLowerCase()}`, 'done'] : x.state === 'waiting' ? [x.due ? `Sending at ${clock(x.due)}` : 'Sending…', 'wait'] : x.state === 'sending' ? ['Sending…', 'wait']
          : x.state === 'failed' ? ['Not sent', 'bad'] : [x.new_email ? 'New email ready' : 'Draft ready', 'draft'];
      const tick = x && READY.has(x.state) ? h('input', { type: 'checkbox', class: 'em-pick', 'aria-label': `Send: ${x.subject || 'no subject'}, to ${x.to || 'nobody yet'}`, ...(picked.has(x.key) ? { checked: '' } : {}),
        onclick: (e) => e.stopPropagation(), onchange: (e) => { if (e.target.checked) picked.add(x.key); else picked.delete(x.key); drawList(); } }) : null;
      const btn = h('button', { type: 'button', class: 'em-open', 'aria-current': sel === it.id ? 'true' : null, onclick: () => go(it.id) },
        h('span', { class: 'em-top' }, h('span', { class: 'em-who' }, it.who || 'Someone'), h('span', { class: 'em-when when' }, ago(it.date))),
        h('span', { class: 'em-subject' }, it.subject || '(no subject)', it.conv && it.conv.count > 1 ? h('span', { class: 'em-n when' }, ` ${it.conv.count}`) : null),
        it.snippet ? h('span', { class: 'em-snip when' }, it.snippet) : null,
        h('span', { class: 'em-foot' }, chip ? h('span', { class: `em-chip ${chip[1]}` }, chip[0]) : null,
          d.boxes.length > 1 && (it.conv || x) ? h('span', { class: 'em-box when' }, (it.conv || x).inbox) : null));
      return h('div', { class: `em-item${sel === it.id ? ' on' : ''}`, role: 'listitem', 'data-item': it.id, ...(x ? { 'data-draft': x.key, 'data-state': x.state } : {}) }, tick, btn);
    }) : [h('p', { class: 'when em-none' }, tab === 'needs' ? 'Nothing needs you.' : 'Nothing here.')]));
  }

  // The conversation picked: its emails, the newest open, and the reply under them.
  async function drawRead() {
    const d = kept; if (!d) return;
    if (shown === sel && readBox.isConnected) return;
    shown = sel;
    if (pane) { pane.stop(); pane = null; }
    const head = (subject, sub) => h('header', { class: 'em-head' },
      wide() ? null : h('button', { type: 'button', class: 'icon-btn em-back', 'aria-label': 'Back to the list', onclick: back }, icon(ICONS.chevron)),
      h('div', { class: 'em-head-text' }, h('h2', { class: 'em-title' }, subject || '(no subject)'), sub ? h('p', { class: 'when em-sub' }, sub) : null));
    if (!sel) { readBox.replaceChildren(h('p', { class: 'when em-pick-one' }, 'Pick an email to read it.')); return; }
    const [kind, id] = [sel.slice(0, 1), sel.slice(2)];
    const done = () => { shown = ''; if (!wide()) sel = ''; load(); };
    const editor = (key) => { pane = draftPane(key, { close: done, boxes: d.boxes, inline: true }); return h('section', { class: 'em-reply', 'aria-label': 'Your reply' }, h('h3', { class: 'em-reply-h' }, 'Draft'), pane.node); };
    if (kind !== 'c') {                         // a new email (no conversation), or one sent in the last day
      const x = d.drafts.find((y) => y.key === id);
      if (!x) { readBox.replaceChildren(head('Gone'), h('p', { class: 'when' }, 'That draft is no longer waiting.')); return; }
      readBox.replaceChildren(head(x.subject, `To ${x.to || 'nobody yet'} · from ${x.inbox}`),
        x.state === 'sent' ? h('p', { class: 'when em-sent' }, `Sent ${ago(x.sent).toLowerCase()}. It is in your Sent folder.`) : editor(x.key));
      return;
    }
    const mine = sel;
    readBox.replaceChildren(head((d.convs.find((c) => c.id === id) || {}).subject || '…'), loading('rows', 3));
    const r = await api(`/api/v2/mail/inbox/${enc(id)}`).catch(() => null);
    if (!alive || sel !== mine) return;
    if (!r || !r.ok) { const e = r ? await r.json().catch(() => ({})) : {}; readBox.replaceChildren(head('Not found'), h('p', { class: 'when' }, e.message || 'This conversation could not be read just now.')); shown = ''; return; }
    const c = await r.json();
    const msgs = c.messages || [];
    const cards = msgs.map((m, i) => {
      const last = i === msgs.length - 1;
      const body = h('div', { class: 'em-text' }, m.text || '(no text)', m.cut ? h('p', { class: 'when' }, 'The rest is in your mail app.') : null);
      return h('details', { class: `em-msg${m.mine ? ' mine' : ''}`, ...(last ? { open: '' } : {}) },
        h('summary', { class: 'em-msg-head' }, h('span', { class: 'em-msg-who' }, m.mine ? 'You' : m.from || m.address), h('span', { class: 'when em-msg-when' }, ago(m.date)),
          h('span', { class: 'when em-msg-peek' }, (m.text || '').replace(/\s+/g, ' ').slice(0, 120))),
        h('p', { class: 'when em-msg-to' }, [m.mine ? '' : m.address, m.to ? `to ${m.to}` : '', m.cc ? `cc ${m.cc}` : ''].filter(Boolean).join(' · ')),
        body, m.attachments ? h('p', { class: 'when em-att' }, `Attached: ${m.attachments === 'yes' ? 'files (open in your mail app)' : m.attachments}`) : null);
    });
    const who = d.agentName || 'your agent';
    const last = [...msgs].reverse().find((m) => !m.mine);
    let reply;
    if (c.draft) reply = editor(c.draft);
    else if (d.agent && last) {
      const how = h('input', { type: 'text', class: 'em-how', id: 'em-how', placeholder: 'What to say (optional)', maxlength: '300', autocomplete: 'off' });
      const askIt = (e) => { e.preventDefault();
        handOver(d.agent, `Draft a reply to the email from ${last.from || last.address}: "${c.subject || 'no subject'}".${how.value.trim() ? ` Say: ${how.value.trim()}` : ''}`);
        location.hash = `#/chat/${d.agent}`; };
      reply = h('form', { class: 'em-reply em-ask', onsubmit: askIt }, h('label', { class: 'em-reply-h', for: 'em-how' }, `Ask ${who} to draft a reply`),
        h('div', { class: 'em-ask-row' }, how, h('button', { type: 'submit', class: 'btn em-ask-go' }, 'Draft a reply')));
    }
    readBox.replaceChildren(...[head(c.subject, `${msgs.length} ${msgs.length === 1 ? 'email' : 'emails'} · ${c.inbox}`), h('div', { class: 'em-msgs' }, ...cards), reply].filter(Boolean));
  }

  function draw() {
    const d = kept;
    if (!d) return;
    if (!d.boxes.length) { page.replaceChildren(title(), emptyState({ icon: 'mail', heading: 'No inbox connected', action: { href: '#/settings/email', label: 'Connect one' } })); return; }
    const w = wide();
    if (w && !sel) { const first = items(d)[tab][0] || items(d).needs[0] || items(d).inbox[0]; if (first) sel = first.id; }
    const side = h('div', { class: 'em-side' }, tabsBox, bulk, listBox,
      h('a', { class: 'when em-settings', href: '#/settings/email' }, 'Inboxes and settings'));
    const want = w ? 'both' : sel ? 'read' : 'list';
    if (page.dataset.shape !== want || !listBox.isConnected && want !== 'read') {
      page.dataset.shape = want;
      page.replaceChildren(...[want === 'read' ? null : title(), h('div', { class: `em-panes ${want}` }, want === 'read' ? null : side, want === 'list' ? null : readBox)].filter(Boolean));
    }
    if (want !== 'read') drawList();
    if (want !== 'list') drawRead();
  }

  async function load() {
    clearTimeout(timer);
    const [mail, outbox, inbox] = await Promise.all(['/api/v2/mail', '/api/v2/mail/outbox', '/api/v2/mail/inbox'].map((u) => getJSON(u).catch(() => null)));
    if (!alive) return;
    if (!mail) { if (!kept) page.replaceChildren(title(), h('div', { class: 'notice' }, 'Your email could not be read just now.')); again(30000); return; }
    kept = { boxes: mail.mailboxes || [], agent: mail.agent || '', agentName: mail.agent_name || '',
      drafts: (outbox && outbox.drafts) || (kept ? kept.drafts : []), convs: (inbox && inbox.conversations) || (kept ? kept.convs : []) };
    draw();
    said = '';
    const drafts = kept.drafts;
    const due = drafts.filter((x) => x.state === 'waiting' && x.due).map((x) => x.due * 1000 - Date.now());
    again(drafts.some((x) => x.state === 'sending') ? 2500 : due.length ? Math.max(1500, Math.min(30000, Math.min(...due) + 1500)) : 60000);
  }
  const mq = matchMedia(WIDE); const onShape = () => { shown = ''; draw(); };
  mq.addEventListener('change', onShape);
  if (kept) draw();
  load();
  return () => { alive = false; clearTimeout(timer); mq.removeEventListener('change', onShape); if (pane) pane.stop(); };
}
