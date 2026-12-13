// Menus (4 Dec): every menu item, on a desktop and on a phone (bottom bar and account sheet), opens the top of its
// section, never the last sub-page (the 23 Nov memory is gone). An agent's Brain and Routines carry the
// Chat | Brain | Routines pill.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const hash = () => page.evaluate(() => location.hash);
const nav = async (label) => { await page.locator('.nav-links a', { hasText: label }).first().click(); await page.waitForTimeout(900); };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
// 4 Dec: a menu item always opens the top of its section, never the last sub-page you had open there
// (People took the admin back to the last person he had opened).
const fromTo = [
  ['#/people/ann', 'Household', '#/people'], ['#/settings/look', 'Settings', '#/settings'], ['#/chat/gary', 'Agents', '#/chat'],
  ['#/brain/gary', 'Brain', '#/brain'], ['#/agents/gary/routines/new', 'Routines', '#/agents'], ['#/lists/To%20do', 'Lists', '#/lists'],
];
for (const [sub, label, top] of fromTo) {
  await page.goto(`${BASE}/${sub}`); await page.waitForTimeout(1500);
  await nav(label);
  ok((await hash()) === top, `desktop: ${label} from its own sub-page ${sub} opens ${top} (${await hash()})`);
  await page.goto(`${BASE}/${sub}`); await page.waitForTimeout(1500);
  await nav('Home'); await nav(label);
  ok((await hash()) === top, `desktop: ${label} from Home, after ${sub}, opens ${top}, not the last sub-page (${await hash()})`);
}
// Back still steps through where you were.
await page.goto(`${BASE}/#/people/ann`); await page.waitForTimeout(1500);
await nav('Household');
await page.goBack(); await page.waitForTimeout(900);
ok((await hash()) === '#/people/ann', `desktop: Back after People returns to the person (${await hash()})`);
// the agent's three views, from the brain and from routines
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/brain/gary`); await page.waitForTimeout(1800);
ok(await page.locator('.brain > .agent-bar .agent-menu > summary').isVisible(), 'Brain: the Chat | Brain | Routines pill on a desktop, in the title band');
await page.locator('.brain > .agent-bar .agent-menu > summary').click();
ok((await page.locator('.brain > .agent-bar .agent-menu-list a').allInnerTexts()).map((t) => t.replace(/[↗\s]+$/, '')).join('|') === 'Chat|Brain|Vault|Routines|Activity|Settings', 'Brain: the pill offers Chat, Brain, Vault, Routines, Activity, Settings');
await page.locator('.brain > .agent-bar .agent-menu-list a', { hasText: 'Chat' }).click(); await page.waitForTimeout(900);
ok((await hash()) === '#/chat/gary', `Brain › Chat opens the agent's chat (${await hash()})`);
// The agent pill's Routines opens the one Routines page, filtered to that agent (7 Dec).
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/brain/gary`); await page.waitForTimeout(1800);
await page.locator('.brain > .agent-bar .agent-menu > summary').click(); await page.waitForTimeout(300);
await page.locator('.brain > .agent-bar .agent-menu-list a', { hasText: 'Routines' }).click(); await page.waitForTimeout(1500);
ok((await hash()) === '#/agents?agent=gary' && await page.locator('.rc-whose').evaluate((s) => s.selectedOptions[0].textContent) === "Gary's agent", `Brain › Routines opens Routines filtered to the agent (${await hash()})`);
// Phone: the bottom bar and the account sheet.
const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
const ph = await ctx.newPage();
// The Calendar's start writes today into its address (#/calendar/month/<today>): that is its top page.
const phash = () => ph.evaluate(() => {
  const d = new Date(), today = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  return location.hash.replace(new RegExp(`^#/calendar/\\w+/${today}$`), '#/calendar');
});
for (const [sub, view, top] of [['#/chat/gary', 'chat', '#/chat'], ['#/lists/To%20do', 'lists', '#/lists'], ['#/calendar/list/2026-12-01', 'calendar', '#/calendar']]) {
  await ph.goto(`${BASE}/${sub}`); await ph.waitForTimeout(1800);
  await ph.locator(`.tabbar a[data-view="${view}"]`).tap(); await ph.waitForTimeout(900);
  ok((await phash()) === top, `phone: the ${view} tab from ${sub} opens ${top} (${await phash()})`);
  await ph.goto(`${BASE}/${sub}`); await ph.waitForTimeout(1800);
  await ph.locator('.tabbar a[data-view="home"]').tap(); await ph.waitForTimeout(900);
  await ph.locator(`.tabbar a[data-view="${view}"]`).tap(); await ph.waitForTimeout(900);
  ok((await phash()) === top, `phone: the ${view} tab from Home, after ${sub}, opens ${top} (${await phash()})`);
}
for (const [sub, view, top] of [['#/people/ann', 'people', '#/people'], ['#/settings/look', 'settings', '#/settings'], ['#/agents/gary/routines/new', 'agents', '#/agents']]) {
  await ph.goto(`${BASE}/${sub}`); await ph.waitForTimeout(1800);
  await ph.locator('.tabbar a[data-view="home"]').tap(); await ph.waitForTimeout(900);
  await ph.locator('#acct-btn').tap(); await ph.waitForTimeout(500);
  await ph.locator(`#acct-sheet .sheet-row[data-view="${view}"]`).tap(); await ph.waitForTimeout(900);
  ok((await phash()) === top, `phone: ${view} in the account sheet, after ${sub}, opens ${top} (${await phash()})`);
}
await browser.close();
