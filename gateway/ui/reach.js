// When the phone or computer cannot reach the Logos server at all (23 Nov: Tailscale was off on
// his phone, and the app just failed quietly). A request that gets no answer, not even an error, means
// the server is out of reach: after a second look a line says so, with Try again. It keeps trying by
// itself and goes away when the server answers. A dashboard restart (a few seconds, on a deploy) is
// usually over before the second look, so it does not flash up for that.
// 7 Dec ("can't reach on Tailscale appears too often when I open the app; only if nothing loads for a while"): a
// phone opening the app often has its Tailscale link still waking for a few seconds. So the line waits until the
// server has been out of reach for GRACE_MS without a break, looking every few seconds; any answer in between ends
// it, and coming back to the app starts the wait again (time asleep does not count).

import * as notices from './notices.js';

const GRACE_MS = 10000;          // out of reach this long, without one answer, before the line shows
const LOOK_MS = 3000;            // how often it looks meanwhile
const LOOK_TIMEOUT_MS = 4000;    // a look that hangs (a link still waking) counts as no answer
let bar = null, timer = null, checking = false, down = false, since = 0;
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

async function check(byHand = false) {
  if (checking) return;
  checking = true;
  const btn = bar && bar.querySelector('.reach-again');
  if (btn && byHand) { btn.disabled = true; btn.textContent = 'Trying…'; }
  const ok = await answers();
  checking = false;
  if (btn) { btn.disabled = false; btn.textContent = 'Try again'; }
  if (ok) { back(); return; }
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
  const was = down;
  down = false;
  if (bar) { notices.hide('reach'); bar = null; }
  if (was) for (const f of backHooks) { try { f(); } catch (e) { /* one screen's trouble stays its own */ } }
}

// A request got no answer: look again shortly, then say so if it is still out of reach.
export function lost() {
  if (!since) since = Date.now();
  if (down || timer) return;
  timer = setTimeout(() => { timer = null; check(); }, LOOK_MS);
}

// A request got an answer.
export function ok() { if (down || since || timer) back(); }

// Called once the server is back after the line was shown (to redraw the screen).
export function onBack(f) { backHooks.push(f); }

export const isDown = () => down;

window.addEventListener('online', () => { if (down) check(); });
// Back in the app: the wait starts again from now (asleep, nothing could load), and a line already up looks again.
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState !== 'visible') return;
  if (since && !down) since = Date.now();
  if (down) check();
});
