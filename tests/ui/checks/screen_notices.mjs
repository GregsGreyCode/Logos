// The page's own messages in one stack (2 Dec: "keep notifications to a top right or top left, in a place that looks
// good and doesn't cover other elements ... including where notifications appear on desktop"). notices.js: can't reach
// Logos, Logos has been updated and the chat open in another window are cards in one stack; on a computer in the corner
// chosen in Settings › Notifications › On screen (top right unless chosen), clear of the header band, the left menu and
// the chat's box; on a phone just under the top bar. Newest on top, past three "+N more". Then the chat's one-window lock
// (real mx.js, two pages of one profile): a hidden window hands the chat to the one on screen by itself, never when both
// are on screen; the bar only on the chat's screens, Home's Messages says it quietly. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2] || '.';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const box = async (page, sel) => { const l = page.locator(sel).first(); return (await l.count()) && await l.isVisible() ? l.boundingBox() : null; };
const apart = (a, b) => !a || !b || a.x + a.width <= b.x || b.x + b.width <= a.x || a.y + a.height <= b.y || b.y + b.height <= a.y;
const fmt = (b) => (b ? [b.x, b.y, b.width, b.height].map(Math.round).join(',') : 'none');
const cards = (page) => page.$$eval('.screen-notes > .screen-note', (els) => els.filter((e) => e.getClientRects().length).map((e) => {
  const r = e.getBoundingClientRect(); return { cls: e.className, x: r.x, y: r.y, width: r.width, height: r.height }; }));
const stackBox = (page) => page.$eval('.screen-notes', (e) => { const r = e.getBoundingClientRect(); return { x: r.x, y: r.y, width: r.width, height: r.height }; });

// The person's prefs as the server keeps them: what is PUT comes back with /api/v2/me, after a reload too. `commit`: the
// Logos the server says it runs (changed below to bring up "Logos has been updated").
async function server(ctx, saved, version) {
  await ctx.route('**/api/v2/me/prefs', async (r) => {
    if (r.request().method() === 'PUT') Object.assign(saved, JSON.parse(r.request().postData() || '{}'));
    r.fulfill({ json: { ok: true } });
  });
  await ctx.route('**/api/v2/me', async (r) => {
    const res = await r.fetch(); const me = await res.json();
    me.prefs = { ...me.prefs, ...saved }; me.version = { commit: version.commit, date: 1795392000 };
    r.fulfill({ response: res, json: me });
  });
}
const visible = (page) => page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));

// 1. A computer, 1440 x 900: each of the three in the stack, top right, clear of everything.
{
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const saved = {}, version = { commit: 'abc1234' };
  await server(ctx, saved, version);
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(1800);
  ok(await page.locator('.screen-note').count() === 0, 'desk: no messages while all is well');
  // Logos has been updated (app.js upToDate, the check when the page comes back to the screen)
  version.commit = 'def5678'; await visible(page); await page.waitForTimeout(800);
  ok(await page.locator('.screen-notes > .update-bar').isVisible(), 'desk: "Logos has been updated" is a card in the stack');
  // Can't reach Logos (reach.js): the server does not answer its look
  await page.route('**/sw.js', (r) => r.abort()); await page.route('**/api/**', (r) => r.abort());   // nothing answers (7 Dec: one answer ends the wait)
  await page.evaluate(() => import('/ui/reach.js').then((r) => r.lost()));
  await page.waitForSelector('.screen-notes > .reach-bar', { timeout: 15000 }).catch(() => {});
  ok(await page.locator('.screen-notes > .reach-bar[role="alert"]').isVisible(), 'desk: "Can\'t reach Logos" is a card in the stack (role alert)');
  ok(await page.locator('.screen-notes > .update-bar[role="status"]').count() === 1, 'desk: the calm one is role status');
  let c = await cards(page);
  ok(c.length === 2 && /reach-bar/.test(c[0].cls), `desk: the newest on top (${c.map((x) => x.cls.split(' ').pop()).join(', ')})`);
  const s = await stackBox(page);
  ok(Math.abs(s.x + s.width - (1440 - 16)) <= 2 && s.y >= 68 + 8 && s.y <= 90 && s.width <= 370, `desk: top right, below the header band, ~360 wide (${fmt(s)})`);
  for (const sel of ['.acct-corner', '.home-edit-link', '.home-date', '.nav', '.home-head h1']) {
    const b = await box(page, sel);
    ok(c.every((x) => apart(x, b)), `desk: does not cover ${sel} (${fmt(b)})`);
  }
  await page.screenshot({ path: `${OUT}/desk/screen-notices-tr.png` });
  // keyboard: the buttons can be reached with Tab
  const tabbable = await page.$$eval('.screen-notes button', (bs) => bs.every((b) => b.tabIndex >= 0 && !b.disabled));
  ok(tabbable, 'desk: its buttons are reachable by keyboard');
  // Later (✕) on the update: gone, and not back on the next check
  await page.locator('.screen-notes > .update-bar .screen-note-x').click(); await page.waitForTimeout(200);
  await visible(page); await page.waitForTimeout(600);
  ok(await page.locator('.screen-notes > .update-bar').count() === 0, 'desk: Later dismisses the update card (until the next start)');
  // Back: the warning goes by itself
  await page.unroute('**/sw.js'); await page.unroute('**/api/**');
  await page.evaluate(() => import('/ui/reach.js').then((r) => r.ok()));
  await page.waitForTimeout(300);
  ok(await page.locator('.screen-notes > .reach-bar').count() === 0, 'desk: the warning goes once the server answers');

  // Four at once: three show, the oldest folds into "+1 more"; it unfolds.
  await page.evaluate(() => import('/ui/notices.js').then((n) => { for (const i of [1, 2, 3, 4]) n.show(`t${i}`, { text: [`Message ${i}`], dismiss: () => {} }); }));
  await page.waitForTimeout(200);
  c = await cards(page);
  ok(c.length === 3 && await page.locator('.screen-note-more').textContent() === '+1 more', `desk: four messages: three show, "+1 more" (${c.length})`);
  ok(c[0].y < c[1].y && c[1].y < c[2].y && /Message 4/.test(await page.locator('.screen-notes > .screen-note').first().textContent()), 'desk: the newest first');
  await page.screenshot({ path: `${OUT}/desk/screen-notices-more.png` });
  await page.locator('.screen-note-more').click(); await page.waitForTimeout(150);
  ok((await cards(page)).length === 4 && await page.locator('.screen-note-more').textContent() === 'Show fewer', 'desk: "+1 more" shows them all');
  await page.evaluate(() => import('/ui/notices.js').then((n) => { for (const i of [1, 2, 3]) n.hide(`t${i}`); }));

  // The corner, chosen in Settings › Notifications › On screen: moved at once, kept after a reload.
  await page.goto(`${BASE}/#/settings/notifications`); await page.waitForTimeout(1500);
  ok(await page.locator('.notify-on-screen select[name="notice_corner"]').inputValue() === 'tr' && await page.locator('.notify-on-screen .st-pic .note-corner-pic[data-c="tr"]').isVisible(),
    'settings: Top right unless chosen, a dropdown with the corner pictured beside it');
  await page.locator('.notify-on-screen').scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${OUT}/desk/screen-notices-settings.png` });
  const want = { tl: (b) => b.x >= 216 + 8 && b.x <= 216 + 24 && b.y >= 76 && b.y <= 90, tr: (b) => Math.abs(b.x + b.width - 1424) <= 2 && b.y <= 90,
    br: (b) => Math.abs(b.x + b.width - 1424) <= 2 && Math.abs(b.y + b.height - (900 - 16)) <= 2, bl: (b) => b.x >= 224 && b.x <= 240 && Math.abs(b.y + b.height - 884) <= 2 };
  for (const corner of ['tl', 'br', 'bl', 'tr', 'tl']) {
    await page.locator('.notify-on-screen select[name="notice_corner"]').selectOption(corner); await page.waitForTimeout(300);
    const b = (await cards(page))[0];
    ok(b && want[corner](b) && saved.notice_corner === corner, `settings: ${corner}: the message moves there at once, saved (${fmt(b)})`);
  }
  await page.goto(`${BASE}/#/home`); await page.reload(); await page.waitForTimeout(1500);
  await page.evaluate(() => import('/ui/notices.js').then((n) => n.show('t9', { text: ['After a reload'] })));
  await page.waitForTimeout(200);
  let b = (await cards(page))[0];
  ok(b && want.tl(b), `desk: after a reload it is still top left (${fmt(b)})`);
  for (const sel of ['.nav', '.home-date', '.home-head h1']) ok(apart(b, await box(page, sel)), `desk: top left does not cover ${sel}`);
  await page.screenshot({ path: `${OUT}/desk/screen-notices-tl.png` });

  // Bottom corners on a chat: above its box, not over it.
  for (const corner of ['br', 'bl']) {
    await page.evaluate((cn) => import('/ui/notices.js').then((n) => n.setCorner(cn)), corner);
    await page.goto(`${BASE}/#/chat/gary`); await page.waitForTimeout(1500);
    await page.evaluate(() => import('/ui/notices.js').then((n) => n.show('t9', { text: ['On a chat'] })));
    await page.waitForTimeout(2300);                               // measured again within two seconds
    b = (await cards(page))[0];
    const comp = await box(page, 'form.composer');
    ok(b && comp && b.y + b.height <= comp.y - 4, `chat: ${corner}: above the chat's box (${fmt(b)} / box at ${comp && Math.round(comp.y)})`);
    ok(apart(b, await box(page, '.nav')), `chat: ${corner}: not over the left menu`);
    await page.screenshot({ path: `${OUT}/desk/screen-notices-${corner}.png` });
  }
  ok(errs.length === 0, `desk: no page errors ${errs.join('|')}`);
  await ctx.close();
}

// 2. "Reload by itself when I'm not typing": a newer Logos starts the page over instead of asking.
{
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const saved = { update_reload: 'auto' }, version = { commit: 'abc1234' };
  await server(ctx, saved, version);
  const page = await ctx.newPage();
  let loads = 0; page.on('load', () => { loads += 1; });
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(1500);
  const before = loads;
  version.commit = 'def5678'; await visible(page); await page.waitForTimeout(1500);
  ok(loads > before, 'auto: a newer Logos while on the page: it starts over by itself (nothing typed)');
  await ctx.close();
}

// 3. A phone: just under the top bar, the width of the screen, not over the tab bar; on a chat too.
{
  const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
  const saved = { notice_corner: 'br' }, version = { commit: 'abc1234' };      // a computer's corner does not apply
  await server(ctx, saved, version);
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  for (const hash of ['#/home', '#/chat/gary']) {
    await page.goto(`${BASE}/${hash}`); await page.waitForTimeout(1500);
    await page.evaluate(() => import('/ui/notices.js').then((n) => { n.show('a', { text: ['First'], dismiss: () => {} }); n.show('b', { tone: 'warn', text: ['Second'] }); }));
    await page.waitForTimeout(300);
    const c = await cards(page);
    const top = await box(page, '.topbar') || await box(page, '.agent-bar');
    const tabs = await box(page, '.tabbar');
    ok(c.length === 2 && top && c[0].y >= top.y + top.height && c[0].y <= top.y + top.height + 16, `phone ${hash}: just under the top bar (${fmt(c[0])} / ${fmt(top)})`);
    ok(c.every((x) => x.x >= 10 && x.x + x.width <= 402 && x.width >= 380), `phone ${hash}: the width of the screen less a margin`);
    ok(c.every((x) => apart(x, tabs) && apart(x, top)), `phone ${hash}: not over the top bar or the tab bar`);
    if (hash === '#/home') await page.screenshot({ path: `${OUT}/screen-notices-phone.png` });
  }
  ok(errs.length === 0, `phone: no page errors ${errs.join('|')}`);
  await ctx.close();
}

// 4. The chat in one window (real mx.js and its lock): handed over by itself to the window on screen.
{
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const errs = [];
  const loads = new Map();
  const open = async (shown = true, app = false) => {
    const p = await ctx.newPage(); p.on('pageerror', (e) => errs.push(e.message));
    loads.set(p, 0); p.on('load', () => loads.set(p, loads.get(p) + 1));
    if (app) await p.addInitScript(() => { const mm = window.matchMedia.bind(window); window.matchMedia = (q) => (/display-mode: standalone/.test(q) ? { matches: true, media: q, addEventListener() {}, removeEventListener() {} } : mm(q)); });
    await p.route('**/_matrix/**', (r) => r.fulfill({ status: 500, json: {} }));
    await p.goto(`${BASE}/ui/sw.js`);
    await p.evaluate(async (shown) => {
      window.__vis = shown ? 'visible' : 'hidden';
      Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => window.__vis });
      const mx = await import('/ui/mx.js?real&lock');
      localStorage.setItem('logos-mx-session:@me:test', JSON.stringify({ userId: '@me:test', accessToken: 't', deviceId: 'D' }));
      mx.bind('@me:test');
      window.__t = { mx };
      mx.get().catch(() => {});
    }, shown);
    await p.waitForTimeout(1200);
    return p;
  };
  const show = (p, v) => p.evaluate((v) => { window.__vis = v; document.dispatchEvent(new Event('visibilitychange')); }, v);
  const st = (p) => p.evaluate(() => ({ elsewhere: window.__t.mx.elsewhere(), words: window.__t.mx.elsewhereWords() }));
  const a = await open(true);
  ok(!(await st(a)).elsewhere, 'one window: it has the chat');
  // Both on screen: the second does not take it.
  const b = await open(true);
  ok((await st(b)).elsewhere && !(await st(a)).elsewhere, 'both on screen: the second does not take the chat (Use here decides)');
  ok((await st(b)).words === 'Chat is open in another browser tab', `and says where it is ("${(await st(b)).words}")`);
  // The first goes behind: the second, brought to the screen, takes it by itself (and starts over to run it).
  await show(a, 'hidden'); await b.waitForTimeout(100);
  await show(b, 'visible'); await b.waitForTimeout(1500);
  ok(loads.get(b) >= 2, 'the window with the chat is hidden: the one on screen takes it by itself (starts over with it)');
  ok((await st(a)).elsewhere, 'and the hidden one has stopped its chat');
  // Not straight back (no ping-pong): the first brought back at once does not take it again.
  await b.evaluate(async () => {                                     // b started over: open the chat again there
    window.__vis = 'visible'; Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => window.__vis });
    const mx = await import('/ui/mx.js?real&lock'); mx.bind('@me:test'); window.__t = { mx }; mx.get().catch(() => {});
  });
  await b.waitForTimeout(1200);
  ok(!(await st(b)).elsewhere, '(started over, it runs the chat)');
  const held = await a.evaluate(async () => (await navigator.locks.query()).held.filter((l) => l.name === 'logos-chat-@me:test').length);
  ok(held === 1, 'one chat lock, held once');
  await show(b, 'hidden'); await show(a, 'visible'); await a.waitForTimeout(1500);
  ok((await st(a)).elsewhere && loads.get(a) === 1, 'brought back within seconds of a hand-over: it does not take it back (no ping-pong)');
  // A new window opened on screen while the chat's window is hidden takes it at once, without starting over.
  await a.evaluate(() => localStorage.removeItem('logos-chat-auto'));
  await show(a, 'hidden');
  const c = await open(true, true);                                  // the installed app this time
  ok(!(await st(c)).elsewhere && loads.get(c) === 1, 'a new window on screen, the chat\'s window hidden: it takes the chat at once');
  ok((await st(b)).elsewhere, '(the hidden one stopped its own)');
  await show(a, 'visible'); await a.waitForTimeout(400);
  await a.evaluate(() => window.__t.mx.elsewhere());
  ok((await st(a)).words === 'Chat is open in the Logos app', `another window can tell it is the installed app ("${(await st(a)).words}")`);
  await a.close(); await b.close(); await c.close();
  ok(errs.length === 0, `lock: no page errors ${errs.join('|')}`);
  await ctx.close();
}

// 5. The bar only on the chat's screens; Home's Messages says it in a quiet line (fake mx).
{
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(1500);
  await page.evaluate(() => { window.__mx.goElsewhere(); window.__mx.holderIs('app'); }); await page.waitForTimeout(300);
  ok(!(await page.locator('.elsewhere-bar').isVisible().catch(() => false)), 'elsewhere: no bar on the Calendar');
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(1500);
  ok(!(await page.locator('.elsewhere-bar').isVisible().catch(() => false)), 'elsewhere: no bar on Home');
  const line = page.locator('.home-messages .home-msg-elsewhere');
  ok(await line.isVisible() && /Chat is open in the Logos app/.test(await line.textContent()) && await line.locator('button', { hasText: 'Use here' }).count() === 1,
    `elsewhere: Home's Messages says it quietly, with Use here ("${await line.textContent().catch(() => '')}")`);
  await page.screenshot({ path: `${OUT}/desk/screen-notices-home-line.png` });
  await page.goto(`${BASE}/#/chat/gary`); await page.waitForTimeout(1200);
  const bar = page.locator('.screen-notes > .elsewhere-bar');
  ok(await bar.isVisible() && /in the Logos app/.test(await bar.textContent()), 'elsewhere: the bar on the chat\'s screen, saying where');
  await page.screenshot({ path: `${OUT}/desk/screen-notices-elsewhere.png` });
  await bar.locator('button', { hasText: 'Use here' }).click(); await page.waitForTimeout(200);
  ok(await page.evaluate(() => window.__mx.usedHere) === 1, 'elsewhere: Use here takes the chat');
  ok(errs.length === 0, `elsewhere: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
