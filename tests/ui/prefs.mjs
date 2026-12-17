// Saved settings for a check: the person's prefs as the server gives them, with some overridden.
//   await withPrefs(ctxOrPage, { animations: 'off' })     before page.goto
// (Logos's own Motion and Animations settings decide what moves; the device's reduce-motion hint does not.)
export async function withPrefs(target, prefs) {
  await target.route('**/api/v2/me', async (route) => {
    const r = await route.fetch(); const d = await r.json();
    d.prefs = { ...(d.prefs || {}), ...prefs };
    await route.fulfill({ json: d });
  });
}
