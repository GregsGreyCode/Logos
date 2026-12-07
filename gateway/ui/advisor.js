// Claude Advisor: ask Claude yourself (7 Dec), and the questions your agent wants to ask it, each waiting for you
// (story A1). You see the exact text, pick the model, and press Send; nothing leaves the house before that.
import { h, getJSON, api, when, loading, none } from './util.js';

const usd = (n) => `$${Number(n || 0).toFixed(n && n < 0.1 ? 3 : 2)}`;
const MODELS = [['haiku', 'Haiku 5.5', 'quick facts, rewording'], ['sonnet', 'Sonnet 5.5', 'writing, planning, research'],
  ['opus', 'Opus 5.5', 'coding, long documents, hard questions']];

function pendingCard(p, refresh) {
  const pick = h('select', { 'aria-label': 'Model' }, MODELS.map(([v, n, what]) =>
    h('option', { value: v, selected: v === p.model, title: what }, n)));
  const status = h('p', { class: 'when', role: 'status' });
  const act = (action) => async (ev) => {
    ev.target.disabled = true;
    const r = await api(`/api/v2/advisor/${p.id}/${action}`, { method: 'POST', body: { model: pick.value } });
    const body = await r.json().catch(() => ({}));
    status.textContent = r.ok ? (action === 'send' ? 'Sent to Claude. The answer goes back to your agent.' : 'Declined. Nothing was sent.')
      : (body.error || 'Could not do that.');
    setTimeout(refresh, 1500);
  };
  return h('div', { class: 'card' },
    h('p', { class: 'when' }, `${p.agent} asks (${p.kind}) · ${when(p.created)} · at most ${usd(p.estimate_max_usd)}. Nothing is sent until you say so.`),
    h('blockquote', { class: 'advisor-q' }, p.question),
    h('p', { class: 'when' }, 'This exact text is what Claude will see, with nothing added except "You are helping someone at home."'),
    h('div', { class: 'actions advisor-actions' }, pick,
      h('button', { type: 'button', class: 'btn', onclick: act('send') }, 'Send'),
      h('button', { type: 'button', class: 'btn ghost', onclick: act('decline') }, 'Decline')),
    status);
}

async function post(path, body) {
  const r = await api(path, { method: 'POST', body });
  return { ok: r.ok, body: await r.json().catch(() => ({})) };
}

// Raise by $5, $10, $25 or another amount (4 Dec: any other amount took a Matrix reply). The advisor checks the
// amount and who may raise it, as before; the box only stops an amount it would refuse anyway.
export const RAISE_STEPS = [5, 10, 25];
export function raiseAmount(text, lim = { min: 1, max: 200 }) {
  const n = Number(String(text ?? '').trim().replace(/^\$/, ''));
  return String(text ?? '').trim() && Number.isFinite(n) && n >= lim.min && n <= lim.max ? Math.round(n * 100) / 100 : null;
}
function raisePicker(name, lim, act, msg) {
  const other = h('input', { type: 'number', min: lim.min, max: lim.max, step: 1, inputmode: 'decimal',
    placeholder: `$${lim.min} to ${lim.max}`, 'aria-label': `Raise ${name}'s budget by (dollars)`, class: 'raise-other' });
  const form = h('form', { class: 'raise-form', hidden: true, novalidate: true, onsubmit: (ev) => {
    ev.preventDefault();
    const n = raiseAmount(other.value, lim);
    if (n === null) { msg.textContent = `Raise by $${lim.min} to $${lim.max}.`; other.focus(); return; }
    act('raise', n)(ev);
  } }, other, h('button', { type: 'submit', class: 'btn ghost' }, 'Raise'));
  const otherBtn = h('button', { type: 'button', class: 'btn ghost', 'aria-expanded': 'false', onclick: () => {
    form.hidden = !form.hidden; otherBtn.setAttribute('aria-expanded', String(!form.hidden));
    if (!form.hidden) other.focus();
  } }, 'Other…');
  return h('div', { class: 'raise-pick', role: 'group', 'aria-label': `Raise ${name}'s budget` },
    h('span', { class: 'when' }, 'Raise'),
    ...RAISE_STEPS.filter((n) => n >= lim.min && n <= lim.max).map((n) =>
      h('button', { type: 'button', class: 'btn ghost', 'aria-label': `Raise ${name}'s budget by $${n}`, onclick: act('raise', n) }, `+$${n}`)),
    otherBtn, form);
}

// A3: ask the admin for more; the admin sees everyone's budget and answers.
function budgetBox(d, refresh, part = 'all') {      // part: 'mine' (asking for more), 'everyone' (the budgets you look after)
  const out = [];
  const msg = h('p', { class: 'when', role: 'status' });
  if (part === 'everyone') { /* only the budgets below */ } else if ((d.budget_requests || []).length) {
    out.push(h('p', { class: 'when' }, `You asked the Household Admin for more: "${d.budget_requests[0].reason}". Waiting for their answer.`));
  } else if (d.person !== d.admin) {
    const reason = h('input', { type: 'text', maxlength: 300, placeholder: 'What is it for?', 'aria-label': 'Reason' });
    out.push(h('form', { class: 'gpu-form', onsubmit: async (ev) => {
      ev.preventDefault();
      const r = await post('/api/v2/advisor-budget/ask', { reason: reason.value });
      msg.textContent = r.ok ? 'The Household Admin has been asked.' : (r.body.error || 'Could not ask.');
      setTimeout(refresh, 1200);
    } }, reason, h('button', { type: 'submit', class: 'btn ghost' }, 'Ask the Household Admin for more'), msg));
  }
  if (d.everyone && part !== 'mine') {
    const lim = d.raise_limits || { min: 1, max: 200 };
    out.push(h('h2', { class: 'label' }, 'Budgets you look after'));   // 4 Dec: a household admin sees their household's
    for (const [person, info] of Object.entries(d.everyone)) {
      const name = NAMES[person] || person;               // their name, not their login (21 Nov)
      const b = info.budget;
      const act = (action, dollars) => async () => {
        const r = await post(`/api/v2/advisor-budget/${person}/${action}`, { dollars });
        msg.textContent = r.ok ? `${name}: ${r.body.change}.` : (r.body.error || 'Could not change it.');
        setTimeout(refresh, 1200);
      };
      const asks = (info.requests || []).length > 0, used = b.limit_usd > 0 ? Math.min(1, b.spent_usd / b.limit_usd) : 1;
      out.push(h('details', { class: 'card budget-row', open: asks || !window.matchMedia('(max-width: 760px)').matches ? '' : null },
        h('summary', { class: 'budget-who' },
          h('span', { class: 'budget-top' }, h('strong', {}, name), h('span', { class: 'when' }, `${usd(b.spent_usd)} of ${usd(b.limit_usd)} used`),
            h('span', { class: 'budget-change', 'aria-hidden': 'true' }, 'Change')),
          h('span', { class: `m-bar${used >= 0.9 ? ' hot' : ''}`, 'aria-hidden': 'true' }, h('i', { style: `width:${Math.round(used * 100)}%` })),
          ...(info.requests || []).map((q) => h('span', { class: 'when' }, `Asks for more: "${q.reason}"`))),
        h('div', { class: 'actions' },
          raisePicker(name, lim, act, msg),
          h('button', { type: 'button', class: 'btn ghost', onclick: act('reset', 0) }, 'Reset'),
          (info.requests || []).length ? h('button', { type: 'button', class: 'btn ghost', onclick: act('no', 0) }, 'Decline') : null)));
    }
    out.push(msg);
  }
  return h('div', {}, out);
}

// Ask Claude yourself (7 Dec): your own question, typed here and sent by you. The same checks as for an agent's
// question are made on the server, and it comes out of your budget; the answer appears under it and in the log.
function askBox(d, state, refresh) {
  const text = h('textarea', { id: 'adv-ask', rows: '4', maxlength: 8000, placeholder: 'Ask Claude anything. It knows nothing about you or your chats, so put in everything it needs.' });
  text.value = state.draft || '';
  text.addEventListener('input', () => { state.draft = text.value; });
  const pick = h('select', { 'aria-label': 'Model', class: 'adv-model' }, MODELS.map(([v, n, what]) =>
    h('option', { value: v, selected: v === (state.model || 'sonnet') }, n)));
  const what = h('p', { class: 'when adv-model-what' });
  const web = h('input', { type: 'checkbox', id: 'adv-web', checked: state.search ? '' : null });
  const webRow = h('label', { class: 'adv-web', for: 'adv-web' }, web, ' Search the web');
  const sync = () => {
    state.model = pick.value; state.search = web.checked; webRow.hidden = pick.value === 'haiku';
    const m = MODELS.find((x) => x[0] === pick.value); what.textContent = m ? `Good for ${m[2]}.` : '';
  };
  pick.addEventListener('change', sync); web.addEventListener('change', sync); sync();
  const status = h('p', { class: 'when', role: 'status' }, state.said || '');
  const go = h('button', { type: 'submit', class: 'btn' }, 'Send to Claude');
  const off = !d.key || d.budget.left_usd <= 0;
  if (off) { go.disabled = true; status.textContent = !d.key ? 'No Anthropic key is set up yet, so nothing can be sent.' : 'Nothing is left of this month’s budget.'; }
  return h('form', { class: 'card adv-ask', 'aria-label': 'Ask Claude', onsubmit: async (ev) => {
    ev.preventDefault();
    const q = text.value.trim();
    if (q.length < 10) { status.textContent = 'Write the whole question first.'; text.focus(); return; }
    go.disabled = true; status.textContent = 'Sending…';
    const r = await post('/api/v2/advisor/ask', { question: q, model: pick.value, search: web.checked && pick.value !== 'haiku' });
    if (!r.ok) { status.textContent = r.body.error === 'no_backend' ? 'The Claude Advisor is not running.' : (r.body.error || 'Could not send it.'); go.disabled = false; return; }
    state.draft = ''; state.watch = r.body.id; state.said = `Sent. At most ${usd(r.body.estimate_max_usd)}; the answer appears below.`;
    refresh();
  } },
  h('h2', {}, 'Ask Claude'),
  h('label', { for: 'adv-ask', class: 'sr' }, 'Your question'), text,
  h('p', { class: 'when adv-hint' }, 'Claude sees only this text. Household names and dates of birth are stopped before they leave.'),
  h('div', { class: 'actions advisor-actions adv-send' }, h('div', { class: 'adv-pick' }, pick, webRow), what, go),
  status);
}

const WHO = (r, agents) => (r.agent === 'you' ? 'You' : (agents[r.agent] || r.agent));
const STATUS = { answered: 'Answered', sending: 'Waiting for Claude…', declined: 'Declined', failed: 'No answer', expired: 'Not approved in time' };
// One question asked. An answered one can be compared (7 Dec): a button sends the same words to the house's own model
// and puts its answer beside Claude's. Claude alone is the usual way; the comparison is an extra, asked for.
function logEntry(r, agents, state, refresh) {
  const name = r.model ? (MODELS.find((m) => m[0] === r.model) || [0, r.model])[1] : 'Claude';
  const has = r.id in state.local, l = state.local[r.id];
  const compare = () => {
    state.local[r.id] = null; state.opened.add(r.id); refresh();
    post('/api/v2/advisor/local', { question: r.question }).then((x) => (x.ok ? x.body : { error: x.body.error || 'The local model did not answer.' }))
      .catch(() => ({ error: 'The local model did not answer.' })).then((out) => { state.local[r.id] = out; refresh(); });
  };
  const answer = !r.answer ? null : !has ? [h('p', { class: 'when' }, 'Answer'), h('div', { class: 'advisor-a' }, r.answer),
    h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn quiet small adv-compare-btn', onclick: compare }, 'Compare with the local model'))]
    : h('div', { class: 'adv-two' },
      h('div', { class: 'adv-one adv-one-claude' }, h('h3', {}, name, h('span', { class: 'when' }, r.cost ? ` · ${usd(r.cost)}` : '')), h('div', { class: 'advisor-a' }, r.answer)),
      h('div', { class: 'adv-one adv-one-local' }, h('h3', {}, 'Local model', h('span', { class: 'when' }, l && l.seconds ? ` · ${l.model} · ${Math.round(l.seconds)} s · free` : ' · stays at home')),
        !l ? h('p', { class: 'when' }, 'Answering… It takes its turn behind your agents.') : l.error ? h('p', { class: 'when' }, l.error) : h('div', { class: 'advisor-a' }, l.answer)));
  const el = h('details', { class: `card adv-entry adv-${r.status}`, open: state.opened.has(r.id) || r.id === state.watch ? '' : null, 'data-id': r.id },
    h('summary', {}, h('span', { class: 'adv-entry-q' }, r.question),
      h('span', { class: 'when adv-entry-meta' }, [WHO(r, agents), when(r.created), STATUS[r.status] || r.status, r.model ? name : '',
        r.cost ? usd(r.cost) : ''].filter(Boolean).join(' · '))),
    h('p', { class: 'when' }, 'Question'), h('blockquote', { class: 'advisor-q' }, r.question),
    answer, r.note ? h('p', { class: 'when' }, r.note) : null);
  el.addEventListener('toggle', () => { if (el.open) state.opened.add(r.id); else { state.opened.delete(r.id); if (state.watch === r.id) state.watch = null; } });
  return el;
}

// People's names for the budgets (the advisor knows their logins).
let NAMES = {};
export async function advisorView(root) {
  let alive = true;
  const state = { draft: '', model: 'sonnet', search: false, watch: null, said: '', local: {}, opened: new Set() };
  let AGENTS = {};
  const names = Promise.all([
    getJSON('/api/v2/me/people').then((d) => { NAMES = Object.fromEntries((d.people || []).map((p) => [p.username, p.display_name])); }).catch(() => {}),
    getJSON('/api/v2/agents').then((d) => { AGENTS = Object.fromEntries((d.agents || []).map((a) => [a.name, a.display_name])); }).catch(() => {})]);
  let timer = null, quick = null;
  const title = () => h('h1', {}, 'Claude Advisor', h('span', { class: 'beta-tag' }, 'Beta'));
  root.replaceChildren(h('div', { class: 'page advisor-page' }, title(), loading()));
  async function paint() {
    let d;
    try { d = await getJSON('/api/v2/advisor'); } catch (e) {
      root.replaceChildren(h('div', { class: 'page advisor-page' }, title(),
        h('div', { class: 'empty' }, h('h1', {}, e.status === 503 ? 'Not running yet' : 'Could not load it'),
          h('p', {}, e.status === 503 ? 'The Claude Advisor starts with Logos once it is set up on the server.' : 'Try again in a moment.'))));
      return;
    }
    if (!alive) return;
    // Typing is not lost to a repaint: the words are kept as they are typed (state.draft), and the cursor is put back.
    const was = root.querySelector('#adv-ask');
    const caret = was && document.activeElement === was ? [was.selectionStart, was.selectionEnd] : null;
    if (document.activeElement?.matches?.('.advisor-page select, .advisor-page input')) return;        // (mid-choice: next time)
    const b = d.budget;
    const monthName = new Date(`${b.month}-01T12:00:00`).toLocaleDateString([], { month: 'long' });
    const used = b.limit_usd > 0 ? Math.min(1, b.spent_usd / b.limit_usd) : 1;
    const budget = h('section', { class: 'card adv-budget', 'aria-label': 'Your budget' },
      h('p', { class: 'label' }, `Your budget · ${monthName}`),
      h('p', { class: 'advisor-left' }, h('strong', {}, `${usd(b.left_usd)} left`)),
      h('span', { class: `m-bar adv-bar${used >= 0.9 ? ' hot' : ''}`, 'aria-hidden': 'true' }, h('i', { style: `width:${Math.round(used * 100)}%` })),
      h('p', { class: 'when' }, `${usd(b.spent_usd)} of ${usd(b.limit_usd)} used`),
      budgetBox(d, paint, 'mine'));
    const looked = d.everyone ? h('section', { class: 'adv-everyone' }, budgetBox(d, paint, 'everyone')) : null;
    const main = [askBox(d, state, paint)];
    state.said = '';
    if (d.pending.length) {
      main.push(h('h2', { class: 'label' }, `Your agent wants to ask (${d.pending.length})`));
      main.push(...d.pending.map((p) => pendingCard(p, paint)));
    }
    if (d.history.length) {
      main.push(h('h2', { class: 'label' }, 'Asked so far'));
      // The log as one list, its entries close together (23 Nov: they sat a section's gap apart).
      main.push(h('div', { class: 'advisor-log' }, ...d.history.map((r) => logEntry(r, AGENTS, state, paint))));
    }
    root.replaceChildren(h('div', { class: 'page advisor-page' }, h('header', {}, title()),
      h('div', { class: 'adv-cols' }, h('div', { class: 'adv-main' }, main), h('aside', { class: 'adv-side' }, [budget, looked].filter(Boolean)))));
    if (caret) { const now = root.querySelector('#adv-ask'); now.focus(); now.setSelectionRange(caret[0], caret[1]); }
    // One just sent: look again soon, until its answer is in.
    const mine = state.watch && d.history.find((r) => r.id === state.watch);
    clearTimeout(quick);
    if (mine && mine.status === 'sending') quick = setTimeout(paint, 2500);
  }
  await names;
  await paint();
  timer = setInterval(() => { if (document.visibilityState === 'visible') paint(); }, 15000);
  return () => { alive = false; clearInterval(timer); clearTimeout(quick); };
}
