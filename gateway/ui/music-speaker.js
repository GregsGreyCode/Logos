// The speaker a household's music plays on (gateway/spotify_api.py, docs/music.md): one row, Music plays on, whose value
// opens the Spotify Connect speakers Spotify offers this person's account now, with None and Look again. On the
// household's card (Household) for whoever sees it, and in Settings › Spotify for anyone else of the household.
import { h, api, getJSON, sheet } from './util.js';
import { setRow, openRow, button, valueButton } from './setting.js';

const errOf = async (r) => { const d = await r.json().catch(() => ({})); return d.message || d.error || 'That did not work.'; };

// d: GET /api/v2/spotify. again: its login needs connecting again. say(text, kind): the page's status line.
// reload(reopen): read it all again (reopen: with the list open once more). alive(): whether the page is still shown.
export function musicSpeakerRow({ d, again = false, say, reload, reopen = false, alive = () => true, keep = true }) {
  const chosen = d.player && d.player.name ? d.player : null;
  const devices = d.devices || [];
  let close = null;
  const shut = () => { if (close) close(); close = null; };
  const pick = async (name, id) => {
    shut(); say('Saving…', 'wait');
    const r = await api('/api/v2/spotify/player', { method: 'PUT', body: { name, id } }).catch(() => null);
    say(r && r.ok ? (name ? `Music plays on ${name}.` : 'No speaker chosen.') : r ? await errOf(r) : 'Not saved: Logos did not answer.', r && r.ok ? 'good' : 'bad');
    reload(false);
  };
  const look = () => h('button', { type: 'button', class: 'btn quiet small sp-look', onclick: () => { shut(); say('', ''); reload(true); } }, 'Look again');
  const list = () => {
    const rows = [];
    let why = '';
    if (again) why = 'Connect your Spotify again to see its speakers.';
    else if (d.devices_error) why = 'Spotify could not be reached just now.';
    else if (!devices.length) why = 'No speaker is awake: Spotify lists a speaker only while it is awake. Start any song on it from the Spotify app once, then look again.';
    else {
      for (const dev of devices) {
        const is = !!chosen && (dev.id === chosen.id || dev.name === chosen.name);
        rows.push(setRow({ title: dev.name, short: is ? `${dev.type || 'Speaker'} · chosen` : dev.type || '', cls: `sp-device${is ? ' on' : ''}`, attrs: { 'data-device': dev.id },
          control: is ? null : button('Choose', () => pick(dev.name, dev.id), { attrs: { 'aria-label': `Play music on ${dev.name}` } }) }));
      }
      why = 'A speaker missing? Start any song on it from the Spotify app once, then look again.';
    }
    if (chosen) rows.push(setRow({ title: 'None', short: '“Play some jazz” does nothing until one is chosen again.', cls: 'sp-device sp-clear',
      control: button('Choose', () => pick('', ''), { attrs: { 'aria-label': 'Choose no speaker for music' } }) }));
    return h('div', { class: 'st-scope sp-sheet' }, rows.length ? h('div', { class: 'st-list' }, ...rows) : null,
      h('p', { class: `when ${devices.length && !again ? 'sp-missing' : 'sp-none'}` }, why), again ? null : h('div', { class: 'row' }, look()));
  };
  const open = () => { close = sheet({ title: 'Music plays on', body: list() }); };
  if (reopen) setTimeout(() => { if (alive()) open(); }, 0);
  return setRow({ title: 'Music plays on', cls: 'sp-player',
    keep: keep ? [d.household ? `For everyone in ${d.household}.` : 'For everyone here.'] : [],
    control: valueButton({ value: chosen ? chosen.name : 'Not chosen yet', label: 'Music plays on', cls: 'sp-player-pick', onOpen: open }) });
}

// The row of a household's card: a slot that fills itself when this household is the viewer's own and Spotify is added
// to this Logos. Connected: the choice. Not connected: the chosen speaker, leading to Settings › Spotify to connect
// (the speakers are the ones Spotify offers a connected account). Another household's card: nothing.
export function householdMusicRow(hid, { say, alive = () => true }) {
  let cur = setRow({ title: 'Music plays on', cls: 'sp-player hh-music', attrs: { hidden: '', 'data-household': hid } });
  const put = (row) => { row.classList.add('hh-music'); row.dataset.household = hid; cur.replaceWith(row); cur = row; };
  const load = async (reopen = false) => {
    const d = await getJSON('/api/v2/spotify').catch(() => null);
    if (!alive()) return;
    if (!d || !d.configured || !d.in_household || d.household_id !== hid) { cur.hidden = true; return; }
    const again = !!d.stale || d.devices_error === 'sign_in_again';
    put(d.account
      ? musicSpeakerRow({ d, again, say, reload: load, reopen, alive, keep: false })
      : openRow({ title: 'Music plays on', value: d.player && d.player.name ? d.player.name : 'Not chosen yet', href: '#/settings/spotify', cls: 'sp-player sp-player-link',
        short: 'Connect your Spotify to choose it.' }));
  };
  load();
  return cur;
}
