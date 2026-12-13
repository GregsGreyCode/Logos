// The side panel (13 Dec, docs/panels.md): a working surface beside a chat, kept by Logos (gateway/panels_api.py) and not in
// the chat. Phase 1 has one kind, Compare (panel-compare.js). On a wide screen it is a column to the right of the chat; on a
// narrower one, or a short one, a full-screen sheet. The chat's address does not hold it (every address change redraws the
// screen): which panel is open is kept in this browser, per chat (logos.panel.<room>|<thread>); a link may carry
// ?panel=pn_… once, which is read and taken out of the address. Only one thing sits to the right of a chat: opening a panel
// closes a chat beside it, and opening one beside closes the panel.
import { h, api, getJSON, icon, ICONS, dialog, ask, when } from './util.js';
import { compareView, applyOps, KIND_ICON } from './panel-compare.js';
import { setPanelDefault } from './column-width.js';

export const DOCK = '(min-width: 1200px) and (min-height: 501px)';
const KINDS = { compare: { label: 'Compare', width: 640, glyph: KIND_ICON, view: compareView } };
const MENU = ['M5 12h.01', 'M12 12h.01', 'M19 12h.01'];
const BACK = ['M15 6l-6 6 6 6'];
const UNDO = ['M9 14L4 9l5-5', 'M4 9h10a6 6 0 0 1 0 12h-3'];
const key = (room, thread) => `logos.panel.${room}|${thread || ''}`;
const PANEL_ID = /^pn_[0-9a-f]{24}$/;
const store = {
  get: (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } },
  set: (k, v) => { try { if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, v); } catch (e) { /* private window */ } },
};
const FOCUS = 'logos.panel.focus';

// ── one panel on screen ──────────────────────────────────────────────────────────────────────
function panelView(host, id, { focus = null, close }) {
  const ctx = host.ctx;
  const el = h('div', { class: 'panel', 'data-panel': id });
  const body = h('div', { class: 'panel-body' });
  let kind = null, v = 0, base = null, title = '', by = '', at = 0, canDelete = false;
  let pending = [], flight = [], timer = 0, poller = 0, sending = false, dead = false, view = null, mode = 'main', menuOpen = false;
  const shown = () => applyOps(base, [...flight, ...pending]);
  const nameFor = (who) => (who === 'agent' ? ctx.agent.display_name : (ctx.nameOf && ctx.nameOf(who)) || who);

  // ── header
  const ico = h('span', { class: 'panel-ico', 'aria-hidden': 'true' });
  const heading = h('h2', { class: 'panel-title' });
  const byLine = h('div', { class: 'panel-by' });
  const undo = h('button', { type: 'button', class: 'panel-btn', 'aria-label': 'Undo the last change', title: 'Undo', onclick: () => undoLast() }, icon(UNDO));
  const more = h('button', { type: 'button', class: 'panel-btn', 'aria-label': 'More', title: 'More', 'aria-haspopup': 'menu', 'aria-expanded': 'false',
    onclick: (e) => { e.stopPropagation(); toggleMenu(); } }, icon(MENU));
  const x = h('button', { type: 'button', class: 'panel-btn panel-x', 'aria-label': 'Close the panel', title: 'Close', onclick: () => close() }, icon(ICONS.close));
  const menu = h('div', { class: 'panel-menu', role: 'menu', hidden: true });
  const head = h('header', { class: 'panel-head' }, ico, h('div', { class: 'panel-heading' }, heading, byLine), undo, h('div', { class: 'panel-more' }, more, menu), x);
  const groupLine = ctx.group ? h('p', { class: 'panel-group' }, 'Everyone in this group sees this.') : null;
  const saying = h('p', { class: 'panel-say', role: 'status' });
  el.append(head, ...(groupLine ? [groupLine] : []), body, saying);

  const onDoc = (e) => { if (menuOpen && !menu.contains(e.target) && e.target !== more) toggleMenu(false); };
  const onKey = (e) => { if (e.key === 'Escape' && menuOpen) { e.stopPropagation(); toggleMenu(false); more.focus(); } };
  document.addEventListener('click', onDoc); el.addEventListener('keydown', onKey);
  function toggleMenu(on = !menuOpen) {
    menuOpen = on; menu.hidden = !on; more.setAttribute('aria-expanded', String(on));
    if (!on) return;
    menu.replaceChildren(
      h('button', { type: 'button', role: 'menuitem', onclick: () => { toggleMenu(false); showVersions(); } }, 'Versions'),
      ...(canDelete ? [h('button', { type: 'button', role: 'menuitem', class: 'danger', onclick: () => { toggleMenu(false); remove(); } }, 'Delete')] : []));
    menu.querySelector('button').focus();
  }

  function paintHead() {
    const k = KINDS[kind] || KINDS.compare;
    ico.replaceChildren(icon(k.glyph));
    heading.textContent = title || k.label;
    byLine.textContent = at ? `Changed by ${nameFor(by)} · ${when(at)}` : '';
    undo.disabled = v <= 1;
  }

  // ── the body: the kind's own view, or the versions
  function paintMain() {
    mode = 'main';
    const k = KINDS[kind];
    if (!k) { body.replaceChildren(h('p', { class: 'panel-line' }, 'This kind of panel is not known here.')); return; }
    view = k.view({ data: shown().data, edit, say });
    body.replaceChildren(view.el);
    if (focus) { const f = focus; focus = null; requestAnimationFrame(() => view.focus(f)); }
  }
  function redraw(flash = []) {
    paintHead();
    if (mode !== 'main' || !view) return;
    const s = shown();
    view.update(s.data);
    if (s.title !== null) heading.textContent = s.title;
    if (flash.length) view.flash(flash);
  }
  const say = (t) => { saying.textContent = t || ''; };

  // ── edits: shown at once, sent 600 ms after the last one; a stale copy (409) is put right and the person's edit goes on top
  function edit(ops) {
    for (const op of ops) {
      const last = pending[pending.length - 1];
      if (op.op === 'set' && 'note' in op && last && last.op === 'set' && last.id === op.id && 'note' in last && !('pick' in last) && !('pick' in op)) pending[pending.length - 1] = op;
      else pending.push(op);
    }
    say('');
    redraw();
    clearTimeout(timer); timer = setTimeout(send, 600);
  }
  async function send() {
    clearTimeout(timer);
    if (sending || !pending.length || dead) return;
    sending = true; flight = pending; pending = [];
    let flash = [];
    try {
      for (let tries = 0; tries < 3; tries++) {
        const r = await api(`/api/v2/panels/${id}`, { method: 'PATCH', body: { v, ops: flight } });
        const j = await r.json().catch(() => ({}));
        if (r.ok) { v = j.v; base = j.data; if (j.title !== undefined) title = j.title; flight = []; break; }
        if (r.status === 409) { v = j.v; base = j.data; flash = j.conflict || []; redraw(flash); continue; }
        throw new Error(j.error || `HTTP ${r.status}`);
      }
      if (flight.length) { say('Not saved just now. Try again.'); flight = []; await refresh(true); }
      else await refresh(true).catch(() => {});
    } catch (e) {
      flight = []; say('Not saved just now. Try again.');
      await refresh(true).catch(() => {});
    } finally {
      sending = false; redraw(flash);
      if (pending.length && !dead) timer = setTimeout(send, 600);
    }
  }
  async function flush() {
    clearTimeout(timer);
    while ((pending.length || sending) && !dead) { if (!sending) await send(); else await new Promise((ok) => setTimeout(ok, 50)); }
    return true;
  }

  // ── what the server holds
  function take(j) {
    kind = j.kind; v = j.v; base = j.data; title = j.title || ''; by = j.by || ''; at = j.updated_at || 0; canDelete = !!j.can_delete;
  }
  async function refresh(force = false) {
    const j = await getJSON(`/api/v2/panels/${id}${force ? '' : `?v=${v}`}`);
    if (j.same) return;
    take(j);
    if (!view || mode !== 'main') { if (mode === 'main') paintMain(); paintHead(); } else redraw();
  }
  function schedule() {
    clearTimeout(poller);
    if (dead) return;
    poller = setTimeout(async () => {
      if (!sending && !pending.length && mode === 'main') await refresh().catch((e) => { if (e && e.status === 404) gone(); });
      schedule();
    }, document.visibilityState === 'visible' ? 4000 : 30000);
  }
  const onVis = () => { if (document.visibilityState === 'visible' && !dead) { clearTimeout(poller); poller = setTimeout(() => { if (!sending && !pending.length && mode === 'main') refresh().catch(() => {}); schedule(); }, 200); } };
  document.addEventListener('visibilitychange', onVis);
  function gone() {
    dead = true;
    store.set(key(ctx.room, ctx.thread), null);
    body.replaceChildren(h('p', { class: 'panel-line' }, 'This panel is gone.'));
    undo.disabled = true; more.disabled = true;
  }

  async function versions() {
    return getJSON(`/api/v2/panels/${id}/versions`);
  }
  async function restore(n) {
    const r = await api(`/api/v2/panels/${id}/restore`, { method: 'POST', body: { v: n } });
    if (!r.ok) { say('Could not restore that version.'); return; }
    pending = []; flight = [];
    await refresh(true);
    paintMain(); paintHead();
  }
  async function undoLast() {
    await flush();
    try {
      const list = await versions();
      const prev = list.find((x) => x.v < v);
      if (!prev) return;
      await restore(prev.v);
    } catch (e) { say('Could not undo just now.'); }
  }
  async function showVersions() {
    await flush();
    mode = 'versions'; view = null;
    const back = h('button', { type: 'button', class: 'panel-back', onclick: () => { paintMain(); paintHead(); } }, icon(BACK), ' Back');
    const list = h('ul', { class: 'panel-versions' });
    body.replaceChildren(h('div', { class: 'panel-versions-box' }, back, h('h3', {}, 'Versions'), list));
    let vs = [];
    try { vs = await versions(); } catch (e) { list.replaceChildren(h('li', { class: 'panel-line' }, 'Could not load the versions.')); return; }
    list.replaceChildren(...vs.map((x) => h('li', { class: 'panel-version' },
      h('div', { class: 'pv-text' }, h('div', { class: 'pv-what' }, x.what || `Version ${x.v}`), h('div', { class: 'pv-by' }, `${nameFor(x.by)} · ${when(x.at)}`)),
      x.v === v ? h('span', { class: 'pv-now' }, 'Now') : h('button', { type: 'button', class: 'btn quiet small pv-restore', onclick: () => restore(x.v) }, 'Restore'))));
  }
  async function remove() {
    const yes = await ask({ title: 'Delete this panel?', text: ctx.group ? 'It goes for everyone in this group.' : '', yes: 'Delete', danger: true });
    if (!yes) return;
    const r = await api(`/api/v2/panels/${id}`, { method: 'DELETE' });
    if (!r.ok) { say('Could not delete it just now.'); return; }
    dead = true; store.set(key(ctx.room, ctx.thread), null); close(true);
  }

  async function start() {
    body.replaceChildren(h('p', { class: 'panel-line' }, 'Loading…'));
    try { take(await getJSON(`/api/v2/panels/${id}`)); } catch (e) {
      if (e && e.status === 404) return gone();
      body.replaceChildren(h('p', { class: 'panel-line' }, 'Could not load this panel.')); return;
    }
    paintMain(); paintHead(); schedule();
  }
  start();
  return {
    el, id, flush,
    focus: (f) => { if (view) view.focus(f); else focus = f; },
    destroy() { dead = true; clearTimeout(timer); clearTimeout(poller); document.removeEventListener('click', onDoc); document.removeEventListener('visibilitychange', onVis); },
  };
}

// ── where panels live for one chat screen ─────────────────────────────────────────────────────
export function createPanels({ root, beside = null, dropBeside }) {
  const html = document.documentElement;
  const dock = window.matchMedia(DOCK);
  let ctx = null, open = null, col = null, sheet = null, gone = false;
  const resize = () => fit();
  const onDockChange = () => { if (open) { const id = open.id; closeView(false); openId(id, {}); } else fit(); };
  window.addEventListener('logos:colwidth', resize);
  window.addEventListener('resize', resize);
  dock.addEventListener('change', onDockChange);

  // The chat keeps its place while the column comes or goes: the last message in view stays where it was.
  function keepPlace(fn) {
    const log = root.querySelector('.chat .log');
    let anchor = null, from = 0, atEnd = false;
    if (log && log.clientHeight) {
      const lr = log.getBoundingClientRect();
      atEnd = log.scrollHeight - log.scrollTop - log.clientHeight < 4;
      const msgs = [...log.querySelectorAll('[data-ev]')];
      anchor = msgs.reverse().find((m) => m.getBoundingClientRect().top < lr.bottom - 1 && m.getBoundingClientRect().bottom > lr.top) || null;
      if (anchor) from = anchor.getBoundingClientRect().bottom - lr.bottom;
    }
    fn();
    if (!log) return;
    const put = () => {
      if (!log.isConnected) return;
      if (atEnd) { log.scrollTop = log.scrollHeight; return; }
      if (anchor && anchor.isConnected) log.scrollTop += (anchor.getBoundingClientRect().bottom - log.getBoundingClientRect().bottom) - from;
    };
    put(); requestAnimationFrame(put);
  }
  // The chat column must stay at least 520 px: the chats list is tucked (not remembered) when it would not, and the
  // panel's width is held to what is left (column-width.js asks for the same cap).
  function fit() {
    if (!col) { html.classList.remove('panel-tuck'); return; }
    const panelW = col.getBoundingClientRect().width || 480;
    const navW = (document.querySelector('.nav') || { getBoundingClientRect: () => ({ width: 0 }) }).getBoundingClientRect().width;
    const chatsW = parseInt(getComputedStyle(html).getPropertyValue('--chats-w'), 10) || 300;
    const wasTucked = html.classList.contains('panel-tuck');
    // The chats column (rail.js) is on from 1100 px unless the person hid it (13 Dec: it was the chat's pinned list from 1400).
    const chatsOn = html.classList.contains('rail-on') && !html.classList.contains('rail-hidden') && window.innerWidth >= 1100;
    const tuck = chatsOn && window.innerWidth - navW - chatsW - panelW < 520;
    if (tuck !== wasTucked) keepPlace(() => html.classList.toggle('panel-tuck', tuck));
  }

  function closeView(forget = true) {
    if (!open) return;
    const o = open; open = null;
    if (sheet) { const s = sheet; sheet = null; s(); }
    if (col) { const c = col; col = null; keepPlace(() => { c.remove(); html.classList.remove('panel-open', 'panel-tuck'); }); }
    o.destroy();
    if (forget && ctx) store.set(key(ctx.room, ctx.thread), null);
  }
  function openId(id, { focus = null } = {}) {
    if (gone || !ctx || !PANEL_ID.test(id)) return;
    if (open && open.id === id) { open.focus(focus); return; }
    closeView(false);
    const kindGuess = 'compare';
    if (dock.matches) {
      const view = panelView({ ctx }, id, { focus, close: () => closeView(true) });
      open = view;
      store.set(key(ctx.room, ctx.thread), id);
      setPanelDefault(KINDS[kindGuess].width);
      keepPlace(() => {
        col = h('aside', { class: 'panel-col', 'aria-label': 'Panel' }, view.el);
        root.append(col); html.classList.add('panel-open');
        fit();
      });
    } else {
      let view = null;
      const s = dialog({ label: 'Panel', cls: 'panel-sheet', beforeClose: () => (view ? view.flush() : true), onClose: () => { if (view) view.destroy(); if (open === view) open = null; sheet = null; } });
      view = panelView({ ctx }, id, { focus, close: () => s.attempt() });
      s.panel.append(view.el);
      sheet = s.close; open = view;
    }
  }

  async function makeCompare(eventId, ids) {
    const r = await api('/api/v2/panels', { method: 'POST', body: { room: ctx.room, thread: ctx.thread, kind: 'compare', from_event: `${eventId}#${ids[0]}`, offers: ids } });   // a reply in sections: one Compare per section (13 Dec)
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !PANEL_ID.test(j.id || '')) throw new Error(j.error || `HTTP ${r.status}`);
    return j.id;
  }
  // The other half of the one right-hand slot: with a chat beside, opening a panel takes it away in one address change;
  // the panel is opened by the screen that appears (it is kept before the change, the column to put in view with it).
  const open1 = (id, focus) => {
    if (dock.matches && beside) {
      store.set(key(ctx.room, ctx.thread), id);
      if (focus) { try { sessionStorage.setItem(FOCUS, focus); } catch (e) { /* none */ } }
      dropBeside();
      return;
    }
    openId(id, { focus });
  };

  return {
    // chat-mx has found the chat's room: a panel kept for it opens by itself on a wide screen
    attach(c) {
      ctx = { ...c, me: c.me || '' };
      let link = null;
      const [path, qs = ''] = location.hash.split('?');
      const q = new URLSearchParams(qs);
      if (q.has('panel')) {
        link = q.get('panel'); q.delete('panel');
        const rest = q.toString();
        history.replaceState(history.state, '', `${location.pathname}${location.search}${path}${rest ? `?${rest}` : ''}`);
      }
      let focus = null;
      try { focus = sessionStorage.getItem(FOCUS); sessionStorage.removeItem(FOCUS); } catch (e) { /* none */ }
      if (link && PANEL_ID.test(link)) { open1(link, focus); return; }
      const kept = store.get(key(ctx.room, ctx.thread));
      if (beside) { if (kept) store.set(key(ctx.room, ctx.thread), null); return; }       // one right-hand slot: the chat beside has it
      if (kept && dock.matches && PANEL_ID.test(kept)) openId(kept, { focus });
    },
    // A tap on one of two or more cards in a message (a wide screen): the person's Compare, with that column in view.
    fromOffers(eventId, ids, id) {
      if (!dock.matches || !ctx || !eventId || eventId.startsWith('~')) return false;
      makeCompare(eventId, ids).then((pid) => open1(pid, id)).catch(() => { /* the card's own sheet is the way back */
        import('./util.js').then((m) => m.offerSheet(id, ids));
      });
      return true;
    },
    // A chip the agent posted (13 Dec): a tap opens its panel (the beside chat, if any, is dropped as for any panel).
    openChip(id) { if (ctx && PANEL_ID.test(id)) open1(id, null); },
    // A chip that has just arrived (chat-mx decides which): on a wide screen only, never over a chat beside, never on a
    // phone or a narrow window; the same panel already open is left as it is. True when it opened.
    autoOpen(id) {
      if (!ctx || beside || !dock.matches || !PANEL_ID.test(id) || (open && open.id === id)) return false;
      openId(id, {});
      return true;
    },
    // The phone's "Compare" link under the cards (also a narrow desktop): the sheet.
    openCompare(eventId, ids, id = null) {
      if (!ctx || !eventId) return;
      makeCompare(eventId, ids).then((pid) => openId(pid, { focus: id })).catch(() => {
        import('./util.js').then((m) => m.offerSheet(ids[0], ids));
      });
    },
    close: () => closeView(true),
    isOpen: () => !!open,
    destroy() {
      gone = true;
      window.removeEventListener('logos:colwidth', resize); window.removeEventListener('resize', resize);
      dock.removeEventListener('change', onDockChange);
      if (sheet) { const s = sheet; sheet = null; s(); }
      if (open) { open.destroy(); open = null; }
      if (col) { col.remove(); col = null; }
      html.classList.remove('panel-open', 'panel-tuck');
    },
  };
}
