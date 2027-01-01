// Using the house speaker: what the ring shows, what to say, when it stays quiet, the button, privacy. For everyone
// who lives with the speaker (not admin-only). At Settings › Speaker › Using; the guide (speaker-guide.js) is for
// setting it up. Every row is from docs/speaker.md (the LED ring, What you can say, Timers, The button, Privacy)
// and docs/model-downtime.md; nothing here that those do not say.
import { h, getJSON } from './util.js';
import { blocks, group, setRow, openRow } from './setting.js';

// On Settings › Speaker: the way in, for everyone.
export function speakerUsingLink() {
  return group('', { cls: 'speaker-using-link', label: 'Using the speaker' },
    openRow({ title: 'Using the speaker', short: 'The ring, what to say, the button', href: '#/settings/speaker/using', cls: 'speaker-using-open' }));
}

const SVG = 'http://www.w3.org/2000/svg';
const RED = '#e5484d', WHITE = '#ffffff';
// A ring of 12 dots on a dark disc (the speaker is dark in any theme, so white shows in a light one too).
// `dot(i)` gives each dot's { fill, opacity, r }.
function ring(dot) {
  const svg = document.createElementNS(SVG, 'svg');
  svg.setAttribute('viewBox', '0 0 28 28'); svg.setAttribute('width', '40'); svg.setAttribute('height', '40');
  svg.setAttribute('aria-hidden', 'true'); svg.setAttribute('class', 'speaker-using-ring');
  const disc = document.createElementNS(SVG, 'circle');
  disc.setAttribute('cx', '14'); disc.setAttribute('cy', '14'); disc.setAttribute('r', '14'); disc.setAttribute('fill', '#1b1f27');
  svg.append(disc);
  for (let i = 0; i < 12; i++) {
    const a = (i / 12) * 2 * Math.PI - Math.PI / 2, d = dot(i);
    const c = document.createElementNS(SVG, 'circle');
    c.setAttribute('cx', (14 + 9.5 * Math.cos(a)).toFixed(2)); c.setAttribute('cy', (14 + 9.5 * Math.sin(a)).toFixed(2));
    c.setAttribute('r', String(d.r || 1.7)); c.setAttribute('fill', d.fill || 'var(--ring-agent, var(--accent))');
    c.setAttribute('opacity', String(d.opacity == null ? 1 : d.opacity));
    svg.append(c);
  }
  return svg;
}
const ALL = (d) => () => d;
// What each state looks like, as still pictures (the ring itself moves).
const PICTURES = {
  chase: (i) => ({ opacity: i < 6 ? 0.35 + 0.65 * (i / 5) : 0.18 }),
  listen: (i) => ({ r: [1.2, 1.9, 2.4, 1.6, 2.2, 1.3][i % 6] }),
  think: ALL({ opacity: 0.7, r: 1.5 }),
  reply: ALL({ r: 2.2 }),
  guest: ALL({ fill: WHITE, r: 2 }),
  off: ALL({ fill: RED, opacity: 0.7, r: 1.5 }),
  // The lower half (the firmware's follow-up look), and an error's soft red blinks.
  half: (i) => ({ opacity: i >= 3 && i <= 9 ? 1 : 0.12 }),
  error: ALL({ fill: RED, opacity: 0.85 }),
  flash: ALL({ fill: RED, r: 2.2 }),
  timer: (i) => ({ opacity: i < 8 ? 1 : 0.2 }),
};

// A row with a ring picture before its words.
function ringRow(pic, title, short, cls) {
  const row = setRow({ title, short, cls: `speaker-using-state ${cls}` });
  row.querySelector('.st-main').prepend(ring(PICTURES[pic]));
  return row;
}

export function speakerUsingPage(body) {
  let alive = true;
  const page = blocks({ cls: 'speaker-using-page' },
    group('What the ring shows', { cls: 'speaker-using-ring-group' },
      ringRow('chase', 'It heard the name', 'A slow chase in your agent’s colour.', 'su-wake'),
      ringRow('listen', 'Listening', 'The colour follows your voice.', 'su-listen'),
      ringRow('think', 'Thinking', 'The ring breathes, slower when it takes a moment.', 'su-think'),
      ringRow('reply', 'Answering', 'A soft glow.', 'su-reply'),
      ringRow('half', 'Waiting for your answer', 'The lower half breathes: answer without the name.', 'su-followup'),
      ringRow('guest', 'A voice it does not know', 'The answer shows in white.', 'su-guest'),
      ringRow('timer', 'A timer', 'A segment that shrinks as the time runs out.', 'su-timer'),
      ringRow('off', 'The AI model is off', 'The ring breathes faintly in red.', 'su-off'),
      ringRow('flash', 'It could not answer', 'One red flash, and the speaker says nothing.', 'su-flash'),
      ringRow('error', 'Something went wrong', 'Two soft red blinks.', 'su-error')),
    group('What to say', { cls: 'speaker-using-say' },
      setRow({ title: 'Your agent’s name, then the request', short: 'In one breath: the name, then what you want.', cls: 'su-name' }),
      setRow({ title: 'Timers and alarms', short: '“Set a pasta timer for 8 minutes”, “how long left?”', cls: 'su-timers' }),
      setRow({ title: 'The time, the date, the volume', short: 'English or French, answered at once.', cls: 'su-basics' }),
      setRow({ title: 'Lights, scenes, lists, music', short: 'Done by Logos at once, without the model.', cls: 'su-house' }),
      setRow({ title: 'Anything else', short: 'Goes to your agent.', cls: 'su-agent' }),
      setRow({ title: 'A question back', short: 'Answer without the name.', cls: 'su-followup' }),
      setRow({ title: 'Stop a ringing timer', short: 'Say “stop”, or press the button.', cls: 'su-stop' }),
      setRow({ title: 'Changed your mind', short: 'Say “never mind”: it stops listening.', cls: 'su-never' })),
    group('When it stays quiet', { cls: 'speaker-using-quiet' },
      setRow({ title: 'The AI model is off', short: 'Timers, lights and lists still work. The rest is not done, nor kept for later.', cls: 'su-q-off' }),
      setRow({ title: 'Long talk that was not for it', short: 'From the TV or a false wake: nothing at all, the ring goes dark.', cls: 'su-q-long' }),
      setRow({ title: 'A brief light, nothing else', short: 'It woke but did not hear its name.', cls: 'su-q-false' })),
    group('With the TV on', { cls: 'speaker-using-tv' },
      setRow({ title: 'Say the request straight after the name', short: 'Then the TV’s words after it are dropped.', cls: 'su-tv-name' }),
      setRow({ title: 'Keep it short', short: 'Long speech is not taken for a request.', cls: 'su-tv-short' }),
      setRow({ title: 'The answer can take longer', short: 'Up to about 15 seconds to start.', cls: 'su-tv-wait' })),
    group('The button', { cls: 'speaker-using-button' },
      setRow({ title: 'Press', short: 'Stops what the speaker is doing, a ringing timer too.', cls: 'su-b-press' }),
      setRow({ title: 'Hold', short: 'Talk to the household agent by default, no name needed.', cls: 'su-b-hold' }),
      openRow({ title: 'Speaker', short: 'What Hold and a double press do.', href: '#/settings/speaker', cls: 'su-b-open' })),
    group('Privacy', { cls: 'speaker-using-privacy' },
      setRow({ title: 'Private things are said only when your phone is home', short: 'Otherwise the details go to the chat.', cls: 'su-p-home' }),
      setRow({ title: 'Private requests', short: 'Once it knows your voice, they go to your own chat.', cls: 'su-p-own' }),
      setRow({ title: 'Words are never logged', short: 'Your voice is kept only if you allow it, or in an admin’s test.',
        more: 'In that test, what anyone says to the speaker is recorded for up to 2 hours, and kept for 7 days at most.', cls: 'su-p-kept' }),
      openRow({ title: 'Your voice', short: 'So the speaker knows who is speaking.', href: '#/settings/voice', cls: 'su-p-voice' })));
  body.replaceChildren(page);
  // The ring picture's colour: your own agent that speaks, else the first (the same colours as everywhere else).
  getJSON('/api/v2/speaker').then((d) => {
    const agents = (d && d.agents) || [];
    const a = agents.find((x) => x.speaks && !x.shared) || agents.find((x) => x.speaks) || agents[0];
    if (alive && a && /^[\w-]+$/.test(a.name)) page.style.setProperty('--ring-agent', `var(--agent-${a.name}, var(--${a.name}, var(--accent)))`);
  }).catch(() => {});
  return () => { alive = false; };
}
