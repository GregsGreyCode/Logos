// Routines › Ready-made (7 Dec, from the owner: "an easy way for users to see what the automatically understood commands
// that Logos can achieve are and where they can find them ... user modifiable"). What Logos answers by itself, without
// the model (timers, the time and the volume, lists, lights, scenes, undo, the robot vacuum), one card each: where it
// works, an example or two, how many of the household's own wordings it has. A card opens a sheet: examples, the
// household's wordings (each with Remove), Add a way to say it, and the sentences it understands. A wording is the
// person's own sentence with the same blanks ("countdown {time}" means "set a timer for {time}"); the blanks it needs
// are chips to tap, and what they type is checked as they type (the same check as Save, gateway/understood.py).
// The household's quick commands (Settings › Quick commands' list until 7 Dec) are rows of "When you say" (7 Dec), and
// open their own page from quick-commands.js. Anyone in the household may change these (the server checks again).
// 7 Dec: the section is called Ready-made on the page.
import { h, api, sheet, formSheet } from './util.js';
import { quickCommandHref } from './quick-commands.js';

export const UNDERSTOOD = '/api/v2/understood';
// Someone who manages several households works on the one chosen on the page (7 Dec: "specific household choices"):
// every call names it; for everyone else the server's own choice, their household.
export const understoodUrl = (hid, path = '') => `${UNDERSTOOD}${path}${hid ? `?household=${encodeURIComponent(hid)}` : ''}`;
const at = (u, path) => understoodUrl((u.households || []).length > 1 ? u.household : '', path);
const quoted = (s) => `“${s}”`;
const cap = (s) => String(s || '').charAt(0).toUpperCase() + String(s || '').slice(1);

async function send(method, url, payload) {
  const r = await api(url, { method, body: payload }).catch(() => null);
  const out = r ? await r.json().catch(() => ({})) : {};
  return { ok: !!(r && r.ok), status: r ? r.status : 0, out };
}

// A sentence with its blanks marked: "set a timer for {time}".
export function said(text) {
  return h('span', { class: 'bi-say' }, ...String(text).split(/(\{[a-z]+\})/).filter(Boolean)
    .map((p) => (/^\{[a-z]+\}$/.test(p) ? h('span', { class: 'bi-blank' }, p) : p)));
}
const withSamples = (u, text) => String(text).replace(/\{([a-z]+)\}/g, (_, b) => ((u.blanks || {})[b] || {}).sample || b);

// Ready-made: one row per kind. `ctx`: { redraw, say }.
export function builtInItems(u, ctx) {
  if (!u) return [];
  return (u.kinds || []).map((k) => {
    const mine = (u.wordings || []).filter((w) => w.kind === k.id);
    return { key: `built:${k.id}`, agent: null, name: k.title, when: k.where_words,
      does: k.examples.slice(0, 2).map(quoted).join(' · '), who: '', last: null, on: null, cls: 'rc-bi',
      note: mine.length ? `${mine.length} wording${mine.length === 1 ? '' : 's'}` : '',
      words: [...k.examples, ...k.sentences.map((s) => s.say), ...mine.map((w) => w.say)].join(' '),
      open: () => openKind(u, k, ctx) };
  });
}

// The household's quick commands, as rows of "When you say" (7 Dec): the phrases, what it does, whose ("Household", or
// the household's name for someone who manages several), how often used, and "learned" when the agent taught it
// ("learned from a retry" when one of its wordings was a request said again, 7 Dec).
export function quickItems(u) {
  if (!u) return [];
  const hh = (u.households || []).length > 1 ? ((u.households.find((x) => x.id === u.household) || {}).name || 'Household') : 'Household';
  return (u.commands || []).filter((c) => (c.phrases || []).length).map((c) => {
    const ps = c.phrases.map((p) => quoted(p.phrase));
    const learned = c.agent && ['learned', 'corrected'].includes(c.source);
    // 7 Dec: a wording learnt when a request was said again (speaker test learn_from_retries); Remove is on its page.
    const retry = c.phrases.some((p) => p.source === 'retry');
    // "Office lights on, 80%"; a scene or a list says which: "Relax in the lounge · scene".
    const does = `${cap(c.what)}${/^(on|off)\b/.test(c.how) ? ' ' : ' · '}${c.how}`;
    return { key: `quick:${c.id}`, agent: null, name: cap(c.phrases[0].phrase),
      when: ps.slice(0, 2).join(' or ') + (ps.length > 2 ? ` +${ps.length - 2} more` : ''),
      does,
      // As a row of the sentence shape (routines-home.js): the phrase, one step, tagged as the household's.
      trigger: { glyph: 'mic', text: `${ps[0]}${ps.length > 1 ? ` +${ps.length - 1}` : ''}` },
      steps: [{ glyph: /scene/.test(c.how) ? 'scene' : /list/.test(c.how) ? 'list_add' : 'lights', text: does }], tag: hh,
      who: 'Any household agent', last: null, on: null, cls: 'rc-quick', href: quickCommandHref(c.id, (u.households || []).length > 1 ? u.household : ''),
      note: [c.uses ? `used ${c.uses.toLocaleString()}×` : '', retry ? 'learned from a retry' : learned ? 'learned' : ''].filter(Boolean).join(' · '),
      words: c.phrases.map((p) => p.phrase).join(' ') };
  });
}

// One kind: what it understands, and the household's wordings of it.
export function openKind(u, k, ctx) {
  const box = h('div', { class: 'bi-sheet' });
  const status = h('p', { class: 'when bi-status', role: 'status' });
  const kind = () => (u.kinds || []).find((x) => x.id === k.id) || k;
  const row = (w) => h('li', { class: 'bi-wording', 'data-id': w.id },
    h('span', { class: 'bi-wording-text' }, said(quoted(w.say)), h('span', { class: 'when bi-means' }, 'means ', said(w.means_say))),
    u.can_edit ? h('button', { type: 'button', class: 'btn quiet bi-remove', 'aria-label': `Remove ${quoted(w.say)}`, onclick: async (e) => {
      e.currentTarget.disabled = true;
      status.textContent = 'Saving…';
      const { ok, out } = await send('DELETE', at(u, `/wordings/${encodeURIComponent(w.id)}`));
      if (!ok && out.error !== 'refused') { status.textContent = out.message || 'That did not work just now.'; draw(); return; }
      if (out.kinds) Object.assign(u, out);
      else u.wordings = (u.wordings || []).filter((x) => x.id !== w.id);
      draw(); ctx.redraw();
      status.textContent = `Removed ${quoted(w.say)}.`;
    } }, 'Remove') : null);
  function draw() {
    const kk = kind();
    const mine = (u.wordings || []).filter((w) => w.kind === kk.id);
    box.replaceChildren(
      h('p', { class: 'when bi-where' }, kk.where_words),
      h('h3', { class: 'bi-h' }, 'For example'),
      h('ul', { class: 'bi-list bi-examples' }, ...kk.examples.map((e) => h('li', {}, quoted(e)))),
      h('h3', { class: 'bi-h' }, 'Your wordings'),
      mine.length ? h('ul', { class: 'bi-list bi-wordings' }, ...mine.map(row)) : h('p', { class: 'when bi-none' }, 'None yet.'),
      u.can_edit ? h('button', { type: 'button', class: 'btn bi-add', onclick: () => addWording(u, kk, { ...ctx, after: () => { draw(); ctx.redraw(); } }) }, 'Add a way to say it') : null,
      status,
      h('h3', { class: 'bi-h' }, 'It understands'),
      h('ul', { class: 'bi-list bi-sentences' }, ...kk.sentences.map((s) => h('li', { 'data-id': s.id }, said(s.say)))));
  }
  draw();
  sheet({ title: k.title, body: box });
}

// Add a way to say it: the meaning picked, the wording typed (its blanks as chips), checked as it is typed.
function addWording(u, k, ctx) {
  const first = k.sentences.find((s) => s.blanks.length) || k.sentences[0];
  const pick = h('select', { id: 'bi-means', class: 'bi-means-pick', 'aria-label': 'What it means' },
    ...k.sentences.map((s) => h('option', { value: s.id, selected: s === first ? '' : null }, s.say)));
  const input = h('input', { type: 'text', id: 'bi-say', class: 'bi-say-input', maxlength: '80', autocomplete: 'off', spellcheck: 'false',
    autocapitalize: 'none', enterkeyhint: 'done', 'aria-label': 'You say', placeholder: 'Your words' });
  const chips = h('div', { class: 'bi-chips', role: 'group', 'aria-label': 'Blanks to put in' });
  const check = h('p', { class: 'when bi-check', role: 'status', 'aria-live': 'polite' });
  const sentence = () => k.sentences.find((s) => s.id === pick.value) || first;
  let problem = null, seq = 0, timer = 0, form = null;
  const insert = (b) => {
    const t = `{${b}}`, v = input.value;
    const at = input.selectionStart ?? v.length, end = input.selectionEnd ?? at;
    const before = v.slice(0, at), after = v.slice(end);
    const pad1 = before && !/\s$/.test(before) ? ' ' : '', pad2 = after && !/^\s/.test(after) ? ' ' : '';
    input.value = `${before}${pad1}${t}${pad2}${after}`;
    const pos = `${before}${pad1}${t}`.length;
    input.focus();
    try { input.setSelectionRange(pos, pos); } catch (e) { /* not every input keeps a cursor */ }
    input.dispatchEvent(new Event('input', { bubbles: true }));
  };
  const drawChips = () => {
    const s = sentence();
    chips.replaceChildren(...s.blanks.map((b) => h('button', { type: 'button', class: 'act-chip bi-chip', 'data-blank': b,
      'aria-label': `Put in {${b}}: ${((u.blanks || {})[b] || {}).label || b}`, title: ((u.blanks || {})[b] || {}).label || '', onclick: () => insert(b) }, `{${b}}`)));
    chips.hidden = !s.blanks.length;
  };
  const runCheck = () => {
    clearTimeout(timer);
    problem = null;
    const say = input.value.trim();
    if (form) form.refresh();
    if (!say) { check.textContent = ''; return; }
    check.textContent = 'Checking…';
    timer = setTimeout(async () => {
      const n = ++seq;
      const { ok, out } = await send('POST', at(u, '/check'), { means: pick.value, say });
      if (n !== seq) return;
      problem = ok ? (out.problem || '') : null;
      check.classList.toggle('bi-bad', !!(ok && out.problem));
      check.textContent = !ok ? 'That could not be checked just now.'
        : out.problem || `${quoted(withSamples(u, say))} will mean ${quoted(withSamples(u, sentence().say))}.`;
      if (form) form.refresh();
    }, 300);
  };
  pick.addEventListener('change', () => { drawChips(); runCheck(); });
  input.addEventListener('input', runCheck);
  drawChips();
  form = formSheet({ title: 'Add a way to say it', cls: 'bi-add-sheet', focus: input,
    body: [h('label', { for: 'bi-means', class: 'field-label' }, 'It means'), pick,
      h('label', { for: 'bi-say', class: 'field-label' }, 'You say'), input, chips, check],
    ready: () => !!input.value.trim() && !problem,
    onSave: async ({ msg }) => {
      const say = input.value.trim();
      msg.textContent = 'Saving…';
      const { ok, out } = await send('POST', at(u, '/wordings'), { means: pick.value, say });
      if (!ok) { msg.textContent = ''; check.textContent = ''; return out.message || 'That did not save just now.'; }
      Object.assign(u, out);
      ctx.after();
      ctx.say(`Saved: ${quoted(say)}.`);
      return true;
    } });
}
