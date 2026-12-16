// The side menu of a computer, as a rail (Settings › Layout › Side menu): the logo and an icon for each screen, opening over the page
// to the full menu when the pointer is on it or the keyboard is in it. "Open" keeps the full menu in place. One class on <html>,
// "nav-icons" (the default); app.css does the layout, this file the opening. Kept with the login ("side_menu") and in this browser.
const root = document.documentElement;
const WIDE = '(min-width: 1100px)';             // below it the menu is already a slim rail (app.css), or the phone's bar
const DELAY = 150;                              // ms the pointer rests on the rail before it opens, so crossing it does not flash it
export const SIDE_MENUS = ['icons', 'open'];

export function setSideMenu(value) {
  const icons = value !== 'open';
  root.classList.toggle('nav-icons', icons);
  try { localStorage.setItem('logos-side-menu', icons ? 'icons' : 'open'); } catch (e) { /* private window */ }
  const nav = document.querySelector('.nav');
  if (nav && !icons) nav.classList.remove('open');
  window.dispatchEvent(new Event('logos:nav-rail'));
}
export const railOn = () => root.classList.contains('nav-icons') && matchMedia(WIDE).matches;

// How much room the menu takes in the page: the rail's width while it is a rail (it opens over the page), else its own.
export function navFlowWidth() {
  const nav = document.querySelector('.nav');
  if (!nav || getComputedStyle(nav).display === 'none') return 0;
  if (railOn()) return parseInt(getComputedStyle(root).getPropertyValue('--rail-w'), 10) || 64;
  return nav.getBoundingClientRect().width;
}

export function start() {
  const nav = document.querySelector('.nav');
  if (!nav) return;
  let hover = false, escPointer = false, escEl = null, timer = 0, touch = false;
  const isOpen = () => nav.classList.contains('open');
  // A name on each icon while the menu is closed (the words stay in the page for screen readers either way).
  const names = () => {
    const tip = railOn() && !isOpen();
    for (const a of nav.querySelectorAll('.nav-links a, .nav-more-btn')) {
      const label = a.querySelector('.nav-label');
      if (tip && label) a.title = label.textContent.trim(); else if (a.dataset.railTip === '1') a.removeAttribute('title');
      a.dataset.railTip = tip ? '1' : '';
    }
  };
  const set = (open) => {
    clearTimeout(timer);
    if (open && !railOn()) open = false;
    if (isOpen() !== open) nav.classList.toggle('open', open);
    names();
  };
  const keyboardIn = () => nav.contains(document.activeElement) && document.activeElement.matches(':focus-visible');
  const settle = () => { if (!hover && !keyboardIn()) set(false); };

  nav.addEventListener('pointerenter', (e) => {
    if (e.pointerType === 'touch') return;
    hover = true;
    if (!isOpen() && !escPointer && railOn()) { clearTimeout(timer); timer = setTimeout(() => set(true), DELAY); }
  });
  nav.addEventListener('pointerleave', (e) => {
    if (e.pointerType === 'touch') return;
    hover = false; escPointer = false; clearTimeout(timer);
    settle();
  });
  nav.addEventListener('focusin', (e) => {
    if (e.target === escEl) return;
    escEl = null;
    if (!railOn() || !e.target.matches(':focus-visible')) return;
    set(true);
  });
  nav.addEventListener('focusout', (e) => {
    if (e.relatedTarget && nav.contains(e.relatedTarget)) return;
    escEl = null;
    setTimeout(settle, 0);
  });
  nav.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape' || !isOpen()) return;
    escPointer = hover; escEl = document.activeElement; set(false);
  });
  // A finger (a tablet on its side): a tap on the rail opens it, a tap on an item goes there and closes it, a tap outside closes it.
  document.addEventListener('pointerdown', (e) => {
    touch = e.pointerType === 'touch';
    if (isOpen() && !nav.contains(e.target)) set(false);
  }, true);
  nav.addEventListener('click', (e) => {
    if (!railOn() || !touch) return;
    if (!isOpen()) { e.preventDefault(); e.stopPropagation(); set(true); return; }
    if (e.target.closest('a')) { set(false); if (document.activeElement && nav.contains(document.activeElement)) document.activeElement.blur(); }
  }, true);

  matchMedia(WIDE).addEventListener('change', () => { if (!railOn()) set(false); names(); });
  window.addEventListener('logos:nav-rail', () => { if (!railOn()) set(false); names(); });
  new MutationObserver(names).observe(nav.querySelector('.nav-links'), { childList: true, subtree: true });
  names();
}
