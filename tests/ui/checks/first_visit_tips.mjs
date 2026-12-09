// F41 first-visit tips (23 Nov; sets of tips since 6 Dec, gateway/ui/tips.js): a screen's first visit shows its cards,
// "Got it" remembers them with the login, Skip turns all of them off, Settings shows them again. Since 6 Dec: a phone
// gets its own cards (remembered apart, so a screen met on a computer still teaches the phone's gestures), people who had
// seen a screen get the new or corrected cards once, Calendar / Lists / Brain / Vault / Settings / groups have cards,
// an agent's Activity and Settings no longer show the Routines cards, and one screen's timer cannot remove the next
// screen's card. Screenshots: $OUT/tip-*.png. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const OLD = ['home', 'agents', 'chat', 'notifications', 'routines'];       // what everyone had seen before 6 Dec

async function open(start, phone = true) {
  const ctx = await browser.newContext(phone ? { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 } : { viewport: { width: 1280, height: 800 } });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const st = { seen: [...start], puts: [] };
  await page.route('**/api/v2/me', async (route) => { const r = await route.fetch(); const d = await r.json(); d.prefs.setup_tour = 'later'; d.prefs.tips_seen = st.seen; await route.fulfill({ json: d }); });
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
  ok(ag.includes('Hold moves, tap talks') && !ag.includes('Your agents'), `Agents, seen before: the corrected card, not the old set (${ag.join(' · ')})`);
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
await browser.close();
