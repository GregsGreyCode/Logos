// E3 step 2 (4 Dec): "Drafts to send", in Settings › Email. The replies your agent saved in your Drafts, for you to
// read, change, discard or send. Only you can send, from this screen, signed in: the mail service takes Send from no
// agent, sends exactly the draft shown here (it refuses one that changed since, and this page then shows it again),
// asks once more when someone outside the conversation would get it, and waits first (your own "Wait before sending",
// five minutes unless you choose: Undo or Send now meanwhile, from the list, the sheet or Notifications).
import { h, api, getJSON, when, ask, sheet } from './util.js';
import { group, openRow, actionRow, setRow } from './setting.js';

const errOf = async (r) => { const d = r ? await r.json().catch(() => ({})) : {}; return { text: d.message || (r ? 'That did not work.' : 'Logos did not answer.'), code: d.code || '', more: d }; };
const call = (path, method = 'GET', body = null) => api(`/api/v2/mail/outbox${path}`, body ? { method, body } : { method }).catch(() => null);
const saved = (iso) => { const t = Date.parse(iso); return Number.isFinite(t) ? when(t / 1000).toLowerCase() : ''; };
// The mail app with your drafts (10 Dec; Gmail too, 13 Dec), for a draft Logos does not send itself. One table for
// every kind of mailbox: on an Android phone the app (its web page when the app is not installed), on an iPhone the
// app, otherwise the web page. On Android Gmail's app is opened at Drafts, in the account it is on; otherwise an app
// opens at its inbox. None can be told to open one account. The same rules on the server, for the link an agent gives in the chat: gateway/mail_host.py app_link.
const APPS = {
  outlook: { name: 'Outlook', web: () => 'https://outlook.live.com/mail/0/drafts',
    android: (web) => `intent://emails#Intent;scheme=ms-outlook;package=com.microsoft.office.outlook;S.browser_fallback_url=${encodeURIComponent(web)};end`,
    ios: () => 'ms-outlook://emails' },
  gmail: { name: 'Gmail', web: (inbox) => `https://mail.google.com/mail/?authuser=${encodeURIComponent(inbox || '')}#drafts`,
    // Gmail's own label link (^r is Drafts): its app takes no mail.google.com link from a browser (that fell back to the web page).
    android: (web) => `intent://label/%5Er#Intent;scheme=gmail;package=com.google.android.gm;S.browser_fallback_url=${encodeURIComponent(web)};end`,
    ios: () => 'googlegmail://' },
};
export function mailAppHref(kind, inbox, ua = navigator.userAgent || '') {
  const app = APPS[kind] || APPS.gmail;
  const web = app.web(inbox);
  return /Android/.test(ua) ? app.android(web) : /iPhone|iPad|iPod/.test(ua) ? app.ios(web) : web;
}
export function mailAppLink(kind, inbox) {
  const app = APPS[kind];
  return h('a', { class: 'btn mail-draft-open-app', href: mailAppHref(kind, inbox), target: '_blank', rel: 'noopener' }, app ? `Open ${app.name}` : 'Open your mail app');
}

// When a waiting draft leaves, as a time of day (24 h): "14:32".
export const clock = (s) => { const d = new Date(Number(s) * 1000); return Number.isFinite(d.getTime()) ? `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}` : ''; };
const STATE = { saved: '', waiting: 'Sending…', sending: 'Sending…', failed: 'Not sent', sent: 'Sent' };

// The group for the Email page. `d`: the page's own data (mailboxes, agent_name); `reconnect(m)`: start Microsoft's
// sign-in for mailbox `m`, asking to send too. Returns a node that fills itself in (nothing while there is nothing).
export function outboxGroup(d, { reconnect, openKey = '' }) {
  const who = d.agent_name || 'your agent';
  const boxes = d.mailboxes || [];
  const holder = h('div', { class: 'mail-outbox-slot' });
  let alive = true, poll = null, said = '';
  const again = (ms) => { clearTimeout(poll); poll = setTimeout(load, ms); };

  async function load() {
    if (!holder.isConnected && holder.dataset.drawn) { alive = false; return; }
    const out = await getJSON('/api/v2/mail/outbox').catch(() => null);
    if (!alive) return;
    holder.dataset.drawn = '1';
    const drafts = (out && Array.isArray(out.drafts)) ? out.drafts : [];
    // Nothing to reconnect for while Logos sends no email at all (sends_from_logos false: mail_service.SEND_FROM_LOGOS).
    const need = d.sends_from_logos === false ? [] : boxes.filter((m) => m.kind === 'outlook' && m.can_send === false && m.drafts_state === 'on');
    const off = (out && Array.isArray(out.send_off)) ? out.send_off : [];
    if (!drafts.length && !need.length && !off.length) { holder.replaceChildren(); return; }
    const rows = drafts.map((x) => {
      const state = STATE[x.state] || '';
      const short = [x.to ? `To ${x.to}` : '', state || saved(x.saved)].filter(Boolean).join(' · ');
      const attrs = { 'data-draft': x.key, 'data-state': x.state };
      if (x.state === 'waiting') {              // on its way: when it leaves, Undo, and Send now (no more waiting)
        const act = (label, path, cls) => h('button', { type: 'button', class: `btn quiet ${cls}`, 'aria-label': `${label}: ${x.subject || 'this draft'}`,
          onclick: async (e) => { e.currentTarget.disabled = true; const r = await call(`/${encodeURIComponent(x.key)}/${path}`, 'POST'); if (r && !r.ok) said = (await errOf(r)).text; load(); } }, label);
        return setRow({ title: x.subject || '(no subject)', short: [x.to ? `To ${x.to}` : '', x.due ? `Sending at ${clock(x.due)}` : 'Sending…'].filter(Boolean).join(' · '),
          cls: 'mail-outbox-row waiting', attrs, control: h('span', { class: 'mail-outbox-acts' }, act('Undo', 'undo', 'mail-outbox-undo'), act('Send now', 'now', 'mail-outbox-now')) });
      }
      if (x.state === 'sent') return setRow({ title: x.subject || '(no subject)', short: [x.to ? `To ${x.to}` : '', `Sent ${saved(x.sent)}`.trim()].filter(Boolean).join(' · '), cls: 'mail-outbox-row done', attrs });
      return openRow({ title: x.subject || '(no subject)', short: x.state === 'failed' && x.why ? `Not sent: ${x.why}` : short,
        cls: `mail-outbox-row${x.state === 'failed' ? ' bad' : ''}`, attrs,
        label: `Draft: ${x.subject || 'no subject'}, to ${x.to || 'nobody yet'}`, onOpen: () => openDraft(x.key, { onClose: load, reconnect, boxes }) });
    });
    for (const m of need) {
      rows.push(actionRow({ title: 'Reconnect to allow sending', short: `${m.address || 'This Outlook mailbox'} can save drafts but not send from Logos yet.`,
        more: 'You can always send from your own mail app.',
        label: 'Reconnect', cls: 'mail-send-reconnect-row', btnCls: 'mail-send-reconnect', btnAttrs: { 'aria-label': `Reconnect ${m.address || 'this mailbox'} to allow sending` },
        onClick: () => reconnect(m) }));
    }
    for (const address of off) {
      rows.push(actionRow({ title: 'Send from Logos again', short: `${address}: the mail provider refused the last email sent from Logos, so its drafts open in your mail app.`,
        label: 'Try again', cls: 'mail-send-again-row', btnCls: 'mail-send-again', btnAttrs: { 'aria-label': `Try sending from Logos again for ${address}` },
        onClick: async () => { const r = await api('/api/v2/mail/send-again', { method: 'POST', body: { inbox: address } }).catch(() => null); if (r && !r.ok) said = (await errOf(r)).text; load(); } }));
    }
    holder.replaceChildren(group('Drafts to send', { cls: 'mail-outbox', note: `Only you can send these; ${who} never can.` },
      ...(rows.length ? rows : []), said ? h('p', { class: 'when mail-outbox-said', role: 'status' }, said) : null));
    said = '';
    // Looked at again when the next one is due to leave (at most every half minute), and soon while one is leaving.
    const due = drafts.filter((x) => x.state === 'waiting' && x.due).map((x) => x.due * 1000 - Date.now());
    if (drafts.some((x) => x.state === 'sending' || (x.state === 'waiting' && !x.due))) again(2500);
    else if (due.length) again(Math.max(1500, Math.min(30000, Math.min(...due) + 1500)));
    if (openKey) {                       // from a notification: that draft's sheet, once; gone ones say so in the sheet
      const key = openKey; openKey = '';
      try { history.replaceState(null, '', '#/settings/email'); } catch (e) { /* fine */ }
      openDraft(key, { onClose: load, reconnect, boxes });
    }
  }

  load();
  return holder;
}

// One draft, in a sheet: as it is in your Drafts now. The one sheet, wherever it is opened from (Settings › Email, a
// notification, the chat's "Open draft"): the same checks and the same Send. `onClose`: the caller draws itself again;
// `reconnect(inbox)`: start the sign-in that lets an Outlook mailbox send (only the Email page can; elsewhere the note
// points there).
export function openDraft(key, { onClose = () => {}, reconnect = null, boxes = [] } = {}) {
  let pane = null;
  const slot = h('div', { class: 'mail-draft-slot' });
  const close = sheet({ title: 'Draft reply', body: slot, onClose: () => { if (pane) pane.stop(); onClose(); } });
  pane = draftPane(key, { close, reconnect, boxes });
  slot.append(pane.node);
}

// The same draft, drawn in a place of the caller's (the Email page shows it under the conversation it answers).
// `close()`: the draft is done with here (discarded, sent and acknowledged, gone): the caller draws itself again.
// `inline`: no Close buttons of its own. Returns { node, stop } (stop(): the caller took it off the page).
export function draftPane(key, { close = () => {}, reconnect = null, boxes = [], inline = false } = {}) {
  const body = h('div', { class: 'mail-draft st-form' }, h('p', { class: 'when' }, 'Opening your draft…'));
  let closed = false, tick = null, away = false;
  // A draft no longer waiting takes its phone notification with it (14 Dec), and Notifications look again.
  const over = () => {
    import('./push.js').then((p) => { p.clearRoom(`n-maildraft:${key}`); p.clearRoom(`n-maildraft:${key}:failed`); }).catch(() => {});
    window.dispatchEvent(new CustomEvent('logos-mail-drafts'));
  };
  const gone = (text) => { over(); body.replaceChildren(h('p', { class: 'none mail-draft-gone', role: 'status' }, text),
    h('div', { class: 'mail-draft-actions' }, h('button', { type: 'button', class: 'btn', onclick: () => close() }, 'Close'))); };
  // 14 Dec: back from the mail app (Open Gmail / Outlook): is the draft still in Drafts? Sent or deleted there, it
  // stops waiting here at once, not at the next refresh of the mailbox.
  const back = async () => {
    if (!away || closed || document.visibilityState !== 'visible') return;
    away = false;
    const r = await call(`/${encodeURIComponent(key)}/check`, 'POST');
    if (closed || !r || !r.ok) return;
    const d = await r.json().catch(() => ({}));
    if (d.pending !== false) return;
    clearInterval(tick);
    gone(d.state === 'sent' ? 'Sent from your mail app.' : d.state === 'gone' ? 'No longer in your Drafts.' : 'You replied from your mail app.');
  };
  document.addEventListener('visibilitychange', back);
  window.addEventListener('focus', back);

  async function show(note = '') {
    const r = await call(`/${encodeURIComponent(key)}`);
    if (closed) return;
    if (!r || !r.ok) { const e = await errOf(r); return gone(e.text); }
    draw(await r.json(), note);
  }

  function draw(v, note) {
    clearInterval(tick);
    const msg = h('p', { class: 'when mail-draft-msg', role: 'status' }, note || (v.state === 'failed' && v.why ? `Not sent: ${v.why}` : ''));
    const line = (name, value, cls = '') => (value ? h('p', { class: `mail-draft-line ${cls}` }, h('span', { class: 'when' }, name), ' ', h('span', { class: 'mail-draft-val' }, value)) : null);
    const subject = h('input', { type: 'text', id: 'mail-draft-subject', value: v.subject || '', maxlength: '300', autocomplete: 'off' });
    const text = h('textarea', { id: 'mail-draft-text', rows: '9', spellcheck: 'true' });
    text.value = v.text || '';
    // Who it goes to (9 Dec: changeable here): addresses with commas between. Bcc stays as the mail app has it.
    const toIn = h('input', { type: 'text', id: 'mail-draft-to', class: 'mail-draft-people', value: (v.to || []).join(', '), autocomplete: 'off', inputmode: 'email', autocapitalize: 'off', spellcheck: 'false' });
    const ccIn = h('input', { type: 'text', id: 'mail-draft-cc', class: 'mail-draft-people', value: (v.cc || []).join(', '), autocomplete: 'off', inputmode: 'email', autocapitalize: 'off', spellcheck: 'false' });
    const tidy = (x) => x.split(/[,;]/).map((a) => a.trim().toLowerCase()).filter(Boolean).join(',');
    const peopleChanged = () => tidy(toIn.value) !== tidy((v.to || []).join(',')) || tidy(ccIn.value) !== tidy((v.cc || []).join(','));
    const changed = () => peopleChanged() || subject.value.trim() !== (v.subject || '').trim() || text.value.trim() !== (v.text || '').trim();
    const outside = (v.outside || []).length
      ? h('p', { class: 'mail-draft-outside', role: 'note' }, `${v.new_email ? 'Never written to or heard from in this inbox' : 'Not in the conversation'}: ${v.outside.join(', ')}. Logos asks once more before sending to them.`) : null;
    const send = h('button', { type: 'button', class: 'btn mail-draft-send' }, 'Send');
    const discard = h('button', { type: 'button', class: 'btn quiet st-danger mail-draft-discard' }, 'Discard');
    const save = h('button', { type: 'button', class: 'btn quiet mail-draft-save', disabled: '' }, 'Save changes');
    const undo = h('button', { type: 'button', class: 'btn mail-draft-undo' }, 'Undo');
    const sendNow = h('button', { type: 'button', class: 'btn mail-draft-now' }, 'Send now');
    const actions = h('div', { class: 'mail-draft-actions' }, discard, save, send);
    const busy = (on) => { for (const b of [send, discard, save]) b.disabled = on; if (!on) save.disabled = !changed(); subject.disabled = text.disabled = toIn.disabled = ccIn.disabled = on; };
    for (const f of [subject, text, toIn, ccIn]) f.addEventListener('input', () => { save.disabled = !changed(); });

    const cannot = !v.can_send && !v.send_in_app;      // with no sending from Logos there is nothing to reconnect for
    const m = boxes.find((x) => x.address === v.inbox);
    const reconnectNote = cannot ? h('div', { class: 'mail-draft-cannot' },
      h('p', { class: 'when' }, `${v.inbox || 'This mailbox'} was connected without permission to send. It is in your Drafts, to send from your mail app.`),
      m && reconnect ? h('button', { type: 'button', class: 'btn quiet mail-send-reconnect', onclick: () => { close(); reconnect(m); } }, 'Reconnect to allow sending')
        : h('a', { class: 'btn quiet mail-send-reconnect-link', href: '#/settings/email', onclick: () => close() }, 'Open Settings › Email')) : null;
    if (cannot) send.hidden = true;
    // The mail provider refused the last email Logos sent from this mailbox (10 Dec): no Send here; the draft is
    // opened in the mail app, where it already is. Sending from Logos is tried again from Settings › Email.
    // 11 Dec: no mailbox sends from Logos any more, so this is every draft, also one whose mailbox was connected
    // without permission to send (nothing to reconnect for).
    const inApp = v.send_in_app ? mailAppLink(v.kind, v.inbox) : null;
    if (inApp) { send.hidden = true; actions.append(inApp); inApp.addEventListener('click', () => { away = true; }); }

    // The draft changed since it was shown (in your mail app, or by your agent saving again): show it as it is now.
    const refused = async (r) => {
      const e = await errOf(r);
      if (e.code === 'changed') return show('This draft changed since you opened it, so nothing was sent. Here it is now: read it again.');
      if (e.code === 'gone') return gone(e.text);
      busy(false); msg.textContent = e.text;
      return e;
    };
    async function saveNow() {
      if (!text.value.trim()) { msg.textContent = 'The draft has no text.'; return null; }
      const r = await call(`/${encodeURIComponent(key)}`, 'PUT', { version: v.version, subject: subject.value, text: text.value,
        ...(peopleChanged() ? { to: toIn.value, cc: ccIn.value } : {}) });
      if (closed) return null;
      if (!r || !r.ok) { await refused(r); return null; }
      return r.json();
    }
    save.addEventListener('click', async () => {
      busy(true); msg.textContent = 'Saving…';
      const now = await saveNow();
      if (now) draw(now, now.cancelled_send ? 'Saved. It is no longer being sent: press Send when it is ready.' : 'Saved in your Drafts.');
    });
    discard.addEventListener('click', async () => {
      if (!await ask({ title: 'Discard this draft?', text: 'It is deleted from your Drafts. Nothing is sent.', yes: 'Discard', danger: true })) return;
      busy(true);
      const r = await call(`/${encodeURIComponent(key)}`, 'DELETE');
      if (!r || !r.ok) return refused(r);
      close();
    });
    send.addEventListener('click', async () => {
      busy(true); msg.textContent = '';
      let now = v;
      if (changed()) {                                  // what you typed is saved first: what is sent is what is shown
        msg.textContent = 'Saving your changes…';
        now = await saveNow();
        if (!now) return;
        v = now;
      }
      let r = await call(`/${encodeURIComponent(key)}/send`, 'POST', { version: now.version });
      if (closed) return;
      if (r && r.status === 409) {
        const e = await errOf(r);
        if (e.code === 'confirm_outside') {
          const names = (e.more.outside || []).join(', ');
          const fresh = !!e.more.new_email;      // a new email (9 Dec): nobody is "in the conversation"; what counts is an address this inbox has never seen
          if (!await ask({ title: fresh ? 'Send to a new address?' : 'Send outside this conversation?', text: fresh ? `This inbox has never written to or heard from ${names}. Check the address, then send.` : `${names} ${(e.more.outside || []).length > 1 ? 'are' : 'is'} not in the conversation this answers. Send it to them too?`, yes: 'Send', cls: 'mail-outside-ask' })) {
            busy(false); msg.textContent = 'Not sent.'; return;
          }
          r = await call(`/${encodeURIComponent(key)}/send`, 'POST', { version: now.version, confirm_outside: true });
          if (closed) return;
        } else {
          if (e.code === 'changed') return show('This draft changed since you opened it, so nothing was sent. Here it is now: read it again.');
          if (e.code === 'gone') return gone(e.text);
          busy(false); msg.textContent = e.text; return;
        }
      }
      if (!r || !r.ok) return refused(r);
      const out = await r.json().catch(() => ({}));
      waiting(Number(out.undo_s) || 0);
    });
    sendNow.addEventListener('click', async () => {
      sendNow.disabled = undo.disabled = true;
      const r = await call(`/${encodeURIComponent(key)}/now`, 'POST');
      if (closed) return;
      clearInterval(tick);
      if (r && !r.ok) msg.textContent = (await errOf(r)).text; else msg.textContent = 'Sending…';
      settle();
    });
    undo.addEventListener('click', async () => {
      undo.disabled = true;
      const r = await call(`/${encodeURIComponent(key)}/undo`, 'POST');
      if (closed) return;
      clearInterval(tick);
      if (!r || !r.ok) { const e = await errOf(r); msg.textContent = e.text; return settle(); }
      show('Not sent: it is still in your Drafts.');
    });

    // After Send: the wait (your own choice, minutes by default). Undo, Send now, or close the sheet: it is in
    // "Drafts to send" and in Notifications until it leaves. A countdown for the last minute; then what became of it.
    function waiting(left) {
      busy(true);
      const end = Date.now() + left * 1000;
      const at = clock(end / 1000);
      actions.replaceChildren(...[inline ? null : h('button', { type: 'button', class: 'btn quiet mail-draft-close', onclick: () => close() }, 'Close'), undo, sendNow].filter(Boolean));
      const step = () => {
        const s = Math.round((end - Date.now()) / 1000);
        msg.textContent = s > 60 ? (inline ? `Sending at ${at}.` : `Sending at ${at}. You can close this: it waits in “Drafts to send” until then.`) : s > 0 ? `Sending in ${s} s…` : 'Sending…';
        if (s <= 0) { clearInterval(tick); undo.disabled = sendNow.disabled = true; settle(); }
      };
      tick = setInterval(step, 1000);
      step();
    }
    async function settle(tries = 0) {
      const out = await getJSON('/api/v2/mail/outbox').catch(() => null);
      if (closed) return;
      const x = out && (out.drafts || []).find((y) => y.key === key);
      if (x && x.state === 'sent') {
        body.replaceChildren(h('p', { class: 'mail-draft-sent', role: 'status' }, `Sent from ${v.inbox || 'your mailbox'}. It is in your Sent folder.`),
          h('div', { class: 'mail-draft-actions' }, h('button', { type: 'button', class: 'btn', onclick: () => close() }, 'Done')));
        return;
      }
      if (x && (x.state === 'waiting' || x.state === 'sending') && tries < 20) return void setTimeout(() => settle(tries + 1), 1500);
      if (x && x.state === 'failed') return show(`Not sent: ${x.why || 'the mailbox refused it.'} It is still in your Drafts.`);
      show(x ? '' : 'Logos could not tell whether it was sent: look in your Sent folder.');
    }

    // 11 Dec: To, then Subject, then the text. Cc waits behind its button beside To (its line comes under To when
    // pressed, and is there from the start when the draft has someone in it). Under its conversation on the Email
    // page (`inline`) "Replying to …" went: it said what stands just above. The sheet, opened away from the
    // conversation (the chat's Open draft, a notification), keeps it: there it is the only word of what is answered.
    const ccRow = h('div', { class: 'mail-draft-who mail-draft-cc', hidden: (v.cc || []).length ? null : '' }, h('label', { class: 'when', for: 'mail-draft-cc' }, 'Cc'), ccIn);
    const ccBtn = (v.cc || []).length ? null : h('button', { type: 'button', class: 'btn quiet small mail-draft-cc-btn', 'aria-expanded': 'false', 'aria-controls': 'mail-draft-cc',
      onclick: () => { ccRow.hidden = false; ccBtn.closest('.mail-draft-who').classList.remove('with-cc-btn'); ccBtn.remove(); ccIn.focus(); } }, 'Cc');
    body.replaceChildren(...[
      line('From', v.inbox, 'mail-draft-from'),
      h('div', { class: `mail-draft-who mail-draft-to${ccBtn ? ' with-cc-btn' : ''}` }, h('label', { class: 'when', for: 'mail-draft-to' }, 'To'), toIn, ccBtn),
      ccRow,
      line('Bcc', (v.bcc || []).join(', '), 'mail-draft-bcc'),
      !inline && v.replying_to ? line('Replying to', `${v.replying_to.from || v.replying_to.address}: ${v.replying_to.subject || '(no subject)'}${saved(v.replying_to.date) ? `, ${saved(v.replying_to.date)}` : ''}`, 'mail-draft-re') : null,
      outside,
      h('div', { class: 'mail-draft-who mail-draft-subject' }, h('label', { class: 'when', for: 'mail-draft-subject' }, 'Subject'), subject),
      h('label', { class: 'mail-draft-label visually-hidden', for: 'mail-draft-text' }, v.new_email ? 'Your email' : 'Your reply'), text,
      reconnectNote, msg, actions].filter(Boolean));
    if (v.state === 'waiting') waiting(Number(v.undo_s) || 0);
    else if (v.state === 'sending') { busy(true); msg.textContent = 'Sending…'; settle(); }
  }
  show();
  return { node: body, stop: () => { closed = true; clearInterval(tick); document.removeEventListener('visibilitychange', back); window.removeEventListener('focus', back); } };
}

// The chat's own line (4 Dec): while a reply this agent saved waits in your Drafts, the conversation with it says so
// above the box you type in, with "Open draft": the same sheet as in Settings › Email. From what the mail service
// noted when the agent saved it (which agent, who it answers), never from the agent's words in the chat. Returns a
// node that keeps itself current while it is on the page; empty while nothing waits.
export function chatDrafts(agent) {
  const strip = h('div', { class: 'chat-drafts', hidden: '' });
  let timer = null;
  async function load() {
    clearTimeout(timer);
    if (strip.dataset.drawn && !strip.isConnected) return;
    strip.dataset.drawn = '1';
    const out = await getJSON('/api/v2/mail/outbox').catch(() => null);
    const mine = ((out && out.drafts) || []).filter((x) => x.agent === agent && (x.state === 'saved' || x.state === 'failed'));
    if (!mine.length) { strip.hidden = true; strip.replaceChildren(); }
    else {
      const one = (x) => h('button', { type: 'button', class: 'chat-draft-open', 'data-draft': x.key,
        'aria-label': x.new_email ? `Open the draft email to ${x.to || 'send'}` : `Open the draft reply${x.reply_from ? ` to ${x.reply_from}` : ''}`,
        onclick: () => openDraft(x.key, { onClose: load }) }, 'Open draft');
      const words = (x) => (x.new_email ? `A new email${x.to ? ` to ${x.to}` : ''} is ready to send` : x.reply_from ? `A reply to ${x.reply_from} is ready to send` : 'A reply is ready to send');
      strip.replaceChildren(...(mine.length <= 2
        ? mine.map((x) => h('p', { class: 'chat-draft' }, h('span', { class: 'chat-draft-words' }, words(x)), one(x)))
        : [h('p', { class: 'chat-draft' }, h('span', { class: 'chat-draft-words' }, `${mine.length} ${mine.some((x) => x.new_email) ? 'emails' : 'replies'} are ready to send`),
            h('a', { class: 'chat-draft-open', href: '#/settings/email' }, 'Open drafts'))]));
      strip.hidden = false;
    }
    timer = setTimeout(load, 60000);
  }
  strip.refresh = load;
  load();
  return strip;
}
