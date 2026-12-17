// Wide-screen space review, 11 Dec: at 1920x1080 and 1366x768 (16:9, what a desktop or laptop is) a page uses the width it has.
// Found by measuring every page: the agent's settings had three 400 px columns of 557, 1241 and 93 px (CSS columns cannot
// balance blocks that are never split), controls 600 px from their words, a dropdown cutting "(default)" off. Per page:
//   1 nothing spills sideways · 2 the page's words and controls cover most of its width, no wide empty band beside them
//   3 blocks laid out in columns are balanced (shortest column at least 60% of the tallest; no gap above 40 px inside one)
//   4 if the page scrolls, no column stops short of 70% of the content · 5 a control is not far from its words
//   6 a dropdown shows its chosen option whole · 7 no page errors.
// Pages built as one narrow block on purpose (Your account, the routine builder) are not listed. Screenshots: $OUT/wide/space-*.png.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const OUT = `${process.argv[2] || 'tests/ui/out'}/wide`;
const PAGES = [
  ['agent-gary-settings', '#/agents/gary/settings', '.agent-settings .st-blocks'],
  ['agent-household-settings', '#/agents/household/settings', '.agent-settings .st-blocks', true],
  ['settings-appearance', '#/settings/appearance', '.st-blocks'],
  ['settings-notifications', '#/settings/notifications', '.st-blocks'],
  ['settings-permissions', '#/settings/permissions', '.st-blocks'],
  ['people', '#/people'], ['skills', '#/skills'], ['vault', '#/vault'], ['advisor', '#/advisor'], ['noticeboard', '#/noticeboard'],
  ['home', '#/home'], ['models', '#/models'], ['calendar', '#/calendar'],
];
const TEXT = 'name: household\ndisplay_name: Household\nmodel:\n  provider: lmstudio\n  default: qwen/qwen3.6-35b-a3b\n';

const measure = () => {
  const vw = document.documentElement.clientWidth, vh = innerHeight;
  const view = document.getElementById('view'), vr = view.getBoundingClientRect();
  const vis = (e) => { const s = getComputedStyle(e); if (s.visibility === 'hidden' || s.display === 'none' || +s.opacity === 0) return false; const r = e.getBoundingClientRect(); return r.width > 1 && r.height > 1; };
  // what a person reads or uses: text runs and controls (the help panel counts; off-screen live regions and the hidden tables do not)
  const ink = [];
  const walker = document.createTreeWalker(view, NodeFilter.SHOW_TEXT);
  for (let n; (n = walker.nextNode());) {
    if (!n.textContent.trim()) continue;
    const p = n.parentElement; if (!p || !vis(p) || p.closest('[hidden], .side-nav, nav.sidebar') || (p.checkVisibility && !p.checkVisibility())) continue;
    const rg = document.createRange(); rg.selectNodeContents(n);
    for (const r of rg.getClientRects()) if (r.width > 1 && r.left > -100) ink.push({ l: r.left, r: r.right });
  }
  for (const e of view.querySelectorAll('input:not([type=hidden]), select, textarea, button, img, svg, canvas, video, .switch, [role=switch]')) {
    if (!vis(e) || e.closest('[hidden]') || (e.checkVisibility && !e.checkVisibility())) continue;
    const r = e.getBoundingClientRect(); if (r.left > -100) ink.push({ l: r.left, r: r.right });
  }
  const L = Math.max(0, Math.floor(vr.left)), R = Math.min(vw, Math.ceil(vr.right));
  const cov = new Uint8Array(vw + 1);
  for (const i of ink) for (let x = Math.max(L, Math.floor(i.l)); x < Math.min(R, Math.ceil(i.r)); x++) cov[x] = 1;
  let band = 0, run = 0;
  for (let x = L; x < R; x++) { if (!cov[x]) { run++; band = Math.max(band, run); } else run = 0; }
  const inkW = ink.length ? Math.max(...ink.map((i) => i.r)) - Math.min(...ink.map((i) => i.l)) : 0;
  // blocks in columns
  const cols = [];
  for (const host of document.querySelectorAll('.st-blocks')) {
    if (!vis(host)) continue;
    const hr = host.getBoundingClientRect();
    // A "More …" fold button is a row of its own under the columns (it spans them), not a block in one (14 Dec).
    const kids = [...host.children].filter((k) => vis(k) && !k.matches('.st-fold') && k.getBoundingClientRect().width < hr.width * 0.8);
    const byX = new Map();
    for (const k of kids) { const r = k.getBoundingClientRect(); const x = Math.round(r.left / 8); if (!byX.has(x)) byX.set(x, []); byX.get(x).push(r); }
    if (byX.size < 2) continue;
    const cs = [...byX.values()].map((rs) => { rs.sort((a, b) => a.top - b.top); let gap = 0;
      for (let i = 1; i < rs.length; i++) gap = Math.max(gap, rs[i].top - rs[i - 1].bottom);
      return { bottom: Math.round(Math.max(...rs.map((r) => r.bottom)) + scrollY - (hr.top + scrollY)), gap: Math.round(gap) }; });
    cols.push({ cls: host.className.toString().split(' ').slice(0, 3).join('.'), cs });
  }
  // a control beside its words
  const rows = [];
  for (const row of view.querySelectorAll('.st-row')) {
    if (!vis(row)) continue;
    const main = row.querySelector(':scope > .st-main') || row; const text = main.querySelector('.st-text'); const ctl = main.querySelector(':scope > .st-control');
    if (!text || !ctl || !vis(ctl)) continue;
    const tr = []; const tw = document.createTreeWalker(text, NodeFilter.SHOW_TEXT);
    for (let t; (t = tw.nextNode());) { if (!t.textContent.trim() || !vis(t.parentElement)) continue; const rg = document.createRange(); rg.selectNodeContents(t); tr.push(...[...rg.getClientRects()].filter((r) => r.width > 1)); }
    if (!tr.length) continue;
    // A row no wider than a phone-to-laptop list (label left, control right) cannot strand its control: only rows a wide screen
    // stretches count (14 Dec: with the descriptions gone from the rows, a short label in a 680 px list is a long gap by design).
    if (row.getBoundingClientRect().width <= 700) continue;
    const c = ctl.getBoundingClientRect();
    if (Math.abs(c.top - tr[0].top) > 60) continue;           // under the words: not side by side
    rows.push({ gap: Math.round(c.left - Math.max(...tr.map((r) => r.right))), title: (row.querySelector('.st-title')?.textContent || '').slice(0, 30) });
  }
  rows.sort((a, b) => b.gap - a.gap);
  // a dropdown's chosen option, whole
  const cv = document.createElement('canvas').getContext('2d');
  const clipped = [];
  for (const s of view.querySelectorAll('select.st-select')) {
    if (!vis(s)) continue; const cs = getComputedStyle(s); cv.font = `${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
    const t = s.selectedOptions[0]?.text || ''; const need = Math.ceil(cv.measureText(t).width), have = s.clientWidth - 44;
    if (need > have + 2) clipped.push(`${t} ${need}>${have}`);
  }
  const sh = document.documentElement.scrollHeight;
  return { vw, vh, sh, scrolls: sh > vh + 4, sideways: document.documentElement.scrollWidth > vw + 1,
    cover: Math.round(100 * inkW / (R - L)), bandPct: Math.round(100 * band / (R - L)), cols, row: rows[0] || null, clipped };
};

const browser = await chromium.launch({ executablePath: process.env.CHROME });
for (const [w, h] of [[1920, 1080], [1366, 768]]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: h } });
  const page = await ctx.newPage(); const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  // The household agent's page, with whoever manages Logos reading its Definition (as agent_settings_window.mjs does).
  await page.route('**/api/v2/agents/household/settings', async (route) => {
    if (route.request().method() !== 'GET') return route.continue();
    const r = await route.fetch(); const d = await r.json();
    d.definition = { files: ['household.yaml', 'Settings'], text: TEXT };
    await route.fulfill({ response: r, json: d });
  });
  for (const [name, hash, wait] of PAGES) {
    errs.length = 0;
    await page.goto(BASE + hash);
    if (wait) await page.waitForSelector(wait).catch(() => {});
    await page.waitForTimeout(name === 'home' || name === 'calendar' ? 2500 : 1800);
    await page.mouse.move(w - 400, h - 2);
    const m = await page.evaluate(measure);
    await page.screenshot({ path: `${OUT}/space-${name}-${w}.png`, fullPage: true });
    const tag = `${name} ${w}x${h}`;
    ok(!m.sideways, `${tag}: nothing spills sideways`);
    // Notifications: one list across the width (13 Dec: no Agent conversations column beside it); a row's time sits at
    // its right end, so the fake data's short lines leave a wide gap before it.
    // An agent's settings: two columns capped in width, so a control stays near its words; with the side menu as a rail
    // the page has about 150 px more, which is left beside them (the help panel's place).
    const [minCover, maxBand] = name === 'noticeboard' ? [70, 50] : /^agent-.*-settings$/.test(name) ? [70, 31] : [70, 25];
    ok(m.cover >= minCover && m.bandPct <= maxBand, `${tag}: it uses its width (content covers ${m.cover}%, widest empty band ${m.bandPct}%)`);
    for (const c of m.cols) {
      const bs = c.cs.map((x) => x.bottom), lo = Math.min(...bs), hi = Math.max(...bs);
      ok(lo >= 0.6 * hi, `${tag}: ${c.cls} columns are balanced (${bs.join(' / ')} px)`);
      ok(c.cs.every((x) => x.gap <= 40), `${tag}: ${c.cls} has no gap above 40 px inside a column (${c.cs.map((x) => x.gap).join(' / ')})`);
      if (m.scrolls) ok(lo >= 0.7 * hi, `${tag}: it scrolls, so no column stops short of 70% (${bs.join(' / ')} px)`);
    }
    ok(!m.row || m.row.gap <= 420, `${tag}: a control is near its words (worst ${m.row ? `${m.row.title} ${m.row.gap}` : 'none'} px)`);
    ok(m.clipped.length === 0, `${tag}: dropdowns show their choice whole ${m.clipped.join(' | ')}`);
    ok(errs.length === 0, `${tag}: no page errors ${errs.join(' | ')}`);
    if (name === 'agent-gary-settings' && w === 1920) ok(!m.scrolls, `${tag}: the page fits the screen (${m.sh} px high)`);
  }
  await ctx.close();
}
// Two columns on a very wide screen: agent settings and Appearance keep their blocks level.
{
  const page = await browser.newPage({ viewport: { width: 2560, height: 1440 } });
  for (const [name, hash] of [['agent-gary-settings', '#/agents/gary/settings'], ['settings-appearance', '#/settings/appearance']]) {
    await page.goto(BASE + hash); await page.waitForSelector('.st-blocks'); await page.waitForTimeout(1500);
    const m = await page.evaluate(measure);
    await page.screenshot({ path: `${OUT}/space-${name}-2560.png`, fullPage: true });
    for (const c of m.cols) { const bs = c.cs.map((x) => x.bottom); ok(Math.min(...bs) >= 0.6 * Math.max(...bs) && c.cs.every((x) => x.gap <= 40), `${name} 2560: columns balanced (${bs.join(' / ')} px)`); }
  }
}
await browser.close();
