// The pictures in README.md (docs/images/readme/*.png), taken from the screen checks' fake server (tests/ui/serve.py), so
// they show made-up people and data only. Re-run it when a screen they show has changed:
//   python3 tests/ui/serve.py . 8779 &       (stop it afterwards)
//   PORT=8779 CHROME=<chrome> node tests/ui/tools/readme_shots.mjs docs/images/readme [name,name]
// Sizes are the ones the pictures have always had. Phones are 2x only where the picture is (home, routines).
import { createRequire } from 'module';
import fs from 'fs';
import { routeAll } from '../widget-fixtures.mjs';
const require = createRequire(new URL('../checks/', import.meta.url));
const { chromium } = require('playwright-core');
const OUT = process.argv[2] || 'readme-shots';
const ONLY = process.argv[3] ? process.argv[3].split(',') : null;
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const STILL = '*, *::before, *::after { transition: none !important; animation-duration: 0s !important; animation-delay: 0s !important; caret-color: transparent !important; }';

// name: [width, height, scale, phone?, route, extra (page => ...), clip selector]
const SHOTS = {
  'home-desktop': [1440, 1000, 1, false, '#/home'],
  'home-phone': [390, 844, 2, true, '#/home'],
  'agents-phone': [412, 915, 1, true, '#/chat'],
  'calendar-desktop': [1280, 900, 1, false, '#/calendar/month'],
  'routines-desktop': [1440, 900, 1, false, '#/routines'],
  'routines-phone': [390, 844, 2, true, '#/routines'],
  'skills-desktop': [1440, 900, 1, false, '#/skills/home'],
  'people-desktop': [1440, 900, 1, false, '#/people'],
  'permissions-desktop': [1440, 900, 1, false, '#/settings/permissions'],
  'households-desktop': [1440, 900, 1, false, '#/people'],
  'widgets-desktop': [1440, 900, 1, false, '#/home', async (page) => { await routeAll(page, { widgets: ['backups', 'downloads', 'proxmox', 'adblock', 'playing', 'bookmarks', 'ask'] }); }],
  'speaker-voices-desktop': [1440, 900, 1, false, '#/agents/household/settings'],
  'local-vs-cloud': [1440, 900, 1, false, '#/models/manage', async (page) => {
    // the same two agents and token counts local_vs_cloud.mjs uses
    const agent = (name, display, prompt, completion) => ({ name, display_name: display, test: false, fallbacks: [], month_usd: 0, limit_usd: 0,
      left_usd: 0, projected_usd: 0, over: false, now: { kind: 'local', label: 'Local model' },
      current: { provider: 'lm-studio', model: 'qwen/qwen3.6-35b-a3b', kind: 'local', since: null, last_call: null },
      models: [{ provider: 'lm-studio', model: 'qwen/qwen3.6-35b-a3b', kind: 'local', requests: 10, prompt_tokens: prompt, completion_tokens: completion, cached_tokens: 0, usd: 0 }] });
    await page.route('**/api/v2/models', async (r) => { const d = await (await r.fetch()).json();
      d.agents = [agent('gary', "Gary's agent", 60_000_000, 2_000_000), agent('household', 'Household agent', 30_000_000, 1_000_000)]; await r.fulfill({ json: d }); });
  }, 'section[aria-label="Local vs cloud"]'],
  'health-desktop': [1440, 900, 1, false, '#/settings/health'],
  'updates-desktop': [1440, 900, 1, false, '#/settings/updates'],
  'activity-desktop': [1440, 900, 1, false, '#/agents/gary/activity'],
};

// A machine with no colour emoji font draws the weather and a few other icons as empty boxes. EMOJI_FONT=<path to a colour
// emoji font, e.g. NotoColorEmoji.ttf> serves it to the page as a fallback, so the pictures show the icons.
const EMOJI = process.env.EMOJI_FONT ? fs.readFileSync(process.env.EMOJI_FONT) : null;
const EMOJI_CSS = `@font-face { font-family: ReadmeEmoji; src: url(/__emoji.ttf); }
  :root { --font-body: Inter, ReadmeEmoji, system-ui, -apple-system, "Segoe UI", sans-serif; --font-display: "Space Grotesk", Inter, ReadmeEmoji, system-ui, sans-serif; }`;

const browser = await chromium.launch({ executablePath: process.env.CHROME });
for (const [name, [w, h, scale, phone, route, extra, clip]] of Object.entries(SHOTS)) {
  if (ONLY && !ONLY.includes(name)) continue;
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: scale, isMobile: phone, hasTouch: phone, serviceWorkers: 'block' });
  const page = await ctx.newPage();
  if (extra) await extra(page);
  if (EMOJI) await page.route('**/__emoji.ttf', (r) => r.fulfill({ body: EMOJI, contentType: 'font/ttf' }));
  await page.goto(BASE + route);
  await page.waitForTimeout(2500);
  await page.addStyleTag({ content: STILL + (EMOJI ? EMOJI_CSS : '') });
  if (EMOJI) await page.evaluate(() => document.fonts.load('16px ReadmeEmoji', '\u2600\ufe0f'));
  await page.waitForTimeout(300);
  const path = `${OUT}/${name}.png`;
  if (clip) await page.locator(clip).first().screenshot({ path }); else await page.screenshot({ path });
  console.log('took ' + path);
  await ctx.close();
}
await browser.close();
