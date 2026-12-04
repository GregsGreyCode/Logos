// Wait for a condition instead of a fixed pause (flaky checks, 4 Dec: a fixed waitForTimeout before an assertion passes
// alone and fails when the machine is busy). until(fn, ms) asks fn every 100 ms until it gives something truthy (a throw
// counts as "not yet") and returns that, or false after ms. The check then asserts on what it gets, as before.
// Not a check itself: it lives outside checks/.
export async function until(fn, ms = 8000) {
  const end = Date.now() + ms;
  for (;;) {
    try { const v = await fn(); if (v) return v; } catch (e) { /* not yet */ }
    if (Date.now() >= end) return false;
    await new Promise((r) => setTimeout(r, 100));
  }
}

// Wait until an element's own animations (and its children's) have run, so where it is measured is where it stays: a card
// that slides in measured mid-slide is a few pixels off (page_updates, 4 Dec).
export async function still(locator, ms = 8000) {
  await locator.waitFor({ timeout: ms });
  await locator.evaluate((e) => Promise.all(e.getAnimations({ subtree: true }).map((a) => a.finished.catch(() => {}))));
}
