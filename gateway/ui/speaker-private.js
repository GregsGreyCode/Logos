// Settings › Speaker › Private requests (4 Dec; gateway/speaker_private.py): when the speaker knows your voice, what you
// ask Home about your own things (your calendar's energy budget and drafts, your reminders, your email, a private
// calendar) goes to your own chat with Home instead of the household's. On unless you switch it off. Your own chat with
// Home is made by Home (you are invited) and is yours alone; until you join it, those requests still go to the
// household's chat.
import { h, api, getJSON } from './util.js';
import { setPref } from './prefs.js';
import * as mx from './mx.js';
import { setRow, group, toggle, actionRow } from './setting.js';

const PATH = '/api/v2/speaker/private';

export function speakerPrivateGroup() {
  const note = h('p', { class: 'when appearance-note', role: 'status' });
  const sec = group('Private requests', { cls: 'speaker-private', label: 'Private requests', after: note });
  sec.hidden = true;                    // until it is known (no household agent with a chat: nothing to set)
  let data = null;
  async function join(room) {
    note.textContent = 'Joining…';
    try {
      const c = await mx.ready();
      if (!c) { note.textContent = 'Connect chat on this device first (Settings › Chats & devices), or join it from Chats.'; return; }
      await c.joinRoom(room);
      note.textContent = `Joined: your private requests go to your own chat with ${data.agent_name} from now on.`;
      load();
    } catch (e) { note.textContent = 'It could not be joined just now: join it from Chats.'; }
  }
  async function make() {
    note.textContent = 'Making it…';
    const r = await api(`${PATH}/chat`, { method: 'POST' }).catch(() => null);
    const d = r ? await r.json().catch(() => ({})) : {};
    if (!r || !r.ok || !d.room) { note.textContent = d.message || 'It could not be made just now.'; return; }
    if (d.state === 'joined') { note.textContent = 'Your own chat with it is ready.'; load(); return; }
    await join(d.room);
  }
  function chatRow() {
    const name = data.agent_name;
    if (data.state === 'joined') return setRow({ title: `Your chat with ${name}`, short: 'Ready: only you and it are in it.', cls: 'speaker-private-chat', attrs: { 'data-state': 'joined' } });
    if (data.state === 'invited') {
      return actionRow({ title: `Your chat with ${name}`, short: `${name} invited you. Until you join, your private requests go to the household’s chat.`,
        label: 'Join', cls: 'speaker-private-chat', attrs: { 'data-state': 'invited' }, onClick: () => join(data.room) });
    }
    return actionRow({ title: `Your chat with ${name}`, short: 'Not made yet: it is made the first time you ask something private, or now.',
      label: 'Make it', cls: 'speaker-private-chat', attrs: { 'data-state': 'none' }, onClick: () => make() });
  }
  function draw() {
    const name = data.agent_name;
    const sw = toggle({ id: 'speaker-private', label: `Private requests go to my chat with ${name}`, checked: !!data.on,
      onChange: async (on, e) => {
        e.target.disabled = true;
        const ok = await setPref('speaker_private', on ? 'on' : 'off');
        e.target.disabled = false;
        if (!ok) { e.target.checked = !on; note.textContent = 'That could not be saved just now.'; return; }
        data.on = on;
        note.textContent = on ? `Saved: private requests go to your own chat with ${name}.` : `Saved: everything you ask ${name} goes to the household’s chat.`;
        sec.list.replaceChildren(row(sw), ...(on ? [chatRow()] : []));
      } });
    sec.list.replaceChildren(row(sw), ...(data.on ? [chatRow()] : []));
    sec.hidden = false;
  }
  const row = (sw) => setRow({ title: `Private requests go to my chat with ${data.agent_name}`, labelFor: 'speaker-private', cls: 'speaker-private-row',
    short: 'Once the speaker knows your voice: your own things, not in the household’s chat.',
    more: [`When the speaker knows your voice, what you ask ${data.agent_name} about your own things goes to your own chat with it, not the household’s.`, 'Your own things: your email, your reminders, your energy budget and calendar suggestions, a private calendar of yours. Logos tells them by what the agent looked at, not by your words.',
      'The lights, the shared lists, the household calendar and timers stay in the household’s chat, and so does everything when the speaker is not sure it is you.'],
    control: sw });
  function load() {
    getJSON(PATH).then((d) => { if (d && d.available) { data = d; draw(); } }).catch(() => {});
  }
  load();
  return sec;
}
