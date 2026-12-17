// "Agents follow this group": a room state event of Logos's own type (state key ""), {"follow": true}, which the agents in
// the room read when someone asks one (infra/agent-plugins/logos-group-follow). Matrix's own power levels decide who may
// change it: the room's rule for this event type, else its rule for state events. Whoever made a group has 100 and the
// others 0, so only its maker; in a household's group its household admins too (gateway/household_room_power.py).
import { h } from './util.js';
import { toggle } from './setting.js';

export const FOLLOW_TYPE = 'org.logos.agents_follow';
export const OFF_WORDS = 'Agents see only messages that @ them or reply to them.';
export const ON_WORDS = 'When someone asks an agent, it also reads what was said here since it was last asked. It still acts only when asked.';
export const CANNOT = 'Only someone who can change the group’s settings can change this.';
export const CANNOT_CHAT = 'Only someone who can change the chat’s settings can change this.';
// The household's chat is a chat, not a group, in its words (docs/matrix-chat.md, "The household's chat").
const kindOf = (chat) => (chat ? 'chat' : 'group');
const num = (v, d) => (v === null || v === undefined || v === '' || !Number.isFinite(Number(v)) ? d : Number(v));

export const followOn = (room) => room?.currentState?.getStateEvents?.(FOLLOW_TYPE, '')?.getContent?.()?.follow === true;

// Whether this person may send the event: the room's creators outrank everyone in room version 12; else their level
// against the rule for the type (`events`), else `state_default`.
export function mayFlip(room, me) {
  const state = room?.currentState;
  const create = state?.getStateEvents?.('m.room.create', '');
  const cc = create?.getContent?.() || {};
  const creators = [create?.getSender?.(), ...(Array.isArray(cc.additional_creators) ? cc.additional_creators : [])];
  if (String(cc.room_version || '1') === '12' && creators.includes(me)) return true;
  const pl = state?.getStateEvents?.('m.room.power_levels', '')?.getContent?.() || {};
  const mine = num((pl.users || {})[me], num(pl.users_default, 0));
  return mine >= num((pl.events || {})[FOLLOW_TYPE], num(pl.state_default, 50));
}

// The timeline's quiet line for a change: who, and which way.
export const changeLine = (name, on, chat = false) => `${name} turned ${on ? 'on' : 'off'} “Agents follow this ${kindOf(chat)}”`;

// The group panel's row: a switch with the words for the state it is in. `say` shows a line under the panel's actions.
export function followRow(c, room, me, say = () => {}, chat = false) {
  const words = h('p', { class: 'when group-ask-note' });
  const why = h('p', { class: 'when group-follow-why', hidden: true }, chat ? CANNOT_CHAT : CANNOT);
  const sw = toggle({ label: `Agents follow this ${kindOf(chat)}`, checked: followOn(room), onChange: async (next) => {
    sw.input.disabled = true;
    try {
      await c.sendStateEvent(room.roomId, FOLLOW_TYPE, { follow: next }, '');
      say('');
    } catch (err) {
      sw.input.checked = !next;
      say(/M_FORBIDDEN|403/.test(`${err.errcode} ${err.httpStatus} ${err.message}`)
        ? `It was not changed: you no longer have the power to change this ${kindOf(chat)}.` : `It was not changed: ${err.message}`);
    }
    draw();
  } });
  function draw() {
    const on = followOn(room), may = mayFlip(room, me);
    sw.input.checked = on; sw.input.disabled = !may;
    words.textContent = on ? ON_WORDS : OFF_WORDS;
    why.hidden = may;
    sw.input.setAttribute('aria-describedby', 'group-follow-words');
  }
  words.id = 'group-follow-words';
  const el = h('div', { class: 'group-follow' },
    h('div', { class: 'group-follow-head' }, h('span', { class: 'conv-title' }, `Agents follow this ${kindOf(chat)}`), sw), words, why);
  draw();
  return { el, draw };
}
