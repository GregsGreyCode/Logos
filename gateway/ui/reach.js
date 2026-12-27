// When the phone or computer cannot reach the Logos server at all (23 Nov: Tailscale was off on
// his phone, and the app just failed quietly). A request that gets no answer, not even an error, means
// the server is out of reach: after a second look a line says so, with Try again. It keeps trying by
// itself and goes away when the server answers. A dashboard restart (a few seconds, on a deploy) is
// usually over before the second look, so it does not flash up for that.
// 7 Dec ("can't reach on Tailscale appears too often when I open the app; only if nothing loads for a while"): a
// phone opening the app often has its Tailscale link still waking for a few seconds. So the line waits until the
// server has been out of reach for GRACE_MS without a break, looking every few seconds; any answer in between ends
// it, and coming back to the app starts the wait again (time asleep does not count).
// 7 Dec, later ("it needs to not appear when I reopen the app; only if it doesn't load after ten seconds"): a phone
// in the background has no network, so looks made there failed and the line was up the moment the app came back.
// Now nothing counts while the app is out of sight, and coming back takes any line down and starts the 10 s again.

import * as notices from './notices.js';

const GRACE_MS = 10000;          // out of reach this long, without one answer, before the line shows
const LOOK_MS = 3000;            // how often it looks meanwhile
const LOOK_TIMEOUT_MS = 4000;    // a look that hangs (a link still waking) counts as no answer
let bar = null, timer = null, checking = false, down = false, since = 0;
let owed = false;                // the line was up when the app went out of sight: the screens are still to be told it is back
const backHooks = [];

// Any answer at all, even a 401 or 404, means the server is there.
async function answers() {
  const stop = new AbortController();
  const t = setTimeout(() => stop.abort(), LOOK_TIMEOUT_MS);
  try {
    await fetch('/sw.js', { method: 'HEAD', cache: 'no-store', credentials: 'same-origin', signal: stop.signal });
    return true;
  } catch (e) { return false; } finally { clearTimeout(t); }
}

// A warning card in the page's message stack (notices.js), with Try again; it goes by itself once the server answers.
// On a phone at the bottom, above the tab bar (low: a connection message).
function draw() {
  if (bar) return;
  const strong = document.createElement('strong');
  strong.textContent = 'Can’t reach Logos.';
  bar = notices.show('reach', { tone: 'warn', role: 'alert', low: true, cls: 'reach-bar', text: [strong, ' Is Tailscale on?'],
    actions: [{ label: 'Try again', onClick: () => check(true) }] });
}

const hidden = () => document.visibilityState === 'hidden';

async function check(byHand = false) {
  if (checking) return;
  if (hidden() && !byHand) { clearTimeout(timer); timer = null; return; }   // out of sight: nothing counts
  checking = true;
  const btn = bar && bar.querySelector('.reach-again');
  if (btn && byHand) { btn.disabled = true; btn.textContent = 'Trying…'; }
  const ok = await answers();
  checking = false;
  if (btn) { btn.disabled = false; btn.textContent = 'Try again'; }
  if (ok) { back(); return; }
  if (hidden() && !byHand) return;                    // went out of sight while it looked: that look does not count
  if (!since) since = Date.now();
  // Not yet out of reach for long enough (and not asked by hand): look again soon, saying nothing.
  if (!down && !byHand && Date.now() - since < GRACE_MS) { clearTimeout(timer); timer = setTimeout(() => { timer = null; check(); }, LOOK_MS); return; }
  draw(); down = true; later();
}

function later() {
  clearTimeout(timer);
  timer = setTimeout(() => check(), 8000);
}

function back() {
  clearTimeout(timer); timer = null; since = 0;
  const was = down || owed;
  down = false; owed = false;
  if (bar) { notices.hide('reach'); bar = null; }
  if (was) for (const f of backHooks) { try { f(); } catch (e) { /* one screen's trouble stays its own */ } }
}

// A request got no answer: look again shortly, then say so if it is still out of reach.
export function lost() {
  if (hidden()) return;                               // a request that failed in the background says nothing
  if (!since) since = Date.now();
  if (down || timer) return;
  timer = setTimeout(() => { timer = null; check(); }, LOOK_MS);
}

// A request got an answer.
export function ok() { if (down || since || timer || owed) back(); }

// Called once the server is back after the line was shown (to redraw the screen).
export function onBack(f) { backHooks.push(f); }

export const isDown = () => down;

window.addEventListener('online', () => { if (down) check(); });
// Back in the app: the wait starts again from now (asleep, nothing could load), and a line already up looks again.
// Out of sight: stop looking. Back: no line from before, and the 10 s start now; one look at once, so a server
// that answers ends it straight away and one that does not gets its full 10 s before anything is said.
document.addEventListener('visibilitychange', () => {
  if (hidden()) { clearTimeout(timer); timer = null; return; }
  const was = down || since || owed;
  if (down) owed = true;
  down = false; since = 0;
  if (bar) { notices.hide('reach'); bar = null; }
  if (was) { since = Date.now(); clearTimeout(timer); timer = null; check(); }
});
