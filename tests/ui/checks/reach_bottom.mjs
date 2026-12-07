// "Can we place 'Logos is disconnected' and Tailscale errors to the bottom of the screen above the navbar on mobile?"
// (7 Dec). On a phone the connection message (reach.js: can't reach Logos, is Tailscale on?) has a stack of its own
// (notices.js, low) at the bottom: just above the tab bar, above a chat's box, or above the edge when there is no bar;
// newest nearest the bar, never over the bar or the box, the page's last item still reachable above it. Other messages
// stay under the top bar; on a computer nothing moved. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2] || '.';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const rect = (page, sel) => page.evaluate((s) => { const e = document.querySelector(s); if (!e || !e.getClientRects().length) return null;
  const r = e.getBoundingClientRect(); return { x: r.x, y: r.y, width: r.width, height: r.height, bottom: r.bottom }; }, sel);
const apart = (a, b) => !a || !b || a.x + a.width <= b.x || b.x + b.width <= a.x || a.y + a.height <= b.y || b.y + b.height <= a.y;
const fmt = (b) => (b ? [b.x, b.y, b.width, b.height].map(Math.round).join(',') : 'none');
const lowCards = (page) => page.$$eval('.screen-notes-low > .screen-note', (els) => els.filter((e) => e.getClientRects().length).map((e) => {
  const r = e.getBoundingClientRect(); return { id: e.dataset.notice, x: r.x, y: r.y, width: r.width, height: r.height, bottom: r.bottom }; }));
const sideways = (page) => page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
const keyboard = (page, on) => page.evaluate((on) => {
  document.documentElement.classList.toggle('keyboard-open', on); window.dispatchEvent(new Event('resize')); }, on);
async function cutOff(page) {                       // the server stops answering: the line comes up (reach.js)
  await page.route('**/sw.js', (r) => r.abort()); await page.route('**/api/**', (r) => r.abort());   // nothing answers (7 Dec: one answer ends the wait)
  await page.evaluate(() => import('/ui/reach.js').then((r) => r.lost()));
  await page.waitForSelector('.reach-bar', { timeout: 15000 }).catch(() => {});
  await page.waitForTimeout(300);
}
async function backOn(page) {
  await page.unroute('**/sw.js'); await page.unroute('**/api/**');
  await page.evaluate(() => import('/ui/reach.js').then((r) => r.ok()));
  await page.waitForTimeout(300);
}

// 1. A phone, 412 x 915.
{
  const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(1800);
  await cutOff(page);
  let c = await lowCards(page);
  const tabs = await rect(page, '.tabbar');
  ok(c.length === 1 && c[0].id === 'reach' && await page.locator('.screen-notes-low > .reach-bar[role="alert"]').count() === 1,
    `home: "Can't reach Logos" in the bottom stack, role alert (${c.length})`);
  ok(/Can.t reach Logos\. Is Tailscale on\?/.test(await page.locator('.reach-bar').textContent()), 'home: the same words');
  ok(c[0] && tabs && c[0].bottom <= tabs.y + 1 && c[0].bottom >= tabs.y - 12, `home: its foot just above the tab bar (${fmt(c[0])} / bar at ${tabs && Math.round(tabs.y)})`);
  ok(c.every((x) => apart(x, tabs)), 'home: not over the tab bar');
  ok(c[0] && c[0].x >= 10 && c[0].x + c[0].width <= 402 && c[0].width >= 380, `home: the width of the screen less a margin (${fmt(c[0])})`);
  ok(!(await sideways(page)), 'home: nothing scrolls sideways');
  // The page's last item can be scrolled clear of it.
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight)); await page.waitForTimeout(300);
  const lastBottom = await page.evaluate(() => {
    let b = 0;
    for (const e of document.querySelectorAll('#view *')) {
      if (!e.getClientRects().length || getComputedStyle(e).position === 'fixed') continue;
      const r = e.getBoundingClientRect(); if (r.width && r.height) b = Math.max(b, r.bottom);
    }
    return b;
  });
  c = await lowCards(page);
  ok(lastBottom && lastBottom <= c[0].y + 1, `home: scrolled to the end, the last item is above it (${Math.round(lastBottom)} / notice at ${Math.round(c[0].y)})`);
  await page.evaluate(() => window.scrollTo(0, 0)); await page.waitForTimeout(200);
  await page.screenshot({ path: `${OUT}/reach-bottom-home.png` });

  // Another message stays under the top bar; two connection messages stack upward, the newest nearest the bar.
  await page.evaluate(() => import('/ui/notices.js').then((n) => {
    n.show('calm', { text: ['Not about the connection'], dismiss: () => {} });
    n.show('reach2', { tone: 'warn', role: 'alert', low: true, text: ['A second connection message'] });
  }));
  await page.waitForTimeout(300);
  c = await lowCards(page);
  const calm = await rect(page, '.screen-notes:not(.screen-notes-low) > [data-notice="calm"]');
  const top = await rect(page, '.topbar');
  ok(calm && top && calm.y >= top.y + top.height && calm.y <= top.y + top.height + 16, `home: another message stays under the top bar (${fmt(calm)})`);
  ok(c.length === 2 && c[0].id === 'reach2' && c[0].y > c[1].y && c[1].bottom <= c[0].y && c[0].bottom <= tabs.y + 1,
    `home: two stack upward, the newest nearest the bar, no overlap (${c.map((x) => `${x.id}@${fmt(x)}`).join(' ')})`);
  await page.screenshot({ path: `${OUT}/reach-bottom-two.png` });
  await page.evaluate(() => import('/ui/notices.js').then((n) => { n.hide('calm'); n.hide('reach2'); }));
  await page.waitForTimeout(300);

  // "Logos was updated · See what's new" (whats-new.js; 7 Dec: "the see what's new can be moved to the bottom above the
  // navbar too"): in the same bottom stack, above the connection message, neither over the other nor the bar.
  await page.evaluate(() => import('/ui/whats-new.js').then((w) => w.updatedToast('abc1234')));
  await page.waitForTimeout(400);
  c = await lowCards(page);
  const upd = c.find((x) => x.id === 'updated'), conn = c.find((x) => x.id === 'reach');
  ok(upd && conn && await page.locator('.screen-notes-low > .updated-note').isVisible(), `home: "Logos was updated" in the bottom stack too (${c.map((x) => x.id).join(',')})`);
  ok(upd && conn && upd.bottom <= conn.y && conn.bottom <= tabs.y + 1 && apart(upd, conn) && apart(upd, tabs) && apart(conn, tabs),
    `home: the connection message nearest the bar, "Logos was updated" above it, no overlap (${fmt(upd)} / ${fmt(conn)} / bar at ${Math.round(tabs.y)})`);
  ok(await page.locator('.screen-notes-low > .updated-note').getByRole('button', { name: "See what's new" }).isVisible()
    && await page.locator('.screen-notes-low > .updated-note .screen-note-x').isVisible(), 'home: with See what\'s new and Dismiss');
  await page.screenshot({ path: `${OUT}/reach-bottom-updated.png` });
  await page.locator('.screen-notes-low > .updated-note .screen-note-x').click(); await page.waitForTimeout(300);
  ok(await page.locator('.updated-note').count() === 0, 'home: Dismiss takes it away');

  // No tab bar (the keyboard is up): just above the bottom edge.
  await keyboard(page, true); await page.waitForTimeout(300);
  c = await lowCards(page);
  ok(c[0] && c[0].bottom <= 915 && c[0].bottom >= 915 - 16, `no bar: just above the bottom edge (${fmt(c[0])})`);
  await keyboard(page, false);

  // The chat: above its box, never over the box or Send; its last message reachable.
  await page.goto(`${BASE}/#/chat/gary`); await page.waitForTimeout(1800);
  await cutOff(page);                                                    // (the chat's own requests were answered)
  await page.waitForTimeout(2300);                                       // measured again within two seconds
  c = await lowCards(page);
  const comp = await rect(page, '#view form.composer');
  const send = await rect(page, '#view form.composer button[type="submit"]');
  ok(c[0] && comp && c[0].bottom <= comp.y + 1 && c[0].bottom >= comp.y - 12, `chat: its foot just above the chat's box (${fmt(c[0])} / box at ${comp && Math.round(comp.y)})`);
  ok(apart(c[0], comp) && apart(c[0], send) && apart(c[0], await rect(page, '.tabbar')), `chat: not over the box, Send (${fmt(send)}) or the tab bar`);
  ok(!(await sideways(page)), 'chat: nothing scrolls sideways');
  const lastMsg = await page.evaluate(async () => {
    const log = document.querySelector('#view .chat .log'); if (!log) return null;
    log.scrollTop = log.scrollHeight;
    await new Promise((r) => setTimeout(r, 200));
    const kids = [...log.querySelectorAll('.msg')].filter((e) => e.getClientRects().length);
    return kids.length ? kids[kids.length - 1].getBoundingClientRect().bottom : null;
  });
  ok(lastMsg && lastMsg <= c[0].y + 1, `chat: scrolled to the end, the last message is above it (${lastMsg && Math.round(lastMsg)} / notice at ${Math.round(c[0].y)})`);
  await page.screenshot({ path: `${OUT}/reach-bottom-chat.png` });
  // Keyboard up on the chat (no bar): still above the box.
  await keyboard(page, true); await page.waitForTimeout(300);
  c = await lowCards(page);
  const comp2 = await rect(page, '#view form.composer');
  ok(c[0] && comp2 && c[0].bottom <= comp2.y + 1 && apart(c[0], comp2), `chat, keyboard up: still above the box (${fmt(c[0])} / box at ${comp2 && Math.round(comp2.y)})`);
  await keyboard(page, false);

  // Back: gone, and the room at the foot with it.
  await backOn(page);
  ok(await page.locator('.reach-bar').count() === 0 && !(await page.evaluate(() => document.documentElement.classList.contains('notes-low'))),
    'back: the line and the room for it go');
  // "Logos was updated" alone (on the chat: above its box; on Home: just above the bar).
  await page.evaluate(() => import('/ui/whats-new.js').then((w) => w.updatedToast('abc1234')));
  await page.waitForTimeout(2300);
  c = await lowCards(page);
  const comp3 = await rect(page, '#view form.composer');
  ok(c.length === 1 && c[0].id === 'updated' && comp3 && c[0].bottom <= comp3.y + 1 && c[0].bottom >= comp3.y - 12, `chat: "Logos was updated" alone, above the box (${fmt(c[0])})`);
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(1800);
  await page.evaluate(() => import('/ui/whats-new.js').then((w) => w.updatedToast('abc1234')));
  await page.waitForTimeout(400);
  c = await lowCards(page);
  ok(c.length === 1 && c[0].id === 'updated' && c[0].bottom <= tabs.y + 1 && c[0].bottom >= tabs.y - 12, `home: "Logos was updated" alone, just above the bar (${fmt(c[0])})`);
  ok(errs.length === 0, `phone: no page errors ${errs.join('|')}`);
  await ctx.close();
}

// 2. A computer: as before, a card in the corner stack, top right below the header band.
{
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(1800);
  await cutOff(page);
  const b = await rect(page, '.screen-notes:not(.screen-notes-low) > .reach-bar');
  ok(b && Math.abs(b.x + b.width - 1424) <= 2 && b.y >= 76 && b.y <= 90 && b.width <= 370, `desk: top right, below the header band, as before (${fmt(b)})`);
  ok(await page.locator('.screen-notes-low > .screen-note').count() === 0 && !(await page.evaluate(() => document.documentElement.classList.contains('notes-low'))),
    'desk: nothing in the phone\'s bottom stack');
  await page.evaluate(() => import('/ui/whats-new.js').then((w) => w.updatedToast('abc1234')));
  await page.waitForTimeout(400);
  const u = await rect(page, '.screen-notes:not(.screen-notes-low) > .updated-note');
  ok(u && Math.abs(u.x + u.width - 1424) <= 2 && u.y >= 76 && u.y <= 90, `desk: "Logos was updated" top right as before (${fmt(u)})`);
  await page.evaluate(() => import('/ui/notices.js').then((n) => n.hide('updated')));
  await backOn(page);
  // Narrowed to a phone and back: a connection message changes stack (one shown directly: the screen's own requests,
  // answered on a resize, would take the real one away).
  await page.evaluate(() => import('/ui/notices.js').then((n) => n.show('conn', { tone: 'warn', role: 'alert', low: true, text: ['Connection'] })));
  await page.setViewportSize({ width: 412, height: 915 }); await page.waitForTimeout(400);
  ok(await page.locator('.screen-notes-low > [data-notice="conn"]').isVisible(), 'narrowed to a phone: it moves to the bottom');
  await page.setViewportSize({ width: 1440, height: 900 }); await page.waitForTimeout(400);
  ok(await page.locator('.screen-notes:not(.screen-notes-low) > [data-notice="conn"]').isVisible()
    && !(await page.evaluate(() => document.documentElement.classList.contains('notes-low'))), 'wide again: back in the corner, no room kept at the foot');
  ok(errs.length === 0, `desk: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
