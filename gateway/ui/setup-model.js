// The set-up's "The AI computer" step (11 Dec, the owner: "does the onboarding need to help set up the llama + model
// using the PowerShell script and confirm via testing?"). For whoever manages Logos, on a first run, while no model
// answers: get the one line, paste it on the PC, watch the PC appear and the model arrive, then ask the model one real
// question and see its answer and its speed. The same link, download and files as Models › Model PC (model-pc.js).
import { h, api, getJSON, isAdmin } from './util.js';
import { group, setRow, choice, intro } from './setting.js';
import { downloadWords, SYSTEMS, PASTE, firstOffer, ALSO, hereView, hereWords, HERE_PASTE } from './model-pc.js';

const PATH = '/api/v2/models/pc';
async function send(path, body) {
  const r = await api(path, { method: 'POST', body }).catch(() => null);
  return { ok: !!(r && r.ok), out: r ? await r.json().catch(() => ({})) : {} };
}

// The PC as Logos sees it now, or null (not whoever manages Logos, or Logos did not answer).
export async function modelPc() {
  if (!isAdmin()) return null;
  return getJSON(PATH).catch(() => null);
}
// The step is offered while no model answers: no PC linked, none heard, or no model on it.
export const needsModel = (v) => !!v && !(v.linked && v.heard && v.running && (v.models || []).length);

// Where the PC stands, in one word and one line each: [the PC, the model].
export function stages(v, system = 'windows') {
  const dl = (v.downloads || [])[0];
  const pc = !v.linked ? ['Not linked', system === 'linux' ? 'Get the line below, then paste it into a terminal on that computer.'
    : 'Get the line below, then paste it into PowerShell on the PC, opened as administrator.']
    : !v.heard ? ['Waiting for the PC', 'It appears here within seconds of the line being run.']
      : ['Linked', v.game ? `Paused while ${v.game} runs.` : 'It answers Logos.'];
  const model = !v.linked || !v.heard ? ['Not yet', 'After the PC is linked.']
    : dl ? [dl.state === 'done' ? 'Downloaded' : 'Downloading', `${dl.name}: ${downloadWords(dl)}`]
      : !(v.models || []).length ? firstStage(v)
        : v.running ? ['Ready', `${v.models.length} on the PC.`] : ['Starting', 'The model server is starting.'];
  return { pc, model, ready: v.linked && v.heard && v.running && (v.models || []).length > 0 && !dl };
}

// No model yet (11 Dec): the first one waits for what the PC has, then the one that fits it best is offered (or, when
// the PC does not say, the smallest); any other is under Models.
const OTHERS = 'Others: Models › Model PC › Download a model.';
function firstStage(v) {
  const f = firstOffer(v);
  if (!f) return ['None yet', 'Pick one under Models › Model PC › Download a model.'];
  if (f.state === 'waiting') return ['Not yet', f.words || 'Waiting for the PC to say what it has…'];
  return [f.model ? 'Choose one' : 'None yet', `${f.words} ${OTHERS}`];
}

export function modelStep({ alive, pc, onReady = () => {} }) {
  let v = pc;
  // (a PC with no model yet: the first one is chosen once the PC has said what it has, never here)
  const also = !(v.models || []).length && !(v.downloads || []).length ? h('input', { type: 'checkbox', id: 'sm-also', checked: '' }) : null;
  // Windows or Linux: the line differs, and where it is pasted.
  let system = v.linked && v.os === 'linux' ? 'linux' : 'windows';
  const line = h('textarea', { class: 'pc-line sm-line', readonly: '', rows: 4, hidden: '', 'aria-label': PASTE[system].box });
  const said = h('span', { class: 'when sm-said', role: 'status' });
  const copy = h('button', { type: 'button', class: 'btn sm-copy', hidden: '', onclick: async () => {
    line.focus(); line.select();
    try { await navigator.clipboard.writeText(line.value); copy.textContent = 'Copied'; } catch (e) { copy.textContent = 'Select it and copy'; }
  } }, 'Copy');
  const get = h('button', { type: 'button', class: 'btn sm-get', onclick: async () => {
    get.disabled = true; useHere.hidden = true;
    const r = await send(`${PATH}/link`, { url: location.origin, os: system, first: !!(also && also.checked) });
    if (!r.ok || !r.out.line) { get.disabled = false; said.textContent = r.out.error || 'Could not get the setup command.'; return; }
    line.value = r.out.line; line.hidden = false; copy.hidden = false; get.hidden = true;
    systemRow.hidden = true;                    // the line made is for that system
    if (also) also.disabled = true;
    said.textContent = 'Copy it now: it is not shown again.';
    look();
  } }, 'Get the line');
  const linkRow = setRow({ title: 'The line for the PC', short: PASTE[system].short, cls: 'sm-link', control: get });
  const systemRow = setRow({ title: 'System', cls: 'sm-system',
    control: choice({ name: 'sm-os', id: 'sm-os', label: 'System', options: SYSTEMS, value: system, onPick: (o) => {
      system = o;
      linkRow.querySelector('.st-short').textContent = PASTE[system].short;
      line.setAttribute('aria-label', PASTE[system].box);
      paint();
    } }) });
  // The computer Logos itself is on (22 Dec): what it has and the model that would fit it, before any PC is linked.
  // "Use this computer" makes the Linux line, to paste here; what its watcher then reports is what counts, as for any PC.
  const useHere = h('button', { type: 'button', class: 'btn sm-here-use', hidden: '', onclick: () => {
    system = 'linux';
    linkRow.querySelector('.st-short').textContent = HERE_PASTE;
    line.setAttribute('aria-label', 'The setup command, to paste into a terminal on this computer');
    systemRow.hidden = true;                    // the line asked for is the Linux one
    get.click();
  } }, 'Use this computer');
  const hereRow = setRow({ title: 'The computer Logos is on', short: '', cls: 'sm-here', control: useHere });
  hereRow.hidden = true;
  if (!v.linked) hereView().then((here) => {
    const w = alive() && !v.linked ? hereWords(here) : null;
    if (!w) return;
    word(hereRow, ['', '']); hereRow.querySelector('.st-short').textContent = w.words;
    hereRow.dataset.fit = w.model ? (w.model.fit || {}).code || '' : 'none';
    useHere.hidden = !w.model || !get.isConnected || get.hidden;
    hereRow.hidden = false;
  });
  const pcRow = setRow({ title: 'The PC', short: '', cls: 'sm-pc' });
  // The model offered first, once the PC has said what it has: asked for here.
  let offered = null;
  const fetchIt = h('button', { type: 'button', class: 'btn sm-first', hidden: '', onclick: async () => {
    if (!offered) return;
    fetchIt.disabled = true;
    const r = await send(`${PATH}/download`, { id: offered.id });
    fetchIt.disabled = false;
    if (!r.ok) { said.textContent = r.out.error || 'Could not ask.'; return; }
    if (r.out && r.out.linked != null) { v = r.out; paint(); }
  } }, 'Download');
  const modelRow = setRow({ title: 'The model', short: '', cls: 'sm-model', control: fetchIt });
  const answer = h('div', { class: 'sm-answer', role: 'status', hidden: '' });
  const ask = h('button', { type: 'button', class: 'btn sm-ask', disabled: '', onclick: async () => {
    ask.disabled = true; answer.hidden = false; answer.replaceChildren(h('span', { class: 'when' }, 'Asking…'));
    const r = await send(`${PATH}/try`);
    ask.disabled = false;
    if (!r.ok || !r.out.ok) { answer.replaceChildren(h('span', { class: 'when' }, r.out.message || 'The model did not answer.')); return; }
    const speed = [`${r.out.seconds} s`, r.out.tokens_per_s ? `${Math.round(r.out.tokens_per_s)} tokens a second` : ''].filter(Boolean).join(' · ');
    answer.replaceChildren(h('p', { class: 'sm-words' }, r.out.answer || '(no words)'), h('span', { class: 'when sm-speed' }, speed));
    ask.textContent = 'Ask again';
  } }, 'Ask it something');
  const askRow = setRow({ title: 'Does it answer?', short: 'One real question, with its answer and its speed.', cls: 'sm-try', control: ask });
  const word = (row, [w, say]) => {
    const text = row.querySelector('.st-text') || row;
    let s = row.querySelector('.st-short');
    if (!s) { s = h('span', { class: 'when st-short' }); text.append(s); }
    s.textContent = `${w}. ${say}`;
  };
  const paint = () => {
    const st = stages(v, system);
    word(pcRow, st.pc); word(modelRow, st.model);
    pcRow.dataset.state = st.pc[0]; modelRow.dataset.state = st.model[0];
    ask.disabled = !st.ready;
    onReady(st.ready);
    const f = v.linked && v.heard && !(v.downloads || []).length && !(v.models || []).length ? firstOffer(v) : null;
    offered = (f && f.model) || null;
    fetchIt.hidden = !offered;
    if (offered) fetchIt.setAttribute('aria-label', `Download ${offered.name}`);
    modelRow.dataset.first = f ? f.state : '';
    if (v.linked && v.heard) { get.hidden = true; systemRow.hidden = true; if (also) also.closest('label').hidden = true; }
    if (v.linked) hereRow.hidden = true;
  };
  async function look() {
    if (!alive()) return;
    const now = await getJSON(PATH).catch(() => null);
    if (!alive()) return;
    if (now) { v = now; paint(); }
    setTimeout(look, 4000);
  }
  paint();
  setTimeout(look, 4000);
  // 13 Dec (fresh install): someone with no such PC yet did not know they could go on. One line, the rest behind ⓘ.
  return [intro({ title: 'The AI computer', short: 'The PC that runs the agents’ AI. No PC yet? This can wait.',
    more: ['The agents think with a model on a computer of your own with a graphics card (a gaming PC works), '
      + 'so what they read and write stays at home. Until one answers, messages wait.',
    'Set it up any time: Models › Model PC.'] }),
  group('', { label: 'The AI computer', cls: 'sm-group' },
    hereRow, systemRow, linkRow,
    also ? h('label', { class: 'sm-also when', for: 'sm-also' }, also, ALSO) : null,
    line, h('div', { class: 'sm-copy-row' }, copy, said),
    pcRow, modelRow, askRow, answer)];
}
