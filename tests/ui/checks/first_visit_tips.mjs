// F41 first-visit tips (23 Nov; sets of tips since 6 Dec, gateway/ui/tips.js): a screen's first visit shows its cards,
// "Got it" remembers them with the login, Skip turns all of them off, Settings shows them again. Since 6 Dec: a phone
// gets its own cards (remembered apart, so a screen met on a computer still teaches the phone's gestures), people who had
// seen a screen get the new or corrected cards once, Calendar / Lists / Brain / Vault / Settings / groups have cards,
// an agent's Activity and Settings no longer show the Routines cards, and one screen's timer cannot remove the next
// screen's card. Screenshots: $OUT/tip-*.png. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const OLD = ['home', 'agents', 'chat', 'notifications', 'routines'];       // what everyone had seen before 6 Dec

async function open(start, phone = true) {
  const ctx = await browser.newContext(phone ? { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 } : { viewport: { width: 1280, height: 800 } });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const st = { seen: [...start], puts: [] };
  await page.route('**/api/v2/me', async (route) => { const r = await route.fetch(); const d = await r.json(); d.prefs.tips_seen = st.seen; await route.fulfill({ json: d }); });
  await page.route('**/api/v2/me/prefs', async (route) => { const b = JSON.parse(route.request().postData()); st.puts.push(b); if (b.tips_seen) st.seen = b.tips_seen; await route.fulfill({ json: { ok: true } }); });
  const card = page.locator('.tip-card');
  const go = async (hash, wait = 1700) => { await page.evaluate((h) => { location.hash = h; }, hash); await page.waitForTimeout(wait); };
  const tap = (name) => (phone ? card.getByRole('button', { name }).tap() : card.getByRole('button', { name }).click());
  // Every card to the last: their titles; "Got it" is left to the caller.
  const titles = async () => { const out = []; for (let n = 0; n < 8; n += 1) { out.push(await card.locator('.tip-title').innerText()); if (await card.getByRole('button', { name: 'Got it' }).count()) break; await tap('Next'); await page.waitForTimeout(350); } return out; };
  return { ctx, page, errs, st, card, go, tap, titles };
}

// 1. A new person on a phone
{
  const { ctx, page, errs, st, card, go, tap, titles } = await open([]);
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(2500);
  ok(await card.count() === 1 && (await card.innerText()).includes('Your day at a glance'), 'first visit to Home shows its tips');
  await page.screenshot({ path: `${OUT}/tip-home1.png` });
  await tap('Next'); await page.waitForTimeout(500);
  ok(await page.locator('.home-edit-foot.tip-target').count() === 1, 'step 2 outlines Edit Home (at the foot of Home on a phone)');
  { const r = await page.locator('.home-edit-foot').boundingBox(), c = await card.boundingBox(); ok(r.y + r.height < c.y || r.y > c.y + c.height, 'and Edit Home is not under the card'); }
  await page.screenshot({ path: `${OUT}/tip-home2.png` });
  const rest = await titles();
  ok(rest.length <= 3 && !rest.includes('Pull down to refresh'), `at most four cards in one go; the phone's own wait for the next visit (${rest.join(' · ')})`);
  await tap('Got it'); await page.waitForTimeout(300);
  ok(await card.count() === 0 && await page.locator('.tip-target').count() === 0, 'Got it closes it');
  ok(JSON.stringify(st.puts.at(-1)) === '{"tips_seen":["home","home.2"]}', `remembered with the login, with the news a new person does not need (${JSON.stringify(st.puts.at(-1))})`);
  await go('#/noticeboard');
  ok((await card.innerText()).includes('What happened'), 'Notifications has its own tips');
  const before = st.puts.length;
  await go('#/home');
  ok(await card.count() === 1 && (await card.innerText()).includes('Pull down to refresh'), 'Home again: its own cards do not return, the phone’s cards come now');
  ok(st.puts.length === before, 'leaving Notifications on its first card remembered nothing');
  await tap('Next'); await page.waitForTimeout(300);
  await go('#/chat');
  ok(st.seen.includes('home.phone'), 'leaving on the last card counts as read');
  ok((await card.innerText()).includes('Your agents'), 'Agents has its tips');
  await page.screenshot({ path: `${OUT}/tip-agents.png` });
  await tap('Skip tips'); await page.waitForTimeout(300);
  ok(st.puts.at(-1).tips_seen.length >= 20 && ['calendar', 'calendar.phone', 'settings.desktop', 'chat.2'].every((k) => st.puts.at(-1).tips_seen.includes(k)), `Skip tips turns every set off (${st.puts.at(-1).tips_seen.length})`);
  await page.reload(); await page.waitForTimeout(2000);
  for (const hash of ['#/noticeboard', '#/calendar', '#/lists', '#/settings']) { await go(hash, 1500); ok(await card.count() === 0, `after Skip, no tips on ${hash}`); }
  await go('#/settings/tips', 1500);
  await page.getByRole('button', { name: 'Show the tips again' }).tap(); await page.waitForTimeout(300);
  ok(JSON.stringify(st.puts.at(-1)) === '{"tips_seen":[]}', 'Settings › Show the tips again');
  await go('#/home', 1500);
  ok(await card.count() === 1, 'and Home shows them again');
  // one screen's timer does not remove the next screen's card
  await page.evaluate(() => { location.hash = '#/lists'; }); await page.waitForTimeout(250);
  await page.evaluate(() => { location.hash = '#/calendar'; }); await page.waitForTimeout(2200);
  ok(await card.count() === 1 && (await card.innerText()).includes('Tap a day'), 'two screens opened quickly: the second still shows its card');
  ok(errs.length === 0, `no page errors ${errs.join('|')}`);
  await ctx.close();
}

// 2. Someone who had seen the five old screens, on a phone: the new screens, the phone's own, and the news
{
  const { ctx, page, errs, st, card, go, tap, titles } = await open(OLD);
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(2500);
  const cal = await titles();
  ok(JSON.stringify(cal) === JSON.stringify(['Tap a day', 'Show, hide, colour', 'Change month', 'Move the + button']), `Calendar: its cards, then the phone's (${cal.join(' · ')})`);
  ok(await page.locator('.cal-add.tip-target.tip-round').count() === 1, 'the last card points at the round Add, which stays round');
  { const r = await page.locator('.cal-add').boundingBox(), c = await card.boundingBox(); ok(r.y + r.height < c.y || r.y > c.y + c.height, 'and the card is not over the button'); }
  await page.screenshot({ path: `${OUT}/tip-calendar-add.png` });
  await tap('Got it'); await page.waitForTimeout(300);
  ok(['calendar', 'calendar.phone'].every((k) => st.seen.includes(k)) && !st.seen.includes('calendar.desktop'), `remembered: Calendar and its phone cards, not the computer's (${st.seen.slice(5).join(', ')})`);
  await go('#/home');
  const home = await titles();
  ok(home[0] === 'Pull down to refresh' && !home.includes('Your day at a glance'), `Home, seen before: only what is new for a phone (${home.join(' · ')})`);
  await tap('Got it'); await page.waitForTimeout(300);
  await go('#/chat');
  const ag = await titles();
  ok(ag.includes('Tap to talk') && !ag.includes('Your agents'), `Agents, seen before: the corrected card, not the old set (${ag.join(' · ')})`);
  ok(ag.includes('Straight to its chat'), `and the card for two quick taps (${ag.join(' · ')})`);
  await tap('Got it'); await page.waitForTimeout(300);
  await go('#/lists');
  ok(JSON.stringify(await titles()) === JSON.stringify(['Open and fold', 'Put them in order', 'Pin to Home']), 'Lists has its cards');
  await page.screenshot({ path: `${OUT}/tip-lists.png` });
  await tap('Got it'); await page.waitForTimeout(300);
  await go('#/settings');
  const set = await titles();
  ok(set[0] === 'Search settings' && set.includes('Choose your bottom bar') && !set.includes('From anywhere'), `Settings: its cards and the phone's (${set.join(' · ')})`);
  await tap('Got it'); await page.waitForTimeout(300);
  await go('#/brain');
  ok(await card.count() === 1 && /Step in or peek|Find a page/.test(await card.innerText()), 'Brain has its cards');
  await tap('Skip tips'); await page.waitForTimeout(300);
  ok(errs.length === 0, `no page errors ${errs.join('|')}`);
  await ctx.close();
}

// 3. An agent's own pages: Routines keeps its cards, Vault has one of its own, Activity and Settings have none
{
  const { ctx, page, errs, st, card, go, tap } = await open(OLD.filter((k) => k !== 'routines'));
  await page.goto(`${BASE}/#/agents/gary/activity`); await page.waitForTimeout(2500);
  ok(await card.count() === 0, 'an agent’s Activity shows no Routines cards');
  await go('#/agents/gary/settings');
  ok(await card.count() === 0 && !st.seen.includes('routines'), 'nor do its Settings');
  await go('#/agents/gary/vault');
  ok(await card.count() === 1 && (await card.innerText()).includes('Pin to keep'), 'its Vault has a card of its own');
  await tap('Got it'); await page.waitForTimeout(300);
  await go('#/agents/gary/routines/new');
  ok(await card.count() === 0, 'nor does a routine’s builder');
  await go('#/agents');
  ok(await card.count() === 1 && (await card.innerText()).includes('Routines'), 'and Routines still shows its cards on its own page');
  ok(errs.length === 0, `no page errors ${errs.join('|')}`);
  await ctx.close();
}

// 4. A computer: no phone cards, its own instead
{
  const { ctx, page, errs, st, tap, titles } = await open(OLD, false);
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(2500);
  const cal = await titles();
  ok(cal.length === 3 && cal[2] === 'Change month' && !cal.includes('Move the + button'), `a computer's Calendar: no phone cards (${cal.join(' · ')})`);
  await tap('Got it'); await page.waitForTimeout(300);
  ok(st.seen.includes('calendar.desktop') && !st.seen.includes('calendar.phone'), 'so a phone still shows its own the first time there');
  ok(errs.length === 0, `no page errors ${errs.join('|')}`);
  await ctx.close();
}
// 5. Tips wait: for the set-up, for an agent, and (the chat's own) for this device's chat. Waiting marks nothing as seen.
async function waiting({ prefs = {}, mxNew = false, agents = null } = {}) {
  const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  if (mxNew) await ctx.addInitScript(() => { try { localStorage.setItem('fake.mxNew', '1'); } catch (e) { /* about:blank */ } });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const st = { seen: [], puts: [], prefs: { ...prefs }, agents };
  await page.route('**/api/v2/me', async (route) => { const r = await route.fetch(); const d = await r.json(); d.prefs = { ...d.prefs, tips_seen: st.seen, ...st.prefs }; await route.fulfill({ json: d }); });
  await page.route('**/api/v2/me/prefs', async (route) => { const b = JSON.parse(route.request().postData()); st.puts.push(b); if (b.tips_seen) st.seen = b.tips_seen; await route.fulfill({ json: { ok: true } }); });
  await page.route('**/api/v2/agents', async (route) => { if (st.agents) await route.fulfill({ json: st.agents }); else await route.fallback(); });
  await page.route('**/api/v2/agents/gary/conversations', (r) => r.fulfill({ json: { conversations: [] } }));
  const card = page.locator('.tip-card');
  const go = async (hash, wait = 1700) => { await page.evaluate((h) => { location.hash = h; }, hash); await page.waitForTimeout(wait); };
  return { ctx, page, errs, st, card, go };
}
// 5a. The set-up is not finished: no tips, even after the bar is put away; they show once it is
{
  const { ctx, page, errs, st, card, go } = await waiting({ prefs: { onboarded: 'todo' } });
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(2500);
  await page.locator('.tour-later').click(); await page.waitForTimeout(300);
  await go('#/lists', 2000);
  ok(await card.count() === 0, 'set-up unfinished: no tip, though the bar is put away');
  ok(st.puts.length === 0 && st.seen.length === 0, 'and nothing is marked seen');
  st.prefs = { onboarded: 'done' };
  await page.goto(`${BASE}/#/lists`); await page.reload(); await page.waitForTimeout(2500);
  ok(await card.count() === 1 && (await card.innerText()).includes('Open and fold'), 'set-up finished: the first visit after shows the tip');
  ok(errs.length === 0, `no page errors ${errs.join('|')}`);
  await ctx.close();
}
// 5b. No agent to talk to: no tips; once there is one, the next visit shows them
{
  const none = { agents: [], others: [] };
  const { ctx, page, errs, st, card, go } = await waiting({ agents: none });
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(2500);
  ok(await card.count() === 0 && st.puts.length === 0, 'no agent: no tip, nothing marked seen');
  st.agents = null;
  await go('#/lists', 2000);
  ok(await card.count() === 1 && (await card.innerText()).includes('Open and fold'), 'an agent exists: the next visit shows the tip');
  ok(errs.length === 0, `no page errors ${errs.join('|')}`);
  await ctx.close();
}
// 5c. Only the household's agent: it counts as an agent
{
  const only = { agents: [{ name: 'household', display_name: 'Household agent', matrix_id: '@household-agent:test', household: true, shared: true }], others: [] };
  const { ctx, page, card } = await waiting({ agents: only });
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(2500);
  ok(await card.count() === 1, 'only the household agent: tips show');
  await ctx.close();
}
// 5d. This device's chat is not connected: the chat's tips wait, the others do not; connected, they show
{
  const { ctx, page, errs, st, card, go } = await waiting({ mxNew: true });
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(2500);
  ok(await card.count() === 1 && (await card.innerText()).includes('Tap a day'), 'not connected: Calendar still has its tips');
  await go('#/home', 2200);
  ok(await card.count() === 0, 'not connected: Home, with its ask box, holds its set');
  await go('#/chat', 2200);
  ok(await page.locator('.connect-card').count() === 1 && await card.count() === 0, 'not connected: the Agents list holds its tips');
  await go('#/chat/gary', 2200);
  ok(await card.count() === 0, 'not connected: an agent\'s chat holds its tips');
  ok(!st.seen.some((k) => /^(home|agents|chat|group)/.test(k)), `none of them marked seen (${st.seen.join(',')})`);
  // The way to connect is the set-up's own step, which returns here
  await go('#/chat', 800);
  const link = page.locator('.connect-card a.connect-setup');
  ok(await link.count() === 1 && (await link.getAttribute('href')).startsWith('#/setup/chats?back='), 'the connect state links to the set-up\'s chats step');
  await link.click();
  ok(await until(() => page.locator('.setup[data-step="chats"] #mx-pass').count()), 'it opens "Chats on this device"');
  ok(await page.locator('.setup-count, .setup-progress').count() === 0, 'a lone step: no step count');
  await page.locator('#mx-pass').fill('a chat password');
  await page.locator('.setup-chats button[type="submit"]').click();
  await page.locator('#mx-key').waitFor({ timeout: 8000 });
  await page.locator('#mx-key').fill('EsTc 7Q2b Wd9P');
  await page.locator('.setup-chats button[type="submit"]').click();
  ok(await until(() => /#\/chat$/.test(page.url())), `connected: back where they were (${page.url()})`);
  await page.waitForTimeout(2500);
  ok(await card.count() === 1 && (await card.innerText()).includes('Your agents'), 'and the Agents tips show now');
  // The same link opened on a device that is connected already: straight back, never a run from Welcome
  await go('#/setup/chats?back=%23%2Fcalendar', 800);
  ok(await until(() => /#\/calendar/.test(page.url())) && await page.locator('.setup').count() === 0, `already connected: back at once (${page.url()})`);
  ok(errs.length === 0, `no page errors ${errs.join('|')}`);
  await ctx.close();
}
// 5e. Later on that step goes back too, and writes nothing
{
  const { ctx, page, st, go } = await waiting({ mxNew: true });
  await page.goto(`${BASE}/#/setup/chats?back=${encodeURIComponent('#/chat')}`); await page.waitForTimeout(1500);
  ok(await until(() => page.locator('.setup-next').count()) && /^Later$/.test(await page.locator('.setup-next').innerText()), 'the lone step offers Later');
  await page.locator('.setup-next').click(); await page.waitForTimeout(500);
  ok(/#\/chat$/.test(page.url()) && st.puts.length === 0, 'Later returns, and nothing is saved');
  await go('#/setup/chats?back=' + encodeURIComponent('#/setup/welcome'), 1200);
  ok(await page.locator('.setup-count').count() === 1, 'a return into the set-up itself is ignored: the whole walk');
  await ctx.close();
}
await browser.close();
