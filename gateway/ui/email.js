// Email (9 Dec, Beta): your mail as a mail page. A list of conversations on the left (Needs you: drafts to send and
// emails that may need an answer; Inbox: the last two weeks), the one you pick on the right: every email of it as it
// reads, and under it the reply your agent drafted, to change, discard or send right there, or a way to ask your
// agent for one. On a phone the list and the conversation are two screens. Nothing is sent from here (11 Dec: no
// mailbox sends from Logos, so the ticks and "Send ticked" went): a draft opens in the mail app. Drafts has every draft
// that waits; Refresh copies the mailboxes again now; Mark as read marks the conversation read in the mailbox too.
// Read as you, from the mail service's copy of your own mailboxes (GET /api/v2/mail/inbox, …/inbox/{id}); nobody
// else's screen can ask. The inboxes themselves stay in Settings › Email. Other kinds of messages can join the list.
import { h, api, getJSON, loading, when, emptyState, icon, ICONS } from './util.js';
import { draftPane, clock } from './mail-outbox.js';
import { handOver } from './home.js';

const WIDE = '(min-width: 900px)';
const ago = (iso) => { const t = Date.parse(iso); return Number.isFinite(t) ? when(t / 1000) : ''; };
// ── an email as it was designed (9 Dec) ──────────────────────────────────────────────────────
// A designed email (a newsletter, a ticket) as text lost its layout, pictures and buttons. Its own HTML is asked for
// when it is opened (GET /api/v2/mail/inbox/{id}/html: read from the mailbox then, not kept) and shown in a frame
// that runs no script (sandbox without allow-scripts) and loads nothing from outside (its own Content-Security-Policy:
// no default source; pictures only when they came inside the email). "Show pictures" draws it again with pictures
// from outside allowed: that tells the sender it was opened, so it is the person's choice, each time. Links open in a
// new tab. "Plain text" goes back to the words.
const FRAME_CSS = 'html{background:#fff;color:#111;font:15px/1.5 system-ui,sans-serif}body{margin:0;padding:12px;overflow-wrap:anywhere}img{max-width:100%;height:auto}table{max-width:100%}a{color:#1a54c4}';
// Pictures off (12 Dec): a picture that was not allowed would draw the browser's broken-image glyph and its alt text. It is
// hidden instead (its space kept); a picture that came inside the email (data:) still shows.
const BLOCKED_CSS = 'img:not([src^="data:"]){visibility:hidden}';
const frameDoc = (html, pictures) => `<!doctype html><html><head><meta charset="utf-8">`
  + `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:${pictures ? ' https:' : ''}; font-src 'none'; form-action 'none'">`
  + `<base target="_blank"><style>${FRAME_CSS}${pictures ? '' : BLOCKED_CSS}</style></head><body>${html}</body></html>`;
async function designed(m, card, body, more, still) {
  const d = await getJSON(`/api/v2/mail/inbox/${enc(m.id)}/html`).catch(() => null);
  if (!d || !d.designed || !d.html || !still() || !card.isConnected) return;
  // A reply that carries the emails before it (m.whole: its text with them) opens as its own words, "Show quoted text"
  // under them (10 Dec: one line from the sender stood over a whole quoted order confirmation); "As designed" is a press.
  let pictures = !!d.always, plain = !!m.whole, always = !!d.always;
  const frame = h('iframe', { class: 'em-frame', sandbox: 'allow-same-origin allow-popups allow-popups-to-escape-sandbox', title: `Email from ${m.from || m.address}`, referrerpolicy: 'no-referrer' });
  const fit = () => { try {
    const doc = frame.contentDocument; if (!doc || !doc.body) return;
    doc.body.style.zoom = ''; const wide = doc.documentElement.scrollWidth, room = frame.clientWidth;
    if (wide > room + 1 && room > 0) doc.body.style.zoom = String(Math.max(0.4, room / wide));
    frame.style.height = `${Math.min(6000, doc.documentElement.scrollHeight + 2)}px`;
  } catch (e) { /* not ready */ } };
  frame.addEventListener('load', () => { fit(); setTimeout(fit, 400); setTimeout(fit, 1500); });
  const picBtn = h('button', { type: 'button', class: 'em-pill' }, 'Show pictures');
  const textBtn = h('button', { type: 'button', class: 'em-pill' }, 'Plain text');
  // Always for this sender (9 Dec): kept in Logos for this person, by the sender's address; taken back in one press.
  const alwaysBtn = h('button', { type: 'button', class: 'em-pill em-pics-always' }, '');
  alwaysBtn.onclick = async () => {
    const want = !always;
    const r = await api(`/api/v2/mail/inbox/${enc(m.id)}/pictures`, { method: 'POST', body: { on: want } }).then((x) => (x.ok ? x.json() : null)).catch(() => null);
    if (!r || r.always !== want) return;
    always = want; if (want) pictures = true; draw();
  };
  const bar = h('p', { class: 'when em-frame-bar' });       // separate pills that wrap whole: no " · " to be left on a line of its own
  const draw = () => {
    alwaysBtn.textContent = always ? 'Stop always showing them' : `Always from ${m.address || 'this sender'}`;
    const pics = plain || !d.pictures ? [] : pictures ? [alwaysBtn] : [picBtn];
    bar.replaceChildren(...pics, textBtn);
    textBtn.textContent = plain ? 'As designed' : 'Plain text';
    frame.hidden = plain; body.hidden = !plain; if (more) more.hidden = !plain;
    if (!plain) frame.srcdoc = frameDoc(d.html, pictures);
  };
  picBtn.onclick = () => { pictures = true; draw(); };
  textBtn.onclick = () => { plain = !plain; draw(); };
  body.before(bar, frame);
  draw();
}

const enc = encodeURIComponent;
// What was read last, kept while the page is open in this window: coming back to the list shows it at once.
// The view chosen ('' until one is: then Needs you when something does, else the Inbox; 9 Dec).
let kept = null, chosen = '';
// An email's text with its links to press (http and https only; opened in a new tab, telling the site nothing).
function linked(text) {
  const out = []; let at = 0;
  for (const m of String(text || '').matchAll(/https?:\/\/[^\s<>"')\]]+/g)) {
    const url = m[0].replace(/[.,;:!?]+$/, '');
    out.push(text.slice(at, m.index), h('a', { href: url, target: '_blank', rel: 'noopener noreferrer' }, url));
    at = m.index + url.length;
  }
  out.push(text.slice(at));
  return out;
}
const title = () => h('h1', {}, 'Email', h('span', { class: 'beta-tag' }, 'Beta'));

export function emailView(root, rest) {
  let alive = true, timer = null, pane = null, shown = null, toDraft = false;
  let sel = '', query = '', found = null, seeking = null, auto = false;
  try { sel = rest && rest[0] && rest[1] ? `${rest[0]}/${decodeURIComponent(rest[1])}` : ''; } catch (e) { sel = ''; }
  const wide = () => matchMedia(WIDE).matches;
  const tabOf = (all) => (chosen && (chosen !== 'sent' || all.sent.length) ? chosen : all.needs.length ? 'needs' : 'inbox');
  const listBox = h('div', { class: 'em-list', role: 'list' });
  const readBox = h('section', { class: 'em-read', 'aria-label': 'Conversation' });
  const tabsBox = h('div', { class: 'em-tabs', role: 'tablist', 'aria-label': 'Which emails' });
  const searchIn = h('input', { type: 'search', class: 'em-search-in', placeholder: 'Search your email', 'aria-label': 'Search your email', autocomplete: 'off', enterkeyhint: 'search' });
  searchIn.addEventListener('input', () => {
    query = searchIn.value.trim(); clearTimeout(seeking);
    if (!query) { found = null; drawList(); return; }
    seeking = setTimeout(async () => {
      const q = query;
      const out = await getJSON(`/api/v2/mail/search?q=${enc(q)}`).catch(() => null);
      if (!alive || q !== query) return;
      found = (out && out.conversations) || []; drawList();
    }, 300);
  });
  // 10 Dec: on a phone New email is a pencil, so the search has the row; the inboxes and settings are the cog beside
  // it (the link stood under the list like one more email).
  const newBtn = h('button', { type: 'button', class: 'btn small em-new', 'aria-label': 'New email', title: 'New email', onclick: () => go('n/new') },
    icon(ICONS.pencil), h('span', { class: 'em-new-word' }, 'New email'));
  // Refresh (11 Dec): the mailboxes are copied again now (they are every few minutes anyway), then the list is drawn.
  const refreshBtn = h('button', { type: 'button', class: 'icon-btn em-refresh', 'aria-label': 'Refresh', title: 'Refresh', onclick: async () => {
    if (refreshBtn.disabled) return;
    refreshBtn.disabled = true; refreshBtn.classList.add('going');
    const r = await api('/api/v2/mail/refresh', { method: 'POST' }).catch(() => null);
    const out = r && r.ok ? await r.json().catch(() => null) : null;
    if (!alive) return;
    refreshBtn.title = out && out.ok ? 'Refresh' : `Could not be refreshed just now${out && (out.failed || []).length ? `: ${out.failed.join(', ')}` : ''}`;
    refreshBtn.classList.toggle('bad', !(out && out.ok));
    shown = null; await load();
    refreshBtn.disabled = false; refreshBtn.classList.remove('going');
  } }, icon(ICONS.refresh));
  const top = h('div', { class: 'em-search' }, searchIn, newBtn, refreshBtn,
    h('a', { class: 'icon-btn em-settings', href: '#/settings/email', 'aria-label': 'Inboxes and settings', title: 'Inboxes and settings' }, icon(ICONS.gear)));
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
    const needs = [...open.filter((x) => !x.answered).map(row), ...convs.filter((c) => c.suggestion !== 'no' && !withDraft.has(c.draft)).map(plain)];
    const inbox = convs.map((c) => { const x = c.draft && open.find((y) => y.key === c.draft); return x ? row(x) : plain(c); });
    const sent = drafts.filter((x) => x.state === 'sent').map((x) => ({ id: `s/${x.key}`, draft: x, conv: null, who: `To ${x.to || ''}`, subject: x.subject, date: x.sent, snippet: '' }));
    return { needs, inbox, sent, drafts: open.map(row) };      // Drafts (11 Dec): every draft that waits, in one place
  }

  function go(id) {
    sel = id; auto = false;
    try { history[wide() ? 'replaceState' : 'pushState'](history.state, '', `#/email/${id.slice(0, 1)}/${enc(id.slice(2))}`); } catch (e) { /* stays */ }
    draw();
  }
  function back() { sel = ''; try { history.replaceState(history.state, '', '#/email'); } catch (e) { /* stays */ } shown = null; draw(); load(); }   // and read again: what was done in the conversation shows in the list

  function drawList() {
    const d = kept; if (!d) return;
    const all = items(d);
    const parts = [['inbox', 'Inbox', 0], ['needs', 'Needs you', all.needs.length], ['drafts', 'Drafts', all.drafts.length], ['sent', 'Sent', 0]].filter(([id]) => id !== 'sent' || all.sent.length);
    const tab = tabOf(all);
    tabsBox.replaceChildren(...parts.map(([id, name, n]) => h('button', { type: 'button', role: 'tab', class: 'em-tab', 'data-tab': id, 'aria-selected': String(tab === id),
      onclick: () => { chosen = id; if (wide()) { sel = ''; shown = null; draw(); } else drawList(); } }, name, n ? h('span', { class: 'em-count' }, String(n)) : null)));
    const plainRow = (c) => ({ id: `c/${c.id}`, draft: null, conv: c, who: c.from, subject: c.subject, date: c.date, snippet: c.snippet });
    const list = query ? (found || []).map(plainRow) : all[tab];
    tabsBox.hidden = !!query;
    listBox.replaceChildren(...(list.length ? list.map((it) => {
      const x = it.draft;
      const chip = !x ? (it.conv.suggestion === 'failed' ? ['Not delivered', 'bad'] : it.conv.suggestion === 'reply' ? ['Needs a reply', 'need'] : it.conv.suggestion === 'maybe' ? ['May need a reply', 'maybe'] : it.conv.set_aside ? ['No reply needed', 'done'] : null)
        : x.state === 'sent' ? [`Sent ${ago(x.sent).toLowerCase()}`, 'done'] : x.state === 'waiting' ? [x.due ? `Sending at ${clock(x.due)}` : 'Sending…', 'wait'] : x.state === 'sending' ? ['Sending…', 'wait']
          : x.state === 'failed' ? ['Not sent', 'bad'] : x.answered ? ['You replied since', 'done'] : [x.new_email ? 'New email ready' : 'Draft ready', 'draft'];
      const btn = h('button', { type: 'button', class: 'em-open', 'aria-current': sel === it.id ? 'true' : null, onclick: () => go(it.id) },
        h('span', { class: 'em-top' }, h('span', { class: 'em-who' }, it.conv && it.conv.unread ? h('span', { class: 'em-dot', role: 'img', 'aria-label': 'Unread' }) : null, it.who || 'Someone'), h('span', { class: 'em-when when' }, ago(it.date))),
        h('span', { class: 'em-subject' }, it.subject || '(no subject)', it.conv && it.conv.count > 1 ? h('span', { class: 'em-n when' }, ` ${it.conv.count}`) : null),
        it.snippet ? h('span', { class: 'em-snip when' }, it.snippet) : null);
      // Dismiss (10 Dec), an × on the label itself (14 Dec: "a tick is more done than dismiss"): it takes back Logos's
      // suggestion ("Needs a reply"), not the email, and it is kept without opening it; the Inbox then says no reply needed.
      const dismissable = !x && ['reply', 'maybe', 'failed'].includes(it.conv.suggestion);
      const dismiss = dismissable ? h('button', { type: 'button', class: 'em-dismiss',
        'aria-label': `${chip[0]}: remove, no reply needed (${it.subject || 'no subject'})`, title: 'Remove: no reply needed',
        onclick: async (e) => { const b = e.currentTarget; b.disabled = true;
          const rr = await api(`/api/v2/mail/inbox/${enc(it.conv.id)}/needs`, { method: 'POST', body: { needs: false } }).catch(() => null);
          if (!rr || !rr.ok) { b.disabled = false; return; }
          shown = null; load(); } }, '\u00d7') : null;
      // The label and the inbox under the email, beside its open button (a button cannot hold the label's ×); a click on
      // the rest of that line opens the email as the lines above do.
      const box = d.boxes.length > 1 && (it.conv || x) ? h('span', { class: 'em-box when' }, (it.conv || x).inbox) : null;
      const foot = chip || box ? h('div', { class: 'em-foot', onclick: (e) => { if (!e.target.closest('button')) go(it.id); } },
        chip ? h('span', { class: `em-chip ${chip[1]}${dismiss ? ' has-x' : ''}` }, h('span', {}, chip[0]), dismiss) : null, box) : null;
      return h('div', { class: `em-item${sel === it.id ? ' on' : ''}${it.conv && it.conv.unread ? ' unread' : ''}`, role: 'listitem', 'data-item': it.id, ...(x ? { 'data-draft': x.key, 'data-state': x.state } : {}) }, h('div', { class: 'em-main' }, btn, foot));
    }) : [h('p', { class: 'when em-none', role: 'status' }, query ? (found ? 'Nothing found.' : 'Searching…') : tab === 'needs' ? 'Nothing needs you.' : tab === 'drafts' ? 'No drafts.' : 'Nothing here.')]));
  }

  // A draft you write yourself: saved in your Drafts, then shown in the same editor, where Send is.
  async function write(body, msg, btn) {
    btn.disabled = true; msg.textContent = 'Saving…';
    const r = await api('/api/v2/mail/outbox', { method: 'POST', body }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    if (!alive) return;
    if (!r || !r.ok || !out.key) { btn.disabled = false; msg.textContent = out.message || 'That did not work.'; return; }
    shown = null; if (!body.id) sel = `d/${out.key}`;
    toDraft = true;                           // the draft just made is at the foot of a long conversation: go to it
    await load();
  }
  function compose(d) {
    const can = d.boxes.filter((b) => b.can_draft);
    if (!can.length) return h('p', { class: 'when' }, 'Your inbox was connected for reading only. ', h('a', { href: '#/settings/email' }, 'Reconnect it'), ' to write from Logos.');
    const from = h('select', { id: 'em-from', class: 'em-field' }, ...can.map((b) => h('option', { value: b.address }, b.address)));
    const f = (id, label, attrs = {}) => { const input = h('input', { type: 'text', id, class: 'em-field', autocomplete: 'off', ...attrs }); return [h('label', { class: 'when', for: id }, label), input]; };
    const [toL, to] = f('em-to', 'To', { inputmode: 'email', autocapitalize: 'off', spellcheck: 'false' });
    const [ccL, cc] = f('em-cc', 'Cc', { inputmode: 'email', autocapitalize: 'off', spellcheck: 'false' });
    const [suL, subject] = f('em-subject', 'Subject', { maxlength: '300' });
    const text = h('textarea', { id: 'em-text', class: 'em-field', rows: '10', spellcheck: 'true', 'aria-label': 'Your email' });
    const msg = h('p', { class: 'when em-msg-line', role: 'status' });
    const save = h('button', { type: 'submit', class: 'btn em-save' }, 'Save draft');
    // Cc waits behind its button, beside To (11 Dec): pressed, its line comes under To.
    ccL.hidden = cc.hidden = true;
    const ccBtn = h('button', { type: 'button', class: 'btn quiet small em-cc-btn', 'aria-expanded': 'false', 'aria-controls': 'em-cc', onclick: () => {
      ccL.hidden = cc.hidden = false; ccBtn.hidden = true; ccBtn.setAttribute('aria-expanded', 'true'); cc.focus(); } }, 'Cc');
    return h('form', { class: 'em-reply em-compose', onsubmit: (e) => { e.preventDefault(); write({ to: to.value, cc: cc.value, subject: subject.value, text: text.value, inbox: from.value }, msg, save); } },
      h('div', { class: 'em-fields' }, ...(can.length > 1 ? [h('label', { class: 'when', for: 'em-from' }, 'From'), from] : []), toL, h('span', { class: 'em-to-row' }, to, ccBtn), ccL, cc, suL, subject), text,
      h('div', { class: 'em-compose-foot' }, msg, save));
  }

  // The conversation picked: its emails, the newest open, and the reply under them.
  async function drawRead() {
    const d = kept; if (!d) return;
    if (shown === sel && readBox.isConnected) return;
    shown = sel;
    if (pane) { pane.stop(); pane = null; }
    readBox.classList.remove('conv');
    // The subject has the row to itself, two lines at most, without its "RE:"s (10 Dec: beside its button it ran to six
    // lines on a phone and broke a number in two); on a phone the button beside it is an icon.
    const bare = (t) => String(t || '').replace(/^(\s*(re|fw|fwd)\s*:\s*)+/i, '');
    const head = (subject, sub, ...tools) => h('header', { class: 'em-head' },
      wide() ? null : h('button', { type: 'button', class: 'icon-btn em-back', 'aria-label': 'Back to the list', onclick: back }, icon(ICONS.chevron)),
      h('div', { class: 'em-head-text' }, h('h2', { class: 'em-title', title: subject || null }, bare(subject) || '(no subject)'), sub ? h('p', { class: 'when em-sub' }, sub) : null,
        ...tools.filter(isLabel)),
      ...tools.filter((t) => t && !isLabel(t)));
    // On a phone the suggestion's label with its × (14 Dec) goes under the subject, which keeps the row's width.
    function isLabel(t) { return !!t && t.classList.contains('em-needs-no') && t.classList.contains('icon-btn'); }
    if (!sel) { readBox.replaceChildren(h('p', { class: 'when em-pick-one' }, query || items(d)[tabOf(items(d))].length ? 'Pick an email to read it.' : '')); return; }
    if (sel === 'n/new') { readBox.replaceChildren(head('New email'), compose(d)); return; }
    const [kind, id] = [sel.slice(0, 1), sel.slice(2)];
    const done = () => { shown = null; if (!wide()) sel = ''; load(); };
    const editor = (key) => { pane = draftPane(key, { close: done, boxes: d.boxes, inline: true }); return h('section', { class: 'em-reply', 'aria-label': 'Your reply' }, h('h3', { class: 'em-reply-h' }, 'Draft'), pane.node); };
    if (kind !== 'c') {                         // a new email (no conversation), or one sent in the last day
      const x = d.drafts.find((y) => y.key === id);
      if (!x) { readBox.replaceChildren(head('Gone'), h('p', { class: 'when' }, 'That draft is no longer waiting.')); return; }
      readBox.replaceChildren(head(x.subject, `To ${x.to || 'nobody yet'} · from ${x.inbox}`),
        x.state === 'sent' ? h('p', { class: 'when em-sent' }, `Sent ${ago(x.sent).toLowerCase()}. It is in your Sent folder.`) : editor(x.key));
      return;
    }
    const mine = sel;
    const who = d.agentName || 'your agent';
    readBox.replaceChildren(head((d.convs.find((c) => c.id === id) || {}).subject || '…'), loading('rows', 3));
    const r = await api(`/api/v2/mail/inbox/${enc(id)}`).catch(() => null);
    if (!alive || sel !== mine) return;
    if (!r || !r.ok) { const e = r ? await r.json().catch(() => ({})) : {}; readBox.replaceChildren(head('Not found'), h('p', { class: 'when' }, e.message || 'This conversation could not be read just now.')); shown = null; return; }
    const c = await r.json();
    const msgs = c.messages || [];
    const cards = msgs.map((m, i) => {
      const last = i === msgs.length - 1;
      const body = h('div', { class: 'em-text' }, ...linked(m.text || '(no text)'), m.cut ? h('p', { class: 'when' }, 'The rest is in your mail app.') : null);
      const more = m.whole ? h('button', { type: 'button', class: 'btn quiet small em-whole', 'aria-expanded': 'false', onclick: (e) => {
        const open = e.currentTarget.getAttribute('aria-expanded') !== 'true';
        e.currentTarget.setAttribute('aria-expanded', String(open)); e.currentTarget.textContent = open ? 'Hide quoted text' : 'Show quoted text';
        body.replaceChildren(...linked(open ? m.whole : m.text));
      } }, 'Show quoted text') : null;
      const card = h('details', { class: `em-msg${m.mine ? ' mine' : ''}${m.bounce ? ' bounce' : ''}`, ...(last ? { open: '' } : {}) },
        h('summary', { class: 'em-msg-head' }, h('span', { class: 'em-msg-who', onclick: (e) => { const k = e.currentTarget.closest('.em-msg');
          if (!wide() && k.open && k.querySelector('.em-addr')) { e.preventDefault(); k.classList.toggle('show-addr'); } } }, m.mine ? 'You' : m.bounce ? 'Not delivered' : m.from || m.address), h('span', { class: 'when em-msg-when' }, ago(m.date)),
          h('span', { class: 'when em-msg-peek' }, (m.text || '').replace(/\s+/g, ' ').slice(0, 120))),
        // 9 Dec: "to <your own address>" on every email sent to you alone said nothing; only who else got it is named.
        (() => { const me = String(c.inbox || '').toLowerCase(), toMe = !m.mine && !m.cc && String(m.to || '').trim().toLowerCase() === me;
          // On a phone (10 Dec) the sender's address waits behind a press on the name; who else got it still shows.
          const addr = m.mine || m.address === m.from ? '' : m.address, rest = [m.to && !toMe ? `to ${m.to}` : '', m.cc ? `cc ${m.cc}` : ''].filter(Boolean).join(' · ');
          // On a phone (12 Dec) who else got it is "to me, +2" until pressed; the whole to/cc list is behind that press.
          const names = (t) => String(t || '').split(',').map((x) => x.trim()).filter(Boolean);
          const all = [...names(m.to), ...names(m.cc)], first = all[0] || '';
          const shortName = /@/.test(first) && first.replace(/<.*$/, '').trim().length < first.length && first.replace(/<.*$/, '').replace(/["']/g, '').trim() ? first.replace(/<.*$/, '').replace(/["']/g, '').trim() : first;
          const sumText = `to ${first.toLowerCase().includes(me) && me ? 'me' : shortName}${all.length > 1 ? `, +${all.length - 1}` : ''}`;
          const full = h('span', { class: 'em-rest', onclick: (e) => { const p = e.currentTarget.parentNode; p.classList.remove('open-to'); p.querySelector('.em-to-sum')?.setAttribute('aria-expanded', 'false'); } }, rest);
          const sum = rest && all.length ? h('button', { type: 'button', class: 'em-to-sum', 'aria-expanded': 'false', onclick: (e) => { e.stopPropagation(); e.currentTarget.parentNode.classList.add('open-to'); e.currentTarget.setAttribute('aria-expanded', 'true'); } }, sumText) : null;
          return addr || rest ? h('p', { class: `when em-msg-to${rest ? '' : ' only-addr'}` }, addr ? h('span', { class: 'em-addr' }, rest ? `${addr} · ` : addr) : null, sum, rest ? full : null) : null; })(),
        body, more, m.attachments ? h('p', { class: 'when em-att' }, m.attachments === 'yes' ? 'Attached files' : `Attached: ${m.attachments}`) : null);
      // The files sent with it (9 Dec): listed when the email is first open, each read from the mailbox when pressed.
      const files = async () => {
        const at = card.querySelector('.em-att'); if (!at || at.dataset.asked) return; at.dataset.asked = '1';
        const f = await getJSON(`/api/v2/mail/inbox/${enc(m.id)}/files`).catch(() => null);
        if (!f || !Array.isArray(f.files) || !f.files.length || !at.isConnected) return;
        const size = (n) => (n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);
        at.replaceWith(h('ul', { class: 'em-files', 'aria-label': 'Attached files' }, ...f.files.map((x) => h('li', {},
          h('a', { class: 'em-file', href: `/api/v2/mail/inbox/${enc(m.id)}/files/${x.n}`, download: x.name },
            h('span', { class: 'em-file-name' }, x.name), h('span', { class: 'when' }, size(x.size)))))));
      };
      // As it was designed (9 Dec): asked for when the email is first open; an email of words only keeps its text.
      const design = () => { if (!m.mine && !card.dataset.asked) { card.dataset.asked = '1'; designed(m, card, body, more, () => alive && sel === mine); } };
      if (last) { design(); files(); } else card.addEventListener('toggle', () => { if (card.open) { design(); files(); } });
      return card;
    });
    const last = [...msgs].reverse().find((m) => !m.mine && !m.bounce);          // never the mail system's "not delivered" note
    let reply;
    // Others on the email (10 Dec): the reply goes to all of them unless the switch is turned off; an email to you
    // alone has no switch.
    const addrs = (t) => String(t || '').split(/[,;]/).map((x) => x.trim().toLowerCase()).filter((x) => x.includes('@'));
    const others = last ? [...new Set([...addrs(last.to), ...addrs(last.cc)])].filter((a) => a !== String(c.inbox || '').toLowerCase() && a !== String(last.address || '').toLowerCase()) : [];
    let toAll = others.length > 0;
    const allBtn = others.length ? h('button', { type: 'button', class: 'em-all', role: 'switch', 'aria-checked': 'true', title: others.join(', '),
      onclick: (e) => { toAll = !toAll; e.currentTarget.setAttribute('aria-checked', String(toAll)); } },
      h('span', { class: 'em-all-knob', 'aria-hidden': 'true' }), `Reply all (${others.length + 1})`) : null;
    const own = () => {
      const text = h('textarea', { class: 'em-field em-own-text', rows: '6', spellcheck: 'true', 'aria-label': 'Your reply' });
      const msg = h('p', { class: 'when em-msg-line', role: 'status' });
      const save = h('button', { type: 'submit', class: 'btn em-save' }, 'Save draft');
      return h('form', { class: 'em-own', onsubmit: (e) => { e.preventDefault(); write({ id: c.id, text: text.value, ...(others.length ? { reply_all: toAll } : {}) }, msg, save); } }, text, h('div', { class: 'em-compose-foot' }, msg, save));
    };
    // Write it yourself: a button of words, or on a phone with an agent to ask, a pencil in the one row of the bar.
    const phone = !wide(), inRow = phone && d.agent && !c.draft;
    const ownBtn = c.can_write && last ? h('button', { type: 'button', class: inRow ? 'icon-btn em-own-go' : 'btn quiet em-own-go', ...(inRow ? { 'aria-label': 'Write it yourself', title: 'Write it yourself' } : {}),
      onclick: (e) => { const f = own(), bar = e.currentTarget.closest('.em-reply'), acts = e.currentTarget.closest('.em-acts'); bar?.classList.add('writing');
        if (inRow && bar) bar.append(f); else if (acts) { e.currentTarget.hidden = true; acts.after(f); } else e.currentTarget.replaceWith(f);
        f.querySelector('textarea').focus(); } }, inRow ? icon(ICONS.pencil) : 'Write it yourself') : null;
    // Logos thinks it needs a reply and you say it does not, or the other way back (9 Dec: "you can't unmark
    // emails"). Kept in Logos only; a later email in the conversation is weighed afresh.
    const row = d.convs.find((x) => x.id === id) || {};
    const flag = async (needs, btn) => {
      btn.disabled = true;
      const rr = await api(`/api/v2/mail/inbox/${enc(id)}/needs`, { method: 'POST', body: { needs } }).catch(() => null);
      if (!rr || !rr.ok) { btn.disabled = false; if (btn.classList.contains('icon-btn')) btn.title = 'Not saved: try again'; else btn.textContent = 'Not saved: try again'; return; }
      // On a phone, dismissing goes back to the list, where the email is gone from Needs you (11 Dec: it stayed open
      // with the tick turned into an envelope, which read as "nothing happened" and was pressed again, undoing it).
      if (phone && !needs) { sel = ''; try { history.replaceState(history.state, '', '#/email'); } catch (e) { /* stays */ } }
      shown = null; load();
    };
    // "Dismiss" (10 Dec): "No reply needed" read as what the email was, not as something to press.
    // On a phone it is an icon beside the subject (10 Dec: in the bar it was half of what stood between you and the email).
    const needs = (back, words, label) => h('button', { type: 'button', class: `${phone ? 'icon-btn' : 'btn quiet small'} em-needs ${back ? 'em-needs-back' : 'em-needs-no'}`,
      ...(phone ? { 'aria-label': back ? words : `${row.suggestion === 'failed' ? 'Not delivered' : row.suggestion === 'maybe' ? 'May need a reply' : 'Needs a reply'}: remove, no reply needed` } : {}), title: label, onclick: (e) => flag(back, e.currentTarget) }, phone ? (back ? h('span', { class: 'em-needs-word' }, 'Needs a reply')
        // 14 Dec: the label with its ×, as in the list (a tick read as "done", not "not needed").
        : h('span', { class: `em-chip ${row.suggestion === 'failed' ? 'bad' : row.suggestion === 'maybe' ? 'maybe' : 'need'} has-x` },
          h('span', {}, row.suggestion === 'failed' ? 'Not delivered' : row.suggestion === 'maybe' ? 'May need a reply' : 'Needs a reply'), h('span', { class: 'em-x', 'aria-hidden': 'true' }, '\u00d7'))) : words);
    // "No reply needed" is the third way to answer (16 Dec: with Draft a reply and Write it yourself, in place of a small
    // Dismiss beside the subject): a button of words in the reply bar. Beside the subject only the way back stays.
    const canDismiss = ['reply', 'maybe', 'failed'].includes(row.suggestion) && !c.draft;
    const noBtn = () => h('button', { type: 'button', class: 'btn quiet em-needs em-needs-no em-no-reply', onclick: (e) => flag(false, e.currentTarget) }, 'No reply needed');
    let noReply = canDismiss ? noBtn() : null;
    const needTool = row.set_aside ? needs(true, 'Mark as needing a reply', 'Mark as needing a reply') : null;
    // Mark as read (11 Dec): read in the mailbox too, so the mail app agrees. There only while it is unread.
    const readBtn = row.unread ? h('button', { type: 'button', class: `${phone ? 'icon-btn' : 'btn quiet small'} em-mark-read`, ...(phone ? { 'aria-label': 'Mark as read' } : {}), title: 'Mark as read (in your mailbox too)',
      onclick: async (e) => { const b = e.currentTarget; b.disabled = true;
        const rr = await api(`/api/v2/mail/inbox/${enc(id)}/read`, { method: 'POST' }).catch(() => null);
        if (!rr || !rr.ok) { const er = rr ? await rr.json().catch(() => ({})) : {}; b.disabled = false; b.title = er.message || 'Not marked: try again'; if (!phone) b.textContent = 'Not marked: try again'; return; }
        row.unread = false; b.remove(); drawList(); window.dispatchEvent(new CustomEvent('logos:notify-changed')); } }, phone ? icon(ICONS.eye) : 'Mark as read') : null;
    // On a phone (10 Dec: the reply was a long scroll under the email) the ways to answer are one row that stays at the
    // foot of the screen: what to say, the pencil to write it yourself, Draft.
    const more = inRow ? null : ownBtn;
    if (c.draft) reply = editor(c.draft);
    // Not delivered (10 Dec): what was sent came back. Send again makes the same email a draft, to look over and send.
    else if (c.failed && c.can_write) {
      const f = c.failed, msg = h('p', { class: 'when em-msg-line', role: 'status' });
      const again = h('button', { type: 'button', class: 'btn em-again', onclick: () => write(f.reply_to
        ? { id: f.reply_to, text: f.text, ...(f.cc ? { reply_all: true } : {}) } : { to: f.to, cc: f.cc, subject: f.subject, text: f.text, inbox: c.inbox }, msg, again) }, 'Send again');
      reply = h('div', { class: 'em-reply em-ask em-failed' }, h('p', { class: 'em-failed-what' }, `Not delivered to ${f.to || 'them'}`), again, ownBtn, noReply, msg);      // or write something else
      noReply = null;

    }
    else if (!(d.agent && last)) { reply = more || noReply ? h('div', { class: 'em-reply em-ask' }, allBtn, h('div', { class: 'em-acts' }, more, noReply)) : null; noReply = null; }
    else {
      const how = h('input', { type: 'text', class: 'em-how', id: 'em-how', placeholder: phone ? `What should ${who} say?` : `What should ${who} say? (optional)`, maxlength: '300', autocomplete: 'off',
        'aria-label': `Ask ${who} to draft a reply: what to say` });
      const askIt = (e) => { e.preventDefault();
        handOver(d.agent, `Draft a reply to the email from ${last.from || last.address}: "${c.subject || 'no subject'}".${others.length ? (toAll ? ' Reply to everyone on it (reply all).' : ' Reply to the sender only, not the others on it.') : ''}${how.value.trim() ? ` Say: ${how.value.trim()}` : ''}`);
        location.hash = `#/chat/${d.agent}`; };
      // A computer: what to say, then the three ways to answer in one row. A phone: the box, the pencil and Draft in one row.
      const draftBtn = h('button', { type: 'submit', class: 'btn em-ask-go', form: 'em-ask-form', ...(phone ? { 'aria-label': 'Draft a reply' } : {}) }, phone ? 'Draft' : 'Draft a reply');
      const askRow = h('form', { class: 'em-ask-row', id: 'em-ask-form', onsubmit: askIt }, how, inRow ? ownBtn : null, phone ? draftBtn : null);
      reply = h('div', { class: 'em-reply em-ask' }, allBtn, askRow, phone ? null : h('div', { class: 'em-acts' }, draftBtn, more, noReply));
      // On a phone (12 Dec) the answer is one Reply button at the foot; it opens the switch, the box, the pencil and Draft,
      // and the same button closes them. A fresh screen (back, or a draft made) starts closed again.
      if (phone) {
        const bodyBox = h('div', { class: 'em-ask-body', id: 'em-ask-body', hidden: '' }, ...[allBtn, askRow, more].filter(Boolean));
        const toggle = h('button', { type: 'button', class: 'btn em-reply-open', 'aria-expanded': 'false', 'aria-controls': 'em-ask-body', onclick: () => {
          const on = bodyBox.hidden; bodyBox.hidden = !on; reply.classList.toggle('open', on);
          toggle.setAttribute('aria-expanded', String(on)); toggle.textContent = on ? 'Close' : 'Reply'; if (on) how.focus(); } }, 'Reply');
        reply.replaceChildren(h('div', { class: 'em-foot-acts' }, toggle, noReply), bodyBox);
      }
      noReply = null;
    }
    // Nothing to answer with (no agent, no writing) or a draft is open: the button still has a place, by itself.
    if (noReply && !reply) reply = h('div', { class: 'em-reply em-ask' }, h('div', { class: 'em-acts' }, noReply));
    // On a phone (10 Dec: four folded emails filled the screen and the one opened was cut off) the earlier emails are
    // one row until pressed, so the newest starts under the subject.
    const earlier = phone && cards.length > 1 ? h('button', { type: 'button', class: 'em-earlier', 'aria-expanded': 'false', onclick: (e) => {
      const b = e.currentTarget, at = cards[cards.length - 1].getBoundingClientRect().top;
      b.setAttribute('aria-expanded', 'true'); b.hidden = true; cards.slice(0, -1).forEach((k) => { k.hidden = false; });
      scrollBy(0, cards[cards.length - 1].getBoundingClientRect().top - at);       // the email being read stays where it was
    } }, `${cards.length - 1} earlier email${cards.length > 2 ? 's' : ''}`) : null;
    if (earlier) cards.slice(0, -1).forEach((k) => { k.hidden = true; });
    const scroller = h('div', { class: 'em-msgs' }, earlier, ...cards);
    if (reply) reply.classList.add('docked');
    readBox.classList.add('conv');
    // Under the subject: how many emails when there are several, and which inbox when there is more than one.
    const sub = [msgs.length > 1 && !phone ? `${msgs.length} emails` : '', d.boxes.length > 1 ? c.inbox : ''].filter(Boolean).join(' · ');
    readBox.replaceChildren(...[head(c.subject, sub, readBtn, needTool), scroller, reply].filter(Boolean));
    if (toDraft) { toDraft = false; if (c.draft && reply) requestAnimationFrame(() => reply.scrollIntoView({ block: 'start', behavior: 'smooth' })); }
    if (wide() && cards.length) { const lastCard = cards[cards.length - 1]; scroller.scrollTop = Math.max(0, lastCard.offsetTop - scroller.offsetTop - 8); }
  }

  function draw() {
    const d = kept;
    if (!d) return;
    if (!d.boxes.length) { page.replaceChildren(title(), emptyState({ icon: 'mail', heading: 'No inbox connected', action: { href: '#/settings/email', label: 'Connect one' } })); return; }
    const w = wide();
    // Beside the list, the first of what the list shows; nothing when it is empty (9 Dec: "Needs you is empty so
    // why are we showing the first inbox mail").
    const tab = tabOf(items(d));
    if (w && auto && !query && !items(d)[tab].some((it) => it.id === sel)) { sel = ''; shown = null; }   // the one opened by itself left the list
    if (w && !sel && !query) { const first = items(d)[tab][0]; if (first) { sel = first.id; auto = true; } }
    const side = h('div', { class: 'em-side' }, top, tabsBox, listBox);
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
    const drafts = kept.drafts;
    const due = drafts.filter((x) => x.state === 'waiting' && x.due).map((x) => x.due * 1000 - Date.now());
    again(drafts.some((x) => x.state === 'sending') ? 2500 : due.length ? Math.max(1500, Math.min(30000, Math.min(...due) + 1500)) : 60000);
  }
  const mq = matchMedia(WIDE); const onShape = () => { shown = null; draw(); };
  mq.addEventListener('change', onShape);
  if (kept) draw();
  load();
  return () => { alive = false; clearTimeout(timer); clearTimeout(seeking); mq.removeEventListener('change', onShape); if (pane) pane.stop(); };
}
