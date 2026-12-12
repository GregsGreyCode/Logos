// A restaurant booking link from the agent's web reader (find_table; docs/tables.md) shows as a Book card: the time,
// day and number of people read from the link itself, the restaurant from the words. Anything that is not exactly that
// shape (another host, no covers, a bad time) stays an ordinary link; your own message is plain text.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const D = '!dm:test', ME = '@gary:test';
const LINK = 'https://www.opentable.co.uk/r/the-example-arms-exampleton?covers=2&dateTime=2026-12-12T19%3A30';
const md = (words, href) => `Here you go.\n\n[${words}](${href})\n\nOpenTable shows the free times.`;

for (const [label, opts] of [['desktop', { viewport: { width: 1440, height: 900 } }], ['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }]]) {
  const ctx = await browser.newContext(opts); const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(BASE + '#/chat/gary'); await page.waitForSelector('.mx-turn'); await page.waitForTimeout(600);
  const add = (body, extra, sender) => page.evaluate(([d, b, e, s]) => window.__mx.addEvent(d, { msgtype: 'm.text', body: b, ...(e || {}) }, s), [D, body, extra, sender]);
  const msg = (id) => page.locator(`.log .msg[data-ev="${id}"]`);

  const a = await add(md('Book 19:30 for 2 at The Example Arms', LINK));
  await page.waitForTimeout(500);
  const card = msg(a).locator('a.md-booking');
  ok(await card.count() === 1, `${label}: the link shows as a Book card`);
  const book = await card.locator('.md-booking-book').innerText();
  ok(book === 'Book 19:30 · Sat 12 Dec · 2 people', `${label}: its time, day and party come from the link (${book})`);
  const where = (await card.locator('.md-booking-where').innerText()).replace(/\s+/g, ' ');
  ok(/^The Example Arms · OpenTable/.test(where), `${label}: the restaurant is named (${where})`);
  ok(await card.getAttribute('href') === LINK && await card.getAttribute('target') === '_blank' && /noopener/.test(await card.getAttribute('rel')), `${label}: the exact address, in a new tab, noopener`);
  const box = await card.boundingBox();
  ok(box && box.height >= 44 && box.x >= 0 && box.x + box.width <= opts.viewport.width, `${label}: at least 44px high and inside the screen (${Math.round(box?.height)}px)`);
  await page.screenshot({ path: `${OUT}/table_link_${label}.png` });

  // A party of one, and a label that lies: the numbers shown are the link's own.
  const b = await add(md('Book 21:00 for 8 at The Example Arms', 'https://www.opentable.co.uk/r/the-example-arms-exampleton?covers=1&dateTime=2026-12-14T20%3A15'));
  await page.waitForTimeout(400);
  ok(await msg(b).locator('.md-booking-book').innerText() === 'Book 20:15 · Mon 14 Dec · 1 person', `${label}: a wrong label cannot change the time or party shown`);

  // Not the shape: ordinary links.
  const bad = [
    ['look-alike host', 'https://www.opentable.co.uk.example.org/r/the-example-arms?covers=2&dateTime=2026-12-12T19%3A30'],
    ['another look-alike', 'https://opentab1e.co.uk/r/the-example-arms?covers=2&dateTime=2026-12-12T19%3A30'],
    ['no covers', 'https://www.opentable.co.uk/r/the-example-arms?dateTime=2026-12-12T19%3A30'],
    ['bad time', 'https://www.opentable.co.uk/r/the-example-arms?covers=2&dateTime=2026-12-12T25%3A30'],
    ['party 99', 'https://www.opentable.co.uk/r/the-example-arms?covers=99&dateTime=2026-12-12T19%3A30'],
    ['http', 'http://www.opentable.co.uk/r/the-example-arms?covers=2&dateTime=2026-12-12T19%3A30'],
    ['another path', 'https://www.opentable.co.uk/booking/x?covers=2&dateTime=2026-12-12T19%3A30'],
  ];
  for (const [what, href] of bad) {
    const e = await add(md('Book a table', href));
    await page.waitForTimeout(250);
    ok(await msg(e).locator('.md-booking').count() === 0 && await msg(e).locator('a.md-ext').count() === 1, `${label}: ${what} stays an ordinary link`);
  }

  // Your own message is plain text.
  const mine = await page.evaluate(([d, t]) => window.__mx.addMine(d, t, null), [D, md('Book 19:30 for 2 at The Example Arms', LINK)]);
  await page.waitForTimeout(400);
  ok(await page.locator('.log .md-booking').count() === 1 + 1 && await page.locator(`.log .msg[data-ev="${mine}"] .md-booking`).count() === 0, `${label}: the same link in your own message is not a card`);

  // Said through the house speaker: still a card.
  const sp = await add(md('Book 19:30 for 2 at The Example Arms', LINK), { 'org.logos.speaker': { heard: 'Book a table at the Example Arms' } });
  await page.waitForTimeout(400);
  ok(await msg(sp).locator('a.md-booking').count() === 1, `${label}: in an answer to the house speaker it is a card too`);
  ok(errs.length === 0, `${label}: no page errors${errs.length ? ` (${errs.join('; ')})` : ''}`);
  await ctx.close();
}
await browser.close();
