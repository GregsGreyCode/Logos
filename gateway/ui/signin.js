// Settings › Sign-in (5 Dec): sign in with this device's fingerprint or face instead of typing the password
// (passkeys; gateway/auth/passkeys.py, docs/passkeys.md). The page lists the devices this person added (name, when
// added, when last used); a line opens its sheet (rename, remove). "Add this device" asks for the password unless it
// was typed in the last few minutes, then the device's own prompt. The password stays: it is the way back in with a
// new or lost phone, and removing the last device is allowed. Only shown when Logos has passkeys set up.
// Also here: the offer made once after a password sign-in on a phone ("Use your fingerprint next time?").
// And the app lock (app-lock.js): "Lock Logos on this device", off unless turned on, each device's own choice, opened
// with the device's fingerprint (where it has a passkey of this person's) or with a PIN code (anywhere, also when
// fingerprint sign-in is not set up for this Logos at all: the page then has only that).
import { h, api, getJSON, loading, ask, formSheet, when } from './util.js';
import { intro, group, actionRow, openRow, blocks, slot, setRow, choice } from './setting.js';
import * as passkey from './passkey.js';
import * as appLock from './app-lock.js';

const PATH = '/auth/passkeys';
const NOTHING_USED = 'Nothing was added: the fingerprint prompt was closed.';
const LOCK_TIMES = [
  { value: '', label: 'Off', short: 'Logos opens as it does now.' },
  { value: 'always', label: 'Every time', short: 'Each time you open Logos or come back to it.' },
  { value: '5', label: 'After 5 min', short: 'When you have been away from Logos for 5 minutes.' },
  { value: '15', label: 'After 15 min', short: 'When you have been away for 15 minutes.' },
  { value: '60', label: 'After 1 hour', short: 'When you have been away for an hour.' }];
const LOCK_WAYS = [
  { value: 'finger', label: 'Fingerprint', short: 'This device’s fingerprint, face or screen lock.' },
  { value: 'pin', label: 'PIN code', short: 'A code of 4 to 8 digits that you choose for Logos.' }];
const LOCK_MORE = 'Off unless you turn it on. With it on, Logos shows nothing of yours on this device until it is unlocked: every time you open it, or after you have been away for a while. It is for a phone left on a table or lent to someone; it is not a second password. The server keeps the lock, so nothing is fetched while it is locked. Notifications still arrive and show their text as now. “Use password instead” on the lock screen always works: it signs you in afresh.';

// A sheet to type a PIN in: a new one (twice; saved when it closes) or the one you have. The PIN, or '' when closed.
// The fields show dots but are not password fields, so nothing offers to save or fill them.
function pinSheet({ title, text, fresh = false }) {
  return new Promise((res) => {
    let out = '';
    const field = (id) => h('input', { id, type: 'text', inputmode: 'numeric', pattern: '[0-9]*', autocomplete: 'off', maxlength: '8', class: 'pin-input',
      oninput: (e) => { e.target.value = e.target.value.replace(/[^0-9]/g, ''); } });
    const one = field('pin-one'), two = fresh ? field('pin-two') : null;
    const pw = h('input', { id: 'pin-pw', type: 'password', autocomplete: 'current-password' });
    const pwBox = h('div', { class: 'pin-pw-box', hidden: true }, h('label', { for: 'pin-pw', class: 'field-label' }, 'Your Logos password'), pw);
    formSheet({ title, label: title, cls: 'pin-sheet', focus: one, save: fresh ? 'Save' : 'Continue', onClose: () => res(out),
      ready: () => /^[0-9]{4,8}$/.test(one.value) && (!two || two.value.length >= 4) && (pwBox.hidden || !!pw.value),
      body: h('div', { class: 'st-details' }, h('p', { class: 'when' }, text),
        h('div', { class: 'settings-form st-form' }, h('label', { for: 'pin-one', class: 'field-label' }, fresh ? 'New PIN code (4 to 8 digits)' : 'PIN code'), one,
          two ? h('label', { for: 'pin-two', class: 'field-label' }, 'The same again') : null, two, pwBox)),
      onSave: async () => {
        if (two && one.value !== two.value) { two.value = ''; two.focus(); return 'The two are not the same. Type it again.'; }
        if (fresh) {
          const r = await appLock.savePin(one.value, pw.value);
          if (r && r.password) { pwBox.hidden = false; pw.focus(); return 'Type your Logos password too: it was a while since you typed it.'; }
          if (r !== true) return r;
        }
        out = one.value; one.value = ''; if (two) two.value = '';
        return true;
      } });
  });
}

const said = async (r, fallback) => { const d = r ? await r.json().catch(() => ({})) : {}; return d.message || fallback; };

// Add this device: true when added, else a line to show ('' when the person closed a dialog themselves).
// `passwordRecent`: the server says the password was typed in the last minutes, so it is not asked again.
export async function addThisDevice({ passwordRecent = false, name = '' } = {}) {
  let password = '';
  if (!passwordRecent) {
    password = await ask({ title: 'Add this device', text: 'Type your Logos password once more. After this, your fingerprint or face signs you in on this device.',
      password: 'Your password', yes: 'Continue', cls: 'pk-password' });
    if (!password) return '';
  }
  let r = await api(`${PATH}/register/begin`, { method: 'POST', body: password ? { password } : {} }).catch(() => null);
  if (r && r.status === 403 && !password) return addThisDevice({ passwordRecent: false, name });      // it was a while ago after all
  if (!r || !r.ok) return said(r, 'That did not work just now.');
  const begun = await r.json();
  let credential;
  try { credential = await passkey.create(begun.publicKey); } catch (e) {
    const w = passkey.why(e);
    return w === 'already' ? 'This device is already added.' : w === 'unsupported' ? 'This device cannot do that here.' : NOTHING_USED;
  }
  r = await api(`${PATH}/register/finish`, { method: 'POST', body: { handle: begun.handle, credential, name } }).catch(() => null);
  if (!r || !r.ok) return said(r, 'That did not work just now.');
  const d = await r.json();
  passkey.setHere(d.passkey.id);
  return true;
}

export function signInPage(body) {
  let alive = true, close = null, data = null, can = false;
  const msg = h('p', { class: 'when pk-msg', role: 'status' });
  const list = slot(group('Devices', { label: 'Devices that sign in with a fingerprint or face' }, loading('rows', 2)));
  const addSlot = slot();
  const lockSlot = slot();
  const lockMsg = h('p', { class: 'when pk-lock-msg', role: 'status' });
  const introSlot = slot(intro({ title: 'Sign-in', short: 'Sign in with your fingerprint or face instead of your password.',
      more: 'Add a device and it signs you in to Logos with its own fingerprint, face or screen lock: one touch, nothing to type. Each device is added once, on that device. Your password still works, and is how you get back in with a new or lost phone.' }));
  body.replaceChildren(blocks(
    ...introSlot.nodes,
    ...list.nodes, ...addSlot.nodes, ...lockSlot.nodes,
    group('Password', { label: 'Password' }, openRow({ title: 'Password', short: 'Still works. Change it in Your account.', href: '#/settings/account', cls: 'pk-password-row' }))));

  function open(p) {
    const name = h('input', { id: 'pk-name', type: 'text', value: p.name, maxlength: '40', autocomplete: 'off' });
    const facts = [`Added ${when(p.created_at)}`, p.last_used_at ? `last used ${when(p.last_used_at)}` : 'not used yet'].join(' · ');
    const remove = actionRow({ title: 'Remove this device', short: 'Its fingerprint stops signing you in to Logos. Your password still works, and you can add the device again.', label: 'Remove', danger: true,
      btnCls: 'pk-remove', btnAttrs: { 'aria-label': `Remove ${p.name}` },
      onClick: async (ev) => {
        ev.target.disabled = true;
        const r = await api(`${PATH}/${encodeURIComponent(p.id)}`, { method: 'DELETE' }).catch(() => null);
        if (!r || !r.ok) { ev.target.disabled = false; fs.msg.textContent = await said(r, 'That did not work just now.'); return; }
        if (passkey.here() === p.id) passkey.setHere('');
        fs.close(); msg.textContent = `${p.name} removed.`; load();
      } });
    const fs = formSheet({ title: p.name, label: `Edit ${p.name}`, cls: 'pk-sheet', focus: name, onClose: () => { close = null; },
      body: h('div', { class: 'st-details' }, h('p', { class: 'when pk-facts' }, facts),
        h('div', { class: 'settings-form st-form' }, h('label', { for: 'pk-name', class: 'field-label' }, 'Name'), name),
        group('', { label: 'Remove' }, remove)),
      onSave: async () => {
        const next = name.value.trim();
        if (!next) { name.focus(); return 'Give it a name.'; }
        const r = await api(`${PATH}/${encodeURIComponent(p.id)}`, { method: 'PATCH', body: { name: next } }).catch(() => null);
        if (!r || !r.ok) return said(r, 'That did not save just now.');
        msg.textContent = 'Saved.'; load();
        return true;
      } });
    close = fs.close;
  }

  function draw() {
    if (!alive || !data) return;
    const mine = data.passkeys || [], hereId = passkey.here();
    if (!data.enabled) {              // fingerprint sign-in is not set up for this Logos: only the app lock, with a PIN
      introSlot.fill(intro({ title: 'Sign-in', short: 'Your password signs you in. Logos can also lock itself on this device.' }));
      list.fill(); addSlot.fill(); drawLock(false); return;
    }
    const row = (p) => openRow({ title: p.name, cls: 'pk-row', attrs: { 'data-passkey': p.id },
      short: [p.id === hereId ? 'This device' : null, p.last_used_at ? `Last used ${when(p.last_used_at)}` : `Added ${when(p.created_at)}, not used yet`].filter(Boolean).join(' · '),
      label: `${p.name}: rename or remove`, onOpen: () => { msg.textContent = ''; open(p); } });
    list.fill(group('Devices', { label: 'Devices that sign in with a fingerprint or face', after: msg },
      ...(mine.length ? mine.map(row) : [setRow({ title: 'None yet', short: 'Add this device below, on each device you use.', cls: 'pk-none' })])));
    const hasHere = mine.some((p) => p.id === hereId);
    drawLock(mine.some((p) => p.id === hereId) && can && (data.origins || []).includes(location.origin));
    if (!(data.origins || []).includes(location.origin)) {
      // Another address of the same Logos that passkeys were not set up for (docs/passkeys.md): the device would refuse.
      addSlot.fill(group('', { label: 'Add this device' }, setRow({ title: 'Add this device', cls: 'pk-elsewhere',
        short: 'Fingerprint sign-in is not set up for this address of Logos. Open Logos at its usual address to add a device.' })));
    } else if (!can) {
      addSlot.fill(group('', { label: 'Add this device' }, setRow({ title: 'Add this device', cls: 'pk-cannot',
        short: 'This device has no fingerprint, face or screen lock that Logos can use here. Open Logos on the phone you want to add.' })));
    } else if (mine.length >= (data.max || 10)) {
      addSlot.fill(group('', { label: 'Add this device' }, setRow({ title: 'Add this device', short: `You have ${mine.length} already. Remove one you no longer use first.` })));
    } else if (hasHere) {
      // 5 Dec: offering to add it once more, under a device just added, read oddly: not offered. If its
      // fingerprint sign-in stops working: remove the device above, and Add this device is back.
      addSlot.fill();
    } else {
      addSlot.fill(group('', { label: 'Add this device' }, actionRow({ title: 'Add this device', label: 'Add', btnCls: 'pk-add',
        short: 'Then its fingerprint or face signs you in here.',
        onClick: async (ev) => {
          ev.target.disabled = true; msg.textContent = '';
          const fresh = await getJSON(PATH).catch(() => data);                 // whether the password was typed lately, as of now
          const out = await addThisDevice({ passwordRecent: !!fresh.password_recent, name: data.suggested_name || '' });
          ev.target.disabled = false;
          if (out === true) { msg.textContent = 'Added. Next time, choose “Sign in with fingerprint or face”.'; load(); } else msg.textContent = out;
        } })));
    }
  }
  // The app lock (app-lock.js): off unless turned on, this device's own choice, opened with the fingerprint (where this
  // device has a passkey) or with a PIN code (anywhere).
  let how = '', picked = '';
  async function drawLock(fingerOk) {
    let lock;
    try { lock = await appLock.load(); } catch (e) { lockSlot.fill(); return; }
    if (!alive) return;
    // How it would open: as the lock is now; else what was just picked here; else the fingerprint where there is one.
    how = lock.method || (fingerOk ? (picked || 'finger') : 'pin');
    const again = () => drawLock(fingerOk);
    // The PIN to turn a PIN lock on with: the one they have (typed once), or a new one made now.
    const pinFor = () => (appLock.current().has_pin
      ? pinSheet({ title: 'Your PIN code', text: 'Type your PIN code to lock Logos with it.' })
      : pinSheet({ title: 'Choose a PIN code', text: 'A code of 4 to 8 digits for Logos on your devices. You will type it to open Logos when it is locked.', fresh: true }));
    const proveAndTurnOn = async (mode, way) => {
      let pin = '';
      if (way === 'pin') { pin = await pinFor(); if (!pin) return ''; } else lockMsg.textContent = 'Give your fingerprint or face to turn this on.';
      return appLock.turnOn(mode, way, pin);
    };
    const times = choice({ name: 'app-lock', label: 'Lock Logos on this device', options: LOCK_TIMES, value: lock.mode, id: 'pk-lock',
      onPick: async (v) => {
        lockMsg.textContent = '';
        const out = !v || lock.mode ? await appLock.setMode(v) : await proveAndTurnOn(v, how);
        if (out !== true) { times.setValue(lock.mode); lockMsg.textContent = out || 'Nothing changed.'; if (out === '') again(); return; }
        await again();
        lockMsg.textContent = v ? `On. Logos asks for your ${appLock.current().method === 'pin' ? 'PIN code' : 'fingerprint or face'} on this device; your password still works.` : 'Off.';
      } });
    const ways = fingerOk ? choice({ name: 'app-lock-way', label: 'Unlock with', options: LOCK_WAYS, value: how, id: 'pk-lock-way',
      onPick: async (m) => {
        lockMsg.textContent = '';
        if (!lock.mode) { how = picked = m; return; }
        const out = await proveAndTurnOn(lock.mode, m);
        if (out !== true) { ways.setValue(how); lockMsg.textContent = out || 'Nothing changed.'; return; }
        how = m; await again();
        lockMsg.textContent = `Changed. Logos asks for your ${m === 'pin' ? 'PIN code' : 'fingerprint or face'} on this device.`;
      } }) : null;
    const removePin = async () => {
      const yes = await ask({ title: 'Remove your PIN code?', yes: 'Remove', danger: true, cls: 'pin-remove-ask',
        text: 'A lock that only the PIN code opens is turned off, on every device of yours. A fingerprint lock stays.' });
      if (!yes) return;
      let out = await appLock.savePin('');
      if (out && out.password) {
        const password = await ask({ title: 'Remove your PIN code', text: 'Type your Logos password.', password: 'Your password', yes: 'Remove', danger: true, cls: 'pin-remove-pw' });
        if (!password) return;
        out = await appLock.savePin('', password);
      }
      await again();
      lockMsg.textContent = out === true ? 'PIN code removed.' : (out && out.password ? 'Type your password to remove it.' : out);
    };
    lockSlot.fill(group('App lock', { label: 'App lock', after: lockMsg },
      setRow({ title: 'Lock Logos on this device', cls: 'pk-lock-row', control: times, labelFor: 'pk-lock',
        short: fingerOk ? 'Asks for your fingerprint or PIN code when you open Logos.' : 'Asks for your PIN code when you open Logos.', more: LOCK_MORE }),
      ways ? setRow({ title: 'Unlock with', cls: 'pk-lock-way-row', control: ways, labelFor: 'pk-lock-way',
        short: lock.has_pin && how === 'finger' ? 'Your PIN code opens it too.' : '' }) : null,
      actionRow({ title: 'PIN code', cls: 'pk-pin-row', btnCls: 'pk-pin-set', label: lock.has_pin ? 'Change' : 'Set',
        short: lock.has_pin ? 'Set. A new password removes it.' : '4 to 8 digits, to open Logos when it is locked.',
        onClick: async () => {
          lockMsg.textContent = '';
          const pin = await pinSheet({ title: lock.has_pin ? 'Change your PIN code' : 'Choose a PIN code', fresh: true,
            text: 'A code of 4 to 8 digits for Logos on your devices. You will type it to open Logos when it is locked.' });
          await again();
          if (pin) lockMsg.textContent = lock.has_pin ? 'PIN code changed.' : (lock.mode ? 'PIN code set. It opens the lock too.' : 'PIN code set. Choose when Logos locks, above.');
        } }),
      lock.has_pin ? actionRow({ title: 'Remove PIN code', cls: 'pk-pin-remove-row', btnCls: 'pk-pin-remove', label: 'Remove', danger: true,
        short: 'Turns off a lock that only the PIN code opens.', onClick: removePin }) : null));
  }
  async function load() {
    try {
      [data, can] = await Promise.all([getJSON(PATH), passkey.supported()]); draw();
      // The Settings list beside the page (a desktop) says how many: keep it in step with what was just added or removed.
      const shown = document.querySelector('.set-index a[href="#/settings/signin"] .set-value');
      if (shown) shown.textContent = summary(data);
    } catch (e) {
      if (alive) list.fill(group('Devices', { label: 'Devices' }, h('p', { class: 'none' }, 'Your devices could not be loaded just now.')));
    }
  }
  load();
  return () => { alive = false; if (close) close(); };
}

// "2 devices": the row's value in Settings.
function summary(d) {
  const n = (d.passkeys || []).length;
  return n ? `${n} device${n === 1 ? '' : 's'}` : 'Password only';
}
export async function signInSummary() { return summary(await getJSON(PATH)); }

// After a password sign-in (the login page leaves a note for this tab) on a phone that can, when this device has no
// passkey and the person has not said no on it: ask once. Yes goes straight to the device's prompt (the password was
// typed a moment ago); No is remembered on this device. Never raises; never asks when passkeys are off.
export async function offerAfterPassword(me) {
  try {
    if (sessionStorage.getItem('logos_pw') !== '1') return;
    sessionStorage.removeItem('logos_pw');
    if (!me || !me.passkeys || passkey.declined() || passkey.here()) return;
    if (!matchMedia('(pointer: coarse)').matches || !await passkey.supported()) return;
    const d = await getJSON(PATH);
    if (!d.enabled || !(d.origins || []).includes(location.origin) || (d.passkeys || []).length >= (d.max || 10)) return;
    const yes = await ask({ title: 'Use your fingerprint next time?', cls: 'pk-offer', yes: 'Yes', no: 'No',
      text: 'Sign in to Logos on this phone with your fingerprint or face instead of typing your password. Your password still works.' });
    if (!yes) { passkey.decline(); return; }
    const out = await addThisDevice({ passwordRecent: !!d.password_recent, name: d.suggested_name || '' });
    if (out === true) await ask({ title: 'Done', text: 'Next time, choose “Sign in with fingerprint or face”. You can remove this device in Settings › Sign-in.', yes: 'OK', no: 'Settings', cls: 'pk-offer-done' })
      .then((ok) => { if (!ok) location.hash = '#/settings/signin'; });
    else if (out) await ask({ title: 'Not added', text: `${out} You can add this device later in Settings › Sign-in.`, yes: 'OK', no: 'Settings', cls: 'pk-offer-done' })
      .then((ok) => { if (!ok) location.hash = '#/settings/signin'; });
  } catch (e) { /* never in the way of the app */ }
}
