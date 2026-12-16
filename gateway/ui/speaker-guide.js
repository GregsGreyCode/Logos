// The house speaker's guide (10 Dec: "more of an advice page of how we've done it with the home assistant preview,
// what to buy and how to set it up with a process"): what to buy, how it goes together, then the two Settings pages
// each person has for it. At Settings › Speaker › Guide; the set-up's "Make it yours" list opens it, and so does
// Settings › Speaker while the speaker voices are off. The steps themselves are in docs/speaker.md.
import { h } from './util.js';
import { blocks, group, setRow, openRow } from './setting.js';

// Where the Home Assistant integration and the speaker's firmware are kept (public since 10 Dec).
const REPO = 'https://github.com/GregsGreyCode/logos-voice-pe';
const BUY = [
  ['Home Assistant', 'Running at home: a Home Assistant Green, a Raspberry Pi or a server of your own.'],
  ['Home Assistant Voice Preview Edition', 'The speaker itself. One for each room you want to talk in.'],
];
const STEPS = [
  ['Set up Home Assistant and add the speaker to it', 'Home Assistant’s app takes you through it.'],
  ['Connect Home Assistant to Logos', 'The Logos integration in Home Assistant, with the token Logos made.'],
  ['Choose Logos for the speaker’s voices and wake words', 'In Home Assistant’s voice assistant settings.'],
  ['Put the Logos firmware on the speaker', 'It then wakes to your agents’ names. Until then it wakes to “Okay Nabu”.'],
];

export function speakerGuidePage(body) {
  const steps = h('ol', { class: 'plain sp-steps speaker-guide-steps', 'aria-label': 'Steps to a house speaker' },
    ...STEPS.map(([title, short], i) => h('li', { class: 'speaker-guide-step' }, h('span', { class: 'speaker-guide-n', 'aria-hidden': 'true' }, String(i + 1)),
      h('span', { class: 'speaker-guide-text' }, h('strong', {}, title), h('span', { class: 'when' }, short)))));
  body.replaceChildren(blocks({ cls: 'speaker-guide-page' },
    group('What to buy', { cls: 'speaker-guide-buy' }, ...BUY.map(([title, short]) => setRow({ title, short }))),
    group('How it goes together', { cls: 'speaker-guide-how', note: 'Steps 2 to 4 are for whoever manages Logos: each is in the voice guide in Logos’s docs.' }, steps,
      setRow({ title: 'The integration and the firmware', short: 'For steps 2 and 4.', cls: 'speaker-guide-repo',
        control: h('a', { class: 'btn quiet speaker-guide-repo-link', href: REPO, target: '_blank', rel: 'noopener' }, 'Open') })),
    group('Then, for each of you', { cls: 'speaker-guide-you' },
      openRow({ title: 'Your voice', short: 'So the speaker knows who is speaking.', href: '#/settings/voice', cls: 'speaker-guide-voice' }),
      openRow({ title: 'Speaker', short: 'How your agent sounds.', href: '#/settings/speaker', cls: 'speaker-guide-settings' })),
    group('', { cls: 'speaker-guide-using-group', label: 'Using it' },
      openRow({ title: 'Using the speaker', short: 'The ring, what to say, the button.', href: '#/settings/speaker/using', cls: 'speaker-guide-using' }))));
  return null;
}
