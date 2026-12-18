// The household agent renamed (4 Dec: the household calls it by the name it was given in Agents › Settings, never a
// fixed "Home"). The cookie fake_hh_name=Nova makes serve.py answer as the real server does once the agent registry
// has the new display name (and fake-mx.js gives its Matrix account that name). Each screen that names it then says
// "Nova", and none calls it "Home" or "Household agent": Who can see what (the column's title, the picker),
// the chat's group panel, Settings › Speaker (the button's Hold), Settings › Permissions (the agents across),
// Settings › Your voice (what a guest gets), Settings › Notifications (What an alert shows).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const PORT = process.env.PORT || 8779, BASE = `http://127.0.0.1:${PORT}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const NAME = 'Nova';
// "Home" as a name: not the Home screen (the menu's Home, "on Home", "Home network", "Home Assistant").
const stray = (t) => (t.match(/(?<!on |your )\bHome\b(?! (network|Assistant|screen))/g) || []).length + (t.match(/Household agent/g) || []).length;

for (const [tag, opts] of [['desktop', { viewport: { width: 1440, height: 900 } }],
  ['phone', { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }]]) {
  const ctx = await browser.newContext(opts);
  await ctx.addCookies([{ name: 'fake_hh_name', value: NAME, url: BASE }]);
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const open = async (hash, wait = 2500) => { await page.goto("about:blank"); await page.goto(`${BASE}/${hash}`); await page.waitForTimeout(wait); };
  const main = () => page.locator('main, #app').first().innerText().catch(() => '');
  // The name is asked for and filled in after the page is drawn: waited for where it is expected (11 Dec: on CI's
  // slower machine the fixed wait alone ran out on one page or another), then the page is read as before.
  const named = (sel, text = NAME) => page.waitForFunction(([q, t]) => [...document.querySelectorAll(q)].some((e) => (e.textContent || '').includes(t)), [sel, text], { timeout: 15000 }).catch(() => {});

  // Who can see what: the column (desktop) or the picker (phone) is the agent's name.
  await open(`#/settings/privacy`, 2500);
  await named(tag === 'desktop' ? '.wsw-grid thead th[data-col="home"] .wsw-col-title' : '.wsw-pick');
  if (tag === 'desktop') {
    const title = await page.locator('.wsw-grid thead th[data-col="home"] .wsw-col-title').textContent().catch(() => '');
    ok(title === NAME, `${tag}: Who can see what: the column is titled ${NAME} (${title})`);
    const grid = await page.locator('.wsw-grid').innerText().catch(() => '');
    ok(stray(grid) === 0, `${tag}: Who can see what: no "Home" or "Household agent" for it in the table`);
    await page.locator('.wsw-grid tr[data-row="calendar"] .wsw-rowbtn').click(); await page.waitForTimeout(300);
    const opened = await page.locator('.wsw-grid tr[data-row="calendar"] + tr .wsw-detail').innerText().catch(() => '');
    ok(opened.includes(`${NAME} reads your own calendar in full`) && stray(opened) === 0, `${tag}: and its sentences name it (${opened.slice(0, 80)}…)`);
  } else {
    const picks = await page.$$eval('.wsw-pick', (bs) => bs.map((b) => b.textContent));
    ok(picks.includes(NAME) && !picks.includes('Home'), `${tag}: Who can see what: the picker says ${NAME} (${picks.join(' · ')})`);
    await page.locator('.wsw-pick', { hasText: new RegExp(`^${NAME}$`) }).tap(); await page.waitForTimeout(300);
    const list = await page.locator('.wsw-list').innerText().catch(() => '');
    ok(stray(list) === 0, `${tag}: and what it sees, without "Home" for it`);
  }
  await page.screenshot({ path: `${process.argv[2]}/hh-name-who-${tag}.png` });

  // The chat's group panel: its members by name.
  await open(`#/chat/household/group/${encodeURIComponent('!group:test')}`, 2500);
  if (tag === 'desktop') { await page.locator('#rooms-rail .rail-acts details.agent-menu > summary').click(); await page.locator('.rail-acts .agent-menu-members').click(); }   // Members is in the group's ⋯ on its row (13 Dec)
  else await page.locator('.chat-head .conv-btn').first().click();
  await page.waitForTimeout(700);
  const side = await page.locator('#chat-side').innerText().catch(() => '');
  ok(side.includes(NAME) && stray(side) === 0, `${tag}: the group's panel lists ${NAME}, never "Household agent"`);

  // Settings › Speaker: the button's Hold talks to it by name.
  await open(`#/settings/speaker`, 2500);
  await named('.speaker-button-hold', `Talk to ${NAME}`);
  const holdRow = page.locator('.speaker-button-hold');            // a phone: the chosen value; a desktop: a dropdown
  const hold = tag === 'phone' ? await holdRow.locator('.st-pick-value').textContent().catch(() => '')
    : await holdRow.locator('select option:checked').textContent().catch(() => '');
  ok(hold === `Talk to ${NAME}`, `${tag}: Speaker: Hold says "Talk to ${NAME}" (${hold})`);

  // Settings › Permissions: the agents across.
  await open(`#/settings/permissions`, 2500);
  await named('main, #app');
  const perm = await main();
  ok(perm.includes(NAME) && !/Household agent/.test(perm), `${tag}: Permissions names it ${NAME}`);

  // Settings › Your voice › How it works: what a guest gets, from it, by name.
  await open(`#/settings/voice`, 2500);
  await page.getByRole('button', { name: 'How it works ›' }).click();
  await named('.vp-how-text', `${NAME} answers anyone`);
  const guest = (await page.locator('.vp-how-text').allTextContents()).join(' ');
  ok(guest.includes(`${NAME} answers anyone`) && guest.includes('treated as a guest') && stray(guest) === 0, `${tag}: Your voice: a guest is answered by ${NAME}`);

  // Settings › Notifications › What an alert shows: the example alert is from it.
  await open(`#/settings/notifications`, 2000);
  await named('.notify-privacy', `${NAME} · The green bin`);
  const alert = await page.locator('.notify-privacy').textContent().catch(() => '');
  ok(alert.includes(`${NAME} · The green bin`) && stray(alert) === 0, `${tag}: Notifications: the example alert says "${NAME} · …"`);

  ok(errs.length === 0, `${tag}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
