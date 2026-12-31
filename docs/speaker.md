# The house speaker

Say an agent's name to the speaker (a Home Assistant Voice PE: "Hey Zephyr", "Hey Home") and that agent answers out
loud, in its own voice. Many requests never need the agent: Logos does timers, the time, the volume, lights, scenes,
lists, routines and music itself, at once and without the model.

Related: voice notes and household words are in [voice-notes.md](voice-notes.md); telling who is speaking is in
[voice-prints.md](voice-prints.md); what Logos does itself and what goes to the agent, and in which order, is in
[architecture/who-does-what.md](architecture/who-does-what.md).

```
speaker --(audio, all the time)--> Home Assistant --(Wyoming)--> logos-wake: heard "Hey Zephyr" -> sam
speaker -> Home Assistant -> logos-stt (Wyoming): the words, and whose voice
                          -> POST /api/v2/voice/converse -> Logos itself, or the agent -> words
speaker <- Home Assistant <- logos-tts (Wyoming, Piper): the words, in that agent's voice
```

Home Assistant hands the words to the `logos` conversation agent, a small Home Assistant integration kept in its own
repository, [`logos-voice-pe`](https://github.com/GregsGreyCode/logos-voice-pe), with the speaker's firmware. It posts
them to `POST /api/v2/voice/converse` (`gateway/voice_converse.py`), which runs the agent that was called (the household
agent when no name was heard) and returns the words to speak.

- **Token:** made on first start in `~/.config/logos/voice-converse.token` (0600). Paste it into the integration when
  adding it in Home Assistant. The path accepts nothing else.
- **Spoken answers:** the agent is told the reply will be read aloud (a few short sentences); Markdown, links and emoji
  are taken out before speaking.
- **One conversation per speaker per day**, so follow-ups keep their context.
- **Follow-ups:** an answer that ends in a question makes the speaker listen again without the wake word.
- **Never a long wait:** after 45 seconds the speaker says the answer will be in the chat; the agent carries on and
  posts the answer there when it is ready.
- **The words are never logged:** only the agent, the device, the outcome and how long it took.
- A wake name at the start of the words is dropped before they reach the agent ("Hey Zephyr, what's on?" becomes "what's
  on?").

## Set-up

Three small containers on the Logos machine speak the Wyoming protocol to Home Assistant: the voices (`logos-tts`),
speech to text (`logos-stt`) and the wake words (`logos-wake`). They start with `scripts/logos-agent up household` (or
any agent whose definition has `speaker_voice:`), from one settings file, `~/.config/logos/speaker` (not in the repo).
Without the file the `up` says "speaker voices: off" and carries on. Settings › Speaker › Guide walks through the same
steps (what to buy, how it goes together); Settings › Speaker › Using the speaker, open to everyone, says how to use it
(what the ring shows, what to say, when it stays quiet, the button, privacy).

| Line in `~/.config/logos/speaker` | What it does |
| --- | --- |
| `TTS_BIND=192.0.2.20` | the Logos machine's LAN address (`0.0.0.0` for every address); turns the voices on |
| `TTS_PORT=10200` | optional, Wyoming's usual port for text to speech |
| `TTS_STREAMING=1` | optional, off by default: read an answer as it comes ([Speaking sooner](#speaking-sooner)) |
| `STT_PORT=10300` | turns Logos speech to text on (Wyoming's usual port). Without it Home Assistant keeps its own |
| `STT_TRIM=0` | optional: keep what follows a request; dropped by default ([a TV](#when-a-tv-keeps-the-speaker-listening)) |
| `STT_END=1`, `STT_LISTEN_MAX_S=10` | optional, off by default ([Logos ends the listening itself](#logos-ends-the-listening-itself)) |
| `WAKE_PORT=10400` | turns the wake words on; listens on `TTS_BIND` (or `WAKE_BIND`) |
| `WAKE_GAIN=1` | optional, off by default: raise quiet speech (up to 18 dB) before the spotter |
| `ANNOUNCE_ENTITY=assist_satellite.home_assistant_voice_xxxxxx_assist_satellite` | the speaker's "Assist satellite" entity: where announcements are said and timers ring by default |
| `TIMER_SPEAKERS=<device id>:assist_satellite.kitchen_xxxxxx, …` | optional: each speaker's own entity. The device id is the one the speaker sends (Home Assistant › Settings › Devices › the speaker: the end of the address) |
| `TIMER_SOUND=media-source://media_source/local/timer.mp3` | optional: your own alarm tone, from Home Assistant's `media` folder |
| `TIMER_RING=both` | optional: `both`, `tone` or `words` ([timers](#timers-and-alarms)) |
| `SPEAKER_PLAYERS=<device id>:media_player.x, …` | optional: the player whose volume and music a speaker controls |
| `SPEAKER_TVS=<device id>:media_player.living_room_tv, …` | optional: the TV beside a speaker ([overheard speech](#speech-that-is-not-for-the-agent)) |
| `SPEAKER_RING=off` | optional: no colours on the LED ring ([the ring](#the-led-ring)) |
| `QUIET_HOURS=22:00-08:00` | optional; `off` for none ([agents speak up](#agents-speak-up)) |

What the dashboard uses itself (the entities, the quiet hours) is read on each request; what a container uses applies on
the next `scripts/logos-agent up household`, which makes it again.

1. **On the Logos machine:** write the file and run `scripts/logos-agent up household`. The first time it builds the
   images (about ten minutes in all).
2. **In Home Assistant**, Settings › Devices & services › Add integration › **Wyoming Protocol**, three times: host =
   the Logos machine's address, ports 10200, 10300 and 10400. Each shows up as "logos".
3. **The pipeline** (Settings › Voice assistants › the speaker's): Text-to-speech **logos**, with
   `en_GB-northern_english_male-medium` as its voice (used for Home Assistant's own words); Speech-to-text **logos**;
   Streaming wake word engine **logos**, wake word "Any agent's name". Conversation agent: `logos`, from the
   integration. "Prefer handling commands locally" off, so every word reaches Logos (its fixed commands are as quick as
   Home Assistant's own).
4. **The speaker:** flash it with the `logos-voice-pe` firmware (that repository's README: building, flashing, going
   back). The official firmware always hears its wake word on the device and has no setting to change that; the Logos
   build is the official config, pinned, with the wake word moved to Home Assistant, plus the timer, Stop and ring
   pieces below. Until it is flashed the speaker keeps waking to its own wake word, and those requests go to the
   household agent.
5. **Each person:** Settings › Your voice ([voice-prints.md](voice-prints.md#your-voice-settings)), and their phone for
   the [privacy rule](#privacy).

What needs which version of the integration: Hold and Double press on the button 0.2.0; timers on the LED ring and
ringing on the speaker 0.3.0; the ring's colours and the integration's own speech to text entity 0.5.0.

Check it: an agent's settings › Voice › a language's voice › ▶ plays a sample (the dashboard asks `logos-tts` over Wyoming, like Home Assistant does).
`docker logs logos-tts` shows a line per answer (`en_GB-northern_english_male-medium for household: 42 characters in 0.3
s`), `docker logs logos-stt` a line per command (`heard 3.6 s (3.3 s of speech) in 0.3 s`), `docker logs logos-wake` the
names it listens for.

| Image | Built from | Size | Inside |
| --- | --- | --- | --- |
| `logos-tts:2` | `infra/tts/Dockerfile` | about 2.1 GB, most of it the voices | `python` slim (pinned by digest); `piper-tts` 1.8.0 (GPL-3.0, on its own in the container); `wyoming` 1.11.0; `onnxruntime` 1.32.0; `rhasspy/piper-voices` at a fixed revision: twelve English and three French medium models (UPMC has two speakers), fetched at build time only |
| `logos-stt:3` | `infra/stt/Dockerfile` | about 1.7 GB | `python` (pinned by digest); `sherpa-onnx` 2.0.1 (runs both models); Parakeet TDT 0.6B v3 int8 (fixed Hugging Face revision, SHA-256 pin per file, see [voice-notes.md](voice-notes.md#how-it-works); English, French and 23 other European languages); 3D-Speaker CAM++ zh_en common advanced (SHA-256 pin; voice embeddings); `av` 18.1.0, `numpy` 2.3.4; `wyoming` 1.11.0; LibriSpeech dev-clean (SHA-256 pin): 120 clips of 40 speakers, the reference voices |
| `logos-wake:1` | `infra/wake/Dockerfile` | 280 MB | `python` slim (pinned by digest); `sherpa-onnx` 2.0.1 (the keyword spotter, Apache-2.0); `sentencepiece` 0.2.2 (spells a name in the model's word pieces); `wyoming` 1.11.0; `sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01` (k2-fsa's release, SHA-256 checked) |

**What the containers can do.** Wyoming has no login, so anyone on the LAN who can reach the ports can make `logos-tts`
say something, send audio to `logos-stt` or stream to `logos-wake`; none of them can read or reach anything. Each is
read-only, with no capabilities and no DNS, and holds no tokens for the dashboard (`logos-tts`: 1 GB of memory at most;
`logos-wake`: one core and 512 MB at most, run as the Logos user so it can write `heard.json` in a folder only that user
owns). `logos-stt` also has a small HTTP door for the dashboard on 127.0.0.1 only, with its own token
(`~/.config/logos/stt.token`).

## What you can say

A request is tried by Logos first, in a fixed order
([who-does-what.md](architecture/who-does-what.md#the-order-a-spoken-request-is-tried-in)); what it does not do itself
goes to the agent. Each of these needs the whole request and nothing more (politeness and the agent's name aside), in
English or French:

| What | Where it is described |
| --- | --- |
| Timers and alarms | [below](#timers-and-alarms) |
| The time, the date, the volume, pause and next, "never mind" | below |
| Scenes and lists | below |
| Lights, switches, the robot vacuum | [house.md](house.md#quick-commands) |
| Routines started by a phrase | [routines.md](routines.md) |
| Music from your own Spotify ("play some jazz") | [music.md](music.md#what-you-can-say) |

### The time, the date, the volume and "never mind"

Answered by `gateway/speaker_basics.py`, for anyone at the speaker, before the voice checks, in a few milliseconds:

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

- **Only the whole request.** "What time is my dentist appointment", "what time is it in Tokyo", "what day is the bin
  collection", "turn the TV volume up", "stop the music in the kitchen", "next week", "annule mon rendez-vous" go to the
  agent.
- **The time and date** are the agent's time zone (its definition's `timezone`), in the language it answers in.
- **The volume** is the speaker that heard it: its `media_player` in Home Assistant. Logos takes it from
  `SPEAKER_PLAYERS` when set, else from the speaker's `assist_satellite` (`TIMER_SPEAKERS`, else `ANNOUNCE_ENTITY`) with
  the Voice PE's naming: `assist_satellite.<name>_assist_satellite` -> `media_player.<name>_media_player`. It uses
  Logos's own non-admin Home Assistant account, for fixed calls on that one entity: its state, `media_player.volume_set`
  and `media_player.volume_mute`. No speaker known: "I can't change this speaker's volume."; Home Assistant out of
  reach: "Sorry, the volume didn't change."
- **What the speaker plays** is the same `media_player`: `media_pause`, `media_play`, `media_stop`, `media_next_track`
  and `media_previous_track`, and only those its `supported_features` list. Where the speaker's own player has no next
  or previous (the queue is often another player's, for example the one a music server makes for that speaker), point
  `SPEAKER_PLAYERS` at the player that has it. Nothing playing: "Nothing is playing."; a player with no stop is paused
  instead.
- **Music from Spotify.** When the speaker that heard it plays nothing itself, "pause", "next" and "stop" are for the
  Spotify music a person of the household started, and "play some jazz" starts some: Logos does that itself too
  (`gateway/speaker_music.py`, [music.md](music.md)).
- **"Stop" with nothing to stop.** A ringing timer is stopped first; a "never mind" to "Want me to remember …?" is the
  quick commands' no. With something playing on that speaker "stop" stops it; otherwise the turn ends without a word.
- **Counted, never the words**: the log has the kind ("voice: basic_time (3 since start)"), and `/metrics` has
  `logos_voice_basics_total{kind="time"}` (time, date, tomorrow, volume_up, volume_down, volume_set, mute, unmute, stop,
  volume_unknown, volume_failed, music_pause, music_resume, music_next, music_previous, music_stop, music_nothing,
  music_cannot, music_unknown, music_failed).
- Nothing is posted in the agent's chat for these.

### Scenes and lists at once

Done by Logos without the model (a few milliseconds and one house call), for anyone at the speaker the agent answers,
after the voice checks (as the lights):

| To | Say (for example) | Answer |
|---|---|---|
| Set a scene | "turn on Relax", "activate the Relax scene", "set the living room to Relax", "Relax in the living room", "mets la scène Détente", "mets le salon en Détente" | "Done: Relax in the living room." |
| Add to a list | "add milk to the shopping list", "put bin bags on the list", "add eggs and butter to shopping", "ajoute du lait à la liste de courses" | "Added milk to the shopping list." |
| Take off a list | "remove eggs from the shopping list", "take eggs off the list", "cross eggs off the list", "enlève les œufs de la liste" | "Removed eggs from the shopping list." |
| Hear a list | "what's on the shopping list?", "read me the list", "qu'est-ce qu'il y a sur la liste ?" | "On the shopping list: milk, eggs and bread." (up to 8, then "and 4 more") |

- **Only the whole request**, and only the house's own scene names and lists: "turn on the TV", "add a dentist
  appointment to my calendar", "what's on tonight", "put the kettle on" go to the agent.
- **The same scene in several rooms** ("Relax" in the living room and the bedroom): a room said in the sentence decides;
  else the room of the speaker that heard it (its `assist_satellite`'s area in Home Assistant, from `TIMER_SPEAKERS`,
  else `ANNOUNCE_ENTITY`), else "Which room: bedroom or living room?" and the speaker listens for the answer (no wake
  word). "Both" does both, "never mind" neither.
- **Undo** ("undo", "put it back", "no", "no, the bedroom") within two minutes puts each light the scene changed back as
  it was (on or off, brightness, white or colour); a list change is undone too.
- **Lists**: which list, and when a personal list is used, is in [house.md](house.md#lists-at-once); scenes as quick
  commands in [house.md](house.md#scenes-as-quick-commands).
- **The chat**: the exchange is posted in the agent's chat afterwards, as a timer's (the question back is not; its
  answer is, with the request). Not a personal list's in a chat others read.
- **Counted, never the words**: the log has the kind ("quick: list_add (speaker, 3 since start)"), `/metrics` has
  `logos_quick_commands_total{kind,where}` (kinds: scene, scene_which, scene_none, scene_undo, list_add, list_remove,
  list_tick, list_read, list_which, list_none, list_unknown, list_undo; where: speaker or chat).

### How Logos understands other wordings

Three [speaker tests](#speaker-tests) let Logos do more requests itself instead of passing them to the agent. Each thing
done this way is said back plainly ("Done: balcony light on."), is in Activity › Just done with **Undo**, and its
request record says how it was understood (`sounds_like`, `meaning` or `learned_retry`). Undoing the same wording twice
leaves it to the agent from then on, as for every quick command.

- **Names by how they sound** (`names_by_sound`, `gateway/fast_home.py` `sound_key`). Only the name is compared, by a
  sound key: "balkony" is Balcony, "kitchin" is Kitchen, "Sovo" and "so ho" are the scene Soho. Never when two names
  sound the same, never for a name heard in fewer than 4 letters, never for action words.
- **Whole requests by meaning** (`meaning_match`, `gateway/meaning.py`). Tried only when the sentences Logos knows did
  not match: "make the kitchen as bright as it goes", "can I have the balcony light", "kill the lights in the lounge",
  "put Soho on in the living room". What to do must be in the words (on, off, a level); a light, room, switch or scene
  must be named; every other word that carries meaning must be one of these. Never a question, never "don't", "not",
  "leave" or "never", never a sentence about something else ("the kitchen was too bright yesterday", "turn the music on
  in the kitchen"), never two things at once or a time. Lights, scenes and switches only. Each named candidate is scored
  against the request and the best must be clearly ahead of the next (a threshold and a margin). Scored by the words, in
  under 1 ms; the Logos embedder (`logos-embed`) is used only with `LOGOS_MEANING_SCORER=embedder`.
- **Learn from a request said again** (`learn_from_retries`). When a request at a speaker went wrong (Logos did not do
  it and the agent made no light, switch or scene call that worked) and, within 25 s at the same speaker, a request
  Logos did at once followed, the first words become another wording of what was done: "Tunnel balcony" then "turn on
  balcony". Only when the two share a room, light, scene or switch name, or sound alike; never one word, fillers, a wake
  word, a question, a "not", "turn up" or "brighter", a time or a timer; never over a wording that already means
  something else, nor one Logos understands already. At most 30 are kept (the least used go first). They are in
  Routines, on the **When I say** card ("learned from a retry"), each with **Remove** on its command's page; Undo
  straight after also forgets it.

A turn that sounded like a quick command but was not matched is counted (never its words): in the log, and as
`logos_voice_quick_missed_total` on `/metrics`. Its words are kept only in the household's quick-commands library file,
for Routines › Ready-made, **Not understood** (how often, when; at most 50, 30 days; one tap makes it a phrase of a
command; [house.md](house.md#quick-commands)).

## Wake words

The speaker wakes to the agents' names and the name picks the agent. The names are not trained into anything: the
speaker streams what it hears to Home Assistant, Home Assistant streams it to `logos-wake`, and that listens for the
names with an open-vocabulary keyword spotter (sherpa-onnx). Change a name and the speaker wakes to the new one at once.

- **The names** come from the agents' definitions (`agents/examples/person.yaml` is the shipped example):

  ```yaml
  speaker_name: Zephyr                  # "Hey Zephyr" and "Zephyr"
  speaker_wake: [Hey Zephyr]            # optional: exactly these phrases ({Hey Zephyr: 0.1} sets a threshold)
  ```

  Without `speaker_wake`, a name gives "Hey <name>" (threshold 0.1) and the bare name (0.25, stricter: one word is
  easier to say by accident). A short name or an everyday word is better without the bare name: the household agent
  ships as `speaker_name: Home` with `speaker_wake: [Hey Home]`, as "home" alone wakes on ordinary speech. A higher
  threshold wakes less readily. A phrase two agents claim wakes neither. Accents are dropped ("Zoé" is "Zoe"). A name
  set in the agent's settings ("Name at the house speaker") becomes `speaker_wake: ["Hey <name>"]`.
- **The second check.** Beside the spotter runs a second, far more willing one (threshold 0.05 and boost 2.5). What only
  it hears is sent to Logos speech to text, and the request is answered only if the words have the name in them. The
  speaker wakes at once and the check runs alongside on the same audio (speaker test `wake_at_once`): `heard.json` marks
  such a wake `"how": "unconfirmed"` with a `wake` id, and the verdict goes in `confirm.json` beside it (whether it was
  the name, whether speech to text answered, how long it took; never the words). `voice/converse` waits for the verdict,
  at most 1.5 s: "not the name" is answered with silence, the agent is never asked, and the request's record says
  `not_the_name`. So **a false wake shows as a brief light and nothing answers.** With no verdict in time the request is
  answered. "Stop" heard this way stops a ringing timer only once the check says it was "stop".
- **Which names get it.** A phrase with a call ("Hey Zephyr") always has the second check. A bare name has it only when
  it is one word of five letters or more that is not a common English or French word ("Marlowe"; not "Juno" or "Home"),
  and then speech to text must have written the name itself, or the name cut short at its end or one sound off (speaker
  test `name_near_miss`). Because that is strict, the second spotter listens for such a bare name more willingly still
  (threshold 0.02 and boost 4.0). `names.json` marks such a name `"check": true`, and `docker logs logos-wake` lists it
  with ", second check".
- **Following a change.** The names go into `~/.local/state/logos/wake/names.json` on every `scripts/logos-agent up` and
  when the dashboard starts; `logos-wake` reads it again whenever it changes (no restart).
- **Which agent.** Each detection is noted in `heard.json` (agent and phrase, kept a minute). `voice/converse` takes the
  agent heard in the last 30 seconds, once (`gateway/wake_host.py` `agent_for`); a follow-up in the same Home Assistant
  conversation stays with it for ten minutes; a hold of the button counts as its agent's name; otherwise the household
  agent (or `LOGOS_VOICE_AGENT`). Wyoming does not say which speaker streamed the audio, so with two speakers spoken to
  within seconds of each other the second could get the first one's agent. A personal agent answering only its own
  person is the voice prints' work ([voice-prints.md](voice-prints.md)).
- **In Home Assistant** each name is its own wake word, plus "Any agent's name" (`logos_any`): choose that one in the
  pipeline and every name wakes it.
- **Who is listened for.** An agent whose "Answers at the speaker" is at No access in Settings › Permissions has its
  names taken out of `names.json`.
- **Tuned by itself.** Misses and false wakes move each phrase's threshold a little, within hard limits; Settings › Your
  voice › Wake words shows it ([voice-prints.md](voice-prints.md#missed-wake-words)).
- **Nothing is kept.** The audio goes through the model and is dropped. The log line has the phrase, the agent, how it
  was heard and how far into the stream, plus the sound levels, e.g. `heard 'Hey Zephyr' -> sam (spotter) at 7.31 s into
  the stream; <levels>`. Never sound or words.
- **The speaker's levels.** The Voice PE's audio chip cancels its own speaker, suppresses noise and levels the sound
  before the audio leaves the device, so speech already arrives as loud as it gets (about -5 to -10 dBFS at its loudest,
  the room at about -45 to -51). Logos's own gain is therefore off by default (`WAKE_GAIN=1` turns it on); the levels
  are measured and logged either way. A steady gain before everything else (`WAKE_FIXED_DB`, 0-36 dB, for a speaker that
  sends its unlevelled microphone) is read by the wake service, but only test mode's `fixed` sets it: the line in the
  speaker file is not passed to the container.

**Listening tests (test mode).** Settings › Speaker › Tests › Listening tests switches it on for 30 minutes (Stop ends
it early). While `test.json` in the wake state folder has a future `until`, no name wakes anything and each stretch of
sound (how long, how loud against the room, the words speech to text heard in it, which spotter heard which name or what
would have woken) is kept in the container's memory only, the last 200 at most, and listed on the page, newest first,
every 5 seconds. Only whoever may open that page sees it (`voice_tuning`), and the dashboard's log says only that test
mode went on or off. The page writes `test.json` (`{"until"}`, owner-only; a `gain` or `fixed` set there by hand is
kept) and reads the rows with `docker exec logos-wake python /app/wake.py --test-log` (a listener on 127.0.0.1 inside
the container, not published), which also works by hand. The rows are forgotten when test mode ends and when the
container restarts.

## Speech to text

`logos-stt` turns the speech into words with NVIDIA's Parakeet TDT 0.6B v3 (sherpa-onnx's int8 export), which writes
down English or French, whichever is spoken, without being told; from the same audio it works out whose voice it was
([voice-prints.md](voice-prints.md)). It holds about 950 MB loaded. The household words and the names Logos knows are
put right in every transcript ([voice-notes.md](voice-notes.md#household-words)).

- **Which language.** Home Assistant says "en" whatever was said (the pipeline stays English), so the words decide
  (`gateway/speech_lang.py`: a count of the commonest short words of each language, accents as a tie-break; English when
  unclear). `voice/converse` then tells the agent "They spoke French: reply in French.", and the speaker's own lines are
  in French too. Wake words stay the agents' names as written.
- **Speech with no words.** Speech to text sends `[unclear]` when it heard 0.8 s of speech or more and made no words of
  it, `[nothing heard]` otherwise. After a certain wake (the first spotter was sure, the second check said it was the
  name, or the button), Logos keeps a record (`unclear`, or `nothing_said`) and, with the test `unclear_sorry` on, says
  "Sorry, I didn't catch that." and listens once more. A wake the second check turned down stays silent and unrecorded.
- **Keeping unclear speech** (test `unclear_capture`, off; on for 2 hours at a time). Speech to text keeps each unclear
  request as a .wav with its measurements (seconds, speech, trim; never words) in the container's memory (`/tmp/clips`),
  and the wake service keeps each wake its second check turned down, with what speech to text heard in it, in its state
  folder (`clips/`). At most 20 each; deleted when the time is up, when it is turned off, or with Delete all. Each is a
  row under **Listening tests** on the Tests page, opening a sheet with Play and Delete. The audio is served to that
  page only (`GET /api/v2/speaker/tests/clips/<id>/audio`, `voice_tuning`), straight from where it is kept (the wake
  service's folder, or speech to text's door on 127.0.0.1: `/clips/list`, `/clips/audio`, `/clips/delete?id=`).

- **Recording every command** (test `record_commands`, off; on for 2 hours at a time). For comparing ways of telling voices
  apart (a TV, someone else talking) on the real speaker. Speech to text records each command whole, before anything is
  dropped, with the wake word's audio in front when there was some and the words heard; false wakes too, and whoever is speaking, so tell
  the people in the room. It holds them in the container's memory (`/tmp/recordings`, 20 and 10 minutes at most); the
  dashboard fetches them every minute into `~/.local/state/logos/speaker-recordings/` (owner-only) and the container
  drops them (`gateway/speaker_recordings.py`). Kept 7 days and 200 at most, or until deleted; turning the test off stops
  the recording and keeps what there is. They are played and deleted like the recordings above (the newest 20 are listed), and Delete all takes
  them all, or says so when speech to text did not answer. The logs have no words and no sound.

### A command said straight after the name

Home Assistant gives speech to text only the audio that comes after the wake word's detection, and the detection comes
about half a second after the name ends. A command said in one breath ("Zephyr, turn on the balcony") would lose its
first words. Logos fills the start in (speaker test `gap_free_start`, on):

1. `logos-wake` keeps each stream's last 10 s in memory (`gateway/wake.py` `Ring`). At a detection it sends the last 3 s
   before it, and whatever still arrives until Home Assistant hangs up (at most 1 s, sent 0.5 s after the wake at the
   latest), to `logos-stt` (a Wyoming event, `logos-wake-fill`). With a key: `logos-stt` faces the LAN, so a fill
   without the key both containers are given (`STT_FILL_KEY`, `WAKE_FILL_KEY`, made from the dashboard's speech-to-text
   token but not that token) is refused.
2. `logos-stt` holds it in memory (`gateway/stt.py` `Fills`), for the next request whose stream starts within 3 s after
   the wake (or 1 s before its stamp). Wyoming does not say which speaker a stream is from, so this is matched by time:
   two speakers woken within a second of each other could swap. Used once, dropped after 30 s, four held at most.
3. When that request ends, the last 2.5 s of the fill before the point where Home Assistant's stream starts in it go in
   front of the request. The point is found by cross-correlation of the stream's first 0.5 s with the fill (the same
   digital audio, so a real overlap scores about 1.0; a silent start cannot be lined up and is taken as following on):
   nothing is heard twice.
4. The words are made from the two together, **name and all**, and everything up to the end of the wake name is dropped
   from the words, by Parakeet's own token times: the last appearance of the name (from `names.json`: "Hey Zephyr" looks
   for "zephyr") that starts before Home Assistant's stream does, written as Parakeet may write it (near spellings; a
   name under 5 letters exactly). The punctuation after it goes and the first letter becomes a capital.
5. No name heard there: the words are made from Home Assistant's audio alone.

The name is heard and then dropped, not cut out of the audio, because Parakeet's times are in steps of 0.08 s and a cut
inside "Zephyrturn" leaves pieces of the name. The voice print and the speech measured are from the end of the name on.
The ring and the fill are in memory only; `docker logs` never has words or sound. The `heard` stage of the request's
record has `filled`: seconds of the command that Home Assistant had not sent (Activity: "+0.4 s from the wake"), and the
Tests page's row says how many requests had their start filled in and by how much on average.

### When a TV keeps the speaker listening

Home Assistant decides when you have finished speaking: it waits for silence, a full second of speech starts its count
again, and it gives up after about 15 seconds. A TV in the room is speech, so the words Logos gets can be the request
with the TV's words on the end, and every fixed command needs the whole sentence and nothing else. So `logos-stt`
(`gateway/stt.py`, `find_trim`; speaker test `stt_trim`, on) drops what came after the request before it makes the
words. It looks at loudness and voices, never at words:

1. It looks for a **pause** after the request: 0.6 s that is at least 20 dB under the request's loud level.
2. It drops what follows the pause only when that is clearly **not you going on**:
   - **quieter**: nothing after the pause comes back within 15 dB of the request, not even for 0.2 s; or
   - **another voice**: what follows is at least 3 dB quieter and the voice model (CAM++) scores it under 0.15 against
     the request. Both sides need 2 s of sound for this, so a short request is judged by loudness alone. At most two
     comparisons a request.
3. Otherwise the pause was yours, everything is kept, and the next pause is asked the same.
4. Nothing is dropped unless at least 2.5 s follow the pause: with no TV, Home Assistant stops about a second after your
   last word, and a soft last word must never be taken for the TV.

Wrongly cutting you off is worse than keeping TV words, so each value leans towards keeping (the constants `TRIM_…` in
`gateway/stt.py`, each with its reason). What it cannot fix: the wait (Home Assistant still decides when to stop
listening, so with a TV on the answer can take up to about 15 seconds to start; Logos never mutes or changes the TV),
and a TV about as loud as you (no pause and no difference to find; everything is kept).

#### While the TV is on

Logos reads whether the speaker's TV is on (`gateway/speaker_tv.py`, read only; which TV:
[below](#speech-that-is-not-for-the-agent)). Unknown, unreachable or not found counts as off, and then nothing here
applies. The speech to text is a separate process and hears a request first, so the dashboard reads the state every 4 s
and tells it (`POST /tv`, `gateway/stt_host.py` `send_tv`); what it was told is stale after 30 s. While the TV is on,
four things help, each a speaker test of its own, on by default:

| Switch | What it does |
| --- | --- |
| `tv_firm_trim` | When the cautious trim above keeps everything, the same questions are asked with looser values (`find_trim(firm=True)`): a pause is 14 dB under the request (not 20), the rest is dropped when its loudest 0.2 s is 12 dB under (not 15), with up to 3 voice comparisons. The 0.6 s pause and the 2.5 s that must follow are unchanged. The price: someone going on about 12 dB softer after a pause can lose those words. |
| `tv_opening_voice` | When neither trim cut, the first 2.5 s after the name are the reference and up to 4 later stretches of 2 s are compared with it (`opening_voice`). Two in a row that score under 0.15 are dropped, from the quietest moment of the first when that is a clear gap, else from its end. A request under about 2 s is never judged. It never says who is speaking. |
| `tv_front_command` | When no fixed handler takes the whole sentence, the longest leading stretch of words is offered to the same handlers in the same order (`gateway/speaker_front.py`); the first that is taken is done and the rest is taken for the TV. A stretch is offered only where the sound shows a boundary (`find_bounds`: the level falls at least 6 dB for 0.4 s or more, and what follows is at least 5 dB under the request and 3 words long; 6 words and 10 dB when it begins with a continuing word such as "and", "in", "when"), or, without sound evidence, where the stretch is a sentence of its own with at least 6 words after it. Never a stretch that ends on an article, a preposition, "and" or a number, and never one with a word that cancels, removes, clears, locks or undoes. At most 3 stretches are offered; in doubt the request goes to the agent. |
| `tv_tell_agent` | A turn that still reaches the agent gets one more rule beside "not for me" (`TV_ON_RULE`, `gateway/voice_converse.py`): what follows the request may be TV speech; act on the request at the start and ignore the rest. |

In the record: `tv: true` and `firm: true` or `why: opening_voice` on the `heard` stage; `front: true` with `dropped`
(words taken for the TV), or `front: false`, on the `logos` stage; `tv: true` on the `agent` stage. Numbers only. The
values were set on made-up sound, not on a real speaker beside a real TV: the Tests page's counts are how to judge them.

**In the record.** The `heard` stage has `listened` (seconds of audio Home Assistant sent), `stopped` (`pause`; `limit`
when it ran to 14.5 s or more, worked out from the length; `complete` when Logos ended the listening itself), `trimmed`
(seconds dropped) and `why` (`quieter`, `other_voice` or `opening_voice`). Activity shows it in the opened request: "Heard: 2.1 s of
speech. Listened 14.9 s, stopped at the limit; dropped the last 11.6 s (quieter than the request)". These are there only
when Logos's own speech to text heard the request and someone in the house has a voice print.

**Switching it off.** The test's switch, or `STT_TRIM=0` in the speaker file (which wins) and `scripts/logos-agent up
household`: the container says "what follows a request is kept (STT_TRIM=0)" as it starts.

### Speech that is not for the agent

After a false wake, or with the TV on, the microphone can catch long talk that is not a request. The speaker then says
nothing at all: the ring goes dark, nothing appears in the agent's chat, no phone alert. Anything Logos does itself is
done first, whatever its length, and a short request always reaches the agent. Speaker test `ignore_overheard`, on. Two
checks, for a request Logos did not handle itself:

1. **Length (Logos, before the agent).** The words left after the wake word and the trim are counted
   (`gateway/speaker_gate.py`). With the TV on, more than 35 (`WORDS_TV`) is not for the agent. With it off or not
   known, more than 80 (`WORDS_QUIET`). A voice recognised as someone who lives here gets half as much again
   (`KNOWN_FACTOR` 1.5: 52 and 120). The numbers are a judgement: a command or question is typically under 20 words, and
   wrongly ignoring a real question is worse than passing overheard talk to the agent. The record's reason is
   `too_long`.
2. **The agent's own word.** Every turn that does not follow a question tells the agent: if what was heard does not read
   as said to it (people talking, a TV, half a sentence), reply with exactly `[not for me]`. The token alone, ignoring
   case, spaces and a final full stop, is silence: no speech, the microphone closed. The reason is
   `agent_said_not_for_me`.

**The TV is only read.** Logos asks Home Assistant whether it is on, with its own non-admin account (a `GET` of its
state: kept 5 seconds, within one second at most, and only when the length lies between the two bounds). Not reachable
or not known counts as off. Which TV: `SPEAKER_TVS` in the speaker file; when not set, and the house has exactly one
speaker and Home Assistant shows exactly one `media_player` with `device_class: tv`, that one (looked up again every 10
minutes); otherwise there is none.

**Nothing is kept.** No post in the agent's chat, nothing in Routines › Not understood, no phone alert, no clip of the
voice. Only the request's record ("Not answered" with its reason in Activity, counted in the digest) and the wake word's
own false-wake count. For the agent's own `[not for me]` the heard words are still in the agent's speaker conversation,
because the turn happened; the length gate never reaches the agent. An answer that starts with `[` is never spoken early
when answers are streamed.

### Logos ends the listening itself

Off by default. With `STT_END=1` in the speaker file (or the speaker test `stt_end`; the file wins), the Logos
integration's own speech to text entity (0.5.0, with its "Let Logos end the listening" on, chosen as the voice
assistant's speech to text) sends the audio as it comes; at a pause of 0.4 s `logos-stt` sends the words so far (at most
three times a turn), the entity asks `POST /api/v2/voice/complete` (`gateway/voice_complete.py`, the speaker's token; it
answers only `{"complete": true|false}` and changes nothing), and on yes the listening stops there instead of waiting
for Home Assistant's silence or its 15 s limit. Only requests Logos does at once from the words alone count as whole (a
timer with its length, the time, the volume, a routine phrase, a light or one scene); never anything for the agent, a
list, or words that end as if more is coming. The risk is cutting off a longer request whose first part is whole ("set a
timer for five minutes … and thirty seconds"). `STT_LISTEN_MAX_S=10` (3 to 14) also stops the listening after that many
seconds whatever is heard. Any one switch off is the default behaviour.

### With a TV on, Logos ends the listening

Off by default (speaker test `tv_end`, "End listening early when a TV keeps it open"): it is the riskiest of the TV
changes. With it on, the listening ends about two seconds after your last word when only something much quieter has
followed, where Home Assistant would have gone on for up to 15 s. It needs the integration (0.6.0 or later) with its
speech to text entity chosen and "Let Logos end the listening" on; `STT_END` is not needed. All of these must hold, and
the listening goes on as usual if any one fails:

1. The switch is on and the speaker's TV is on (not known counts as off).
2. The request has ended by Logos's own measure: a pause of 0.4 s that is 20 dB under the request's loud level.
3. Since that pause began, everything has stayed at least 15 dB under the request for 2 s (`TV_END_QUIET_S`,
   `gateway/stt_tail.py`; the route refuses a figure under `TV_END_QUIET_MIN_S`, 1.9 s). Anything louder drops that
   pause, and the next one is looked for.
4. Logos agrees (`gateway/voice_tv_end.py`): the words so far are more than the name alone, no more than 35
   (`WORDS_TV`), and do not end as if more is coming. It answers yes or no, does nothing else, and never touches the TV.

The final words are made from the audio up to that pause alone, so the TV's talk is not in them. The integration waits
2 s for the answer (no answer is no), and the container asks at most three times a turn. The price: a 2 s pause in the
middle of a long question, with the TV audible, loses the rest. A TV less than 20 dB under you leaves no pause, so
nothing is asked. In the record: `stopped: tv_quiet`, `listened` and `trimmed` on the `heard` stage; `docker logs
logos-stt` says "ended here: quiet after the request". Not tried on a real speaker beside a real TV.

## Voices

Home Assistant's own text to speech has one voice per pipeline, but several agents answer through the same speaker. So
Logos reads the answers out itself: `logos-tts` runs Piper with twelve English and four French voices.

- **How it knows who is speaking.** Home Assistant asks only "say these words" (with its pipeline's voice). So
  `voice/converse` puts an invisible mark in front of every answer it hands back (`gateway/speaker_voice.py`,
  `tts.mark`): three zero-width characters between two invisible separators, which spell the voice. `logos-tts` reads
  the voice from the mark and takes the mark off before Piper reads the words, so nothing changes in what is heard.
- **Why a mark: Home Assistant's phrase cache.** Home Assistant keeps the audio of every phrase it has spoken, under a
  key made from the exact words (with the language, the pipeline's voice and the engine). Without the mark, one agent's
  "Done." would come back from that cache in another's voice. The mark names the voice, not the agent, so choosing
  another voice also gives new entries.
- **The fallback.** A hash of the words and the voice is also noted for two minutes, in a file `logos-tts` reads
  (`~/.local/state/logos/speaker/said.json`, hashes only), and the same words arriving without a mark are read in that
  voice.
- **Anything else** (Home Assistant's own announcements) is read in the voice the pipeline names.
- **Choosing the voice.** An agent's own settings page (Voice) has one row per language (English, French): its
  voice, with ▶ to hear a sample, or Off. For the household agent anyone in the household can change it. It applies from
  the next answer. The choice is kept in the dashboard's database (table `agent_voices`, beside the agents' colours);
  until someone chooses, the agent's definition decides:

  ```yaml
  speaker_voice: en_GB-northern_english_male-medium   # agents/household.yaml
  speaker_voice_fr: fr_FR-tom-medium                  # optional
  ```

  An agent without `speaker_voice` and without a choice speaks in the household agent's voice. Without a French choice:
  Tom for an agent with a man's voice and Siwis for a woman's (the four French voices are Siwis and Jessica, women; Tom
  and Pierre, men).
- **Languages.** A French answer is read by the agent's French voice. A language switched off for an agent (on its own
  settings page, in that language's voice sheet) is answered in the agent's main language instead (English, else the first one still on). **More languages**
  lists those speech to text understands but Logos has no voice for; adding one means adding a voice to the image.
- **The words are never logged:** the log line has the voice, the agent, the length and the time.
- **Cost:** a voice loads on first use (under a second) and is dropped after ten quiet minutes; at most two are kept
  loaded, about 300 MB together. A short answer takes under half a second.

## The agent's answer

What Logos does not do itself goes to the agent that was called. The model is checked first (`gateway/model_ready.py`:
the model guard's own state and what the AI computer's watcher last reported; at most a tenth of a second, reused for
five seconds). When the model cannot answer, **the speaker says nothing and stops listening**: the reply to Home
Assistant has no words, `"continue": false` and `"ring": "cannot"` (one red flash on the [ring](#the-led-ring)). The
request is noted in the agent's chat as not done and is never kept or answered later
([model-downtime.md](model-downtime.md)). An agent that cannot be reached is told aloud ("I can't reach my agent right
now."). An old file of kept requests (`speaker-kept.json`) is cleared at start.

### Thinking at the speaker

The model guard answers house-speaker requests without thinking (`model_guard.quick_for_speaker` sets `reasoning_effort:
"none"`). Chat turns are never touched. Each agent that speaks at the speaker has **Think before answering at the
speaker** in its settings (`speaker_think`):

- **Only when asked** (the default, `SPEAKER_THINK_DEFAULT` in `gateway/voice_converse.py`): no thinking, and the agent
  is asked for one or two sentences. Saying "think about it", "think it through", "take your time", "réfléchis bien" or
  "prends ton temps" makes that one turn think first.
- **Always**: every speaker turn thinks first. Slower, by seconds.

A thinking turn carries `voice_converse.THINK_RULE`, whose words (`model_guard.THINK_MARK`) tell the guard to leave that
request as hermes sent it. The setting is read on every turn, with no restart.

### A short prompt for house requests

The agent's whole instructions (soul, memory, skills and every tool, some 24,000 tokens) are a lot to read for "turn the
kitchen lights off", and without thinking the model picks the right tool far more reliably from a short prompt.

- **Which turns:** a speaker turn about the house (lights, scenes, switches and plugs, the robot vacuum, the shared
  lists), timers, the weather, or reading the calendar. Not a turn whose words plainly need more (mail, messages,
  reminders, notes, the brain, changing the calendar, birthdays, the web, energy, skills, asking another agent;
  `NEEDS_MORE` in `gateway/voice_converse.py`), not a request that names a page of the agent's brain, and not a turn
  that thinks.
- **A page of the brain:** a request with a word from the name of a page or folder under `topics/` or `projects/`
  ("the boilers" for `topics/boiler-service.md`; singular or plural) keeps the whole prompt, so the agent can read the page
  (`names_topic`). Dated names and everyday words (list, light, calendar, house …) name nothing, and a command stays
  short. The names come from the brain's listing and are kept 10 minutes (`topic_words_for`); only page names, never
  what a page says.
- **How:** Logos starts that turn's instructions with a short part of its own (who it is, the time, the house rules a
  speaker turn needs, what it can do here). The model guard (`short_for_speaker`) sees it and sends the model only that
  system text and the speaker's tools (`mcp_house_*`, the timers, undo, reading the calendar, the weather). hermes is
  unchanged: same session, same tools.
- **When it needs more:** the model answers exactly `[need more]` when the request needs a tool it does not have here.
  That answer is never said or posted; the same request goes again at once, in the same conversation, with the whole
  prompt and every tool.
- **When it says it cannot:** a short turn that called no tool and answers that it does not know, has no access or
  can only help with other things (`gives_up`) is handed over the same way, and that answer is not said. The second
  turn is told, after the person's words, to look in its brain and with its tools first. Said as they are: an answer
  that asks something back, one that says a thing is not set up, one to a request that names a light, a device or a
  room (the short turn has those tools), and a refusal about the house, which has
  [its own second try](#never-done-when-nothing-was-sent). The first answer still shows in the agent's chat, with a
  line after it that it was not said aloud. Spoken as it comes, only an answer whose first sentence gives up is
  caught.
- **Logged and counted:** the timing record has `short` or `handed_over`, the guard's log line `short`, and `/metrics`
  has `logos_voice_handed_over_total{agent}`. Never the words.
- **Off switch:** `LOGOS_SPEAKER_SHORT=off` in the dashboard's environment (default on).

### Never "done" when nothing was sent

A model that answers without thinking sometimes says a thing was done that it never did. Logos checks the one thing it
knows for certain: which tools the turn called (`gateway/claim_guard.py`).

- **What it looks for:** an answer that says the agent *just did, or is doing,* something in the house: the robot
  vacuum, lights, switches and plugs, a scene. English and French. A question, an offer ("Shall I…"), a refusal ("I
  can't…"), anything about later ("I'll…") and a report of how things are ("The robot is docked.") are left alone.
- **What counts as done:** a call, in that same turn, of a tool of that kind (`clean_rooms` or `vacuum_control`;
  `set_lights`, `set_switches`, `activate_scene`, or undoing a quick command). Lights, switches and scenes back one
  another. Looking (`vacuum_status`, `list_lights`) is not doing, but **a question answered from a look is a report**:
  when the request asks how things are ("Is the balcony light on?") and the turn called that kind's read tool
  (`list_lights`, `list_switches`, `list_scenes`, `vacuum_status`, `list_timers`), the answer is said as it is. A
  command, including a polite one with a question mark, still needs the doing tool. A call whose result says it was not
  done does not count; while a call is still running it counts.
- **What happens:** the turn is asked once more (below); if that fails too the speaker says "I couldn't do that just
  now. Try saying it again." and the mic closes. The agent's chat gets a second post under its own: what it answered,
  that it was not said aloud, and that no command went through.
- **When the evidence is missing** (the run's events ended early), the answer is said as it is and the log says so: a
  gap in the diagnostics never mutes the speaker.
- **Timers.** An answer that says a timer, an alarm or a reminder was set with no `set_timer` call (a reminder: or a
  scheduled job or calendar entry) is not said: Logos sets the timer itself from the person's words
  (`timers.parse_loose`) and says its own confirmation, or "I didn't set that timer. Say it again and I'll set it." when
  the words hold no length. An answer about what is left on a timer with no timer tool is replaced by the real timers'
  answer. The same in a chat (`op: timer_claim`). The record's reason is `claimed_no_tool`.
- **Logged and counted:** the kind (vacuum, light, switch, scene), never the words; the timing record has the outcome
  `unbacked`, and `/metrics` has `logos_voice_unbacked_total{agent, kind}`.
- **Off switch:** `LOGOS_SPEAKER_CLAIM_GUARD=off` in the dashboard's environment (default on).

It is deliberately narrow, so an unusual wording can still get through.

### Asked once more

At most one extra attempt per request, in this order:

1. A short-prompt turn that answered `[need more]` goes again with the whole prompt (not an extra attempt: nothing was
   answered).
2. **With thinking, in a fresh conversation** (`claim_guard`): the turn did not think and either claims a house action
   with no such call, or called no tool and says it cannot do something this agent has house tools for, or says "the
   house has no such thing" about a house request without looking (reason `denied_no_tool`; the second try is told to
   check with `list_lights`, `list_switches`, `list_scenes` first). The speaker says "Let me think." and the first
   answer is never said. Later turns go on from the new conversation. Only with at least 12 of the 45 seconds left. The
   timing record has `retried`; `/metrics` has `logos_voice_retried_total{agent, kind}`. Off switch:
   `LOGOS_SPEAKER_RETRY=off` (the check above stays).
3. **The firm second try** (speaker test `firm_second_try`, `gateway/misheard.py`), only when step 2 did not run: the
   words look like a house command, no house or timer tool that changes something went through, and the answer does not
   ask a question back. The same words go again in the same conversation with a firm note: the exact words heard, that
   they may be misheard, what went wrong, Logos's guesses, and the rule: do ONE thing or ask one short question. Only
   with at least 5 seconds left. The record's agent stage has `second_try` (`done`, `asked`, `answered`, `failed` or
   `slow`) and `second_s`.
4. **Still nothing:** the speaker says "Sorry, I couldn't do that. Did you mean the balcony light?" and keeps listening;
   a yes within a minute does the guess as a quick command. With no guess, "Sorry, I couldn't do that." alone (reason
   `not_done`). A question back from the agent is said and the speaker keeps listening.

**The agent knows it may have misheard** (speaker test `misheard_context`). Every spoken request handed to the agent
ends with a short note from Logos, in the person's turn (never in the instructions, so the system prompt stays cached),
in French for a French request: the words came from speech to text and may be misheard or cut off; the house's names
(rooms first, then scenes, switches and lights, 60 at most; `fast_home.house_names`); which tool does a light, room or
scene request, and that a timer is set only when one is asked for; and "Logos's closest guesses: …", up to 3 lights,
scenes or switches whose names are near the words heard (`meaning.near`). The plugins that quote the person's words drop
the note first (`logos_note.without_notes`).

### Speaking sooner

Off by default. Home Assistant waits for the conversation agent's whole answer before reading it out, unless the agent
streams. With `LOGOS_VOICE_STREAM=1` in the dashboard's environment, `TTS_STREAMING=1` in the speaker file and an
integration that asks with `"stream": true`, `voice/converse` answers with one line of JSON per piece
(`application/x-ndjson`: `{"type": "speech", "speech", "filler"?}`, then `{"type": "end", "speech", "conversation_id",
"agent", "continue"}`), `logos-tts` reads each sentence as soon as it is complete, and after 1.8 s with no words
(`FILLER_S`) the speaker says "One moment." ("Let me think." on a thinking turn). What Logos does itself still answers
with one JSON object. Turn the three on in that order: the integration, the voices, then Logos.

### Keeping the prompt warm

Every agent request at the speaker starts with the same tools and instructions, about 24,000 tokens, which the model
server takes tens of seconds to read afresh and almost nothing to reuse. So the model guard keeps the speaker's prompt
warm (`gateway/model_guard.py`, `Warmer`). It remembers the latest house-speaker request's system message and tools (in
memory only, never what was said) and every 15 minutes, once nothing has used the model for a minute, sends them again
with a one-character question and a one-token answer. It is a bare model call: no agent turn, nothing in any
conversation, and never a model load. A speaker request that arrives during a warm-up of its own prompt waits for it.
The voice instructions are added at the very end of the system message, so they do not disturb what is held.

- Each warm-up is a `"event": "warm"` line in `docker logs logos-model-guard` (`seconds`, and `cold: true` when the
  prompt had to be read afresh); `/guard/health` counts them under `warm`.
- On by default. `LOGOS_VOICE_WARM_EVERY` (seconds) changes the interval and `0` turns it off; it is read when the guard
  is made (`scripts/logos-models up`, and the deploy).
- A nightly check at 04:30 (`LOGOS_VOICE_PROBE_AT`) asks two fixed questions, to compare one day with another; it is not
  posted in the chat.

## In the chat

Every exchange at the speaker also shows in the agent's chat: its main Matrix room (`home_room`; for the household
agent, the room everyone in the household shares).

    🔊 Heard at the house speaker:
    > “What's on tomorrow?”

    The dentist at ten, then nothing until the evening.

- **The agent posts it**, through its own Matrix client, so it is end-to-end encrypted like its other replies (agent
  plugin `infra/agent-plugins/logos-speaker-chat`, run as the speaker turn finishes). The speaker turn runs through
  hermes's HTTP API, which cannot post in Matrix, and Logos cannot write into an encrypted room as the agent. When Logos
  recognised the voice it says who: "🔊 Sam at the house speaker:".
- **The full answer**, not the shortened one that was read out.
- **Answered out loud:** a notice (`m.notice`), which does not count as unread and which agents do not answer. **Too
  late for the speaker:** a normal message, so it is noticed. The message carries `org.logos.speaker` (`{heard, late}`);
  the Logos chat shows it with a microphone, "Heard at the house speaker" ("· answered here" when it came too late).
- **The chat conversation is told** (hermes's delivery mirror), so "what did I just ask the speaker?" can be answered in
  the chat. The speaker's own conversation stays separate: the chat is not read out to the room.
- Not posted: the nightly check, a turn with no answer, agents without a `home_room`, and what Logos answers from the
  clock or the volume. Nothing here is logged but that it was posted.
- The phone alert follows Settings › Notifications › At the house speaker.
- **When the agent could not take it** (the model off, the agent not reachable), the words are still put in the same
  room, with "At 14:02. Not done: the AI computer is off." (or "… is busy with a game.", "… could not be reached.").
  Logos hands the post to the agent's `logos-fast-home` plugin and the agent's own client sends it. While the agent is
  not running the post is **held** in `~/.config/logos/speaker-held.json` (readable by Logos only; at most 20 per agent,
  for at most a day) until the plugin asks again. Logos never sends one itself: it holds no keys for the room.

### Private requests go to your own chat

The household agent's exchanges go to the shared room. A request that was **private to the person asking** goes to
**their own chat with the household agent** instead. All of these must hold:

- **The speaker knows the voice for certain** (a recognised, ACTIVE voice print).
- **The turn was private to them**, judged by the tools called, never by the words (`gateway/speaker_privacy.py`,
  `Watch.personal`): any tool the [privacy rule](#privacy) treats as private, and the tools that act for the one person
  asking: their energy budget and calendar suggestions (`energy_load`, `energy_check`, `protect_rest`,
  `suggest_energy_rules`, `untagged_events`, `set_kind`, `propose_event`, the drafts) and reminders (hermes's
  `cronjob_manage`, or `cronjob`), and a household agent's `list_events` that returned events from people's own calendars. The lights, the shared lists, the household calendar, birthdays, timers, the time and the weather stay in
  the shared room.
- **Their switch is on**: Settings › Speaker › Private requests › "Private requests go to my chat with Home" (the
  `speaker_private` option; on unless they switch it off).
- **They have joined that chat.** Logos finds it (a room the agent shares with them alone) or has the agent make it
  (`matrix_host.direct_room`; they are invited): the first time they ask something private, or from Settings › Speaker
  (Make it). Until they have joined, their private requests still go to the shared room, and the page says so.

How: as the plugin posts, its question to Logos (`op: speaker_held`) answers `{held, room}`
(`gateway/speaker_private.py` `route`). The plugin posts there and marks the message `own: true` in `org.logos.speaker`.
If that room refuses the post, the shared room. The rooms are kept in `~/.logos/speaker-private-rooms.json` (owner-only;
room ids, never words). Limits: a household-wide reminder counts as the asker's; a private fact the model already knows
without calling a tool this turn is not seen.

## Timers and alarms

"Set a pasta timer for 8 minutes": Logos does it at once, without the model, and answers in a few fixed words ("Pasta
timer, 8 minutes, starting now."). The agent need not even be running. The words are matched by `gateway/timers.py`
(standard library only); the timers, the ringing and the rest are `gateway/timers_api.py`. Anything that is not
confidently a timer command ("remind me tomorrow", "the timer on the oven is broken", "set a timer" with no length) goes
to the agent untouched.

What it understands, in English and French, numbers in digits or words ("twenty-five", "quatre-vingt-dix"). It covers
every wording of Home Assistant's own local timer intents (`tests/unit/test_speaker_timers.py` lists them):

| To | Say (for example) |
|---|---|
| Set one | "set a timer for 10 minutes", "10 minute timer", "timer 90 seconds", "timer for one and a half hours", "set a timer for half an hour", "an hour and 20 minutes", "set a pasta timer for 8 minutes", "set a timer for 8 minutes for the pasta", "set a 5 minute timer called pasta", "set a timer named pizza for 10 minutes", "start a 3 minute egg timer", "mets un minuteur de 10 minutes", "minuteur pâtes 8 minutes", "mets un minuteur pâtes de 10 minutes", "lance un minuteur de 10 minutes appelé pâtes", "lance un minuteur d'une heure et demie pour le pain" |
| An alarm | "wake me at 7" (7 in the morning), "set an alarm for 6:30", "alarm for half past six", "réveille-moi à 7 heures", "mets une alarme à 6 h 30". A time with no am or pm is the next one on the clock, except "wake me", which is the morning. |
| How long | "how long left?", "how much time is left?", "how long is left on the pasta timer?", "how long until the pasta is done?", "what's the status of my timer?", "combien de temps reste-t-il ?", "état du minuteur" |
| Which | "what timers do I have?", "what alarms do I have?", "quels minuteurs ?" |
| Cancel | "cancel the timer", "cancel the pasta timer", "stop the 10 minute timer", "cancel all timers", "cancel my alarm", "annule le minuteur des pâtes", "annule tous les minuteurs" |
| Pause, resume | "pause the timer", "resume the pasta timer", "mets le minuteur en pause", "reprends le minuteur" |
| Add | "add 2 minutes", "add 2 minutes to the pasta timer", "2 more minutes", "increase the timer by 5 minutes", "ajoute 2 minutes" |
| Take off | "remove 2 minutes from the timer", "take 5 minutes off the pasta timer", "decrease the timer by 1 minute", "enlève 2 minutes au minuteur", "retire 2 minutes du minuteur". More than is left: it rings now. |
| Stop it ringing | "stop", "OK", "thanks", "stop the timer", "arrête", "c'est bon", or "Hey Home, stop" |

- **Which one?** Two timers and "cancel the timer": "The eggs one or the pasta one?", and the speaker listens for the
  answer without the wake word, within 40 seconds: "the pasta", "the ten minute one", "the first one", "both",
  "neither". Anything else drops the question and goes to the agent. The same in a chat.
- **"How long left?" and "add 2 minutes"** with no timer running are about something else: they go to the agent. With
  "timer" in them they are answered ("You have no timers running.").
- **Misheard "timer"** (`timers.MISHEARD`: time off, time of, time her, time a, time er, time mer, tie mer, timer's,
  timor, tymer, timmer) is a timer word only in a timer word's place: after a set verb and a length, or after a set verb
  before "for/of <length>". A set verb, a length and "for the <name>" ("start three minutes for the eggs") is a timer
  too.
- **Who and where.** Each timer keeps who set it (the voice recognised, the chat's person, or "someone at the speaker"),
  the speaker it was set at, and its household. Up to 20 at once per household. They are kept in `~/.logos/timers.json`
  (0600), so a dashboard restart loses none; one that ended while it was down rings as soon as it is back.

### On the LED ring, and ringing on the speaker

With the Logos firmware and integration 0.3.0 (`gateway/speaker_timers.py`):

- **The LED ring shows the timer.** The soonest running timer is drawn as the official firmware draws a Home Assistant
  timer (a segment that shrinks as the time runs out). Paused timers and alarms are not shown.
- **It rings on the speaker itself**: the speaker's own timer sound, repeated, the ring blinking, for up to five
  minutes. Its own "Stop" word, a press of its button, or its own wake word stop it on the speaker at once, and Logos is
  told (the **Stop** event's `ring_ended`), so the timer stops on every speaker and on the phone.
- **Which speakers: all of them.** Every house speaker Logos knows (`TIMER_SPEAKERS` and `ANNOUNCE_ENTITY`) shows the
  same timer and rings when it ends. Stopped on one speaker, a ring stops on all of them.
- **When it is sent**: a quarter of a second after each change, once a minute while a timer runs or rings, when the
  dashboard starts, and when the integration says Home Assistant has started or a speaker has come back (`POST
  /api/v2/voice/speakers`, the speaker's token). Between calls the speaker counts down by itself.
- **`TIMER_RING`**: `both` (the default) says which timer once ("Your pasta timer is done.", Home Assistant's chime
  first), then the speakers ring; `tone` rings at once without words; `words` does not ring on the speakers, and says it
  every 20 seconds.
- **Fallback.** A speaker without the firmware, Home Assistant without the integration 0.3.0, or Home Assistant out of
  reach: the timer is announced, as below. The log says how many speakers take Logos timers ("speaker timers: 1 of 1
  speaker take Logos timers"), never a name.

### Ringing by announcement

Without the speakers ringing by themselves, Logos asks Home Assistant to announce the timer on the speaker
(`assist_satellite.announce`): a sound first (`preannounce_media_id`: Home Assistant's chime, or `TIMER_SOUND`), then
"Your pasta timer is done." in the agent's voice, again every 20 seconds for up to five minutes, until it is stopped:

- at the speaker: "stop", "OK", "thanks", "stop the timer", "cancel it", "that's enough", in French too, or with the
  agent's name: anything made only of stop words stops it, never the model. **While a timer rings, "Stop" is a wake word
  of its own** (also "Stop it", "Okay stop", "Stop the timer", "Stop the alarm", "Cancel the timer"): Logos adds it to
  `names.json` and takes it away when nothing rings. Heard, it stops the timer at once (the ringing loop looks twice a
  second), and the speaker says "Timer stopped." An agent's name also stops the ringing (speaker test
  `name_stops_ring`); what was said after the name is answered as usual;
- during the announcement itself the speaker does not stream, so only its own "Stop" word and its button work then; with
  the Logos firmware's **Stop** event Logos is told and the timer stops;
- on Home (the Timers widget, Stop; [widgets.md](widgets.md)), or in Notifications: a ringing timer is under Needs you,
  with Stop and +1 min;
- it rings out by itself after five minutes.

It rings on the speaker it was set at when `TIMER_SPEAKERS` names it, else on `ANNOUNCE_ENTITY`. A timer set elsewhere
(a chat, an agent, Home) rings on the speaker only while its person's phone is home (`gateway/presence.py`), or when
Logos cannot tell. Quiet hours do not apply. Whoever set it gets a phone alert, once, when it starts ringing: Settings ›
Notifications › **Timers**. A tap on that alert stops the timer from the phone without opening Logos: the service
worker posts the alert's own word to `POST /api/v2/timers/{id}/stop-from-alert`, which takes it in place of the page's
CSRF token (the word is made for that ring, travels only inside the encrypted push, and stops only a timer the signed-in
person may stop on Home, their own or their household's, and only while it rings). If that cannot be done within a few
seconds, the tap opens Notifications, where its Stop button is. How each ringing timer ended is logged as counts only (the stop word heard by Logos or by
the speaker, words after the name, the button, Home or Notifications, an agent, or rang out).

### In the chat, and for agents

- **In the Logos chat**, "set a timer for 10 minutes" is answered by Logos the same way: the agent's `logos-fast-home`
  plugin sends each short message to Logos first (`op: try`). The agent's chat session is told, so "is my timer still
  going?" makes sense to it.
- **The agents' tools**: `set_timer` (`duration` in words or `seconds`, `label`, or `at` for an alarm, 24-hour),
  `list_timers` and `cancel_timer` (`label`, `id`, or `all`), in the same plugin. Every agent has them; `timers: false`
  in an agent's definition turns them off. At the speaker an agent sets a timer only when the request speaks of one
  (speaker test `timers_asked_only`). An agent with no household and no one person (the model tests' bench agent,
  an agent shared by two people outside a household) keeps its timers as its own: its list shows them and only it can
  cancel them (17 Dec: before, `set_timer` said done and `list_timers` never showed the timer). `set_timer` says done
  only once the timer is in the agent's own list; otherwise it cancels it and says no timer was set.
- **An agent at the speaker**: a timer it sets while it answers someone at the speaker counts as set at that speaker
  (`timers_api.speaking`), so it rings there whoever set it.

## The button

Settings › Speaker › **The speaker's button**, for the household (its admin changes it, everyone sees it):

- **Press**: stops what the speaker is doing (the speaker's own, fixed). A ringing Logos timer stops too.
- **Hold**: talk to the household's agent (the default), to another agent of the household that speaks at the speaker,
  or nothing. The speaker says "Yes?" in that agent's voice and listens; no name needed. Someone's own agent still
  answers only its people.
- **Double press**: nothing (the default), stop all timers (ringing or not), or one of the household's quick commands.

The speaker sends the presses to Home Assistant (the Voice PE's **Button press** event entity; the press and its "Stop"
word through the Logos firmware's **Stop** entity); the integration passes each to `POST /api/v2/voice/button` (the
speaker's token) and does what Logos answers: start a conversation, announce something, or nothing
(`gateway/speaker_button.py`; kept in `~/.logos/speaker-button/<household>.json`).

## The LED ring

With the integration 0.5.0 and the Logos firmware, the ring shows which agent you called, how it is going, and when
Logos cannot answer. The official looks for timers, volume, mute and the button are unchanged.

| When | The ring |
| --- | --- |
| After the wake word | The slow chase, in the agent's colour |
| Listening, thinking, replying | The same colour; listening follows your voice, thinking breathes (slower once it has taken a moment), replying glows softly |
| Listening again for an answer, no wake word | The lower half breathes |
| A voice Logos did not know | The reply is shown in white |
| The model cannot answer, nothing else to show | The whole ring breathes faintly in red |
| Logos asked and could not answer | One red flash, and the speaker says nothing |
| An error | Two soft red blinks |

**The colour is the one the agent already has** in Logos. An agent nobody gave a colour to keeps the speaker's own
colour; black counts as no colour.

What Logos sends, through the integration's `logos.speaker_ring` (`gateway/speaker_ring.py`):

1. **The map**: every name an agent answers to at the speaker and its colour, so the ring is coloured at the wake word,
   before any answer. A name two agents claim is left out.
2. **The colour**, to each house speaker: the colour of the agent that answers it by default.
3. **The model**: red while the model cannot answer, normal again when it can. Its state comes from the check of the AI
   computer that already runs every minute; the ring goes red only after it has been seen off for a minute, and back at
   the first look that finds it on.

When: when Logos starts; when an agent's colour changes (at once), or its name (within a minute); and when Home
Assistant starts or a speaker comes back (`POST /api/v2/voice/speakers`). Each answer from the speaker also carries
`"colour": [r, g, b]` and `"guest": true` when the voice was not recognised as anyone who lives here ("not sure" is not
a guest, and with no voice prints nothing is said).

`SPEAKER_RING=off` in the speaker file turns all of it off. With an older integration Logos says so once in its log and
asks again no sooner than every ten minutes; a speaker without the firmware answers `no_firmware`. The log says how many
speakers take the ring, never a name, a colour or a speaker's id.

## Versions

Settings › Speaker › **Versions** (the speaker's household's admins, and whoever manages Logos) lists each house speaker
with its firmware version, and the Logos integration's version in Home Assistant. A speaker with a firmware update
waiting shows "0.6.0 → 0.7.0" and "Update available", linked to that release's notes on GitHub; one being updated shows
"Updating…"; a speaker on the official firmware shows "Official firmware", one that does not answer "Not reachable".
Logos does not install the update: that is done in Home Assistant. With an integration older than 0.6.0 the group has one
row saying to update it; with no Home Assistant, or no speakers, there is no group.

Logos asks through the integration's read-only `logos.speaker_versions` (`gateway/speaker_versions.py`,
`GET /api/v2/voice/speaker-versions`), the only call made, for the same speakers the timers use. The answer is kept for
a minute; `?fresh=1` asks again. The page names speakers "Speaker 1", "Speaker 2" and sends no entity id to the browser.

## Agents speak up

An agent can say something out loud without being asked: a reminder that is due, or the morning briefing.

```
agent: say_on_speaker("Sam, time to call the plumber.")
  -> POST /api/v2/speaker/say (the dashboard: its checks)
  -> Home Assistant assist_satellite.announce (Logos's own non-admin account)
  -> logos-tts (the agent's voice, from the mark) -> speaker
```

- **The tool:** `say_on_speaker` (`text`, `private`, `person`, `chime`), from the agent plugin
  `infra/agent-plugins/logos-speaker-say`. Only agents that speak on the speaker have it (`speaker_voice` or
  `speaker_name` in the definition; `speaker_say: false` takes it away). The sandbox may reach one path for it, `POST
  /api/v2/speaker/say` (policy rule `speaker_say`), signed with the agent's own token. It needs `ANNOUNCE_ENTITY`.
- **When it is not said,** the tool's answer says why and tells the agent to put it in the chat instead
  (`gateway/speaker_say.py`):
  - **quiet hours:** 22:00 to 08:00 by default, in the agent's time zone (`QUIET_HOURS`);
  - **private, and that person's phone is not home** ([privacy](#privacy)). A personal agent's private things are its
    person's; the household agent has to say whose (`person`), else it is not said;
  - **long:** at most 240 characters, about 15 seconds;
  - **too often:** at most 4 an hour and 12 a day per agent, and never within a minute of the last announcement;
  - no speaker set for announcements, Home Assistant refusing, or the permission off in Settings › Permissions.
- **Always the chat as well.** The speaker is extra: the agent sends its usual message too (`souls/_shared/speaker.md`).
- **The morning briefing** can be spoken, in two short sentences after the written one: `briefing: {speaker: true}` in
  the agent's definition ([briefing.md](briefing.md)). It is private, so it is said only while the person's phone is
  home, and the default briefing time (07:00 on weekdays) is inside the default quiet hours: set
  `QUIET_HOURS=22:00-07:00` or a later briefing.
- **Logged:** the agent, the outcome (`spoken`, `quiet_hours`, `private_away`, `rate_limited`, ...) and the length.
  Never the words.

## Privacy

**Private things are said out loud only when your phone is home.** An agent says someone's private details (their own
email, personal calendar, messages, private notes) only while that person's phone is on the home network. Otherwise the
speaker says the details are in the chat, and the agent writes them there after a `Details:` line: only what comes
before that line is read out. Shared household things (the lists, the lights, the household calendar) are not private.

- **Whose phone:** `~/.config/logos/presence` (not in git), one `username=tracker` per line, for example
  `sam=device_tracker.sam_phone`. The tracker must say `home`.
- **The person** is the one the voice print recognised (so only once their print is ACTIVE). Nobody recognised, no
  tracker, a tracker that is not `home`, or Home Assistant not answering: away.
- Checked through Logos's own Home Assistant account, at most every 30 s per person (`gateway/presence.py`). Only "home"
  or "away" is logged.

**Enforced by Logos, not only asked of the model.** Logos watches the tools the agent calls during the speaker turn
(hermes's `tool.started` events) and holds the answer itself when one of them is private and private details may not be
said: the speaker says only "That's private, so I've put it in your chat." (the recognised person, at their own agent or
with their [own chat](#private-requests-go-to-your-own-chat)) or "That's private: it's in the chat." The log says only
`private_held`. What counts as private is one table, `gateway/speaker_privacy.py`:

| Private | Not private |
|---|---|
| Mail: every mail tool (`mcp_mail_*`), any agent | Lists, lights, timers, weather, the web, the noticeboard |
| A person's agent's calendar tools | The household agent's calendar tools, except by their result: its `list_events` leads with `people_events`, how many events it returned in full from people's own calendars, and is private when that is above 0 or missing |
| A person's agent's past chats (`session_search`; the household agent's too), kept files (`vault_search`) and brain files (`read_file` / `search_files` under `brain`) | Birthdays and anniversaries; the household agent's own files and brain |
| `list_calendars` whose result names a private calendar, any agent | `list_calendars` listing only the shared calendars and people's own |

A private event (the Private tick, [calendar.md](calendar.md#private-events)) is held on the same footing: it is in its person's own agent's `list_events`, which is private here, and no other agent gets more than a time block. Nothing is widened.

A calendar's name can itself be private, so Logos also reads each tool's result as it completes (`tool.completed`, the
first 500 characters): `list_calendars` starts its result with `"private_calendars": n`; when n is above 0 (or the count
is missing) the answer is held. The household agent's `list_events` is judged the same way: its result starts with
`"people_events": n`, how many events it returns in full from people's own calendars (not Household, Other, Birthdays,
Anniversaries, nor busy times). For a speaker turn the calendar service gives the household agent its people's calendars
as busy times (n is 0) unless the call says `people: "full"`, which the short prompt tells the model to use for "what is
<name> doing"; so "what's on today?" is spoken, and so is a day on which nobody has a personal event. A read in full that
returns a person's event is held, and so is a call whose result never arrives (a failed call): the hold starts at the
call and a completed result with no person's event clears it. `list_calendars` is judged the same way. Where a held household-agent answer goes: a recognised voice whose phone is away has it in their
own chat with the household agent (a room of that person and the agent alone) when they have that chat and the switch is
on; every other case, the household's shared room, which holds the household's people and the agent alone (Logos keeps
its members to the household's people). An unrecognised voice hears only "That's private: it's in the chat.", whichever
room it goes to.

A held answer is posted as a normal message that alerts the phone, starting "🔒 From the speaker (private, so not said
aloud):", with `held: true` in `org.logos.speaker`. What it cannot catch: a private fact the model already has without a
tool call in that turn (its memory, or an earlier answer in the same speaker conversation); for those the instruction is
all there is. A later speaker turn that calls no tool can repeat what an earlier one read (the same session); the
instruction not to is all there is for that, and a person's calendar entries are never written to the brain or said
through `say_on_speaker`.

Also: the words said are never logged by any of the services; someone claiming to be another person is checked against
that person's voice ([voice-prints.md](voice-prints.md#someone-saying-they-are-you)); and nothing of the voice is kept
unless a person switches on "Help the speaker learn my voice" ([voice-prints.md](voice-prints.md#the-speaker-learns)), or
an admin switches on a [speaker test](#speaker-tests) that keeps recordings (a recorded command stays 7 days at most).

## What handled a request, and how long it took

- **A record per request** (`gateway/request_record.py`; 14 days, in `request-records.jsonl`, readable by Logos only):
  what handled it (`logos`, `agent`, `nobody`), the stages it went through (`heard`, `wake`, `logos`, `agent`,
  `answer`), how it ended and, when it was not answered, a fixed reason (`model_off_game`, `model_off`, `agent_down`,
  `permission_off`, …). Fixed words and numbers only. It shows in the agent's Activity ("House speaker · Done by Logos
  (quick command) · 0.3 s"), as "done by Logos" in the chat, and through the agent's `recent_requests` tool. The whole
  picture is in [who-does-what.md](architecture/who-does-what.md#seeing-what-happened-to-a-request); what failed,
  counted over a day or a week, in [failure-digest.md](failure-digest.md).
- **Timings**, numbers only (`gateway/voice_timing.py`; 7 days in `~/.logos/voice-timings.jsonl`): the kind of answer
  (`model`, `quick`, `timer`, `basic`, `refused`, `down`, `off`), whether the model thought first, whether a filler was
  said, and

  | Stage | From → to |
  | --- | --- |
  | `wake_s` | the wake word heard or the button pressed → Logos has the words |
  | `stt_s` | Logos's own speech to text finished → Logos has the words (Home Assistant's hop) |
  | `speech_s` | how long the question was |
  | `first_s` | Logos has the words → the first words go back |
  | `answer_s` | Logos has the words → the whole answer goes back |

  Not known: when the person stopped talking, and how long the text to speech and playback took afterwards (Home
  Assistant does not pass its pipeline's timings on). `stt_s` and `speech_s` are only there when someone has a voice
  print. Where to see it: Settings › Speaker › Tests › House speaker speed (whoever manages Logos), each turn's `voice timing:`
  line in the gateway log, `/metrics` (`logos_voice_e2e_seconds{path,stage,thinking}`, a histogram of the last 7 days)
  and `GET /api/v2/voice/timings?days=7`.

## Speaker tests

Each change to how the speaker wakes, hears, understands and answers is behind a switch in **Settings › Speaker ›
Tests**, for whoever manages Logos and the speaker's household admins (the `voice_tuning` capability). The registry is
`gateway/speaker_tests.py`.

| Group | Switch (id) | Default | Where |
| --- | --- | --- | --- |
| Waking | Wake at once on a maybe (`wake_at_once`): off, the second check runs before the wake | on | wake |
| Waking | A cut-off name still wakes it (`name_near_miss`) | on | wake |
| Waking | Wake sound (Home Assistant's own `switch.<speaker>_wake_sound`, read and set there) | as set in HA | Home Assistant |
| Waking | Its name stops a ringing timer (`name_stops_ring`) | on | Logos |
| Waking | Listens again 0.1 s after an answer (the firmware's; shown, not a switch) | on | firmware |
| Hearing | Hear a command said straight after the name (`gap_free_start`) | on | wake, speech to text |
| Hearing | Drop what follows the request (`stt_trim`); `STT_TRIM` in the speaker file wins | on | speech to text |
| Hearing | End listening at a whole request (`stt_end`); `STT_END` in the speaker file wins | off | speech to text |
| Hearing | Drop the TV more firmly while it is on (`tv_firm_trim`) | on | speech to text |
| Hearing | Keep the voice that said the name (`tv_opening_voice`), TV on only | on | speech to text |
| Hearing | End listening early when a TV keeps it open (`tv_end`) | off | speech to text, Logos |
| Hearing | Say when speech had no words (`unclear_sorry`) | on | Logos |
| Hearing | Keep unclear speech for 2 hours (`unclear_capture`, timed) | off | speech to text, wake |
| Hearing | Record every command for 2 hours (`record_commands`, timed) | off | speech to text |
| Understanding | One unclear word before on or off is "turn" (`turn_guess`): "Sun on the balcony" | on | Logos |
| Understanding | A cut-off room or light name (`clipped_names`): "Turn off Balk." | on | Logos |
| Understanding | Polite wordings are quick commands (`polite_commands`) | on | Logos |
| Understanding | A garbled start before a timer (`timer_garbled_start`): "It's not a one minute timer" | on | Logos |
| Understanding | Logos answers the time and date (`time_and_date`): "Time?", and the day and time on every agent turn | on | Logos, agents |
| Understanding | Overheard speech is not answered (`ignore_overheard`) | on | Logos |
| Understanding | A filler on its own is not answered (`fillers_silent`), unless the last answer asked something | on | Logos |
| Understanding | Learn from a request said again (`learn_from_retries`) | on | Logos |
| Understanding | Names by how they sound (`names_by_sound`) | on | Logos |
| Understanding | Whole requests by meaning (`meaning_match`) | on | Logos |
| Understanding | Voice notes may be misheard (`voice_note_context`) | on | agents |
| Understanding | A command at the front of the sentence (`tv_front_command`), TV on only | on | Logos, speech to text |
| Understanding | A request that names a brain page gets every tool (`brain_topics_full`) | on | Logos |
| Answering | Every tool after "I don't have access" (`no_access_full`) | on | Logos |
| Answering | Routines change only when asked (`routines_asked_only`) | on | Logos |
| Answering | Timers start only when asked (`timers_asked_only`) | on | Logos |
| Answering | An answer of only details says it is in the chat (`details_in_chat`) | on | Logos |
| Answering | Ask again after "no such device" (`denied_ask_again`) | on | Logos |
| Answering | … also after other tools (`denied_after_other_tools`): only tools that changed nothing, none of the house's | on | Logos |
| Answering | A question answered from a reading is believed (`question_read_backed`) | on | Logos |
| Answering | A failed timer tool backs no claim (`failed_tool_no_claim`) | on | Logos, agents |
| Answering | The agent knows it may have misheard (`misheard_context`) | on | Logos |
| Answering | A command that did nothing is tried once more (`firm_second_try`) | on | Logos |
| Answering | The agent is told the TV is on (`tv_tell_agent`), TV on only | on | Logos |

**Where the switches go.** One file, `~/.config/logos/speaker-tests.json` (owner-only), holds only what was changed; it
is read again whenever it changes, so a flip applies at once. The wake word service gets its own copy in its state
folder (`tests.json`, read again every 3 s). The speech-to-text container gets its switches with the household words
(`POST /words`, every minute and at once on a flip). Each agent gets `logos-tests.json` in its home, read by the
`logos-turn-time`, `logos-fast-home` and `logos-voice-tag` plugins on every turn.

**What is measured.** Every speaker request's record keeps the ids of the switches that were on (`tests`). The page
counts, per switch and for the last 7 days, the requests made with it on and with it off, and the share that *worked
first time*: done or answered, and no other request from the same speaker within 30 s (a follow-up the answer asked for
is not one). "Didn't catch that", a failure and a request not answered count as not first time; a false wake, words
without the wake word and a filler alone are not counted. Numbers only, no judgement. To see whether a switch helps,
turn it off for a few days and compare.

## Speeds worth knowing

- **What Logos does itself** (timers, the time, the volume, lights, scenes, lists): a few milliseconds, plus one call to
  Home Assistant where the house is touched.
- **Speech to text:** about 0.3 s from the end of speech to the words for a command of about 4.5 s, as quick as Home
  Assistant's own Whisper add-on with the same model. Filling in a command's start adds about 0.1 s; the TV check under
  2 ms for loudness and 50 to 90 ms per voice comparison.
- **The wake word:** the detection arrives about 0.4 to 0.55 s after the end of the name (it lands on the spotter's 0.32
  s steps). While listening the service uses about a tenth of one core at most and about 100 MB.
- **The agent, without thinking:** under a second to the first word once the prompt is warm; a turn with a tool call
  takes a few seconds; with thinking, ten seconds or more. Reading the whole prompt afresh takes tens of seconds, which
  the warm-up pays while nobody waits. The exact figures depend on the model and the machine: Settings › Speaker › House
  speaker speed shows this install's.
- **The voices:** a short answer in under half a second.

To measure again: `scripts/wake-bench.py` in `logos-voice-pe` plays voices through the Wyoming protocol as Home
Assistant speaks it (hits per phrase clean, in noise and quiet; false wakes on ordinary speech; latency); the nightly
check's two fixed questions give a comparable agent timing each day; and the TV trim's constants were set on the image's
120 reference clips made to sound like the speaker (`stt.speaker_like`), not on a real speaker, which levels its sound
and so narrows the difference in loudness the trim looks for. On those clips it reliably drops only a second voice that
arrives about 20 dB quieter than the request, one in three at 10 to 15 dB, and nothing of a single speaker's whole
sentence.
