// A controlled clock for the motion checks. The page's performance.now, Date, timers and requestAnimationFrame stand still until the
// test advances them, so a swipe, a coast or a bounce comes out the same on a busy machine as on an idle one: nothing depends on
// how late a protocol message is delivered. Not a check itself: it lives outside checks/.
//   await clockOn(page)            before page.goto: installs the clock (it runs in real time while the page boots)
//   await freeze(page)             after boot: stops it; page.waitForTimeout(ms) now advances page time by ms (frame by frame)
//   await tick(page, ms)           the same, spelled out
//   await untilTick(page, fn, ms)  asks fn() between steps of page time until it gives something truthy
const real = (ms) => new Promise((r) => setTimeout(r, ms));
export async function tick(page, ms) {
  for (let left = ms; left > 0; left -= 100) {
    await page.clock.runFor(Math.min(left, 100));
    for (let w = 0; page.__pend?.size && w < 25; w += 1) await real(2);          // an API call in flight lands (in real time) before page time goes on, whatever the machine's speed
    await real(3);                                                               // and a breath lets promises settle
  }
}
export async function untilTick(page, fn, ms = 8000) {
  for (let t = 0; t <= ms; t += 100) { try { const v = await fn(); if (v) return v; } catch (e) { /* not yet */ } await tick(page, 100); }
  return false;
}
export async function clockOn(page) {
  const pend = new Set(), done = (r) => pend.delete(r);
  page.on('request', (r) => { if (['fetch', 'xhr'].includes(r.resourceType()) && r.url().includes('/api/')) pend.add(r); });
  page.on('requestfinished', done); page.on('requestfailed', done);
  page.__pend = pend;
  await page.clock.install();
}
export async function freeze(page) {
  // The page's clock keeps running in real time until it is paused, and pauseAt refuses a time already past: on a busy machine the
  // 500 ms ahead had gone by before the call arrived ("Cannot fast-forward to the past"). Ask again, further ahead each time.
  for (let ahead = 500; ; ahead *= 2) {
    try { await page.clock.pauseAt(new Date(await page.evaluate(() => Date.now()) + ahead)); break; }
    catch (e) { if (!/past/.test(String(e.message)) || ahead > 16000) throw e; }
  }
  page.waitForTimeout = (ms) => tick(page, ms);
}
// A mark that has just moved in the list glides, and a mood changes its colours, on CSS transitions, which run on the browser's own clock:
// wait (in real time) until none is running, so a position read is the one the physics set.
export async function calmCss(page) {
  for (let i = 0; i < 100; i += 1) {
    const gliding = await page.evaluate(() => [...document.querySelectorAll('.void-field > .agent-mark')].some((e) => e.style.translate && e.style.translate !== '0px 0px')
      || document.getAnimations().some((a) => a instanceof CSSTransition && a.playState === 'running' && a.effect?.target?.closest?.('.void-field')));
    if (!gliding) return;
    await real(30);
  }
}
