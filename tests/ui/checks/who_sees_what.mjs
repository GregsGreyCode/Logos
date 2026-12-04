// Settings › Who can see what (4 Dec): what others can see about you, from your own setup (/api/v2/me/visibility, as
// serve.py answers it with the real table of what whoever manages Logos can do, gateway/visibility_facts.py).
// Phone (412) and desktop (1440): in the You group of the list; the intro with More ›; the groups (whoever manages
// Logos can / cannot, People in your household, Agents, What leaves this machine, The Logos machine itself); the
// personalised bits (your household's people, your calendars and with whom, email, voice print, Advisor, alerts); the
// honest server note always in view; ⓘ opens a row's more; linked from Your account and from Permissions; no errors.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const mob of [true, false]) {
  const size = mob ? 'phone' : 'desktop';
  const ctx = await browser.newContext({ viewport: mob ? { width: 412, height: 915 } : { width: 1440, height: 900 }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  // In the list, in the You group.
  await page.goto(`${BASE}/#/settings`);
  await page.waitForSelector('.set-index', { timeout: 10000 }).catch(() => {});
  const inYou = await page.$$eval('.set-index .set-group', (gs) => {
    const you = gs.find((g) => (g.querySelector('.set-group-title') || {}).textContent === 'You');
    return !!you && [...you.querySelectorAll('.set-row')].some((r) => r.getAttribute('href') === '#/settings/privacy');
  });
  ok(inYou, `${size}: "Who can see what" in the You group of Settings`);
  await page.goto(`${BASE}/#/settings/privacy`);
  await page.waitForSelector('.wsw-admin-can', { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(300);
  const heads = await page.$$eval('.settings-body .st-group > h2.st-h', (els) => els.map((e) => e.textContent));
  ok(['Your household’s admin can see', 'Only whoever manages Logos can see', '…and neither can', 'People in your household', 'Agents',
    'What leaves this machine', 'The Logos machine itself'].every((x) => heads.includes(x)), `${size}: the groups (${heads.join(' | ')})`);
  const text = (sel) => page.locator(sel).innerText().catch(() => '');
  // The two roles (docs/roles.md): your household's admin (Béré, here) and whoever manages Logos (you, here).
  const hhCan = await text('.wsw-household-admin-can'), logosCan = await text('.wsw-logos-admin-can');
  ok(/Béré is your household’s admin\. You manage Logos and can see this too/.test(hhCan), `${size}: says who your household's admin is, and that whoever manages Logos is one too`);
  ok(/You manage Logos/.test(logosCan), `${size}: says who manages Logos (you, here)`);
  ok(/Your Claude Advisor spending/.test(hhCan) && /What your agent may do/.test(hhCan), `${size}: the household lines under your household's admin (Advisor on for you)`);
  ok(/Your sign-in and household/.test(logosCan) && !/Your sign-in and household/.test(hhCan), `${size}: inviting and removing people is whoever manages Logos alone`);
  ok(/Your chats with your agent/.test(await text('.wsw-admin-cannot')) && /Your email/.test(await text('.wsw-admin-cannot')), `${size}: what they cannot do`);
  const people = await text('.wsw-people');
  ok(/you and Béré/.test(people), `${size}: your household's people by name`);
  ok(/Football/.test(people) && /Shared with Béré/.test(people) && /Gym/.test(people) && /Only you/.test(people), `${size}: your own calendars and with whom each is shared`);
  ok(/Learning/.test(people), `${size}: your voice print's state`);
  ok(/Email connected/.test(await text('.wsw-agents')), `${size}: your email connected`);
  const leaves = await text('.wsw-leaves');
  ok(/On for you/.test(leaves) && /Private/.test(leaves) && /never a name, a group or a title/.test(leaves), `${size}: Advisor on, private alerts, and that they show no title`);
  const machine = await text('.wsw-machine');
  ok(/can technically read what is stored on it/.test(machine) && /does not encrypt them at rest/.test(machine), `${size}: the honest server note, in view`);
  // ⓘ opens the more (a sheet's place on a phone; the side panel on a desktop).
  const info = page.locator('[data-wsw="agents-others"] .st-info');
  await info.click();
  await page.waitForTimeout(200);
  const shown = mob ? await page.locator('[data-wsw="agents-others"] .st-more').isVisible()
    : /Titles, places and notes/.test(await page.locator('.st-panel, .st-side').first().innerText().catch(() => ''));
  ok(shown, `${size}: ⓘ shows the longer words`);
  await page.screenshot({ path: `${OUT}/who-sees-what-${size}.png`, fullPage: true });
  ok((await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)) <= 0, `${size}: no sideways scrolling`);
  // Linked from Your account and from Permissions.
  await page.goto(`${BASE}/#/settings/account`);
  await page.waitForSelector('.wsw-link', { timeout: 5000 }).catch(() => {});
  ok(await page.locator('.wsw-link a[href="#/settings/privacy"]').count() === 1, `${size}: linked from Your account`);
  await page.goto(`${BASE}/#/settings/permissions`);
  await page.waitForSelector('.st-intro .st-more-btn', { timeout: 10000 }).catch(() => {});
  await page.locator('.st-intro .st-more-btn').first().click().catch(() => {});
  ok(await page.locator('.st-intro a[href="#/settings/privacy"]').count() === 1, `${size}: linked from Permissions (its More ›)`);
  ok(errs.length === 0, `${size}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await ctx.close();
}
await browser.close();
