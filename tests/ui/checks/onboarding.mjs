// The set-up (9-10 Dec; gateway/ui/onboarding.js and setup-tour.js, docs/onboarding.md): a new person (prefs onboarded
// "todo") lands on it instead of Home. First its own pages, the whole screen: Welcome (their name, their agent's name
// and colour; while the agent is still being made the Logos tree fills in and the rows come when it is there), then
// connecting this device to the chats. Then "Make it yours", a short list of Settings pages to look at or leave (each
// opens the real page, with a bar that brings them back; the house speaker's row opens its guide), then Done. Skip for
// now, leaving midway (it resumes at the step, on another tab too) and "Set-up is not finished · Continue" work; someone
// who already uses Logos never gets it; Settings › Tips › Set up again runs it for anyone and, going through with Next
// alone, sends nothing to the server at all: it cannot wipe, remake or reset an agent or a person.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const PHONE = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 };
const DESK = { viewport: { width: 1280, height: 800 } };
// The model PC as the fake server starts it, linked and answering, so a first run has no AI computer step (that step:
// checks/setup_model.mjs). A check run before this one on the same server can leave it unlinked (models_one_slot, CI).
await fetch(`${BASE}/__model_pc`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reset: true }) });

// A context as this person: `prefs` are all they have saved (null: the stand-in's own, someone who uses Logos already).
// mxNew: this device is not connected to the chats yet. noAgent: their agent does not exist until arrive() is called.
async function open(size, prefs, { mxNew = false, noAgent = false, noChat = false, canImport = false, ...more } = {}) {
  const ctx = await browser.newContext({ ...size, ...more });
  if (mxNew) await ctx.addInitScript(() => { try { localStorage.setItem('fake.mxNew', '1'); } catch (e) { /* about:blank */ } });
  const errs = [], sent = [], wrote = [];
  const put = prefs ? { ...prefs } : null;
  let asked = 0, there = !noAgent;
  const keep = (name) => (r) => { sent.push({ to: name, method: r.request().method(), body: r.request().postDataJSON() }); return r.fulfill({ json: { ok: true } }); };
  await ctx.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json(); if (put) me.prefs = { ...put }; if (noChat) me.matrix_id = null; await r.fulfill({ json: me }); });
  await ctx.route('**/api/v2/me/prefs', (r) => { if (r.request().method() !== 'PUT') return r.continue(); const b = r.request().postDataJSON(); sent.push({ to: 'prefs', body: b }); if (put) Object.assign(put, b); return r.fulfill({ json: put || b }); });
  // Bringing an agent in is off on a Logos unless switched on (docs/agent-export.md): off here unless asked for.
  if (!canImport) await ctx.route('**/api/v2/people/*/imports', (r) => r.fulfill({ status: 503, json: { error: 'unavailable' } }));
  await ctx.route('**/users/me', keep('account'));
  await ctx.route('**/api/v2/agents/gary/colour', keep('colour'));
  await ctx.route('**/api/v2/agents/gary/settings', async (r) => {
    if (r.request().method() !== 'PUT') return r.continue();
    const b = r.request().postDataJSON(); sent.push({ to: 'agent', body: b });
    return r.fulfill({ json: { display_name: b.display_name, chat: { display_name: { value: b.display_name, default: 'Gary', locked: '' } } } });
  });
  if (noAgent) await ctx.route('**/api/v2/agents', async (r) => {
    const res = await r.fetch(); const d = await res.json(); asked += 1;
    if (!there) d.agents = d.agents.filter((a) => a.name !== 'gary');
    return r.fulfill({ json: d });
  });
  const page = await ctx.newPage();
  const watch = (p) => { p.on('pageerror', (e) => errs.push(e.message)); p.on('request', (q) => { if (q.method() !== 'GET' && !/\/_matrix\//.test(q.url())) wrote.push(`${q.method()} ${new URL(q.url()).pathname}`); }); };
  watch(page);
  const prefsSent = () => Object.assign({}, ...sent.filter((s) => s.to === 'prefs').map((s) => s.body));
  return { page, errs, put, sent, wrote, ctx, prefsSent, watch, asked: () => asked, arrive: () => { there = true; } };
}
const step = (page) => page.locator('.setup').getAttribute('data-step');
const at = (page, id) => until(async () => (await step(page)) === id);
const onStop = (page, id) => until(async () => new RegExp(`#/settings/${id}$`).test(page.url()) && await page.locator('.tour-bar .tour-count').count() === 1);
const fits = (page) => page.evaluate(() => {
  const w = document.documentElement.clientWidth;
  const wide = [...document.querySelectorAll('.setup *, .tour-bar, .tour-bar *')].filter((e) => e.getBoundingClientRect().width > 0 && (e.getBoundingClientRect().right > w + 1 || e.getBoundingClientRect().left < -1));
  return { ok: document.documentElement.scrollWidth <= w + 1 && !wide.length, what: wide.slice(0, 3).map((e) => `${e.tagName}.${e.className}`).join(', ') };
});
const next = (page) => page.locator('.setup-next').click();
const barNext = (page) => page.locator('.tour-bar .tour-next').click();
const count = async (page) => Number(((await page.locator('.setup-count, .tour-bar .tour-count').first().textContent()).match(/of (\d+)/) || [])[1]);

// 1. A new person, all the way through, on a phone and a computer.
for (const [kind, size] of [['phone', PHONE], ['desktop', DESK]]) {
  const { page, errs, put, sent, ctx, watch } = await open(size, { onboarded: 'todo' }, { mxNew: true });
  const shot = async (name, p = page) => { await p.waitForTimeout(350); await p.screenshot({ path: `${OUT}/onboarding-${kind}-${name}.png` }); };
  await page.goto(`${BASE}/`);
  ok(await at(page, 'welcome') && /#\/setup\/welcome$/.test(page.url()), `${kind}: a new person lands on the set-up, not Home`);
  ok(await page.evaluate(() => ['.topbar', '.nav', '.tabbar'].every((s) => { const e = document.querySelector(s); return !e || getComputedStyle(e).display === 'none'; })) && await page.locator('.tour-bar').count() === 0, `${kind}: its own pages are the whole screen: no top bar, menu, tab bar or walk bar`);
  const n = await count(page);
  ok(n >= 4 && n <= 5 && await page.locator('.setup-progress span').count() === n && await page.locator('.setup-progress').getAttribute('aria-valuenow') === '1', `${kind}: a few steps, not one for each Settings page: step 1 of ${n}`);
  ok(/Welcome, Gary/.test(await page.locator('.setup-title').textContent()) && await page.evaluate(() => document.activeElement === document.querySelector('.setup-title')), `${kind}: Welcome names them, and the heading has the focus`);
  ok(await page.locator('.setup-back').count() === 0 && /Skip for now/.test(await page.locator('.setup-skip').textContent()), `${kind}: the first step has no Back; Skip for now is there`);
  ok(await page.locator('.setup-hero .agent-mark[data-agent="gary"]').count() === 1 && await page.locator('.setup-tree').count() === 0, `${kind}: their agent's mark`);
  await shot('1-welcome');
  ok((await fits(page)).ok, `${kind}: welcome fits the screen ${(await fits(page)).what}`);
  await page.locator('.acc-name-pick').click();
  await page.locator('#acc-name').fill('Sam');
  await page.locator('.acc-name-sheet button', { hasText: 'Save' }).click();
  ok(await until(() => sent.some((s) => s.to === 'account' && s.body.display_name === 'Sam')) && await until(async () => /Welcome, Sam/.test(await page.locator('.setup-title').textContent())), `${kind}: their name is saved as Settings › Your account does, and the heading follows`);
  await page.locator('.chat-name-open').click();
  await page.locator('#chat-name').fill('Juno');
  await page.locator('.chat-name-sheet button', { hasText: 'Save' }).click();
  ok(await until(() => sent.some((s) => s.to === 'agent' && s.body.display_name === 'Juno')) && await until(async () => /Juno/.test(await page.locator('.setup-hero .mark-label').textContent())), `${kind}: the agent's name is saved to its settings, and its mark follows`);
  await page.locator('.setup-welcome .st-colour-pick').click();
  await page.locator('.swatch-btn').nth(2).click();
  ok(await until(() => sent.some((s) => s.to === 'colour' && /^#[0-9a-f]{6}$/.test(s.body.colour))), `${kind}: the agent's colour is saved`);
  await page.waitForTimeout(300);

  await page.locator('.setup #set-thinking').click({ force: true });
  ok(await until(() => sent.some((x) => x.to === 'prefs' && x.body.thinking === true)), `${kind}: Show thinking is offered with the agent, and saved when switched`);
  // Chats on this device: the form of Settings › Chats & devices; once connected and unlocked it goes on by itself.
  await next(page);
  ok(await at(page, 'chats') && put.onboard_step === 'chats' && await until(() => page.locator('#mx-pass').count()), `${kind}: next, connecting this device to the chats, with the Settings form; the step is remembered`);
  ok(/^Later$/.test(await page.locator('.setup-next').textContent()) && await page.locator('.setup-back').count() === 1, `${kind}: it can wait: Later, and Back`);
  await shot('2-chats');
  ok((await fits(page)).ok, `${kind}: chats fits the screen ${(await fits(page)).what}`);
  await page.locator('#mx-pass').fill('a chat password');
  await page.locator('.setup-chats button[type="submit"]').click();
  ok(await until(() => page.locator('#mx-key').count()), `${kind}: the chat password, then the recovery key`);
  await page.locator('#mx-key').fill('EsTc 7Q2b Wd9P');
  await page.locator('.setup-chats button[type="submit"]').click();
  ok(await at(page, 'yours') && /Step 3 of/.test(await page.locator('.setup-count').textContent()), `${kind}: connected, it goes on by itself to "Make it yours" (step 3)`);
  ok(await page.locator('.setup-yours .appearance-looks input[name="look"]').count() >= 3 && await until(() => page.locator('.setup-yours .notify-phone').count()), `${kind}: two choices in place: the look, and this phone's notifications`);
  ok(await page.locator('.setup-yours .notify-this-phone .st-list > *').evaluateAll((els) => els.filter((e) => getComputedStyle(e).display !== 'none').length) === 1, `${kind}: of the notifications, only the switch`);
  ok(/out loud/.test(await page.locator('.setup-speaker-card').innerText()) && await page.locator('.setup-speaker-card').getAttribute('href') === '#/settings/speaker/guide', `${kind}: the house speaker as a card, to its guide`);
  ok(await page.locator('.setup-more').count() === 1 && !(await page.locator('.setup-choice').first().isVisible()), `${kind}: the other Settings pages are folded behind "More to set up"`);
  await page.locator('.setup-yours .look-option.look-paper, .setup-yours .look-option').last().click();
  ok(await until(() => put.look !== undefined || sent.some((x) => /appearance|prefs/.test(x.to))), `${kind}: a look picked here is saved at once`);
  await page.locator('.setup-more > summary').click();
  const names = await page.locator('.setup-choice .st-title').allTextContents();
  ok(names.length >= 4 && names.length <= 7 && names[0] === 'Appearance' && !names.includes('House speaker') && !names.includes('Your voice'), `${kind}: opened, a short list (${names.join(', ')})`);
  ok(await page.locator('.tip-card').count() === 0, `${kind}: no first-visit tip over the set-up`);
  await shot('3-yours');
  ok((await fits(page)).ok, `${kind}: the list fits the screen ${(await fits(page)).what}`);
  await page.locator('.setup-back').click();
  ok(await at(page, 'chats') && await page.locator('.setup-chats-on').count() === 1 && /^Next$/.test(await page.locator('.setup-next').textContent()), `${kind}: Back from the list is the chats step, now saying Connected`);
  await next(page);
  ok(await at(page, 'yours') && put.onboard_step === 'yours', `${kind}: Next returns to the list, remembered`);

  // A row opens the real Settings page, with the bar and its way back; nothing walks them on to the next page.
  await page.locator('.setup-more > summary').click();
  await page.locator('.setup-choice-appearance').click();
  ok(await onStop(page, 'appearance') && /Step 3 of/.test(await page.locator('.tour-bar').innerText()) && /Make it yours/.test(await page.locator('.tour-bar').innerText()), `${kind}: Appearance opens, with the bar saying where the set-up is`);
  ok(await page.evaluate(() => getComputedStyle(document.querySelector('.main')).display !== 'none' && !document.documentElement.classList.contains('in-setup')) && await until(() => page.locator('#set-chat-mine, [data-choice="chat-mine"]').count()), `${kind}: it is the real Appearance page (Your messages is there)`);
  ok(await page.locator('.tour-bar .tour-return').count() === 1 && await page.locator('.tour-bar .tour-next, .tour-bar .tour-back').count() === 0, `${kind}: the bar has Back to set-up, and no Next through the pages`);
  await shot('4-appearance');
  ok((await fits(page)).ok, `${kind}: the bar fits the screen ${(await fits(page)).what}`);
  // Another tab (nothing kept in it) resumes from their login; a link to another screen there keeps the bar.
  const tab = await ctx.newPage(); watch(tab);
  await tab.goto(`${BASE}/`);
  ok(await at(tab, 'yours'), `${kind}: opened in another tab, it resumes at the step it was left on`);
  await tab.goto(`${BASE}/#/calendar`);
  ok(await until(() => tab.locator('.tour-bar .tour-return').count()), `${kind}: and a link to another screen there opens that screen, with the bar`);
  await tab.close();
  await page.locator('.tour-bar .tour-return').click();
  ok(await at(page, 'yours') && await page.locator('.tour-bar').count() === 0, `${kind}: Back to set-up returns to the list`);
  // The house speaker: its guide first (what to buy, how it goes together), then the two Settings pages for it.
  await page.locator('.setup-speaker-card').click();
  ok(await until(() => /#\/settings\/speaker\/guide$/.test(page.url())) && await until(async () => await page.locator('.speaker-guide-step').count() === 4), `${kind}: House speaker opens its guide, with the steps`);
  ok(/Voice Preview Edition/.test(await page.locator('.speaker-guide-buy').innerText()) && await page.locator('.speaker-guide-voice').count() === 1 && await page.locator('.speaker-guide-settings').count() === 1 && /logos-voice-pe$/.test(await page.locator('.speaker-guide-repo-link').getAttribute('href')), `${kind}: what to buy, and the way on to Your voice and Speaker`);
  await shot('5-speaker-guide');
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${kind}: the guide is no wider than the screen`);
  await page.locator('.tour-bar .tour-return').click();
  await at(page, 'yours');
  await next(page);
  ok(await at(page, 'done') && await until(() => put.onboarded === 'done') && await page.locator('.tour-bar').count() === 0, `${kind}: after the list, Done; the set-up is marked done`);
  ok(/Settings/.test(await page.locator('.setup-to-settings').textContent()) && /Open Home/.test(await page.locator('.setup-next').textContent()) && new RegExp(`Step ${n} of ${n}`).test(await page.locator('.setup-count').textContent()), `${kind}: it says where Settings is, and opens Home (step ${n} of ${n})`);
  await shot('9-done');
  ok((await fits(page)).ok, `${kind}: done fits the screen ${(await fits(page)).what}`);
  await next(page);
  ok(await until(() => /#\/home$/.test(page.url())) && await until(() => page.locator('.home').count()) && await page.locator('.tour-bar').count() === 0, `${kind}: Open Home opens Home, with no bar left`);
  await page.goto('about:blank');
  await page.goto(`${BASE}/`);
  await page.waitForSelector('.home');
  ok(!/setup/.test(page.url()) && await page.locator('.tour-bar').count() === 0, `${kind}: once done, it does not open by itself again`);
  ok(!sent.some((s) => s.to === 'prefs' && 'setup_tour' in s.body), `${kind}: one pref says where someone is (no setup_tour)`);
  ok(!errs.length, `${kind}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}

// 2. The agent is not made yet: the tree fills in; the rows come when it is there, with no reload.
for (const [kind, size, more] of [['phone', PHONE, {}], ['desktop', DESK, {}], ['still', PHONE, { reducedMotion: 'reduce' }]]) {
  const { page, errs, ctx, asked, arrive } = await open(size, { onboarded: 'todo', ...(kind === 'still' ? { animations: 'off' } : {}) }, { noAgent: true, ...more });
  await page.goto(`${BASE}/`);
  await at(page, 'welcome');
  ok(await page.locator('.setup-tree').count() === 1 && await page.locator('.chat-name-open').count() === 0 && /Getting your agent ready/.test(await page.locator('.setup-tree').textContent()), `${kind}: no agent yet: the Logos tree, and what is happening, in place of its rows`);
  ok(await page.locator('.acc-name-pick').count() === 1 && await page.locator('.setup-next').isEnabled(), `${kind}: their own name can be set meanwhile, and Next works`);
  if (kind === 'still') {
    ok(await page.evaluate(() => getComputedStyle(document.querySelector('.setup-tree-fill')).display === 'none' && !document.querySelector('.setup-tree').style.getPropertyValue('--fill')), 'still: with Animations off nothing moves: the faint tree and its line');
    await page.screenshot({ path: `${OUT}/onboarding-phone-1-welcome-tree-still.png` });
  } else {
    ok(await until(async () => parseFloat(await page.locator('.setup-tree').evaluate((e) => e.style.getPropertyValue('--fill'))) > 0), `${kind}: the tree is filling in`);
    // Half way, as it looks a little later (the page sets --fill as time passes).
    await page.evaluate(() => { const fill = document.querySelector('.setup-tree-fill'); fill.style.transition = 'none'; fill.style.clipPath = 'inset(50% 0 0 0)'; });
    await page.screenshot({ path: `${OUT}/onboarding-${kind}-1-welcome-tree-half.png` });
    const before = await page.evaluate(() => performance.timeOrigin);
    arrive();
    ok(await until(() => page.locator('.setup-hero .agent-mark[data-agent="gary"]').count(), 20000) && await page.locator('.chat-name-open').count() === 1 && await page.locator('.setup-tree').count() === 0, `${kind}: once the agent is there (asked ${asked()} times), its mark and its rows appear`);
    ok(await page.evaluate(() => performance.timeOrigin) === before && await page.locator('.setup-welcome .st-colour-pick').count() === 1, `${kind}: without a reload`);
    await page.screenshot({ path: `${OUT}/onboarding-${kind}-1-welcome-tree-whole.png` });
  }
  ok(!errs.length, `${kind}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}

// 3. Skip for now: Home, remembered, and not opened by itself again; a link elsewhere is never replaced.
{
  const { page, put, errs, ctx } = await open(PHONE, { onboarded: 'todo' });
  await page.goto(`${BASE}/#/calendar`);
  ok(await until(() => page.locator('.tour-bar .tour-continue').count()) && /#\/calendar/.test(page.url()) && /Set-up is not finished/.test(await page.locator('.tour-bar').innerText()), 'a link to another screen opens that screen, with "Set-up is not finished"');
  await page.screenshot({ path: `${OUT}/onboarding-phone-not-finished.png` });
  await page.locator('.tour-bar .tour-continue').tap();
  ok(await at(page, 'welcome') && await page.locator('.setup-progress span').count() === await count(page), 'Continue opens the set-up');
  ok(await page.locator('.setup-progress span').count() >= 3 && !(await page.locator('.setup').innerText()).includes('Chats on this device'), 'this device is connected already: no chats step');
  await page.locator('.setup-skip').tap();
  ok(await until(() => put.onboarded === 'skipped') && await until(() => /#\/home$/.test(page.url())) && await until(() => page.locator('.home').count()), 'Skip for now: remembered, and Home opens');
  ok(await page.evaluate(() => getComputedStyle(document.querySelector('.tabbar')).display !== 'none') && await page.locator('.tour-bar').count() === 0, 'Skip for now: the menus are back, and no bar');
  await page.goto('about:blank');
  await page.goto(`${BASE}/`);
  await page.waitForSelector('.home');
  ok(!/setup/.test(page.url()) && await page.locator('.tour-bar').count() === 0, 'skipped: it does not open by itself again');
  ok(!errs.length, `skip: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
{ // Skip for now on the bar, at a Settings page. (Left off at a stop of the walk as it was until 10 Dec: the list.)
  const { page, put, ctx } = await open(PHONE, { onboarded: 'todo', onboard_step: 'layout' });
  await page.goto(`${BASE}/`);
  ok(await at(page, 'yours'), 'a new person who left off at a Settings page of the old walk resumes at the list');
  await page.locator('.setup-more > summary').tap();
  await page.locator('.setup-choice-layout').tap();
  ok(await onStop(page, 'layout') && /Skip for now/.test(await page.locator('.tour-bar .tour-leave').textContent()), 'at a Settings page from the list, the bar has Skip for now');
  await page.locator('.tour-bar .tour-leave').tap();
  ok(await until(() => put.onboarded === 'skipped') && await until(async () => await page.locator('.tour-bar').count() === 0), 'Skip for now on the bar ends it, remembered');
  await ctx.close();
}
{ // no chat account: no chats step
  const { page, ctx } = await open(PHONE, { onboarded: 'todo' }, { mxNew: true, noChat: true });
  await page.goto(`${BASE}/`);
  await at(page, 'welcome');
  await next(page);
  ok(await at(page, 'yours') && /Step 2 of/.test(await page.locator('.setup-count').textContent()), 'no chat account: Welcome, then straight to the list');
  await ctx.close();
}

// 4. Someone who already uses Logos: never sent there, no bar. Settings › Tips › Set up again runs all of it; going
// through with Next alone, nothing but reading leaves the page: no agent or person can be wiped, remade or reset by it.
for (const [kind, size] of [['phone', PHONE], ['desktop', DESK]]) {
  const { page, sent, wrote, errs, ctx } = await open(size, null);
  await page.goto(`${BASE}/`);
  await page.waitForSelector('.home');
  await page.waitForTimeout(800);
  ok(!/setup/.test(page.url()) && await page.locator('.setup').count() === 0 && await page.locator('.tour-bar').count() === 0, `${kind}: someone who already uses Logos gets Home, and no bar`);
  await page.goto(`${BASE}/#/settings/tips`);
  ok(await until(() => page.locator('.setup-again a').count()) && await page.locator('.st-row', { hasText: /walkthrough/i }).count() === 0, `${kind}: Settings › Tips has one row for it: Set up again`);
  await page.waitForTimeout(1500);                 // what the pages before it sent has gone by
  wrote.length = 0; sent.length = 0;
  await page.locator('.setup-again a').click();
  ok(await at(page, 'welcome') && /^Close$/.test(await page.locator('.setup-skip').textContent()), `${kind}: Set up again opens the set-up at its first step; Skip for now reads Close`);
  ok(/Gary's agent/.test(await page.locator('.setup-hero').textContent()) && await page.locator('.chat-name-open').count() === 1, `${kind}: their agent as it is, with its name and colour to change if they wish`);
  const walked = ['welcome'];
  for (let k = 0; k < 16; k += 1) {
    const before = page.url();
    if (await page.locator('.setup').count()) {
      if (await step(page) === 'done') break;
      await next(page);
    } else await barNext(page);
    await until(() => page.url() !== before);
    await page.waitForTimeout(700);                // the page has asked for what it shows
    walked.push(page.url().split('/').pop());
  }
  ok(await at(page, 'done') && !walked.includes('file') && walked.includes('yours') && !walked.includes('chats'), `${kind}: all of it with Next alone (${walked.join(', ')})`);
  await next(page);
  ok(await until(() => /#\/home$/.test(page.url())) && await until(() => page.locator('.home').count()), `${kind}: Open Home`);
  await page.waitForTimeout(800);
  ok(wrote.length === 0 && sent.length === 0, `${kind}: going through it again changed nothing: no PUT, POST or DELETE left the page (${wrote.join(', ') || 'none'})`);
  ok(await page.locator('.tour-bar').count() === 0, `${kind}: and no bar after it`);
  // Close on its own page, Leave on the bar: neither writes anything.
  await page.goto(`${BASE}/#/setup/welcome`);
  await at(page, 'welcome');
  await page.locator('.setup-skip').click();
  ok(await until(() => /#\/home$/.test(page.url())) && wrote.length === 0, `${kind}: Close goes Home and changes nothing`);
  ok(!errs.length, `${kind}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
// Where this Logos lets an agent be brought in: a new person's Welcome has the row of Settings › Your account (11 Dec: no step of its own, no export).
{
  const { page, errs, wrote } = await open(PHONE, { onboarded: 'todo' }, { noChat: true, canImport: true });
  await page.goto(BASE + '#/home'); await at(page, 'welcome');
  ok(await until(() => page.locator('.setup .setup-file .acc-import:not([hidden]) .acc-import-pick').count()), 'import allowed: Welcome has "Have an agent already?" with Bring your agent');
  ok(await page.evaluate(() => { const f = document.querySelector('.setup-file'); return !!f && !!f.previousElementSibling && !!f.nextElementSibling && !document.querySelector('.setup .acc-export'); }), 'import allowed: it sits between You and the agent\'s own rows, and nothing takes an agent out');
  ok(!wrote.some((w) => /imports/.test(w)), `import allowed: nothing is sent by showing it ${wrote.filter((w) => /imports/.test(w)).join(' ')}`);
  await page.screenshot({ path: `${OUT}/onboarding-phone-file-import.png` });
  ok(!errs.length, `import allowed: no page errors ${errs.join(' | ')}`);
  await page.context().close();
}
await browser.close();
