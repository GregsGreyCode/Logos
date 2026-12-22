// 13 Dec: a Gmail draft's "Open Gmail" opens the Gmail app on a phone (it always went to Gmail's web page, which on an
// Android phone opened the browser), the same way as Outlook; and the agent's chat link (/mail/open?box=…) is a
// link of Logos's own, opened in place on a phone so Chrome can hand it to the app. A made-up mail service.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const ANDROID = 'Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36';
const IPHONE = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1';
for (const [label, opts] of [
  ['android', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: ANDROID }],
  ['iphone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, userAgent: IPHONE }],
  ['desktop', { viewport: { width: 1280, height: 800 } }]]) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const press = (loc) => (opts.hasTouch ? loc.tap() : loc.click());
  const D = { to: 'pat@example.org', subject: 'Re: Keys', state: 'saved', saved: '2026-12-10T09:00:00Z', text: 'Yes, under the mat.' };
  await page.route('**/api/v2/mail**', async (route) => {
    const path = decodeURIComponent(new URL(route.request().url()).pathname);
    if (/\/mail\/outbox\/k1$/.test(path)) return route.fulfill({ json: { key: 'k1', ...D, to: [D.to], cc: [], bcc: [], version: 'v1', inbox: 'alex@gmail.example', kind: 'gmail', can_send: true, send_in_app: true, outside: [], undo_s: 0 } });
    if (path.endsWith('/mail/outbox')) return route.fulfill({ json: { drafts: [{ key: 'k1', inbox: 'alex@gmail.example', ...D }], send_off: [] } });
    return route.fulfill({ json: { agent: 'gary', agent_name: 'Quill', outlook_ready: true, is_admin: false, signin: null, mailboxes: [
      { id: 'bbbb0001', kind: 'gmail', address: 'alex@gmail.example', exclude: [], health: { synced: '2026-12-10T09:00:00Z', error: null }, drafts: true, can_draft: true, drafts_state: 'on', can_send: true }] } });
  });
  // Settings › Email › Drafts to send: the Gmail draft is listed; opened, it has Open Gmail and no Send.
  await page.goto(`${BASE}/#/settings/email`); await page.waitForSelector('.mail-outbox-row');
  ok(/Re: Keys/.test(await page.locator('.mail-outbox-row').first().innerText()), `${label}: the Gmail draft is in Drafts to send`);
  await page.locator('.mail-card .st-open').first().click(); await page.waitForSelector('.mail-sheet .mail-drafts');
  ok(/every email it writes waits in your Drafts/.test(await page.locator('.mail-sheet .mail-drafts').first().innerText()), `${label}: Reply drafts, in the mailbox's sheet, says every email it writes is saved`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  await press(page.locator('.mail-outbox-row .st-open').first());
  await page.waitForSelector('.mail-draft-open-app'); await page.waitForTimeout(400);
  const open = page.locator('.mail-draft-actions .mail-draft-open-app');
  ok(await page.locator('.mail-draft-send').isHidden() && (await open.innerText()) === 'Open Gmail', `${label}: Open Gmail in place of Send`);
  const href = await open.getAttribute('href');
  const want = label === 'android' ? /^intent:#Intent;action=android\.intent\.action\.MAIN;category=android\.intent\.category\.LAUNCHER;package=com\.google\.android\.gm;S\.browser_fallback_url=https%3A%2F%2Fmail\.google\.com%2Fmail%2F%3Fauthuser%3Dalex%2540gmail\.example%23drafts;end$/
    : label === 'iphone' ? /^googlegmail:\/\/$/ : /^https:\/\/mail\.google\.com\/mail\/\?authuser=alex%40gmail\.example#drafts$/;
  ok(want.test(href), `${label}: Open Gmail goes to ${label === 'desktop' ? 'the web page' : 'the Gmail app'} (${href.slice(0, 70)})`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: nothing wider than the screen`);
  await open.scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${process.argv[2]}/mail-open-app-${label}.png` });
  // The agent's link in the chat: Logos's own address, no ↗; in place on a phone, a new tab on a computer. Any
  // other shape of it stays words.
  const links = await page.evaluate(async () => {
    const { markdown } = await import('/ui/util.js');
    const node = document.createElement('div');
    node.append(...markdown("I've drafted it. It's in the Drafts folder of your Gmail.\n\n[Open Gmail](/mail/open?box=bbbb0001) [Bad](/mail/open?box=../x) [Other](/mail/elsewhere)"));
    return [...node.querySelectorAll('a')].map((a) => ({ href: a.getAttribute('href'), target: a.getAttribute('target'), text: a.textContent, cls: a.className }));
  });
  const mine = links.find((l) => l.cls === 'md-mail-open');
  ok(mine && mine.href === '/mail/open?box=bbbb0001' && mine.text === 'Open Gmail', `${label}: the chat link is a link to Logos (${JSON.stringify(mine)})`);
  ok(mine && (label === 'desktop' ? mine.target === '_blank' : mine.target === null), `${label}: ${label === 'desktop' ? 'a new tab' : 'opened in place'}`);
  ok(!links.some((l) => /x$|elsewhere/.test(l.href || '') && l.cls === 'md-mail-open'), `${label}: only exactly that shape becomes the link`);
  ok(!errs.length, `${label}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
