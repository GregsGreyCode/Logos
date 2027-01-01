// Settings › Speaker › Tests (7 Dec): each change to how the speaker wakes, hears, understands and answers, behind a
// switch, with how many requests of the last 7 days were made with it on and off, and the share that worked first time.
// Reached from the Speaker page (admins only); grouped Waking, Hearing, Understanding, Answering; a flip is saved at
// once; the kept recordings of unclear speech can be deleted.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const errs = [];

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  await fetch(`${BASE}/__speaker_tests`, { method: 'POST' });
  const page = await browser.newPage(phone ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const tap = (l) => (phone ? l.tap() : l.click());
  page.on('pageerror', (e) => errs.push(e.message));
  const puts = [];
  page.on('request', (r) => { if (r.method() === 'PUT' && r.url().endsWith('/api/v2/speaker/tests')) puts.push(r.postData() || ''); });
  await page.goto(`${BASE}/#/settings/speaker`); await page.waitForTimeout(2500);
  const link = page.locator('.speaker-tests-open');
  ok(await link.count() === 1, `${n}: the Speaker page has a way into Tests`);
  await link.scrollIntoViewIfNeeded(); await tap(link.locator('a')); await page.waitForTimeout(1500);
  ok(/#\/settings\/speaker\/tests$/.test(page.url()), `${n}: it opens Speaker › Tests (${page.url()})`);
  const heads = await page.locator('.speaker-tests-page .st-group > h2').allTextContents();
  ok(JSON.stringify(heads) === JSON.stringify(['Listening tests', 'Results', 'Waking', 'Hearing', 'Understanding', 'Answering', 'House speaker speed']), `${n}: test mode first, Results, the four groups, then the speed (${heads})`);
  ok(phone ? (await page.locator('.subpage-title, header h1').first().textContent()).includes('Speaker tests')
    : /Speaker\s*›\s*Tests/.test(await page.locator('.set-crumbs h1').textContent()), `${n}: its title says where it is`);
  const wake = page.locator('[data-test="wake_at_once"]');
  ok((await wake.locator('.st-short').textContent()) === 'On 31 (77%) · Off 9 (56%)', `${n}: a row says on and off, with the share that worked first time (${await wake.locator('.st-short').textContent()})`);
  ok(await page.locator('[data-test="time_and_date"] .st-short').textContent() === 'No requests yet', `${n}: a row with no requests says so`);
  // 7 Dec: three ways of understanding more wordings, each its own switch under Understanding, on.
  for (const id of ['learn_from_retries', 'names_by_sound', 'meaning_match', 'ignore_overheard']) {
    const row = page.locator(`.speaker-tests-understanding [data-test="${id}"]`);
    ok(await row.count() === 1 && await row.locator('input[role="switch"]').isChecked() && await row.locator('.st-info').count() === 1,
      `${n}: ${id} is a switch under Understanding, on, with an ⓘ`);
  }
  // 7 Dec: misheard words. A note for voice notes under Understanding; the note and the firm second try under Answering.
  for (const [group, id] of [['understanding', 'voice_note_context'], ['answering', 'misheard_context'], ['answering', 'firm_second_try']]) {
    const row = page.locator(`.speaker-tests-${group} [data-test="${id}"]`);
    ok(await row.count() === 1 && await row.locator('input[role="switch"]').isChecked() && await row.locator('.st-info').count() === 1,
      `${n}: ${id} is a switch under ${group}, on, with an ⓘ`);
  }
  // 8 Dec: the start of a command said straight after the name, heard from the wake's audio: under Hearing, on, and
  // its row says how many requests had their start filled in.
  // 16 Dec: the four TV switches, on, each with an ⓘ; the row says how many requests the front command acted on.
  for (const [group, id] of [['hearing', 'tv_firm_trim'], ['hearing', 'tv_opening_voice'], ['understanding', 'tv_front_command'], ['answering', 'tv_tell_agent']]) {
    const row = page.locator(`.speaker-tests-${group} [data-test="${id}"]`);
    ok(await row.count() === 1 && await row.locator('input[role="switch"]').isChecked() && await row.locator('.st-info').count() === 1,
      `${n}: ${id} is a switch under ${group}, on, with an ⓘ`);
  }
  ok((await page.locator('[data-test="tv_front_command"] .st-short').textContent()) === 'On 20 (75%) · Off 0 (–) · acted on 4',
    `${n}: the front command's row says how many it acted on (${await page.locator('[data-test="tv_front_command"] .st-short').textContent()})`);
  const gap = page.locator('.speaker-tests-hearing [data-test="gap_free_start"]');
  ok(await gap.count() === 1 && await gap.locator('input[role="switch"]').isChecked() && await gap.locator('.st-info').count() === 1,
    `${n}: gap_free_start is a switch under Hearing, on, with an ⓘ`);
  ok((await gap.locator('.st-short').textContent()) === 'On 40 (75%) · Off 0 (–) · start filled in 14 (0.42 s)',
    `${n}: its row says how many had their start filled in (${await gap.locator('.st-short').textContent()})`);
  ok(await page.locator('[data-test="listen_again"] input').count() === 0, `${n}: the firmware's own is shown, with no switch`);
  ok(await page.locator('[data-test="wake_sound"] input[role="switch"]').isChecked(), `${n}: Home Assistant's wake sound is a real switch, on`);
  // ⓘ: the longer words, behind the button
  const info = wake.locator('.st-info');
  if (phone) {
    await tap(info); await page.waitForTimeout(200);
    ok(await wake.locator('.st-more').isVisible(), `${n}: ⓘ opens what the switch does`);
  } else ok(await info.count() === 1, `${n}: the row has an ⓘ`);
  // a flip is saved at once
  const sw = page.locator('[data-test="turn_guess"] input[role="switch"]');
  await sw.scrollIntoViewIfNeeded();
  await tap(page.locator('[data-test="turn_guess"] .switch-track')); await page.waitForTimeout(600);
  ok(puts.length === 1 && JSON.parse(puts[0]).id === 'turn_guess' && JSON.parse(puts[0]).on === false, `${n}: turning one off saves it (${puts})`);
  ok(!(await page.locator('[data-test="turn_guess"] input[role="switch"]').isChecked()), `${n}: and it shows off`);
  ok((await page.locator('.speaker-tests-summary .st-short').textContent()) === '40 requests, 73% worked first time', `${n}: the last 7 days, all told`);
  ok(/One unclear word before on or off is “turn”: off\./.test(await page.locator('.appearance-note').textContent()), `${n}: a calm line says what changed`);
  // 31 Dec: every command recorded: off until turned on, then until when
  const rec = page.locator('.speaker-tests-hearing [data-test="record_commands"]');
  ok(await rec.count() === 1 && !(await rec.locator('input[role="switch"]').isChecked()) && await rec.locator('.st-info').count() === 1 && await rec.locator('.st-short').textContent() === '0 kept', `${n}: recording every command is off, with an ⓘ`);
  await rec.scrollIntoViewIfNeeded(); await tap(rec.locator('.switch-track')); await page.waitForTimeout(600);
  ok(/^On until .* · 0 kept$/.test(await page.locator('[data-test="record_commands"] .st-short').textContent()), `${n}: turned on, it says until when`);
  // the timed recording: on with an end time, its recordings deletable
  const cap = page.locator('[data-test="unclear_capture"]');
  await cap.scrollIntoViewIfNeeded();
  ok((await cap.locator('.st-short').textContent()) === '3 kept', `${n}: the recordings kept are counted`);
  await tap(cap.locator('.switch-track')); await page.waitForTimeout(600);
  // the time as the browser's own language writes it (CI's is en-US: "03:25 AM")
  ok(/^On until \d\d:\d\d(\s?[AP]M)? · 3 kept$/.test(await page.locator('[data-test="unclear_capture"] .st-short').textContent()), `${n}: turned on, it says until when`);
  await tap(page.locator('.speaker-test-clips button')); await page.waitForTimeout(400);
  await tap(page.locator('button[type="submit"].danger').last()); await page.waitForTimeout(600);
  ok(await page.locator('.speaker-test-clips').count() === 0 && /0 kept/.test(await page.locator('[data-test="unclear_capture"] .st-short').textContent()), `${n}: Delete deletes them`);
  // 1 Jan: a tap far down the page leaves it where it was (a phone was thrown to another section)
  for (const id of ['stt_end', 'record_commands', 'firm_second_try']) {
    const row = page.locator(`[data-test="${id}"]`);
    await row.evaluate((el) => el.scrollIntoView({ block: 'center' })); await page.waitForTimeout(300);
    const top = () => row.evaluate((el) => el.getBoundingClientRect().top);
    const was = await top(), on = await row.locator('input[role="switch"]').isChecked();
    await tap(row.locator('.switch-track')); await page.waitForTimeout(700);
    ok(Math.abs(await top() - was) < 2 && await row.locator('input[role="switch"]').isChecked() === !on, `${n}: ${id} tapped: it changes and the page stays put (${was} → ${await top()})`);
  }
  const fits = await page.evaluate(() => [...document.querySelectorAll('.speaker-tests-page .st-row')].every((r) => r.getBoundingClientRect().right <= innerWidth + 0.5));
  ok(fits, `${n}: every row fits the screen`);
  await page.evaluate(() => scrollTo(0, 0)); await page.waitForTimeout(200);
  await page.screenshot({ path: `${OUT}/speaker-tests-${n}.png`, fullPage: !phone });
  if (phone) {
    await page.evaluate(() => { const el = document.querySelector('.speaker-tests-understanding'); if (el) el.scrollIntoView(); }); await page.waitForTimeout(200);
    await page.screenshot({ path: `${OUT}/speaker-tests-phone-2.png` });
  }
  await page.close();
}
ok(!errs.length, `no page errors (${errs})`);
await fetch(`${BASE}/__speaker_tests`, { method: 'POST' });
await browser.close();
