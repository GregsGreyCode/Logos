// Skills › Wanted (5 Dec): what an agent was asked for and had no tool and no skill for, noted with its
// skills_library_want tool (gateway/skills_wanted.py). A part of the Skills screen of its own, its tab saying how many
// are open, one line each: the need, which agent, how many times and when; "Nothing wanted" when there is none. A line opens its own page: the
// agent, when it was asked, the agent's reason (its own people only), and Done / Dismiss for who may settle it
// (Dismiss asks first). The Settings row says how many are wanted. Made-up requests. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const now = Math.floor(Date.now() / 1000);
const LIST = {
  admin: true,
  agents: [{ name: 'alex', display_name: "Alex's agent", yours: true, shared_agent: false },
    { name: 'sam', display_name: "Sam's agent", yours: false, shared_agent: false }],
  skills: [{ agent: 'alex', name: 'bin-day', description: 'Work out which bin goes out this week.', made: now - 9 * 86400, made_by: 'agent', made_from: 1, changed: 0, changes: 0, used: 0, loads: 0, files: 0, readable: true, shared_id: '', library_id: '' }],
  unreadable: [], library: [],
};
const LONG = 'Read the numbers off a photo of the gas meter and keep a monthly record of them in a spreadsheet for the household';
const WANTED = () => [
  { id: 'a1b2c3d4e5', agent: 'alex', agent_name: "Alex's agent", what: LONG, why: 'Nothing I have reads numbers off a picture, and the library had no skill for meters.', first_at: now - 3 * 86400, last_at: now - 3600, count: 3, again: false, may_settle: true },
  { id: 'b2c3d4e5f6', agent: 'sam', agent_name: "Sam's agent", what: 'Book a table at a restaurant', why: '', first_at: now - 86400, last_at: now - 86400, count: 1, again: true, may_settle: false },
];

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  const page = await browser.newPage(phone ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const tap = (l) => (phone ? l.tap() : l.click());
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  let wanted = WANTED();
  const sent = [];
  await page.route('**/api/v2/skills?brief=1', (r) => r.fulfill({ json: { library: 0 } }));
  await page.route('**/api/v2/skills', (r) => r.fulfill({ json: LIST }));
  await page.route('**/api/v2/skills/store?brief=1', (r) => r.fulfill({ json: { set: false, may_add: true } }));
  await page.route('**/api/v2/skills/wanted?brief=1', (r) => r.fulfill({ json: { open: wanted.length } }));
  await page.route('**/api/v2/skills/wanted', (r) => r.fulfill({ json: { wanted } }));
  await page.route('**/api/v2/skills/wanted/*/*', (r) => {
    const [, id, how] = /wanted\/([^/]+)\/(\w+)$/.exec(r.request().url());
    sent.push({ id, how, method: r.request().method() });
    wanted = wanted.filter((w) => w.id !== id);
    return r.fulfill({ json: { ok: true } });
  });

  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1800);
  const row = page.locator('a.set-row[href="#/skills"]');
  ok(/2 wanted/.test(await row.locator('.set-value').textContent()), `${n}: the Skills row in Settings says how many are wanted ("${(await row.locator('.set-value').textContent()).trim()}")`);
  await tap(row); await page.waitForTimeout(1200);
  const tab = page.locator('.skills-tab-wanted');
  ok(/Wanted\s*2/.test(await tab.textContent()), `${n}: the Wanted tab on the Skills screen says how many`);
  await tap(tab); await page.waitForTimeout(1000);
  ok(page.url().endsWith('#/skills/wanted'), `${n}: Wanted has its own address`);
  const sec = page.locator('.skills-wanted');
  ok(await sec.count() === 1 && (await sec.locator('h2').textContent()).trim() === 'Wanted', `${n}: the Wanted list`);
  ok(/had no skill for/.test(await sec.locator('.st-hnote').textContent()), `${n}: one line says what it is`);
  ok(await sec.locator('.skill-wanted').count() === 2, `${n}: one line per request`);
  const first = sec.locator('[data-wanted="a1b2c3d4e5"]');
  const t1 = await first.textContent();
  ok(/Read the numbers off a photo/.test(t1) && /Alex's agent · 3×, last /.test(t1), `${n}: the need, which agent, how many times and when last`);
  ok(/Sam's agent · .+ · asked again/.test(await sec.locator('[data-wanted="b2c3d4e5f6"]').textContent()), `${n}: one asked once: when; and that it came up again after being marked done`);
  const box = await first.boundingBox();
  ok(box && box.height >= 44 && box.height <= 90, `${n}: a line is a 44 px target and stays one line of title (${Math.round(box.height)} px)`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${n}: no sideways scroll, a long need is cut on its line`);
  await page.screenshot({ path: `${OUT}/skills-wanted-${n}.png`, fullPage: phone });

  // One request: everything about it, and its actions.
  await tap(first.locator('.st-open')); await page.waitForTimeout(1000);
  ok(/#\/skills\/wanted(~|%7E)a1b2c3d4e5$/.test(page.url()), `${n}: a line opens the request's own page`);
  const one = page.locator('.wanted-one');
  ok((await one.locator('.wanted-what').textContent()).trim() === LONG, `${n}: the whole need, not cut`);
  ok(/Alex's agent/.test(await one.locator('.wanted-agent').textContent()) && /3×, first .+, last /.test(await one.locator('.wanted-asked').textContent()), `${n}: which agent, how many times, first and last`);
  ok(/Nothing I have reads numbers/.test(await one.locator('.wanted-why').textContent()), `${n}: the agent's reason, for its own people`);
  ok(/Nothing was fetched or changed/.test(await one.locator('.wanted-note').textContent()), `${n}: it says nothing was fetched`);
  ok(await one.locator('.wanted-done').isVisible() && await one.locator('.wanted-dismiss').isVisible(), `${n}: Done and Dismiss`);
  const wb = await one.locator('.wanted-what').boundingBox();
  ok(wb && wb.x >= 0 && wb.x + wb.width <= (phone ? 390 : 1440) + 1 && await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${n}: the long need wraps inside the page`);
  if (phone) {
    ok(await page.locator('.topbar .topbar-back[href="#/skills/wanted"]').isVisible() && /Wanted/.test(await page.locator('#screen-name').textContent()), `${n}: back goes to Wanted; the top bar says Wanted`);
    const b = await one.locator('.wanted-dismiss').boundingBox();
    ok(b && b.height >= 36, `${n}: Dismiss is a 36 px target (${Math.round(b.height)} px)`);
  } else ok(await page.locator('.skills-back[href="#/skills/wanted"]').isVisible(), `${n}: a link back to Wanted`);
  await page.screenshot({ path: `${OUT}/skills-wanted-one-${n}.png`, fullPage: phone });
  await tap(one.locator('.wanted-dismiss')); await page.waitForTimeout(400);
  ok(/Dismiss this request\?/.test(await page.locator('.ask-panel').textContent()) && sent.length === 0, `${n}: Dismiss asks first`);
  await page.locator('.ask-panel button[type=submit]').click(); await page.waitForTimeout(1000);
  ok(sent.length === 1 && sent[0].id === 'a1b2c3d4e5' && sent[0].how === 'dismiss' && sent[0].method === 'POST', `${n}: then sends it`);
  ok(page.url().endsWith('#/skills/wanted') && await page.locator('.skills-wanted .skill-wanted').count() === 1, `${n}: and goes back to Wanted, the request gone`);
  ok(/Wanted\s*1/.test(await page.locator('.skills-tab-wanted').textContent()), `${n}: its tab counts one fewer`);

  // Another person's agent: the line only, nothing to settle.
  await tap(page.locator('[data-wanted="b2c3d4e5f6"] .st-open')); await page.waitForTimeout(1000);
  ok(await page.locator('.wanted-one .wanted-why').count() === 0 && await page.locator('.wanted-one .wanted-done, .wanted-one .wanted-dismiss').count() === 0,
    `${n}: someone who may not settle it sees no reason and no buttons`);
  ok(/came up again after it was marked done/.test(await page.locator('.wanted-one .wanted-again').textContent()), `${n}: asked again is explained`);

  // Done needs no question; with none left the section is not drawn.
  wanted = WANTED().slice(0, 1);
  await page.goto(`${BASE}/#/skills/wanted~a1b2c3d4e5`); await page.waitForTimeout(1200);
  await tap(page.locator('.wanted-done')); await page.waitForTimeout(1000);
  ok(sent.at(-1).how === 'done' && page.url().endsWith('#/skills/wanted'), `${n}: Done sends at once and goes back`);
  ok(await page.locator('.skills-wanted').count() === 0 && /Nothing wanted/.test(await page.locator('.skills-pane').textContent())
    && await page.locator('.skills-tab-wanted .skills-tab-n').count() === 0, `${n}: with nothing wanted it says so, and its tab has no number`);
  await page.goto(`${BASE}/#/skills/wanted~gone000000`); await page.waitForTimeout(1000);
  ok(/not open any more/.test(await page.locator('.wanted-one').textContent()), `${n}: a request that is gone says so`);
  ok(errs.length === 0, `${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await page.close();
}
await browser.close();
