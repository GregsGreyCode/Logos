// Words being typed survive anything that starts the page over or draws a screen again (Greg, 1 Dec: "the page
// refreshes itself on the phone and the message I was typing is lost"). A phone also throws a backgrounded app away
// and reloads it on return, which no page can stop: so each box that matters keeps its words in this browser as they
// are typed (a moment after the last key, and at once when the box loses focus or the app leaves the screen), puts
// them back when the same box is drawn again, and forgets them when they are sent or cleared.
// Kept per box: a chat by agent and conversation (main, a thread, a group), a request card by its id, and so on.
// Only in this browser (localStorage), for two weeks at most.
const PREFIX = 'logos-draft:';
const MAX_AGE = 14 * 86400000;
const WAIT_MS = 400;

const live = new Map();                       // flush function -> its box, for the boxes on the page now

export function readDraft(key) {
  try {
    const d = JSON.parse(localStorage.getItem(PREFIX + key) || 'null');
    if (!d || typeof d.text !== 'string' || Date.now() - (d.at || 0) > MAX_AGE) return null;
    return { text: d.text, files: Array.isArray(d.files) ? d.files.map(String) : [] };
  } catch (e) { return null; }
}

export function saveDraft(key, text, files = []) {
  try {
    if (!String(text || '').trim() && !files.length) localStorage.removeItem(PREFIX + key);
    else localStorage.setItem(PREFIX + key, JSON.stringify({ text: String(text || ''), files, at: Date.now() }));
  } catch (e) { /* private window or full: the words stay only in the box */ }
}

export const clearDraft = (key) => { try { localStorage.removeItem(PREFIX + key); } catch (e) { /* fine */ } };

// Every box's words written now (before the page starts over: util.js reloadFor).
export function flushDrafts() {
  for (const [f, el] of live) {
    try { f(); } catch (e) { /* one box's trouble stays its own */ }
    if (!el.isConnected) live.delete(f);            // a box drawn over: written, and let go
  }
}

// Keep `el`'s words under `key`. Puts kept words back if the box is empty (returns them as `restored`), unless
// `restore: false`. `files()` names the files added but not sent (kept by name only: a file cannot be kept).
// clear() after sending; save() after changing el.value by hand; stop() when the box goes for good (its words stay).
export function keepDraft(el, key, { files = null, restore = true } = {}) {
  let timer = null;
  const save = () => {
    clearTimeout(timer); timer = null;
    saveDraft(key, el.value, files ? files() : []);
  };
  const later = () => { clearTimeout(timer); timer = setTimeout(save, WAIT_MS); };
  const flush = () => { if (timer) save(); };
  el.addEventListener('input', later);
  el.addEventListener('blur', flush);
  live.set(flush, el);
  let restored = null, restoredFiles = [];
  if (restore) {
    const d = readDraft(key);
    if (d) {
      if (!el.value && d.text) { el.value = d.text; restored = d.text; }
      restoredFiles = d.files;
    }
  }
  return {
    restored, restoredFiles,
    save, flush,
    clear: () => { clearTimeout(timer); timer = null; clearDraft(key); },
    stop: () => { flush(); live.delete(flush); el.removeEventListener('input', later); el.removeEventListener('blur', flush); },
  };
}

// Leaving the screen (the app going to the background, the page being closed or started over): written now.
if (typeof document !== 'undefined') {
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') flushDrafts(); });
  window.addEventListener('pagehide', flushDrafts);
  // Old drafts go (two weeks), once a load.
  try {
    for (let i = localStorage.length - 1; i >= 0; i--) {
      const k = localStorage.key(i);
      if (k && k.startsWith(PREFIX) && !readDraft(k.slice(PREFIX.length))) localStorage.removeItem(k);
    }
  } catch (e) { /* fine */ }
}
