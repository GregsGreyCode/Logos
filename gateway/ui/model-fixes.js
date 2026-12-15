// Models › Manage › Model fixes (15 Dec, gateway/model_profiles.py, docs/model-profiles.md): each model profile, the one
// the agents use now and the testing ground's candidates first, with its fixes as rows. A fix the model guard applies has
// a switch, saved at once in place (the page keeps its place and the focus); what, why and since are behind its ⓘ, and
// the short line says how often it acted this week. For whoever manages Logos.
import { h, api, getJSON, modelName } from './util.js';
import { setRow, toggle } from './setting.js';
import { panel } from './models-ui.js';

const PATH = '/api/v2/models/profiles';
const MONTH = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const day = (ts) => { const d = new Date(ts * 1000); return `${d.getDate()} ${MONTH[d.getMonth()]}`; };
const num = (n) => Number(n).toLocaleString('en-GB');

// What a fix did this week, in a few words; where a fix that is not the guard's lives.
function shortOf(f) {
  if (f.kind === 'rule') return 'In the agents\' instructions';
  if (f.kind === 'pc') return 'On the model PC';
  if (!f.on) return 'Off';
  const n = f.acted || 0;
  if (f.does === 'heal_tool_calls') return n ? `${num(n)} healed this week` : 'None to heal this week';
  if (f.does === 'loop_watch') return n ? `${num(n)} cut this week` : 'No loops this week';
  return n ? `${num(n)} request${n === 1 ? '' : 's'} this week` : 'Not used this week';
}

function moreOf(f, names) {
  const lines = [f.what];
  if (f.why) lines.push(`Why: ${f.why}.`);
  if (f.since) lines.push(`Since ${f.since}.`);
  if (f.from) lines.push(`The same fix as ${names[f.from] || f.from}'s.`);
  if (f.models && f.models.length) lines.push(`Only for ${f.models.map(modelName).join(', ')}.`);
  if (f.on !== f.default_on) lines.push(`${f.default_on ? 'Switched off' : 'Switched on'}${f.changed ? ` by ${f.changed.by || 'an admin'} on ${day(f.changed.at)}` : ''}; the profile has it ${f.default_on ? 'on' : 'off'}.`);
  return lines;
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
  const rows = p.fixes.map((f) => {
    let row = null, saving = false;
    // Saved at once; the switch keeps the focus (not disabled meanwhile: that would drop it), a second tap waits.
    const sw = f.does ? toggle({ label: `${f.name} for ${p.name}`, checked: f.on, onChange: async (on) => {
      if (saving) { sw.input.checked = !on; return; }
      saving = true;
      status.textContent = '';
      const r = await api(`${PATH}/${encodeURIComponent(p.id)}/fixes/${encodeURIComponent(f.id)}`, { method: 'PUT', body: { on } }).catch(() => null);
      const out = r ? await r.json().catch(() => ({})) : {};
      saving = false;
      if (!r || !r.ok) { sw.input.checked = !on; status.textContent = out.error || 'That did not save just now.'; return; }
      const now = ((out.profiles || []).find((x) => x.id === p.id) || { fixes: [] }).fixes.find((x) => x.id === f.id);
      if (now) Object.assign(f, now);
      row.classList.toggle('mf-off', !f.on);
      const short = row.querySelector('.st-short');
      if (short) short.textContent = shortOf(f);
      const more = row.querySelector(':scope > .st-more');
      if (more) more.replaceChildren(...moreOf(f, names).map((t) => h('p', {}, t)));
    } }) : null;
    row = setRow({ title: f.name, short: shortOf(f), more: moreOf(f, names), control: sw, cls: `mf-fix${f.on ? '' : ' mf-off'}`, attrs: { 'data-fix': f.id } });
    return row;
  });
  return panel({ id: `fixes-${p.id}`, title: p.name, cols: 4, label: `${p.name} fixes`, cls: `mf-profile${p.in_use ? ' mf-in-use' : ''}`, why,
    acts: [tag], body: [h('div', { class: 'st-list mf-list' }, rows), status] });
}

export function modelFixesPanels(v) {
  const names = Object.fromEntries((v.profiles || []).map((p) => [p.id, p.name]));
  return (v.profiles || []).map((p) => profilePanel(p, names));
}

// The panels, or none: only whoever manages Logos may read them.
export async function modelFixes() {
  let v;
  try { v = await getJSON(PATH); } catch (e) { return []; }
  return modelFixesPanels(v);
}
