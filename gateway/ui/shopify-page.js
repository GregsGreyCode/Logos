// Settings › Shopify (12 Dec; gateway/shopify_settings.py, docs/shopping.md): the household's own Shopify key, so shop
// searches do not depend on the free anonymous service. Any admin. The client secret is never sent back to the browser:
// once saved the page says "Saved" and offers Remove.
import { h, api, getJSON, loading, revealable, ask } from './util.js';
import { group, setRow, actionRow, button, blocks, slot } from './setting.js';

const PATH = '/api/v2/shopify';
const STATUS = { none: 'Not connected · works without a key', connected: 'Connected', refused: 'Key refused', profile: 'Profile missing',
  unreachable: 'Could not reach Shopify just now' };
const WHERE = 'Shopify Dev Dashboard › Agents › New identity: copy its API key and client secret.';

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

  function draw(d) {
    const key = h('input', { id: 'shopify-key', type: 'text', autocomplete: 'off', spellcheck: 'false', value: d.api_key || '' });
    const secret = h('input', { id: 'shopify-secret', type: 'password', autocomplete: 'off', placeholder: '' });
    const profile = h('input', { id: 'shopify-profile', type: 'url', autocomplete: 'off', placeholder: 'Built-in', value: d.profile || '' });
    const body = () => ({ api_key: key.value.trim(), client_secret: secret.value, profile: profile.value.trim() });
    const test = button('Test', async () => {
      msg.textContent = 'Asking Shopify…';
      const r = await api(`${PATH}/test`, { method: 'POST', body: body() }).catch(() => null);
      msg.textContent = !r ? 'Logos did not answer.' : r.ok ? (await r.json()).message : await errOf(r);
    }, { attrs: { id: 'shopify-test' } });
    const save = h('button', { type: 'submit', class: 'btn', id: 'shopify-save' }, 'Save');
    const form = h('form', { class: 'form shopify-form', onsubmit: async (e) => {
      e.preventDefault(); save.disabled = true; msg.textContent = 'Saving…';
      const r = await api(PATH, { method: 'PUT', body: body() }).catch(() => null);
      save.disabled = false;
      if (!r || !r.ok) { msg.textContent = r ? await errOf(r) : 'Logos did not answer.'; return; }
      msg.textContent = 'Saved.'; draw(await r.json());
    } },
    h('label', { for: 'shopify-key', class: 'field-label' }, 'API key'), key,
    d.saved ? null : [h('label', { for: 'shopify-secret', class: 'field-label' }, 'Client secret'), revealable(secret)],
    h('label', { for: 'shopify-profile', class: 'field-label' }, 'Profile address (optional)'), profile,
    h('div', { class: 'row' }, save, test));
    box.fill(
      group('', { label: 'Shopify', cls: 'shopify-status' },
        setRow({ title: 'Shopify', short: STATUS[d.state] || STATUS.none, more: [WHERE], cls: 'shopify-state', attrs: { 'data-state': d.state } }),
        d.saved ? actionRow({ title: 'Client secret', short: 'Saved', label: 'Remove', danger: true, cls: 'shopify-remove', onClick: async () => {
          if (!await ask({ title: 'Remove the Shopify key?', text: 'Shop searches go back to working without a key.', yes: 'Remove', danger: true })) return;
          msg.textContent = 'Removing…';
          const r = await api(PATH, { method: 'DELETE' }).catch(() => null);
          if (!r || !r.ok) { msg.textContent = r ? await errOf(r) : 'Logos did not answer.'; return; }
          msg.textContent = 'Removed.'; draw(await r.json());
        } }) : null),
      group('', { label: 'Your key', cls: 'shopify-form-group', after: msg }, h('div', { class: 'st-content' }, form)));
  }

  getJSON(PATH).then(draw).catch(() => box.fill(h('p', { class: 'none' }, 'Shopify settings could not be loaded just now.')));
  return [...box.nodes];
}
