// Settings › Layout › Opens on: the page Logos shows when it is opened with no page in the address (the plain address in a
// browser, and the installed app's launch). Each person's own choice ("opens_on": "auto" or a screen id), kept with the
// login and, like the phone's bar, copied in this browser (OPENS_COPY) so it is known before anything has been asked.
// Automatic is Home in a browser and Agents in the installed app.
import { h } from './util.js';
import { setRow, choice } from './setting.js';
import { getPref, setPref } from './prefs.js';
import { TAB_SCREENS, mayOpen } from './phone-layout.js';

export const OPENS_COPY = 'logos-opens-on';
export const OPENS_SCREENS = ['home', 'chat', 'calendar', 'lists'];
// A launch of the installed app: the address the manifest starts it at (assets/manifest.webmanifest start_url).
export const LAUNCH_QUERY = 'source=app';

// The saved choice: this person's own, else this browser's copy, else Automatic. Only a screen they can open counts.
export function opensOn(admin = true) {
  let v = getPref('opens_on', null);
  if (typeof v !== 'string') { try { v = localStorage.getItem(OPENS_COPY); } catch (e) { v = null; } }
  return v && OPENS_SCREENS.includes(v) && mayOpen(v, admin) ? v : 'auto';
}
export function setOpensOn(value) {
  try { localStorage.setItem(OPENS_COPY, value); } catch (e) { /* private window */ }
  return setPref('opens_on', value);
}
export function rememberOpensOn(admin) {
  try { localStorage.setItem(OPENS_COPY, opensOn(admin)); } catch (e) { /* private window */ }
}

const standalone = () => {
  try { return matchMedia('(display-mode: standalone)').matches || matchMedia('(display-mode: window-controls-overlay)').matches || navigator.standalone === true; }
  catch (e) { return false; }
};
const FIRST = 'logos-first-load';
// Sent here by this Logos's own sign-in page.
const fromSignIn = () => {
  try { const r = new URL(document.referrer); return r.origin === window.location.origin && r.pathname === '/login'; }
  catch (e) { return false; }
};
// Before anyone is known (the app's first moments): whether a plain address will open on Agents, from this browser's
// copy of the choice. A guess only: it decides what loads ahead.
export function startsOnChat() {
  let v = null;
  try { v = localStorage.getItem(OPENS_COPY); } catch (e) { /* private window */ }
  if (v && v !== 'auto') return v === 'chat';
  return new URLSearchParams(window.location.search).get('source') === 'app' || standalone();
}

// Run once before the first route. Returns the address to start on, or null to leave it as it is.
//  - A launch: the app opened at "/?source=app" (the manifest's start), or, for an app installed before that address
//    (its start was "/#/chat"), a first load in standalone mode at exactly "#/chat" with no history state of its own, no
//    referrer and nothing yet kept for this session. A reload keeps the page's history state, so it is not a launch.
//    A launch whose sign-in had run out passes through the sign-in page, which sends it back with the same "#/chat"
//    and itself as the referrer: still a launch (a sign-in in the middle of a session has something kept already).
//  - No page in the address (empty, "#" or "#/") in a browser, or in standalone mode: also opens on the choice.
//  - Any other address is a link (a notification, a bookmark, Back, a sign-in's way back): it is never changed.
export function startAddress(admin, { calendar = false } = {}) {
  const loc = window.location;
  const query = new URLSearchParams(loc.search);
  const fromManifest = query.get('source') === 'app';
  if (fromManifest) {                            // the marker is only for this decision: the address is plain afterwards
    query.delete('source');
    const rest = query.toString();
    try { history.replaceState(history.state, '', loc.pathname + (rest ? `?${rest}` : '') + loc.hash); } catch (e) { /* no history */ }
  }
  let first = true;
  try { first = !sessionStorage.getItem(FIRST); sessionStorage.setItem(FIRST, '1'); } catch (e) { /* private window */ }
  if (calendar) return null;                     // the Calendar app has its own start
  const bare = /^#?\/?$/.test(loc.hash);
  const inApp = fromManifest || standalone();
  const oldLaunch = !bare && loc.hash === '#/chat' && standalone() && first && !history.state && (!document.referrer || fromSignIn());
  if (!bare && !oldLaunch) return null;
  const mine = opensOn(admin);
  if (mine !== 'auto') return `#/${mine}`;
  return inApp ? '#/chat' : null;                // Automatic: Agents in the installed app, Home (the router's own start) in a browser
}

export function opensOnRow(admin, onSaved) {
  const options = [{ value: 'auto', label: 'Automatic', short: 'Home in a browser, Agents in the app' },
    ...OPENS_SCREENS.filter((id) => mayOpen(id, admin)).map((id) => ({ value: id, label: TAB_SCREENS[id].name }))];
  return setRow({ title: 'Opens on', short: 'The page Logos starts on.', cls: 'opens-on-row',
    more: 'Automatic is Home in a browser and Agents in the installed app. A link, a notification or a reload on a page stays where it points.',
    control: choice({ name: 'opens_on', label: 'Opens on', value: opensOn(admin), options, onPick: (v) => onSaved(setOpensOn(v)) }) });
}
