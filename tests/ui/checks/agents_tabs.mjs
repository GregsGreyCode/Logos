// The Agents page's own chats list, below 1100 px, is two tabs (Agents, Groups) that slide into each other (rooms-list.js, tabs):
// roles and selection, the slide, the swipe and where it hands over to the app's own, counts, "+ New group", the Unread pill, the
// remembered choice, the stage that takes the freed height, motion Still, the pager, and the 1440 px column unchanged.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const URL = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const errs = [];
const open = async (w, h, { touch = true, init = null, hash = '#/chat' } = {}) => {
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, isMobile: touch, hasTouch: touch, deviceScaleFactor: 2 });
  const page = await ctx.newPage(); page.on('pageerror', (e) => errs.push(e.message));
  if (init) await page.addInitScript(init);
  await page.goto(URL + hash); await page.waitForTimeout(2500);
  return { ctx, page, cdp: touch ? await ctx.newCDPSession(page) : null };
};
const swipe = async (cdp, x1, y1, x2, y2, steps = 8) => {
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: x1, y: y1 }] });
  for (let i = 1; i <= steps; i += 1) { await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: x1 + ((x2 - x1) * i) / steps, y: y1 + ((y2 - y1) * i) / steps }] }); await sleep(16); }
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  await sleep(450);
};
const state = (page) => page.evaluate(() => ({
  sel: [...document.querySelectorAll('.void-tab')].map((t) => t.getAttribute('aria-selected')).join(','),
  inert: [...document.querySelectorAll('.void-pane')].map((p) => p.inert).join(','),
  hash: location.hash, stage: Math.round(document.querySelector('.void-field')?.getBoundingClientRect().height || 0),
}));

const rowsBox = (page, sec) => page.evaluate((s) => { const r = document.querySelector(`.void-pane[data-sec="${s}"] a.void-group`).getBoundingClientRect(); return { x: r.left, y: r.top + r.height / 2, w: r.width }; }, sec);
const circles = (page) => page.evaluate(() => {
  const f = document.querySelector('.void-field').getBoundingClientRect();
  const c = [...document.querySelectorAll('.void-field > .agent-mark')].map((m) => { const r = m.querySelector('.mark-top').getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2, r: r.width / 2 }; });
  const inside = c.every((m) => m.x - m.r >= f.left - 1.5 && m.x + m.r <= f.right + 1.5 && m.y - m.r >= f.top - 1.5 && m.y + m.r <= f.bottom + 1.5);
  let apart = true; for (let i = 0; i < c.length; i += 1) for (let j = i + 1; j < c.length; j += 1) if (Math.hypot(c[i].x - c[j].x, c[i].y - c[j].y) < c[i].r + c[j].r - 2) apart = false;
  return { n: c.length, inside, apart };
});
const bounce = async (page) => { await page.evaluate(() => { location.hash = '#/home'; }); await page.waitForTimeout(600); await page.evaluate(() => { location.hash = '#/chat'; }); await page.waitForTimeout(1800); };
const outDir = process.argv[2] || 'out';

// ------------------------------------------------------------------ the phone
{
  const { ctx, page, cdp } = await open(412, 915, { init: () => { try { localStorage.setItem('fake.groups', '10'); } catch (e) { /* about:blank */ } } });
  const noGroupsYet = await page.locator('.void-tab').count();
  ok(noGroupsYet === 2 && await page.locator('[role="tablist"]').count() === 1 && await page.locator('[role="tablist"] > [role="tab"]').count() === 2, 'one tablist with two tabs');
  const names = (await page.locator('.void-tab .void-tab-name').allTextContents()).join(',');
  ok(names === 'Agents,Groups', `the tabs are Agents and Groups (${names})`);
  ok(await page.locator('.void-pane[role="tabpanel"]').count() === 2 && await page.evaluate(() => [...document.querySelectorAll('.void-tab')].every((t) => document.getElementById(t.getAttribute('aria-controls'))?.getAttribute('aria-labelledby') === t.id)),
    'each tab controls a tabpanel that is labelled by it');
  let st = await state(page);
  ok(st.sel === 'true,false' && st.inert === 'false,true', `Agents is selected the first time, the Groups pane is inert (${st.sel} / ${st.inert})`);
  ok(await page.evaluate(() => { const t = [...document.querySelectorAll('.void-tab')]; return t[0].tabIndex === 0 && t[1].tabIndex === -1; }), 'the selected tab is the one in the tab order');
  ok(await page.evaluate(() => { const a = document.querySelector('.void-pane[data-sec="groups"] a'); a.focus(); return document.activeElement !== a; }), 'a row of the hidden pane cannot take the keyboard focus');
  ok(await page.locator('.void-pane[data-sec="agents"] a.void-group').count() === 1 && await page.locator('.void-pane[data-sec="agents"]').evaluate((e) => !e.inert), 'only the Agents rows are reachable');
  const stageAgents = st.stage;
  ok(stageAgents > 300, `the stage is taller than before (${stageAgents} px, it was 240)`);
  ok(await page.locator('.void-new').count() === 0, '"+ New group" is not there on Agents');
  await page.screenshot({ path: `${outDir}/tabs-phone-agents.png` });

  // The slide: transform changes over time, both panes in view part-way, ends on the other pane.
  const samples = await page.evaluate(() => new Promise((res) => {
    const out = [], t0 = performance.now();
    document.querySelector('.void-tab-groups').click();
    const loop = () => {
      const m = new DOMMatrix(getComputedStyle(document.querySelector('.void-track')).transform), reg = document.querySelector('.void-panes').getBoundingClientRect();
      const field = document.querySelector('.void-field').getBoundingClientRect().height;
      out.push({ t: performance.now() - t0, x: m.m41, field, vis: [...document.querySelectorAll('.void-pane')].map((p) => { const r = p.getBoundingClientRect(); return Math.min(r.right, reg.right) - Math.max(r.left, reg.left); }) });
      if (performance.now() - t0 < 360) requestAnimationFrame(loop); else res({ out, w: document.querySelector('.void-track').offsetWidth });
    };
    loop();
  }));
  const xs = new Set(samples.out.map((s) => Math.round(s.x)));
  ok(xs.size >= 4, `tapping Groups slides: the transform goes through ${xs.size} positions`);
  ok(samples.out.some((s) => s.vis[0] > 8 && s.vis[1] > 8), 'both panes are in view part-way');
  ok(Math.abs(samples.out.at(-1).x + samples.w) < 1, 'and it ends on the Groups pane');
  const span = samples.out.filter((s) => s.x < -1 && s.x > -samples.w + 1);
  ok(span.length > 0 && span[0].t >= 0 && span.at(-1).t < 300, `the slide takes about 200 ms (${Math.round(span.at(-1)?.t || 0)} ms)`);
  const fields = samples.out.map((s) => Math.round(s.field));
  ok(new Set(fields).size >= 3 && fields.at(-1) < stageAgents, `the stage eases to the longer list's room (${fields[0]} to ${fields.at(-1)} px, ${new Set(fields).size} steps)`);
  st = await state(page);
  ok(st.sel === 'false,true' && st.inert === 'true,false', `then Groups is selected and the Agents pane is inert (${st.sel} / ${st.inert})`);
  ok(await page.locator('.void-new').count() === 1 && await page.locator('.void-tab-groups').evaluate((t) => t.getBoundingClientRect().width > 0), '"+ New group" shows with Groups selected');
  await page.locator('.void-new').tap(); await page.waitForTimeout(600);
  ok(await page.locator('.void-sheet:not([hidden]) .void-newgroup').count() === 1 && /New group/.test(await page.locator('.void-newgroup h2').innerText()), '"+ New group" opens the new-group sheet');
  await page.locator('.void-newgroup button', { hasText: 'Cancel' }).tap(); await page.waitForTimeout(400);
  await page.screenshot({ path: `${outDir}/tabs-phone-groups.png` });
  ok(st.stage >= 240 && st.stage < stageAgents, `with the long Groups list the stage keeps its floor (${st.stage} px)`);
  const c = await circles(page);
  ok(c.n === 2 && c.inside && c.apart, 'the circles are inside the stage and apart');

  // Pager: pages the shown pane only.
  ok(await page.locator('.void-pane[data-sec="groups"] .pager').count() === 1 && await page.locator('.void-pane[data-sec="agents"] .pager').count() === 0, 'the pager is in the Groups pane only');
  const before = await page.locator('.void-pane[data-sec="agents"] a.void-group').count();
  await page.locator('.void-pane[data-sec="groups"] .pager').getByRole('button', { name: 'Next page' }).tap(); await page.waitForTimeout(500);
  ok(/^9–11 of 11$/.test((await page.locator('.void-pane[data-sec="groups"] .pager-status').innerText()).trim()) && await page.locator('.void-pane[data-sec="agents"] a.void-group').count() === before, 'Next page pages the Groups and leaves the Agents alone');
  await page.locator('.void-pane[data-sec="groups"] .pager').getByRole('button', { name: 'Previous page' }).tap(); await page.waitForTimeout(500);

  // Swipes.
  let rb = await rowsBox(page, 'groups');
  await swipe(cdp, rb.x + rb.w - 40, rb.y, rb.x + 40, rb.y);                // left on Groups: the end; the app has no next tab either
  st = await state(page);
  ok(st.sel === 'false,true' && st.hash === '#/chat', `a swipe left on Groups (the end) stays on Groups, hash ${st.hash}`);
  await swipe(cdp, rb.x + 60, rb.y, rb.x + rb.w - 20, rb.y);               // right on Groups: back to Agents
  st = await state(page);
  ok(st.sel === 'true,false' && st.hash === '#/chat', `a swipe right goes back to Agents without switching the app tab (${st.hash})`);
  rb = await rowsBox(page, 'agents');
  await swipe(cdp, rb.x + rb.w - 20, rb.y, rb.x + 60, rb.y);               // left on Agents: Groups
  st = await state(page);
  ok(st.sel === 'false,true' && st.hash === '#/chat', `a swipe left goes to Groups without switching the app tab (${st.hash})`);
  // follows the finger: part-way, the track is between the panes
  rb = await rowsBox(page, 'groups');
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: rb.x + 80, y: rb.y }] });
  for (let i = 1; i <= 4; i += 1) { await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: rb.x + 80 + i * 20, y: rb.y }] }); await sleep(90); }
  const mid = await page.evaluate(() => new DOMMatrix(getComputedStyle(document.querySelector('.void-track')).transform).m41);
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] }); await sleep(450);
  ok(mid < -250 && mid > -380, `the list follows the finger (${Math.round(mid)} px part-way)`);
  st = await state(page);
  ok(st.sel === 'false,true', 'a short drag settles back to the nearer pane (Groups)');
  // vertical scroll still scrolls
  await page.evaluate(() => { document.querySelector('.chat.void').scrollTop = 0; });
  rb = await rowsBox(page, 'groups');
  await swipe(cdp, rb.x + 100, Math.min(rb.y + 300, 800), rb.x + 100, 150, 10);
  const scrolled = await page.evaluate(() => document.querySelector('.chat.void').scrollTop);
  st = await state(page);
  ok(scrolled > 40 && st.sel === 'false,true' && st.hash === '#/chat', `vertical scrolling still scrolls the page (${scrolled} px) and changes nothing else`);
  await page.evaluate(() => { document.querySelector('.chat.void').scrollTop = 0; });
  // the end on Agents hands over to the app's tab swipe
  await page.locator('.void-tab-agents').tap(); await page.waitForTimeout(500);
  rb = await rowsBox(page, 'agents');
  await swipe(cdp, rb.x + 60, rb.y, rb.x + rb.w - 20, rb.y);               // right on Agents: the end
  st = await state(page);
  ok(st.hash === '#/home', `a swipe right on Agents (the end) switches the app tab as before (${st.hash})`);
  await page.goto(URL + '#/chat'); await page.waitForTimeout(1800);
  // a swipe that begins on the stage keeps today's behaviour
  const free = await page.evaluate(() => { const f = document.querySelector('.void-field').getBoundingClientRect(), ms = [...document.querySelectorAll('.void-field > .agent-mark .mark-top')].map((m) => m.getBoundingClientRect());
    for (let y = f.top + 40; y < f.bottom - 20; y += 20) if (ms.every((r) => Math.abs(r.top + r.height / 2 - y) > r.height / 2 + 30)) return { y }; return { y: f.top + 40 }; });
  await page.locator('.void-tab-groups').tap(); await page.waitForTimeout(500);
  await swipe(cdp, 60, free.y, 350, free.y);
  st = await state(page);
  await page.goto(URL + '#/chat'); await page.waitForTimeout(1800);
  ok(st.hash === '#/home' && (await state(page)).sel === 'false,true', `a swipe from the stage is the app's (${st.hash}); the list was left on Groups`);
  await ctx.close();
}

// ------------------------------------------------------------------ counts, the pill, the remembered choice
{
  const { ctx, page } = await open(412, 915);
  const count = (i) => page.locator('.void-tab').nth(i).locator('.void-unread').innerText().catch(() => '');
  const rowsUnread = (sec) => page.locator(`.void-pane[data-sec="${sec}"] a.void-group.unread`).count();
  ok(await count(0) === '' && await count(1) === '2' && await rowsUnread('groups') === 1 && await page.locator('.void-pane[data-sec="groups"] .invite').count() === 1,
    'Groups carries 2: the group with news and the waiting invitation; Agents has none');
  await page.evaluate(() => { window.__mx.readTo = null; window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'ping' }); }); await bounce(page);
  ok(await count(0) === '1' && await rowsUnread('agents') === 1, 'an agent reply puts 1 on the Agents tab, seen from the Groups one too');
  // the pill filters the shown pane
  const pill = page.locator('.void-unread-toggle');
  await pill.tap(); await page.waitForTimeout(400);
  ok(await page.locator('.void-pane[data-sec="agents"] a.void-group').count() === 1 && await page.locator('.void-pane[data-sec="agents"] a.void-group.unread').count() === 1, 'Unread on: the Agents pane shows its unread chat');
  await page.locator('.void-tab-groups').tap(); await page.waitForTimeout(500);
  ok(await page.locator('.void-pane[data-sec="groups"] a.void-group').count() === await rowsUnread('groups') && await pill.getAttribute('aria-pressed') === 'true', 'and the Groups pane shows only its unread ones');
  ok(await page.locator('.void-tabline .void-unread-toggle').count() === 1 && await page.locator('.void-tabline .void-new').count() === 1, 'the pill and "+ New group" share the tab line');
  await pill.tap(); await page.waitForTimeout(400);
  // remembered
  await page.reload(); await page.waitForTimeout(2500);
  let st = await state(page);
  ok(st.sel === 'false,true', `Groups is still selected after a reload (${st.sel})`);
  ok(await page.evaluate(() => Object.keys(localStorage).some((k) => /^logos-chats-tab:@gary/.test(k))), 'the choice is kept per signed-in person');
  await page.locator('.void-tab-agents').tap(); await page.waitForTimeout(500);
  await page.reload(); await page.waitForTimeout(2500);
  st = await state(page);
  ok(st.sel === 'true,false', 'and Agents too');
  // read: the counts clear
  await page.evaluate(() => { location.hash = '#/chat/gary'; }); await page.waitForTimeout(1800);
  await page.evaluate(() => { location.hash = '#/chat'; }); await page.waitForTimeout(1800);
  ok(await count(0) === '' && await rowsUnread('agents') === 0, 'the Agents count clears once the chat is read');
  await page.locator('.void-tab-groups').tap(); await page.waitForTimeout(500);
  await page.locator('.void-pane[data-sec="groups"] .invite').getByRole('button', { name: 'Decline' }).tap(); await page.waitForTimeout(1200);
  ok(await page.evaluate(() => (window.__mx.left || []).includes('!inv:test')), 'Decline in the Groups pane answers the invitation');
  // keys
  await page.locator('.void-tab-agents').focus();
  await page.keyboard.press('ArrowRight'); await page.waitForTimeout(500);
  st = await state(page);
  ok(st.sel === 'false,true' && await page.evaluate(() => document.activeElement.classList.contains('void-tab-groups')), 'ArrowRight moves to Groups and the focus with it');
  await page.keyboard.press('ArrowRight'); await page.waitForTimeout(300);
  ok((await state(page)).sel === 'false,true', 'and stops at the end');
  await page.keyboard.press('Home'); await page.waitForTimeout(500);
  ok((await state(page)).sel === 'true,false' && await page.evaluate(() => document.activeElement.classList.contains('void-tab-agents')), 'Home goes back to Agents');
  await page.keyboard.press('ArrowLeft'); await page.waitForTimeout(300);
  ok((await state(page)).sel === 'true,false', 'ArrowLeft at the start stays');
  // motion still: no animation
  await page.evaluate(() => { document.documentElement.dataset.motion = 'still'; });
  await page.locator('.void-tab-groups').tap(); await page.waitForTimeout(60);
  const now = await page.evaluate(() => ({ x: new DOMMatrix(getComputedStyle(document.querySelector('.void-track')).transform).m41, w: document.querySelector('.void-track').offsetWidth,
    dur: getComputedStyle(document.querySelector('.void-track')).transitionDuration, fdur: getComputedStyle(document.querySelector('.void-field')).transitionDuration }));
  ok(Math.abs(now.x + now.w) < 1 && /^0s/.test(now.dur) && /^0s/.test(now.fdur), `motion Still: it switches at once, nothing animates (${now.dur}, ${now.fdur})`);
  await ctx.close();
}

// ------------------------------------------------------------------ 360 px: the line holds and the page does not scroll sideways
{
  const { ctx, page } = await open(360, 740);
  await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'ping' })); await bounce(page);
  for (const tab of ['agents', 'groups']) {
    await page.locator(`.void-tab-${tab}`).tap(); await page.waitForTimeout(500);
    const r = await page.evaluate(() => {
      const els = [...document.querySelectorAll('.void-tabline .void-tab, .void-tabline .void-unread-toggle, .void-tabline .void-new')].map((e) => e.getBoundingClientRect());
      let hit = false; for (let i = 0; i < els.length; i += 1) for (let j = i + 1; j < els.length; j += 1) if (els[i].left < els[j].right - 0.5 && els[j].left < els[i].right - 0.5) hit = true;
      return { n: els.length, hit, right: Math.max(...els.map((e) => e.right)), sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth, sx: document.querySelector('.chat.void').scrollWidth - document.querySelector('.chat.void').clientWidth };
    });
    ok(!r.hit && r.right <= 360 && r.sw <= r.cw && r.sx <= 0, `${tab}: the tabs, the pill and + New group do not collide at 360 px (${r.n} items, right edge ${Math.round(r.right)}, scroll width ${r.sw}/${r.cw})`);
  }
  await ctx.close();
}

// ------------------------------------------------------------------ an opened foldable
{
  const { ctx, page, cdp } = await open(920, 1000);
  ok(await page.locator('.void-tab').count() === 2, 'a foldable has the tabs too');
  let st = await state(page);
  ok(st.stage > 230, `the stage is taller than before (${st.stage} px, it was 230)`);
  const f = await page.evaluate(() => { const r = document.querySelector('.void-field').getBoundingClientRect(); return { bottom: r.bottom, tl: document.querySelector('.void-tabline').getBoundingClientRect().top }; });
  ok(f.tl >= f.bottom - 1, 'the tab line is under the stage');
  await page.screenshot({ path: `${outDir}/tabs-foldable-agents.png` });
  const before = st.stage;
  const lb = await rowsBox(page, 'agents');
  await swipe(cdp, lb.x + lb.w - 60, lb.y, lb.x + 60, lb.y);
  st = await state(page);
  ok(st.sel === 'false,true' && st.hash === '#/chat', 'a swipe moves the list to Groups here too');
  const c = await circles(page);
  ok(c.n === 2 && c.inside && c.apart, `after the pane changes (stage ${before} to ${st.stage} px) the circles are inside and apart`);
  await page.locator('.void-tab-agents').click(); await page.waitForTimeout(500);
  ok((await state(page)).sel === 'true,false', 'a click on the tab goes back');
  await ctx.close();
}
// circles while the stage changes height, many agents of the stage's two sizes, sampled on every frame
{
  const { ctx, page } = await open(412, 915, { init: () => { try { localStorage.setItem('fake.groups', '10'); } catch (e) { /* about:blank */ } } });
  const res = await page.evaluate(() => new Promise((res) => {
    let bad = 0, frames = 0, flips = 0; const why = [];
    const tabs = [document.querySelector('.void-tab-groups'), document.querySelector('.void-tab-agents')];
    const check = () => {   // 8 px of room: a circle squashes against a wall
      const f = document.querySelector('.void-field').getBoundingClientRect();
      const c = [...document.querySelectorAll('.void-field > .agent-mark .mark-top')].map((m) => m.getBoundingClientRect());
      for (const r of c) if (r.left < f.left - 8 || r.right > f.right + 8 || r.top < f.top - 8 || r.bottom > f.bottom + 8) { bad += 1; why.push(`out ${Math.round(r.top - f.top)} ${Math.round(f.bottom - r.bottom)}`); }
      for (let i = 0; i < c.length; i += 1) for (let j = i + 1; j < c.length; j += 1) if (Math.hypot(c[i].left + c[i].width / 2 - c[j].left - c[j].width / 2, c[i].top + c[i].height / 2 - c[j].top - c[j].height / 2) < c[i].width - 3) bad += 1;
      frames += 1;
    };
    new ResizeObserver(() => check()).observe(document.querySelector('.void-field'));     // after the page's own observer (measure()) has run
    let n = 0;
    const flip = () => { document.querySelector(`.void-tab-${n % 2 ? 'agents' : 'groups'}`).click(); n += 1; flips += 1; };
    let left = 0;
    const loop = () => { if (left > 0) { left -= 1; requestAnimationFrame(loop); } else if (flips < 6) { flip(); left = 30; requestAnimationFrame(loop); } else res({ bad, frames, why }); };
    loop();
  }));
  ok(res.bad === 0 && res.frames > 50, `six pane changes, ${res.frames} frames: a circle was outside the stage or on another ${res.bad} times (${res.why.join('; ')})`);
  await ctx.close();
}

// ------------------------------------------------------------------ at rest only the shown pane is visible (360, 412, 920 px, both tabs)
for (const [w, h, touch] of [[360, 740, true], [412, 915, true], [920, 1000, true]]) {
  const { ctx, page } = await open(w, h, { touch });
  for (const tab of ['agents', 'groups', 'agents']) {
    await page.locator(`.void-tab-${tab}`).click(); await page.waitForTimeout(600);
    const other = tab === 'agents' ? 'groups' : 'agents';
    const r = await page.evaluate((o) => {
      const reg = document.querySelector('.void-panes').getBoundingClientRect(), pane = document.querySelector(`.void-pane[data-sec="${o}"]`);
      let hit = 0; for (const x of [reg.left + 0.5, reg.left + 2, reg.right - 2, reg.right - 0.5]) for (let y = reg.top + 2; y < reg.bottom - 2; y += 6) if (document.elementsFromPoint(x, y).some((e) => pane.contains(e))) hit += 1;
      const box = reg.toJSON();
      return { vis: getComputedStyle(pane).visibility, hit, box, moving: document.querySelector('.void-panes').classList.contains('moving') };
    }, other);
    ok(r.vis === 'hidden' && r.hit === 0 && !r.moving, `${w}px, ${tab} shown: the ${other} pane is hidden at rest and nothing of it is under the edges (${r.vis}, ${r.hit} hits)`);
    // pixels: the region looks the same with the other pane taken out altogether
    const strips = [{ x: Math.max(0, r.box.x - 6), y: r.box.y, width: 12, height: Math.min(r.box.height, 200) }, { x: Math.min(w - 12, r.box.x + r.box.width - 6), y: r.box.y, width: 12, height: Math.min(r.box.height, 200) }];
    const shoot = async () => Buffer.concat([await page.screenshot({ clip: strips[0] }), await page.screenshot({ clip: strips[1] })]);
    // with the shown pane out of the picture, whatever is left in the strips could only be the other pane: it must equal the picture without the region at all
    await page.evaluate(() => { document.querySelector('.void-pane:not([inert])').style.visibility = 'hidden'; });
    const a = await shoot();
    await page.evaluate(() => { document.querySelector('.void-panes').style.visibility = 'hidden'; });
    const b = await shoot();
    await page.evaluate(() => { document.querySelector('.void-panes').style.visibility = ''; for (const p of document.querySelectorAll('.void-pane')) p.style.visibility = ''; });
    ok(a.equals(b), `${w}px, ${tab} shown: not one pixel of the ${other} pane shows at the edges`);
  }
  await ctx.close();
}

// ------------------------------------------------------------------ a foldable's stage uses the content width; circles spread, inside and apart
for (const extra of [0, 3, 6]) {
  const ctx = await browser.newContext({ viewport: { width: 920, height: 1000 }, isMobile: true, hasTouch: true });
  const page = await ctx.newPage(); page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/agents', async (r) => { const res = await r.fetch(); const d = await res.json();
    for (let i = 0; i < extra; i += 1) d.agents.push({ ...d.agents[1], name: `extra${i}`, display_name: `Extra ${i}`, matrix_id: `@extra${i}-agent:test` });
    await r.fulfill({ json: d }); });
  await page.goto(URL + '#/chat'); await page.waitForTimeout(2800);
  const g = await page.evaluate(() => {
    const f = document.querySelector('.void-field').getBoundingClientRect(), l = document.querySelector('.void-tabline').getBoundingClientRect();
    const c = [...document.querySelectorAll('.void-field > .agent-mark .mark-top')].map((m) => { const r = m.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2, r: r.width / 2 }; });
    let apart = true; for (let i = 0; i < c.length; i += 1) for (let j = i + 1; j < c.length; j += 1) if (Math.hypot(c[i].x - c[j].x, c[i].y - c[j].y) < c[i].r + c[j].r - 2) apart = false;
    return { n: c.length, fw: f.width, fl: f.left, ll: l.left, inside: c.every((m) => m.x - m.r >= f.left - 1.5 && m.x + m.r <= f.right + 1.5 && m.y - m.r >= f.top - 1.5 && m.y + m.r <= f.bottom + 1.5), apart,
      spread: Math.max(...c.map((m) => m.x)) - Math.min(...c.map((m) => m.x)), h: f.height };
  });
  ok(g.n === 2 + extra && g.fw > 700 && Math.abs(g.fl - g.ll) <= 1, `${g.n} agents at 920 px: the stage is as wide as the list (${Math.round(g.fw)} px, left edges ${Math.round(g.fl)} / ${Math.round(g.ll)})`);
  ok(g.inside && g.apart, `${g.n} agents: inside the stage and apart`);
  ok(g.spread > g.fw * (g.n === 2 ? 0.25 : 0.45), `${g.n} agents: spread across the width (${Math.round(g.spread)} of ${Math.round(g.fw)} px)`);
  if (extra === 0) {
    await page.setViewportSize({ width: 700, height: 1000 }); await page.waitForTimeout(900);
    const c2 = await circles(page), w2 = await page.evaluate(() => document.querySelector('.void-field').getBoundingClientRect().width);
    ok(c2.inside && c2.apart && w2 < 700, `narrowing the window to 700 px: measure() follows, circles inside (${Math.round(w2)} px)`);
  }
  await ctx.close();
}

// ------------------------------------------------------------------ 1440: the column and the page are as they were
{
  const { ctx, page } = await open(1440, 900, { touch: false });
  ok(await page.locator('.void-tab').count() === 0 && await page.locator('.rooms-rail .void-sec').count() === 2 && await page.locator('.rooms-rail .void-pane').count() === 0, '1440: the column has both sections and no tabs');
  await page.screenshot({ path: `${outDir}/tabs-desktop-1440.png` });
  await ctx.close();
  const h = await open(1440, 900, { touch: false, init: () => { try { localStorage.setItem('logos.rail', 'hidden'); } catch (e) { /* about:blank */ } } });
  ok(await h.page.locator('.void-tab').count() === 0 && await h.page.locator('.chat.void > .void-groups .void-sec').count() === 2 && await h.page.locator('.chat.void.tabbed').count() === 0, '1440 with the column hidden: the page\'s own list keeps both sections too');
  await h.ctx.close();
}
ok(errs.length === 0, `no page errors ${errs.join(' | ')}`);
await browser.close();
