// 8 Dec: set-up from the chat (gateway/agent_setup.py). An agent hands its person a link to a Settings page,
// "[Settings › Spotify](#/settings/spotify)"; the chat shows an agent's words through markdown() (util.js), which
// used to leave any "#" address as plain words. Only the Settings pages an agent is given are links; any other
// "#" address, a script address and a longer one stay words. Tapping one opens that page. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [n, vp] of [['phone', { width: 390, height: 844 }], ['desktop', { width: 1440, height: 900 }]]) {
  const ctx = await browser.newContext({ viewport: vp });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(900);
  const got = await page.evaluate(async () => {
    const { markdown } = await import('/ui/util.js');
    const text = ['Spotify is not connected. Open [Settings › Spotify](#/settings/spotify) and press Connect Spotify.',
      'Also [Email](#/settings/email), [alerts](#/settings/notifications), [voice](#/settings/voice), [sign-in](#/settings/signin), [calendar](#/settings/calendar).',
      'Not links: [people](#/people) [del](#/settings/spotify/disconnect) [q](#/settings/spotify?spotify=connected) [x](javascript:void0) [perm](#/settings/permissions) [up](#/settings/SPOTIFY)'].join('\n\n');
    const box = document.createElement('div');
    box.id = 'probe'; box.style.cssText = 'position:fixed;top:0;left:0;z-index:99999;background:#fff;padding:8px';
    box.append(...markdown(text));
    document.body.append(box);
    return { links: [...box.querySelectorAll('a')].map((a) => [a.getAttribute('href'), a.textContent, a.target]), words: box.textContent };
  });
  ok(JSON.stringify(got.links.map((l) => l[0])) === JSON.stringify(['#/settings/spotify', '#/settings/email', '#/settings/notifications',
    '#/settings/voice', '#/settings/signin', '#/settings/calendar']), `${n}: the six Settings pages are links, nothing else is (${got.links.map((l) => l[0]).join(' ')})`);
  ok(got.links[0][1] === 'Settings › Spotify' && !got.links[0][2], `${n}: the link keeps its words and opens in the app, not a new tab`);
  ok(/people del q x perm up/.test(got.words.replace(/\s+/g, ' ')), `${n}: any other address stays plain words`);
  await page.locator('#probe a').first().click(); await page.waitForTimeout(900);
  ok(page.url().endsWith('#/settings/spotify'), `${n}: tapping it opens Settings › Spotify (${page.url()})`);
  ok(/Spotify/.test(await page.locator('main, #app, body').first().textContent()), `${n}: the Spotify page is shown`);
  ok(await page.locator('#probe a').count() === 6, `${n}: nothing was started by the tap but the page`);
  ok(errs.length === 0, `${n}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
