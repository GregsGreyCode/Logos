// Skills, a screen of its own (5 Dec: "the agent skills page is not great and is hidden in settings, should probably be
// available as its own marketplace icon in the navbar"). #/skills opens on the Store when one is set up (else on In
// your home, with a line on where a store comes from), switched at the top: Store · In your home · Wanted. It is in
// the desktop's side menu, on offer for the phone's bottom bar and in the account panel, for whoever has agents;
// Settings' Skills row opens it, and old #/settings/skills… links land on it. Made-up skills. Honours $PORT, $OUT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  const ctx = await browser.newContext(phone ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  const tap = (l) => (phone ? l.tap() : l.click());
  let store = { set: true, may_add: true, count: 4 };
  await page.route(/\/api\/v2\/skills\/store\?brief=1$/, (r) => r.fulfill({ json: store }));

  // Opens on the store, with the switcher.
  await page.goto(`${BASE}/#/skills`); await page.waitForTimeout(1800);
  const tabs = page.locator('.skills-tabs [role=tab]');
  ok((await tabs.allTextContents()).map((t) => t.replace(/\d+/g, '').trim()).join(',') === 'Store,In your home,Wanted', `${n}: Store, In your home, Wanted along the top`);
  ok((await tabs.first().getAttribute('aria-selected')) === 'true' && await page.locator('.skills-pane .skill-store .store-card').count() === 4, `${n}: it opens on the store, its cards showing`);
  ok(/1/.test(await page.locator('.skills-tab-wanted .skills-tab-n').textContent()), `${n}: Wanted says how many are open`);
  ok(phone ? /Skills/.test(await page.locator('#screen-name').textContent()) : (await page.locator('.skills-screen .page-band h1').textContent()) === 'Skills', `${n}: the screen is called Skills`);
  for (const t of await tabs.all()) { const b = await t.boundingBox(); ok(b.height >= (phone ? 44 : 36), `${n}: a ${phone ? 44 : 36} px switch (${Math.round(b.height)})`); break; }
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: nothing wider than the screen`);
  await page.screenshot({ path: `${OUT}/skills-screen-${n}-store.png`, fullPage: false });

  // In your home: the library and each agent's skills as cards.
  await tap(page.locator('.skills-tab-home')); await page.waitForTimeout(1200);
  ok(page.url().endsWith('#/skills/home') && (await page.locator('.skills-tab-home').getAttribute('aria-selected')) === 'true', `${n}: In your home has its own address`);
  ok(await page.locator('.skills-library .skill-card[data-shared="bin-day-1a2b3c"]').count() === 1 && /Shared by Sam/.test(await page.locator('.skills-library .skill-card').first().textContent()), `${n}: the household's shared skills, as cards`);
  ok(await page.locator('.skills-agent .skill-card[data-skill]').count() >= 2, `${n}: and each agent's own`);
  await page.screenshot({ path: `${OUT}/skills-screen-${n}-home.png`, fullPage: false });
  // 7 Dec: a section's explanation is behind its ⓘ, and every card is the same size with its description whole.
  {
    const home = page.locator('.skills-home');
    ok(!/Every agent here looks in these/.test(await home.innerText()), `${n}: a section's explanation is folded away`);
    await home.locator('.skills-library .st-info').click();
    ok(/Every agent here looks in these before writing a skill of its own/.test(await home.innerText()), `${n}: its ⓘ opens it`);
    await home.locator('.skills-library .st-info').click();
    const cards = await home.locator('.skill-card').evaluateAll((els) => els.map((e) => {
      const a = e.querySelector('.store-card-about');
      return { h: Math.round(e.getBoundingClientRect().height), cut: a.scrollHeight > a.clientHeight + 1, len: a.textContent.length };
    }));
    ok(cards.length >= 2 && new Set(cards.map((c) => c.h)).size === 1, `${n}: every skill card is the same height (${cards.map((c) => c.h).join(', ')})`);
    ok(cards.every((c) => !c.cut && c.len <= 70), `${n}: no description is cut, each 70 characters at most`);
  }
  await tap(page.locator('.skills-agent .skill-card[data-skill$="~plant-care"]').first()); await page.waitForTimeout(1200);
  ok(/#\/skills\/[^/]+(~|%7E)plant-care$/.test(page.url()) && /Plant care/.test(await page.locator('.skill-one .skill-name').textContent()), `${n}: a card opens the skill's own page`);
  if (phone) ok(await page.locator('.topbar .topbar-back[href="#/skills/home"]').isVisible(), `${n}: its back arrow goes to In your home`);
  else ok(await page.locator('.skills-back[href="#/skills/home"]').isVisible(), `${n}: a link back to In your home`);

  // Wanted.
  await page.goto(`${BASE}/#/skills/wanted`); await page.waitForTimeout(1200);
  ok(await page.locator('.skills-wanted .skill-wanted').count() === 1, `${n}: Wanted lists the open requests`);
  await tap(page.locator('.skill-wanted .st-open').first()); await page.waitForTimeout(1000);
  ok(/#\/skills\/wanted(~|%7E)/.test(page.url()), `${n}: a request opens its own page`);
  if (phone) ok(await page.locator('.topbar .topbar-back[href="#/skills/wanted"]').isVisible(), `${n}: back to Wanted`);

  // A store skill's page goes back to the store.
  await page.goto(`${BASE}/#/skills/store`); await page.waitForTimeout(1200);
  ok((await page.locator('.skills-tab-store').getAttribute('aria-selected')) === 'true', `${n}: #/skills/store opens the store`);

  // Old links.
  await page.goto(`${BASE}/#/settings/skills`); await page.waitForTimeout(1200);
  ok(page.url().endsWith('#/skills') && await page.locator('.skills-tabs').count() === 1, `${n}: an old Settings › Skills link lands on the screen`);
  await page.goto(`${BASE}/#/settings/skills/wanted~a1b2c3d4e5`); await page.waitForTimeout(1200);
  ok(page.url().endsWith('#/skills/wanted~a1b2c3d4e5') && await page.locator('.wanted-one').count() === 1, `${n}: and an old link to one request lands on it`);

  // Settings' Skills row opens it.
  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1500);
  const row = page.locator('a.set-skills');
  ok(await row.count() === 1 && (await row.getAttribute('href')) === '#/skills', `${n}: Settings' Skills row opens the screen`);

  // The menus.
  if (phone) {
    await tap(page.locator('#acct-btn')); await page.waitForTimeout(400);
    const r = page.locator('#acct-sheet .sheet-row[data-view="skills"]');
    ok(await r.isVisible() && /Skills/.test(await r.textContent()) && await r.locator('svg').count() === 1, `${n}: Skills in the account panel, with its icon`);
    await tap(r); await page.waitForTimeout(1200);
    ok(page.url().endsWith('#/skills'), `${n}: and it opens the screen`);
    ok((await page.locator('#acct-btn').getAttribute('aria-current')) === 'page', `${n}: your initial lights up on it`);
    // Put on the bar: it shows there, lit.
    await page.evaluate(() => { localStorage.setItem('logos-phone-tabs', JSON.stringify(['home', 'chat', 'skills'])); });
    await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const j = await res.json(); j.prefs = { ...(j.prefs || {}), phone_tabs: ['home', 'chat', 'skills'] }; r.fulfill({ json: j }); });
    await page.reload(); await page.waitForTimeout(1800);
    const tab = page.locator('.tabbar a[data-view="skills"]');
    ok(await tab.isVisible() && (await tab.getAttribute('aria-current')) === 'page', `${n}: on the bottom bar when chosen, lit on its screen`);
    ok(!(await page.locator('#acct-sheet .sheet-row[data-view="skills"]').evaluate((e) => !e.hidden)), `${n}: then not twice (not in the panel)`);
    await page.screenshot({ path: `${OUT}/skills-screen-phone-bar.png` });
  } else {
    const link = page.locator('.nav-links a[data-view="skills"]');
    ok(await link.isVisible() && (await link.textContent()).trim() === 'Skills' && await link.locator('svg').count() === 1, `${n}: Skills in the side menu, with its icon`);
    await link.click(); await page.waitForTimeout(1200);
    ok((await link.getAttribute('aria-current')) === 'page', `${n}: lit on its screen`);
    // A side menu chosen before Skills came gets it once, at its end.
    await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const j = await res.json(); j.prefs = { ...(j.prefs || {}), side_nav: ['chat', 'calendar'] }; r.fulfill({ json: j }); });
    await page.reload(); await page.waitForTimeout(1800);
    const order = await page.$$eval('.nav-links > a[data-view]:not([hidden])', (as) => as.map((a) => a.dataset.view));
    ok(order.slice(0, 4).join(',') === 'home,chat,calendar,skills', `${n}: an older side menu gets Skills once (${order.join(',')})`);
  }

  // No store: what's in your home first, with a line on where a store comes from.
  store = { set: false, may_add: true };
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(300);
  await page.goto(`${BASE}/#/skills`); await page.waitForTimeout(1500);
  ok((await tabs.allTextContents()).map((t) => t.replace(/\d+/g, '').trim()).join(',') === 'In your home,Wanted', `${n}: no store set up: no Store tab`);
  ok((await page.locator('.skills-tab-home').getAttribute('aria-selected')) === 'true' && /No skill store yet/.test(await page.locator('.skills-no-store').textContent()), `${n}: it opens on In your home, with a line on where a store comes from`);
  ok(errs.length === 0, `${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await ctx.close();
}

// No agents: no Skills anywhere in the menus.
{
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  await page.route('**/api/v2/agents', (r) => r.fulfill({ json: { agents: [], others: [] } }));
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(1500);
  ok(!(await page.locator('.nav-links a[data-view="skills"]').isVisible()), 'desktop: no agents, no Skills in the side menu');
  await page.setViewportSize({ width: 390, height: 844 });
  await page.locator('#acct-btn').click(); await page.waitForTimeout(300);
  ok(!(await page.locator('#acct-sheet .sheet-row[data-view="skills"]').isVisible()), 'phone: nor in the account panel');
  await ctx.close();
}
await browser.close();
