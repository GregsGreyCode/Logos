// Settings › Shopify (gateway/shopify_settings.py, docs/shopping.md): the household's own Shopify key, so shop searches
// do not depend on the free anonymous service. Any admin. The page is how it stands and the key, typed in a
// sheet (Add, or Change once saved) with Test and Save, and a row to remove it once saved. The client secret is never sent back to the browser: once
// saved the row says "Saved" and offers Remove.
import { h, api, getJSON, loading, revealable, ask, formSheet } from './util.js';
import { group, setRow, actionRow, button, slot } from './setting.js';

const PATH = '/api/v2/shopify';
const STATUS = { none: 'Not connected · works without a key', connected: 'Connected', refused: 'Key refused', profile: 'Profile missing',
  unreachable: 'Could not reach Shopify just now' };
const WHERE = 'Shopify Dev Dashboard › Agents › New identity: copy its API key and client secret.';
const WHY = 'Shop searches work without a key, through Shopify’s free service. With your own key they do not depend on it.';

// The row of the Settings list ({value, problem}, as settings.js statusOf).
export function shopifySummary() {
  return getJSON(PATH).then((d) => {
    const word = d.state === 'none' ? 'Not connected' : STATUS[d.state] || 'Connected';
    return { value: word, problem: d.state === 'refused' || d.state === 'profile' ? `Shopify: ${STATUS[d.state].toLowerCase()}` : null };
  });
}

const errOf = async (r) => { try { return (await r.json()).message || 'Could not save just now.'; } catch (e) { return 'Could not save just now.'; } };

export function shopifyPage() {
  const box = slot(loading('rows', 3));
  const msg = h('p', { class: 'when shopify-msg', role: 'status' });

  // The key, typed in a sheet. Test asks Shopify once and saves nothing.
  function edit(d) {
    const key = h('input', { id: 'shopify-key', type: 'text', autocomplete: 'off', spellcheck: 'false', value: d.api_key || '' });
    const secret = h('input', { id: 'shopify-secret', type: 'password', autocomplete: 'off', placeholder: d.saved ? 'Saved: leave blank to keep it' : '' });
    const profile = h('input', { id: 'shopify-profile', type: 'url', autocomplete: 'off', placeholder: 'Built-in', value: d.profile || '' });
    const body = () => ({ api_key: key.value.trim(), client_secret: secret.value, profile: profile.value.trim() });
    const said = h('p', { class: 'when shopify-test-msg', role: 'status' });
    const test = button('Test', async () => {
      said.textContent = 'Asking Shopify…';
      const r = await api(`${PATH}/test`, { method: 'POST', body: body() }).catch(() => null);
      said.textContent = !r ? 'Logos did not answer.' : r.ok ? (await r.json()).message : await errOf(r);
    }, { attrs: { id: 'shopify-test' } });
    formSheet({ title: 'Shopify key', cls: 'shopify-sheet', focus: key,
      body: h('div', { class: 'st-form shopify-form' },
        h('p', { class: 'when shopify-where' }, WHERE),
        h('label', { for: 'shopify-key', class: 'field-label' }, 'API key'), key,
        h('label', { for: 'shopify-secret', class: 'field-label' }, 'Client secret'), revealable(secret),
        h('label', { for: 'shopify-profile', class: 'field-label' }, 'Profile address (optional)'), profile,
        h('p', { class: 'when shopify-profile-help' }, 'Blank uses the profile published with Logos.'),
        h('div', { class: 'row' }, test), said),
      onSave: async () => {
        const r = await api(PATH, { method: 'PUT', body: body() }).catch(() => null);
        if (!r || !r.ok) return r ? errOf(r) : 'Logos did not answer.';
        msg.textContent = 'Saved.'; draw(await r.json());
        return true;
      } });
  }
  function draw(d) {
    const remove = async () => {
      if (!await ask({ title: 'Remove the Shopify key?', text: 'Shop searches go back to working without a key.', yes: 'Remove', danger: true })) return;
      msg.textContent = 'Removing…';
      const r = await api(PATH, { method: 'DELETE' }).catch(() => null);
      if (!r || !r.ok) { msg.textContent = r ? await errOf(r) : 'Logos did not answer.'; return; }
      msg.textContent = 'Removed.'; draw(await r.json());
    };
    box.fill(
      group('', { label: 'Shopify', cls: 'shopify-status', after: msg },
        setRow({ title: 'Shopify', short: STATUS[d.state] || STATUS.none, more: [WHY], cls: 'shopify-state', attrs: { 'data-state': d.state } }),
        actionRow({ title: 'Shopify key', short: d.saved ? 'Saved' : 'None', label: d.saved ? 'Change' : 'Add', cls: 'shopify-key-row',
          btnCls: 'shopify-edit', btnAttrs: { 'aria-haspopup': 'dialog' }, onClick: () => edit(d) }),
        d.saved ? actionRow({ title: 'Remove the key', short: 'Shop searches go back to working without one.', label: 'Remove', danger: true,
          cls: 'shopify-remove', onClick: remove }) : null));
  }

  getJSON(PATH).then(draw).catch(() => box.fill(h('p', { class: 'none' }, 'Shopify settings could not be loaded just now.')));
  return [...box.nodes];
}
