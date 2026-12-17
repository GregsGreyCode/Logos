// Settings › Spotify (8 Dec; gateway/spotify_api.py, docs/music.md): connect your own Spotify and choose the speaker the
// household's music plays on. The one-time set-up by whoever manages Logos, not connected, connected, a login Spotify no
// longer accepts, no speaker awake, choosing a speaker, disconnecting, and the lines said on coming back from Spotify.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const errs = [];
const fits = (page) => page.evaluate(() => document.scrollingElement.scrollWidth <= innerWidth + 1);
const put = (page, body) => page.evaluate((b) => fetch('/__spotify', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) }), body);
const sent = async (page) => (await page.evaluate(() => fetch('/__spotify').then((r) => r.json()))).sent;
const open = async (page, q = '') => { await page.goto(`${BASE}/#/home`); await page.goto(`${BASE}/#/settings/spotify${q}`); await page.waitForTimeout(1800); };

// A phone, connected: the account, the household's speaker, the speakers on offer, who else is connected.
let page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
page.on('pageerror', (e) => errs.push(e.message));
// Someone of the household who does not see its card (Household): the speaker is chosen on this page.
await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const j = await res.json(); r.fulfill({ json: { ...j, role: 'user', admins: ['Gary'] } }); });
await page.goto(`${BASE}/#/home`); await page.waitForTimeout(800);
await put(page, { reset: true });
await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(2500);
const listRow = page.locator('a[href="#/settings/spotify"]').first();
ok(await listRow.count() === 1 && /Spotify/.test(await listRow.textContent()) && /Connected/.test(await listRow.textContent()), 'the Settings list has Spotify, saying Connected');
await open(page);
ok(await page.locator('.sp-page .st-intro').count() === 0 && !/from your own Spotify/.test(await page.locator('.sp-page').innerText()), 'no line over the page');
const speakers = async () => { await page.locator('.sp-player-pick').tap(); await page.waitForSelector('.sp-sheet'); };
const shut = async () => { await page.keyboard.press('Escape'); await page.waitForTimeout(300); };
ok(/never sees your password/.test(await page.locator('.sp-page').textContent()), 'and that Logos never sees the password');
const mine = page.locator('.sp-mine');
ok(/Gary/.test(await mine.textContent()) && /Connected\./.test(await mine.textContent()), 'your account by its name, connected');
ok(/Echo Studio/.test(await page.locator('.sp-player').textContent()) && /For everyone in Household/.test(await page.locator('.sp-player').textContent()), 'Music plays on: the household’s speaker, and that it is for everyone in it');
ok(await page.locator('.sp-speakers .st-row').count() === 1 && await page.locator('.sp-device').count() === 0, 'the speaker is one row of the page');
await speakers();
ok(await page.locator('.sp-sheet .sp-device[data-device]').count() === 2 && /A speaker missing\?/.test(await page.locator('.sp-sheet .sp-missing').textContent()), 'its value opens the speakers Spotify offers now, with what to do when one is missing');
ok(/Speaker · chosen/.test(await page.locator('.sp-device[data-device="d1"]').textContent()) && await page.locator('.sp-device[data-device="d1"] button').count() === 0, 'the chosen one says so and has no button');
await shut();
ok(/Also connected/.test(await page.locator('.sp-also .st-title').textContent()) && /Béla/.test(await page.locator('.sp-also .st-short').textContent()) && /on Béla’s Spotify/.test(await page.locator('.sp-others').textContent()) && /it asks whose/.test(await page.locator('.sp-others').textContent()),
  'who else is connected here, and how the speaker tells whose Spotify to use');
ok(/So What by Miles Davis, on Echo Studio/.test(await page.locator('.sp-now').textContent()), 'Playing now: what Spotify says this account plays, and where');
await put(page, { set: { now: {} } }); await open(page);
ok(/Nothing on this account/.test(await page.locator('.sp-now').textContent()) && /only music played from a Spotify account connected here/.test(await page.locator('.sp-now').textContent()),
  'nothing on this account: said so, and that the speaker only sees connected accounts');
await put(page, { set: { now: { playing: false, device: 'Echo Studio', title: 'So What', by: 'Miles Davis' } } }); await open(page);
ok(/So What by Miles Davis, on Echo Studio \(paused\)/.test(await page.locator('.sp-now').textContent()), 'paused: said so');
await put(page, { set: { now: { playing: true, device: 'Echo Studio', title: 'So What', by: 'Miles Davis' } } }); await open(page);
ok(await fits(page), 'phone, connected: nothing wider than the screen');
await page.screenshot({ path: `${OUT}/spotify-phone.png`, fullPage: true });

// Choosing another speaker, then none.
await speakers();
await page.getByRole('button', { name: 'Play music on Gary\'s phone' }).tap(); await page.waitForTimeout(900);
let s = await sent(page);
ok(s.length === 1 && s[0].path === '/api/v2/spotify/player' && s[0].name === "Gary's phone" && s[0].id === 'd2', 'choosing a speaker sends its name and id');
ok(/Music plays on Gary's phone\./.test(await page.locator('.sp-msg').textContent()) && /Gary's phone/.test(await page.locator('.sp-player').textContent()), 'and the page says where music plays now');
ok(await page.locator('.sp-sheet').count() === 0, 'choosing closes the list');
await speakers();
await page.getByRole('button', { name: 'Choose no speaker for music' }).tap(); await page.waitForTimeout(900);
s = await sent(page);
ok(s.length === 2 && s[1].name === '', 'None clears it');
ok(/Not chosen yet/.test(await page.locator('.sp-player').textContent()) && await page.locator('.sp-clear').count() === 0, 'then it reads Not chosen yet');
await speakers(); ok(await page.locator('.sp-sheet .sp-clear').count() === 0, 'with no None in the list'); await shut();
ok(await page.locator('.sp-pick, .sp-todo').count() === 0 && /Choose the speaker music plays on · next/.test(await page.locator('.sp-step.next').textContent()), 'connected with no speaker chosen: the step left, said once');
await page.screenshot({ path: `${OUT}/spotify-pick-speaker.png`, fullPage: true });

// No speaker awake; Spotify not reached.
await put(page, { set: { devices: [] } }); await open(page); await speakers();
ok(/only while it is awake/.test(await page.locator('.sp-none').textContent()) && await page.locator('.sp-sheet .sp-look').isVisible(), 'no speaker listed: why, and Look again');
await put(page, { set: { devices: _two() } });
await page.locator('.sp-sheet .sp-look').tap(); await page.waitForTimeout(1200);
ok(await page.locator('.sp-sheet .sp-device[data-device]').count() === 2, 'Look again reads the speakers again, and shows them');
await shut();
await put(page, { set: { devices: null, devices_error: 'not_reached' } }); await open(page); await speakers();
ok(/could not be reached just now/.test(await page.locator('.sp-none').textContent()), 'Spotify not reached: said so');
await shut();

// A login Spotify no longer accepts.
await put(page, { reset: true }); await put(page, { set: { stale: true, devices: null } }); await open(page);
ok(/Needs connecting again/.test(await mine.textContent()) && await mine.getByRole('button', { name: 'Connect again' }).isVisible(), 'a stale login: Needs connecting again, with Connect again');
await speakers();
ok(/Connect your Spotify again to see its speakers/.test(await page.locator('.sp-none').textContent()), 'and the speakers wait for it');
await shut();
await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(2000);
ok(/Needs connecting again/.test(await page.locator('a[href="#/settings/spotify"]').first().textContent()), 'the Settings list says so too');
await open(page);
await mine.getByRole('button', { name: 'Connect again' }).tap(); await page.waitForTimeout(2200);
ok(/Spotify connected\./.test(await page.locator('.sp-msg').textContent()), 'back from Spotify: “Spotify connected.”');
ok(page.url().endsWith('#/settings/spotify'), 'and the address no longer carries the answer');
ok(/Connected\./.test(await page.locator('.sp-mine').textContent()), 'the account is connected again');

// Not Premium.
await put(page, { set: { account: { name: 'Gary', premium: false } } }); await open(page);
ok(/Not Premium: Spotify will refuse to play/.test(await page.locator('.sp-mine').textContent()), 'an account that is not Premium is told so');

// 10 Dec: Spotify no longer says the plan, so an account whose plan is not known is not called "not Premium".
await put(page, { set: { account: { name: 'Gary', premium: null } } }); await open(page);
ok(/Connected\./.test(await page.locator('.sp-mine').textContent()) && !/Premium/.test(await page.locator('.sp-mine').textContent()) && !(await page.locator('.sp-mine.bad').count()), 'an account whose plan Spotify did not say is just Connected');
await put(page, { set: { account: { name: 'Gary', premium: true } } });

// Disconnect asks first.
await put(page, { reset: true }); await open(page);
await page.getByRole('button', { name: 'Disconnect your Spotify' }).tap(); await page.waitForTimeout(400);
let dlg = page.getByRole('dialog');
ok(await dlg.isVisible() && /forgets the login/.test(await dlg.textContent()), 'Disconnect asks first, and says what it means');
await dlg.getByRole('button', { name: 'Cancel' }).tap(); await page.waitForTimeout(400);
ok((await sent(page)).length === 0, 'Cancel sends nothing');
await page.getByRole('button', { name: 'Disconnect your Spotify' }).tap(); await page.waitForTimeout(400);
await page.getByRole('dialog').getByRole('button', { name: 'Disconnect' }).tap(); await page.waitForTimeout(900);
s = await sent(page);
ok(s.length === 1 && s[0].method === 'DELETE', 'Disconnect, confirmed, is sent once');
ok(/Disconnected\./.test(await page.locator('.sp-msg').textContent()) && /Connect your own Spotify · next/.test(await page.locator('.sp-step.next').textContent()), 'then connecting is the next step again');
ok(/Spotify Premium is needed\./.test(await page.locator('.sp-mine').textContent()), 'with that Premium is needed');
ok(await page.locator('.sp-speakers').count() === 0, 'no speakers to choose while not connected');
ok(await page.locator('.sp-todo h3').count() === 0 && /Spotify Premium is needed/.test(await page.locator('.sp-todo').textContent()) && await page.locator('.sp-todo .sp-connect').isVisible(), 'not connected: said once by the steps, with Premium needed and Connect');
ok(await page.locator('.sp-step').count() === 3 && /Spotify added to this Logos · done/.test(await page.locator('.sp-step.done').textContent()) && /Connect your own Spotify · next/.test(await page.locator('.sp-step.next').textContent()), 'the three steps: the first done, connecting next');
ok(await fits(page), 'phone, not connected: nothing wider than the screen');
await page.screenshot({ path: `${OUT}/spotify-not-connected.png` });
await page.getByRole('button', { name: 'Connect Spotify' }).tap(); await page.waitForTimeout(2200);
ok(/Spotify connected\./.test(await page.locator('.sp-msg').textContent()) && /Gary/.test(await page.locator('.sp-mine').textContent()), 'Connect Spotify goes to Spotify and comes back connected');

// The other answers on coming back.
for (const [q, words] of [['cancelled', 'Spotify was not connected.'], ['expired', 'That took too long. Try again.'], ['failed', 'Spotify did not finish the sign-in. Try again.']]) {
  await open(page, `?spotify=${q}`);
  ok((await page.locator('.sp-msg').textContent()) === words && page.url().endsWith('#/settings/spotify'), `back from Spotify (${q}): “${words}”`);
}

// 10 Dec: the answer is a card in the colour of its kind, not grey small print; in view, and full-size words.
for (const [q, tone] of [['connected', 'good'], ['failed', 'bad']]) {
  await open(page, `?spotify=${q}`);
  const a = await page.locator('.sp-msg').evaluate((el) => { const c = getComputedStyle(el), r = el.getBoundingClientRect(), muted = getComputedStyle(document.documentElement).getPropertyValue('--muted').trim();
    return { tone: el.dataset.tone, bar: parseFloat(c.borderLeftWidth), bg: c.backgroundColor, size: parseFloat(c.fontSize), seen: r.top >= 0 && r.bottom <= innerHeight && r.height > 30, mark: getComputedStyle(el, '::before').content, barColour: c.borderLeftColor }; });
  ok(a.tone === tone && a.bar >= 3 && a.bg !== 'rgba(0, 0, 0, 0)' && a.size >= 15 && a.seen && a.mark === (tone === 'good' ? '"✓"' : '"!"'), `back from Spotify (${q}): the answer is a ${tone} card with its mark, on screen (${JSON.stringify(a)})`);
  await page.waitForTimeout(1000); await page.screenshot({ path: `${OUT}/spotify-answer-${tone}.png` });
}

// 10 Dec: Spotify refused this account (the app there does not list it). The page keeps saying it, with who to ask
// and Try again; whoever made the app is told to add the email themselves, and has a standing row naming who waits.
await put(page, { reset: true }); await put(page, { set: { account: null, devices: null, can_configure: false, is_owner: false, refused: true, owner: 'Gary' } });
for (const q of ['?spotify=not-added', '']) {
  await open(page, q);
  const card = page.locator('.sp-refused');
  ok(/Spotify refused your account/.test(await card.textContent()) && /Ask Gary to add your Spotify email/.test(await card.textContent()), `refused${q ? ', just back from Spotify' : ', on a later visit'}: the page says so and names who to ask`);
  ok(await card.getByRole('button', { name: 'Try again' }).isVisible() && await page.locator('.sp-add').count() === 0 && await fits(page), 'with Try again, and no row for adding people');
}
await page.screenshot({ path: `${OUT}/spotify-refused.png` });
await page.locator('.sp-refused').getByRole('button', { name: 'Try again' }).tap(); await page.waitForTimeout(2200);
ok((await sent(page)).some((s) => s.path === '/api/v2/spotify/connect'), 'Try again starts the sign-in at Spotify again');
await put(page, { reset: true }); await put(page, { set: { account: null, devices: null, is_owner: true, refused: true } }); await open(page);
ok(/Add this account’s Spotify email/.test(await page.locator('.sp-refused').textContent()) && /developer\.spotify\.com\/dashboard/.test(await page.locator('.sp-refused a').getAttribute('href')), 'refused, as whoever made the app: told to add the email, with the link');
await put(page, { reset: true }); await put(page, { set: { is_owner: true, waiting: ['Béla'] } }); await open(page);
const add = page.locator('.sp-add');
ok(/Waiting to be added: Béla/.test(await add.textContent()) && /developer\.spotify\.com\/dashboard/.test(await add.locator('a.sp-add-go').getAttribute('href')), 'whoever made the app sees who waits, with the link to Spotify');
await add.scrollIntoViewIfNeeded(); await page.screenshot({ path: `${OUT}/spotify-waiting.png` });
await put(page, { set: { waiting: [] } }); await open(page);
ok(/Add someone else/.test(await page.locator('.sp-add').textContent()), 'and with nobody waiting, a standing “Add someone else”');
await put(page, { set: { is_owner: false } }); await open(page);
ok(await page.locator('.sp-add').count() === 0, 'nobody else has that row');

// Not set up (10 Dec): anyone here sets it up, not only whoever manages Logos.
await put(page, { reset: true }); await put(page, { set: { configured: false, can_configure: true, account: null, devices: null } }); await open(page);
const setup = page.locator('.sp-setup');
ok(await setup.locator('.mail-step').count() === 4 && await page.locator('#sp-app').count() === 1, 'not set up: four steps and the Client ID to fill in, for anyone');
ok(await page.locator('#sp-redirect').inputValue() === `${BASE}/api/v2/spotify/callback`, 'the Redirect URI is this Logos’s own address, to copy');
ok(/developer\.spotify\.com\/dashboard/.test(await setup.locator('a').first().getAttribute('href')) && /Web API/.test(await setup.textContent()), 'with the link to Spotify’s page and what to tick');
await page.locator('#sp-app').fill('not-an-id'); await setup.getByRole('button', { name: 'Save' }).tap(); await page.waitForTimeout(700);
ok(/not a Spotify Client ID/.test(await page.locator('.sp-msg').textContent()), 'a wrong Client ID: the server’s own words');
await page.locator('#sp-app').fill('0123456789abcdef0123456789abcdef'); await setup.getByRole('button', { name: 'Save' }).tap(); await page.waitForTimeout(900);
s = await sent(page);
ok(s[s.length - 1].path === '/api/v2/spotify/app' && s[s.length - 1].client_id === '0123456789abcdef0123456789abcdef', 'a right one is saved');
ok(/One more step: connect your own Spotify below/.test(await page.locator('.sp-msg').textContent()) && await page.getByRole('button', { name: 'Connect Spotify' }).isVisible(), 'then Connect Spotify is offered');
ok(await fits(page), 'phone, set-up: nothing wider than the screen');
await put(page, { set: { configured: false } }); await open(page);
ok(await fits(page), 'phone, the steps: nothing wider than the screen');
await page.screenshot({ path: `${OUT}/spotify-setup-phone.png`, fullPage: true });
await page.close();

// A desktop: beside the Settings list.
page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}/#/home`); await page.waitForTimeout(800);
await put(page, { reset: true }); await open(page);
ok(/Spotify/.test(await page.locator('.set-crumb-page').textContent()), 'desktop: Settings › Spotify');
ok(/Echo Studio/.test(await page.locator('.sp-player').textContent()), 'desktop: the account and the speaker');
// Whoever sees the household's card chooses the speaker there: here the row leads to it.
ok(await page.locator('.sp-player-link .st-open').getAttribute('href') === '#/people' && await page.locator('.sp-player-pick').count() === 0, 'desktop, an admin: Music plays on leads to Household');
await page.goto(`${BASE}/#/people`); await page.waitForSelector('.hh-card .hh-music .sp-player-pick');
ok(/Echo Studio/.test(await page.locator('.hh-card .hh-music').textContent()), 'the household card has Music plays on, with the speaker');
await page.locator('.hh-music .sp-player-pick').click(); await page.waitForSelector('.sp-sheet');
await page.getByRole('button', { name: 'Play music on Gary\'s phone' }).click(); await page.waitForTimeout(1200);
const hs = await sent(page);
ok(hs.some((x) => x.path === '/api/v2/spotify/player' && x.id === 'd2') && /Gary's phone/.test(await page.locator('.hh-card .hh-music').textContent()) && /Music plays on Gary's phone\./.test(await page.locator('.hh-msg').textContent()), 'choosing there saves it, and the card says where music plays now');
await put(page, { set: { account: null } }); await page.goto(`${BASE}/#/home`); await page.goto(`${BASE}/#/people`); await page.waitForSelector('.hh-card .hh-music .st-open');
ok(await page.locator('.hh-music .st-open').getAttribute('href') === '#/settings/spotify' && /Connect your Spotify to choose it/.test(await page.locator('.hh-music').textContent()), 'not connected: the row leads to Settings › Spotify to connect');
await put(page, { reset: true }); await open(page);
ok(await page.locator('.sp-change-app').isVisible(), 'whoever manages Logos can change the app');
await page.locator('.sp-change-app').click(); await page.waitForTimeout(400);
ok(await page.locator('#sp-app').isVisible() && await page.locator('.sp-setup').getByRole('button', { name: 'Back' }).isVisible(), 'which opens the steps again, with Back');
await page.locator('.sp-setup').getByRole('button', { name: 'Back' }).click(); await page.waitForTimeout(900);
ok(await page.locator('.sp-mine').isVisible(), 'Back returns to the account');
ok(await fits(page), 'desktop: nothing wider than the screen');
await page.screenshot({ path: `${OUT}/spotify-desktop.png` });
await put(page, { reset: true });
await page.close();

ok(errs.length === 0, `no page errors${errs.length ? ': ' + errs.slice(0, 3).join(' | ') : ''}`);
await browser.close();

function _two() {
  return [{ id: 'd1', name: 'Echo Studio', type: 'Speaker', active: false, volume: 40 }, { id: 'd2', name: "Gary's phone", type: 'Smartphone', active: true, volume: 80 }];
}
