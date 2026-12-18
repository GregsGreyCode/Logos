// Models › Manage › Model fixes (15 Dec, gateway/model_profiles.py, docs/model-profiles.md): each model profile, the one
// the agents use now and the testing ground's candidates first, with its fixes as rows. A fix the model guard applies has
// a switch, saved at once in place (the page keeps its place and the focus); what, why and since are behind its ⓘ, and
// the short line says how often it acted this week. For whoever manages Logos.
// Model improvement (15 Dec, gateway/model_improvement.py), only while it is on: a fix a review proposed is a "Proposed"
// row in its profile's panel, the reviewer's reasoning behind its ⓘ, with Approve and Reject (answered in place: the row
// becomes the fix, or says Rejected); and one "Last review" line, when, by which reviewer, how many patterns.
// 18 Dec: a review may also propose one setting of a candidate on the model PC (kind pc_config): a Proposed row in that
// model's profile panel too; approved, it is tried on the next test night with and without, and kept only if it helps.
// Answered ones stay a fortnight as a row saying what came of it (gateway/model_improvement.py config_rows).
import { h, api, getJSON, modelName, clockTime } from './util.js';
import { setRow, toggle, button } from './setting.js';
import { panel } from './models-ui.js';

const PATH = '/api/v2/models/profiles';
const MONTH = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const day = (ts) => { const d = new Date(ts * 1000); return `${d.getDate()} ${MONTH[d.getMonth()]}`; };
const num = (n) => Number(n).toLocaleString('en-GB');

// What a fix did this week, in a few words; where a fix that is not the guard's lives.
function shortOf(f) {
  if (f.kind === 'rule') return 'In instructions';
  if (f.kind === 'pc') return 'On the model PC';
  if (!f.on) return 'Off';
  const n = f.acted || 0;
  if (f.does === 'heal_tool_calls') return n ? `${num(n)} healed` : 'None to heal';
  if (f.does === 'loop_watch') return n ? `${num(n)} cut` : 'No loops';
  return n ? `${num(n)} request${n === 1 ? '' : 's'}` : 'Not used';
}

// How a fix in use does in real use (Model improvement on): its judgement in a word or two, the counts behind the ⓘ.
const USE = { keep: 'fine in use', watch: 'too little use to judge', doubtful: 'doubtful in use' };
const useShort = (f) => (f.on && f.use ? ` · ${USE[f.use.verdict] || ''}` : '');
function useMore(f) {
  const lines = [];
  if (f.on && f.use) {
    lines.push(`In real use: ${f.use.line}.`, ...(f.use.details || []));
    if (f.use.suggest) lines.push(f.use.suggest);
  }
  const pr = f.proof;
  if (pr && pr.verdict === 'due') lines.push('To be proven again, with and without it, on the next test night.');
  else if (pr && pr.verdict) lines.push(`Last proof${pr.at ? ` (${day(pr.at)})` : ''}: ${pr.verdict === 'proven' ? 'it helps' : pr.verdict === 'dropped' ? 'no help' : 'not settled'}${pr.why ? `, ${pr.why}` : ''}.`);
  return lines;
}
const weekOf = (f) => (f.kind === 'rule' || f.kind === 'pc' || !f.on ? shortOf(f) : `${shortOf(f)} this week`) + useShort(f);

function moreOf(f, names) {
  const lines = [f.what];
  if (f.why) lines.push(`Why: ${f.why}.`);
  if (f.since) lines.push(`Since ${f.since}.`);
  if (f.from) lines.push(`The same fix as ${names[f.from] || f.from}'s.`);
  if (f.models && f.models.length) lines.push(`Only for ${f.models.map(modelName).join(', ')}.`);
  if (f.on !== f.default_on) lines.push(`${f.default_on ? 'Switched off' : 'Switched on'}${f.changed ? ` by ${f.changed.by || 'an admin'} on ${day(f.changed.at)}` : ''}; the profile has it ${f.default_on ? 'on' : 'off'}.`);
  return [...lines, ...useMore(f)];
}

const PROPOSALS = '/api/v2/models/proposals';
const pct = (x) => `${Math.round(Number(x || 0) * 100)}%`;
const setWords = (s) => Object.entries(s || {}).map(([k, v]) => (v && typeof v === 'object'
  ? `${k.replace(/_/g, ' ')}: ${setWords(v)}` : `${k.replace(/_/g, ' ')} ${v}`)).join(', ');

// What a proposed fix would change, in a few words.
function proposedShort(p, fixes) {
  if (p.kind === 'pc_config') return `Proposed · on the model PC, for ${modelName(p.model)}`;
  const target = p.kind === 'settings' ? (fixes.find((f) => f.id === p.fix) || { name: p.fix }) : null;
  return target ? `Proposed · new settings for ${target.name}` : 'Proposed · a new fix';
}

function proposedMore(p) {
  if (p.kind === 'pc_config') return configMore(p);
  const lines = [p.what];
  if (p.why) lines.push(`Why: ${p.why}.`);
  const pat = p.pattern || {};
  if (pat.title) lines.push(`Pattern: ${pat.title} (${pat.verdict === 'setup' ? `our setup${pat.setup_part ? `: ${pat.setup_part}` : ''}` : pat.verdict === 'model' ? 'the model' : 'unclear'}, ${pct(pat.confidence)} sure).`);
  for (const e of (pat.evidence || []).slice(0, 3)) lines.push(`· ${e}`);
  if (p.reasoning) lines.push(p.reasoning);
  const st = setWords(p.settings);
  if (st) lines.push(`Settings: ${st}.`);
  if (p.models && p.models.length) lines.push(`Only for ${p.models.map(modelName).join(', ')}.`);
  if (p.model) lines.push(`Proven on ${modelName(p.model)}, with and without it, on the next test night.`);
  return lines.filter(Boolean);
}

// A candidate's PC setting: what it changes, why, and how it is tried; the agents' model is never changed by it.
const AIM = { drops: 'fewer dropped or timed-out requests', speed: 'faster replies' };
function configMore(p) {
  const lines = [p.what];
  if (p.why) lines.push(`Why: ${p.why}.`);
  const pat = p.pattern || {};
  if (pat.title) lines.push(`Pattern: ${pat.title} (${pat.verdict === 'setup' ? `our setup${pat.setup_part ? `: ${pat.setup_part}` : ''}` : pat.verdict === 'model' ? 'the model' : 'unclear'}, ${pct(pat.confidence)} sure).`);
  for (const e of (pat.evidence || []).slice(0, 3)) lines.push(`· ${e}`);
  if (p.reasoning) lines.push(p.reasoning);
  lines.push(`Tried on ${modelName(p.model)} on the next test night, with and without it; kept only for ${AIM[p.aim] || AIM.drops}, with the checks no worse.`);
  lines.push('The agents\' own model is never changed by this.');
  return lines.filter(Boolean);
}

// An answered PC setting: what came of it, in a few words, the proof behind the ⓘ.
function configShort(c) {
  if (c.state === 'approved') return 'Approved · tried on the next test night';
  if (c.state === 'proven') return c.applied ? 'Kept · now its setting on the model PC' : 'Helped · change it on Models › Model PC';
  return c.suggest ? 'Not tried · change it on Models › Model PC' : 'Dropped · no help';
}
function configDone(c) {
  const lines = [c.what];
  if (c.why) lines.push(`Why: ${c.why}.`);
  const pr = c.proof || {};
  if (pr.why) lines.push(`${c.at ? `${day(c.at)}: ` : ''}${pr.why}${pr.pairs ? ` (${pr.pairs} pair${pr.pairs === 1 ? '' : 's'})` : ''}.`);
  return lines.filter(Boolean);
}

const sampleWords = (s) => Object.entries(s || {}).map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`).join(', ');

function profilePanel(p, names) {
  const status = h('p', { class: 'when mf-status', role: 'status' });
  const tag = p.in_use ? h('span', { class: 'm-tag ok mf-tag' }, 'In use')
    : p.candidates.length ? h('span', { class: 'm-tag mf-tag', title: p.candidates.map(modelName).join(', ') }, 'Candidate') : null;
  const why = [p.id === 'default' ? 'For any model no other profile names.' : `For ${p.models.join(', ')}.`];
  if (p.candidates.length) why.push(`Tested as a candidate: ${p.candidates.map(modelName).join(', ')}.`);
  const think = sampleWords(p.sampling && p.sampling.thinking), quick = sampleWords(p.sampling && p.sampling.no_thinking);
  if (think || quick) why.push(`Sampling: ${think || 'the server\'s own'}; with thinking off, ${quick || 'the server\'s own'}.`);
  if (p.thinking_levels && p.thinking_levels.length) why.push(`Thinking levels it takes: ${p.thinking_levels.join(', ')}.`);
  const fixRow = (f) => {
    let row = null, saving = false;
    // Saved at once; the switch keeps the focus (not disabled meanwhile: that would drop it), a second tap waits.
    const sw = f.does ? toggle({ label: `${f.name} for ${p.name}`, checked: f.on, onChange: async (on) => {
      if (saving) { sw.input.checked = !on; return; }
      saving = true;
      status.textContent = '';
      const r = await api(`${PATH}/${encodeURIComponent(p.id)}/fixes/${encodeURIComponent(f.id)}`, { method: 'PUT', body: { on } }).catch(() => null);
      const out = r ? await r.json().catch(() => ({})) : {};
      saving = false;
      if (!r || !r.ok) { sw.input.checked = !on; status.classList.remove('mf-ok'); status.textContent = out.error || 'That did not save just now.'; return; }
      const now = ((out.profiles || []).find((x) => x.id === p.id) || { fixes: [] }).fixes.find((x) => x.id === f.id);
      if (now) Object.assign(f, now);
      row.classList.toggle('mf-off', !f.on);
      row.classList.toggle('mf-doubt', !!(f.on && f.use && f.use.verdict === 'doubtful'));
      const short = row.querySelector('.st-short');
      if (short) { short.textContent = shortOf(f) + useShort(f); short.title = weekOf(f); }
      const more = row.querySelector(':scope > .st-more');
      if (more) more.replaceChildren(...moreOf(f, names).map((t) => h('p', {}, t)));
      syncAgain();
    } }) : null;
    // A doubtful fix: proven again on the next test night, with and without it, if the owner asks. Never switched by
    // itself. The button is there exactly when the server would take it (can_reprove: on, doubtful, not waiting).
    const doubt = !!(f.on && f.use && f.use.verdict === 'doubtful');
    let again = null;
    const acts = h('div', { class: 'mf-acts' });
    const syncAgain = () => {
      if (f.can_reprove && !again) { again = makeAgain(); acts.prepend(again); }
      else if (!f.can_reprove && again) { again.remove(); again = null; }
    };
    const makeAgain = () => {
      const b = button('Prove again', async () => {
        status.textContent = '';
        const r = await api(`${PATH}/${encodeURIComponent(p.id)}/fixes/${encodeURIComponent(f.id)}/reprove`, { method: 'POST', body: {} }).catch(() => null);
        const out = r ? await r.json().catch(() => ({})) : {};
        if (!r || !r.ok) { status.classList.remove('mf-ok'); status.textContent = out.error || 'That did not save just now.'; return; }
        status.classList.add('mf-ok');
        const now = ((out.profiles || []).find((x) => x.id === p.id) || { fixes: [] }).fixes.find((x) => x.id === f.id);
        if (now) Object.assign(f, now); else { f.proof = { verdict: 'due' }; f.can_reprove = false; }
        syncAgain();
        const more = row.querySelector(':scope > .st-more');
        if (more) more.replaceChildren(...moreOf(f, names).map((t) => h('p', {}, t)));
        status.textContent = `${f.name}: proven again on the next test night.`;
        if (sw) sw.input.focus({ preventScroll: true });
      }, { cls: 'mf-reprove', attrs: { 'aria-label': `Prove ${f.name} again` } });
      return b;
    };
    if (sw) acts.append(sw);
    syncAgain();
    // A fix judged in use may come to need the button (switched on again): its switch sits with room for it.
    const control = f.use || again ? acts : sw;
    row = setRow({ title: f.name, short: shortOf(f) + useShort(f), more: moreOf(f, names), control, cls: `mf-fix${f.on ? '' : ' mf-off'}${doubt ? ' mf-doubt' : ''}`, attrs: { 'data-fix': f.id } });
    const sh = row.querySelector('.st-short'); if (sh) sh.title = weekOf(f);
    return row;
  };
  const rows = p.fixes.map(fixRow);
  // A proposed fix: Approve or Reject, answered in place (the row becomes the fix it made, or says Rejected).
  const proposedRow = (q) => {
    let busy = false, row = null;
    const answer = async (decide) => {
      if (busy) return;
      busy = true;
      status.textContent = '';
      const r = await api(`${PROPOSALS}/${encodeURIComponent(q.id)}`, { method: 'POST', body: { decide } }).catch(() => null);
      const out = r ? await r.json().catch(() => ({})) : {};
      busy = false;
      if (!r || !r.ok) { status.classList.remove('mf-ok'); status.textContent = out.error || 'That did not save just now.'; return; }
      status.classList.toggle('mf-ok', !out.warning);
      const now = q.kind === 'pc_config' ? null : ((out.profiles || []).find((x) => x.id === p.id) || { fixes: [] }).fixes.find((x) => x.id === q.fix);
      // New settings for a fix it has: that fix's row is drawn again, and this one says Approved. A new fix: this row is it.
      const had = now && q.fix && list.querySelector(`.st-row[data-fix="${CSS.escape(q.fix)}"]`);
      if (had) had.replaceWith(fixRow(now));
      const next = decide === 'approve' && now && !had ? fixRow(now)
        : setRow({ title: q.name, short: decide === 'approve' ? (q.kind === 'pc_config' ? 'Approved · tried on the next test night' : 'Approved') : 'Rejected',
          more: proposedMore(q), cls: 'mf-fix mf-answered', attrs: { 'data-proposal': q.id } });
      row.replaceWith(next);
      const focus = next.querySelector('[role="switch"], .st-info');
      if (focus) focus.focus({ preventScroll: true });
      status.textContent = out.warning ? `${q.name}: ${out.warning}`
        : decide === 'approve' ? (q.kind === 'pc_config' ? `${q.name}: tried on ${modelName(q.model)} on the next test night.` : `${q.name}: on now; proven on the next test night.`)
          : `${q.name}: rejected.`;
    };
    const acts = h('div', { class: 'mf-acts' },
      button('Approve', () => answer('approve'), { cls: 'mf-approve', attrs: { 'aria-label': `Approve ${q.name}` } }),
      button('Reject', () => answer('reject'), { cls: 'mf-reject', attrs: { 'aria-label': `Reject ${q.name}` } }));
    row = setRow({ title: q.name, short: proposedShort(q, p.fixes), more: proposedMore(q), control: acts, cls: 'mf-fix mf-proposed', attrs: { 'data-proposal': q.id } });
    return row;
  };
  rows.push(...(p.proposed || []).map(proposedRow));
  rows.push(...(p.configs || []).map((c) => setRow({ title: c.name, short: configShort(c), more: configDone(c),
    cls: `mf-fix mf-config${c.state === 'dropped' ? ' mf-off' : ''}`, attrs: { 'data-config': c.id } })));
  const list = h('div', { class: 'st-list mf-list' }, rows);
  return panel({ id: `fixes-${p.id}`, title: p.name, sub: 'this week', cols: 4, label: `${p.name} fixes`, cls: `mf-profile${p.in_use ? ' mf-in-use' : ''}`, why,
    acts: [tag], body: [list, status] });
}

export function modelFixesPanels(v) {
  const names = Object.fromEntries((v.profiles || []).map((p) => [p.id, p.name]));
  const imp = v.improvement || {};
  return (v.profiles || []).map((p) => profilePanel(p, names));
}

// The panels, or none: only whoever manages Logos may read them.
export async function modelFixes() {
  let v;
  try { v = await getJSON(PATH); } catch (e) { return []; }
  return modelFixesPanels(v);
}
