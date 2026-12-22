// The chats column on a computer (1440 wide): a group's name survives a narrow column (the people count, then the time, give way
// first, the unread count stays); the column has the menu rail's ground colour in every look and mode, a hairline between the closed rail and it and one to the
// page; rows start on the headings' left edge; "Unread" is on the Agents heading's line; an agent's picture carries its colour;
// agent rows have the group row's second line and time. Pictures: $OUT/chats-column-{narrow,default}-glass.png, chats-column-light.png,
// chats-column-chat-glass.png.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const setLook = (page, look, mode) => page.evaluate(([l, m]) => { const d = document.documentElement; d.dataset.look = l; d.dataset.mode = m; d.dataset.theme = m; }, [look, mode]);

async function open(width, hash = '#/chat') {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message)); page.errs = errs;
  await page.addInitScript((w) => { try { localStorage.setItem('fake.hhDm', '1'); if (w) localStorage.setItem('logos.col.chats', String(w)); } catch (e) { /* none */ } }, width);
  await page.goto(`${BASE}${hash}`); await page.waitForTimeout(2500);
  await setLook(page, 'glass', 'dark'); await page.mouse.move(900, 450); await sleep(300);
  return page;
}
const column = (page) => page.evaluate(() => {
  const rail = document.getElementById('rooms-rail'), rb = rail.getBoundingClientRect();
  const group = rail.querySelector('a.void-group[data-kind="group"]:not(.invite)');
  const name = group.querySelector('.void-group-name'), count = group.querySelector('.void-count'), when = group.querySelector('.when'), badge = group.querySelector('.void-unread');
  const vis = (e) => !!e && e.getBoundingClientRect().width > 1;
  const left = (e) => e.getBoundingClientRect().left;
  const agentsHead = rail.querySelector('[data-sec="agents"] .void-sec-title'), groupsHead = rail.querySelector('[data-sec="groups"] .void-sec-title');
  return { w: rb.width, nameText: name.textContent, nameCut: (() => { const r = document.createRange(); r.selectNodeContents(name); return r.getBoundingClientRect().width > name.getBoundingClientRect().width + 0.05; })(), nameW: name.getBoundingClientRect().width,
    count: vis(count), when: vis(when), countW: count ? count.getBoundingClientRect().width : 0, whenW: when ? when.getBoundingClientRect().width : 0, badge: vis(badge), badgeIn: !!badge && badge.getBoundingClientRect().right <= group.getBoundingClientRect().right + 0.5,
    picAgent: left(rail.querySelector('a.void-group[data-kind="agent"] .void-pic')), picGroup: left(group.querySelector('.void-pic')),
    headAgents: left(agentsHead), headGroups: left(groupsHead) };
});

// 1. The group's name at the narrowest column and at the standard width.
for (const [label, w] of [['narrow', 220], ['default', 0]]) {
  const page = await open(w);
  const c = await column(page);
  ok(c.nameText === 'Home' && !c.nameCut, `${label} (${c.w}px): the group's name is whole (${c.nameText}, ${c.nameW}px)`);
  ok(c.badge && c.badgeIn, `${label}: the unread count stays`);
  if (label === 'narrow') ok(c.countW <= 10 && c.whenW <= 10, `narrow: the people count and the time have given way (${c.countW}px, ${c.whenW}px: at most their leading space)`);
  else ok(c.countW > 20 && c.whenW > 20, `default: the people count and the time show`);
  ok(Math.abs(c.picAgent - c.headAgents) <= 1 && Math.abs(c.picGroup - c.headGroups) <= 1 && Math.abs(c.picAgent - c.picGroup) <= 1,
    `${label}: pictures and headings share a left edge (agent ${c.picAgent}, group ${c.picGroup}, headings ${c.headAgents} / ${c.headGroups})`);
  await page.screenshot({ path: `${OUT}/chats-column-${label}-glass.png` });
  ok(page.errs.length === 0, `${label}: no script errors (${page.errs[0] || ''})`);
  await page.context().close();
}

// 2. Everything else at the standard width.
const page = await open(0);
// The menu rail's ground, a hairline either side, every look and mode.
const LOOKS = [['glass', ['dark', 'light']], ['hud', ['dark']], ['warm', ['dark', 'light']], ['paper', ['dark', 'light']], ['pop', ['dark', 'light']],
  ['blueprint', ['dark']], ['broadsheet', ['light']], ['clay', ['dark', 'light']], ['contrast', ['dark', 'light']], ['amber', ['dark']]];
for (const [look, modes] of LOOKS) for (const mode of modes) {
  await setLook(page, look, mode); await page.mouse.move(900, 450); await sleep(250);
  const g = await page.evaluate(() => { const n = getComputedStyle(document.querySelector('nav.nav')), r = getComputedStyle(document.getElementById('rooms-rail'));
    const probe = document.createElement('i'); probe.style.color = 'var(--line)'; document.body.append(probe); const line = getComputedStyle(probe).color; probe.remove();
    return { nb: n.backgroundColor, ni: n.backgroundImage, rb: r.backgroundColor, ri: r.backgroundImage, bw: r.borderRightWidth, bs: r.borderRightStyle, bc: r.borderRightColor, line,
      navEdge: n.borderRightColor, open: document.querySelector('nav.nav').classList.contains('open') }; });
  // The closed rail is a strip of its own beside the column (rail_strip.mjs): the same ground colour, a shade deeper in the dark.
  ok(!g.open && g.nb === g.rb && (mode === 'dark' ? /rgba\(0, 0, 0, 0\.\d+\)/.test(g.ni) && g.ri !== g.ni : g.ni === g.ri), `${look} ${mode}: the column has the menu's ground colour, the rail a shade deeper in the dark (${g.rb}; ${g.ni.slice(0, 60)})`);
  ok(g.bw === '1px' && g.bs === 'solid' && g.bc === g.line, `${look} ${mode}: one 1px var(--line) hairline on the column's page side (${g.bw} ${g.bs} ${g.bc})`);
  ok(g.navEdge === g.line, `${look} ${mode}: the closed rail has a var(--line) hairline between it and the column (${g.navEdge})`);
}
await setLook(page, 'glass', 'dark'); await page.mouse.move(900, 450); await sleep(250);
// The hairline is where the page begins.
const edge = await page.evaluate(() => { const r = document.getElementById('rooms-rail').getBoundingClientRect(), v = document.querySelector('.chat.void').getBoundingClientRect(); return { right: r.right, page: v.left, full: r.height }; });
ok(Math.abs(edge.right - edge.page) <= 1 && edge.full >= 899, `the hairline is the column's right edge, full height (${edge.right} / page ${edge.page})`);

// "Unread" on the Agents heading's line; the list starts high; its behaviour and name stay.
const top = await page.evaluate(() => {
  const rail = document.getElementById('rooms-rail'), t = rail.querySelector('.void-unread-toggle'), h = rail.querySelector('[data-sec="agents"] .void-sec-title');
  const tb = t.getBoundingClientRect(), hb = h.getBoundingClientRect(), rb = rail.getBoundingClientRect();
  return { sameLine: Math.abs((tb.top + tb.height / 2) - (hb.top + hb.height / 2)) <= 2, right: tb.left > hb.right, inHead: !!t.closest('.void-sec-head'), band: !!rail.querySelector('.void-tools'),
    headTop: hb.top - rb.top, name: t.textContent.replace(/\s+/g, ' ').trim(), pressed: t.getAttribute('aria-pressed'), target: tb.height,
    hit: (() => { const cx = tb.left + tb.width / 2, cy = tb.bottom + 5; return document.elementFromPoint(cx, cy) === t; })() };
});
ok(top.sameLine && top.right && top.inHead, `Unread is on the Agents heading's line, to its right`);
ok(!top.band && top.headTop <= 24, `no band above the list: the first heading is ${top.headTop}px from the top`);
ok(/^Unread ?\d+$/.test(top.name) && top.pressed === 'false', `Unread keeps its name (${top.name}) and state`);
ok(top.hit, `Unread keeps a 44 px target (its pill is ${top.target}px)`);
await page.locator('#rooms-rail .void-unread-toggle').click(); await sleep(400);
const only = await page.evaluate(() => ({ pressed: document.querySelector('#rooms-rail .void-unread-toggle')?.getAttribute('aria-pressed'),
  rows: [...document.querySelectorAll('#rooms-rail a.void-group:not(.invite)')].map((a) => a.classList.contains('unread')) }));
ok(only.pressed === 'true' && only.rows.length > 0 && only.rows.every(Boolean), `Unread filters to the unread chats (${only.rows.length})`);
await page.locator('#rooms-rail .void-unread-toggle').click(); await sleep(400);

// An agent's picture carries its colour (fake: gary #6d74ff, household #5fd49a); a different one for each.
const pics = await page.evaluate(() => [...document.querySelectorAll('#rooms-rail a.void-group[data-kind="agent"]')].map((a) => {
  const pic = a.querySelector('.void-pic'), g = a.querySelector('.mark-glyph');
  return { agent: a.dataset.agent, tinted: pic.classList.contains('tinted'), disc: getComputedStyle(pic, '::before').backgroundColor, glyph: getComputedStyle(g).backgroundColor };
}));
const want = { gary: 'rgb(109, 116, 255)', household: 'rgb(95, 212, 154)' };
ok(pics.length >= 2 && pics.every((p) => p.tinted && p.glyph === want[p.agent] && !/rgba\(0, 0, 0, 0\)/.test(p.disc) && p.disc !== 'transparent'), `each agent's picture is in its own colour (${pics.map((p) => `${p.agent} ${p.glyph}`).join(', ')})`);
ok(new Set(pics.map((p) => p.glyph)).size === pics.length, 'the agents differ');
// Agent rows: the group row's second line and a time.
const rows = await page.evaluate(() => [...document.querySelectorAll('#rooms-rail a.void-group[data-kind="agent"]')].map((a) => ({ agent: a.dataset.agent,
  last: a.querySelector('.void-group-last')?.textContent || '', when: a.querySelector('.when')?.textContent || '', cut: (() => { const l = a.querySelector('.void-group-last'); return getComputedStyle(l).textOverflow === 'ellipsis'; })() })));
const gary = rows.find((r) => r.agent === 'gary');
ok(gary && /dentist/.test(gary.last) && gary.when !== '' && gary.cut && rows.every((r) => r.last), `agent rows have a last-message line (cut with …) and a time (${gary?.last.slice(0, 30)} / ${gary?.when})`);
ok(await page.locator('#rooms-rail .void-sec[data-sec="agents"] .void-group-last').count() === rows.length, 'one second line per agent row');
await page.context().close();

// 3. Pictures: a light look, and the column on a chat page.
{
  const p = await open(0);
  await setLook(p, 'warm', 'light'); await p.mouse.move(900, 450); await sleep(300);
  await p.screenshot({ path: `${OUT}/chats-column-light.png` });
  await p.goto(`${BASE}#/chat/gary`); await p.waitForTimeout(2500);
  await setLook(p, 'glass', 'dark'); await p.mouse.move(900, 450); await sleep(300);
  ok(await p.locator('#rooms-rail a.void-group[aria-current="page"]').count() === 1, 'the chat page: the open chat is lit in the same column');
  const same = await p.evaluate(() => { const n = getComputedStyle(document.querySelector('nav.nav')), r = getComputedStyle(document.getElementById('rooms-rail')); return n.backgroundColor === r.backgroundColor; });
  ok(same, 'the chat page: the column is the menu\'s ground too');
  await p.screenshot({ path: `${OUT}/chats-column-chat-glass.png` });
  // The opening menu pushes the column along (it is not covered), and the column comes back with it.
  const x0 = await p.evaluate(() => document.getElementById('rooms-rail').getBoundingClientRect().left);
  await p.mouse.move(30, 300); await sleep(700);
  const o = await p.evaluate(() => ({ nav: document.querySelector('nav.nav').getBoundingClientRect().right, col: document.getElementById('rooms-rail').getBoundingClientRect().left, open: document.querySelector('nav.nav').classList.contains('open') }));
  ok(o.open && Math.abs(o.col - o.nav) <= 1 && o.col > x0 + 100, `the menu opened: the column sits beside it, not under it (menu ends ${Math.round(o.nav)}, column starts ${Math.round(o.col)})`);
  await p.screenshot({ path: `${OUT}/chats-column-menu-open-glass.png` });
  await p.mouse.move(900, 450); await sleep(700);
  ok(Math.abs(await p.evaluate(() => document.getElementById('rooms-rail').getBoundingClientRect().left) - x0) <= 1, 'the menu closed: the column is back in its place');
  await p.context().close();
}
// 4. The list under an open agent (19 Dec review): times end on the row's own right edge, not the column's; no rule between
// the rows; Main conversation has its time; the open conversation has the bar and its agent's row none; a row with an
// unread count has no dot on its picture as well.
{
  const p = await open(0, '#/chat/gary');
  const id = await p.evaluate(() => { window.__mx.addThread('!dm:test', 'Email', 'Parcel on Thursday.'); return window.__mx.addThread('!dm:test', 'Plans', 'Got it'); });
  await sleep(800); await p.goto(`${BASE}#/chat/gary/thread/${encodeURIComponent(id)}`); await sleep(1500);
  const n = await p.evaluate(() => {
    const rail = document.getElementById('rooms-rail'), nest = rail.querySelector('.rail-nest'), links = [...nest.querySelectorAll(':scope > * .conv-link, :scope > .conv-link')].filter((a) => a.getBoundingClientRect().height > 0);
    const agent = nest.previousElementSibling.querySelector('a.void-group'), cur = links.find((a) => a.getAttribute('aria-current') === 'true');
    const counted = [...rail.querySelectorAll('a.void-group')].filter((a) => a.querySelector('.void-unread') && a.querySelector('.void-dot'));
    return { n: links.length, gap: Math.min(...links.map((a) => a.getBoundingClientRect().right - a.querySelector('.when, .conv-new').getBoundingClientRect().right)),
      rules: links.filter((a) => parseFloat(getComputedStyle(a).borderBottomWidth) > 0).length, mainWhen: links[0].querySelector('.when').textContent,
      whens: links.map((a) => a.querySelector('.when')?.textContent ?? ''), curBar: cur ? getComputedStyle(cur).boxShadow : '', cur: cur ? cur.querySelector('.conv-title').textContent : '',
      agentBar: getComputedStyle(agent, '::before').display, agentLit: agent.getAttribute('aria-current'),
      dots: counted.map((a) => getComputedStyle(a.querySelector('.void-dot')).display), counted: counted.length };
  });
  ok(n.n >= 3 && n.gap >= 5.5, `the conversations' times stop short of the row's edge (${n.gap}px, ${n.n} rows)`);
  ok(n.rules === 0, `no rule between the conversations (${n.rules})`);
  ok(/\d/.test(n.mainWhen) && n.whens.every((w) => !/yesterday/i.test(w)), `Main conversation has its time, and every time is a list's (${n.whens.join(' | ')})`);
  ok(n.cur === 'Plans' && n.curBar !== 'none' && n.agentLit === 'page' && n.agentBar === 'none', `the open conversation has the bar, its agent's lit row none (${n.cur}, ${n.agentBar})`);
  ok(n.counted > 0 && n.dots.every((d) => d === 'none'), `a row with an unread count has no dot on its picture as well (${n.counted} rows)`);
  await p.screenshot({ path: `${OUT}/chats-column-nest-glass.png` });
  ok(p.errs.length === 0, `nest: no script errors (${p.errs[0] || ''})`);
  await p.context().close();
}
await browser.close();
