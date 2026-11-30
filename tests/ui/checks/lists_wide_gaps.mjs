// Greg, 30 Nov: on a very wide screen the full Lists widget left a big gap under a short list (Shopping) before the one
// below it (Wedding): its grid rows were as tall as their tallest list. Now each list sits right under the one above it.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const items = (n, w) => Array.from({ length: n }, (_, i) => `- [ ] ${w} ${i + 1}`).join('\n');
const TEXT = `# Shared lists\n## Shopping list\n<!-- todo.shopping -->\n${items(2, 'thing')}\n## To-do\n<!-- todo.todo -->\n${items(14, 'job')}\n`
  + `## Wedding\n<!-- todo.wedding -->\n${items(3, 'task')}\n## Garden\n<!-- todo.garden -->\n${items(9, 'plant')}\n## Books\n<!-- todo.books -->\n${items(2, 'book')}\n`;
const page = await browser.newPage({ viewport: { width: 2560, height: 1400 } });
await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json();
  me.prefs.widgets = ['lists']; me.prefs.widgets_v2 = true; me.prefs.widget_sizes = { lists: 'full' };
  me.prefs.widget_grid = { lists: { x: 0, y: 0, w: 5, h: 0 } }; await r.fulfill({ json: me }); });
await page.route('**/api/v2/agents/household/brain/page*', (r) => r.fulfill({ json: { path: 'lists.md', title: 'Shared lists', text: TEXT } }));
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/home`); await page.waitForTimeout(2500);
const boxes = await page.$$eval('.home-lists-row.full > .home-list-card', (els) => els.map((e) => { const b = e.getBoundingClientRect(); return [Math.round(b.x), Math.round(b.y), Math.round(b.bottom)]; }));
ok(boxes.length >= 5, `the lists are shown full (${boxes.length})`);
let worst = 0;
for (const [x, , bottom] of boxes) {
  const below = boxes.filter(([x2, y2]) => Math.abs(x2 - x) < 4 && y2 > bottom - 1).sort((a, b) => a[1] - b[1])[0];
  if (below) worst = Math.max(worst, below[1] - bottom);
}
ok(boxes.some(([x], i) => boxes.some(([x2], j) => i !== j && Math.abs(x - x2) < 4)), 'at least two lists share a column');
ok(worst <= 14, `a list sits right under the one above it (largest gap ${worst} px)`);
await browser.close();
