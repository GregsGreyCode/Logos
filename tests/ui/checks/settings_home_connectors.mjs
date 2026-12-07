// Settings › Home connectors (7 Dec; gateway/home_connectors.py, gateway/ui/home-connectors.js): for whoever manages
// Logos. Whether Jellyseerr and the Docmost spaces are set up, the latest requests (the title, the agent, who it says
// asked), each agent's Docmost spaces with Take away (asked first, then gone at once), and what the page says when
// nothing is set up or a config is wrong. At a phone and a desktop size.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const deletes = [];
  page.on('request', (r) => { if (r.method() === 'DELETE') deletes.push(new URL(r.url()).pathname); });
  await page.goto(`${BASE}/api/v2/homelab/connectors?reset=1`);

  // The Settings list: its row, with what it says now
  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1800);
  const link = page.locator('.set-row[href="#/settings/connectors"]');
  ok(await link.count() === 1, `${n}: Settings lists Home connectors`);
  ok(/Both set up/.test(await link.innerText()), `${n}: its row says "Both set up" (${(await link.innerText()).replace(/\n/g, ' | ')})`);

  await page.goto(`${BASE}/#/settings/connectors`); await page.waitForTimeout(1800);
  const body = page.locator('.settings-body');
  const jelly = await page.locator('section.hc-jellyseerr').innerText();
  ok(/Set up\. Agents can search, and request films and series\./.test(jelly), `${n}: Jellyseerr is set up, in plain words`);
  ok(/Requests need no approval\. At most 10 a day for each agent/.test(jelly), `${n}: no approval, and the limit, stay in view`);
  ok(/Household agent today/.test(jelly) && /1 of 10 requests/.test(jelly), `${n}: how many the agent made today`);
  const recent = await page.locator('section.hc-recent').innerText();
  ok(/The Made-up Film \(2021\)/.test(recent) && /Household agent, for Bela \(as it says\)/.test(recent), `${n}: a request: its title, the agent, who it says asked`);
  ok(await page.locator('.hc-request').count() === 3, `${n}: the three requests are listed`);
  ok(/Béla's agent, for bela ·/.test(recent) && !/for bela \(as it says\)/.test(recent), `${n}: a person's own agent: its person, not a claim`);
  // Each agent that has the connectors: a person's own agents too
  ok(await page.locator('section.hc-agent').count() === 3, `${n}: a group for each agent that has them`);
  const bela = page.locator('section.hc-agent[data-agent="bela"]');
  ok(/Recipes/.test(await bela.innerText()) && /Approved by bela/.test(await bela.innerText()), `${n}: a person's agent's space, approved by its person`);
  const mine = page.locator('section.hc-agent[data-agent="gary"]');
  ok(/Lowered to Read in Settings › Permissions/.test(await mine.innerText()) && /No spaces/.test(await mine.innerText()), `${n}: an agent lowered in Permissions says so`);
  ok(/Béla's agent today/.test(jelly) && /Gary's agent today/.test(jelly), `${n}: each agent's requests today`);
  const dm = await page.locator('section.hc-docmost').innerText();
  ok(/On offer: House notes, Holiday plans, Recipes\./.test(dm) && /until you approve a space for one\. Read only\./.test(dm), `${n}: the Docmost spaces on offer, and that each needs approving`);
  const agent = page.locator('section.hc-agent[data-agent="household"]');
  ok(await agent.locator('.hc-space').count() === 2, `${n}: the agent's two spaces`);
  ok(/Asked for Recipes: answer in Notifications\./.test(await agent.innerText()), `${n}: a space it asked for is answered in Notifications`);
  ok(/Approved by gary/.test(await agent.locator('.hc-space[data-space="s-plans"]').innerText()), `${n}: who approved a space`);
  const all = await body.innerText();
  ok(!/192\.|https?:\/\/|api key/i.test(all), `${n}: no address and no key on the page`);
  const box = await body.boundingBox();
  ok(box && box.width <= w, `${n}: it fits the screen (${box && Math.round(box.width)})`);
  await page.screenshot({ path: `${OUT}/settings-home-connectors-${n}.png`, fullPage: !mob });

  // Take away: asked first; Cancel changes nothing; then it is gone
  const take = agent.locator('.hc-space[data-space="s-plans"] button');
  ok(await take.getAttribute('aria-label') === 'Take Holiday plans away from Household agent', `${n}: the button says what it takes from whom`);
  await take.click(); await page.waitForTimeout(400);
  ok(/can no longer read the Docmost space Holiday plans, at once/.test(await page.locator('.ask-layer').innerText()), `${n}: Take away asks first`);
  await page.locator('.ask-layer button', { hasText: 'Cancel' }).click(); await page.waitForTimeout(400);
  ok(deletes.length === 0 && await agent.locator('.hc-space').count() === 2, `${n}: Cancel takes nothing away`);
  await take.click(); await page.waitForTimeout(400);
  await page.locator('.ask-layer button', { hasText: 'Take away' }).click(); await page.waitForTimeout(900);
  ok(deletes.length === 1 && deletes[0] === '/api/v2/homelab/spaces/household/s-plans', `${n}: it takes that space from that agent (${deletes})`);
  ok(await agent.locator('.hc-space').count() === 1 && /House notes/.test(await agent.innerText()), `${n}: the space is gone, the other stays`);
  ok(await bela.locator('.hc-space').count() === 1, `${n}: another agent's space is untouched`);
  ok(/Household agent can no longer read Holiday plans\./.test(await page.locator('.hc-msg').innerText()), `${n}: and the page says so`);
  await page.screenshot({ path: `${OUT}/settings-home-connectors-after-${n}.png`, fullPage: !mob });

  // Nothing set up, and a config that is wrong
  await page.goto(`${BASE}/api/v2/homelab/connectors?unset=1`);
  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1800);
  ok(/Needs a look/.test(await page.locator('.set-row[href="#/settings/connectors"]').innerText()), `${n}: a wrong config shows on the Settings list`);
  await page.goto(`${BASE}/#/settings/connectors`); await page.waitForTimeout(1800);
  ok(/Not set up\./.test(await page.locator('section.hc-jellyseerr').innerText()) && /Set up on the server/.test(await page.locator('section.hc-jellyseerr').innerText()) && !/~\/\.config/.test(await page.locator('section.hc-jellyseerr').innerText()), `${n}: not set up says where it is set up, with no file path`);
  ok(/Not working: DOCMOST_EMAIL and DOCMOST_PASSWORD are needed\./.test(await page.locator('section.hc-docmost').innerText()), `${n}: a wrong config says what is missing`);
  ok(await page.locator('section.hc-agent').count() === 0 && await page.locator('section.hc-recent').count() === 0, `${n}: no agents and no requests are drawn then`);
  await page.screenshot({ path: `${OUT}/settings-home-connectors-unset-${n}.png`, fullPage: !mob });
  await page.goto(`${BASE}/api/v2/homelab/connectors?reset=1`);
  ok(errs.length === 0, `${n}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
