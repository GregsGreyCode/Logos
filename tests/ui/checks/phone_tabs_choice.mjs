// F51 (30 Nov): choose your phone's bottom bar in Settings › Layout. Home stays first; put screens on (up to five),
// move them up or down, Reset (3 Dec: the editor of tab-bar-pick.js, + and − instead of ticks). The bar follows at once; a screen taken off the bar is under your initial, which lights
// up on it; without an Agents tab, Routines lights your initial instead. A saved choice is drawn on opening.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
const puts = [];
await page.route('**/api/v2/me/prefs', (r) => { puts.push(r.request().postDataJSON()); r.fulfill({ json: { ok: true } }); });
const tabs = () => page.$$eval('.tabbar a', (as) => as.map((a) => a.getAttribute('aria-label')));
const lit = () => page.evaluate(() => ({ tab: [...document.querySelectorAll('.tabbar a[aria-current="page"]')].map((a) => a.getAttribute('aria-label')),
  acct: document.getElementById('acct-btn').getAttribute('aria-current') === 'page' }));
const panel = () => page.$$eval('#acct-sheet .sheet-row[data-view]', (rs) => rs.filter((r) => !r.hidden).map((r) => r.dataset.view));

await page.goto(`${base}/#/settings/layout`); await page.waitForTimeout(1800);
ok(JSON.stringify(await tabs()) === '["Home","Agents","Calendar","Lists"]', `the bar starts as Home, Agents, Calendar, Lists (${await tabs()})`);
// One row (3 Dec): the bar itself, small, opening the editor.
ok(/Home, Agents, Calendar, Lists/.test(await page.locator('.tab-bar-pick').getAttribute('aria-label')), 'Settings › Layout: one row showing what is on the bar');
await page.locator('.tab-bar-pick').click(); await page.waitForTimeout(400);
const picks = page.locator('.pick-panel .nav-edit-row');
const offered = await picks.evaluateAll((rs) => rs.map((r) => r.dataset.id));
// Email too (its screen came on 10 Dec): thirteen.
ok(offered.length === 13 && ['skills', 'email', 'people', 'models', 'advisor'].every((id) => offered.includes(id)),
  `every screen can be chosen (Skills too, with agents, and Email), People, Models and Claude Advisor for whoever manages Logos (${offered})`);
ok(await picks.first().getAttribute('data-id') === 'home' && await picks.first().evaluate((r) => r.classList.contains('locked')), 'Home is on the bar and stays');
await page.locator('.pick-panel .pick-body').screenshot({ path: `${process.argv[2]}/phone-tabs-choice-before.png` });

// Lists off, Settings on, then Settings up above the Calendar
await page.getByRole('button', { name: 'Take Lists out' }).click(); await page.waitForTimeout(200);
await page.getByRole('button', { name: 'Put Settings in' }).click(); await page.waitForTimeout(200);
await page.getByRole('button', { name: 'Move Settings up' }).click(); await page.waitForTimeout(300);
ok(JSON.stringify(await tabs()) === '["Home","Agents","Settings","Calendar"]', `the bar follows at once (${await tabs()})`);
ok(JSON.stringify(puts.at(-1)) === '{"phone_tabs":["home","chat","settings","calendar"]}', `kept with the login (${JSON.stringify(puts.at(-1))})`);
ok((await lit()).tab.join() === 'Settings' && !(await lit()).acct, 'on Settings its own tab lights, not your initial');
const p1 = await panel();
ok(p1.includes('lists') && !p1.includes('settings') && !p1.includes('calendar'), `Lists is under your initial now, Settings is not (${p1})`);
ok(await page.getByRole('button', { name: 'Move Agents up' }).isDisabled(), 'nothing goes above Home');

// Up to five: a sixth cannot be put on
await page.getByRole('button', { name: 'Put Brain in' }).click(); await page.waitForTimeout(200);
ok(await page.getByRole('button', { name: 'Put Routines in' }).isDisabled(), 'with five on the bar, no more can be put on');
await page.getByRole('button', { name: 'Take Brain out' }).click(); await page.waitForTimeout(200);

// Agents off: Routines lights your initial; Lists opens from the panel and lights it too
await page.getByRole('button', { name: 'Take Agents out' }).click(); await page.waitForTimeout(200);
ok(JSON.stringify(await tabs()) === '["Home","Settings","Calendar"]', `Agents off the bar (${await tabs()})`);
await page.locator('.pick-panel .pick-body').screenshot({ path: `${process.argv[2]}/phone-tabs-choice-after.png` });
await page.goto(`${base}/#/agents`); await page.waitForTimeout(1200);
ok((await lit()).tab.length === 0 && (await lit()).acct, `Routines: your initial lights (${JSON.stringify(await lit())})`);
await page.locator('#acct-btn').click(); await page.waitForTimeout(300);
ok((await panel()).includes('chat') && (await panel()).includes('lists'), `Agents and Lists are in the panel (${await panel()})`);
await page.screenshot({ path: `${process.argv[2]}/phone-tabs-choice-panel.png` });
await page.locator('#acct-sheet .sheet-row[data-view="lists"]').click(); await page.waitForTimeout(1200);
ok((await page.evaluate(() => location.hash)).startsWith('#/lists') && (await lit()).acct, 'Lists opens from the panel, and your initial lights');
await page.screenshot({ path: `${process.argv[2]}/phone-tabs-choice-lists.png` });

// Reset
await page.goto(`${base}/#/settings/layout`); await page.waitForTimeout(1200);
await page.locator('.tab-bar-pick').click(); await page.waitForTimeout(400);
await page.getByRole('button', { name: 'Reset to default' }).click(); await page.waitForTimeout(300);
ok(JSON.stringify(await tabs()) === '["Home","Agents","Calendar","Lists"]', `Reset brings back the usual bar (${await tabs()})`);
ok(errs.length === 0, `no page errors ${errs.join(' | ')}`);
await ctx.close();

// A saved choice (from another device) is drawn on opening; a member does not get admin screens even if saved
{
  const c2 = await browser.newContext({ viewport: { width: 360, height: 800 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  const p2 = await c2.newPage(); const e2 = []; p2.on('pageerror', (e) => e2.push(e.message));
  await p2.route('**/api/v2/me', async (r) => {
    const me = await (await r.fetch()).json();
    me.role = 'member'; me.prefs = { ...me.prefs, phone_tabs: ['home', 'lists', 'models', 'noticeboard'] };
    r.fulfill({ json: me });
  });
  await p2.goto(`${base}/#/home`); await p2.waitForTimeout(1800);
  const t = await p2.$$eval('.tabbar a', (as) => as.map((a) => a.getAttribute('aria-label')));
  ok(JSON.stringify(t) === '["Home","Lists","Notifications"]', `saved bar drawn, Models left out for a member (${t})`);
  await p2.screenshot({ path: `${process.argv[2]}/phone-tabs-choice-saved.png` });
  ok(e2.length === 0, `saved: no page errors ${e2.join(' | ')}`);
  await c2.close();
}
await browser.close();
