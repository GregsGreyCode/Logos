// Settings › Speaker: the wake words. The names each agent wakes to, one row an agent (your own agents' rows open
// their settings, to rename them); whoever may tune them also sees each name's strictness now (its sensitivity), its
// bounds and recent misses (levels only), behind ⓘ, and Reset.
import { h, api, getJSON, loading, ask } from './util.js';
import { setRow, group, actionRow, openRow } from './setting.js';

const BASE = '/api/v2/voice-learn';
const when = (at) => new Date(at * 1000).toLocaleString([], { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });

// [the names' group, the tuning's block], filled when loaded.
export function wakeWordsGroups() {
  const alive = true;
  const wakeList = h('div', {}, loading('rows', 2));
  const wakeNames = group('Wake words', { label: 'Wake words', list: wakeList });
  const wakeBox = h('section', { class: 'st-block', 'aria-label': 'Wake word sensitivity', hidden: true });

  async function names(d) {
    const phrases = (d && d.phrases) || [];
    const ag = await getJSON('/api/v2/agents').catch(() => ({}));
    const mine = new Map((ag.agents || []).map((a) => [a.name, a]));
    const theirs = new Map((ag.others || []).map((a) => [a.name, a]));
    const by = new Map();
    for (const p of phrases) if (mine.has(p.agent) || theirs.has(p.agent)) by.set(p.agent, [...(by.get(p.agent) || []), p.phrase]);
    const said = (ps) => ps.map((p) => `“${p}”`).join(' or ');
    const rows = [...by].map(([name, ps]) => (mine.has(name)
      ? openRow({ title: mine.get(name).display_name, short: said(ps), href: `#/agents/${encodeURIComponent(name)}/settings`, cls: 'vp-wake', label: `${mine.get(name).display_name}: ${said(ps)}. Rename it` })
      : setRow({ title: theirs.get(name).display_name, short: said(ps), cls: 'vp-wake' })));
    wakeList.replaceChildren(...(rows.length ? rows : [setRow({ title: d ? 'None yet' : 'Wake words', short: d ? 'No agent has a name for the speaker yet.' : 'They could not be loaded just now.', cls: 'vp-wake-none' })]));
  }

  async function tuning() {
    const d = await getJSON(`${BASE}/wake`).catch(() => null);
    if (!alive) return;
    names(d);
    // The tuning: an admin's, from a server that sends it.
    if (!d || d.admin === false || !(d.phrases || []).length || d.phrases[0].threshold == null) return;
    wakeBox.hidden = false;
    const fmt = (x) => Number(x).toFixed(2);
    wakeBox.replaceChildren(group('Sensitivity', { label: 'Wake word tuning', note: `Each name’s strictness: lower wakes more readily.${d.household_name ? ` The speaker belongs to ${d.household_name}.` : ''}` },
      ...d.phrases.map((p) => setRow({ title: p.phrase, cls: 'vl-phrase',
        short: `${fmt(p.threshold)}${p.threshold !== p.base ? ` (set ${fmt(p.base)})` : ''} · ${p.wakes} wakes, ${p.misses} missed`,
        more: [`Strictness ${fmt(p.threshold)}${p.threshold !== p.base ? ` (set ${fmt(p.base)})` : ''} · boost ${Number(p.boost).toFixed(2)} · limits ${fmt(p.lowest)}–${fmt(p.highest)}.`,
          `Last 14 days: ${p.wakes} wakes, ${p.misses} missed, ${p.false} false, ${p.maybes} maybes.${p.why ? ` Last change: ${p.why}.` : ''}`,
          ...(p.recent || []).slice(0, 3).map((r) => h('p', { class: 'vl-miss' },
            `${when(r.at)} · ${{ retry: 'said again', words: 'name in the words', recheck: 'second listen', false: 'false wake' }[r.kind] || r.kind}`
            + `${r.loud != null ? ` · loudest ${Math.round(r.loud)} dBFS, room ${Math.round(r.room)} dBFS, raised ${Math.round(r.gain)} dB` : ''}`)),
          'Tuned a small step at a time from missed and false wakes, never from one alone, and never past its limits.'] })),
      actionRow({ title: 'Reset tuning', short: 'Back to the strictness each agent sets.', label: 'Reset', onClick: async () => {
        if (!await ask({ title: 'Back to the set values?', text: 'Every name goes back to the strictness its agent sets.', yes: 'Reset' })) return;
        const r = await api(`${BASE}/wake/reset`, { method: 'POST' }).catch(() => null);
        if (r && r.ok) tuning();
      } })));
  }

  tuning();
  return [wakeNames, wakeBox];
}
