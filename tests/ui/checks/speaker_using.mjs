// Settings › Speaker › Using the speaker (gateway/ui/speaker-using.js): for everyone, not only admins. Groups with the
// ring's states (each a picture and its words), what to say, when it stays quiet, the TV, the button and privacy;
// reached from Settings › Speaker and from the guide; fits a phone; back goes to Speaker.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  for (const scheme of ['light', 'dark']) {
    const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob, colorScheme: scheme });
    const page = await ctx.newPage();
    const errs = []; page.on('pageerror', (e) => errs.push(e.message));
    const tag = `${n} ${scheme}`;
    // A member, not an admin; two agents with their own colours.
    await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const j = await res.json(); r.fulfill({ json: { ...j, role: 'user', admins: ['Gary'] } }); });
    await page.route('**/api/v2/speaker', async (r) => { const res = await r.fetch(); const j = await res.json(); r.fulfill({ json: { ...j, agents: [{ ...j.agents[0], name: 'juno', speaks: true, shared: false }, { ...j.agents[0], name: 'sam', speaks: true, shared: false }] } }); });

    // The way in from Settings › Speaker
    await page.goto(`${BASE}/#/settings/speaker`); await page.waitForTimeout(2200);
    const link = page.locator('.speaker-using-open');
    ok(await link.count() === 1 && await link.isVisible(), `${tag}: a member sees "Using the speaker" on Settings › Speaker`);
    ok(await page.locator('.speaker-tests-link').count() === 0, `${tag}: and not the admin's Tests`);
    const order = await page.evaluate(() => { const a = document.querySelector('.speaker-using-link'); const b = document.querySelector('.speaker-button, [aria-label="The speaker’s button"]'); return !!a && !!b && !!(b.compareDocumentPosition(a) & Node.DOCUMENT_POSITION_FOLLOWING); });
    ok(order, `${tag}: after the speaker's button`);
    await link.locator('a').click(); await page.waitForTimeout(1500);
    ok(page.url().endsWith('#/settings/speaker/using'), `${tag}: it opens the page (${page.url()})`);

    const groups = await page.locator('.speaker-using-page .st-h').allTextContents();
    ok(JSON.stringify(groups) === JSON.stringify(['What the ring shows', 'What to say', 'When it stays quiet', 'With the TV on', 'The button', 'Privacy']), `${tag}: the groups (${groups})`);
    const rows = page.locator('.speaker-using-state');
    const count = await rows.count();
    ok(count === 10, `${tag}: ten ring states (${count})`);
    let each = true;
    for (let i = 0; i < count; i++) {
      const r = rows.nth(i);
      const svg = r.locator('svg.speaker-using-ring');
      each = each && await svg.count() === 1 && await svg.getAttribute('aria-hidden') === 'true' && await svg.locator('circle').count() === 13
        && (await r.locator('.st-title').textContent()).trim().length > 0 && (await r.locator('.st-short').textContent()).trim().length > 0;
    }
    ok(each, `${tag}: each ring row has a picture (12 dots on a disc) and its words`);
    await page.evaluate((t) => { const d = document.documentElement; d.dataset.theme = t; d.dataset.mode = t; }, scheme); await page.waitForTimeout(200);
    ok(await page.locator('.speaker-using-page .su-q-off').count() === 1 && await page.locator('.speaker-using-page .su-b-press').count() === 1, `${tag}: quiet and button rows are there`);
    const sw = await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1 && [...document.querySelectorAll('.speaker-using-page .st-row')].every((r) => r.getBoundingClientRect().right <= innerWidth + 0.5));
    ok(sw, `${tag}: no sideways overflow`);
    ok(await page.evaluate(() => document.querySelector('.speaker-using-page').style.getPropertyValue('--ring-agent').includes('--agent-juno')), `${tag}: the pictures take your agent's colour`);
    await page.screenshot({ path: `${OUT}/speaker-using-${n}-${scheme}.png`, fullPage: true });

    // Links out to the other settings pages, and back
    ok(await page.locator('.speaker-using-page .su-p-voice a').getAttribute('href') === '#/settings/voice', `${tag}: Your voice`);
    ok(await page.locator('.speaker-using-page .su-b-open a').getAttribute('href') === '#/settings/speaker', `${tag}: Speaker`);
    if (mob) {
      await page.getByRole('link', { name: /Speaker/ }).first().click().catch(() => {});
    } else {
      await page.goBack();
    }
    await page.waitForTimeout(1200);
    ok(page.url().endsWith('#/settings/speaker'), `${tag}: back goes to Speaker (${page.url()})`);

    // From the guide
    await page.goto(`${BASE}/#/settings/speaker/guide`); await page.waitForTimeout(1500);
    const g = page.locator('.speaker-guide-using');
    ok(await g.count() === 1 && await g.locator('a').getAttribute('href') === '#/settings/speaker/using', `${tag}: the guide links to it`);
    ok(errs.length === 0, `${tag}: no page errors ${errs.join(' | ')}`);
    await ctx.close();
  }
}
await browser.close();
