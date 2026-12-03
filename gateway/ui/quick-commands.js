// Settings › Quick commands (Greg, 1 Dec): light commands Logos does at once, without the agent
// (gateway/fast_home_api.py). The switch for the household, the last few it did (Undo while it still can),
// and the phrases it learnt from the agent (Remove). Anyone in the household sees and changes them.
import { h, api, getJSON, when, loading, emptyState } from './util.js';
import { setRow, explain } from './setting.js';

const PATH = '/api/v2/quick-commands';
const SOURCE = { learned: 'Learnt from the agent', corrected: 'Corrected by you', blocked: 'Undone twice' };

export function quickCommandsPage(body) {
  let alive = true, data = null, timer = null;
  const msg = h('p', { class: 'when', role: 'status' });
  const sw = h('input', { type: 'checkbox', id: 'qc-on', role: 'switch', 'aria-describedby': 'qc-on-help', onchange: async (e) => {
    e.target.disabled = true;
    await send('PUT', PATH, { enabled: e.target.checked }, e.target.checked ? 'Quick commands are on.' : 'Quick commands are off: the agent does every request.');
    e.target.disabled = false;
  } });
  const recent = h('div', { class: 'rows qc-recent' }, loading('rows', 2));
  const phrases = h('div', { class: 'rows qc-phrases' }, loading('rows', 2));
  body.replaceChildren(h('section', { 'aria-label': 'Quick commands' },
    setRow({ title: 'Quick commands', labelFor: 'qc-on', cls: 'qc-switch', short: 'Simple light commands done at once, without the agent.',
      more: ['Simple light commands (“kitchen lights off”, “dim the lounge”, “is the hall light on?”) are done at once, at the speaker and in the chat, without waiting for the agent. Say “undo” or “no, the lounge” within two minutes to put one right.',
        h('p', { id: 'qc-on-help' }, 'Off: the agent works out every request itself, a little slower.')],
      control: h('label', { class: 'switch' }, sw, h('span', { class: 'switch-track', 'aria-hidden': 'true' })) }),
    h('h3', { class: 'label' }, 'Last quick commands'), recent,
    explain(h('div', {}, h('h3', { class: 'label' }, 'Learnt phrases'), phrases), { short: 'Done at once next time. Remove one to let the agent decide.',
      more: 'Words the agent turned into a light command, done at once next time. Remove one to let the agent work it out again.' }),
    msg));

  async function send(method, path, payload, done) {
    msg.textContent = 'Saving…';
    const r = await api(path, { method, body: payload }).catch(() => null);
    const out = r ? await r.json().catch(() => ({})) : {};
    if (out.phrases) { data = out; draw(); }
    if (!r || !r.ok) { msg.textContent = out.message || 'That did not work just now.'; return false; }
    msg.textContent = out.message || done;
    return true;
  }

  function recentRow(a) {
    const said = [when(a.at), a.who, a.undone ? 'undone' : ''].filter(Boolean).join(' · ');
    return h('div', { class: 'row-item qc-row', 'data-id': a.id },
      h('span', { class: 'row-main' }, h('strong', {}, a.does),
        h('span', { class: 'when block' }, `“${a.phrase}” · ${said}`)),
      a.can_undo ? h('button', { type: 'button', class: 'btn small quiet', 'aria-label': `Undo ${a.does}`, onclick: async (e) => {
        e.target.disabled = true;
        if (!await send('POST', `${PATH}/undo`, { id: a.id }, 'Put back.')) e.target.disabled = false;
      } }, 'Undo') : null);
  }

  function phraseRow(p) {
    return h('div', { class: 'row-item qc-row', 'data-key': p.key },
      h('span', { class: 'row-main' }, h('strong', {}, `“${p.phrase}”`),
        h('span', { class: 'when block' }, [p.does, SOURCE[p.source] || '', p.uses ? `used ${p.uses} time${p.uses === 1 ? '' : 's'}` : ''].filter(Boolean).join(' · '))),
      h('button', { type: 'button', class: 'btn small quiet danger', 'aria-label': `Remove ${p.phrase}`, onclick: async (e) => {
        e.target.disabled = true;
        if (!await send('POST', `${PATH}/forget`, { key: p.key }, 'Removed.')) e.target.disabled = false;
      } }, 'Remove'));
  }

  function draw() {
    if (!data || !alive) return;
    sw.checked = !!data.enabled;
    sw.disabled = !data.house;
    if (!data.house) msg.textContent = 'Home Assistant is not on for your household, so there are no quick commands.';
    recent.replaceChildren(...(data.recent.length ? data.recent.map(recentRow)
      : [emptyState({ icon: 'bulb', heading: 'None yet', text: 'Light commands done at once show here for a while.' })]));
    phrases.replaceChildren(...(data.phrases.length ? data.phrases.map(phraseRow)
      : [h('p', { class: 'none' }, 'Nothing learnt yet.')]));
  }

  const load = () => getJSON(PATH).then((d) => { data = d; draw(); })
    .catch(() => recent.replaceChildren(h('p', { class: 'none' }, 'Quick commands could not be loaded just now.')));
  load();
  timer = setInterval(() => { if (alive && document.visibilityState === 'visible') load(); }, 20000);   // Undo goes when the window ends
  return () => { alive = false; clearInterval(timer); };
}

// "On" / "Off": the row's value in Settings.
export async function quickCommandsSummary() {
  const d = await getJSON(PATH);
  return !d.house ? 'Not available' : d.enabled ? 'On' : 'Off';
}
