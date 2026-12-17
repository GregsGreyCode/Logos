// Music (8 Dec; gateway/spotify_api.py music_now, docs/music.md): the Home widget says what a Spotify account of the
// household plays now and where (and whose, with more than one connected), with previous, play or pause and next;
// paused says so; nothing playing, nobody connected and Spotify not set up each say so; compact is one line with play or
// pause. The stand-in is tests/ui/serve.py's SPOTIFY['state']['music'] (POST /__spotify to change it).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const KINDS = { widgets: [{ id: 'music', name: 'Music', who: 'home', refresh: 15, set_up: true, can_set_up: true, fields: [],
  about: 'What your household’s Spotify plays now.' }] };
const PLAYS = { state: 'ok', configured: true, connected: true, anyone: true, summary: '', at: Date.now() / 1000,
  now: { title: 'So What', by: 'Miles Davis', device: 'Echo Studio', playing: true, whose: 'Gary' } };
const fits = (page) => page.evaluate(() => document.scrollingElement.scrollWidth <= innerWidth + 1);

for (const [w, hgt, mob, n, size] of [[412, 915, true, 'phone', 'full'], [1440, 900, false, 'desktop', 'full'], [412, 915, true, 'phone-compact', 'compact']]) {
  const page = await browser.newPage({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const put = (music) => page.evaluate((m) => fetch('/__spotify', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ set: { music: m, control_error: false } }) }), music);
  const sent = async () => (await page.evaluate(() => fetch('/__spotify').then((r) => r.json()))).sent.filter((s) => s.path === '/api/v2/spotify/control').map((s) => s.action);
  const open = async () => {      // the copy kept for 15 s is dropped, so the page asks again
    await page.evaluate(() => { for (const k of Object.keys(localStorage)) if (k.includes('/api/v2/widgets/music')) localStorage.removeItem(k); });
    await page.goto('about:blank'); await page.goto(`${base}/#/home`); await until(async () => await page.locator('.w-music-in').count() === 1);
  };
  await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json();
    me.prefs.widgets = ['music']; me.prefs.widgets_v2 = true; me.prefs.widget_phone = [{ id: 'music', size }]; await r.fulfill({ json: me }); });
  await page.route('**/api/v2/widgets', (r) => r.fulfill({ json: KINDS }));
  await page.goto(`${base}/#/settings`); await page.waitForTimeout(500);
  await page.evaluate(() => fetch('/__spotify', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reset: true }) }));
  await put(PLAYS); await open();
  const wdg = page.locator('.w-music-in');
  const text = () => wdg.textContent();

  if (size === 'compact') {
    ok(await wdg.evaluate((e) => e.classList.contains('compact')), `${n}: drawn compact`);
    ok(/So What/.test(await text()) && /Miles Davis/.test(await text()), `${n}: the song and the artist, a line`);
    ok(await wdg.getByRole('button').count() === 1 && await wdg.getByRole('button', { name: 'Pause the music' }).isVisible(), `${n}: play or pause only`);
    await wdg.getByRole('button', { name: 'Pause the music' }).tap();
    ok(await until(async () => (await sent()).join() === 'pause' && /paused/.test(await text())), `${n}: Pause pauses it, and it says paused`);
    ok(await fits(page), `${n}: nothing wider than the screen`);
    await page.screenshot({ path: `${OUT}/music-widget-${n}.png` });
    ok(errs.length === 0, `${n}: no page errors (${errs.join('; ')})`);
    await page.close();
    continue;
  }

  ok(/So What/.test(await text()) && /Miles Davis/.test(await text()), `${n}: the song and the artist`);
  ok(/on Echo Studio/.test(await text()) && /Gary’s Spotify/.test(await text()), `${n}: where it plays, and whose Spotify`);
  for (const name of ['Previous song', 'Pause the music', 'Next song']) ok(await wdg.getByRole('button', { name }).isVisible(), `${n}: a ${name} button`);
  const box = await wdg.getByRole('button', { name: 'Next song' }).boundingBox();
  ok(box.width >= 44 && box.height >= 36, `${n}: buttons big enough to tap (${Math.round(box.width)}x${Math.round(box.height)})`);
  ok(await wdg.getByRole('button', { name: 'Next song' }).locator('svg').isVisible(), `${n}: the buttons show their icons`);
  ok(await fits(page), `${n}: nothing wider than the screen`);
  await page.screenshot({ path: `${OUT}/music-widget-${n}.png`, fullPage: !mob });

  await wdg.getByRole('button', { name: 'Next song' }).click();
  ok(await until(async () => (await sent()).join() === 'next' && /Freddie Freeloader/.test(await text())), `${n}: Next sends next, and the new song is shown`);
  await wdg.getByRole('button', { name: 'Previous song' }).click();
  ok(await until(async () => (await sent()).join() === 'next,previous' && /So What/.test(await text())), `${n}: Previous sends previous`);
  await wdg.getByRole('button', { name: 'Pause the music' }).click();
  ok(await until(async () => (await sent()).join() === 'next,previous,pause' && /paused/.test(await text())
    && await wdg.getByRole('button', { name: 'Play the music' }).count() === 1), `${n}: Pause pauses it: it says paused, and the button is Play`);
  await page.screenshot({ path: `${OUT}/music-widget-${n}-paused.png`, fullPage: !mob });
  await wdg.getByRole('button', { name: 'Play the music' }).click();
  ok(await until(async () => (await sent()).join() === 'next,previous,pause,resume' && await wdg.getByRole('button', { name: 'Pause the music' }).count() === 1), `${n}: Play resumes it`);

  // Spotify refuses: its words, and the song stays.
  await page.evaluate(() => fetch('/__spotify', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ set: { control_error: true } }) }));
  await wdg.getByRole('button', { name: 'Next song' }).click();
  ok(await until(async () => /needs a Premium account/.test(await text())) && /So What/.test(await text()), `${n}: a refusal from Spotify is said, the song still shown`);

  // One account connected: not whose. Nothing playing. Nobody connected. Not set up.
  await put({ ...PLAYS, now: { ...PLAYS.now, whose: '' } }); await open();
  ok(await until(async () => /on Echo Studio/.test(await text()) && !/’s Spotify/.test(await text())), `${n}: one account connected: whose is not said`);
  await put({ ...PLAYS, now: null }); await open();
  ok(await until(async () => /Nothing is playing\./.test(await text()) && /Only music from a Spotify account connected here is seen/.test(await text()) && await wdg.getByRole('button').count() === 0),
    `${n}: nothing playing: said so, and why some music is not seen, with no buttons`);
  await page.screenshot({ path: `${OUT}/music-widget-${n}-nothing.png`, fullPage: !mob });
  await put({ ...PLAYS, connected: false, anyone: false, now: null }); await open();
  ok(await until(async () => /Nobody here has connected Spotify yet/.test(await text()) && await wdg.locator('a[href="#/settings/spotify"]').isVisible()), `${n}: nobody connected: said so, with a link to Settings › Spotify`);
  await put({ ...PLAYS, configured: false, connected: false, anyone: false, now: null }); await open();
  ok(await until(async () => /Spotify is not set up here yet/.test(await text()) && await wdg.locator('a[href="#/settings/spotify"]').isVisible()), `${n}: not set up: said so, with the link`);
  ok(await fits(page), `${n}: the empty states fit too`);
  ok(errs.length === 0, `${n}: no page errors (${errs.join('; ')})`);
  await page.close();
}
// 16 Dec: the song changes by itself at Spotify. The widget asks again as often as its kind says (here 2 s, 15 s for
// real), without Home being opened again: it named a song that had ended for up to a minute.
{
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json();
    me.prefs.widgets = ['music']; me.prefs.widgets_v2 = true; await r.fulfill({ json: me }); });
  await page.route('**/api/v2/widgets', (r) => r.fulfill({ json: { widgets: [{ ...KINDS.widgets[0], refresh: 2 }] } }));
  let asked = 0;
  page.on('request', (q) => { if (q.url().endsWith('/api/v2/widgets/music')) asked++; });
  const put = (music) => page.evaluate((m) => fetch('/__spotify', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ set: { music: m, control_error: false } }) }), music);
  await page.goto(`${base}/#/settings`); await page.waitForTimeout(500);
  await page.evaluate(() => { for (const k of Object.keys(localStorage)) if (k.includes('/api/v2/widgets/music')) localStorage.removeItem(k); });
  await put(PLAYS);
  await page.goto('about:blank'); await page.goto(`${base}/#/home`);
  const wdg = page.locator('.w-music-in');
  ok(await until(async () => /So What/.test(await wdg.textContent().catch(() => ''))), 'the song playing');
  await put({ ...PLAYS, now: { ...PLAYS.now, title: 'Freddie Freeloader' } });
  const t0 = Date.now();
  ok(await until(async () => /Freddie Freeloader/.test(await wdg.textContent()), 7000), `the next song shows by itself, Home not opened again (${Date.now() - t0} ms)`);
  const before = asked;
  await page.evaluate(() => { location.hash = '#/settings'; }); await page.waitForTimeout(5000);
  ok(asked - before <= 1, `and it stops asking once Home is left (${asked - before})`);
  ok(errs.length === 0, `no page errors (${errs.join('; ')})`);
  await page.close();
}
// 17 Dec: a look that set off before a press on a button answers after it with the old state. It is not drawn over the new one (the
// widget named the song just skipped), and the next ordinary look still updates it.
{
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json();
    me.prefs.widgets = ['music']; me.prefs.widgets_v2 = true; await r.fulfill({ json: me }); });
  await page.route('**/api/v2/widgets', (r) => r.fulfill({ json: { widgets: [{ ...KINDS.widgets[0], refresh: 2 }] } }));
  let hold = null, held = 0;
  await page.route('**/api/v2/widgets/music', async (r) => { if (r.request().method() !== 'GET' || !hold) return r.continue(); const res = await r.fetch(); held += 1; await hold; await r.fulfill({ response: res }); });
  const post = (b) => page.evaluate((b) => fetch('/__spotify', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) }), b);
  await page.goto(`${base}/#/settings`); await page.waitForTimeout(500);
  await page.evaluate(() => { for (const k of Object.keys(localStorage)) if (k.includes('/api/v2/widgets/music')) localStorage.removeItem(k); });
  await post({ reset: true }); await post({ set: { music: PLAYS, control_error: false } });
  await page.goto('about:blank'); await page.goto(`${base}/#/home`);
  const wdg = page.locator('.w-music-in');
  ok(await until(async () => /So What/.test(await wdg.textContent().catch(() => ''))), 'stale answer: the song playing');
  let release; hold = new Promise((r) => { release = r; });
  ok(await until(async () => held > 0, 8000), 'stale answer: a look is on its way (held with the old state)');
  await wdg.getByRole('button', { name: 'Next song' }).click();
  ok(await until(async () => /Freddie Freeloader/.test(await wdg.textContent())), 'stale answer: the press shows the new song');
  release(); await page.waitForTimeout(800);
  ok(/Freddie Freeloader/.test(await wdg.textContent()), `stale answer: the old answer, let go after the press, is not drawn (${(await wdg.textContent()).slice(0, 30)})`);
  hold = null;
  await post({ set: { music: { ...PLAYS, now: { ...PLAYS.now, title: 'Blue in Green' } } } });
  ok(await until(async () => /Blue in Green/.test(await wdg.textContent()), 8000), 'stale answer: the next ordinary look still updates it');
  ok(errs.length === 0, `stale answer: no page errors (${errs.join('; ')})`);
  await page.close();
}
await browser.close();
