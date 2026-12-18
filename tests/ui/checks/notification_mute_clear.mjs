// Notifications (18 Dec): an opened notification has Mute…, a sheet of its own kind's choices (the line of
// Settings › Notifications it belongs to), saved with the login; and pulling down clears what was read (what is
// still new, and what needs the person, stays), with ⋯ › Show read to bring it back.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
const page = await ctx.newPage();
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
const cdp = await ctx.newCDPSession(page);
const touch = (type, x, y) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: type === 'touchEnd' ? [] : [{ x, y }] });
async function pull() {
  await touch('touchStart', 206, 320);
  for (let i = 1; i <= 10; i++) { await touch('touchMove', 206, 320 + 24 * i); await page.waitForTimeout(16); }
  await touch('touchEnd'); await page.waitForTimeout(1600);
}
const now = Date.now() / 1000;
const state = { off: new Set(), read: [] };
const ITEMS = [
  { id: 'birthday:1', kind: 'birthday', group: 'birthdays', type: 'update', ts: now - 600, title: 'Ada’s birthday is tomorrow', text: '' },
  { id: 'skill:1', kind: 'skill_share', group: 'skill_share', type: 'update', ts: now - 900, title: 'A skill worth sharing', text: 'Used four times' },
  { id: 'perm:1', kind: 'permissions', group: 'permissions', type: 'update', ts: now - 1200, title: 'What your agent may do changed', text: '' },
  { id: 'conflict:1', kind: 'conflict', group: 'brain', type: 'needs', ts: now - 1500, title: 'Two copies of a page', text: '', link: '#/brain' },
  { id: 'model_switch:1', kind: 'model_switch', group: 'requests', type: 'needs', ts: now - 1800, title: 'Switch the agents to Model B?', link: '#/models/manage?at=ground',
    lines: ['Checks passed: 91%, the current model 82%', 'Replies: 1.15x as fast', 'Over 4 nights: no clear difference yet', 'Safety: failed a check 1 time'], text: 'one line' },
];
await page.route('**/api/v2/notifications', (r) => r.fulfill({ json: { items: ITEMS.filter((i) => !state.off.has(i.group)), seen_until: 0, read_ids: state.read, hidden: [...state.off] } }));
await page.route('**/api/v2/notifications/read', (r) => { state.read.push(...(JSON.parse(r.request().postData()).ids || [])); return r.fulfill({ json: {} }); });
await page.route('**/api/v2/noticeboard**', (r) => r.fulfill({ json: { waiting: [], log: [] } }));
const puts = [];
await page.route('**/api/v2/me/prefs', (r) => { const b = JSON.parse(r.request().postData()); puts.push(b);
  for (const [k, v] of Object.entries(b.notify_levels || {})) { if (v === 'off') state.off.add(k); else state.off.delete(k); }
  return r.fulfill({ json: { ok: true } }); });
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/noticeboard`); await page.waitForTimeout(2500);
const row = (t) => page.locator('.notifications .feed-item', { hasText: t });
const days = page.locator('.feed-days .feed-item');
const n0 = await days.count();
ok(n0 >= 3, `the updates are listed (${n0})`);

// Mute…, on the opened notification
const bday = row('birthday');
ok(!(await bday.locator('.feed-mute').isVisible()), 'folded: no Mute button in the way');
await bday.tap(); await page.waitForTimeout(300);
ok(await bday.locator('.feed-mute').isVisible(), 'opened: Mute…');
await bday.locator('.feed-mute').tap(); await page.waitForTimeout(600);
const sh = page.locator('.pick-panel');
ok(await sh.isVisible() && (await sh.locator('h2').innerText()) === 'Birthdays', 'a sheet named after its kind');
ok((await sh.locator('.st-option strong').allTextContents()).join() === 'Alert,Quiet,Off' && await sh.locator('input:checked').getAttribute('value') === 'quiet', 'that kind\'s choices, the one chosen ticked');
await page.screenshot({ path: `${OUT}/nb-mute-sheet.png` });
await sh.locator('.st-option', { hasText: 'Off' }).tap(); await page.waitForTimeout(900);
ok(puts.length === 1 && puts[0].notify_levels.birthdays === 'off', `saved with the login (${JSON.stringify(puts[0])})`);
ok(!(await sh.count()) && await row('birthday').count() === 0, 'the sheet closes and that kind leaves the list');

// a kind that cannot be Off: only what it allows, and why
const perm = row('may do changed');
await perm.tap(); await page.waitForTimeout(200);
await perm.locator('.feed-mute').tap(); await page.waitForTimeout(600);
ok((await sh.locator('.st-option strong').allTextContents()).join() === 'Alert,Quiet' && /Cannot be turned off/.test(await sh.locator('.st-keep').innerText()), 'a kind that cannot be Off: Alert or Quiet, with the reason');
await sh.locator('.pick-close').tap(); await page.waitForTimeout(400);
ok(puts.length === 1, 'closing it saves nothing');

// Pulling down clears what was read
ok(await days.count() === n0 - 1 && !(await perm.getAttribute('class')).includes('fresh'), 'the opened one is read, and still there');
await page.waitForTimeout(300);
await pull();
ok(await row('may do changed').count() === 0, 'pulled down: the read one is gone');
ok(await row('skill worth').count() === 1 && !(await row('skill worth').getAttribute('class')).includes('fresh'), 'the one still new stays, without its ring: it has been seen');
ok(await row('Two copies').count() === 1, 'and what needs you stays');
ok(state.read.includes('skill:1') && !state.read.includes('conflict:1'), 'the update seen is marked read for every device; what needs you is not');
{
  const lines = row('Model B').locator('.feed-lines > span');
  const tops = await lines.evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().top)));
  ok(await lines.count() === 4 && new Set(tops).size === 4 && await row('Model B').locator('.feed-text').count() === 0, 'a notification of a few facts says them one a line');
  ok(await lines.evaluateAll((els) => els.every((e) => e.scrollWidth <= e.clientWidth + 1)), 'none of them cut');
}
await page.screenshot({ path: `${OUT}/nb-cleared.png` });
await page.locator('.nb-more-btn').tap(); await page.waitForTimeout(200);
ok(await page.locator('.feed-showread').isVisible(), '⋯ offers Show read');
await page.locator('.feed-showread').tap(); await page.waitForTimeout(300);
ok(await row('may do changed').count() === 1, 'which brings it back');
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/home`); await page.waitForTimeout(800);
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/noticeboard`); await page.waitForTimeout(2000);
ok(await row('may do changed').count() === 0 && await row('skill worth').count() === 1, 'coming back: it is still cleared');
ok(errs.length === 0, `no page errors ${errs.join(' | ')}`);
await browser.close();
