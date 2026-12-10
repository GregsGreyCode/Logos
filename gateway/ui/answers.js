// What Logos answers after you did something, everywhere (10 Dec: "can you put that everywhere, not just Settings ›
// Spotify?"). Pages say it in a line of small print with role="status" (about 115 of them: "Saved", "Not saved:
// Logos did not answer", "Invited"). Rather than rewrite each, one watcher: when such a line is given words while it
// is on the page, shortly after you tapped or typed, it becomes the answer card (setting.css .st-answer; setting.js
// answer() for a page that names the kind itself).
//
// The kind is read from the words, carefully: red only for words that plainly say it failed or needs something of
// you, green only for words that plainly say it worked, otherwise the plain card. Words ending in "…" are in
// progress and stay small print. A line the page marked itself (.bad, .ok, .good, or answer().say's tone) keeps that.
//
// Left alone: a line filled in before it is on the page (a note that is simply part of the page), one that changes
// with nobody touching anything (a state read again every few seconds), and the kinds listed in NOT (counts, "nothing
// here" lines, a check that runs as you type). data-answer="off" on a line keeps it small print.
const LINE = ':is(p, span, div).when[role="status"]';
const NOT = '.em-none, .store-count, .nb-log-foot, .home-msg-elsewhere, .mail-wait-note, .bi-check, .mx-note, [data-answer="off"], [hidden]';
const AFTER_MS = 20000;                  // how long after a tap or a key an answer may still be on its way
const BAD = /\b(not saved|not sent|not added|not removed|not changed|not connected|not made|not found|did not|didn.t|could not|couldn.t|cannot|can.t|failed|refused|wrong|try again|too long|too short|already|must|needs? |is needed|not allowed|not answer|unreachable|went wrong|problem|error)\b/i;
const GOOD = /^(saved|done|added|removed|deleted|sent|copied|connected|disconnected|made|updated|changed|invited|moved|kept|restored|put back|turned (on|off)|started|stopped|learned|forgotten)\b|\b(is|are|was) (saved|added|removed|deleted|sent|copied|connected|made|updated|invited|set|live|on|off)\b\.?$|✓/i;

export function toneOf(text, el = null) {
  if (el && el.classList.contains('bad')) return 'bad';
  if (el && (el.classList.contains('ok') || el.classList.contains('good'))) return 'good';
  if (/…\s*$/.test(text)) return 'wait';
  if (BAD.test(text)) return 'bad';
  return GOOD.test(text) ? 'good' : '';
}

let touched = -Infinity;                // when you last tapped or typed: never, at first
const said = new WeakMap();              // line -> the words last made a card of

function see(el) {
  if (!el.isConnected || !el.matches(LINE) || el.matches(NOT) || el.classList.contains('st-answer') && el.say) return;
  if (el.firstElementChild) return;                                   // more than words: a list, a link, a button
  const text = el.textContent.trim();
  if (!text) { el.classList.remove('st-answer', 'arrive'); delete el.dataset.tone; said.delete(el); return; }
  if (said.get(el) === text) return;
  if (performance.now() - touched > AFTER_MS) return;                 // nobody asked: a state, not an answer
  said.set(el, text);
  const tone = toneOf(text, el);
  el.classList.add('st-answer'); el.dataset.tone = tone;
  if (tone === 'wait') return;
  el.classList.remove('arrive'); void el.offsetWidth; el.classList.add('arrive');
  // Brought into view only when it failed: that is the one you must not miss; the page otherwise stays where it is.
  if (tone === 'bad') requestAnimationFrame(() => { const r = el.getBoundingClientRect(); if (r.height && (r.top < 0 || r.bottom > innerHeight)) el.scrollIntoView({ block: 'center', behavior: 'smooth' }); });
}

export function watch(root = document.body) {
  const touch = () => { touched = performance.now(); };
  for (const kind of ['pointerdown', 'keydown', 'submit', 'change']) document.addEventListener(kind, touch, true);
  new MutationObserver((list) => {
    for (const m of list) {
      const el = m.type === 'characterData' ? m.target.parentElement : m.target;
      if (el && el.nodeType === 1 && el.getAttribute('role') === 'status') see(el);
    }
  }).observe(root, { subtree: true, childList: true, characterData: true });
}
