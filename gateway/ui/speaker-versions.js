// Settings › Speaker › Versions (gateway/speaker_versions.py): each house speaker's firmware version, the Logos
// integration's version in Home Assistant, and whether a firmware update is waiting. Read only: the update itself is
// installed in Home Assistant, so a waiting update links to its release notes and has no button. The group stays hidden
// until the answer is in (and when Home Assistant is not set up, there are no speakers, or the person may not see it),
// so the page does not move under the reader.
import { h, getJSON } from './util.js';
import { setRow, group } from './setting.js';

const PATH = '/api/v2/voice/speaker-versions';
const OLD = 'Update the Logos integration in Home Assistant to see versions';

function valueOf(s) {
  if (s.status === 'unavailable') return 'Not reachable';
  if (!s.logos_firmware) return 'Official firmware';
  if (s.installing) return 'Updating…';
  if (s.update_available && s.latest) return `${s.version || '?'} → ${s.latest}`;
  return s.version || 'Unknown';
}

function speakerRow(s) {
  const text = valueOf(s);
  const waiting = s.status !== 'unavailable' && s.logos_firmware && s.update_available && !s.installing;
  const link = waiting && typeof s.release_url === 'string' && s.release_url.startsWith('https://github.com/');
  const value = link ? h('a', { href: s.release_url, target: '_blank', rel: 'noopener' }, text) : h('span', {}, text);
  return setRow({ title: s.name, short: waiting ? 'Update available' : '', control: h('span', { class: 'st-value' }, value),
    cls: 'speaker-version', attrs: { 'data-update': waiting ? 'yes' : 'no' } });
}

export function speakerVersionsGroup() {
  const sec = group('Versions', { cls: 'speaker-versions', label: 'Versions' });
  sec.hidden = true;
  getJSON(PATH).then((d) => {
    if (!d) return;
    let rows;
    if (d.state === 'old_integration') rows = [setRow({ title: OLD, cls: 'speaker-version-old' })];
    else if (d.state === 'ok' && (d.speakers || []).length) {
      rows = (d.speakers || []).map(speakerRow);
      if (d.integration) rows.push(setRow({ title: 'Home Assistant integration', control: h('span', { class: 'st-value' }, d.integration), cls: 'speaker-version-integration' }));
    } else return;
    sec.list.replaceChildren(...rows);
    sec.hidden = false;
  }).catch(() => {});
  return sec;
}
