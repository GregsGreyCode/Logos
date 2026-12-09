// Where a conversation opens (9 Dec: "usually we want to be taken to the bottom of a conversation when it's reopened
// unless it's more than the first time which means we're probably going back and forth between conversations").
// The first time: its end. Left scrolled up and opened again a moment later: where it was. Something new said in it
// meanwhile, or the page loaded afresh: its end again.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(BASE + '#/chat/gary'); await page.waitForSelector('.mx-turn');
await page.evaluate(() => { for (let i = 0; i < 40; i++) window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: `Line ${i + 1} of a long talk, with enough words to take some room.` }, i % 2 ? '@gary:test' : undefined); });
await page.waitForTimeout(800);
const fromEnd = () => page.evaluate(() => { const l = document.querySelector('.log'); return Math.round(l.scrollHeight - l.scrollTop - l.clientHeight); });
ok(await fromEnd() < 80, `opened the first time: at its end (${await fromEnd()} px from it)`);
await page.evaluate(() => { const l = document.querySelector('.log'); l.scrollTop = Math.max(0, l.scrollHeight - l.clientHeight - 900); });
await page.waitForTimeout(300);
const left = await fromEnd();
ok(left > 600, `scrolled up (${left} px from the end)`);
await page.evaluate(() => { location.hash = '#/chat/gary/thread/new'; }); await page.waitForTimeout(900);
await page.evaluate(() => { location.hash = '#/chat/gary'; }); await page.waitForSelector('.mx-turn'); await page.waitForTimeout(900);
const back = await fromEnd();
ok(Math.abs(back - left) < 60, `opened again after another conversation: where it was left (${back} / ${left} px from the end)`);
// Something new is said while away: its end.
await page.evaluate(() => { location.hash = '#/chat/gary/thread/new'; }); await page.waitForTimeout(900);
await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'Something new.' }));
await page.evaluate(() => { location.hash = '#/chat/gary'; }); await page.waitForSelector('.mx-turn'); await page.waitForTimeout(900);
ok(await fromEnd() < 80, `something new was said meanwhile: at its end (${await fromEnd()})`);
// A fresh page: its end.
await page.evaluate(() => { const l = document.querySelector('.log'); l.scrollTop = 0; }); await page.waitForTimeout(200);
await page.reload(); await page.waitForSelector('.mx-turn'); await page.waitForTimeout(900);
ok(await fromEnd() < 80, `the page loaded afresh: at its end (${await fromEnd()})`);
ok(!errs.length, `no page errors ${errs.join(' | ')}`);
await browser.close();
