// 16 Dec: Logos suggests sharing a skill an agent keeps using. One item in Notifications ("Gary's agent has used its skill
// "plant-care" 5 times"), an update, with Share with the household (opens the skill's page and starts Share there: the check,
// then the exact text; nothing is shared in one tap) and Not now (gone for good). Made-up names only. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const now = Date.now() / 1000;
const PLANT = '---\nname: plant-care\ndescription: Water the plants on the right days.\n---\n\n1. Ask which plants.\n2. Water weekly.\n';

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  const page = await browser.newPage(phone ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const tap = (l) => (phone ? l.tap() : l.click());
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  const sent = { dismiss: [], check: [], share: [] };
  let gone = false;
  await page.route('**/api/v2/notifications', async (route) => { const r = await route.fetch(); const d = await r.json();
    if (!gone) d.items.unshift({ id: 'skillshare:gary:plant-care', kind: 'skill_share', type: 'update', ts: now - 60, agent: 'gary',
      title: 'Gary’s agent has used its skill “plant-care” 5 times', go: 'Share with the household',
      link: '#/skills/gary~plant-care?share=1', dismiss: { agent: 'gary', name: 'plant-care' } });
    await route.fulfill({ json: d }); });
  await page.route('**/api/v2/skills/share-offers/dismiss', (r) => { sent.dismiss.push(JSON.parse(r.request().postData())); gone = true; return r.fulfill({ json: { ok: true } }); });
  await page.route('**/api/v2/skills/text?*', (r) => r.fulfill({ json: { agent: 'gary', name: 'plant-care', text: PLANT, files: [] } }));
  await page.route('**/api/v2/skills/check', (r) => { sent.check.push(JSON.parse(r.request().postData())); return r.fulfill({ json: { ok: true, problems: [], text: PLANT } }); });
  await page.route('**/api/v2/skills/share', (r) => { sent.share.push(JSON.parse(r.request().postData())); return r.fulfill({ json: { ok: true, id: 'plant-care-0a0b0c', version: 1, unchanged: false } }); });

  // The item shows, as an update (not under Needs you), with both actions.
  await page.goto(`${BASE}/#/noticeboard`); await page.waitForTimeout(2200);
  const item = page.locator('.feed-item.kind-skill_share');
  ok(await item.count() === 1 && /used its skill .plant-care. 5 times/.test(await item.textContent()), `${n}: the suggestion shows in Notifications`);
  ok(await item.evaluate((e) => e.classList.contains('type-update')) && await page.locator('section[aria-label="Needs you"] .kind-skill_share').count() === 0, `${n}: it is an update, not under Needs you`);
  ok(await item.locator('a.feed-go', { hasText: 'Share with the household' }).count() === 1 && await item.locator('button', { hasText: 'Not now' }).count() === 1, `${n}: Share with the household and Not now`);
  ok(!/\bthe agent\b.*never/i.test(await item.textContent()) && (await item.innerText()).length < 160, `${n}: no explanatory paragraph`);

  // Not now: gone for good.
  await item.click();
  await tap(item.locator('button', { hasText: 'Not now' })); await page.waitForTimeout(1500);
  ok(sent.dismiss.length === 1 && sent.dismiss[0].agent === 'gary' && sent.dismiss[0].name === 'plant-care', `${n}: Not now tells the server which skill`);
  ok(await page.locator('.feed-item.kind-skill_share').count() === 0, `${n}: and it is gone from the feed`);
  await page.reload(); await page.waitForTimeout(1800);
  ok(await page.locator('.feed-item.kind-skill_share').count() === 0, `${n}: it stays gone`);

  // Share with the household: the skill's own page, Share started, nothing shared yet.
  gone = false;
  await page.goto(`${BASE}/#/noticeboard`); await page.waitForTimeout(1800);
  await page.locator('.feed-item.kind-skill_share').click();
  await tap(page.locator('.feed-item.kind-skill_share a.feed-go')); await page.waitForTimeout(1800);
  ok(/#\/skills\/gary(~|%7E)plant-care/.test(page.url()) && /Plant care/.test(await page.locator('.skill-one .skill-name').textContent()), `${n}: it opens that skill's own page`);
  ok(!/share=1/.test(page.url()), `${n}: the address loses ?share=1, so a reload does not start it again`);
  ok(sent.check.length === 1 && sent.check[0].agent === 'gary' && sent.check[0].name === 'plant-care', `${n}: the privacy check ran`);
  ok(await page.locator('.skill-passed').count() === 1 && /Plant care|Ask which plants/.test(await page.locator('.skill-final').textContent()), `${n}: the exact text to share is shown`);
  ok(sent.share.length === 0 && await page.locator('.skill-confirm').count() === 1, `${n}: nothing is shared until Share is pressed there`);
  await tap(page.locator('.skill-confirm')); await page.waitForTimeout(1000);
  ok(sent.share.length === 1 && sent.share[0].text === PLANT, `${n}: that exact text is what goes in`);
  ok(errs.length === 0, `${n}: no page errors ${errs.join('; ')}`);
  await page.close();
}
await browser.close();
