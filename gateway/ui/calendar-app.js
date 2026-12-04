// The Calendar as an app of its own (4 Dec): the dashboard entered at /calendar links its own manifest
// (assets/calendar.webmanifest: its own name, icon and identity), so a phone can install it beside Logos and it
// opens straight on the Calendar. Nothing is copied: it is this same page and the same sign-in, and every other
// screen is still a tap away. This file is the small offer to install it, shown on the Calendar screen only when the
// page was entered at /calendar in a browser (never inside an installed app), until it is installed or put away.
import { h, calendarApp, installed } from './util.js';

const PUT_AWAY = 'logos-calendar-install-hint';   // on this device only: another phone should still be offered it
let offer = null;                                 // Chrome's own install question, once it says the page can be installed
const waiting = new Set();

if (typeof window !== 'undefined') {
  window.addEventListener('beforeinstallprompt', (e) => {
    if (!calendarApp()) return;                   // the main Logos keeps the browser's own offer
    e.preventDefault();
    offer = e;
    for (const f of waiting) f();
  });
  window.addEventListener('appinstalled', () => { offer = null; for (const f of waiting) f(true); });
}

const putAway = () => { try { return localStorage.getItem(PUT_AWAY) === '1'; } catch (e) { return false; } };

// The offer, or null when there is nothing to offer here.
export function installHint() {
  if (!calendarApp() || installed() || putAway()) return null;
  const how = h('span', { class: 'cal-app-how' });
  const go = h('button', { type: 'button', class: 'btn small cal-app-install' }, 'Install');
  const no = h('button', { type: 'button', class: 'btn small quiet cal-app-no' }, 'Not now');
  const box = h('aside', { class: 'cal-app-hint', 'aria-label': 'Install Calendar as an app' },
    h('div', { class: 'cal-app-words' }, h('strong', {}, 'Calendar as its own app'), how),
    h('div', { class: 'cal-app-acts' }, go, no));
  const draw = (done) => {
    if (done === true) { waiting.delete(draw); box.remove(); return; }
    go.hidden = !offer;
    how.textContent = offer ? 'Its own icon with your other apps. It opens here, and the rest of Logos is still a tap away.'
      : 'In the browser’s menu (⋮), choose “Add to Home screen”, then “Install”. It opens here, and the rest of Logos is still a tap away.';
  };
  waiting.add(draw);
  draw();
  go.addEventListener('click', async () => {
    const o = offer;
    if (!o) return;
    offer = null;
    try { await o.prompt(); const r = await o.userChoice; if (r && r.outcome === 'accepted') { draw(true); return; } } catch (e) { /* asked already */ }
    draw();
  });
  no.addEventListener('click', () => { try { localStorage.setItem(PUT_AWAY, '1'); } catch (e) { /* private window */ } draw(true); });
  return box;
}
