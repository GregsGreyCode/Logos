// The first-run setup (9 Dec; gateway/ui/onboarding.js, docs/onboarding.md): a new person (prefs onboarded "todo")
// lands on it instead of Home, full screen; each step keeps its choice through the endpoint the Settings page uses;
// Skip for now and leaving midway (it resumes at the step) work; someone who already uses Logos never gets it; Settings ›
// Tips › Set up again opens it. On a phone (390 px, touch) and a computer; nothing wider than the screen; no page errors.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2] || '/tmp';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const PHONE = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 };
const DESK = { viewport: { width: 1280, height: 800 } };
const MAIL = { agent: 'sam', mailboxes: [], signin: null };

// A page as this person: `prefs` are all they have saved (null: the stand-in's own, someone who uses Logos already).
async function open(size, prefs, { mail = MAIL, energy = null } = {}) {
  const ctx = await browser.newContext(size);
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const put = prefs ? { ...prefs } : null, sent = [];
  const keep = (name) => (r) => { sent.push({ to: name, method: r.request().method(), body: r.request().postDataJSON() }); return r.fulfill({ json: { ok: true } }); };
  await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json(); if (put) me.prefs = { ...put }; await r.fulfill({ json: me }); });
  await page.route('**/api/v2/me/prefs', (r) => { if (r.request().method() !== 'PUT') return r.continue(); const b = r.request().postDataJSON(); sent.push({ to: 'prefs', body: b }); if (put) Object.assign(put, b); return r.fulfill({ json: put || b }); });
  await page.route('**/api/v2/me/look', (r) => { const b = r.request().postDataJSON(); sent.push({ to: 'look', body: b }); return r.fulfill({ json: b }); });
  await page.route('**/users/me', keep('account'));
  await page.route('**/api/v2/agents/gary/colour', keep('colour'));
  await page.route('**/api/v2/agents/gary/settings', async (r) => {
    if (r.request().method() !== 'PUT') return r.continue();
    const b = r.request().postDataJSON(); sent.push({ to: 'agent', body: b });
    return r.fulfill({ json: { display_name: b.display_name, chat: { display_name: { value: b.display_name, default: 'Gary', locked: '' } } } });
  });
  await page.route('**/api/v2/mail', (r) => (mail ? r.fulfill({ json: mail }) : r.fulfill({ status: 404, json: {} })));
  if (energy) await page.route('**/api/v2/me/energy', async (r) => {
    if (r.request().method() === 'PUT') { const b = r.request().postDataJSON(); sent.push({ to: 'energy', body: b }); Object.assign(energy, b.settings || {}); }
    const res = await r.fetch({ method: 'GET' }); return r.fulfill({ json: { ...(await res.json()), ...energy } });
  });
  const prefsSent = () => Object.assign({}, ...sent.filter((s) => s.to === 'prefs').map((s) => s.body));
  return { page, errs, put, sent, ctx, prefsSent };
}
const step = (page) => page.locator('.setup').getAttribute('data-step');
const at = (page, id) => until(async () => (await step(page)) === id);
const fits = (page) => page.evaluate(() => {
  const w = document.documentElement.clientWidth;
  const wide = [...document.querySelectorAll('.setup *')].filter((e) => e.getBoundingClientRect().width > 0 && (e.getBoundingClientRect().right > w + 1 || e.getBoundingClientRect().left < -1));
  return { ok: document.documentElement.scrollWidth <= w + 1 && !wide.length, what: wide.slice(0, 3).map((e) => `${e.tagName}.${e.className}`).join(', ') };
});
const next = async (page) => { await page.locator('.setup-next').click(); };
// A choice (setting.js): a dropdown on a computer; on a phone a button opening a sheet of radios.
async function choose(page, name, value) {
  const sel = page.locator(`select[data-choice="${name}"]`);
  if (await sel.count()) { await sel.selectOption(value); return; }
  await page.locator(`button[data-choice="${name}"]`).click();
  await page.locator(`input[name="${name}-sheet"][value="${value}"]`).evaluate((e) => e.click());
  await page.waitForTimeout(250);
}

for (const [kind, size] of [['phone', PHONE], ['desktop', DESK]]) {
  const phone = kind === 'phone';
  const { page, errs, put, sent, ctx, prefsSent } = await open(size, { onboarded: 'todo' }, { energy: { on: true, checkin: false } });
  const shot = async (name) => { await page.waitForTimeout(350); await page.screenshot({ path: `${OUT}/onboarding-${kind}-${name}.png`, fullPage: true }); };
  await page.goto(`${BASE}/`);
  ok(await at(page, 'welcome') && /#\/setup\/welcome$/.test(page.url()), `${kind}: a new person lands on the setup, not Home`);
  ok(await page.evaluate(() => ['.topbar', '.nav', '.tabbar'].every((s) => { const e = document.querySelector(s); return !e || getComputedStyle(e).display === 'none'; })), `${kind}: full screen: no top bar, menu or tab bar`);
  const steps = await page.locator('.setup-progress span').count();
  ok(steps === 8 && /Step 1 of 8/.test(await page.locator('.setup-count').textContent()) && await page.locator('.setup-progress').getAttribute('aria-valuenow') === '1', `${kind}: a step indicator: 1 of ${steps}`);
  ok(/Welcome, Gary/.test(await page.locator('.setup-title').textContent()) && await page.evaluate(() => document.activeElement === document.querySelector('.setup-title')), `${kind}: Welcome names them, and the heading has the focus`);
  ok(await page.locator('.setup-back').count() === 0 && /Skip for now/.test(await page.locator('.setup-skip').textContent()), `${kind}: the first step has no Back; Skip for now is there`);
  ok(await page.locator('.setup-hero .agent-mark[data-agent="gary"]').count() === 1, `${kind}: their agent's mark`);
  await shot('1-welcome');
  ok((await fits(page)).ok, `${kind}: welcome fits the screen ${(await fits(page)).what}`);

  // 1. Welcome: their name, their agent's name and colour.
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

  // 2. Look.
  await next(page);
  ok(await at(page, 'look') && put.onboard_step === 'look', `${kind}: Next goes to Look, and the step is remembered`);
  await shot('2-look');
  await page.locator('.look-option input[value="paper"]').evaluate((e) => e.click());
  ok(await until(() => sent.some((s) => s.to === 'look' && s.body.look === 'paper')) && await page.evaluate(() => document.documentElement.dataset.look === 'paper'), `${kind}: the look is saved and used at once`);
  await choose(page, 'mode', 'dark');
  ok(await until(() => sent.some((s) => s.to === 'look' && s.body.mode === 'dark')), `${kind}: light or dark is saved`);
  await shot('2-look-paper-dark');
  await page.locator('.colours-group .st-colour-pick').first().click();
  await page.locator('.swatch-btn').nth(1).click();
  ok(await until(() => /^#[0-9a-f]{6}$/.test(prefsSent().primary || '')), `${kind}: their own colour is saved`);
  ok((await fits(page)).ok, `${kind}: look fits the screen ${(await fits(page)).what}`);
  await page.waitForTimeout(300);

  // 3. Chat.
  await next(page);
  ok(await at(page, 'chat') && await page.locator('.setup-back').count() === 1, `${kind}: Chat, with Back`);
  await choose(page, 'chat-mine', 'tint');
  ok(await until(() => prefsSent().chat_mine === 'tint') && await page.locator('.mine-preview').getAttribute('data-mine') === 'tint', `${kind}: Your messages is saved, and its preview follows`);
  await page.locator('#set-thinking').evaluate((e) => (e.closest('label') || e).click());
  ok(await until(() => prefsSent().thinking === true), `${kind}: Show thinking is saved`);
  await shot('3-chat');
  ok((await fits(page)).ok, `${kind}: chat fits the screen ${(await fits(page)).what}`);

  // 4. Notifications.
  await next(page);
  ok(await at(page, 'alerts') && await until(() => page.locator('.notify-phone').count()), `${kind}: Notifications has this device's alerts`);
  await choose(page, 'alerts', 'private');
  ok(await until(() => prefsSent().alerts === 'private'), `${kind}: What an alert shows is saved`);
  await shot('4-alerts');
  ok((await fits(page)).ok, `${kind}: notifications fits the screen ${(await fits(page)).what}`);

  // 5. Layout.
  await next(page);
  ok(await at(page, 'layout'), `${kind}: Layout`);
  if (phone) {
    await choose(page, 'hand', 'left');
    ok(await until(() => prefsSent().hand === 'left') && await page.evaluate(() => document.documentElement.classList.contains('handles-left')), 'phone: Phone hand is saved and used at once');
    ok(await page.locator('.tab-bar-row .bar-prev').count() === 1 && await page.locator('.side-nav-row').count() === 0, 'phone: the bottom bar is offered, not the sidebar');
  } else {
    ok(await page.locator('.side-nav-row .side-prev').count() === 1 && await page.locator('select[data-choice="hand"], .tab-bar-row').count() === 0, 'desktop: the sidebar is offered, not the phone’s choices');
  }
  await shot('5-layout');
  ok((await fits(page)).ok, `${kind}: layout fits the screen ${(await fits(page)).what}`);

  // Leaving midway: the next opening resumes at this step.
  await page.goto('about:blank');
  await page.goto(`${BASE}/`);
  ok(await at(page, 'layout'), `${kind}: opened again, it resumes at the step it was left on`);

  // 6. Calendar.
  await next(page);
  ok(await at(page, 'calendar'), `${kind}: Calendar`);
  await choose(page, 'cal-set-shows', 'evenings');
  ok(await until(() => prefsSent().energy_bar_shows === 'evenings'), `${kind}: what the energy bar counts is saved`);
  await page.locator('#setup-checkin').evaluate((e) => (e.closest('label') || e).click());
  ok(await until(() => sent.some((s) => s.to === 'energy' && s.body.settings && s.body.settings.checkin === true)), `${kind}: the weekly check-in is saved with the energy settings`);
  await shot('6-calendar');
  ok((await fits(page)).ok, `${kind}: calendar fits the screen ${(await fits(page)).what}`);

  // 7. Connect: optional, Later until something is connected; a row opens its page, with the way back.
  await next(page);
  ok(await at(page, 'connect') && await until(() => page.locator('.setup-mail').count()), `${kind}: Connect offers Email`);
  ok(/Not connected/.test(await page.locator('.setup-mail').textContent()) && /Connected/.test(await page.locator('.setup-spotify').textContent()), `${kind}: each row says whether it is connected`);
  await shot('7-connect');
  ok((await fits(page)).ok, `${kind}: connect fits the screen ${(await fits(page)).what}`);
  await page.locator('.setup-mail a').click();
  ok(await until(() => /#\/settings\/email/.test(page.url())) && await until(() => page.locator('[data-notice="setup"]').count()), `${kind}: Email opens its page in Settings, with "Setup is not finished"`);
  await shot('7-connect-away');
  await page.locator('[data-notice="setup"] button', { hasText: 'Continue' }).click();
  ok(await at(page, 'connect') && await page.locator('[data-notice="setup"]').count() === 0, `${kind}: Continue comes back to the same step`);

  // 8. Done.
  await next(page);
  ok(await at(page, 'done') && await until(() => put.onboarded === 'done'), `${kind}: the last step marks the setup done`);
  ok(/Settings/.test(await page.locator('.setup-to-settings').textContent()) && /Open Home/.test(await page.locator('.setup-next').textContent()), `${kind}: it says where Settings is, and opens Home`);
  await shot('8-done');
  ok((await fits(page)).ok, `${kind}: done fits the screen ${(await fits(page)).what}`);
  await next(page);
  ok(await until(() => /#\/home$/.test(page.url())) && await until(() => page.locator('.home').count()) && await page.locator('[data-notice="setup"]').count() === 0, `${kind}: Open Home opens Home, with no card left`);
  await page.goto('about:blank');
  await page.goto(`${BASE}/`);
  await page.waitForSelector('.home');
  ok(!/setup/.test(page.url()), `${kind}: once done, it does not open by itself again`);
  ok(!errs.length, `${kind}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}

// Connect's main button: Later with nothing connected.
{
  const { page, ctx } = await open(PHONE, { onboarded: 'todo', onboard_step: 'connect' });
  await page.route('**/api/v2/spotify', (r) => r.fulfill({ json: { configured: true, account: null } }));
  await page.goto(`${BASE}/`);
  ok(await at(page, 'connect') && await until(async () => /^Later$/.test(await page.locator('.setup-next').textContent())), 'Connect: with nothing connected the main button says Later');
  await ctx.close();
}

// Skip for now: Home, remembered, and not opened by itself again; a link elsewhere is never replaced.
{
  const { page, put, errs, ctx } = await open(PHONE, { onboarded: 'todo' });
  await page.goto(`${BASE}/#/calendar`);
  await page.waitForSelector('.cal-add, .calendar');
  ok(/#\/calendar/.test(page.url()) && await until(() => page.locator('[data-notice="setup"]').count()), 'a link to another screen opens that screen, with the card');
  await page.goto('about:blank');
  await page.goto(`${BASE}/`);
  await at(page, 'welcome');
  await page.locator('.setup-skip').tap();
  ok(await until(() => put.onboarded === 'skipped') && await until(() => /#\/home$/.test(page.url())) && await until(() => page.locator('.home').count()), 'Skip for now: remembered, and Home opens');
  ok(await page.evaluate(() => getComputedStyle(document.querySelector('.tabbar')).display !== 'none') && await page.locator('[data-notice="setup"]').count() === 0, 'Skip for now: the menus are back, and no card');
  await page.goto('about:blank');
  await page.goto(`${BASE}/`);
  await page.waitForSelector('.home');
  ok(!/setup/.test(page.url()), 'skipped: it does not open by itself again');
  ok(!errs.length, `skip: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}

// Someone who already uses Logos: never sent there; Settings › Tips › Set up again opens it, from its first step.
for (const [kind, size] of [['phone', PHONE], ['desktop', DESK]]) {
  const { page, sent, errs, ctx } = await open(size, null);
  await page.goto(`${BASE}/`);
  await page.waitForSelector('.home');
  await page.waitForTimeout(500);
  ok(!/setup/.test(page.url()) && await page.locator('.setup').count() === 0 && await page.locator('[data-notice="setup"]').count() === 0, `${kind}: someone who already uses Logos gets Home, and no card`);
  await page.goto(`${BASE}/#/settings/tips`);
  await page.locator('.setup-again a').click();
  ok(await at(page, 'welcome'), `${kind}: Settings › Tips › Set up again opens the setup at its first step`);
  ok(/^Close$/.test(await page.locator('.setup-skip').textContent()), `${kind}: opened again, Skip for now reads Close`);
  await next(page);
  await at(page, 'look');
  ok(!sent.some((s) => s.to === 'prefs' && 'onboard_step' in s.body), `${kind}: opened again, no step is remembered`);
  await page.locator('.setup-skip').click();
  ok(await until(() => /#\/home$/.test(page.url())) && !sent.some((s) => s.to === 'prefs' && 'onboarded' in s.body), `${kind}: Close goes Home and changes nothing`);
  ok(!errs.length, `${kind}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}

// No chat account, no calendar, nothing to connect: those steps are left out. The energy budget off: Turn on, two questions.
{
  const { page, ctx, errs } = await open(PHONE, { onboarded: 'todo' }, { mail: null });
  await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json(); me.prefs = { onboarded: 'todo' }; me.matrix_id = null; await r.fulfill({ json: me }); });
  await page.route('**/api/v2/me/energy', (r) => r.fulfill({ status: 404, json: { error: 'no_calendar' } }));
  await page.route('**/api/v2/spotify', (r) => r.fulfill({ json: { configured: false } }));
  await page.goto(`${BASE}/`);
  await at(page, 'welcome');
  ok(await page.locator('.setup-progress span').count() === 5, `what they do not have is left out: ${await page.locator('.setup-progress span').count()} steps (Welcome, Look, Chat, Layout, Done)`);
  ok(!errs.length, `left out: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
{
  const energy = { on: false };
  const { page, ctx, sent, errs } = await open(PHONE, { onboarded: 'todo', onboard_step: 'calendar' }, { energy });
  await page.goto(`${BASE}/`);
  ok(await at(page, 'calendar') && await page.locator('.en-on').count() === 1 && await page.locator('#setup-checkin').count() === 0, 'energy budget off: one row, Turn on');
  await page.locator('.en-on').tap();
  ok(await page.locator('.en-questions .en-q').count() === 2, 'Turn on asks its two questions, as in Settings');
  await page.screenshot({ path: `${OUT}/onboarding-phone-6-calendar-questions.png`, fullPage: true });
  await page.locator('.en-start').tap();
  ok(await until(() => sent.some((s) => s.to === 'energy' && s.body.settings.on === true)) && await until(() => page.locator('#setup-checkin').count()), 'Start turns it on, and its choices show');
  ok(!errs.length, `energy: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
