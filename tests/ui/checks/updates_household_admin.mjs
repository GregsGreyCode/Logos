// Settings › Updates for a household admin (4 Dec: "household admins should be able to update Logos"). They see the
// row in Settings, what is new and what will restart (for everyone, in every household), press Update now and follow
// it; they get no "Go back", no Log and no error text (whoever manages Logos only: the server leaves those out, as
// the answers here do). A plain member has no Updates row, and the page itself says who can. Who started an update
// shows on its row in Recent updates. On a phone and a desktop.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const setState = (s) => fetch(`${BASE}/__updates/${s}`);
const posts = async () => (await fetch(`${BASE}/__updates_posts`)).json();
const SIZES = [['phone', { width: 390, height: 844 }, true], ['desk', { width: 1440, height: 900 }, false]];
const ME = { username: 'ann', display_name: 'Ann', role: 'user', admins: ['Gary'], admin_capabilities: [], prefs: {}, version: { commit: 'abc1234' } };
const HOUSEHOLD_ADMIN = { ...ME, logos_admin: false, household_admin: [{ id: 'household', name: 'Household' }],
  household_capabilities: { household: ['updates', 'permissions_edit', 'people_view'] } };
const MEMBER = { ...ME, logos_admin: false, household_admin: [], household_capabilities: {} };

async function open(me, state, [, viewport, mobile], hash = '#/settings/updates') {
  await setState(state);
  const page = await browser.newPage({ viewport, isMobile: mobile, hasTouch: mobile });
  page.errs = []; page.on('pageerror', (e) => page.errs.push(e.message));
  await page.route('**/api/v2/me', (r) => r.fulfill({ json: me }));
  // What the server gives anyone but whoever manages Logos (gateway/updates.py handle_get).
  await page.route('**/api/v2/updates**', async (r) => {
    if (r.request().method() !== 'GET' || r.request().url().includes('/updates/back')) return r.fallback();
    const d = await (await r.fetch()).json();
    delete d.back; d.output = []; d.can_go_back = false;
    if (d.status) { d.status.by = 'Sam'; if (d.status.error) d.status.error = 'The update did not finish cleanly. Whoever manages Logos can read why in the log.'; }
    if (d.history && d.history[0]) d.history[0].by = 'Sam';
    return r.fulfill({ json: d });
  });
  await page.goto(`${BASE}/${hash}`);
  await page.waitForTimeout(1800);
  return page;
}
const shot = (page, name, tag) => page.screenshot({ path: `${OUT}/${tag === 'desk' ? 'desk/' : ''}updates-hadmin-${name}-${tag}.png`, fullPage: tag !== 'desk' });

for (const size of SIZES) {
  const tag = size[0];
  // Settings lists Updates for a household admin, not for a member
  let page = await open(HOUSEHOLD_ADMIN, 'waiting', size, '#/settings');
  ok(await page.locator('a[href="#/settings/updates"]').count() >= 1, `${tag}: a household admin has Updates in Settings`);
  await page.close();
  page = await open(MEMBER, 'waiting', size, '#/settings');
  ok(await page.locator('a[href="#/settings/updates"]').count() === 0, `${tag}: a member has no Updates in Settings`);
  await page.close();
  page = await open(MEMBER, 'waiting', size, '#/updates');
  ok(await page.locator('.upd-status').count() === 0 && !(await page.getByRole('button', { name: 'Update now' }).count()), `${tag}: a member who types the address gets no Update now`);
  await page.close();

  // waiting: what is new, what restarts for everyone, Update now
  page = await open(HOUSEHOLD_ADMIN, 'waiting', size);
  ok(/changes waiting/.test(await page.locator('.upd-status strong').innerText()), `${tag}: a household admin sees the changes waiting`);
  ok(await page.locator('.upd-new .upd-change').count() >= 5, `${tag}: and what is new`);
  const note = await page.locator('.upd-restart .st-hnote').innerText();
  ok(/for everyone who uses it, in every household/.test(note) && /about a minute/.test(note), `${tag}: told it restarts agents for everyone, in every household ("${note.slice(0, 60)}…")`);
  ok(await page.locator('.upd-restart .upd-row').count() >= 3, `${tag}: and which`);
  ok(await page.locator('.upd-back, .upd-noback, .upd-log-row').count() === 0, `${tag}: no Go back, no Log`);
  ok(/Sam/.test(await page.locator('.upd-history .upd-past .upd-by').first().innerText()), `${tag}: the last update says who started it`);
  ok(/started by Sam/.test(await page.locator('.upd-history .upd-past .st-value').first().getAttribute('title') || ''), `${tag}: Recent updates too, on hover`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${tag}: nothing sideways`);
  await shot(page, 'waiting', tag);
  await page.getByRole('button', { name: 'Update now' }).click();
  await page.waitForTimeout(1500);
  const sent = await posts();
  ok(sent.length === 1 && !sent[0].to, `${tag}: Update now starts the update (${JSON.stringify(sent)})`);
  ok(/Updating/.test(await page.locator('.upd-status strong').innerText()) && await page.locator('.upd-steps .upd-step').count() >= 3, `${tag}: and they follow its steps`);
  ok(await page.locator('.upd-log-row').count() === 0, `${tag}: still no Log while it runs`);
  await shot(page, 'running', tag);
  ok(!page.errs.length, `${tag}: no page errors (${page.errs.join('; ')})`);
  await page.close();

  // an update with problems: told so, and who can read why; no way back offered
  page = await open(HOUSEHOLD_ADMIN, 'problems', size);
  ok(/had problems/.test(await page.locator('.upd-status strong').innerText()), `${tag}: an update with problems says so`);
  ok(/whoever manages Logos can read what went wrong/.test(await page.locator('.upd-status .st-short').innerText()), `${tag}: and who can read why (no "log below")`);
  ok(await page.locator('.upd-prev, .upd-back, .upd-noback, .upd-log-row').count() === 0, `${tag}: no Go back to the previous version, no Log`);
  await shot(page, 'problems', tag);
  ok(!page.errs.length, `${tag}: no page errors (${page.errs.join('; ')})`);
  await page.close();
}
await setState('current');
await browser.close();
