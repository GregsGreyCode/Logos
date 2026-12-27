# Voice notes

Send an agent a voice note in the Logos chat and it reads it as if you had typed it. The words are worked out on the
Logos machine by one shared service; nothing goes to a cloud provider.

The house speaker is in [speaker.md](speaker.md); telling who is speaking is in [voice-prints.md](voice-prints.md).

## How it works

```
voice note -> Matrix -> agent (sandbox) -> voice service (logos-voice) -> text -> agent
```

- **One service for every agent.** `logos-voice` holds one speech model: NVIDIA Parakeet TDT 0.6B v3 (the house
  speaker's model; English and French without being told which), with Whisper small as the fallback. Putting the model
  in each agent would cost its memory once per agent.
- **Each agent has its own token** (`LOGOS_VOICE_TOKEN` in its home volume). A request without a known token is refused.
- **The sandbox may make exactly one request there:** `POST /v1/audio/transcriptions`. The OpenShell policy rule `voice`
  allows nothing else.
- **Nothing is kept.** The recording is written to a temporary file, transcribed and deleted. The service logs which
  agent asked, how long the recording was, the language and how long it took. It never logs the words.
- **It costs memory only while in use.** The model loads on the first voice note (about two seconds) and is dropped
  after ten quiet minutes. Loaded, Parakeet uses about 1.2 GB.
- **It cannot call out.** The container has no name resolver, and the telemetry in one of its libraries (onnxruntime) is
  switched off.

### In the chat

The recording is sent as a job and its words are asked for until they are ready; then they go as a voice message.
Another conversation can be opened, and more recordings made there, while earlier ones are still being worked on: each
goes as soon as its own words are ready, to the conversation it was spoken in. If the page starts over once
the recording is uploaded, its words are picked up when that agent's chat next opens (a group's or an unstarted
conversation's: when that one opens), within 25 minutes. One that fails after its conversation was left says so on the
screen you are on, with Try again if the page still has the recording. Leaving while still
recording pauses it: it waits in its conversation, a card says so with Go back and Throw away, and the microphone hears
nothing meanwhile. It is kept only while the page is open. One under a
second long is thrown away, as is any recording left on Home, in the Brain or on the Agents page.

### What happens to a recording

1. **Read whole**, whatever the phone or browser sent (WebM/Opus, Ogg, M4A/AAC, WAV, FLAC, MP3; PyAV), as 16 kHz mono,
   up to two hours.
2. **Brought up to a speaking level.** Someone speaking softly makes a quiet recording. The speech's level (the loudest
   tenth of its 20 ms frames, so the pauses do not count) is lifted to -20 dBFS, by at most +20 dB and never so far that
   its peaks clip. A recording already near that level (less than 3 dB off), or one that is only silence or hiss (below
   -60 dBFS), is left alone. The log says how many dB it was lifted by. Both engines get the lifted audio.
3. **Cut at its pauses** (the Silero VAD that comes with faster-whisper) into pieces of 28 seconds at most, the length
   Parakeet was trained on; each piece gets half a second of quiet either side (without it a French first word is
   sometimes heard as English).
4. **Heard piece by piece**, and the pieces' words joined. Each piece is heard in its own language, so a note that mixes
   English and French keeps both.
5. **Household words put right** (below), then near misses of the names Logos knows automatically. Parakeet has no
   reliable hotwords, so only the correction applies; Whisper gets them as hotwords too.
6. **The language** is the one the request names, or a guess from the commonest little words (`en`, `fr`, or `auto` when
   there are too few to say); Parakeet does not report it.

**The fallback.** `VOICE_ENGINE=whisper` in the container's environment uses Whisper small. If Parakeet will not load,
Whisper does the recording instead and the log says `parakeet would not load (...); using whisper instead`.

**The model files** are the speaker's own (the same four files, the same pins): when `logos-stt:3` is on the machine, the
build copies them from it instead of downloading 640 MB again; otherwise it fetches them from Hugging Face
(`csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8`) at the fixed revision `47ae16ffe8296c615b38407145d645adf5f9e8c0`,
a revision that cannot be replaced in place. Each file is checked against its own SHA-256 and the build stops, naming the
file, the expected and the actual hash, if one differs:

| File | SHA-256 |
| --- | --- |
| `encoder.int8.onnx` | `269c3819b33395c9a85b68afa6378d76cb52ccb2f38cb9e657285c23e0a1ebe8` |
| `decoder.int8.onnx` | `0222a86147299d4dee90edf95b6d13827edb42ad8b7c9cf0b2582f030937c0b5` |
| `joiner.int8.onnx` | `cbd02f3696e9944970111fb439d9c3fd365a80374565f13f2b9c7007d253fc98` |
| `tokens.txt` | `d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d` |

The build arguments `WORDS_MODEL` (the URL up to the revision, so a mirror works) and `ENCODER_SHA256`, `DECODER_SHA256`,
`JOINER_SHA256`, `TOKENS_SHA256` override these. This revision holds the sherpa-onnx fix to the int8 encoder (the earlier
one dropped some speech); only the encoder differs from the revision before it. To go back to that revision, build with
`--build-arg WORDS_MODEL=https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8/resolve/ed5d745623472f97cfc2e6c2916ee248798fc5a8`
and `--build-arg ENCODER_SHA256=1afbe69c1ffdabee94755f42e4daf1d93549131a3da11356bda84fcef0f2c479` (the other three
files are the same in both).

## Turning it on

In `agents/<name>.yaml`:

```yaml
voice: true
```

Then `scripts/logos-agent up <name>`. The first `up` builds the image `logos-voice:3` from `infra/voice/Dockerfile` (a
few minutes, once) and starts the container. hermes is pointed at it as an OpenAI-style transcription endpoint
(`stt.provider: openai` with a `base_url`), so the agent image is unchanged.

Without `voice: true`, speech-to-text is switched off for that agent and a voice note is not understood.

`voice_echo: true` also posts the text of each voice note in the chat before the answer, so the person can see what was
understood. It is off by default (a voice note gets the answer only).

The agent can change it too: the `logos-voice` plugin (`infra/agent-plugins/logos-voice/`) gives it a
`voice_transcripts` tool, so the person can say "show me what you heard" or "stop sending the transcripts". The choice
is kept in `/opt/data/voice-echo.json` in the agent's home, survives rebuilds, and from then on wins over `voice_echo`.
It applies from the next voice note, with no restart: the plugin makes hermes check it on every voice note instead of
once at start-up. Delete that file to go back to the yaml setting.

A voice note reaches the agent marked as speech turned into words (the `logos-voice-tag` plugin; speaker test
`voice_note_context`, [speaker.md](speaker.md#speaker-tests)): it may be misheard or cut off, so the agent reads it for
the most likely meaning and asks one short question when it could be two things. Typed messages get no note: every
agent's standing rule covers typos (`souls/_shared/judgement.md`).

## What is inside the image

| Part | Version | Why |
| --- | --- | --- |
| `python` base image | pinned by digest | runs the server |
| `sherpa-onnx` | 2.0.1 | runs Parakeet (the speaker's pin) |
| NVIDIA Parakeet TDT 0.6B v3, int8 | fixed Hugging Face revision, SHA-256 per file | the model (CC-BY-4.0), copied from `logos-stt:3` or fetched at build time |
| `faster-whisper`, `av` | 1.2.1, 18.1.0 | the same pins hermes uses for its own speech-to-text; PyAV reads the recordings, faster-whisper's Silero VAD finds the pauses |
| `ctranslate2`, `onnxruntime` | 4.9.0, 1.32.0 | what faster-whisper runs on |
| `Systran/faster-whisper-small` | fixed revision | the fallback model, fetched at build time only |

## Limits

- One recording at a time; a second waits its turn.
- 100 MB per recording, read up to two hours. The web chat records up to 30 minutes (about 7 MB at 32 kbit/s).
- Runs on the processor. On four cores Parakeet takes about 4 seconds per minute of audio (a fifteenth of its length; 30
  minutes in about 2 minutes); Whisper small takes 15 to 19.

## In web chat

The chat box and Home's **Ask** have a microphone button for agents with voice on: tap to start, tap again to finish.

1. **Tap the microphone.** A strip replaces the box: a live waveform of your voice (so you can see it is hearing you),
   the time, the bin to throw it away (it asks first if it is 15 seconds or more), pause, and the send arrow to finish.
   It records up to **30 minutes** and keeps the screen awake where the browser allows.
2. **Tap the send arrow.** It is sent at once, as a **voice message**: a bubble with the recording's real shape (48
   bars) and its length, and its transcript underneath, to glance over and correct names in a later message. While the words are being
   worked out the bubble shows "Turning it into words…". The agent receives the words as an ordinary message; the shape
   and length travel beside them (`org.logos.voice` in the message), which agents and other Matrix apps ignore (they
   show plain text). The audio itself is not kept.
3. **If it fails,** nothing is sent; the line under the box says why and **Try again** sends the same recording again.

On Home, **Ask** works the same way: finish a recording and it opens your agent's chat with the voice message already
sent. On the Agents screen a tap on one of your agents' marks starts a recording: speak, tap the send arrow, and that agent's
chat opens with the voice message sent. A press that is let go on the same mark without sliding counts as a tap, however
long it was held. Two quick taps on the mark open that agent's chat with nothing recorded (the recording the
first tap began is thrown away), so the chat is one gesture away whether you mean to speak or to type. The recording
starts at the first tap, but the recording strip and the red ring show only 0.4 seconds later, once a second tap can no longer
come; until then the circle answers the tap with a small dip. On two quick taps they never show, and the circle grows as its
chat opens (towards filling the screen on a wide one; on a phone it only comes a little closer). With Still movement or with Animations off there is no dip and no growing: the chat opens at once. A slide grabs the circle instead: it follows the finger or mouse, and on release flies off with the speed it
was let go at, bouncing off the walls and the other circles while it eases back to its own slow drift (not with motion Still, not while a tip is showing, not the circle being recorded for, not an agent that is down). Shaking the phone while
the screen is open, or one hard jolt, scatters the free circles under the same limits as a throw; on iOS the first throw
asks leave to read the motion sensor, a refusal is remembered and it does not ask again. A down agent
(unplugged or not running) is a grey circle that comes to rest and stays put. A mark is its circle alone: while it records the circle
has a red ring, and the agent's state is in its row of the chats list ("Listening…" while it is being recorded for; a
ready agent has no words, its dot says it). An agent's chat with unread messages shows their count on its circle's edge.
With voice off for an agent, a tap opens its chat. So does a tap on an agent you have no chat with yet, or any agent while chat is
not connected on this device: its chat is where **Start the conversation** is.

The recording goes from the browser to the dashboard, which passes it to the voice service with the agent's own token.
It is a **job**: `POST /api/v2/agents/<name>/voice?job=1` answers at once with a job id and the page asks `GET
/api/v2/agents/<name>/voice/<job>` until the words are ready. A long recording therefore does not hold one connection
open for minutes (a proxy may cut a quiet one), and if the page is reloaded meanwhile, the words are fetched again when
it comes back. Jobs are kept 30 minutes, only for the person who made them. Without `?job=1` the call waits and answers
with the words directly (the other screens use that).

Browsers only allow the microphone on an `https://` address (or `localhost`), so the button explains itself and does
nothing on a plain `http://` address.

A recording made by someone who has a voice print also teaches that print
([voice-prints.md](voice-prints.md#voice-notes-teach-it-too)).

## Household words

Speech-to-text writes a name it does not know as a word it does ("Zoé" as "Zoey"). **Settings › Household words** keeps
the names and what speech-to-text writes instead; anyone in the household can add, edit or remove one. Past eight
rows the list has a search box (so do the names known automatically). **Each household
has its own list** ([households.md](households.md#household-words)): the page is your household's (it says which when
there are several); whoever manages Logos, or another household's admin, chooses the household at the top. Someone in no
household (where there are households) has none. People's first names and the agents' own names (a single-word name, the
name the speaker wakes to) of the household are known by themselves. The page lists only what speech-to-text gets
wrong: such a name shows there once it has a "written as", added from the names known automatically.

- **Put right afterwards, everywhere:** every transcript, from the house speaker (`logos-stt`, also the wake words'
  second check) and from voice notes and dictation (`logos-voice`), has each "written as" replaced by its word: whole
  words only, any case, punctuation kept ("Zoey's" becomes "Zoé's", "Zoeylicious" stays). The word without its accents
  ("Zoe") is put right too. A real word you also mean ("rose") would be changed every time, so add only misspellings.
- **Listened for (Whisper only, the voice notes' fallback):** Whisper gets the words as `hotwords` before it starts, and
  then spells the names as written.
- **Not Parakeet's hotwords:** sherpa-onnx 2.0.1 does run Parakeet TDT with `modified_beam_search` and a hotwords file
  (tokens from `tokens.txt`), and at a score of 3 it fixes a name. But a slightly higher score, or five words instead of
  two, turns clean sentences into "..." or strings of digits. So the speaker and the voice notes use only the
  correction.
- **The agents** get one line on each turn (plugin `logos-household-words`): "Names here: Zoé (speech-to-text may write
  Zoey), …", for older messages and spellings nobody has added yet. It is added to the end of the person's message,
  inside "[Note from Logos, not from your person: … Do not mention it or reply to it. …]".

**Where the lists are.** On the Logos machine only, never in the repo. The first household's (and, with no households,
the one list) is `~/.config/logos/household-words.json` (owner-only); another household's is `household-words-<id>.json`
beside it. A household made later starts with only its people's and agents' names. The dashboard sends the lists on
within a minute of a change, with no container restarted:

| To | How | Which list |
| --- | --- | --- |
| `logos-stt` | its 127.0.0.1 door, `POST /words` with its token (the Wyoming side has no token behind it); kept in memory, sent again every minute | the speaker's household's ([households.md](households.md#the-speakers-household)) |
| `logos-voice` | `words.json` in its volume (owner-only), read again within seconds | the first household's at the top; with several households also `households` (each one's words and names) and `agents` (which household each agent is in), so a voice note is put right with its agent's household's words |
| each agent | `logos-words.json` in its home | its own household's (an agent in no household: none) |

Words learned from the speaker ([voice-prints.md](voice-prints.md#household-words-learned)) join the speaker's
household's list.

### Names known automatically

Logos already has many of the household's names, so speech-to-text gets them without anyone typing them in. The
dashboard (`gateway/household_words_api.py`, `gather`) works out a list every hour, and again when the household words
change:

- **People:** each word of everyone's display name (accounts and people added from the dashboard).
- **Agents:** their own single-word names, the names the speaker wakes to, the names in their wake phrases ("Hey Quill"
  gives Quill).
- **Birthdays and anniversaries:** whose birthday (the name the calendar service marked, or the title without "'s
  birthday"), and the names in an anniversary's title.
- **Places:** from the `LOCATION` of the events in the calendars each person may read (their own read-only key, as the
  Calendar screen; two months back and a year ahead), only words that look like names (a capital, then lower case, 4
  letters or more, not a common word): "12 Rue Lafayette, Kitchen Street" gives Lafayette. The title and notes of an
  ordinary event are never read for names.
- Not **Settings › Sites**: those are web addresses, never said aloud.

Each name once (any case), people first, then agents, birthdays, anniversaries and places (the most used first), **300
at most** after those left out. A name that is a household word, or one of their "written as", is not sent: **the
household words always win**.

**How it is used.** Parakeet (voice notes and the speaker) cannot be biased towards names, so a near miss is put right
afterwards (`household_words.fix_names`, after the household words' own correction), carefully, as a wrong name is worse
than a missed one. A word (or two or three side by side) is only changed when all of this holds:

1. it starts with a capital (Parakeet capitalises the names it hears; "leena" in lower case is left);
2. it is not a common English or French word (`gateway/common-words.txt.gz`: about 45,000 words, the 25,000 commonest of
   each language with names left out; English from FrequencyWords filtered by SCOWL's lower-case words, French from
   Lexique 3.83; CC BY-SA 4.0, see the file's header);
3. it is not part of a link or an address (`leena.com`, `@Leena`);
4. it is close to **exactly one** name: for a name of up to 7 letters, at most two letters off **and** sounding the same
   (a rough English/French sound key: "Leena" and "Lyna" for Lina, never "Mina", nor "Katrina" for Katrine); for a
   longer name, one letter off with the same first letter, or two and sounding the same ("Maximilian" for Maximilien).
   Names under 4 letters are never targets;
5. two words heard for one long name are joined ("Anne Lise" for Annelise).

A word already spelled as a name is left alone (only lost accents are put back: "Elodie" for Élodie). If the
common-words file is missing nothing is changed. **Whisper** (the fallback) gets the names as `hotwords` after the
household words, within its 300 characters.

The list is held in memory by the dashboard and `logos-stt` (sent with the words, `POST /words` `{"words", "names"}`),
and in `logos-voice`'s `words.json` beside the words; never in a log (the log says how many). **Settings › Household
words** has a row "Names known automatically" with how many; it opens the list (only the names from your own
household, if this Logos has several) where a name gets what speech-to-text writes for it (**Add what it writes**: the
name's own entry, or a new word for a name from a calendar) or is **left out** (and used again): kept as `exclude` in
that household's file.

### Fixing a word from the chat

Where the chat shows what speech-to-text heard (your voice message's transcript, the agent's 🎙️ echo of a voice note
when "Show what it heard" is on, what the house speaker heard), each word can be tapped. A small sheet asks how it is
written, with **Always** (the default) or **Just here**:

- **Always** adds the pair to Household words (`POST /api/v2/household-words/fix` `{heard, word}`: "heard" joins the
  word's "written as", the word is added if it is new, and "heard" leaves any other word that had it). Voice notes and
  the speaker write it that way from the next transcript (the list is sent at once). The chat's status line says so,
  with **Undo**. The sheet says where the fix is kept (Settings › Household words).
- **Just here** changes only the words on this screen until it is reloaded; nothing is sent and the agent is not asked
  again.

Under a voice message sent in the last ten minutes, one muted line says it can be done: "Tap a word to fix how it is
written". Once per browser (`logos.tip.fixword`): gone for good when a word is first tapped, or three days after it
first showed.

A message's actions (tap or click the message) also have **Fix a word**, to type a word or two that were heard. A
household word itself is never "heard as" another ("Sam" cannot become "Samuel").
