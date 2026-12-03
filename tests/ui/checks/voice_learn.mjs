// Settings › Your voice › Help the speaker learn (2 Dec): the opt-in switch (off by default, explained), the list of
// what was kept (one line each: time, what was heard; its sheet has why, play, correct, Delete, Not me; Delete all
// last), switching off offers to delete, the words it learned (removable), "How the speaker is doing" (behind ⓘ),
// and for an admin the wake words' tuning (3 Dec: the same rows as every Settings page). Since 3 Dec (voice-page.js)
// these are under Your voice's Learning tab, the tuning under its Wake words tab.
import { createRequire } from 'module';
import { mkdirSync, copyFileSync } from 'fs';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const SHOTS = process.env.SHOTS || '';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const SUMMARY = { samples: 60, learned: 55, speaker: 55, threshold: 0.56, speaker_threshold: 0.52, own: [0.81, 0.93], others: 120, others_top: 0.43,
  tested_others: 0, state: 'active', progress: { labelled: 55, days: 4, window: 50, hits: 50, rate: 1, held: 0, ready: true, missing: [] } };

function wav() {           // a tenth of a second of silence
  const n = 1600, b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVE', 8); b.write('fmt ', 12); b.writeUInt32LE(16, 16);
  b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22); b.writeUInt32LE(16000, 24); b.writeUInt32LE(32000, 28); b.writeUInt16LE(2, 32);
  b.writeUInt16LE(16, 34); b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  return b;
}

async function open(mob, admin) {
  const ctx = await browser.newContext({ viewport: mob ? { width: 412, height: 915 } : { width: 1440, height: 1000 }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const now = Date.now() / 1000;
  const st = { errs: [], on: false, puts: [], played: 0, deleted: [], notme: 0, patched: [], all: 0, removedWord: 0, reset: 0,
    clips: [
      { id: 'a1b2c3d4e5f60718', at: now - 300, heard: 'turn of the kitchen lights', said: null, agent: 'household', wake: 'name', outcome: 'ok', signals: ['repeated'], seconds: 1.8, misheard: true },
      { id: 'b1b2c3d4e5f60718', at: now - 4000, heard: 'add milk to the shopping list', said: null, agent: 'household', wake: 'recheck', outcome: 'ok', signals: [], seconds: 2.4, misheard: false },
      { id: 'c1b2c3d4e5f60718', at: now - 90000, heard: 'call zoey', said: 'call Zoé', agent: 'finn', wake: 'followup', outcome: 'ok', signals: [], seconds: 1.2, misheard: true }] };
  page.on('pageerror', (e) => st.errs.push(e.message));
  await page.route('**/api/v2/voiceprint', (r) => r.fulfill({ json: { on: true, enrolled: true, summary: SUMMARY, seconds: 25, need: 6, admin,
    rules: { samples: 50, days: 3, window: 50, rate: 0.99, off: 0.95 }, prompt: 'Read this aloud.' } }));
  await page.route('**/api/v2/voiceprint/people', (r) => r.fulfill({ json: { people: [] } }));
  await page.route('**/api/v2/voice-learn', (r) => {
    if (r.request().method() === 'PUT') {
      const b = r.request().postDataJSON(); st.puts.push(b); st.on = b.on;
      const deleted = !b.on && b.delete ? st.clips.length : 0; if (deleted) st.clips = [];
      return r.fulfill({ json: { on: b.on, deleted } });
    }
    return r.fulfill({ json: { on: st.on, available: true, clips: st.on || st.clips.length ? st.clips : [], admin,
      doing: { week: '2026-W49', turns: 42, misheard: 3, rate: 0.071, wake_misses: 2, kept: st.clips.length },
      proposals: [{ key: 'k1', word: 'Zoé', heard_as: 'zoey', count: 2 }], rules: { days: 90, max_clips: 300, max_mb: 60 } } });
  });
  await page.route('**/api/v2/voice-learn/clips', (r) => { st.all += 1; st.clips = []; return r.fulfill({ json: { ok: true, deleted: 3 } }); });
  await page.route('**/api/v2/voice-learn/clips/*/audio', (r) => { st.played += 1; return r.fulfill({ body: wav(), contentType: 'audio/wav' }); });
  await page.route('**/api/v2/voice-learn/clips/*/not-me', (r) => { st.notme += 1; const id = r.request().url().split('/').at(-2);
    st.clips = st.clips.filter((c) => c.id !== id); return r.fulfill({ json: { ok: true, summary: SUMMARY } }); });
  await page.route('**/api/v2/voice-learn/clips/*', (r) => {
    const id = r.request().url().split('/').at(-1);
    if (r.request().method() === 'DELETE') { st.deleted.push(id); st.clips = st.clips.filter((c) => c.id !== id); return r.fulfill({ json: { ok: true } }); }
    const b = r.request().postDataJSON(); st.patched.push(b.said);
    const c = st.clips.find((x) => x.id === id); Object.assign(c, { said: b.said, misheard: true });
    return r.fulfill({ json: { clip: c, added_words: ['Zoé'] } });
  });
  await page.route('**/api/v2/voice-learn/words/*', (r) => { st.removedWord += 1; return r.fulfill({ json: { ok: true } }); });
  await page.route('**/api/v2/voice-learn/wake', (r) => r.fulfill(admin ? { json: { phrases: [
    { id: 'hey_finn', phrase: 'Hey Finn', agent: 'finn', base: 0.1, threshold: 0.08, boost: 1, lowest: 0.07, highest: 0.25, max_boost: 2, why: 'missed',
      wakes: 31, misses: 4, false: 0, maybes: 6, recent: [{ kind: 'retry', at: now - 7200, loud: -38.2, room: -61, gain: 12 }, { kind: 'words', at: now - 90000 }] },
    { id: 'finn', phrase: 'Finn', agent: 'finn', base: 0.25, threshold: 0.25, boost: 1, lowest: 0.17, highest: 0.4, max_boost: 2, why: null,
      wakes: 3, misses: 0, false: 1, maybes: 0, recent: [{ kind: 'false', at: now - 3600 }] }] } } : { json: { admin: false, phrases: [{ phrase: 'Hey Finn', agent: 'finn' }] } }));
  await page.route('**/api/v2/voice-learn/wake/reset', (r) => { st.reset += 1; return r.fulfill({ json: { ok: true } }); });
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/settings/voice`); await page.waitForTimeout(2500);
  await tab(page, 'Learning');
  return { page, ctx, st };
}
async function tab(page, name) { await page.getByRole('tab', { name, exact: true }).click(); await page.waitForTimeout(200); }
const shot = async (page, name, full = true) => {
  await page.screenshot({ path: `${OUT}/${name}`, fullPage: full });
  if (SHOTS) { mkdirSync(SHOTS, { recursive: true }); copyFileSync(`${OUT}/${name}`, `${SHOTS}/${name}`); }
};
const confirm = async (page) => { await page.locator('.ask-panel:not(.pick-panel) button[type=submit]').click(); await page.waitForTimeout(500); };
const sheetOf = async (page, row) => { await page.locator('.pick-panel').waitFor({ state: 'detached', timeout: 3000 }).catch(() => {}); await row.locator('.st-open').click(); await page.waitForTimeout(300); return page.locator('.pick-panel'); };

// Phone, not an admin: off by default, explained; switching on.
let { page, ctx, st } = await open(true, false);
const sec = page.locator('section[aria-label="Help the speaker learn"]');
const sw = sec.locator('#vl-on');
ok(await sec.count() === 1 && !(await sw.isChecked()), 'a "Help the speaker learn my voice" switch, off by default');
const txt = await sec.textContent();
ok(/Help the speaker learn my voice/.test(txt) && /Only you can listen/.test(txt) && /deleted after 90 days/.test(txt) && /never kept/.test(txt), `it says plainly what is kept and for how long (${txt.slice(0, 160)})`);
ok(/This week: 42 things said to the speaker, 3 likely misheard \(7%\), 2 missed wake words/.test(await sec.locator('.vl-doing').textContent())
  && /42 said, 3 likely misheard/.test(await sec.locator('.vl-doing-row .st-short').textContent()), 'How the speaker is doing, in one line (the whole sentence behind ⓘ)');
await sec.locator('.switch').click(); await page.waitForTimeout(600);
ok(st.puts.at(-1) && st.puts.at(-1).on === true && await sw.isChecked(), 'switching on is saved');
await page.reload(); await page.waitForTimeout(2500);
await tab(page, 'Learning');
const rows = sec.locator('.vl-clip');
ok(await rows.count() === 3, `the kept clips are listed (${await rows.count()})`);
const r0 = await rows.first().textContent();
ok(/turn of the kitchen lights/.test(r0) && /likely misheard/.test(r0) && /\d\d:\d\d/.test(r0), `one line each: when, what was heard, likely misheard (${r0})`);
let sh = await sheetOf(page, rows.first());
const s0 = await sh.textContent();
ok(/likely misheard: said again/.test(s0) && /woken by name/.test(s0) && /1\.8 s/.test(s0), `its sheet says why it is likely misheard, how it woke, how long (${s0.slice(0, 120)})`);
ok(/call zoey/.test(await rows.nth(2).textContent()) && /call Zoé/.test(await rows.nth(2).textContent()), 'a corrected one shows what was really said');
ok(await sec.locator('.vl-word', { hasText: 'Zoé' }).count() === 1, 'the words it learned are listed');
await shot(page, 'voice-learn-phone.png');
const fits = await page.$$eval('section[aria-label="Help the speaker learn"] *', (els) => els.every((e) => e.getBoundingClientRect().right <= innerWidth + 1));
ok(fits, 'everything fits the phone\'s width');

// Play, correct, delete, not me, remove a word.
await sh.locator('.vl-play').click(); await page.waitForTimeout(600);
ok(st.played >= 1, 'play fetches the recording');
await sh.locator('.pick-close').click(); await page.waitForTimeout(300);
sh = await sheetOf(page, rows.nth(1));
await sh.locator('button', { hasText: 'Correct' }).click(); await page.waitForTimeout(200);
await page.locator('.form-sheet.vl-edit .vl-said').fill('add oat milk to the shopping list');
await page.locator('.form-sheet.vl-edit .fs-save').click(); await page.waitForTimeout(500);
ok(st.patched.at(-1) === 'add oat milk to the shopping list' && /add oat milk/.test(await rows.nth(1).textContent()) && /now hear Zoé right/.test(txt + await sec.textContent()), 'a correction is saved and shown');
sh = await sheetOf(page, rows.nth(2));
await sh.locator('button', { hasText: /^Delete$/ }).click(); await page.waitForTimeout(500);
ok(st.deleted.includes('c1b2c3d4e5f60718') && await rows.count() === 2, 'Delete removes one');
sh = await sheetOf(page, rows.first());
await sh.locator('button', { hasText: 'Not me' }).click(); await page.waitForTimeout(300);
await confirm(page);
ok(st.notme === 1 && await rows.count() === 1 && /voice print was told/.test(await sec.textContent()), '"Not me" asks, deletes it and tells the voice print');
await sec.locator('.vl-word button', { hasText: 'Remove' }).click(); await page.waitForTimeout(400);
ok(st.removedWord === 1 && await sec.locator('.vl-word').count() === 0, 'a learned word can be removed');
await tab(page, 'Wake words');
ok(await page.locator('section[aria-label="Wake word sensitivity"]').isHidden(), 'only an admin sees the wake words\' tuning');
await tab(page, 'Learning');

// Switching off offers to delete what is kept.
await sec.locator('.switch').click(); await page.waitForTimeout(300);
ok(/Delete what is kept/.test(await page.locator('.ask-panel').textContent()), 'switching off asks whether to delete what is kept');
await confirm(page);
ok(st.puts.at(-1).on === false && st.puts.at(-1).delete === true && await rows.count() === 0 && /deleted/.test(await sec.textContent()), 'off, and deleted');
ok(st.errs.length === 0, `no page errors on the phone ${st.errs.join('|')}`);
await ctx.close();

// Desktop, as an admin: the wake words.
({ page, ctx, st } = await open(false, true));
st.on = true; await page.reload(); await page.waitForTimeout(2500);
await tab(page, 'Wake words');
const wk = page.locator('section[aria-label="Wake word sensitivity"]');
const wt = await wk.textContent();
ok(await wk.isVisible() && /Hey Finn/.test(wt) && /0\.08 \(set 0\.10\)/.test(wt) && /limits 0\.07–0\.25/.test(wt) && /4 missed/.test(wt), `an admin sees each name's strictness and limits (${wt.slice(0, 200)})`);
ok(/said again · loudest -38 dBFS, room -61 dBFS, raised 12 dB/.test(wt) && /false wake/.test(wt), 'and the recent misses, as levels only');
await tab(page, 'Learning');
await page.locator('section[aria-label="Help the speaker learn"]').evaluate((e) => e.scrollIntoView({ block: 'start' }));
await page.waitForTimeout(300);
await shot(page, 'voice-learn-desktop.png', false);
await tab(page, 'Wake words');
await wk.evaluate((e) => e.scrollIntoView({ block: 'start' }));
await page.waitForTimeout(300);
await shot(page, 'voice-learn-desktop-wake.png', false);
await wk.locator('.st-row', { hasText: 'Reset tuning' }).locator('button.st-btn').click(); await page.waitForTimeout(300);
await confirm(page);
ok(st.reset === 1, 'the tuning can be reset, after asking');
await tab(page, 'Learning');
await page.locator('section[aria-label="Help the speaker learn"] button', { hasText: 'Delete all' }).click(); await page.waitForTimeout(300);
await confirm(page);
ok(st.all === 1 && await page.locator('section[aria-label="Help the speaker learn"] .vl-clip').count() === 0, 'Delete all, after asking');
ok(st.errs.length === 0, `no page errors on the desktop ${st.errs.join('|')}`);
await browser.close();
