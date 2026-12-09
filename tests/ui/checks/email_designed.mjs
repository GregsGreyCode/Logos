// Email: a designed email (a newsletter, a ticket) is shown as it was designed (9 Dec), in a frame that runs no script
// and loads nothing from outside until the person asks for the pictures. An email of words only keeps its text.
// A made-up mail service; the "sender's" picture host is made up too, and every request to it is counted.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64');
const HTML = '<table width="600"><tr><td><h1 id="t">Polyphia in London</h1><img id="pic" src="https://pictures.example/hero.png" width="600" height="200">'
  + '<a id="buy" href="https://tickets.example/buy">Get Tickets</a><script>parent.__ran = 1</scr' + 'ipt><img src="x" onerror="parent.__ran = 2"></td></tr></table>';
for (const [label, opts] of [['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }], ['desktop', { viewport: { width: 1280, height: 860 } }]]) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const press = (loc) => (opts.hasTouch ? loc.tap() : loc.click());
  const outside = [];
  await ctx.route('https://pictures.example/**', (route) => { outside.push(route.request().url()); return route.fulfill({ status: 200, contentType: 'image/png', body: PNG }); });
  const C = [{ id: 'aaaa0001:n1', from: 'Gigs', subject: 'Next week: Polyphia', date: '2026-12-08T18:00:00Z', inbox: 'alex@gmail.example', snippet: 'Get your tickets', suggestion: 'no', count: 1 },
             { id: 'aaaa0001:p1', from: 'Sam Carter', subject: 'Dinner', date: '2026-12-08T12:00:00Z', inbox: 'alex@gmail.example', snippet: 'Friday?', suggestion: 'reply', count: 1 }];
  const M = { n1: [{ id: 'aaaa0001:n1', date: '2026-12-08T18:00:00Z', mine: false, from: 'Gigs', address: 'alerts@gigs.example', to: 'alex@gmail.example', cc: '', text: 'Polyphia in London\nGet Tickets', attachments: '' }],
              p1: [{ id: 'aaaa0001:p1', date: '2026-12-08T12:00:00Z', mine: false, from: 'Sam Carter', address: 'sam@example.org', to: 'alex@gmail.example, robin@example.org', cc: '', text: 'Friday at seven?', attachments: 'yes' }] };
  let always = false; const asked = [];
  await page.route('**/api/v2/mail**', async (route) => {
    const u = new URL(route.request().url());
    if (u.pathname.endsWith('/mail/inbox')) return route.fulfill({ json: { mailboxes: 1, conversations: C } });
    const hm = u.pathname.match(/\/mail\/inbox\/(.+)\/html$/);
    if (hm) return route.fulfill({ json: decodeURIComponent(hm[1]) === 'aaaa0001:n1' ? { designed: true, html: HTML, pictures: 1, always } : { designed: false, html: '', pictures: 0, always: false } });
    const pm = u.pathname.match(/\/mail\/inbox\/(.+)\/pictures$/);
    if (pm) { always = route.request().postDataJSON().on === true; asked.push(always); return route.fulfill({ json: { always, sender: 'alerts@gigs.example' } }); }
    const fm = u.pathname.match(/\/mail\/inbox\/(.+)\/files$/);
    if (fm) return route.fulfill({ json: { files: decodeURIComponent(fm[1]) === 'aaaa0001:p1' ? [{ n: 0, name: 'menu.pdf', type: 'application/pdf', size: 245000 }, { n: 1, name: 'map of the place with a long name.png', type: 'image/png', size: 2400000 }] : [] } });
    const cm = u.pathname.match(/\/mail\/inbox\/(.+)$/);
    if (cm) { const id = decodeURIComponent(cm[1]), c = C.find((x) => x.id === id);
      return route.fulfill({ json: { id, subject: c.subject, inbox: c.inbox, draft: '', messages: M[id.split(':')[1]], can_write: true } }); }
    if (u.pathname.endsWith('/mail/outbox')) return route.fulfill({ json: { drafts: [] } });
    return route.fulfill({ json: { agent: 'gary', agent_name: 'Quill', mailboxes: [{ id: 'aaaa0001', kind: 'gmail', address: 'alex@gmail.example', drafts: true, can_draft: true, drafts_state: 'on', can_send: true }] } });
  });
  await page.goto(`${BASE}/#/email`); await page.waitForSelector('.em-tab');
  await press(page.locator('.em-tab[data-tab="inbox"]')); await page.waitForSelector('[data-item="c/aaaa0001:n1"]');
  await press(page.locator('[data-item="c/aaaa0001:n1"] .em-open'));
  await page.waitForSelector('.em-read iframe.em-frame', { timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(900);
  const frame = page.locator('.em-read iframe.em-frame');
  ok(await frame.count() === 1 && await frame.isVisible(), `${label}: a designed email is shown in a frame`);
  const box = await frame.getAttribute('sandbox') || '';
  ok(box && !/allow-scripts|allow-top-navigation|allow-forms/.test(box), `${label}: the frame runs no script, sends no form and cannot leave the page (${box})`);
  const inside = page.frameLocator('.em-read iframe.em-frame');
  ok(/Polyphia in London/.test(await inside.locator('#t').textContent()) && await inside.locator('#buy').getAttribute('href') === 'https://tickets.example/buy', `${label}: its words and its button's link are there`);
  ok(await page.evaluate(() => window.__ran) === undefined, `${label}: a script or an onerror in the email did not run`);
  ok(outside.length === 0, `${label}: nothing was fetched from the sender before being asked (${outside.length})`);
  ok(/Pictures are off/.test(await page.locator('.em-frame-bar').textContent()) && !(await page.locator('.em-read .em-text').isVisible()), `${label}: it says pictures are off; the plain text is put away`);
  const g = await frame.evaluate((f) => ({ h: f.getBoundingClientRect().height, w: f.getBoundingClientRect().width, over: f.contentDocument.documentElement.scrollWidth - f.clientWidth, vw: innerWidth, right: f.getBoundingClientRect().right }));
  ok(g.h >= 60 && g.right <= g.vw + 1 && g.over <= 2, `${label}: the frame is as tall as the email and a 600 px email fits the screen (${Math.round(g.w)}x${Math.round(g.h)}, over ${g.over})`);
  const head = await page.locator('.em-read .em-msg').first().textContent();
  ok(!/to alex@gmail\.example/.test(head), `${label}: no "to <your own address>" line`);
  await press(page.locator('.em-frame-bar button', { hasText: 'Show pictures' })); await page.waitForTimeout(900);
  ok(outside.length >= 1 && /hero\.png/.test(outside[0]), `${label}: Show pictures fetches them (${outside.length})`);
  ok(await page.locator('.em-frame-bar button', { hasText: 'Show pictures' }).count() === 0 && await page.evaluate(() => window.__ran) === undefined, `${label}: and still nothing ran`);
  // Always for this sender: offered once the pictures are shown; kept by the server; taken back in one press.
  await press(page.locator('.em-frame-bar .em-pics-always')); await page.waitForTimeout(300);
  ok(asked.length === 1 && asked[0] === true && /Stop always showing them/.test(await page.locator('.em-frame-bar').textContent()), `${label}: "Always from alerts@gigs.example" is kept, and can be taken back (${JSON.stringify(asked)})`);
  await press(page.locator('.em-frame-bar .em-pics-always')); await page.waitForTimeout(300);
  ok(asked[1] === false && /Always from alerts@gigs\.example/.test(await page.locator('.em-frame-bar').textContent()), `${label}: taken back`);
  always = true;
  await press(page.locator('.em-frame-bar button', { hasText: 'Plain text' })); await page.waitForTimeout(200);
  ok(await page.locator('.em-read .em-text').isVisible() && !(await frame.isVisible()) && /As designed/.test(await page.locator('.em-frame-bar').textContent()), `${label}: Plain text shows the words, and offers the way back`);
  // An email of words only: no frame; and "to" names the other person it went to.
  if (label === 'phone') { await press(page.locator('.em-back')); await page.waitForSelector('.em-item'); }
  await press(page.locator('[data-item="c/aaaa0001:p1"] .em-open')); await page.waitForSelector('.em-read .em-text'); await page.waitForTimeout(700);
  ok(await page.locator('.em-read iframe.em-frame').count() === 0 && /Friday at seven/.test(await page.locator('.em-read .em-text').textContent()), `${label}: an email of words only keeps its text, no frame`);
  const fl = page.locator('.em-read .em-files a.em-file');
  ok(await fl.count() === 2 && await fl.first().getAttribute('href') === '/api/v2/mail/inbox/aaaa0001%3Ap1/files/0' && await fl.first().getAttribute('download') === 'menu.pdf', `${label}: its files are listed, each a download (${await fl.count()})`);
  ok(/menu\.pdf\s*239 KB/.test(await fl.first().textContent()) && /2\.3 MB/.test(await fl.nth(1).textContent()), `${label}: with their sizes (${await fl.first().textContent()})`);
  const fb = await page.locator('.em-read .em-files').evaluate((e) => ({ right: e.getBoundingClientRect().right, vw: innerWidth, over: e.scrollWidth - e.clientWidth }));
  ok(fb.right <= fb.vw + 1 && fb.over <= 1, `${label}: the file list stays inside the screen`);
  ok(/to alex@gmail\.example, robin@example\.org/.test(await page.locator('.em-read .em-msg-to').textContent()), `${label}: sent to someone else too: it says who`);
  // A sender chosen for "always": their next email shows its pictures without being asked.
  const before = outside.length;
  if (label === 'phone') { await press(page.locator('.em-back')); await page.waitForSelector('.em-item'); }
  await press(page.locator('[data-item="c/aaaa0001:n1"] .em-open')); await page.waitForSelector('.em-read iframe.em-frame'); await page.waitForTimeout(900);
  ok(outside.length > before && !/Pictures are off/.test(await page.locator('.em-frame-bar').textContent()), `${label}: a sender chosen for always has pictures shown at once`);
  always = false;
  await page.screenshot({ path: `${process.env.OUT || 'tests/ui/out'}/email_designed_${label}.png` });
  ok(errs.length === 0, `${label}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
