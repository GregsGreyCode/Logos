// Email (9 Dec: "we need a better system than a one at a time draft send ... an email and messages page on the left
// hand side"). What waits for you, in one place, whichever agent drafted it: the drafts to send (tick several, send
// them together; each still waits its "Wait before sending" with Undo, and one that goes to a new address is left for
// you to open) and the emails that may need an answer, each with its draft or a way to ask your agent for one.
// Never an email's text: who, subject and day, from the mail service's copy (GET /api/v2/mail/inbox). Other kinds of
// messages can join this list later; the inboxes themselves stay in Settings › Email.
import { h, api, getJSON, loading, when, emptyState } from './util.js';
import { group, setRow, openRow } from './setting.js';
import { openDraft, clock } from './mail-outbox.js';
import { handOver } from './home.js';

const ago = (iso) => { const t = Date.parse(iso); return Number.isFinite(t) ? when(t / 1000).toLowerCase() : ''; };
const post = (path, body) => api(`/api/v2/mail/outbox/${path}`, body ? { method: 'POST', body } : { method: 'POST' }).catch(() => null);
const READY = new Set(['saved', 'failed']);

export function emailView(root) {
  let alive = true, timer = null, said = '', busy = false;
  const picked = new Set();
  const page = h('div', { class: 'page email-page' }, h('h1', {}, 'Email'), loading('rows', 4));
  root.replaceChildren(page);
  const again = (ms) => { clearTimeout(timer); timer = setTimeout(draw, ms); };

  // Send every ticked draft, each exactly as it reads now. One that needs a second look (a new address, changed
  // meanwhile, no permission to send) is not sent: it is counted, and stays in the list to open.
  async function sendPicked() {
    if (busy) return;
    busy = true; said = '';
    let sent = 0; const left = [];
    for (const key of [...picked]) {
      const v = await getJSON(`/api/v2/mail/outbox/${encodeURIComponent(key)}`).catch(() => null);
      const r = v ? await post(`${encodeURIComponent(key)}/send`, { version: v.version }) : null;
      if (r && r.ok) { sent += 1; picked.delete(key); continue; }
      const e = r ? await r.json().catch(() => ({})) : {};
      left.push(e.code === 'confirm_outside' ? 'goes to an address to check' : (e.message || 'could not be sent'));
    }
    busy = false;
    said = [sent ? `${sent} on ${sent === 1 ? 'its' : 'their'} way.` : '', left.length ? `${left.length} not sent: open ${left.length === 1 ? 'it' : 'each'} to look (${[...new Set(left)].join('; ')}).` : ''].filter(Boolean).join(' ');
    draw();
  }

  async function draw() {
    clearTimeout(timer);
    const [mail, outbox, inbox] = await Promise.all(['/api/v2/mail', '/api/v2/mail/outbox', '/api/v2/mail/inbox'].map((u) => getJSON(u).catch(() => null)));
    if (!alive) return;
    const boxes = (mail && mail.mailboxes) || [];
    if (!mail) { page.replaceChildren(h('h1', {}, 'Email'), h('div', { class: 'notice' }, 'Your email could not be read just now.')); again(30000); return; }
    if (!boxes.length) {
      page.replaceChildren(h('h1', {}, 'Email'), emptyState({ icon: 'mail', heading: 'No inbox connected', action: { href: '#/settings/email', label: 'Connect one' } }));
      return;
    }
    const who = mail.agent_name || 'your agent';
    const drafts = ((outbox && outbox.drafts) || []);
    for (const k of [...picked]) if (!drafts.some((x) => x.key === k && READY.has(x.state))) picked.delete(k);
    const ready = drafts.filter((x) => READY.has(x.state));
    const sendBtn = h('button', { type: 'button', class: 'btn email-send', ...(picked.size ? {} : { disabled: '' }), onclick: sendPicked },
      picked.size ? `Send ${picked.size}` : 'Send');
    const tick = (x) => h('input', { type: 'checkbox', class: 'email-pick', 'aria-label': `Send: ${x.subject || 'no subject'}, to ${x.to || 'nobody yet'}`,
      ...(picked.has(x.key) ? { checked: '' } : {}), onchange: (e) => {
        if (e.target.checked) picked.add(x.key); else picked.delete(x.key);
        sendBtn.disabled = !picked.size; sendBtn.textContent = picked.size ? `Send ${picked.size}` : 'Send';
        allBox.checked = ready.length > 0 && picked.size === ready.length;
      } });
    const allBox = h('input', { type: 'checkbox', class: 'email-all', id: 'email-all', ...(ready.length && picked.size === ready.length ? { checked: '' } : {}),
      onchange: (e) => { if (e.target.checked) ready.forEach((x) => picked.add(x.key)); else picked.clear(); draw(); } });
    const open = (x) => openDraft(x.key, { onClose: draw, boxes });
    const draftRow = (x) => {
      const attrs = { 'data-draft': x.key, 'data-state': x.state };
      const to = x.to ? `To ${x.to}` : '';
      if (x.state === 'waiting' || x.state === 'sending') {
        const act = (label, path) => h('button', { type: 'button', class: 'btn quiet small', 'aria-label': `${label}: ${x.subject || 'this draft'}`,
          onclick: async (e) => { e.currentTarget.disabled = true; await post(`${encodeURIComponent(x.key)}/${path}`); draw(); } }, label);
        return setRow({ title: x.subject || '(no subject)', short: [to, x.due ? `Sending at ${clock(x.due)}` : 'Sending…'].filter(Boolean).join(' · '), cls: 'email-row waiting', attrs,
          control: x.state === 'waiting' ? h('span', { class: 'email-acts' }, act('Undo', 'undo'), act('Send now', 'now')) : null });
      }
      if (x.state === 'sent') return setRow({ title: x.subject || '(no subject)', short: [to, `Sent ${ago(x.sent)}`].filter(Boolean).join(' · '), cls: 'email-row done', attrs });
      return setRow({ title: x.subject || '(no subject)', cls: `email-row${x.state === 'failed' ? ' bad' : ''}`, attrs,
        short: x.state === 'failed' && x.why ? `Not sent: ${x.why}` : [to, x.new_email ? 'New email' : x.reply_from ? `Reply to ${x.reply_from}` : 'Reply', ago(x.saved)].filter(Boolean).join(' · '),
        control: h('span', { class: 'email-acts' }, h('button', { type: 'button', class: 'btn ghost small email-open', 'aria-label': `Open the draft: ${x.subject || 'no subject'}`, onclick: () => open(x) }, 'Open'), tick(x)) });
    };
    const toSend = drafts.length ? group(`To send (${ready.length})`, { cls: 'email-drafts' },
      ready.length > 1 ? setRow({ title: 'All', cls: 'email-row email-all-row', labelFor: 'email-all', control: allBox }) : null,
      ...drafts.map(draftRow),
      ready.length ? h('div', { class: 'email-foot' }, h('p', { class: 'when email-said', role: 'status' }, said), sendBtn) : (said ? h('p', { class: 'when email-said', role: 'status' }, said) : null))
      : null;
    const emails = ((inbox && inbox.emails) || []).filter((e) => !e.draft || drafts.some((x) => x.key === e.draft));
    const askFor = (e) => {
      handOver(mail.agent, `Draft a reply to the email from ${e.from}: "${e.subject || 'no subject'}".`);
      location.hash = `#/chat/${mail.agent}`;
    };
    const needs = emails.length ? group(`May need a reply (${emails.length})`, { cls: 'email-needs' }, ...emails.map((e) => {
      const d = e.draft && drafts.find((x) => x.key === e.draft);
      return setRow({ title: `${e.from || 'Someone'}: ${e.subject || '(no subject)'}`, cls: 'email-row email-need', attrs: { 'data-email': e.id },
        short: [ago(e.date), boxes.length > 1 ? e.inbox : '', e.suggestion === 'maybe' ? 'perhaps' : ''].filter(Boolean).join(' · '),
        control: d ? h('button', { type: 'button', class: 'btn ghost small email-open', onclick: () => open(d) }, 'Open draft')
          : mail.agent ? h('button', { type: 'button', class: 'btn ghost small email-ask', 'aria-label': `Ask ${who} to draft a reply to ${e.from}`, onclick: () => askFor(e) }, 'Draft a reply') : null });
    })) : null;
    const nothing = !toSend && !needs ? emptyState({ icon: 'mail', heading: 'Nothing waits for you', text: inbox ? '' : 'Your emails could not be read just now.' }) : null;
    page.replaceChildren(...[h('h1', {}, 'Email'), toSend, needs, nothing,
      group('', openRow({ title: 'Inboxes and settings', short: boxes.map((b) => b.address).filter(Boolean).join(', '), href: '#/settings/email' }))].filter(Boolean));
    said = '';
    const due = drafts.filter((x) => x.state === 'waiting' && x.due).map((x) => x.due * 1000 - Date.now());
    again(drafts.some((x) => x.state === 'sending') ? 2500 : due.length ? Math.max(1500, Math.min(30000, Math.min(...due) + 1500)) : 60000);
  }
  draw();
  return () => { alive = false; clearTimeout(timer); };
}
