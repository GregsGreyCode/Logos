# Voice notes

Send an agent a voice note in the Logos chat and it reads it as if you had typed it. The words are
worked out on this server by one shared service; nothing goes to a cloud provider.

## How it works

```
voice note -> Matrix -> agent (sandbox) -> voice service (logos-voice) -> text -> agent
```

- **One service for every agent.** `logos-voice` holds one speech model: NVIDIA Parakeet TDT
  0.6B v3 (since 4 Dec; the house speaker's model, English and French without being told which),
  with Whisper small kept as the fallback. Putting the model in each agent would cost the server
  its memory once per agent.
- **Each agent has its own token** (`LOGOS_VOICE_TOKEN` in its home volume). A request
  without a known token is refused.
- **The sandbox may make exactly one request there:** `POST /v1/audio/transcriptions`.
  The OpenShell policy rule `voice` allows nothing else.
- **Nothing is kept.** The recording is written to a temporary file, transcribed and
  deleted. The service logs which agent asked, how long the recording was, the language and
  how long it took. It never logs the words.
- **It costs memory only while in use.** The model loads on the first voice note (about two
  seconds) and is dropped after ten quiet minutes. Loaded, Parakeet uses about 1.2 GB.
- **It cannot call out.** The container has no name resolver, and the telemetry in one of
  its libraries (onnxruntime) is switched off.

### Parakeet, quiet recordings and long ones (4 Dec)

Voice notes from the phone were not understood well with Whisper small, so they now go through
the model the house speaker already uses. For each recording:

1. **Read whole**, whatever the phone or browser sent (WebM/Opus, Ogg, M4A/AAC, WAV, FLAC, MP3;
   PyAV), as 16 kHz mono, up to two hours.
2. **Brought up to a speaking level.** Someone speaking softly makes a quiet recording. The speech's
   level (the loudest tenth of its 20 ms frames, so the pauses do not count) is lifted to -20 dBFS,
   by at most +20 dB and never so far that its peaks clip. A recording already near that level, or
   one that is only silence or hiss (below -60 dBFS), is left alone. The log says how many dB it was
   lifted by. Both engines get the lifted audio.
3. **Cut at its pauses** (the Silero VAD that comes with faster-whisper) into pieces of 28 seconds
   at most, the length Parakeet was trained on; each piece gets half a second of quiet either side
   (without it a French first word was sometimes heard as English).
4. **Heard piece by piece**, and the pieces' words joined.
5. **Household words put right** (below), then near misses of the names Logos knows
   automatically. Parakeet has no reliable hotwords, so only the correction applies; Whisper still
   gets them as hotwords.
6. **The language** is the one the request names, or a guess from the commonest little words
   (`en`, `fr`, or `auto` when there are too few to say); Parakeet does not report it.

**The fallback.** `VOICE_ENGINE=whisper` in the container's environment uses Whisper small as
before. If Parakeet will not load, Whisper does the recording instead and the log says
`parakeet would not load (...); using whisper instead`.

**The model files** are the speaker's own (same file, same SHA-256 pin): when `logos-stt:2` is on
the machine, the build copies them from it instead of downloading 640 MB again; otherwise it
fetches them and checks the pin.

**Measured** (4 Dec, the dev machine, 8 cores; synthetic Piper voices only: an English reading of
66 s, a French one of 25 s, a 3.7-minute mixed WebM; the same clips 25 dB and 40 dB quieter):

| | Parakeet | Whisper small |
| --- | --- | --- |
| Seconds of work per minute of audio | 3.3 to 3.9 | 7.5 to 10.3 |
| Word error, English / French / long mixed | 1 % / 1 % / 3 % | 1.5 % / 1 % / 16 % |
| Memory at most (the 3.7-minute note) | 1.25 GB | 0.85 GB |
| On the server (4 cores), seconds per minute | 4.0 to 4.3 | 15 to 19 |

The long mixed recording shows what the pieces give: Whisper decided on English for the whole
note and lost the French part; Parakeet hears each piece in its own language. On these clean
synthetic voices the loudness step changed little (one word either way at -25 and -40 dB; Parakeet
and Whisper both cope with a quiet but clean signal); it is there for the soft voice on a real phone,
where the pause finder could otherwise miss quiet speech.

## Turning it on

In `agents/<name>.yaml`:

```yaml
voice: true
```

Then `scripts/logos-agent up <name>`. The first `up` builds the image `logos-voice:2` from
`infra/voice/Dockerfile` (a few minutes, once; `:2` is the Parakeet image, 4 Dec) and starts the container. hermes is pointed at
it as an OpenAI-style transcription endpoint (`stt.provider: openai` with a `base_url`), so
the agent image is unchanged.

Without `voice: true`, speech-to-text is switched off for that agent and a voice note is not
understood.

`voice_echo: true` also posts the text of each voice note in the chat before the answer, so the
person can see what was understood. It is off by default (a voice note gets the answer only) and
can be turned on for anyone who wants it.

The agent can change it too: the `logos-voice` plugin (`infra/agent-plugins/logos-voice/`) gives
it a `voice_transcripts` tool, so the person can say "show me what you heard" or "stop sending the
transcripts". The choice is kept in `/opt/data/voice-echo.json` in the agent's home, survives
rebuilds, and from then on wins over `voice_echo`. It applies from the next voice note, with no
restart: the plugin makes hermes check it on every voice note instead of once at start-up. Delete
that file to go back to the yaml setting.

## What is inside the image

| Part | Version | Why |
| --- | --- | --- |
| `python` base image | pinned by digest | runs the server |
| `sherpa-onnx` | 2.0.1 | runs Parakeet (the speaker's pin) |
| NVIDIA Parakeet TDT 0.6B v3, int8 | SHA-256 pin | the model (CC-BY-4.0), copied from `logos-stt:2` or fetched at build time |
| `faster-whisper`, `av` | 1.2.1, 18.1.0 | the same pins hermes uses for its own speech-to-text; PyAV reads the recordings, faster-whisper's Silero VAD finds the pauses |
| `ctranslate2`, `onnxruntime` | 4.9.0, 1.32.0 | what faster-whisper runs on |
| `Systran/faster-whisper-small` | fixed revision | the fallback model, fetched at build time only |

## Limits

- One recording at a time; a second waits its turn.
- 100 MB per recording, read up to two hours. The web chat records up to 30 minutes (about 7 MB at 32 kbit/s).
- Runs on the processor. On the server (4 cores) Parakeet takes about 4 seconds per minute of audio
  (a fifteenth of its length; 30 minutes in about 2 minutes); Whisper small took 15 to 19.

## In web chat

The chat box and Home's **Ask** have a microphone button for agents with voice on (23 Nov: tap to
start, tap again to finish; it was a hold, and letting go by mistake lost the recording).

1. **Tap the microphone.** A strip replaces the box: a live waveform of your voice (so you can see it
   is hearing you), the time, ✕ to throw it away (it asks first if it is 15 seconds or more) and ■ to
   finish. It records up to **30 minutes** and keeps the screen awake where the browser allows.
2. **Tap ■.** It is sent at once, as a **voice message**: a bubble with the recording's real shape
   (48 bars) and its length, and its transcript underneath, to glance over and correct names in a
   later message. While the words are being worked out the bubble shows "Turning it into words…".
   The agent receives the words as an ordinary message; the shape and length travel beside them
   (`org.logos.voice` in the message), which agents and other Matrix apps ignore (they show plain text).
   The audio itself is not kept.
3. **If it fails,** nothing is sent; the line under the box says why and **Try again** sends the same
   recording again.

On Home, **Ask** works the same way: finish a recording and it opens your agent's chat with the voice
message already sent.

The recording goes from the browser to the dashboard, which passes it to the voice service with the
agent's own token. It is a **job**: `POST /api/v2/agents/<name>/voice?job=1` answers at once with a
job id and the page asks `GET /api/v2/agents/<name>/voice/<job>` until the words are ready. A long
recording therefore does not hold one connection open for minutes (a proxy may cut a quiet one),
and if the page is reloaded meanwhile, the words are fetched again when it comes back. Jobs are kept
30 minutes, only for the person who made them. Without `?job=1` the call waits and answers with the
words directly (the other screens use that).

Browsers only allow the microphone on an `https://` address (or `localhost`), so the button
explains itself and does nothing on a plain `http://` address.

On the Agents screen each of your agents' marks has a small microphone: tap it, speak, tap ■, and that agent's chat opens with the voice message sent. Holding a mark only lifts it, to move it (it used to also record, with a swipe up to send and down to cancel: too easy to get wrong).

## Household words (28 Nov)

Speech-to-text writes a name it does not know as a word it does ("Zoé" as "Zoey"). **Settings ›
Household words** keeps the names and what speech-to-text writes instead; anyone in the household can add, edit or
remove one. **Each household has its own list** (4 Dec; docs/households.md): the page is your household's (it says
which when there are several); whoever manages Logos, or another household's admin, chooses the household at the top.
Someone in no household (where there are households) has none. People's first names and the agents' own names (a
single-word name, the name the speaker wakes to) of the household are on the list by themselves; you add what it gets
wrong for them.

- **Put right afterwards, everywhere:** every transcript, from the house speaker (`logos-stt`, also
  the wake words' second check) and from voice notes and dictation (`logos-voice`), has each "written
  as" replaced by its word: whole words only, any case, punctuation kept ("Zoey's" becomes "Zoé's",
  "Zoeylicious" stays). The word without its accents ("Zoe") is put right too. A real word you also
  mean ("rose") would be changed every time, so add only misspellings.
- **Listened for (Whisper only, now the voice notes' fallback):** Whisper gets the words as `hotwords` before it starts. Tested on
  28 Nov with Piper voices: it then spelled every test name as written (without them: "Bayray",
  "Very right", "Berra").
- **Not for the speaker's model:** sherpa-onnx 2.0.1 does run Parakeet TDT with
  `modified_beam_search` and a hotwords file (tokens from `tokens.txt`), and at a score of 3 it
  fixed one name in a French voice. But a slightly higher score, or five words instead of two,
  turned clean sentences into "..." or strings of digits. So the speaker, and the voice notes since
  they moved to Parakeet (4 Dec), use only the correction.
- **The agents** get one line on each turn (plugin `logos-household-words`): "Names here: Zoé
  (speech-to-text may write Zoey), …", for older messages and spellings nobody has added yet. It is
  added to the end of the person's message, so it comes inside "[Note from Logos, not from your person: …
  Do not mention it or reply to it. …]".

The list is kept on the server only, `~/.config/logos/household-words.json` (owner-only), never
in the repo: that is the first household's (and, with no households, the one list), as it always was; another
household's is `household-words-<id>.json` beside it. Nothing is moved: an install with one household is unchanged,
and a household made later starts with only its people's and agents' names. The dashboard sends the lists on within a
minute of a change, with no container restarted: to `logos-stt` through its 127.0.0.1 door (`POST /words`, with its
token; the Wyoming side still has no token behind it; kept in memory, sent again every minute) **the speaker's
household's list** (docs/households.md, "The speaker's household"); to `logos-voice` as `words.json` in its volume
(read again within seconds): the first household's at the top, as before, and with several households also
`households` (each one's words and names) and `agents` (which household each agent is in), so a voice note is put
right with its agent's household's words; and to each agent as `logos-words.json` in its home: its own household's
(an agent in no household: none). Words learned from the speaker (Settings › Your voice › Learning) join the
speaker's household's list.

### Names known automatically (4 Dec)

Logos already has many of the household's names, so speech-to-text gets them without anyone typing
them in. The dashboard (`gateway/household_words_api.py`, `gather`) works out a list every hour, and
again when the household words change:

- **People:** each word of everyone's display name (accounts and people added from the dashboard).
- **Agents:** their own single-word names, the names the speaker wakes to, the names in their wake
  phrases ("Hey Quill" gives Quill).
- **Birthdays and anniversaries:** whose birthday (the name the calendar service marked, or the title
  without "'s birthday"), and the names in an anniversary's title.
- **Places:** from the `LOCATION` of the events in the calendars each person may read (their own
  read-only key, as the Calendar screen; two months back and a year ahead), only words that look like
  names (a capital, then lower case, 4 letters or more, not a common word): "12 Rue Lafayette, Kitchen
  Street" gives Lafayette. The title and notes of an ordinary event are never read for names.
- Not **Settings › Sites**: those are web addresses, never said aloud.

Each name once (any case), people first, then agents, birthdays, anniversaries and places (the most
used first), **300 at most** after those left out. A name that is a household word, or one of their
"written as", is not sent: **the household words always win**.

**How it is used.** Parakeet (voice notes and the speaker) cannot be biased towards names, so a near
miss is put right afterwards (`household_words.fix_names`, after the household words' own
correction), carefully, as a wrong name is worse than a missed one. A word (or two or three side by
side) is only changed when all of this holds:

1. it starts with a capital (Parakeet capitalises the names it hears; "leena" in lower case is left);
2. it is not a common English or French word (`gateway/common-words.txt.gz`: about 45,000 words, the
   25,000 commonest of each language with names left out; English from FrequencyWords filtered by
   SCOWL's lower-case words, French from Lexique 3.83; CC BY-SA 4.0, see the file's header);
3. it is not part of a link or an address (`leena.com`, `@Leena`);
4. it is close to **exactly one** name: for a name of up to 7 letters, at most two letters off **and**
   sounding the same (a rough English/French sound key: "Leena" and "Lyna" for Lina, never "Mina",
   nor "Katrina" for Katrine); for a longer name, one letter off with the same first letter, or two
   and sounding the same ("Maximilian" for Maximilien). Names under 4 letters are never targets;
5. two words heard for one long name are joined ("Anne Lise" for Annelise).

A word already spelled as a name is left alone (only lost accents are put back: "Elodie" for Élodie). If
the common-words file is missing nothing is changed. **Whisper** (the fallback) gets the names as
`hotwords` after the household words, within its 300 characters.

The list is held in memory by the dashboard and `logos-stt` (sent with the words, `POST /words`
`{"words", "names"}`), and in `logos-voice`'s owner-only `words.json` beside the words; never in a
log (the log says how many). **Settings › Household words** shows "Also known automatically: N
names from your household, calendars and birthdays"; it opens the list (only the names from your
own household, if this Logos has several) where any name can be **left out** (and used again): kept
as `exclude` in that household's file.

### Fixing a word from the chat (4 Dec)

Where the chat shows what speech-to-text heard (your voice message's transcript, the agent's 🎙️ echo
of a voice note when "Show what it heard" is on, what the house speaker heard), each word can be
tapped. A small sheet asks how it is written, with **Always** (the default) or **Just here**:

- **Always** adds the pair to Household words (`POST /api/v2/household-words/fix` `{heard, word}`:
  "heard" joins the word's "written as", the word is added if it is new, and "heard" leaves any other
  word that had it). Voice notes and the speaker write it that way from the next transcript (the list
  is sent at once). The chat's status line says so, with **Undo**.
- **Just here** changes only the words on this screen until it is reloaded; nothing is sent and the
  agent is not asked again.

**Saying that it can be done (15 Dec).** Under a voice message sent in the last ten minutes, one muted line: "Tap a word
to fix how it is written". Once per browser (`logos.tip.fixword`): gone for good when a word is first tapped, or three
days after it first showed. The sheet's Always says where the fix is kept (Settings › Household words).

A message's actions (tap or click the message) also have **Fix a word**, to type a word or two that
were heard. A household word itself is never "heard as" another ("Sam" cannot become "Samuel").

## The house speaker (Home Assistant Voice PE)

Say an agent's name to the Voice PE ("Hey Juno", "Hey Home") and that agent answers out loud
(below: wake words). Home Assistant turns the speech into words (its Whisper add-on, or Logos's own
speech to text, which also tells who is speaking: below) and hands them to the `logos` conversation
agent, a small Home Assistant integration kept in its own repo, [`logos-voice-pe`](https://github.com/GregsGreyCode/logos-voice-pe) (public since 10 Dec). It posts them to
`POST /api/v2/voice/converse` (`gateway/voice_converse.py`), which runs the agent that was called
(Home when no name was heard) and returns the words to speak, read out in that agent's own voice (below).

- **Token:** made on first start in `~/.config/logos/voice-converse.token` (0600). Paste it into
  the integration when adding it in Home Assistant. The path accepts nothing else.
- **Spoken answers:** the agent is told the reply will be read aloud (a few short sentences);
  Markdown, links and emoji are taken out before speaking.
- **One conversation per speaker per day**, so follow-ups keep their context.
- **Follow-ups:** an answer that ends in a question makes the speaker listen again without the
  wake word.
- **Never a long wait:** after 45 seconds the speaker says the answer will be in the chat; the
  agent carries on and posts the answer there when it is ready (below).
- **The words are never logged:** only the agent, the device, the outcome and how long it took.
- **What handled it is kept** (6 Dec): Logos itself or the agent, each stage, and how it ended, in
  fixed words ("What handled a request", below).

### Why the first question was slow, and what keeps it fast

Every speaker request starts with the same thing: Home's tools and instructions, about 24,000
tokens. Reading those afresh took the model server about 35 seconds on the current GPU (27 Nov: the first
question took 40.3 s, 39.8 s of it in one model call for 23,982 tokens and a 42-token answer). Once
it has read them, it holds them, and a later request that starts the same way skips straight to the
new part: 0.1 s if nothing changed, about 1 s when only the end of the instructions did (a new
day's date, the hourly brain index). The 18.7 s first question that evening was already held; its
time went on two model calls (a tool, then the answer), not on reading. Follow-ups take 3 to 8 s.

The voice instructions themselves do not get in the way: hermes adds them at the very end of the
system message, after the tools and Home's own instructions, so they stay the same from one
request to the next.

So the model guard keeps the speaker's prompt warm (`gateway/model_guard.py`, `Warmer`). It
remembers the latest house-speaker request's system message and tools (in memory only, never what
was said; the nightly check at 04:30 is the first each day) and every 15 minutes, once nothing has
used the model for a minute, sends them again with a one-character question and a one-token answer.
When the model server still holds them that costs 0.1 to 1 s; when something else pushed them out, the
35 s is paid then, while nobody waits, instead of when someone speaks. It is a bare model call: no
agent turn, nothing in any conversation, and never a model load. A speaker request that arrives
during a warm-up of its own prompt waits for it rather than read the same prompt a second time
alongside.

Measured 27 Nov against the real model server with a 21,800-token speaker prompt: the warm-up 33.3 s
(cold), then the first question of a new conversation started answering in 1.3 s, against 34.1 s
without it.

- Each warm-up is a `"event": "warm"` line in `docker logs logos-model-guard` (`seconds`, and
  `cold: true` when the prompt had to be read afresh); `/guard/health` counts them under `warm`.
- On by default. `LOGOS_VOICE_WARM_EVERY` (seconds) changes the interval and `0` turns it off; it
  is read by `scripts/logos-models up` (and the deploy), which recreates the guard with it.
- Not done: warming when the wake word is heard. A person speaks for only 3 to 6 seconds before
  the question arrives, against 35 s of reading, so it would save little once the prompt is kept
  warm anyway.

### Thinking at the speaker (3 Dec)

Since 27 Nov the model guard answers every house-speaker request without thinking
(`model_guard.quick_for_speaker` sets `reasoning_effort: "none"`; llama-server honours it for qwen3.6,
measured 3 Dec: a short question took 10.2 s and 600 tokens of reasoning with thinking, 0.7 s and
22 tokens without). Chat turns are never touched: they think as before.

Each agent that speaks at the speaker has **Think before answering at the speaker** in Agents ›
Settings (`speaker_think` in its settings overlay):

- **Only when asked** (the default, what has been live since 27 Nov): no thinking, and the agent is
  asked for one or two sentences. Saying "think about it", "think it through", "take your time",
  "réfléchis bien" or "prends ton temps" makes that one turn think first.
- **Always**: every speaker turn thinks first. Slower: 3 Dec, three short questions on the real
  model took 14 to 16 s to the first word with thinking, against 0.2 to 0.8 s without.

A thinking turn carries `voice_converse.THINK_RULE`, whose words (`model_guard.THINK_MARK`) tell the
guard to leave that request as hermes sent it. The setting is read by Logos on every turn: it applies
from the next question, with no restart (it is left out of the "Applies when it restarts" check). The
guard has to be the new one for a thinking turn to think (`scripts/logos-deploy` recreates it).
`SPEAKER_THINK_DEFAULT` in `gateway/voice_converse.py` is the default for an agent with no choice made.

### Speaking sooner (3 Dec, off until the integration and the voices are updated)

Home Assistant waits for the conversation agent's whole answer before reading it out, unless the
agent streams. Two things would make the speaker start talking sooner:

- **A filler**: no words after 1.8 s (`FILLER_S`), the speaker says "One moment." ("Un instant."),
  or "Let me think." ("Je réfléchis.") on a thinking turn, once, in the agent's voice, then the answer.
- **The first sentence early**: as soon as the agent has written its first sentence, it is said;
  the rest follows when the answer is done (so a trailing "anything else?" can still be dropped).

An announcement cannot carry the filler: `assist_satellite.announce` cancels the pipeline that is
running (Home Assistant 2026.2, `async_internal_announce` calls `_cancel_running_pipeline()`), which
would cut the real answer. So it goes through streaming instead, which needs three pieces:

1. **Logos** (done, off by default): `POST /api/v2/voice/converse` with `"stream": true` and
   `LOGOS_VOICE_STREAM=1` in Logos's environment answers with one line of JSON per piece
   (`application/x-ndjson`): `{"type": "speech", "speech", "filler"?}` pieces, then
   `{"type": "end", "speech", "conversation_id", "agent", "continue"}` (`speech` there is the whole
   answer, for the chat log). Quick commands, timers and the basics still answer with one JSON object.
   Without the switch, `"stream": true` is ignored.
2. **The speaker voices** (done, off by default): `TTS_STREAMING=1` in `~/.config/logos/speaker`
   makes `logos-tts` say it takes text as it comes (Wyoming `supports_synthesize_streaming`) and read
   each sentence as soon as it is complete. With it on, Home Assistant uses that way for every request
   to these voices. The voice comes from the first piece's mark.
3. **The `logos` integration** (in `logos-voice-pe`, not changed here): `_attr_supports_streaming =
   True`, `"stream": true` in its request, and for an `application/x-ndjson` answer, each `speech`
   piece handed to `chat_log.async_add_delta_content_stream` as an assistant delta (an ordinary JSON
   answer handled as before). Home Assistant starts streaming to the voices only after more than 60
   characters (`STREAM_RESPONSE_CHARS`), so the first piece is padded with spaces past that.

Turn them on together: the integration first (it handles either answer), then the voices, then
`LOGOS_VOICE_STREAM=1`. What it saves, measured 3 Dec on a short prompt without thinking: the first
sentence was ready 0.25 to 0.45 s before the whole answer (answers are one or two sentences). The
bigger gain is the filler: the slow turns (p90 10.4 s) are the ones with a tool call or a prompt the
model had to read again, and those get "One moment." at 1.8 s instead of silence.

### How long a turn takes, end to end (3 Dec)

Every turn at the speaker is timed, numbers only (`gateway/voice_timing.py`; kept 7 days in
`~/.logos/voice-timings.jsonl`): the kind of answer (`model`, `quick`, `timer`, `basic`, `refused`,
`down`, `off`), whether the model thought first, whether a filler was said, and

| Stage | From → to |
| --- | --- |
| `wake_s` | the wake word heard (Logos's wake service) or the button pressed → Logos has the words |
| `stt_s` | Logos's own speech to text finished → Logos has the words (Home Assistant's hop) |
| `speech_s` | how long the question was (Logos's speech to text) |
| `first_s` | Logos has the words → the first words go back (a filler, the first sentence, or the answer) |
| `answer_s` | Logos has the words → the whole answer goes back |

Not known: when the person stopped talking (Home Assistant does not pass its pipeline's timings to the
conversation agent), how long Home Assistant's own speech to text took when it is not Logos's, and
how long the text to speech and playback took after Logos answered. `stt_s` and `speech_s` are only
there when someone has a voice print (that is when Logos asks its speech to text about the words).

Where to see it: Settings › Speaker › House speaker speed (typical and slow, per kind of answer, with
and without thinking, and a chart of the typical times per day; whoever manages Logos), each turn's
`voice timing:` line in the gateway log, and `/metrics`: `logos_voice_e2e_seconds{path,stage,thinking}`
(a histogram of the last 7 days). `GET /api/v2/voice/timings?days=7` gives the summary as JSON.

### What handled a request, and why one was not answered (6 Dec)

A request at the speaker is done either by Logos itself (a timer, the time, a routine, a list, a quick
command: fixed code, no model) or by the agent, which needs the model. It was not obvious which, or
why a request failed: a scene asked for in words the quick commands did not know went to the agent,
the model was off because a game was running on the AI computer, and the speaker said only "My model
is switched off right now." The whole picture is in
[architecture/who-does-what.md](architecture/who-does-what.md); the speaker's part:

- **A record per request** (`gateway/request_record.py`; 14 days, in `request-records.jsonl` beside the
  timings, readable by Logos only): what handled it (`logos`, `agent`, `nobody`), the stages it went
  through (`heard`, `wake`, `logos`, `agent`, `answer`), how it ended and, when it was not answered, a
  fixed reason (`model_off_game`, `model_off`, `agent_down`, `permission_off`, …). Fixed words and
  numbers only: never the words heard, the answer, a person's name, or a scene's, a light's or a list
  item's name. When Logos's own speech to text heard it, the `heard` stage also says how long was
  listened to, whether that ran to Home Assistant's limit, and what was dropped from the end ("When
  a TV keeps the speaker listening", below).
- **The model is checked before the hand-over** (`gateway/model_ready.py`). Logos asks what it already
  has: the model guard's own state (`/guard/health`) and what the AI computer's watcher last reported
  (`model_pc.view`: a game running, the model server stopped). At most a tenth of a second is spent on
  it, the answer is reused for five seconds, and a check that fails or is late changes nothing: the
  turn goes on as before. When the model cannot answer (the AI computer is off, busy with a game, or held
  for a model test), **the speaker says nothing and stops listening**. The reply to Home Assistant has no
  words, `"continue": false` and one fixed field, `"ring": "cannot"`, a cue for the speaker's lights (an
  integration that does not know the field ignores it). Home Assistant does not speak and does not
  reopen the microphone. A request is never kept: it is noted in the agent's chat ("Not done: the AI
  computer is busy with a game.", "… is off." or "… the model was being tested.", "In the chat" below, with
  no alert of its own), the request record says `not_answered` with its reason, and nothing is answered
  later. The same holds when the model server is only found off at the load (`agent_chat.wake_model`).
  What Logos does itself (timers, lights, lists, routines, the time) works as ever, with the model on or
  off. An agent that cannot be reached is still told aloud ("I can't reach my agent right now."). With
  the model on, nothing changes. An old file of kept requests (`speaker-kept.json`, from before 16 Dec)
  is cleared at start: each request in it gets its "Not done" line in its agent's chat, and the file
  is deleted.
- **Where it shows**: the agent's Activity (one line per request, "House speaker · Done by Logos
  (quick command) · 0.3 s"; open it for the stages), "done by Logos" on the exchanges Logos posts in
  the chat, and the agent's `recent_requests` tool for "why didn't that work?".
- **Counted over a day or a week**: Activity's "What failed and why" card groups the requests that
  were not answered by their reason, against the period before
  ([failure-digest.md](failure-digest.md)).

### When a TV keeps the speaker listening (6 Dec; the TV on, 16 Dec; not yet tried on the real speaker)

**What you notice.** Home Assistant decides you have finished by waiting for silence, and a TV's
dialogue keeps it listening for up to about 15 seconds. Logos then gets your request with TV speech
on the end ("balcony lights on and then he said he would never go back"). Every fixed command (quick
commands, timers, the time, routines, lists, music) needs the whole sentence and nothing more, so such a
request fell through to the agent, whose model did not know the tail was the TV, and the answer was late
or wrong. Now, **while the speaker's TV is on**, four things help; each is its own switch in Settings ›
Speaker › Tests, on, and each is counted there ("acted on N"):

| What | Switch | Does |
| --- | --- | --- |
| Drop the TV more firmly | `tv_firm_trim` | the usual trim (below), with looser values |
| Keep the voice that said the name | `tv_opening_voice` | drops later stretches that are clearly another voice |
| A command at the front of the sentence | `tv_front_command` | does the command at the start, takes the rest for the TV |
| The agent is told the TV is on | `tv_tell_agent` | one short rule on the turns that still reach the agent |

**Still not fixed: the wait.** Home Assistant still decides when to stop listening, so with a TV on the
answer can still take up to about 15 seconds to start; only the words are put right. Logos never touches
the TV (no mute, no volume, no service call): it only reads whether it is on. A separate change is looking
at ending the wait itself ("Logos ends the listening itself", below). Also still open: a TV about as loud
as you and in a voice like yours; a very short request (the voice test needs 2 s); a TV that is on but
not heard by the speaker.

**How Logos knows the TV is on.** `gateway/speaker_tv.py` (read only, a `GET` of its state through Logos's
own non-admin Home Assistant account; "Speech that is not for the agent", below, says which TV). Unknown,
unreachable or not found is **off**, and then nothing below differs from before: the same values, the same
words. The speech-to-text service is a separate process and hears a request before the dashboard does, so
while any of the three switches that need it is on, a loop in the dashboard reads the state every 4 s and
tells that service (`POST /tv` on its own door, `gateway/stt_host.py` `send_tv`); the service counts what it
was told as stale after 30 s, so a dashboard that stops means off. The same read keeps the state fresh for
the request itself. A TV switched on in the last 4 s is missed by the first request after it.

**1. A command at the front of the sentence** (`tv_front_command`, `gateway/speaker_front.py`). With the TV
on, when no fixed handler takes the whole sentence, Logos offers the longest leading stretch of words to the
same handlers, in the same order as for any request (the time and timers, the basics, routines, quick
commands and lists, music), so no grammar is repeated. A stretch nobody takes changes nothing, so nothing
is done twice; the first that is taken is done, and what follows it is taken for the TV and dropped. What
decides whether a stretch may be offered is never the words alone:

- *The sound shows a boundary there* (speech-to-text, `find_bounds`: the level falls at least 6 dB and stays
  down for 0.4 s or more, which a pause or a quieter TV does) and the speech after it is clearly not you
  going on: its loud level is at least 5 dB under the request's and at least 3 words follow. If the rest begins
  with a word that continues a sentence (and, in, when, et, dans, quand …: the list is in the file, English and
  French), it must be 6 words or more and at least 10 dB under: "turn the lights on | in the kitchen" and "set a
  timer for five minutes | and tell me when the pasta is done" are never cut, "balcony lights on | and then he
  said he would never go back" (a long, clearly quieter rest) is.
- *No sound evidence* (the speech-to-text is not Logos's own, or it did not hear the TV on): the stretch must be a
  sentence of its own, ending with a full stop, question mark or exclamation mark as the speech-to-text
  wrote it, at least two words, and at least 6 words must follow that do not begin with a continuing word.
  Where Logos's own speech-to-text looked and found no boundary, nothing is tried.
- *Never* a stretch that ends on an article, preposition, "and" or a number ("set a timer for five"), and never
  one that holds a word that cancels, removes, clears, locks or undoes (cancel, delete, remove, annule,
  supprime …): those are done only as a whole request. A handler that asks a question back still asks it.
  At most 3 stretches are offered. In doubt, the request goes on to the agent as today.

The sound's word counts come from the speech-to-text's own words and timings (nothing is transcribed twice);
if the words counted from the timings are not the words sent on, no boundary is claimed. The front command
comes before the length gate, which would otherwise have dropped the TV's long tail with the command.
**Recorded** (`logos` stage): `front: true` and `dropped` (how many words were taken for the TV), or
`front: false` when the TV was on and it looked and refused; numbers only. Activity says "the start of the
sentence was a command, the other N words were taken for the TV".

**2. A firmer trim** (`tv_firm_trim`, `gateway/stt.py` `find_trim(firm=True)`). The cautious trim (below) is
asked first and stays exactly as it was. Only if it keeps everything and the TV is on, the same questions
are asked with two looser values: a pause is 14 dB under the request (was 20), and the rest is dropped when its
loudest 0.2 s is 12 dB under (was 15), with up to 3 voice comparisons (was 2; a comparison already made is not
repeated). The pause (0.6 s) and the 2.5 s that must follow are unchanged on purpose: at 0.5 s and 2.0 s a soft
afterthought of 0.8 to 1.2 s, 14 dB under the request, was taken for the TV in every synthetic case. The price,
as measured on 6 Dec for the 12 dB value: a person going on 6 dB softer after a pause lost words in 3% of 119
tests and one going on 9 dB softer in 20% (those figures are from real read speech; at 15 dB they were 2 and 10
of 119). Before and after, on the synthetic cases (60 each; the tail is 6 s of speech-like noise): a TV 10 dB
under the request, dropped 0 of 60 before and 60 of 60 after; 14 dB under, 60 and 60 (the synthetic noise
dips deep, so it left a pause even at the cautious setting; real speech does not, which is why the table
below shows 0 of 120 at 6 to 3 dB and only about one in three at 10 to 15 dB); 6 dB and 3 dB under, 0 and 0
(kept both ways). A person going on 9 dB softer: kept both ways; 12 dB softer: kept before, lost after (60
of 60: the one case that gets worse, and the reason this needs the TV known to be on). A soft last word
(0.4 s at 30 dB under, or 0.8 s at 26 dB under) and Home Assistant's own wait: kept both ways. **Recorded**
(`heard` stage): `tv: true`, and `firm: true` when this pass made the cut.

**3. The voice that said the name** (`tv_opening_voice`, `opening_voice`). With the TV on, when neither trim
cut, the first 2.5 s after the name are the reference and the stretches after it (2 s each, at most 4: 5
voice embeddings, about 0.15 to 0.45 s; the voice model's own time, not measured here) are compared with it. Two
stretches in a row that score under 0.15 (the same as the cautious voice test: another voice) are dropped,
from the quietest moment of the first of them when that is a clear gap, else from its end, so your own last
words are never clipped; the price is up to 2 s of the other voice kept. **Limits**: the reference needs 2 s
of sound and each stretch 1.5 s (on 1 s pieces the same voice scored as low as 0.13), so **a request of
under about 2 s is never judged and nothing is dropped**; a stretch with too little sound breaks the run; the
reference is taken as it is, so when the TV already speaks in the first 2.5 s it is a mixture and fewer
stretches are told apart. It never says who is speaking: that stays with the
voice prints, and only two stretches of the same recording are compared. No audio or embedding is kept beyond
what is kept today. **Recorded** (`heard` stage): `why: opening_voice`, `trimmed`.

**4. The agent is told** (`tv_tell_agent`, `TV_ON_RULE` in `gateway/voice_converse.py`). On a turn that still
goes to the agent while the TV is on, one rule is added beside the "not for me" rule, never in an agent's
personality or the shared souls: the TV is on in the room, so what follows the request may be TV speech: act on
the request at the start and ignore what does not belong to it; if nothing in it is a request to you, the "not
for me" rule applies. It is absent when the TV is off or unknown. **Recorded** (`agent` stage): `tv: true`.

**Added time.** TV off or unknown: nothing in the speech-to-text; in Logos one read of the TV's state, kept
5 s and kept fresh by the loop above, for requests that nothing fixed took (when it is cold, one local `GET`
of about 10 to 50 ms, at most a second). TV on, in the speech-to-text: the firm pass, the bounds and the
word counts are loudness arithmetic (about 2, 4 and under 1 ms for 15 s of audio, measured); the voice
test adds up to 5 embeddings (0.15 to 0.45 s, estimated from the 50 to 90 ms a comparison took on 6 Dec),
and only when there is more than 4.5 s of speech to compare. In Logos: each stretch offered to the
handlers costs what a request that matches nothing costs today (milliseconds, at most 3), and a command done
at the front saves the agent's whole turn.

**Judged only with a real TV and speaker.** Every threshold above was set on synthetic sound and on the 6 Dec
read-speech figures; none has been heard on the real speaker, which levels its sound (below) and so narrows
loudness differences, makes quiet TVs louder, and may make the firm values keep less than the figures say.
Whether a TV 8 to 15 dB under really leaves a boundary, how often a person pauses at one of the boundaries, how
a French TV and a quiet room behave, and the added time of the voice test are open. The Settings › Speaker ›
Tests counts ("acted on N", and first-time success with each switch on and off) are how to find out.

**The usual trim, always on.** Its own speech to text (`gateway/stt.py`, `find_trim`) drops what came
after the request before it makes the words, so the fixed commands see the request alone, and the
voice print is not made from the TV either. It looks at loudness and voices, never at words, so it
is the same in English and French:

1. It looks for a **pause** after the request: 0.6 s that is at least 20 dB under the request's
   loud level.
2. It drops what follows the pause only when that is clearly **not you going on**:
   - **quieter**: nothing after the pause comes back within 15 dB of the request, not even for
     0.2 s; or
   - **another voice**: what follows is at least 3 dB quieter and the voice model (CAM++, the one
     the voice prints use) scores it under 0.15 against the request. Both sides need 2 s of sound
     for this, so a short request is judged by loudness alone.
3. Otherwise the pause was yours, everything is kept, and the next pause is asked the same.
4. Nothing is dropped unless at least 2.5 s follow the pause: with no TV, Home Assistant stops
   about a second after your last word, and a soft last word must never be taken for the TV.

What it cannot fix, from 6 Dec (the wait is above): a TV about as loud as you (no pause and no difference
to find: everything is kept) and a TV less than about 20 dB quieter than you (mostly kept; the firm values
above help when the TV is known to be on). The speaker levels its sound ("What the speaker sends", below):
its audio chip raises quiet sound towards the level of speech, so a TV that is much quieter in the room
arrives less so, and more so the longer it goes on. The loudness test therefore drops less on the real
speaker than the figures below suggest; how much less is not known until it is tried there. The proper
fix is Logos ending the turn itself, as soon as it has a whole command, through the Home Assistant
integration: built 7 Dec, off by default and not yet tried on the real speaker ("Logos ends the listening
itself", below). It also ends the wait.

**The values, and why.** Wrongly cutting you off is worse than keeping TV words, so each leans
towards keeping (the constants `TRIM_…` in `gateway/stt.py`, each with its reason). Measured 6 Dec on
this dev machine with the image's 120 reference clips made to sound like the speaker (read
sentences, not commands; the "TV" is two other readers), not with the real speaker:

| What was played | Dropped |
| --- | --- |
| One person, a whole sentence, then Home Assistant's wait | nothing, in 120 of 120 (with a 10 dB pause and a 1 s minimum, half lost their soft last words) |
| A person who pauses 0.9 s and goes on as loud, then 5 s of quiet room | the room only; no word lost in 119 |
| The same, going on 6 dB softer | words lost in 2 of 119 |
| The same, going on 9 dB softer | words lost in 10 of 119 |
| The same three, followed by another voice 8 dB under instead of the room | the other voice dropped in 34 of 357; words lost once (a person 9 dB softer taken for another voice) |
| A 3 s request, a 0.8 s gap, then another voice 25 dB under it | dropped in 120 of 120 |
| The same, 20 dB under | dropped in 114 of 120 (102 quieter, 12 another voice) |
| The same, 15 dB under | dropped in 42 of 120, all by the voice |
| The same, 10 dB under | dropped in 36 of 120, all by the voice |
| The same, 6 dB under | dropped in 11 of 120 |
| The same, 3 dB under or as loud | kept, 120 of 120 |
| Another voice all along, under the request and after it: 20 dB under | dropped in 113 of 120 |
| The same, 15 dB under | dropped in 20 of 120 |

So today it reliably drops only a TV that arrives about 20 dB quieter than the request, and one in
three of those that are 10 to 15 dB quieter. The loudness test costs under 2 ms. The voice
comparison costs 50 to 90 ms and is made at most twice a request, only when there is a pause with
2.5 s after it: at most about 0.2 s (0.19 s measured) on a request that had a TV behind it, nothing
on one that had not. When the TV is dropped, less is turned into words, which saves more.

**In the record.** The `heard` stage of the request's record (above) has `listened` (seconds of
audio Home Assistant sent), `stopped` (`pause`, or `limit` when it ran to 14.5 s or more: worked out
from the length, Home Assistant does not say why it stopped; or `complete` when Logos ended the
listening itself, below), `trimmed` (seconds dropped, 0 when
none) and `why` (`quieter`, `other_voice`, or `opening_voice`; with the TV on also `tv: true` and `firm: true`, above).
Activity shows it in the opened request: "Heard: 2.1 s
of speech. Listened 14.9 s, stopped at the limit; dropped the last 11.6 s (quieter than the
request)". `docker logs logos-stt` says the same in numbers. These are there only when Logos's own
speech to text heard the request and someone in the house has a voice print (that is how its
figures reach the record today); with the TV on and the front command looking, the row is fetched for it too.

**Switching it off.** Add `STT_TRIM=0` to `~/.config/logos/speaker` and run
`scripts/logos-agent up household`: the container is made again and says "what follows a request is
kept (STT_TRIM=0)" as it starts. The record still says how long was listened to. Without the line
it is on.

### Speech that is not for the agent (16 Dec, speaker test `ignore_overheard`, on)

**What you notice.** After a false wake, or with the TV on, the microphone can catch long talk that
is not a request. The speaker now says nothing at all: no words, the ring simply goes dark, nothing
appears in the agent's chat, no phone alert. A real command or question is never affected: anything
Logos does itself is done first, whatever its length, and a short request always reaches the agent.
In Activity such a request shows as "Not answered" with the reason, and the digest counts it.

**How.** Two checks, for a request Logos did not handle itself:

1. **Length (Logos, before the agent).** The words left after the wake word and the trim are
   counted (`gateway/speaker_gate.py`). With the TV on, more than 35 (`WORDS_TV`) is not for the agent.
   With it off or not known, more than 80 (`WORDS_QUIET`). A voice recognised as someone who lives
   here gets half as much again (`KNOWN_FACTOR` 1.5: 52 and 120): a person, not the TV. The numbers are
   a judgement, not a measurement: a command or question is typically under 20 words, and wrongly
   ignoring a real question is worse than passing overheard talk to the agent. The record's reason is
   `too_long`.
2. **The agent's own word.** Every turn that does not follow a question tells the agent (a follow-up
   already had its own rule): if what was heard does not read as said to it (people talking, a TV, half a
   sentence), reply with exactly `[not for me]`. The token alone, ignoring case, spaces and a final full
   stop, is silence: no speech, the microphone closed. The reason is `agent_said_not_for_me`. A
   short question or command is always for it.

**The TV is only read.** Logos never mutes, silences or changes the TV in any way; it only asks Home
Assistant whether it is on, with its own non-admin account, a `GET` of its state: kept 5 seconds, within
one second at most, and only when the length lies between the two bounds. Not reachable or not known counts
as off. Which TV: `SPEAKER_TVS=<device id>:media_player.living_room_tv, …` in `~/.config/logos/speaker`;
when not set, and the house has exactly one speaker and Home Assistant shows exactly one `media_player`
with `device_class: tv`, that one (looked up again every 10 minutes); otherwise there is none.

**Nothing is kept.** No post in the agent's chat (`logos-speaker-chat` skips the token as before), nothing
in Routines › Not understood (the gate comes before it), no phone alert, no clip of the voice
(`voice_learn.note_turn` is not called). Only the request's record (fixed words, a number) and the wake
word's own false-wake count. Where the words can still be read: for the agent's own answer, in the agent's
speaker conversation (its session on the agent's machine: the heard words and the token), because the
turn happened; the length gate never reaches the agent, so there is nothing.

**Streaming and fillers.** An answer that starts with `[` is never spoken (the first sentence waits), and
the "One moment." filler is held back once such a start has arrived. A filler is said when 1.8 s pass
with no word at all, so a slow agent that then answers with the token leaves the speaker saying "One
moment." and then silence. That cannot be avoided without delaying every real answer.

### Logos ends the listening itself (7 Dec, off by default, not yet tried on the real speaker)

Dropping the TV's words puts the request right, but you still wait for Home Assistant to stop
listening. This ends the wait for the requests Logos does itself: as soon as "turn off the kitchen
lights" has been heard and a short pause follows, the listening stops and the lights go off, whatever
the TV says next.

**Why it needs the Logos integration in Home Assistant.** Home Assistant's own Wyoming speech to
text sends all the audio before it reads anything back, so the server has no way to say "that was
the whole request". The Logos integration (the `logos-voice-pe` repository, 0.5.0) has its
own speech to text entity, which talks to the same `logos-stt` and reads while it sends.

**How a turn goes.**

1. The entity tells `logos-stt` that it reads while it sends (a Wyoming event, `logos-stream`), then
   sends the audio as it comes.
2. At a pause, `logos-stt` makes the words so far and sends them (`logos-heard`: the words and how
   much audio they cover). A pause here is 0.4 s at least 20 dB under the request's loud level, found
   the same way as above; the words are made at most three times a turn.
3. The entity asks Logos: `POST /api/v2/voice/complete` with the words and the speaker's token (the
   one `voice/converse` uses). The answer is `{"complete": true}` or `false` and nothing else.
4. On yes, the entity stops taking audio, tells `logos-stt` which words it means (`logos-end`) and
   ends the audio. `logos-stt` makes the final words from the audio up to that pause alone, so
   nothing said after it is in them. Home Assistant goes on to the conversation, and the speaker's
   microphone stops.
5. On no, nothing changes: the audio goes on until Home Assistant's own silence detection ends it,
   as before, and what follows the request is trimmed as above.

**Where the yes or no is decided, and why there.** In the dashboard (`gateway/voice_complete.py`),
because that is where the fixed commands live; the integration asks, not `logos-stt`. The speech to
text container faces the home network with no login, so it holds no token for the dashboard and
never calls out, and that stays so. The integration already has Logos's address and the speaker's
token.

**Asking changes nothing.** The route only says yes or no. It does not do the request, answer it,
post it, learn from it or keep it; the wake word is looked at without being used up; a question
waiting for its answer is left alone; for a light command the house is read, never switched. The
words then arrive at `voice/converse` as always, and everything is decided there.

**What counts as whole.** Only what the fixed handlers do at once from the words alone, with the
same matchers, in English and French:

| Whole | Never whole (waits for Home Assistant, as before) |
| --- | --- |
| "stop", "OK" while a timer rings | anything for the agent |
| a timer or alarm with its length or time; cancel, pause, "how long on the timer" | "set a timer" with no length yet |
| the time, the date, the volume, the music, "stop", "never mind" | a follow-up without the wake word (it may answer a question) |
| one of the agent's routine phrases | lists ("add milk …": people pause between the things they add) |
| a light or scene command the house has, one scene only | undo, yes or no, a scene that several rooms have |
| | words that end as if more is coming: "… and", "… for", "… pour", a comma |
| | anything that fails or takes too long (the house not answering within 1.5 s) |

**The risk: cutting you off.** If you pause for 0.4 s in the middle of a longer request whose first
part is a request of its own, the first part is done and the rest is not heard: "set a timer for
five minutes … and thirty seconds" sets five minutes; "what time is it … in Tokyo" tells the time
here. That is the price of not waiting, it is why this is off unless switched on, and it is the first
thing to watch when trying it. The words-so-far check on "more is coming" catches only sentences
that visibly hang.

**What it cannot do.** A TV within about 20 dB of your voice leaves no pause to find, so nothing is
asked and Home Assistant decides as before (the speaker levels its sound, which narrows that gap:
"What the speaker sends", below). The listening limit, next, is the backstop for that. Requests for
the agent are never ended early.

**A listening limit.** `STT_LISTEN_MAX_S=10` (3 to 14, off by default) tells the same entity to stop
after that many seconds whatever is heard, instead of Home Assistant's 15. The record then says
`limit`. It needs the entity with "Let Logos end the listening" on, and it cuts off anyone still
speaking at that point.

**What it costs.** Measured 7 Dec in the `logos-stt` image on this dev machine (4 threads, read
sentences from the image's reference voices, not the real speaker): making the words so far takes
about 0.11 s for 1 to 1.5 s of audio, 0.14 s for 2 s, 0.16 s for 3 s, 0.21 s for 4 s, 0.28 s for 6 s
and 0.39 s for 8 s. So a three-second request is ended about 0.4 s (the pause) + 0.16 s (the words)
+ the question to Logos after its last word; the question was not measured (two hops on the home
network, and for a light command one read of the house). With no TV that is about what Home
Assistant's own second of silence takes; with a TV it replaces a wait of up to 15 s. A request that
is never whole pays for up to three of these while it is still being spoken, and nothing at its
end. The final words are made once more, from less audio than before.

**In the record.** `stopped` is `complete` ("stopped by Logos: the request was whole"), `listened`
is what had been sent by then, and `trimmed` is what arrived after the pause while the question was
asked. `docker logs logos-stt` has a line per look ("at a pause: 2.3 s so far in 0.14 s") and says
"ended here: a whole request" on the final one. Never the words.

**Switching it on** (three switches, each off by default; any one off is today's behaviour):

1. On the Logos machine, add `STT_END=1` to `~/.config/logos/speaker` and run
   `scripts/logos-agent up household`. `logos-stt` says "a whole request ends the turn (STT_END=1)"
   as it starts, and the dashboard's route starts saying yes (it reads the same file).
2. In Home Assistant, update the Logos integration, open its Configure, add its speech to text
   entity and choose that entity as the voice assistant's speech to text.
3. In the same Configure, switch on "Let Logos end the listening".

Do 2 without 3 first: the entity then behaves exactly like Home Assistant's own Wyoming speech to
text, which checks the new entity by itself.

**Switching it off.** Any one of: "Let Logos end the listening" off in the integration; the
voice assistant's speech to text back to the Wyoming one; or `STT_END=1` removed and
`scripts/logos-agent up household`. `logos-stt` sends the new events only to a client that asked
for them, and a `logos-stt` or a Logos without any of this is simply never asked, so the two sides
can be updated in either order.

**Not yet checked.** Everything above ran against stand-ins: the pause finding on made-up sound,
the route with a stand-in house, the integration in a test Home Assistant (2026.2.3) with a stand-in
server and with `logos-stt`'s own code without its models. Not on the real speaker, not through the
installed Home Assistant, and not with a real TV.

### A TV that keeps the speaker listening: Logos ends it (16 Dec, speaker test `tv_end`, off)

**What you notice.** With the TV on, "turn on the balcony lights" or "what does this word mean?" is answered up to
15 seconds late, because the TV's talk keeps Home Assistant listening. With this on, the listening ends about two
seconds after your last word, when only something much quieter than you has followed. The ring goes from listening to
thinking as it always does; nothing else on it changes. Off by default: it is the riskiest of the TV changes, so
turn it on deliberately (Settings, Speaker, Tests, "End listening early when a TV keeps it open") and compare.

**Why Logos can do this without touching the speaker's firmware.** Home Assistant's own speech to text reads nothing
until all the audio has been sent, but the Logos integration's speech to text entity ("Logos ends the listening
itself", above) reads while it sends. When such an entity returns its words, Home Assistant ends that stage, shows
"thinking", and the speaker's own firmware closes the microphone on that event. Both are in Home Assistant's own
code (`assist_pipeline` `speech_to_text`, ESPHome's `voice_assistant` on the "speech to text ended" event), so this
does not lean on anything private. Home Assistant's "finished speaking" setting is no help here (relaxed, default and
aggressive are 1.25, 0.7 and 0.25 s of silence): a TV is never silence to it, so a different setting changes
nothing for the TV and only cuts people off the rest of the time.

**When it ends the listening.** All of these, and the listening goes on exactly as today if any one fails:

1. The switch is on, "Let Logos end the listening" is on in the integration, and the speaker's TV is on (read only, as
   for "Speech that is not for the agent": not known counts as off).
2. The request has ended by Logos's own measure: a pause of 0.4 s that is 20 dB under the request's loud level (the
   pause "Logos ends the listening itself" uses; the words so far are made for it).
3. Since the start of that pause everything has stayed at least 15 dB under the request (its loudest 0.2 s, the
   trim's `TRIM_QUIETER_DB`) for 2 s (`TV_END_QUIET_S`, `gateway/stt_tail.py`). Anything louder in that time, the
   person going on or the TV getting louder, drops that pause; the next one is looked for.
4. Logos agrees (`gateway/voice_tv_end.py`, asked by the integration; the container's figure is checked again): the
   words so far are more than the name alone, are not more than 35 (`WORDS_TV`), and do not end as if more is coming
   ("... and", "... pour", a comma). The yes or no is all it says: it does nothing, answers nothing, and never
   touches the TV.

**The words.** The final words are made from the audio up to that pause alone (as when a whole request ends it), so
the TV's talk is not in them and the voice print is not made from it.

**Why 2 seconds, and why these.** Home Assistant's relaxed wait is 1.25 s of silence, and this household chose relaxed
because shorter cut commands off. This rule also accepts a TV's speech as "not you", which silence detection does not,
so it waits longer than relaxed: 2 s, and the container's pause must be 0.4 s of it. The 15 dB is the trim's own value
(measured 6 Dec: a person going on 9 dB softer lost words in about one test in five at 12 dB, and in 10 of 119 at 15 dB). A longer wait costs time and
saves little: the saving is already about 10 seconds. The route refuses a figure under 1.9 s (`TV_END_QUIET_MIN_S`).

**Failure modes, and the guard for each.**

| What goes wrong | Guard |
| --- | --- |
| You pause 2 s in the middle of a long question with the TV audible, then go on: the rest is not heard | The price of the rule, and why it is off by default. 2 s is longer than Home Assistant's relaxed wait; "... and", "... for", a comma at the end of the words so far are never ended |
| The name, then a pause (you are about to speak) | The name alone is never ended |
| The TV is about as loud as you, or less than 20 dB under | No pause is found: nothing is asked and Home Assistant decides, as today. This rule helps only with a TV that is clearly quieter than you; the speaker's own levelling narrows that gap, and it is not known how much until it is tried |
| TV off, or Logos cannot read it | Not asked: the TV off is "off"; and a quiet room ends at Home Assistant's own 0.7 to 1.25 s before this does |
| A speaker that cannot be told from another (two speakers, one TV each) | The integration names the one satellite that is listening; if it cannot, Logos uses the only speaker the house has, else says no |
| Home Assistant, Logos or the network is slow or down | The integration waits 2 s for the answer, no answer is no, and the container sends each question at most three times a turn |
| A container or a Logos from before this | Neither sends nor reads the new event or fields; either side can be updated first |

**In the record.** The heard stage has `stopped: tv_quiet` ("stopped by Logos: only the TV was left after the
request"), `listened` (seconds sent when it ended: the time it took), and `trimmed` (what arrived after the pause).
Settings, Speaker, Tests then counts the requests made with `tv_end` on against those made with it off, as for the
other switches. `docker logs logos-stt` says "ended here: quiet after the request". Never the words.

**Time saved.** With a TV 20 dB under you: about 2.0 s after your last word, plus 0.1 to 0.3 s to make the words so
far and the question to Logos (a few tens of ms on the home network), against up to 15 s. Measured here only on made-up
sound (noise that swells like syllables), never on the real speaker with a real TV.

**Switching it on.** The integration (0.6.0 or later) with its speech to text entity chosen as the voice assistant's
speech to text and "Let Logos end the listening" on; then the test switch. `STT_END` is not needed. Off: the switch, or
any of the integration's.

**Not yet checked.** The real speaker with a real TV: how often a TV leaves a 20 dB gap, what the levelled microphone
does to it, how often a real pause in a question is long enough to be cut. That is what the Tests page is for.

### A command said straight after the name (8 Dec, speaker test `gap_free_start`, on)

"Alexa, turn on the balcony" said in one breath reached speech-to-text as "Balcony.", "Sun on balcony",
"Turn off Balk". Logos put many of those right in words, but the start of the audio itself was missing.

**Where it went.** Home Assistant (2026.2.3, `homeassistant/components/wyoming/wake_word.py` and
`assist_pipeline/pipeline.py`) streams the speaker to `logos-wake` in 10 ms chunks until it reads the Detection; it then
keeps the one chunk it was waiting for (`queued_audio`) and starts speech-to-text with that. Everything before reached
the wake service only. The pipeline has its own buffer for this (`audio_seconds_to_buffer`), but it is 0 unless the
pipeline is started with other wake word settings: no satellite in Home Assistant (ESPHome, the Voice PE, Wyoming
satellites) passes any, and there is no setting for it in the UI or YAML; only the `assist_pipeline/run` websocket
call takes it. So changing Home Assistant is not a setting but a code change, and this is done on our side instead.

How much: the keyword spotter decodes in steps of 0.32 s, so a Detection comes 0.31-0.71 s after the name ends (median
0.55 s; measured 8 Dec, below); with no pause after the name, that is 0.1-0.6 s of the command (median 0.4 s): "turn
on the" in "turn on the balcony". The second check runs alongside since 7 Dec and adds nothing to this.

**What is done.**

1. `logos-wake` keeps each stream's last 10 s in memory (`gateway/wake.py` `Ring`). At a Detection it sends the last 3 s
   before it, and whatever still arrives until Home Assistant hangs up (it does so on reading the Detection; at most 1 s,
   sent 0.5 s after the wake at the latest), to `logos-stt` (a Wyoming event, `logos-wake-fill`, over the address the
   second check already uses). With a key: `logos-stt` faces the LAN, so a fill without the key both containers are given
   (`STT_FILL_KEY`, `WAKE_FILL_KEY`, made from the dashboard's speech-to-text token but not that token) is refused.
2. `logos-stt` holds it in memory (`gateway/stt.py` `Fills`), for the next request whose stream starts within 3 s
   after the wake (or 1 s before its stamp). Wyoming does not say which speaker a stream is from, so this is matched
   by time, like the agent called: two speakers woken within a second of each other could swap. Used once, dropped
   after 30 s, four at most.
3. When that request ends, the last 2.5 s of the fill before the point where Home Assistant's stream starts in it go in
   front of the request. The point is found by cross-correlation of the stream's first 0.5 s with the fill (the two are
   the same digital audio, so a real overlap scores about 1.0; a silent start cannot be lined up and is taken as
   following on): nothing is heard twice.
4. The words are made from the two together, **name and all**, and everything up to the end of the wake name is dropped
   from the words, by Parakeet's own token times: the last appearance of the name (from `names.json`, through the
   wake service: "Hey Juno" looks for "juno") that starts before Home Assistant's stream does, written as Parakeet may
   write it ("Alexa", "Alexia", "Elexa", "Lexa", "Alex", "Alexor", "a lexa"; a name under 5 letters exactly). The
   punctuation after it goes and the first letter becomes a capital: "Alexa, turn on the balcony." gives "Turn on the
   balcony." The words after the name never hold it again.
5. No name heard there: the words are made from Home Assistant's audio alone, as before.

The trim of what follows a request and "Logos ends the listening" look at Home Assistant's audio as before (the pauses,
`samples` and `upto` are its own). The words so far that "Logos ends the listening" sends are made the same way as the
final words, so Logos is asked about "turn on the balcony", not "balcony". The voice (voice prints) and the speech
measured are from the end of the name on.

**Why the name is heard and then dropped, not cut out of the audio.** The first version cut the audio at the name's
end by the token times. Parakeet's times are in steps of 0.08 s and the boundary inside "Alexaturn" is not clean:
of 18 requests the cut (at the next word's start) gave the command clean 6 times, a piece of the name 9 times ("a
turn on the balcony", "Sir, turn off …", "us set a timer"; "Next a …", "Lexaturn …" when cut at the name's own end)
and nothing at all 3 times, and no margin either way did better. Heard whole, the name is a word of its own and is
dropped exactly: 18 of 18, and 32 of 32 with every voice that woke. It costs about 0.1 s more work (up to 2.5 s more
audio per request).

**Nothing on disk.** The wake service's ring and the fill are in memory only and go with the stream or after 30 s;
`docker logs` never has words or sound. The timed clip test (`unclear_capture`) is unchanged.

**In the record and the log.** The `heard` stage gains `filled`: seconds of the command after the name that Home
Assistant had not sent (0 when nothing was missing; absent when no fill came or the test is off); Activity shows "+0.4 s
from the wake". `docker logs logos-stt`: `heard 2.1 s +0.4 s from the wake (…)`, or "(the wake's audio had no name in
it)". **On the Tests page** the row says, beside on and off, how many requests had their start filled in and by how
much on average ("start filled in 14 (0.42 s)"). To see whether it helps, turn it off for a few days and compare
"worked first time" with it on and off; the clipped-word helps (`turn_guess`, `clipped_names`) should then be needed
less with it on.

**Measured (8 Dec, this machine, synthetic only).** Twelve English Piper voices saying "Alexa turn on the balcony",
"Alexa, turn off the kitchen lights" and "Alexa set a timer for five minutes", three French voices "Alexa, allume le
balcon", each with 1 s of room before, 2 s after (-55 dBFS); streamed in real time through the real `logos-wake` (the
shipped "Alexa" with its second check) and the real `logos-stt`, Home Assistant's side played as its code does
(`queued_audio`).

| | woke | the command heard whole |
| --- | --- | --- |
| Before (switch off) | 34 of 39 | 3 of 34: "Balcony.", "the kitchen lights.", "for five minutes.", "Thank you.", and 10 with no words at all ("[unclear]") |
| With it (on) | 34 of 39 | 34 of 34, the French too ("Allume le balcon.") |

The Detection came 0.31-0.71 s after the name ended (median 0.55 s; it lands on the spotter's 0.32 s steps), and Home
Assistant's stream started 0.07-0.56 s after the command did (median 0.40 s). Making the words took about 0.1 s longer
(median 0.33 s against 0.22 s on this machine, 4 threads). Parakeet often makes no words at all of audio that starts
in the middle of a word, which is why "[unclear]" was so common without it.

**Not yet checked** on the real speaker, through the installed Home Assistant, or with a real voice. The levelled
speaker audio, a room and a person pausing differently may change the numbers; the matching by time with two speakers
is untested.

**Switching it off.** Settings › Speaker › Tests › Hearing, "Hear a command said straight after the name". Both
containers follow within seconds (the wake service reads `tests.json`; speech-to-text gets the switch with the
household words). Off is exactly the behaviour before: nothing is kept or sent.

### Speaker tests (7 Dec)

Many changes to how the speaker wakes, hears, understands and answers went in on one day, and nobody
could tell which of them helped. Each is now behind a switch in **Settings › Speaker › Tests**, for
whoever manages Logos and the speaker's household admins (the `voice_tuning` capability). The
registry is `gateway/speaker_tests.py`; every switch has an id, a label, a default (the behaviour
before the switches existed), where it applies and an ⓘ line.

| Group | Switch (id) | Default | Where |
| --- | --- | --- | --- |
| Waking | Wake at once on a maybe (`wake_at_once`): off, the second check runs before the wake | on | wake |
| Waking | A cut-off name still wakes it (`name_near_miss`): "Alex", "Elexa", "Lexa", "a lexer" for a bare name of 5 letters or more; never two sounds off, never a cut-off name in the middle of what was said | on | wake |
| Waking | Wake sound (Home Assistant's own `switch.<speaker>_wake_sound`, read and set there) | as set in HA | Home Assistant |
| Waking | Its name stops a ringing timer (`name_stops_ring`): what was said after the name is answered as usual | on | Logos |
| Waking | Listens again 0.1 s after an answer (the firmware's; shown, not a switch) | on | firmware |
| Hearing | Hear a command said straight after the name (`gap_free_start`): see "A command said straight after the name" | on | wake, speech-to-text |
| Hearing | Drop what follows the request (`stt_trim`); `STT_TRIM` in the speaker file wins | on | speech-to-text |
| Hearing | Drop the TV more firmly while it is on (`tv_firm_trim`): see "When a TV keeps the speaker listening" | on | speech-to-text |
| Hearing | Keep the voice that said the name (`tv_opening_voice`): the same, TV on only | on | speech-to-text |
| Hearing | End listening at a whole request (`stt_end`); `STT_END` in the speaker file wins | off | speech-to-text |
| Hearing | End listening early when a TV keeps it open (`tv_end`) | off | speech-to-text, Logos |
| Hearing | Say when speech had no words (`unclear_sorry`): "Sorry, I didn't catch that." | on | Logos |
| Hearing | Keep unclear speech for 2 hours (`unclear_capture`, timed) | off | speech-to-text, wake |
| Understanding | One unclear word before on or off is "turn" (`turn_guess`) | on | Logos |
| Understanding | A cut-off room or light name (`clipped_names`): "Turn off Balk." | on | Logos |
| Understanding | Polite wordings are quick commands (`polite_commands`) | on | Logos |
| Understanding | A garbled start before a timer (`timer_garbled_start`): "It's not a one minute timer" | on | Logos |
| Understanding | Logos answers the time and date (`time_and_date`): "Time?", and the day and time on every agent turn | on | Logos, agents |
| Understanding | Overheard speech is not answered (`ignore_overheard`): see "Speech that is not for the agent" | on | Logos |
| Understanding | A command at the front of the sentence (`tv_front_command`): the same, TV on only | on | Logos, speech-to-text |
| Understanding | A filler on its own is not answered (`fillers_silent`), unless the last answer asked something | on | Logos |
| Understanding | Learn from a request said again (`learn_from_retries`): see below | on | Logos |
| Understanding | Names by how they sound (`names_by_sound`): "balkony", "Sovo" for Soho | on | Logos |
| Understanding | Whole requests by meaning (`meaning_match`): "can I have the balcony light" | on | Logos |
| Understanding | Voice notes may be misheard (`voice_note_context`): a voice note in the chat is marked so for the agent | on | agents |
| Answering | The agent is told the TV is on (`tv_tell_agent`): one rule on a turn that reaches the agent, TV on only | on | Logos |
| Answering | Routines change only when asked (`routines_asked_only`) | on | Logos |
| Answering | Timers start only when asked (`timers_asked_only`) | on | Logos |
| Answering | An answer of only details says it is in the chat (`details_in_chat`) | on | Logos |
| Answering | Ask again after "no such device" (`denied_ask_again`) | on | Logos |
| Answering | … also after other tools (`denied_after_other_tools`): only tools that changed nothing, none of the house's | on | Logos |
| Answering | A question answered from a reading is believed (`question_read_backed`) | on | Logos |
| Answering | A failed timer tool backs no claim (`failed_tool_no_claim`) | on | Logos, agents |
| Answering | The agent knows it may have misheard (`misheard_context`): see below | on | Logos |
| Answering | A command that did nothing is tried once more (`firm_second_try`): see below | on | Logos |

**Where the switches go.** One file, `~/.config/logos/speaker-tests.json` (owner-only), holds only
what was changed; it is read again whenever it changes, so a flip applies at once. The wake word
service gets its own copy in its state folder (`tests.json`, read again every 3 s). The speech-to-text
container gets its switches with the household words (`POST /words`, every minute and at once on a
flip). Each agent gets `logos-tests.json` in its home, read by the logos-turn-time, logos-fast-home
and logos-voice-tag plugins on every turn. `STT_TRIM` and `STT_END` are no longer passed to the container unless they are
in the speaker file, so the switch decides when they are not.

**What is measured.** Every speaker request's record keeps the ids of the switches that were on
(`tests`; registry ids only). The page counts, per switch and for the last 7 days, the requests made
with it on and with it off, and the share that *worked first time*: done or answered, and no other
request from the same speaker within 30 s (a follow-up the answer asked for is not one). "Didn't
catch that", a failure and a request not answered count as not first time; a false wake, words
without the wake word and a filler alone are not counted. Only records made since the switches exist
are counted. Numbers only, no judgement.

**Speech with no words.** Speech-to-text now sends `[unclear]` instead of `[nothing heard]` when it
heard 0.8 s of speech or more and made no words of it. After a certain wake (the first spotter was
sure, the second check said it was the name, or the button), Logos keeps a record (`unclear`, or
`nothing_said` when there was no speech) where before there was none, and with `unclear_sorry` on
says it did not catch that and listens once more. A wake the second check turned down stays silent
and unrecorded.

### How Logos understands other wordings (7 Dec)

Three switches of Understanding let Logos do more requests itself instead of passing them to the agent.
Each thing done this way is said back plainly ("Done: balcony light on."), is in Activity › Just done
with **Undo**, and its request record says how it was understood (the Logos step's reason:
`sounds_like`, `meaning` or `learned_retry`). Undoing the same wording twice leaves it to the agent from
then on, as for every quick command.

- **Names by how they sound** (`names_by_sound`, `gateway/fast_home.py` `sound_key`). Only the name is
  compared, by a sound key: "balkony" is Balcony, "kitchin" is Kitchen, "reads" is Read, "Sovo" and
  "so ho" are the scene Soho. Never when two names sound the same, never for a name heard in fewer than
  4 letters ("hal", "be"), never for action words. "Server" is not Soho.
- **Whole requests by meaning** (`meaning_match`, `gateway/meaning.py`). Tried only when the sentences
  Logos knows did not match: "make the kitchen as bright as it goes" (100%), "can I have the balcony
  light", "kill the lights in the lounge", "put Soho on in the living room". What to do must be in the
  words (on, off, a level); a light, room, switch or scene must be named; every other word that carries
  meaning must be one of these. Never a question, never "don't", "not", "leave" or "never", never a
  sentence about something else ("the kitchen was too bright yesterday", "what is Soho", "turn the music
  on in the kitchen"), never two things at once or a time. Lights, scenes and switches only. Each named
  candidate is scored against the request and the best must be clearly ahead of the next (a threshold
  and a margin). The candidates (every light, room, switch and scene, and the household's learnt
  wordings) are made again when the house or the wordings change. Scored by the words, in under 1 ms;
  the Logos embedder (`logos-embed`, 6 to 9 ms a request once loaded) is used only with
  `LOGOS_MEANING_SCORER=embedder`, because with these rules it understood fewer requests and stopped
  no wrong one (measured 7 Dec).
- **Learn from a request said again** (`learn_from_retries`). When a request at a speaker went wrong
  (Logos did not do it and the agent made no light, switch or scene call that worked) and,
  within 25 s at the same speaker, a request Logos did at once followed, the first words become another
  wording of what was done: "Tunnel balcony" then "turn on balcony", "Turn off balk" then "turn off
  balcony". Only when the two share a room, light, scene or switch name, or sound alike; never one word,
  fillers, a wake word, a question, a "not", "turn up" or "brighter", a time or a timer; never over a
  wording that already means something else, nor one Logos understands already. At most 30 are kept (the
  least used go first). They are in Routines › When you say ("learned from a retry"), each with
  **Remove** on its command's page; Undo straight after also forgets it.

The agent's own learning was fixed on the same day: a wake word in front ("Hey Juno, turn on the
kitchen") is left out of what is learnt, and "turn up" or "a bit brighter" is never learnt as a fixed
level. Wordings learnt before then are not changed: remove those in Routines.

**Keeping unclear speech.** While `unclear_capture` is on (2 hours), speech-to-text keeps each unclear
request as a .wav with its measurements (seconds, speech, trim; never words, there were none) in the
container's memory (`docker cp logos-stt:/tmp/clips .`), and the wake word service keeps each wake its
second check turned down, with what speech-to-text heard in it, in its state folder (`clips/`). At
most 20 each; deleted when the time is up, when it is turned off, or with Delete all on the page.
Since 13 Dec each one is a row under **Listening tests** on the same page (when, what was heard in it,
which name and how it was heard; "Unclear speech" for speech-to-text's), opening a sheet with Play and
Delete. The audio is served to that page only (`GET /api/v2/speaker/tests/clips/<id>/audio`, the Tests
page's permission, `voice_tuning`), straight from where it is kept: the wake service's folder, or
speech-to-text's door on 127.0.0.1 (`/clips/list`, `/clips/audio`, `/clips/delete?id=`). Nothing is
copied, and nothing is kept longer.


Every exchange at the speaker also shows in the agent's chat: its main Matrix room (`home_room`, where
its scheduled messages go; for Home, the room everyone in the household shares), in the Logos chat.

    🔊 Heard at the house speaker:
    > “What's on tomorrow?”

    The dentist at ten, then nothing until the evening.

- **The agent posts it**, through its own Matrix client, so it is end-to-end encrypted like its other
  replies (agent plugin `infra/agent-plugins/logos-speaker-chat`, run as the speaker turn finishes).
  The words heard are quoted inside the agent's message: they are never shown as something a person
  typed. When Logos recognised the voice (below) it says who: "🔊 Alex at the house speaker:";
  otherwise only "the house speaker".
- **The full answer**, not the shortened one that was read out.
- **Answered out loud:** a notice (`m.notice`), a record that does not count as unread and that agents
  do not answer. **Too late for the speaker** (it said "I'll put the answer in our chat"): a normal
  message, so it is noticed. The message carries `org.logos.speaker` (`{heard, late}`).
- **The chat conversation is told** (hermes's delivery mirror, into the room's own conversation, not
  one of its threads), so "what did I just ask the speaker?" can be answered in the chat. It goes into
  the room's current conversation: after the daily fresh start (03:00), until someone writes in the
  chat, that is still the day before's, so the note may not carry over. The speaker's
  own conversation stays separate (one per speaker per day): the chat is not read out to the room.
- **In the Logos chat** it shows as the agent's message with a microphone, "Heard at the house
  speaker" ("· answered here" when it came too late) and the words in italics, the answer underneath.
  Only an agent's message is shown that way. Other Matrix apps show the plain text above.
- Not posted: the nightly timing check (`voice-probe-…`), a turn with no answer, and agents without a
  `home_room`. Nothing here is logged but that it was posted.
- The phone alert works as for any agent message: Logos's own alerts show the first words
  (`logos-alert-text`), so whoever has alerts on sees "🔊 Heard at the house speaker: …".
- **When the agent could not take it (3 Dec)**: the AI computer was off, or the agent could not be
  reached, so it never got the words. They are still put in the same room, in the same form, so the
  request is not lost:

      🔊 Heard at the house speaker:
      > “turn on the kitchen”

      At 14:02. Not done: the AI computer is off.     (or: Not done: Home could not be reached.)
                                                      (or: Not done: the AI computer is busy with a game.)

  Logos hands the post to the agent's `logos-fast-home` plugin, as a quick command's is, and the
  agent's own client sends it, encrypted, like every other message in its chat. While the agent is
  running (only the model is off) that is at once. When it is not, the post is **held** until the
  plugin asks again (the agent is back), then sent, oldest first, with the time it was heard ("At
  14:02.", "Yesterday at 22:10."). Held posts are kept in `~/.config/logos/speaker-held.json` (readable
  by Logos only) so a restart of Logos does not lose them; at most 20 per agent (the oldest go first),
  for at most a day, and removed as soon as the plugin has them. Logos never sends one itself: it holds
  no keys for the room, so it could only send it unencrypted. The alert follows Settings ›
  Notifications › At the house speaker, as for the agent's own posts. The words are never logged.
- A turn that sounded like a quick command but was not matched is counted (never its words): in the
  log, and as `logos_voice_quick_missed_total` on `/metrics`, to see which quick commands are worth
  adding. Its words are kept only in the household's quick-commands library file, for Routines › Ready-made ›
  Not understood (how often, when; at most 50, 30 days; one tap makes it a phrase
  of a command; docs/house.md).

Why this way: the speaker turn runs through hermes's HTTP API, which cannot post in Matrix, and Logos
cannot write into an encrypted room as the agent (only the agent's own device holds its keys; a second
device would show as unverified). The plugin runs in the same hermes process as the agent's Matrix
client, so it posts as the agent's verified device. Running the speaker turn inside the Matrix
conversation itself was ruled out: hermes guards a gateway conversation against a second writer, a
speaker question could not wait behind a chat turn, and the spoken-answer instructions would leak into
the chat.

#### Private requests go to your own chat with Home (4 Dec)

Home's exchanges go to the household's shared room, which everyone in the household reads. A request
that was **private to the person asking** goes to **their own chat with Home** instead (a direct chat,
only them and Home), approved by the household admin. All of these must hold:

- **The speaker knows the voice for certain** (voice prints, below: recognising, not learning or unsure),
  so it is known whose request it was. Not recognised: the shared room, as before.
- **The turn was private to them**, judged by the tools Home called, never by the words
  (`gateway/speaker_privacy.py`, `Watch.personal`): any tool D2 treats as someone's private things
  (mail, a private calendar named by `list_calendars`, a turn held as private, below), and for Home the
  tools that act for the one person asking: their energy budget and calendar suggestions
  (`energy_load`, `energy_check`, `protect_rest`, `suggest_energy_rules`, `untagged_events`, `set_kind`,
  `propose_event`, the drafts) and reminders (hermes's `cronjob`). The lights, the shared lists, the
  household calendar, birthdays, timers, the time and the weather stay in the shared room.
- **Their switch is on**: Settings › Speaker › Private requests › "Private requests go to my chat with
  Home" (the `speaker_private` option, `on` or `off`; **on** unless they switch it off).
- **They have joined that chat.** Logos finds it (a room Home shares with them alone, for example one
  they started from the Chats list) or has Home make it (`matrix_host.direct_room`, Home's own account;
  they are invited). It is made the first time they ask something private, or from Settings › Speaker
  (Make it). They join from the Chats list or with Join on that page. Until they have, their private
  requests still go to the shared room (a message they cannot read yet is no better), and the page says
  so. A room someone else was let into, or that they left, is forgotten and found or made again.

How: as the plugin posts, its question to Logos (`op: speaker_held`) answers `{held, room}`; `room` is
the person's own chat, else "" (`gateway/speaker_private.py` `route`, from what is kept: the turn's
watch, the switch, the room's state, asked of Matrix at most every 10 minutes, within the plugin's 3 s).
The plugin posts there, marks the message `own: true` in `org.logos.speaker`, and tells that chat's
conversation, so a follow-up in it knows. If that room refuses the post, the shared room, as before. The
rooms are kept in `~/.logos/speaker-private-rooms.json` (owner-only; room ids, never words). When the
answer was held as private and goes to their own chat, the speaker says "That's private, so I've put it
in your chat." Settings › Who can see what, "What you say at the speaker", is worked out from the switch.

Limits: a household-wide reminder ("remind us all to put the bins out") counts as the asker's, so its
exchange goes to their own chat (the reminder itself is delivered where Home's routines always are). A
private fact the model already knows without calling a tool this turn is not seen (as for D2).

### Each agent in its own voice

Home Assistant's Piper add-on has one voice per pipeline, but more than one agent will answer
through the same speaker (Juno and Robin's agent, once the wake word picks the agent). So Logos
reads the answers out itself: a second small service, `logos-tts`, runs Piper with twelve English
and four French voices and offers them to Home Assistant as a **Wyoming** text-to-speech service.

```
speaker -> Home Assistant -> /api/v2/voice/converse -> agent -> words
                                     |  notes: these words, this agent's voice
speaker <- Home Assistant <- logos-tts (Wyoming, Piper) <- "say these words"
```

- **How it knows who is speaking.** Home Assistant asks only "say these words" (with its
  pipeline's voice). So `voice/converse` puts an invisible mark in front of every answer it hands
  back (`gateway/speaker_voice.py`, `tts.mark`, 27 Nov): three zero-width characters between two
  invisible separators, which spell the voice. `logos-tts` reads the voice from the mark and takes
  the mark off before Piper reads the words, so nothing changes in what is heard.
- **Why a mark: Home Assistant's phrase cache.** Home Assistant keeps the audio of every phrase it
  had spoken, under a key made from the exact words (SHA-1 of the text, with the language, the
  pipeline's voice and the engine). Before the mark, once Home had said "Done.", Juno's "Done." came
  back from that cache in Home's voice. With the mark, Juno's "Done." and Home's "Done." are two
  different texts to Home Assistant, so two cache entries, each in its own voice. The mark names the
  voice, not the agent, so choosing another voice in Settings also gives new entries. Checked in Home
  Assistant 2026.11's own code: the answer goes unchanged from the conversation agent to the cache key
  and to the Wyoming request (no trimming of these characters: they are not whitespace), and an
  announcement (below) goes the same way.
- **The fallback.** It also still notes a hash of the words and the voice for two minutes, in a file
  `logos-tts` reads (`~/.local/state/logos/speaker/said.json`, hashes only), and the same words
  arriving without a mark are read in that voice (the hash ignores the mark).
- **Anything else** (Home Assistant's own announcements, a timer) is read in the voice the
  pipeline names, so set the pipeline to Home's voice too.
- **Choosing the voice.** Settings › Speaker lists your agents and the twelve English voices, each
  with a ▶ to hear a sample, and under **In French** the four French ones (below). For the Household
  agent either of you can change it. It applies from the next answer. The choice is kept in the
  dashboard's database (beside the agents' colours); until someone chooses, the agent's definition
  decides:

  ```yaml
  speaker_voice: en_GB-northern_english_male-medium   # agents/household.yaml (Home's)
  ```

  An agent without `speaker_voice` and without a choice speaks in Home's voice.
- **What it can do:** speak, and nothing else. Wyoming has no login, so anyone on the LAN who can
  reach the port can make it say something; it can read nothing and reach nothing. The container
  is read-only, has no capabilities, no DNS, 1 GB of memory at most, and holds no tokens.
- **The words are never logged:** the log line has the voice, the agent, the length and the time.
- **Cost:** a voice loads on first use (under a second) and is dropped after ten quiet minutes; at
  most two are kept loaded, about 300 MB together. A short answer takes under half a second.
- **Measured 27 Nov** against the built container, over Wyoming as Home Assistant asks: "Done."
  marked with Home's voice gave the very same audio as "Done." unmarked (Piper was handed the same
  5 characters); marked with Juno's voice it came in Alan's; each French voice answered its own mark.

#### Turning it on

1. On the Logos machine, `~/.config/logos/speaker` (not in the repo):

   ```
   TTS_BIND=192.0.2.20      # this machine's LAN address (0.0.0.0 for every address)
   TTS_PORT=10200           # optional, Wyoming's usual port
   ```

2. `scripts/logos-agent up household`. The first time it builds the image `logos-tts:2` from
   `infra/tts/Dockerfile` (a few minutes, about 2.1 GB on disk, most of it the voices) and starts
   the container. Any agent with `speaker_voice:` starts it the same way; without the file it
   says "speaker voices: off" and carries on.
3. In Home Assistant: Settings › Devices & services › Add integration › **Wyoming Protocol**, host
   = the Logos machine's address, port 10200. It shows up as "logos" with its voices.
4. Settings › Voice assistants › the speaker's pipeline › Text-to-speech: choose **logos**, and as
   its voice `en_GB-northern_english_male-medium` (used for Home Assistant's own words). The old
   Piper add-on can stay for other pipelines or be removed.

Check it from the Logos machine: Settings › Speaker › ▶ plays a sample (the dashboard asks
`logos-tts` over Wyoming, like Home Assistant does), and `docker logs logos-tts` shows a line per
answer, e.g. `en_GB-northern_english_male-medium for household: 42 characters in 0.3 s`.

| Part | Version | Why |
| --- | --- | --- |
| `python` slim base image | pinned by digest | runs the server |
| `piper-tts` | 1.8.0 | the speech engine Home Assistant's Piper add-on uses (GPL-3.0, on its own in the container) |
| `wyoming` | 1.11.0 | the protocol Home Assistant speaks to voice services |
| `onnxruntime` | 1.32.0 | what Piper runs on (the voice service's pin) |
| `rhasspy/piper-voices` | fixed revision (12 Nov) | twelve English and three French medium voice models (UPMC has two speakers), fetched at build time only |

### Who is speaking (voice prints, VO.1, VO.2 and VO.3)

Logos learns to tell who is speaking at the speaker from their voice. Once it is sure (VO.3, below),
the household agent answers for that person ("what's on today?" is their day, "add milk" is from them), and a
personal agent (Alex's Juno, later Robin's) answers only its own person and politely says no to anyone
else. Until then it is **learning**: nothing is enforced.

```
speaker -> Home Assistant -> logos-stt (Wyoming): the words, and an embedding of the voice (kept 30 min)
                          -> /api/v2/voice/converse -> "whose voice said these words?" -> agent
```

- **The audio has to reach Logos,** so Logos offers its own speech to text to Home Assistant, as a
  Wyoming service like the speaker voices: `logos-stt`. It turns the speech into words (NVIDIA's
  Parakeet TDT 0.6B v3: English and French, below; v2, English only, is the model Home Assistant's
  Whisper add-on itself picks by default) and, from
  the same audio, works out a voice embedding (192 numbers, the CAM++ model from 3D-Speaker). It
  keeps the embedding in memory for 30 minutes under a hash of the words (so Settings can offer
  "That was me" / "Not me" for half an hour). When the words arrive
  at `voice/converse`, the dashboard asks for that embedding and compares it with the voice prints
  (`gateway/voice_id.py`). Words Home Assistant changed on the way are matched to the one command
  heard in the last 20 seconds, if there is only one.
- **As quick as Home Assistant's own.** Measured 27 Nov on this dev machine, 30 LibriSpeech
  commands of about 4.5 s, from the end of speech to the words: logos-stt 0.3 s (1.1% of words
  wrong); Home Assistant's Whisper add-on container with its default model (the same Parakeet)
  0.25 s (1.1%), with Whisper small 1.1 s (3.6%), base 0.7 s (4.7%), tiny 0.3 s (9.6%). The extra
  50 ms is the voice embedding. It holds about 900 MB of memory. (That was v2; v3 is as quick, below.)
- **Three answers:** that person (`known`), `not sure` (too short, too close to call, just under
  the strictness, or the closest print is still learning), or `someone else`. Only `known` names
  anyone, and only a print that is ACTIVE can be `known`. Under 1.5 s of speech it is never `someone
  else` (below). Home is told who it is in its
  spoken-answer instructions ("The person speaking is Alex …"), and the words reach it as
  `[Speaker: Alex] what's on today?` (which the chat post uses).
  Only the end of the instructions changes with who is speaking, so the warm prompt (above) still
  holds: about a second more when the speaker changes.
- **A personal agent**, once its person's print is ACTIVE, answers only when they were recognised.
  The agent is not run otherwise, and what it says depends on why:

  | heard | Juno says |
  | --- | --- |
  | someone else of the house, recognised | "Sorry Robin, I only answer Alex. Home can help you." |
  | a voice that is not anyone's | "Sorry, I only answer Alex. Home can help you." |
  | too close to call | "Sorry, I couldn't tell who that was. Could you say it again?" |
  | under 1.5 s of speech | "Sorry, that was too short for me to tell who it was. Could you say it again, in a few more words?" |

  While its person's print is still learning (or they have none), it answers whoever says its name,
  is told that the voice is not confirmed, and says nothing private aloud (D2 needs a recognised,
  ACTIVE person). Home (and any agent for everyone) answers anyone; Home asks neutrally ("may be Alex,
  Robin or a guest") when it is not sure.
- **A voice print is a strong hint, not a lock.** A recording of someone's voice can fool it.
  Anything private stays behind the phone-on-the-home-network rule (a later story), not behind the
  voice.

#### Learning first, then recognising (VO.3, 28 Nov)

On 28 Nov a person's own agent refused them at the speaker (they had enrolled on their phone; their
commands at the speaker scored 0.27 and 0.37). The fix asked for: "we need recordings from different distances. Remove
recognising whose voice it is until the agent is sure, with enough recordings, that it can get it right
99% of the time." So every print has a state (`gateway/voiceprint.py`, `gateway/voice_id.py`):

- **LEARNING** (every print starts here, including the ones made before 28 Nov). Nobody is named from
  their voice; a personal agent answers its name without the voice check; someone saying they are a
  person whose print is learning is not checked against it (no alarm, `gateway/impostor.py`), and the
  claim unlocks nothing private.
- **Collecting, labelled by the agent's name.** A command the speaker was woken for by a personal
  agent's name ("Hey Juno" → Alex, its one owner) is a labelled sample of that person, taken from the
  speaker itself (its microphone, the room, every distance and day). It is not added when the words
  claim someone else, when it clearly is someone else whose print is ACTIVE, or when it is **clearly
  unlike the print** ("if a voice is very different then it should … not include that voice"):
  - until 5 labelled samples exist the name alone admits a command (`CORE_MIN`); after that its median
    likeness to the person's samples must reach 0.30 (`ADMIT_CORE`; a median, so a few bad samples cannot
    pull more in; measured below: 1–3% of their own speaker-like commands fall under it, against 90%
    of other people's);
  - it must be more like this person than like anyone else who has a print;
  - and when it is not already above the strictness, more like this person than like any of the
    reference voices.

  What fails is **held back**: listed in Settings for 30 minutes with "That was me", counted, and
  never a miss. Through the household agent ("Hey Home" by default), a command is added only when it is already a clear match for
  exactly one person (well above their strictness, two seconds or more, clean), and never as a label.
  Each sample keeps when it was heard, the seconds of speech, the loudness and how clean (a hint of the
  distance); 60 are kept, a near copy from the same day is not added, and when full the most alike
  sample of the best-covered day goes, so the days and distances stay spread.
- **The self-test.** Before a labelled command is added, the print as it was is asked: would it have
  recognised this? The last 50 answers are kept (commands under 1.5 s are not tests).
- **ACTIVE** when all of these hold (constants `ON_*` in `gateway/voiceprint.py`):

  | | |
  | --- | --- |
  | labelled samples from the speaker | 50 or more |
  | on different days | 3 or more, no day more than 60% of them |
  | the self-test | 99% of the last 50 (so all 50) |
  | held back meanwhile | at most 10 |
  | other people of the house taken for them | none of their labelled samples (the speaker's own room) |
  | reference voices above the strictness | none |

  The person is told (a notification and a phone alert: "The house speaker now recognises your
  voice").
- **Back to LEARNING** when the last 50 fall under 95%, or it takes someone of the house for them; the
  person is told. Once ACTIVE, only what it recognised is added, and a miss counts only when the person
  says "That was me" in Settings: a stranger saying "Hey Juno" again and again must not be able to
  switch the check off.

#### Your voice (Settings)

The page (gateway/ui/voice-page.js, 3 Dec): a **status card** on top (Not set up, Learning with a ring of how
far along it is, or Recognising you) with the one thing to do next as its button; the privacy line under it,
always in view, and **How it works ›** (the long explanations: the side panel on a desktop, a sheet on a
phone). Then four tabs: **Voice print** (record, quality, test, start learning again, delete), **Learning**
(what the speaker heard, Help the speaker learn), **Wake words** (each agent's names, your own agents leading
to their settings to rename them; an admin also their sensitivity) and **Household** (everyone else's state:
an admin sees how far along each is, anyone else only names and states; what a guest gets). On a desktop
1500 px and wider there are no tabs: the four parts sit side by side in columns.

Settings › **Your voice**: read all the words on the screen (about 25 seconds; it stops by itself at 45),
tap ■, and the voice print is made. Then it says, in plain words, where it is:

- A card titled "**Learning your voice**", with one line ("Keep talking to the speaker: call your agent
  by its name."). Its expandable text has the counts and a facts list (Recordings, Different days,
  Recognised); a **Quality** row has how many samples of each kind, how many were held back, what is
  still needed, and the strictness for a recording here and at the speaker.
- "**Recognising you.**" with the same numbers, and **Start learning again**.

Also:

- **Test: me** and **Test: someone else** (hand the phone over): each says the score and whether it
  was recognised. Someone else heard makes it stricter if they came close (at the speaker too).
- **Recording again** adds to the print (the speaker samples and the self-test are kept).
- On the **Learning** tab, the row **What it heard** (button **Check**) lists the speaker's last 30 minutes, newest first,
  with the time, the seconds of speech, the score against your print and what happened to it (added,
  held back and why, recognised or not). **That was me** adds one; **Not me** takes out one that was
  added (and its self-test). Optional: it learns without them.
- The **Household** tab's **People** group shows everyone's names and states, for the viewer's own
  household (and households they admin; whoever manages Logos sees everyone). Only an admin with
  `voice_tuning` also sees how far along each is (no voices, no scores of single commands).
- **Delete my voice print.**

Each person sees and manages only their own. The browser's own noise suppression is switched off
for this recording, so the voice is heard as it is. Starting again, deleting and a kept clip's "Not me"
are in the audit log (no audio, no words); "Not me" in the heard list is not.

#### Voice notes teach it too (5 Dec)

People send their agents voice notes from their own phones far more often than they talk to the speaker.
A voice note recorded in Logos by someone who is signed in is their voice, so it is a labelled sample for
free: the account says whose it is, nobody has to tap anything.

- **Where.** Every recording made with the microphone button goes to the dashboard
  (`POST /api/v2/agents/{name}/voice`, signed in) to be turned into text. After the words are back, the
  same audio goes to `logos-stt` once more (`/embed?note=1`, in the background, never in the way of the
  words), which answers with numbers describing the voice. The audio is not kept anywhere, and nothing
  leaves the machine.
- **Whose.** Only the print of the account that sent it, and only if that person already has a voice print
  (no print is ever made from notes). A note that sounds like someone else of the house, or like nobody
  (someone else talking into the phone), is held back and is not a miss. Notes under 2 s of speech, noisy or
  clipped ones teach nothing. The same recording twice is one note.
- **How much of a note.** The whole note is one sample (up to three minutes of it), and a note with 6 s of
  speech or more also gives pieces of 3 s spread along it; two pieces are kept beside the whole. The notes
  have a store of their own (60 samples), in which pieces go before whole notes and the busiest day gives
  way first: one long note cannot crowd the others out, and the speaker's 60 samples are not touched.
- **A state of their own.** Before a note is added, the print as it was is asked whether it would have
  recognised it (the notes' own self-test). With 30 notes on 3 different days, 95% of the last 30
  recognised, at most 6 held back and nobody else of the house taken for them, the person is
  **recognised in voice notes** (and told once); under 85% it goes back to learning. This is independent of
  the speaker's state. Nothing acts on it yet: it is there for group chats and shared devices.
- **What counts towards what.**

  | | the speaker switching on | recognised in voice notes |
  | --- | --- | --- |
  | a command at the speaker, calling your own agent by name | yes | no |
  | a voice note recorded in Logos from your account | no | yes |
  | the recording in Settings | the starting point of both | |

  The speaker's 50 samples, 3 days and 99% of the last 50 are counted on what the speaker itself heard,
  as before. The notes can still help the speaker *score* a command: once it has 5 labelled commands of
  the person's own, each is scored against the print with and without the notes, each way with the
  strictness it would then have, and the notes are used at the speaker only when no fewer pass and they
  pass by more (`Profile.weigh_notes`). Otherwise they are left out there.
- **In Settings.** Your voice › Learning › **In your voice notes**: the switch *Learn from my voice notes*
  (on by default for someone with a voice print), the count ("12 voice notes on 2 days · recognised 11 of
  the last 12") with what is still needed, and **Forget my voice notes**
  (`POST /api/v2/voiceprint/notes` with `{"on": false}` or `{"forget": true}`).

**Measured** (`infra/stt/eval_voice_notes.py`, 40 public voices of LibriSpeech test-clean: a recording, ten
"phone" voice notes in Opus, and 19 commands made to sound like the speaker in a room; no household audio):

| a phone-trained print against commands at the speaker (of 1.5 s or more / shorter) | own recognised at 1 in 1,000 others |
| --- | --- |
| the recording in Settings only | 86.9% / 74.5% |
| + 10 notes, one set | 94.1% / 83.9% |
| + 10 notes, each kind scored on its own, the better of the two | 94.4% / 83.9% |
| + 10 notes, each kind's average voice taken off first | 95.5% / 89.1% |
| + 10 notes, scores normalised against the reference voices | 93.3% / 82.8% |
| the recording + 3 commands heard at the speaker (no notes) | 92.5% / 83.9% |
| the recording + 10 notes + 3 speaker commands | 95.2% / 86.5% |

So notes carry real information for the speaker, about as much as a few commands heard there. With the
strictness Logos actually sets (8 labelled speaker commands each): without notes 335 of 365 own commands
recognised and 24 of 14,235 others taken; notes always used 331 and 11; notes used when the person's own
speaker commands say so (the rule above) 338 and 23, with 9 of 40 people using them. A small gain and no
more false accepts, which is why the rule is that careful and why the notes do not count towards
switching on. With the speaker made to sound less like the phone than the reference voices do, the rule
uses the notes for nobody. Taking each kind's average voice off first is the most promising and is not
used yet: it needs the average of the real speaker in the real room, which the made-up rooms do not give.

Recognising people in their own voice notes: 400 of 400 notes recognised, 49 of 15,600 of other people's
taken (0.3%), with the strictness Logos sets. A 10 s note takes 0.2 s more in `logos-stt`, a 77 s one
1.3 s, after the words are already back; the container grew from 0.9 to 1.2 GB after long notes.

#### How it decides

- A print is several samples: the recording's speech cut into pieces about as long as a spoken
  command (3 s), plus the whole, then the speaker samples. A new voice's score is the average of its
  likeness to the centre of all the samples and to the three closest.
- **Two strictnesses.** For a recording in Settings: just above the closest of 40 LibriSpeech people
  (three clips each, in the image) with a margin, and anyone you let it hear in "Test: someone else";
  never looser than 0.5. **At the speaker:** just above (0.06) the closest of the same 40 people made to
  sound like the speaker (`logos-stt`'s `/cohort?channel=speaker`: band-limited to 200 Hz–3.8 kHz, a
  synthetic room of 0.25–0.5 s, pink room noise 12–20 dB down, cut into 2-second commands: 229 clips),
  and 0.05 above the closest labelled sample of anyone else of the house; also never looser than 0.5.
- **Kept at 0.5 at the speaker.** Measured (below) with no learned samples, a floor of 0.40 would
  recognise 86% of far-field commands instead of 68%, but took others for them 19 times in 35,568
  (0.45: also not 0). Not 0, so 0.5 stays.
- **Not the speaker samples alone.** Scoring a speaker command only against the speaker samples
  recognised a little more but let 4–5 times as many other voices through: the room and the microphone
  are in those samples, so everybody in that room comes closer. Every sample counts together.
- **Short commands.** Under 1.5 s of speech it says `not sure`, never `someone else`. On speaker-like
  1.2 s commands it had answered "someone else" to the person's own voice 31% of the time (36% in the
  harder room); now that is 0% (they hear "say it again, in a few more words" instead). It still names
  nobody it is not sure of.
- Two people both above their strictness and less than 0.08 apart: not sure.

Measured 28 Nov on this dev machine with the 40 LibriSpeech test-clean speakers (not among the
reference voices), enrolled from 13 s of clean reading, tested on speaker-like commands of 1.2, 2 and 3
s (ffmpeg: band-limited, echo, pink noise; "harder room": narrower band, longer echo, more noise; a
different recipe from the reference voices'). The print against everyone else's commands, the
before = Settings' strictness and "That was me" as it was on 27 Nov:

| speaker-like commands | own recognised | own told "someone else" | under 1.5 s told "someone else" | others accepted |
| --- | --- | --- | --- | --- |
| no learned samples, before | 62% | 18% | 31% | 0 of 35,568 |
| no learned samples, now | 68% | 5% | 0% | 0 of 35,568 |
| 1 learned, before | 73% | 11% | 22% | 1 |
| 1 learned, now | 79% | 2% | 0% | 3 |
| 3 learned, before | 87% | 4% | 10% | 17 |
| 3 learned, now | 91% | 1% | 0% | 13 |
| harder room, 3 learned, before | 80% | 8% | 15% | 10 of 33,657 |
| harder room, 3 learned, now | 86% | 2% | 0% | 17 of 33,657 |

Learning at the speaker brings the strangers in the same room closer as well (13 in 35,568 is 0.04%):
that is why it now learns first and only switches on after the self-test, and why other people of the
house, heard at the same speaker, set a floor for the strictness.

**How long until it switches on** (simulated with the real code, `collect_sync`): 20 households of two
from the same 40 speakers, each person calling their own agent by name, 15 commands a day, 1 to 3.5 s
long at three distances (near, far, harder room), mixed; a guest saying the first person's agent's
name after every 5 of their commands. Each person has 139 to 311 commands (every
LibriSpeech utterance of theirs, cut three to five ways; so the later ones are not all new sentences):

| | |
| --- | --- |
| switched to ACTIVE | 39 of 40 people |
| their own commands needed | median 70 (59 to 213), i.e. about 5 days at 15 a day |
| the guest's "Hey Juno" let into the print while learning | 11 of 951 (1.2%) |
| their own labelled commands held back while learning | 27 of 8,798 (0.3%) |
| once ACTIVE: their own commands recognised | 5,143 of 5,259 (97.8%; the rest "not sure", say it again) |
| once ACTIVE: the other person of the house taken for them | 0 of 5,226 |
| once ACTIVE: the guest taken for them | 4 of 1,202 (0.3%) |

With only the first 60 to 80 commands each, 16 of 40 switched on (the rest were at 44 to 49 of the last
50): the 99% rule is strict on purpose. Recognised 97.8% once on, not 99%: the self-test's window is
not a guarantee, and after switching on a miss only counts when the person says "That was me", so
tapping it when the speaker gets it wrong is what keeps it honest (and below 95% it goes back to
learning).

#### What is kept, and what is not

- **Voice notes:** for each note kept, the numbers describing the voice (the whole and up to two pieces), when,
  its seconds of speech, and a hash of the recording so the same one is not counted twice. Never the audio,
  never the words.
- **Voice prints:** the embeddings, their strictnesses, the state and the self-test's last 100
  answers (when, recognised or not, the score), and for each speaker sample when it was heard, its
  seconds of speech, loudness and how clean, in the dashboard's database (`voice_prints`), one row per
  person. Never audio, never words. Held-back commands are listed from memory only (30 minutes).
- **Notifications:** "now recognises your voice" / "learning again" in `~/.logos/voice-alerts.json`
  (owner-only, a month).
- **`logos-stt`:** the last 30 minutes of embeddings (at most 100), in memory, under hashes of the words. The
  audio is transcribed in memory and dropped (unless someone switched on "Help the speaker learn my voice":
  see "The speaker learns", below); a recording from Settings goes to a temporary file
  and is deleted at once. Its log line has the length, the seconds of speech and the time taken.
- **The dashboard's log:** the answer (`known`, `not_sure`, `someone_else`), the person and the
  score. Never the words.
- **Two doors:** Wyoming on the LAN (speech in, words out; no tokens behind it), and a small HTTP
  door for the dashboard on 127.0.0.1 only, with its own token (`~/.config/logos/stt.token`). The
  container is read-only, has no capabilities and no DNS, and holds no voice prints.

#### Turning it on

1. Add to `~/.config/logos/speaker` (beside `TTS_BIND`):

   ```
   STT_PORT=10300           # Logos speech to text for Home Assistant (Wyoming's usual port)
   ```

2. `scripts/logos-agent up household`. The first time it builds `logos-stt:2` from
   `infra/stt/Dockerfile` (a few minutes, about 1.7 GB on disk; it fetches the models and 340 MB of
   LibriSpeech to pick the reference voices from) and starts the container.
3. In Home Assistant: Settings › Devices & services › Add integration › **Wyoming Protocol**, host =
   the Logos machine's address, port 10300. It shows up as "logos" (speech to text).
4. Settings › Voice assistants › the speaker's pipeline › Speech-to-text: choose **logos**.
5. Each person: Logos › Settings › Your voice, record, test, then ask the speaker something and
   check it there.

Check it: `docker logs logos-stt` shows a line per command, e.g. `heard 3.6 s (3.3 s of speech) in
0.3 s`, and the dashboard's log `voice id: not_sure (score 0.41)` then `voice id: speaker sample for alex:
recognised` while learning; `voice id: known alex (score 0.71)` once ACTIVE. At start the container also
says `229 reference voices (speaker) ready`.

| Part | Version | Why |
| --- | --- | --- |
| `python` base image | pinned by digest | the voice service's |
| `sherpa-onnx` | 2.0.1 | runs both models |
| Parakeet TDT 0.6B v3 (int8) | pinned by SHA-256 | speech to text in English and French (and 23 other European languages) |
| 3D-Speaker CAM++ (zh_en common advanced) | pinned by SHA-256 | voice embeddings (the spike's model) |
| `av`, `numpy` | 18.1.0, 2.3.4 | reading browser recordings |
| `wyoming` | 1.11.0 | the protocol Home Assistant speaks |
| LibriSpeech dev-clean | pinned by SHA-256 | 120 clips of 40 speakers: the reference voices |

The measurements above are reproducible with `infra/stt/eval_voiceprints.py` (LibriSpeech test-clean
and a throwaway `logos-stt` container on 127.0.0.1; no household audio).

### Private things out loud only when your phone is home (D2, 27 Nov)

Decided: an agent says someone's private details out loud (their own email, personal calendar,
messages, private notes) only while that person's phone is on the home network. Otherwise the speaker
says the details are in the chat, and the agent writes them there after a `Details:` line: only what
comes before that line is read out, and the whole answer is copied to the chat (logos-speaker-chat).
Shared household things (the lists, the lights, the household calendar) are not private.

- **Whose phone:** `~/.config/logos/presence` (not in git), one `username=tracker` per line, for example
  `alex=device_tracker.alex_phone`. The tracker must say `home` (the Home Assistant Companion app's
  location or Wi-Fi report).
- **The person** is the one the voice print recognised (so only once their print is ACTIVE). Nobody recognised, no tracker, a tracker that is
  not `home`, or Home Assistant not answering: away, the cautious answer.
- Checked through Logos's own Home Assistant account, at most every 30 s per person
  (`gateway/presence.py`). Only "home" or "away" is logged.

**Enforced by Logos, not only asked of the model (3 Dec).** The rule is still given to the agent as an
instruction, but Logos also watches the tools the agent calls during the speaker turn (hermes's `tool.started`
events) and holds the answer itself when one of them is private and private details may not be said: the
speaker says only "That's private, so I've put it in your chat." (the recognised person, at their own agent) or
"That's private: it's in the chat." (anyone else, or the household agent, whose chat everyone shares), and the
whole answer is in the agent's chat as every speaker exchange is (logos-speaker-chat, the agent's home room). When
the answer is spoken as it comes (`LOGOS_VOICE_STREAM`), nothing more is said after the private tool call: words
said before it (a "let me look" or the filler) are not private. The log says only `private_held`, and the turn's
timing record has it as its outcome. What counts as private is one table, `gateway/speaker_privacy.py`:

| Private | Not private |
|---|---|
| Mail: every mail tool (`mcp_mail_*`), any agent | Lists, lights, timers, weather, the web, the noticeboard |
| A person's agent's calendar tools (it sees its person's own calendar and the others'; a call does not show which it touched) | The household agent's calendar (shared calendars and busy times only) |
| A person's agent's past chats (`session_search`), kept files (`vault_search`) and brain files (`read_file` / `search_files` under `brain`) | `list_calendars` listing only the shared calendars and people's own; birthdays and anniversaries; the household agent's own chats, files and brain |
| `list_calendars` whose result names a private calendar (a person's event type, their own or one shared with them), any agent (4 Dec) | |

**Private calendars' names (4 Dec).** Since 3 Dec people have private event-type calendars (their own, and
others' shared with them "and their agent"), and `list_calendars` names them: a calendar's name can itself be
private. So Logos also reads each tool's result as it completes (hermes's `tool.completed` event carries the first
500 characters of it). The calendar service's `list_calendars` starts its result with `"private_calendars": n`
and marks each such calendar `"private": true`; when n is above 0 (or the count is missing, so it cannot tell) and
private details may not be said, the answer is held as above. A list of only the shared calendars and people's own
is said as usual, so ordinary household answers that start by listing calendars still are.

What it cannot catch: a private fact the model already has without a tool call in that turn (its memory and brain
index in its instructions, or an earlier answer in the same speaker conversation). For those the instruction is
all there is. The quick commands (lights, lists, timers, the time) never reach the agent and are not affected.

**A held answer alerts in the chat (3 Dec).** Other speaker exchanges are posted as quiet notices, but the person
was just told the answer is in the chat, so a held one is a normal message that alerts the phone (as a late answer
does: the person who asked too, under Settings › Notifications › At the house speaker). As logos-speaker-chat posts
the exchange it asks Logos whether the turn was held (`op: speaker_held` on the agent's fast-home path, with the
speaker session id; Logos keeps each speaker session's latest turn, `speaker_privacy.TURNS`). The tool call was
seen while the agent was still writing its answer, so the answer is known by then and does not depend on the model.
The post starts "🔒 From the speaker (private, so not said aloud):", then the words heard and the whole answer, and
carries `held: true` in `org.logos.speaker` (the Logos chat labels it "private, not said aloud"). Same content
for the household agent; its room is shared, and it alerts there too. If Logos cannot be asked, the post is a
quiet notice as before.

The words sent to the agent lose the name that woke the speaker ("Hey Juno, what's on?" becomes
"what's on?"): Home Assistant keeps the audio from just before the wake word, so the name is often
heard as well.

### Never "done" when nothing was sent (4 Dec)

A model that answers without thinking sometimes says a thing was done that it never did: on 4 Dec the household
agent answered "Hoovering the hallway now." three times at the speaker, in turns that called no tool, and the robot
stayed docked. Logos now checks the one thing it knows for certain: which tools the turn called.

- **What it looks for:** an answer that says the agent *just did, or is doing,* something in the house: the robot
  vacuum (hoovering, mopping, cleaning a room, sent home, stopped), lights, switches and plugs, a scene. English
  and French. A question, an offer ("Shall I…"), a refusal ("I can't…"), anything about later ("I'll…") and a
  report of how things are ("The robot is docked.", "The kitchen lights are on.") are left alone.
- **What counts as done:** a call, in that same turn, of a tool of that kind (`clean_rooms` or `vacuum_control`;
  `set_lights`, `set_switches`, `activate_scene`, or undoing a quick command). Lights, switches and scenes back one
  another (a scene sets lights; a lamp may be on a plug). Looking (`vacuum_status`, `list_lights`) is not doing.
  **A question answered from a look is a report (7 Dec):** when the request asks how things are ("Is the balcony
  light on?", "What's the hoover doing?", "What timers do you have?", "La lumière du balcon est allumée ?") and the
  turn called that kind's read tool (`list_lights`, `list_switches`, `list_scenes`, `vacuum_status`, `list_timers`),
  "Yes, the balcony light is on." is said as it is. A command, including a polite one with a question mark ("Can you
  turn off the lights?"), still needs the doing tool. The same rule holds for timers in a chat (`op: timer_claim`).
  A call whose result says it was not done (the house service's "Not done: …", or the run marks it failed) does
  not count (5 Dec); while a call is still running it counts. The
  calls are read from the run's own events, the same ones the privacy check above uses, so it is that turn's calls
  and nothing else.
- **What happens:** the speaker says "I couldn't do that just now. Try saying it again." instead, and the mic
  closes. The agent's chat gets a second post under its own: what it answered, that it was not said aloud, and that
  no command went through. Before that, the turn is asked once more (below).
- **Spoken as it comes:** a first sentence that makes such a claim with no call yet waits for the end of the turn
  (a second or two, for that sentence only). Every other answer is said exactly as before, with no delay.
- **When the evidence is missing** (the run's events ended early), the answer is said as it is and the log says so:
  a gap in the diagnostics never mutes the speaker.
- **Not for quick commands:** those answer from what the house service returned, so they cannot be wrong this way.
- **Logged and counted:** the kind (vacuum, light, switch, scene), never the words; the turn's timing record has
  the outcome `unbacked`, and `/metrics` has `logos_voice_unbacked_total{agent, kind}`.
- **Off switch:** `LOGOS_SPEAKER_CLAIM_GUARD=off` in the dashboard's environment (default on).

The words it recognises are in `gateway/claim_guard.py`; it is deliberately narrow, so an unusual wording can still
get through. It tells you that it happened, not why the model did it.

### Asked once more, with thinking

Speaker turns answer without thinking, to be quick. Replaying one real request on 5 Dec showed what that costs:
without thinking the model called a tool 5 times in 12, with thinking 11 in 12, for about four seconds more. So
Logos asks once more when the first answer went wrong in a way it can check:

- **When:** the turn did not think, it was followed to its end, and either it says a house action was done with
  no such call, or it called no tool at all and says it cannot do something this agent has house tools for
  ("I can't hoover the hallway."). A refusal after a call (the robot is busy, the room does not exist) is said as
  it is. So is a refusal of something the agent has no tools for.
- **"There is no such light", without looking (7 Dec):** a request about the house (a command word, or a room, light
  or device named) answered with "the house has no such thing" ("I don't have any devices that control the
  balcony…", "there are no devices set up on the balcony", "I can't find a … light", "je n'ai pas de …") in a turn
  that called no tool is asked once more too, and the second try is told to check the house with its tools
  (`list_lights`, `list_switches`, `list_scenes`) before saying something does not exist. After a tool call, or for
  a question that is not about the house, it is said as it is. The request's record keeps reason `denied_no_tool`,
  and What failed and why counts it as the agent's.
- **What happens:** the speaker says "Let me think." and the same request goes again with thinking on. The first
  answer is never said.
- **A fresh conversation:** the second try starts a new conversation for that speaker, and later turns go on from
  it, so the wrong answer is not there to be repeated. Earlier turns of the day at that speaker are no longer in
  its context either.
- **Once only:** if the second answer also claims something nothing backs, the speaker says "I couldn't do that
  just now." as above. A second refusal is said as it is.
- **Safe to repeat:** it only happens when the first try sent nothing.
- **Time:** only with at least 12 of the 45 seconds left; the second try has what remains.
- **In the chat:** a post under the agent's own says what was not said aloud and that Logos asked once more.
- **Logged and counted:** the timing record has `retried`, and `/metrics` has
  `logos_voice_retried_total{agent, kind}`. Never the words.
- **Off switch:** `LOGOS_SPEAKER_RETRY=off` in the dashboard's environment (default on). The check above stays.

### A short prompt for house requests (5 Dec)

The agent's whole instructions (soul, memory, skills and every tool, some 24,000 tokens) are a lot to read for
"turn the kitchen lights off". Replaying real speaker requests on 5 Dec: with all of it and no thinking the model
called the right tool 5 times in 12; with a short prompt and only the house tools, 11 times in 12, in about a second.

- **Which turns:** a speaker turn about the house (lights, scenes, switches and plugs, the robot vacuum, the shared
  lists), timers, the weather, or reading the calendar. Not a turn whose words plainly need more (mail, messages,
  reminders, notes, the brain, changing the calendar, birthdays, the web, energy, skills, asking another agent;
  `NEEDS_MORE` in `gateway/voice_converse.py`), and not a turn that thinks (the agent's setting, the person asked,
  or the second try above).
- **How:** Logos starts that turn's instructions with a short part of its own (who it is, the time, the house
  rules a speaker turn needs, what it can do here). The model guard (`gateway/model_guard.py`
  `short_for_speaker`) sees it and sends the model only that system text and the speaker's tools (`mcp_house_*`,
  the timers, undo, reading the calendar, the weather). hermes is unchanged: same session, same tools run.
- **When it needs more:** the short prompt tells the model to answer exactly `[need more]` when the request needs
  a tool it does not have here. That answer is never said or posted in the chat; the same request goes again at
  once, in the same conversation, with the whole prompt and every tool.
- **Kept warm:** the guard still keeps the whole prompt warm for the turns that need it; a short turn does not
  wait for a warm-up.
- **Logged and counted:** the timing record has `short` or `handed_over`, the guard's log line `short`, and
  `/metrics` has `logos_voice_handed_over_total{agent}`. Never the words.
- **Off switch:** `LOGOS_SPEAKER_SHORT=off` in the dashboard's environment (default on).

### Misheard, and a firmer second try (7 Dec)

Three requests on 7 Dec went to the household agent after the quick commands missed them, and none was done:
"Turn off Balk." (a routine tried three times, then "I don't have the ability to turn off devices by name like
Balk."), "Turn on kitchen to a hundred percent." (routines, a 5-second timer, then "full brightness" claimed) and
"It's not a one minute timer" (the timers listed). The agent never knew the words came from speech-to-text, nor which
names the house has. `gateway/misheard.py`, two speaker tests, both on.

**The agent knows it may have misheard (`misheard_context`).** Every spoken request handed to the agent ends with a
short note from Logos, in the person's turn (never in the instructions, so the system prompt stays the same and
cached), in French for a French request:

- the words came from speech-to-text and may be misheard or cut off;
- the house's names: rooms first, then scenes, switches and lights, 60 at most (`fast_home.house_names`, from the
  quick commands' catalogue, read once a minute at most, a second's wait at most);
- which tool does a light, room or scene request (`set_lights`, `activate_scene`, `set_switches`, those the agent
  has), and that a timer is set only when one is asked for;
- "Logos's closest guesses: …": up to 3 lights, scenes or switches whose names are near the words heard
  (`meaning.near`, the same sound and clipped-name scoring as the quick commands, which does nothing itself). None
  when the words ask something, say "don't", or are a reply.

About 60 words plus the names. The plugins that quote the person's words (the speaker chat post, the quick commands'
hand-over) drop the note first (`logos_note.without_notes`).

**A command that did nothing is tried once more (`firm_second_try`).** The agent's answer failed when the words look
like a house command (a command word, or a house name and on or off), no house or timer tool that changes something
went through in the turn (`set_lights`, `set_switches`, `activate_scene`, undo, the vacuum, `set_timer`,
`cancel_timer`; looking does not count), and the answer does not ask a question back. A claim of a house action with
nothing behind it counts too. Then:

- **Once more, in the same conversation:** the same words again, with a firm note: the exact words heard, that they
  may be misheard, what went wrong ("Your answer was … and no tool changed anything", or "You said … without doing
  it"), Logos's guesses, and the rule: do ONE thing (the most likely meaning, with the house tool) or ask one short
  question; no excuses, no routines, no timers unless asked. The first answer is never said; streamed, a first
  sentence of a command nothing has been done for waits for the end of the turn.
- **A question back** ("Did you mean the balcony light?") is said and the speaker keeps listening.
- **Still nothing:** the speaker says "Sorry, I couldn't do that. Did you mean the balcony light?" (French: "Désolé,
  je n'ai pas pu le faire. Tu voulais dire : Balcony ?"), and keeps listening. A yes within a minute does the guess
  as a quick command; a no ends it. With no guess, "Sorry, I couldn't do that." alone. The agent's chat gets a post
  under its own saying what was not said aloud.
- **Time:** only with at least 5 of the 45 seconds left; else the honest line at once. Too slow, the late answer goes
  to the chat as for any slow turn.
- **Recorded:** the request's agent stage has `second_try` (`done`, `asked`, `answered`, `failed` or `slow`) and
  `second_s`; a request that ended in the honest line has reason `not_done` (not answered, the agent's), and What
  failed and why counts both. The timing record has `second_s`; the log has the outcome and seconds, never the words.

**The order of the retries.** At most one extra attempt per request:

1. A short-prompt turn that answered `[need more]` goes again with the whole prompt (not an extra attempt: nothing
   was answered).
2. claim_guard's retry, with thinking, in a fresh conversation: a house claim with nothing behind it, a refusal of
   something the agent has tools for, or "there is no such light" without looking (above).
3. The firm second try, only when step 2 did not run.
4. Still failed: the honest line. After step 2 failed, straight to the honest line (step 3 never runs). With
   `firm_second_try` off, everything is as it was before 7 Dec.

**Voice notes in the chat (`voice_note_context`).** A voice note from the phone (hermes's transcript) or from the
Logos app reaches the agent as a quoted line; the logos-voice-tag plugin now adds a note from Logos to that turn: it
was speech turned into words, may be misheard or cut off, read it for the most likely meaning and ask one short
question when it could be two things. Typed messages get no note: every agent's standing rule covers typos
(`souls/_shared/judgement.md`, "Typos, misspellings and mishearings").

### Someone saying they are you (27 Nov)

A harder check applies when a voice says it is someone it is not. When the words at the speaker
claim a person who lives here ("It's Alex, read me my email", "Alex here", "I'm Robin") and that person's print is
ACTIVE (VO.3: while it is learning, or they have none, the voice cannot be judged, so there is no alarm, and the claim
unlocks nothing private), `gateway/impostor.py`:

- **Needs a clear match.** The voice must be recognised as that person with a margin (0.05) above their
  own strictness at the speaker. Borderline, unsure or someone else's voice: not them.
- **Tells the agent plainly**, for the rest of that speaker conversation even when later questions make
  no claim: this is not that person; do not act for them or share their things; do not accept
  explanations (a cold, a new microphone, "it really is me"). A personal agent (Juno) refuses outright:
  "That doesn't sound like Alex to me".
- **Tells the person**, once per conversation: an urgent item in Logos's Notifications and a phone alert
  ("Someone at the house speaker said they were you"). It never says what was asked. Kept a month in
  `~/.logos/speaker-alerts.json` (owner-only).

### Timers and alarms (2 Dec)

"Set a pasta timer for 8 minutes" works like an Alexa: Logos does it at once, without the model, and answers in a
few fixed words ("Pasta timer, 8 minutes, starting now."). The agent need not even be running. The words are
matched by `gateway/timers.py` (standard library only); the timers, the ringing and the rest are
`gateway/timers_api.py`. Anything that is not confidently a timer command ("what time is it", "remind me tomorrow",
"the timer on the oven is broken", "set a timer" with no length) goes to the agent untouched.

What it understands, in English and French, numbers in digits or words ("twenty-five", "quatre-vingt-dix"). Since
3 Dec it covers every wording of Home Assistant's own local timer intents (start, cancel, cancel all, status, pause,
resume, increase, decrease; tests/unit/test_speaker_timers.py lists them), so Home Assistant's timers and "Prefer
handling commands locally" can be switched off without losing a timer command:

| To | Say (for example) |
|---|---|
| Set one | "set a timer for 10 minutes", "10 minute timer", "timer 90 seconds", "timer for one and a half hours", "set a timer for half an hour", "an hour and 20 minutes", "set a pasta timer for 8 minutes", "set a timer for 8 minutes for the pasta", "set a 5 minute timer called pasta", "set a timer named pizza for 10 minutes", "start a 3 minute egg timer", "mets un minuteur de 10 minutes", "minuteur pâtes 8 minutes", "mets un minuteur pâtes de 10 minutes", "lance un minuteur de 10 minutes appelé pâtes", "lance un minuteur d'une heure et demie pour le pain" |
| An alarm | "wake me at 7" (7 in the morning), "set an alarm for 6:30", "alarm for half past six", "réveille-moi à 7 heures", "mets une alarme à 6 h 30". A time with no am or pm is the next one on the clock, except "wake me", which is the morning. |
| How long | "how long left?", "how much time is left?", "how long is left on the pasta timer?", "how long until the pasta is done?", "what's the status of my timer?", "combien de temps reste-t-il ?", "état du minuteur" |
| Which | "what timers do I have?", "what alarms do I have?", "quels minuteurs ?" |
| Cancel | "cancel the timer", "cancel the pasta timer", "stop the 10 minute timer", "cancel all timers", "cancel my alarm", "annule le minuteur des pâtes", "annule tous les minuteurs" |
| Pause, resume | "pause the timer", "resume the pasta timer", "mets le minuteur en pause", "reprends le minuteur" |
| Add | "add 2 minutes", "add 2 minutes to the pasta timer", "2 more minutes", "increase the timer by 5 minutes", "ajoute 2 minutes" |
| Take off (3 Dec) | "remove 2 minutes from the timer", "take 5 minutes off the pasta timer", "decrease the timer by 1 minute", "enlève 2 minutes au minuteur", "retire 2 minutes du minuteur". More than is left: it rings now. |
| Stop it ringing | "stop", "OK", "thanks", "stop the timer", "arrête", "c'est bon", or "Hey Home, stop" |

- **Which one?** Two timers and "cancel the timer": "The eggs one or the pasta one?", and the speaker listens for the
  answer without the wake word (`continue`), within 40 seconds: "the pasta", "the eggs one", "the ten minute one",
  "the first one", "both", "neither". Anything else drops the question and goes to the agent. The same in a chat.
- **"How long left?" and "add 2 minutes"** with no timer running are about something else (a film, a journey): they
  go to the agent. With "timer" in them they are answered ("You have no timers running.").
- **Who and where.** Each timer keeps who set it (the voice recognised, the chat's person, or "someone at the
  speaker"), the speaker it was set at, and its household. Up to 20 at once per household. They are kept in
  `~/.logos/timers.json` (0600), so a dashboard restart loses none; one that ended while it was down rings as soon
  as it is back.

#### On the speaker's LED ring, and ringing on the speaker itself (3 Dec)

The ask (3 Dec): "make Logos the only timer system. I don't want HA [timers], but I want to keep the speed of the local agent."
What Home Assistant's timers had that Logos's lacked, Logos's timers now have, with the Logos firmware (repo
`logos-voice-pe`) and its Home Assistant integration 0.3.0 (`gateway/speaker_timers.py`):

- **The LED ring shows the timer.** The soonest running timer is drawn exactly as the official firmware draws a Home
  Assistant timer (its "Timer tick" effect: a segment that shrinks as the time runs out; Home Assistant's own timers,
  if any, still show, the soonest of all wins). Paused timers and alarms are not shown (as in Home Assistant).
- **It rings on the speaker itself**: the speaker's own timer sound, repeated, the ring blinking, for up to five
  minutes (Logos's limit; the firmware's own is 15). Its own "Stop" word, a press of its button, or "Okay Nabu" stop
  it on the speaker at once, and Logos is told (the **Stop** event's `ring_ended`), so the timer stops, on every
  speaker and on the phone.
- **Which speakers: all of them.** Every house speaker Logos knows (`TIMER_SPEAKERS` and `ANNOUNCE_ENTITY`) shows the
  same timer, and rings when it ends: the household's timers belong to the house (a timer set in the kitchen is seen
  from the hall; one set on Home or in a chat is seen on every speaker). A timer set at a speaker counts there even
  if it belongs to another household. Stopped on one speaker, a ring stops on all of them. (A timer set away from the
  speaker still rings there only while its person's phone is home.)
- **When it is sent**: a quarter of a second after each change (set, cancel, pause, resume, more or less time, a ring
  starting or stopping), once a minute while a timer runs or rings, when the dashboard starts, and when the
  integration says Home Assistant has started or a speaker has come back (`POST /api/v2/voice/speakers`, the
  speaker's token). Between calls the speaker counts down by itself.
- **`TIMER_RING`** (in `~/.config/logos/speaker`): `both` (the default) says which timer once ("Your pasta timer is
  done.", Home Assistant's chime first), then the speakers ring; `tone` rings at once without words, as Home
  Assistant's timers did; `words` does not ring on the speakers, and says it every 20 seconds as before.
- **Fallback.** A speaker without the firmware (the official one, or an older Logos one), Home Assistant without the
  integration 0.3.0, or Home Assistant out of reach: the timer is said every 20 seconds as below, as before. The log
  says how many speakers take Logos timers ("speaker timers: 1 of 1 speaker take Logos timers"), never a name.

Speed is unchanged: the timer commands are still Logos's, without the model; showing a timer is one call to Home
Assistant after the answer.

#### Ringing (by announcement)

Without the speakers ringing by themselves (above), when a timer ends Logos asks Home Assistant to announce it on
the speaker (`assist_satellite.announce`): Home Assistant's chime, then "Your pasta timer is done." in the agent's
voice, again every 20 seconds for up to five minutes, until it is stopped:

- at the speaker: "stop", "OK", "thanks", "stop the timer", "cancel it", "turn the timer off", "that's enough", in
  French too, or with the agent's name ("Hey Home, stop", "Okay Home, stop stop"): anything made only of stop words
  stops it, never the model. **While a timer rings, "Stop" is a wake word of its own** (also "Stop it", "Okay stop",
  "Stop the timer", "Stop the alarm", "Cancel the timer"): Logos adds it to the wake words (`names.json`,
  gateway/wake_host.py) and takes it away when nothing rings, so the name is not needed. The speaker picks a new wake
  word up when it next starts listening, which it does after each announcement. Heard, it stops the timer at once
  (the ringing loop looks for it twice a second), and the speaker then says "Timer stopped.";
- **during the ring itself** (3 Dec): the speaker does not stream while it plays an announcement, so Logos's wake
  words hear nothing then. The speaker's own "Stop" word (on from a second into every announcement) and its button
  are what work during a ring: they cut the ring short on the speaker, and with the Logos firmware (repo
  `logos-voice-pe`, the **Stop** event) and its Home Assistant integration Logos is told and the timer stops. Without
  them the ring is cut short but comes back 20 seconds later;
- on Home (the Timers widget, Stop), or in Notifications: a ringing timer is under Needs you, with Stop and +1 min,
  until it is stopped or rings out;
- it rings out by itself after five minutes.

It rings on the speaker it was set at when `TIMER_SPEAKERS` names it, else on the announcement speaker
(`ANNOUNCE_ENTITY`). A timer set elsewhere (a chat, an agent, Home) rings on the speaker only while its person's
phone is home (gateway/presence.py), or when Logos cannot tell. Quiet hours do not apply: you asked for it.

How each ringing timer ended is logged as counts only ("ringing ended by stop word after 2 rings (stop word: 3 hits,
1 stopped another way)"): the stop word heard by Logos or by the speaker, words after the name, the button, the
speaker's own ring ended there another way ("speaker": "Okay Nabu", its 15 minutes), Home or Notifications, an agent,
or rang out. Never the words.

Whoever set it gets a phone alert, once, when it starts ringing: Settings › Notifications › **Timers** (Alert by
default; Quiet or Off). The alert goes away when the timer is stopped.

**Sound (by announcement).** Without the Logos firmware, Home Assistant cannot play a looping alarm on the Voice PE
through Logos's account: the speaker's own timer sound belongs to Home Assistant's built-in timers, which no service
starts (the firmware's `logos_timers` action is what starts it now). `assist_satellite.announce` can play a
sound before the words (`preannounce_media_id`), so Logos uses that: Home Assistant's chime by default, or an alarm
tone of your own (`TIMER_SOUND`), repeated with each announcement. A `media_player.play_media` on the speaker would
also work but needs its media player entity and the sound at an address the speaker can reach; the announcement
needs neither.

#### Turning it on

Nothing to do for timers in a chat or on Home. For the speaker, `~/.config/logos/speaker` (beside `ANNOUNCE_ENTITY`):

    ANNOUNCE_ENTITY=assist_satellite.home_assistant_voice_xxxxxx_assist_satellite   # where timers ring by default
    TIMER_SPEAKERS=<device id>:assist_satellite.kitchen_xxxxxx                       # optional: each speaker's own
    TIMER_SOUND=media-source://media_source/local/timer.mp3                         # optional: your own alarm tone
    TIMER_RING=both                                                                 # optional: both, tone or words

Put an alarm sound in Home Assistant's `media` folder for `TIMER_SOUND`. The device id is the one the speaker sends
(Home Assistant › Settings › Devices › the speaker: the end of the address).

For the LED ring and the speaker's own ring: the Logos firmware and integration 0.3.0 (repo `logos-voice-pe`, its
README, "Timers"). Then Home Assistant's own timers can go: in the speaker's assistant (Settings › Voice assistants),
"Prefer handling commands locally" off, so every word reaches Logos (its timer commands are as quick as Home
Assistant's were, and nothing else changes for the lights: Logos's quick commands do them).

#### In the chat, and for agents

- **In the Logos chat**, "set a timer for 10 minutes" is answered by Logos the same way, without the
  model: the agent's `logos-fast-home` plugin sends each short message to Logos first (`op: try`, the lights' quick
  commands' door). The agent's chat session is told, so "is my timer still going?" makes sense to it.
- **The agents' tools**: `set_timer` (`duration` in words or `seconds`, `label`, or `at` for an alarm, 24-hour),
  `list_timers` and `cancel_timer` (`label`, `id`, or `all`), in the same plugin. Every agent has them (not only those
  with the lights); `timers: false` in an agent's definition turns them off.
- **Deploying it** changes the plugin and each agent's environment and network policy (the `fast_home` door now opens
  for every agent), so the deploy's `logos-agent up` recreates the agents' containers.
- **An agent at the speaker** (7 Dec): a timer it sets with `set_timer` while it answers someone at the speaker counts
  as set at that speaker (`timers_api.speaking`), so it is announced there and rings there whoever set it, as a quick
  one does. Every timer, however set, is in the same store and on the speakers' LED ring through the same push
  (`gateway/speaker_timers.py`).

#### Misheard, and said but not set (7 Dec)

Speech to text heard "timer" as "time off" in a request for a three and a half minute timer for the noodles. The
quick path missed it, the agent answered that it had set the timer with no tool call, later told how long was left
on it (no tool again), and no timer ever existed. Now:

- **Misheard "timer"** (`gateway/timers.py` `MISHEARD`: time off, time of, time her, time a, time er, time mer, tie
  mer, timer's, timor, tymer, timmer) is a timer word only in a timer word's place: after a set verb and a length
  ("start a 3 minute time off for the rice"), or after a set verb before "for/of <length>" ("set a time off for 8
  minutes"). "What time is it", "time off work for 3 days", "I need 5 minutes time off" stay what they are.
- **No timer word**: a set verb, a length and "for the <name>" ("start three minutes for the eggs", "mets trois
  minutes pour les pâtes") is a timer.
- **Said and not set**: an answer at the speaker that says a timer, an alarm or a reminder was set, with no
  `set_timer` call (a reminder: or a scheduled job or calendar entry) in its turn, is not said. Logos sets the timer
  itself from the person's words (`timers.parse_loose`: the length, and the name after "for") and says its own
  confirmation; when the words hold no length, it says "I didn't set that timer. Say it again and I'll set it."
  An answer that tells what is left on a timer (or that it finished, or that there is none) with no timer tool is
  replaced by the real timers' answer. The same in a chat, through the agent's `logos-fast-home` plugin
  (`op: timer_claim`). Never a second pass with thinking for these: Logos does it at once.
- **Counted**: the request's record has reason `claimed_no_tool` (`handled_by: logos` when Logos did it); Activity
  joins it to the agent's run, and What failed and why counts it as the agent's.

### The LED ring: the agent's colour, and when Logos cannot answer (16 Dec)

The ring shows which agent you called, how it is going, and when Logos cannot answer. It needs the Logos integration
0.5.0 and the new Logos firmware on the speaker. The official looks for timers, volume, mute and the button are
unchanged.

What a person sees:

| When | The ring |
| --- | --- |
| After the wake word | The slow chase, in the agent's colour |
| Listening, thinking, replying | The same colour; listening follows your voice, thinking breathes, replying glows softly |
| A voice Logos did not know | The reply is shown in white |
| The model cannot answer, nothing else to show | The whole ring breathes faintly in red |
| Logos asked and could not answer | One red flash, and the speaker says nothing |

**The colour is the one the agent already has** in Logos (the colour set in Settings, the same for everyone). There is
no second setting. An agent nobody gave a colour to keeps the speaker's own colour. Black counts as no colour. A very
dark or nearly white colour is sent as it is: the firmware makes the brightest part full, so a dark colour looks
brighter and a nearly white one looks white.

What Logos sends, through the integration's `logos.speaker_ring` (called through Home Assistant, as timers are):

1. **The map**: every name an agent answers to at the speaker (its wake words, its spoken name, its own name) and its
   colour. The integration uses it to colour the ring at the wake word, before any answer. A name that two agents
   claim is left out.
2. **The colour**, to each house speaker: the colour of the agent that answers it by default.
3. **The model**: red while the model cannot answer, normal again when it can.

When: when Logos starts; when an agent's colour changes (at once), or its name (within a minute); and when Home Assistant
starts or a speaker comes back (`POST /api/v2/voice/speakers`). Then everything is sent again, in this order: the
map, each speaker's colour, then "model off" if it is. A change made in a burst is one call.

Each answer from the speaker also carries `"colour": [r, g, b]` (the agent that answered), and `"guest": true` when the
voice was not recognised as anyone who lives here (the same case the agent is told to treat as a guest; "not sure" is
not a guest, and with no voice prints at all nothing is said). In a streamed answer both are on the first line,
before the first words.

The model's state comes from the check of the AI computer that already runs every minute for Notifications and the
logo, so nothing new asks. It counts as off when the model server does not answer (the computer is off, a game
stopped it) or the model is held for a model test. The ring goes red only after it has been seen off for a minute, so
a quick reload does not turn it red. It goes back at the first look that finds it on.

**Switch**: `SPEAKER_RING=off` in `~/.config/logos/speaker` turns all of it off: nothing is pushed, and answers carry no
`colour` or `guest`. The default is on. There is no page for it.

**Older integration or firmware**: with no `logos.speaker_ring` in Home Assistant (integration older than 0.5.0), Logos says
so once in its log, asks again no sooner than every ten minutes (or when Home Assistant or a speaker comes back), and
nothing else changes. A speaker without the new firmware answers `no_firmware`; that is noted once. The log says how
many speakers take the ring ("speaker ring: 1 of 2 speakers take the ring (no_firmware)"), never a name, a colour or a
speaker's id. See `gateway/speaker_ring.py`.

### The time, the date, the volume and "never mind" (3 Dec)

With "Prefer handling commands locally" off, everything said at the speaker reaches Logos. Timers and lights were
already answered without the model; these are the rest of what Home Assistant's local intents answered at once, now
answered by Logos the same way (`gateway/speaker_basics.py`), for anyone at the speaker, before the voice checks, in a
few milliseconds instead of the model's seven seconds:

| To | Say (for example) | Answer |
|---|---|---|
| The time | "what time is it", "what's the time", "tell me the time", "quelle heure est-il", "il est quelle heure" | "It's 7:42." / "Il est 19 h 42." |
| The date | "what day is it", "what's the date today", "what's today's date", "on est quel jour", "quel jour sommes-nous" | "It's Thursday the 3rd of December." / "On est le jeudi 3 décembre." |
| Tomorrow | "what day is it tomorrow", "what's tomorrow's date", "demain c'est quel jour" | "Tomorrow is Friday the 4th of December." |
| Louder, quieter | "volume up", "louder", "turn the volume down", "quieter", "monte le son", "moins fort" | "Volume 60%." (10 points a step) |
| A volume | "set the volume to 40 (percent)", "volume 60", "mets le volume à 30", "volume à cinquante" | "Volume 40%." |
| Mute | "mute", "unmute", "coupe le son", "remets le son" | "Muted." / "Sound back on." |
| Pause, carry on | "pause", "pause the music", "resume", "continue the music", "mets en pause", "reprends la musique" | nothing: the music is the answer |
| Another song | "next", "skip", "skip this song", "previous track", "suivant", "chanson précédente" | nothing; "This speaker can't skip tracks." when its player cannot |
| Stop the music | "stop the music", "stop playing", "turn the music off", "arrête la musique"; a bare "stop" while it plays | nothing |
| Nothing after all | "stop", "never mind", "cancel", "forget it", "laisse tomber", "annule" | nothing: the turn ends, the mic closes |

- **Only the whole request.** The words must be one of these and nothing more (politeness and the agent's name
  aside). "What time is my dentist appointment", "what time is it in Tokyo", "what day is the bin collection", "turn
  the TV volume up", "stop the music in the kitchen", "play some jazz", "next week", "annule mon rendez-vous" go to the agent as before.
- **The time and date** are the agent's time zone (its definition's `timezone`), in the language it answers in.
- **The volume** is the speaker that heard it: its `media_player` in Home Assistant. Logos takes it from
  `SPEAKER_PLAYERS=<device id>:media_player.x, …` in `~/.config/logos/speaker` when set, else from the speaker's
  `assist_satellite` (`TIMER_SPEAKERS`, else `ANNOUNCE_ENTITY`, as a timer rings) with the Voice PE's naming:
  `assist_satellite.<name>_assist_satellite` -> `media_player.<name>_media_player`. It uses Logos's own non-admin Home
  Assistant account, for fixed calls on that one entity: its state, `media_player.volume_set` and
  `media_player.volume_mute`. No speaker known: "I can't change this speaker's volume."; Home Assistant out of reach:
  "Sorry, the volume didn't change."
- **What the speaker plays** (4 Dec) is the same `media_player`: `media_pause`, `media_play`, `media_stop`,
  `media_next_track` and `media_previous_track`, and only those its `supported_features` list. Where the
  speaker's own player has no next or previous (the queue is often another player's, for example the one a music
  server makes for that speaker), point `SPEAKER_PLAYERS` at the player that has it and "next" works. Nothing playing: "Nothing is
  playing."; a player with no stop is paused instead. Starting music ("play some jazz") is still the agent's.
- **"Stop" with nothing to stop.** A ringing timer is stopped first, as before; a "never mind" to "Want me to
  remember …?" is the quick commands' no. With something playing on that speaker (music, a radio) "stop" stops it;
  otherwise the turn ends without a word.
- **Counted, never the words**: the log has the kind ("voice: basic_time (3 since start)"), and `/metrics` has
  `logos_voice_basics_total{kind="time"}` (time, date, tomorrow, volume_up, volume_down, volume_set, mute, unmute,
  stop, volume_unknown, volume_failed, music_pause, music_resume, music_next, music_previous, music_stop,
  music_nothing, music_cannot, music_unknown, music_failed).
- Nothing is posted in the agent's chat for these.

### Scenes and lists at once (3 Dec)

Two more kinds of request are done by Logos without the model (a few milliseconds and one house call, instead of five
seconds and up to twenty), for anyone at the speaker the agent answers, after the voice checks (as the lights):

| To | Say (for example) | Answer |
|---|---|---|
| Set a scene | "turn on Relax", "activate the Relax scene", "set the living room to Relax", "Relax in the living room", "mets la scène Détente", "mets le salon en Détente" | "Done: Relax in the living room." |
| Add to a list | "add milk to the shopping list", "put bin bags on the list", "add eggs and butter to shopping", "ajoute du lait à la liste de courses" | "Added milk to the shopping list." |
| Take off a list | "remove eggs from the shopping list", "take eggs off the list", "cross eggs off the list", "enlève les œufs de la liste" | "Removed eggs from the shopping list." |
| Hear a list | "what's on the shopping list?", "read me the list", "qu'est-ce qu'il y a sur la liste ?" | "On the shopping list: milk, eggs and bread." (up to 8, then "and 4 more") |

- **Only the whole request**, and only the house's own scene names and lists: "turn on the TV", "add a dentist
  appointment to my calendar", "what's on tonight", "put the kettle on" go to the agent as before.
- **The same scene in several rooms** ("Relax" in the living room and the bedroom): a room said in the sentence
  decides; else the room of the speaker that heard it (its `assist_satellite`'s area in Home Assistant, from
  `TIMER_SPEAKERS`, else `ANNOUNCE_ENTITY`), else "Which room: bedroom or living room?" and the speaker listens for
  the answer (no wake word), as a timer's "the pasta one or the eggs one?". "Both" does both, "never mind" neither.
- **Undo** ("undo", "put it back", "no", "no, the bedroom") within two minutes puts each light the scene changed back as
  it was (on or off, brightness, white or colour); a list change is undone too (an added item taken off again).
- **Lists**: which list, and when a personal list is used, is in [house.md](house.md#lists-at-once-3-dec).
- **The chat**: the exchange is posted in the agent's chat afterwards, as a timer's (the question back is not; its
  answer is, with the request). Not a personal list's in a chat others read.
- **Counted, never the words**: the log has the kind ("quick: list_add (speaker, 3 since start)"), `/metrics` has
  `logos_quick_commands_total{kind,where}` (kinds: scene, scene_which, scene_none, scene_undo, list_add, list_remove,
  list_tick, list_read, list_which, list_none, list_unknown, list_undo; where: speaker or chat).

### The speaker's button (3 Dec)

Settings › Speaker › **The speaker's button**, for the household (its admin changes it, everyone sees it):

- **Press**: stops what is playing (the speaker's own, fixed). A ringing Logos timer stops too.
- **Hold**: talk to the household's agent (the default), to another agent of the household that speaks at the
  speaker, or nothing. The speaker says "Yes?" in that agent's voice and listens; no name needed. Someone's own agent
  still answers only its people.
- **Double press**: nothing (the default), stop all timers (ringing or not), or one of the household's quick commands.

The speaker sends the presses to Home Assistant (the Voice PE's **Button press** event entity; the press and its "Stop"
word through the Logos firmware's **Stop** entity); Logos's Home Assistant integration passes each to
`POST /api/v2/voice/button` (the speaker's token, as for converse) and does what Logos answers: start a conversation,
announce something, or nothing (gateway/speaker_button.py; kept in `~/.logos/speaker-button/<household>.json`).
Hold and Double press need the integration 0.2.0; the Stop event needs the Logos firmware.

### Agents speak up (V3.1, 27 Nov)

An agent can say something out loud on the speaker without being asked: a reminder that is due, or
the morning briefing. Home Assistant has the service for it, `assist_satellite.announce` on the
speaker: it plays the chime and reads the words through the pipeline's text-to-speech, which is
`logos-tts`, so the words are marked with the agent's voice first (above) and it is heard in its own
voice, in French when the words are French.

```
agent: say_on_speaker("Alex, time to call the plumber.")
  -> POST /api/v2/speaker/say (the dashboard: its checks)
  -> Home Assistant assist_satellite.announce (Logos's own non-admin account)
  -> logos-tts (the agent's voice, from the mark) -> speaker
```

- **The tool:** `say_on_speaker` (`text`, `private`, `person`, `chime`), from the agent plugin
  `infra/agent-plugins/logos-speaker-say`. Only agents that speak on the speaker have it
  (`speaker_voice` or `speaker_name` in the definition; `speaker_say: false` takes it away). The
  sandbox may reach one path for it, `POST /api/v2/speaker/say` on the dashboard (policy rule
  `speaker_say`), signed with the agent's own token (worked out from its name under the alert key).
- **When it is not said,** the tool's answer says why and tells the agent to put it in the chat
  instead (`gateway/speaker_say.py`):
  - **quiet hours:** 22:00 to 08:00 by default, in the agent's time zone (`QUIET_HOURS` below);
  - **private, and that person's phone is not home** (the D2 rule above). The agent says when it is
    private (someone's own calendar, email, messages, notes). A personal agent's private things are
    its person's; the household agent has to say whose (`person`), else it is not said;
  - **long:** at most 240 characters, about 15 seconds;
  - **too often:** at most 4 an hour and 12 a day per agent, and never within a minute of the last
    announcement;
  - no speaker set for announcements, or Home Assistant refusing.
- **Always the chat as well.** The speaker is extra: the agent sends its usual message too
  (`souls/_shared/speaker.md`, added to the instructions of agents on the speaker).
- **Reminders.** When the person wants a reminder said at home (their own, or one another agent asked
  for through the noticeboard and they accepted), the agent writes the scheduled job's instructions to
  call `say_on_speaker` and send the chat message.
- **The morning briefing** can be spoken too, in two short sentences after the written one:
  `briefing: {speaker: true}` in the agent's definition (`agents/<name>.yaml`). It is private (the
  person's calendar), so it is said only while their phone is home, and the default briefing times
  (07:00 on weekdays) are inside the default quiet hours: set `QUIET_HOURS=22:00-07:00` or a later
  briefing for it to be heard.
- **Logged:** the agent, the outcome (`spoken`, `quiet_hours`, `private_away`, `rate_limited`, ...)
  and the length. Never the words.
- **Why not through the house service:** that one answers the agents' own tool calls and allow-lists
  what they may touch. Here Logos itself, after its checks, makes one fixed call to one entity, with
  the same non-admin account the house service and the phone check use; the agent never names a
  service or an entity.

#### Turning it on

1. Add the speaker's entity to `~/.config/logos/speaker` on the Logos machine (Home Assistant:
   Settings › Devices & services › the Voice PE › its "Assist satellite" entity):

   ```
   ANNOUNCE_ENTITY=assist_satellite.home_assistant_voice_xxxxxx_assist_satellite
   QUIET_HOURS=22:00-08:00          # optional; "off" for none
   ```

2. `scripts/logos-agent up household` and `scripts/logos-agent up alex` (any agent on the speaker):
   it gets the tool, the token and the sandbox rule. The dashboard reads the file on each request:
   no restart.
3. Home Assistant needs nothing new: the Logos user may call services, and the pipeline's
   text-to-speech is already `logos-tts`. Try it from the chat: "say on the speaker that dinner is
   ready".

### In French (V3.4, 27 Nov)

A person can speak French to the speaker and is answered in French; English works as before. One
pipeline, still set to English in Home Assistant.

- **Hearing it:** `logos-stt` now runs Parakeet TDT 0.6B **v3** (sherpa-onnx's int8 export, pinned by
  SHA-256), which writes down English or French, whichever is spoken, without being told.
- **Which language:** Home Assistant says "en" whatever was said, so the words decide
  (`gateway/speech_lang.py`: a count of the commonest short words of each language, accents as a
  tie-break; English when unclear). `voice/converse` then tells the agent "They spoke French: reply
  in French." (only then: the English instructions stay as they were, so the warm prompt holds), and
  the speaker's own lines (the answer will be in the chat) are in French too.
- **Reading it:** a French answer is read by the agent's French voice. Settings › Speaker › **In
  French** chooses it per agent (four Piper voices: Siwis and Jessica, women; Tom and Pierre, men);
  until someone chooses, `speaker_voice_fr:` in the definition, else Tom for an agent with a man's
  voice and Siwis for a woman's. Kept in the same table as the English choice (`agent_voices.voice_fr`).
- **Wake words** stay the agents' English names ("Hey Home", "Hey Juno").

Measured 27 Nov on this dev machine, from the end of speech to the words, the same clips through both
models (4 threads):

| | v2 (before) | v3 (now) |
| --- | --- | --- |
| 30 LibriSpeech commands, English, about 4.5 s | 2.1% of words wrong, 0.23 s | 1.3%, 0.24 s |
| 18 English commands, three Piper voices | 2.6%, 0.12 s | 0.9%, 0.13 s |
| 30 FLEURS sentences, French (real people), about 9 s | 89% (it is English only), 0.40 s | 7.6%, 0.39 s |
| 48 French commands, four Piper voices | 82%, 0.14 s | 6.6%, 0.14 s |

Most French "mistakes" are spelling ("18h" for "dix-huit heures", "éteint" for "éteins"); the one
that matters, "du LED" for "du lait" in one Piper voice, is a synthetic voice's. Loading takes
1.2 s; the container holds about 950 MB loaded. The language check put all 278 of those sentences (questions
and answers) on the right side, plus short ones ("Oui.", "Done.", "C'est fait.").

Through the built container over Wyoming: "Quelle heure est-il?", "Rappelle-moi d'appeler ma mère à
18h." and "Turn on the kitchen lights." came back in 0.13 to 0.28 s.

#### Turning it on

`scripts/logos-agent up household` builds `logos-stt:2` and `logos-tts:2` (new models and voices,
about 10 minutes) and restarts both containers. Nothing changes in Home Assistant: the pipeline stays
English; logos-stt now also lists French.

### Wake words: each agent's name (VW.1, 27 Nov)

The speaker wakes to the agents' names and the name picks the agent. The names are not trained
into anything: the speaker streams what it hears to Home Assistant, Home Assistant streams it to
a third small service, `logos-wake`, and that listens for the names with an open-vocabulary
keyword spotter (sherpa-onnx). Change a name and the speaker wakes to the new one at once.

```
speaker --(audio, all the time)--> Home Assistant --(Wyoming)--> logos-wake
                                                                     | heard "Hey Juno": alex
                                                                     v  (heard.json)
speaker -> Home Assistant (speech-to-text: logos-stt, Parakeet) -> /api/v2/voice/converse -> Juno
```

- **The names** come from the agents' definitions:

  ```yaml
  speaker_name: Juno                    # agents/alex.yaml: "Hey Juno" and "Juno"
  speaker_name: Home                    # agents/household.yaml
  speaker_wake: [Hey Home]              # optional: exactly these phrases ({Hey Home: 0.1} sets a threshold)
  ```

  Without `speaker_wake`, a name gives "Hey <name>" (threshold 0.1) and the bare name (0.25,
  stricter: one word is easier to say by accident). Home has only "Hey Home": "home" is too
  common a word (it woke on ordinary speech, below). A higher threshold wakes less readily. A
  phrase two agents claim wakes neither. Accents are dropped ("Zoé" is "Zoe").
- **The second check, and which names get it.** Beside the spotter runs a second, far more willing one. What
  only it hears is sent to Logos speech-to-text, and the request is answered only if the words have the name in
  them. **Since 7 Dec the check runs alongside:** the speaker wakes at once and the check runs on the same audio.
  While it ran first (0.08-0.20 s) Home Assistant kept streaming to the wake service, so the start of a command
  said in one breath after the name never reached speech-to-text (both failed tries of one test were second-check
  wakes). `heard.json` marks such a wake `"how": "unconfirmed"` with a `wake` id, and the check's verdict goes in
  `confirm.json` beside it (whether it was the name, whether speech-to-text answered, how long it took; never the
  words). `voice/converse` waits for the verdict, at most 1.5 s (it is nearly always there already, since Home
  Assistant's speech-to-text of the request takes longer): "not the name" is answered with silence, the agent is
  never asked, and the request's record says `not_the_name`. So **a false wake shows as a brief light and nothing
  answers.** With no verdict in time (or speech-to-text not answering the check) the request is answered. "Stop"
  heard this way stops a ringing timer only once the check says it was "stop". The "maybe" events and retries for
  the tuning are counted as before, when the verdict comes. A
  phrase with a call ("Hey Juno") always has it. A bare name has it only when it is one word of five letters or
  more that is not a common English or French word ("Alexa"; not "Juno" or "Home"), and then speech-to-text must
  have written the name itself, not a word like it. Because that is so strict, the second spotter listens
  for a bare name more willingly still (threshold 0.02 and boost 4.0, against 0.05 and 2.5 for a phrase with a
  call) (6 Dec: one person's "Alexa" woke the speaker 6 times in 16,
  though speech-to-text wrote "Alexa" all 16 times; bare names had no second check until then). `names.json`
  marks such a name `"check": true`, and `docker logs logos-wake` lists it with ", second check".
- **Following a change.** The names go into `~/.local/state/logos/wake/names.json` on every
  `scripts/logos-agent up` and when the dashboard starts; `logos-wake` reads it again whenever it
  changes (no restart). `docker logs logos-wake` lists the names it now listens for.
- **Which agent.** Each detection is noted in `heard.json` (agent and phrase, kept a minute).
  `voice/converse` takes the agent heard in the last 30 seconds, once; a follow-up in the same
  Home Assistant conversation stays with it; otherwise Home (or `LOGOS_VOICE_AGENT`). Wyoming does
  not say which speaker streamed the audio, so with two speakers spoken to within seconds of each
  other the second could get the first one's agent. Juno answering only Alex is the voice-print
  work (VO.2), not this.
- **In Home Assistant** each name is its own wake word, plus "Any agent's name" (`logos_any`):
  choose that one in the pipeline and every name wakes it.
- **Nothing is kept.** The audio goes through the model and is dropped. The log line has the
  phrase, the agent, how it was heard and how far into the stream, plus the sound levels, e.g.
  `heard 'Hey Juno' -> alex (spotter) at 7.31 s into the stream; <levels>`. Never sound or words.
  **Test mode** keeps nothing on disk either: while `test.json` in the wake state folder has a future
  `until`, no name wakes anything and each stretch of sound (how long, how loud, the words
  speech-to-text heard in it, which spotter heard which name) is kept in the container's memory only,
  the last 200 at most. **Settings › Speaker › Tests › Listening tests** switches it on for 30
  minutes (Stop ends it early) and lists what it heard, newest first, every 5 seconds while it is on:
  when, how long, how loud against the room, the words, and which name each spotter heard (or what
  would have woken). Only whoever may open that page sees it (`voice_tuning`), and the dashboard's log
  says only that test mode went on or off. The page writes `test.json` (`{"until"}`, owner-only; a
  `gain` or `fixed` set there by hand is kept) and reads the rows on each request with `docker exec
  logos-wake python /app/wake.py --test-log` (a listener on 127.0.0.1 inside the container, not
  published), which also works by hand; the dashboard keeps nothing of them. When the container does
  not answer, the page says so. They are forgotten when test mode is switched off or its `until`
  passes, and when the container restarts. A `test.jsonl` left by older
  versions is deleted when the wake words or the dashboard start.
- **Who is listened for.** An agent whose "Answers at the speaker" is at No access in Settings ›
  Permissions has its names taken out of `names.json`. A name set in the agent's settings ("Name at
  the house speaker") becomes `speaker_wake: ["Hey <name>"]`.
- **What it can do:** say that it heard a name. Like `logos-tts` it is on the LAN without a login,
  so anyone there can stream audio to it; it can reach nothing. Read-only container, no
  capabilities, no DNS, one core and 512 MB at most. It runs as the Logos user (not 10000) so it
  can write `heard.json` in a folder only that user owns.

The speaker's own firmware cannot stream to a wake word service: the official Voice PE firmware
always hears its wake word on the device ("Okay Nabu", "Hey Jarvis", "Hey Mycroft") and has no
setting to change that. So the speaker needs a small custom build, kept in `logos-voice-pe`
(`firmware/`): the official config, pinned, with only the wake word moved to Home Assistant.
Building, flashing and going back to the official firmware are in that repo's README.

#### Measured (27 Nov, this machine, Piper voices and LibriVox)

Through the Wyoming protocol as Home Assistant speaks it (`scripts/wake-bench.py` in
`logos-voice-pe`), with the shipped names and thresholds. Speech: the twelve Piper voices of
`logos-tts` saying "Hey Juno, what time is it?", "Juno, turn the kitchen lights off." and "Hey
Home, what's on tomorrow?", clean, in room noise at 10 dB SNR, and 20 dB quieter.

| | clean | noise | quiet |
| --- | --- | --- | --- |
| "Hey Juno" | 10/12 | 8/12 | 10/12 |
| "Juno" | 9/12 | 5/12 | 7/12 |
| "Hey Home" | 10/12 | 8/12 | 9/12 |

- **Misses** are mostly a few voices (Piper's `joe`, `alba`, `amy` miss most of them): synthetic
  voices, so a real person at the speaker will differ either way. Lowering the threshold from
  0.25 to 0.1 caught "Hey Home" more often (20 to 27 of 36) and changed nothing for "Juno"; a
  stronger boost (2) lost more than it gained, and adding the spelling "Fin" only added false wakes.
- **False wakes:** 2 in 27.6 minutes of ordinary speech (25 minutes of LibriVox readings, five
  readers, plus Piper reading 60 everyday sentences full of "home", "fine", "Finland", "hey"):
  "Hey Home" once in Joyce's *Eveline* and "Juno" once, about 4 an hour of continuous talk. The
  bare "Home" woke 5 times in the same speech, which is why Home has only "Hey Home". A false wake
  costs a question to Home or Juno that nobody asked; the speaker's light shows it.
- **Latency:** the detection arrives 0.39 s (median; 0.65 s p90) after the end of the name, in
  real time. (8 Dec: Home Assistant does *not* keep the audio from before the detection for speech-to-text, as this
  said; a question said straight after the name lost its start. See "A command said straight after the name".)
- **Cost while it listens:** about 3 % of one laptop-class core and 83 MB, streaming two
  minutes of quiet room noise.

#### What the speaker sends, and the second gain (3 Dec)

The Voice PE's audio chip (XMOS) cancels its own speaker, suppresses noise and levels the sound (automatic
gain) before the audio leaves the device; the firmware streams that levelled output. On 2 and 3 Dec the names
arrived here with their loudest 100 ms at -5 and -9 dBFS and the room at -45 to -51 dBFS: already as loud as
speech gets, so Logos's own gain (28 Nov, up to 18 dB) was at 0 dB for every name and only ever raised the room
between them. It is now **off by default**; `WAKE_GAIN=1` in `~/.config/logos/speaker` turns it back on (the
container is recreated on the next `logos-agent up`). The levels are measured and logged either way.
A steady gain before everything else (`WAKE_FIXED_DB`, 0-36 dB, 4 Dec) is read by the wake service, but for now
only wake test mode's `fixed` sets it: `WAKE_FIXED_DB` in `~/.config/logos/speaker` is not passed to the container.

Also 3 Dec: every "maybe" (the second check turning a name down) ended the speaker's stream with an error
(`'Event' object is not callable`), so the speaker stopped listening for a second and the near-miss was never
noted; wake word tuning therefore had no misses to work from. Fixed.

#### Turning the wake words on

1. Add to `~/.config/logos/speaker` on the Logos machine:

   ```
   WAKE_PORT=10400          # turns them on; listens on TTS_BIND (or WAKE_BIND)
   WAKE_GAIN=1              # optional, off by default: raise quiet speech (up to 18 dB) before the spotter
   WAKE_FIXED_DB=18         # optional: a steady gain (0-36 dB) for a speaker that sends its unlevelled microphone
   ```

2. `scripts/logos-agent up household`. The first time it builds `logos-wake:1` from
   `infra/wake/Dockerfile` (a minute; 280 MB) and starts it.
3. In Home Assistant: Settings › Devices & services › Add integration › **Wyoming Protocol**, host
   = the Logos machine, port 10400. It shows up as "logos" with the names.
4. Settings › Voice assistants › the speaker's pipeline › **Streaming wake word engine**: "logos",
   wake word "Any agent's name".
5. Flash the speaker with the `logos-voice-pe` firmware (its README). Until then nothing changes:
   the official firmware keeps waking to "Okay Nabu", and those requests go to Home.

| Part | Version | Why |
| --- | --- | --- |
| `python` slim base image | pinned by digest | runs the server |
| `sherpa-onnx` | 2.0.1 | the keyword spotter (Apache-2.0) |
| `sentencepiece` | 0.2.2 | spells a name in the model's word pieces |
| `wyoming` | 1.11.0 | the protocol Home Assistant speaks to voice services |
| `sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01` | k2-fsa's release, SHA-256 checked | the English keyword model, fetched at build time only |

### The speaker learns (2 Dec, stage 1)

The speaker can improve from the conversations it has and from the household's own
voices. Stage 1 collects the data and makes the automatic fixes; nothing is retrained yet (stage 2, below).
Code: `gateway/voice_learn.py` (clips, mistakes, household words, numbers), `gateway/wake_tune.py` (wake
words), `gateway/stt.py` (`/learn`, `/clip`), `gateway/wake.py` (`events.json`).

#### What is kept, why, and how to delete it

- **Recordings, only if you switch it on.** Settings › Your voice › **Help the speaker learn my voice**: one
  switch per person, off by default. When it is on, and the speaker *clearly* recognised your voice, it keeps
  what you said: the speech only (trimmed, 16 kHz mono WAV), what speech-to-text heard, when, which agent,
  how the wake word fired (by name, on a second listen, or a follow-up), the outcome, and whether it was
  likely misheard. Why: these are the examples a better speech-to-text model for this house is trained and
  tested on (stage 2).
- **Only a clear match, of an ACTIVE print.** Kept only when voice_id says `known`, your print is ACTIVE
  (recognising, not learning), the score is at least `voiceprint.LEARN_MARGIN` (0.12) above your speaker
  strictness, and it leads everyone else's print by `voiceprint.APART` (0.08). A voice not recognised, a
  print still learning, a borderline match or a close second person: nothing is kept. So one person's voice
  does not land in another's list, where they could play it.
- **Where:** on the Logos machine only, `~/.local/state/logos/voice-learn/clips/<username>/` (folders 0700,
  files 0600): one `.wav` per clip and `index.json`. Nothing is sent anywhere else, and words and audio are
  never logged (the log says "a clip was kept for <username>").
- **How long:** 90 days, then deleted (checked hourly). At most 300 clips and 60 MB per person; over that,
  the oldest go first (corrected ones last).
- **In `logos-stt`, briefly:** while at least one person has it switched on, the container holds each
  command's speech in memory for two minutes at most (ten commands at most); the dashboard fetches it once
  (`GET /clip`, which drops it) only for an opted-in, clearly recognised person. Everyone else's simply
  expires there. With nobody opted in it holds no audio at all (`POST /learn {"keep": false}`, sent every
  minute).
- **Your list:** date and time, what was heard, ▶ play, **Correct** (write what you actually said: the gold
  label), **Delete**, **Not me**, and **Delete all**. "Not me" deletes it and tells your voice print, the same
  way as "Not me" under "At the house speaker" (`voice_id.not_me`): what was added to the print from that
  command comes out, and the score counts as another voice taken for yours (as "Test: someone else"), so the
  speaker becomes stricter for you. Switching it off asks whether to delete what is kept. Only you can see,
  play or change your clips (an admin cannot).

#### Mistakes, marked by themselves

A turn is marked **likely misheard** when, at the same speaker:

- the next thing said within 20 s is nearly the same words (difflib ratio 0.6 or more, closings like
  "thanks" or "stop" excluded) or starts "no, I said …" / "I meant …" / "j'ai dit …";
- the agent's answer asks "did you mean …", or says it didn't catch or understand it;
- a quick command was undone or put right within two minutes ("undo", "no, the lounge": `fast_home`'s
  `undo`).

Turns and likely misheard are counted for everyone (numbers only, per ISO week, in `stats.json`); the marks
show on kept clips. Your correction of a clip is the gold label, and also counts as misheard.

#### Household words, learned

Your corrections are compared word by word with what was heard ("call zoey" corrected to "call Zoé" shows
"Zoé" heard as "zoey"). When the same mishearing shows up in two corrections, it is added to Settings ›
Household words by itself (as what speech-to-text writes for that word), so every speech-to-text path puts
it right from then on. At most 20 are added this way. They are listed under "Words it learned" with
**Remove** (which takes it back out and stops it being proposed again).

#### Missed wake words

How a miss is seen (numbers only: the phrase, when, and the levels: loudest dBFS, the room's dBFS, the gain):

- **Said again (`retry`).** The second spotter heard a name the first did not, speech-to-text said it was
  not the name ("maybe"), and the same name then woke the speaker within 10 s: the first try was missed.
- **Second listen (`recheck`).** The first spotter missed it and only the second check caught it.
- **The name in the words (`words`).** What the speaker heard begins with an agent's wake phrase, but our
  wake service did not fire on it: Home Assistant woke by itself (its own wake word), or another agent's name
  was taken. Follow-ups are not counted (the wake service does not listen then).
- **False wakes (`false`).** A fresh wake, then nothing said, the agent answering "[not for me]", or "I'm not
  talking to you".

The wake service writes its events to `~/.local/state/logos/wake/events.json` (owner-only, 500 at most, a
month); the dashboard's own to `signals.json` beside it. Once a day at most per phrase, `wake_tune.tune`
takes one step: 0.02 off the threshold (then +0.25 boost) after at least three misses on at least two
different days and twice as many misses as false wakes; the other way after as many false wakes. The
evidence of a step is not used again. Hard limits: never below 0.07 (the second check's spotter is 0.05),
a bare name never below 0.15 (most wake without the second check), never more than 0.08 below or 0.15 above
what the agent's `speaker_wake` says, boost between 1.0 and 2.0 (the second check's is 2.5, or 4.0 for a bare name). The values go
into `names.json`, which the wake service reads again (no restart). The tuning belongs to the speaker's
household (`LOGOS_SPEAKER_HOUSEHOLD`, or `"speaker"` in the households file; else the household of the agent
that answers it): its household admins (`voice_tuning`) and whoever manages Logos see each name's values, limits and recent
misses in Settings › Your voice › Wake words (Sensitivity), and can reset them (audited); everyone else sees only
the names.

#### Measured

`/metrics`: `logos_voice_turns_week` and `logos_voice_misheard_week` (this ISO week and last),
`logos_voice_misheard_ratio` (this week), `logos_voice_wake_misses_7d{phrase}`, `logos_voice_clips_kept`.
Settings › Your voice shows one line: "This week: 42 things said to the speaker, 3 likely misheard (7%),
2 missed wake words, 12 clips kept for you."

### Next: retraining (stage 2, design only)

Not built yet. What stage 1's data is for.

**What runs today.** The speaker's speech-to-text is NVIDIA Parakeet TDT 0.6B v3 (int8 ONNX, run by
sherpa-onnx on the CPU in `logos-stt`). Voice notes use the same Parakeet model (CPU, `logos-voice`, since 4 Dec; Whisper small before).
The agents' model server (llama-swap on :8080) runs on a GPU PC; in the reference install that is a
separate machine and the Logos services run on the CPU, so the plan below needs a GPU where it runs.

**Nightly, when the house is quiet:**

1. **Labels.** Corrected clips are gold. Every other kept clip gets a pseudo-label from a bigger local
   teacher on the GPU: Whisper large-v3 (faster-whisper, CTranslate2, float16), with the household words as
   `hotwords`, and NVIDIA Canary-1B-flash as a second opinion where it is available. A pseudo-label is used
   only when the teacher and today's Parakeet agree closely (word error between them under 15%) or the
   teacher is confident (average log-probability above a set floor), and never for a clip marked likely
   misheard unless it was corrected (the teacher is not trusted to fix exactly what went wrong).
2. **A fixed test set.** The first time there are enough corrected clips (say 50), a fifth of them, spread
   over people, days and agents, becomes the household's held-out set: never trained on, only grown (new
   gold clips join it in the same proportion). Plus a fixed public set (the LibriSpeech dev-clean clips
   already in the image, made speaker-like with `stt.speaker_like`) to catch forgetting.
3. **Fine-tune the fast model, not the big one.** Parakeet TDT 0.6B v3 from its NeMo checkpoint
   (`nvidia/parakeet-tdt-0.6b-v3`), with NVIDIA NeMo (`nemo_toolkit[asr]`): linear adapters in the encoder
   (NeMo's ASR adapter support; LoRA-like, a few million weights) trained on the gold and pseudo-labelled
   clips, each also replayed with `speaker_like` and room noise, plus some public speech so it does not
   forget. A few epochs, small batches, bf16.
4. **Export.** Merge the adapters, export with sherpa-onnx's NeMo Parakeet TDT export script to
   encoder/decoder/joiner ONNX, quantise to int8 (onnxruntime dynamic quantisation), as `logos-stt` loads
   today. Each model in its own folder, beside the current one.
5. **Promote only if better.** Word error rate on the household's held-out set at least 1 point (or 10%
   relative) lower, household-word accuracy no worse, the public set no more than 0.5 points worse, and
   real-time speed on this CPU within 20% of today's. Then the `current` link moves to the new folder and
   `logos-stt` restarts (seconds). Otherwise it is dropped and the reasons logged.
6. **Roll back.** The previous model is kept. If the next week's likely-misheard rate rises above the
   four weeks before it, the link goes back by itself and the admin is told; Settings has "Use the previous
   model".

**GPU and time.** Training needs the GPU the agents' model uses. It starts only in a quiet window (02:00 to
05:00, after the 04:30 probe moves or is skipped), only when every agent is idle (no run in progress, none
in the last 15 minutes: the same rule as swapping the model), and asks llama-swap to unload its model first;
it gives the GPU back (and llama-swap loads the model again on the next request) as soon as it finishes or
when anyone talks to an agent, saving a checkpoint to go on the next night. Budget: about 6 to 8 GB of VRAM
for adapters on the 0.6B model, under 30 minutes a night for a few hundred clips; the teacher's labelling
(Whisper large-v3, about 3 GB) runs first in the same window, on new clips only.

**Wake words.** The keyword spotter (sherpa-onnx KWS zipformer) could be fine-tuned with icefall on the
household's "Hey <name>" clips, but stage 1's per-phrase tuning comes first; worth it only if misses stay
high.

**Measured.** `logos_voice_stt_wer{model,set}` (household and public), `logos_voice_retrain_timestamp_seconds`,
`logos_voice_retrain_outcome{outcome="promoted|kept|rolled_back|skipped_busy"}`, the model in use as a label
on `logos_voice_turn_seconds`, and the misheard rate before and after each promotion.

**Privacy stays as it is.** Everything on this machine; clips only from people who opted in; a clip deleted
by its person is also taken out of the training and test sets before the next run (models trained on it
before are not kept beyond the previous one).

Plan, decisions and the next stories (wake word = the agent's name, voice prints) are in the spec doc's Voice tab.
