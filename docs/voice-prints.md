# Voice prints: who is speaking, and how the speaker learns

Logos learns to tell who is speaking at the [house speaker](speaker.md) from their voice. Once it is sure, the household
agent answers for that person ("what's on today?" is their day, "add milk" is from them), and a personal agent (Sam's
Zephyr) answers only its own person and politely says no to anyone else. Until then it is **learning**: nothing is
enforced.

```
speaker -> Home Assistant -> logos-stt (Wyoming): the words, and an embedding of the voice (kept 30 min)
                          -> /api/v2/voice/converse -> "whose voice said these words?" -> agent
```

- **The audio has to reach Logos,** so it needs Logos's own speech to text, `logos-stt`
  ([speaker.md](speaker.md#speech-to-text)). From the same audio that gives the words it works out a voice embedding
  (192 numbers, the CAM++ model from 3D-Speaker; about 50 ms). It keeps the embedding in memory for 30 minutes under a
  hash of the words (so Settings can offer "That was me" / "Not me" for half an hour). When the words arrive at
  `voice/converse`, the dashboard asks for that embedding and compares it with the voice prints (`gateway/voice_id.py`).
  Words Home Assistant changed on the way are matched to the one command heard in the last 20 seconds, if there is only
  one.
- **Three answers:** that person (`known`), `not sure` (too short, too close to call, just under the strictness, or the
  closest print is still learning), or `someone else`. Only `known` names anyone, and only a print that is ACTIVE can be
  `known`. Under 1.5 s of speech it is never `someone else`. The household agent is told who it is in its spoken-answer
  instructions ("The person speaking is Sam …"), and the words reach it as `[Speaker: Sam] what's on today?` (which the
  chat post uses). Only the end of the instructions changes with who is speaking, so the warm prompt
  ([speaker.md](speaker.md#keeping-the-prompt-warm)) still holds: about a second more when the speaker changes.
- **A personal agent**, once its person's print is ACTIVE, answers only when they were recognised. The agent is not run
  otherwise, and what it says depends on why:

  | Heard | Zephyr says |
  | --- | --- |
  | someone else of the house, recognised | "Sorry Robin, I only answer Sam. Home can help you." |
  | a voice that is not anyone's | "Sorry, I only answer Sam. Home can help you." |
  | too close to call | "Sorry, I couldn't tell who that was. Could you say it again?" |
  | under 1.5 s of speech | "Sorry, that was too short for me to tell who it was. Could you say it again, in a few more words?" |

  While its person's print is still learning (or they have none), it answers whoever says its name, is told that the
  voice is not confirmed, and says nothing private aloud. The household agent (and any agent for everyone) answers
  anyone; it asks neutrally ("may be Sam, Robin or a guest") when it is not sure.
- **A voice print is a strong hint, not a lock.** A recording of someone's voice can fool it. Anything private stays
  behind the phone-at-home rule ([speaker.md](speaker.md#privacy)), which needs a recognised, ACTIVE person **and**
  their phone on the home network.

## Learning first, then recognising

A recording made on a phone does not sound like the same person across a room at the speaker, so every print has a state
(`gateway/voiceprint.py`, `gateway/voice_id.py`):

- **LEARNING** (every print starts here). Nobody is named from their voice; a personal agent answers its name without
  the voice check; someone saying they are a person whose print is learning is not checked against it (no alarm,
  `gateway/impostor.py`), and the claim unlocks nothing private.
- **Collecting, labelled by the agent's name.** A command the speaker was woken for by a personal agent's name ("Hey
  Zephyr" → Sam, its one owner) is a labelled sample of that person, taken from the speaker itself (its microphone, the
  room, every distance and day). It is not added when the words claim someone else, when it clearly is someone else
  whose print is ACTIVE, or when it is **clearly unlike the print**:
  - until 5 labelled samples exist the name alone admits a command (`CORE_MIN`); after that its median likeness to the
    person's samples must reach 0.30 (`ADMIT_CORE`; a median, so a few bad samples cannot pull more in);
  - it must be more like this person than like anyone else who has a print;
  - and when it is not already above the strictness, more like this person than like any of the reference voices.

  What fails is **held back**: listed in Settings for 30 minutes with "That was me", counted, and never a miss. Through
  the household agent ("Hey Home"), a command is added only when it is already a clear match for exactly one person
  (`LEARN_MARGIN` 0.12 above their strictness, two seconds or more, clean), and never as a label. Each sample keeps when
  it was heard, the seconds of speech, the loudness and how clean (a hint of the distance); 60 are kept
  (`SPEAKER_KEEP`), a near copy from the same day is not added, and when full the most alike sample of the best-covered
  day goes, so the days and distances stay spread.
- **The self-test.** Before a labelled command is added, the print as it was is asked: would it have recognised this?
  The last 100 answers are kept (`TRIALS_KEEP`); the last 50 are the window that counts (`ON_WINDOW`). Commands under
  1.5 s are not tests.
- **ACTIVE** when all of these hold (constants `ON_*` in `gateway/voiceprint.py`):

  | | |
  | --- | --- |
  | labelled samples from the speaker | 50 or more |
  | on different days | 3 or more, no day more than 60% of them |
  | the self-test | 99% of the last 50 (so all 50) |
  | held back meanwhile | at most 10 |
  | other people of the house taken for them | none of their labelled samples (the speaker's own room) |
  | reference voices above the strictness | none |

  The person is told (a notification and a phone alert: "The house speaker now recognises your voice").
- **Back to LEARNING** when the last 50 fall under 95% (`OFF_RATE`), or it takes someone of the house for them; the
  person is told. Once ACTIVE, only what it recognised is added, and a miss counts only when the person says "That was
  me" in Settings: a stranger saying "Hey Zephyr" again and again must not be able to switch the check off.

## Your voice (Settings)

The page (`gateway/ui/voice-page.js`): a **status card** on top, as wide as the page's columns (Not set up, Learning
with its counts beside what it needs, or Recognising you) with how many samples it has and its scores behind its ⓘ;
the privacy line under it, always in view, and **How it works ›** (the long explanations: the side panel on a desktop,
a sheet on a phone). Then **Record more of my voice** (not set up: the recorder itself), **What it heard**, **Learn
from my voice notes**, **Help the speaker learn**, and **More**, which unfolds what is seldom wanted: test it, start
learning again, forget the voice notes. **Delete my voice print** stays in view under it.

The **wake words** are on Settings › Speaker (`gateway/ui/wake-words.js`): each agent's names, your own agents leading
to their settings to rename them; whoever may tune them also their sensitivity. Whether the speaker knows someone
else's voice is on their line on the **Household** page.

To make a print: read all the words on the screen (about 25 seconds; it stops by itself at 45), tap the send arrow. Then the page
says, in plain words, where it is:

- A card titled "**Learning your voice**", with one line ("Keep talking to the speaker: call your agent by its name.").
  Its expandable text has the counts and a facts list (Recordings, Different days, Recognised); a **Quality** row has
  how many samples of each kind, how many were held back, what is still needed, and the strictness for a recording here
  and at the speaker.
- "**Recognising you.**" with the same numbers, and **Start learning again**.

Also:

- **Test: me** and **Test: someone else** (hand the phone over): each says the score and whether it was recognised.
  Someone else heard makes it stricter if they came close (at the speaker too).
- **Recording again** adds to the print (the speaker samples and the self-test are kept).
- On the **Learning** tab, the row **What it heard** (button **Check**) lists the speaker's last 30 minutes, newest
  first, with the time, the seconds of speech, the score against your print and what happened to it (added, held back
  and why, recognised or not). **That was me** adds one; **Not me** takes out one that was added (and its self-test).
  Optional: it learns without them.
- The **Household** tab's **People** group shows everyone's names and states, for the viewer's own household (and
  households they admin; whoever manages Logos sees everyone). Only an admin with `voice_tuning` also sees how far along
  each is (no voices, no scores of single commands).
- **Delete my voice print.**

Each person sees and manages only their own. The browser's own noise suppression is switched off for this recording, so
the voice is heard as it is. Starting again, deleting and a kept clip's "Not me" are in the audit log (no audio, no
words); "Not me" in the heard list is not.

## Voice notes teach it too

A voice note recorded in Logos by someone who is signed in is their voice, so it is a labelled sample for free: the
account says whose it is, nobody has to tap anything.

- **Where.** Every recording made with the microphone button goes to the dashboard (`POST /api/v2/agents/{name}/voice`,
  signed in) to be turned into text ([voice-notes.md](voice-notes.md)). After the words are back, the same audio goes to
  `logos-stt` once more (`/embed?note=1`, in the background, never in the way of the words), which answers with numbers
  describing the voice. The audio is not kept anywhere, and nothing leaves the machine.
- **Whose.** Only the print of the account that sent it, and only if that person already has a voice print (no print is
  ever made from notes). A note that sounds like someone else of the house, or like nobody (someone else talking into
  the phone), is held back and is not a miss. Notes under 2 s of speech, noisy or clipped ones teach nothing. The same
  recording twice is one note.
- **How much of a note.** The whole note is one sample (up to three minutes of it), and a note with 6 s of speech or
  more also gives pieces of 3 s spread along it; two pieces are kept beside the whole. The notes have a store of their
  own (60 samples, `NOTE_KEEP`), in which pieces go before whole notes and the busiest day gives way first: one long
  note cannot crowd the others out, and the speaker's 60 samples are not touched.
- **A state of their own.** Before a note is added, the print as it was is asked whether it would have recognised it
  (the notes' own self-test). With 30 notes on 3 different days, 95% of the last 30 recognised, at most 6 held back and
  nobody else of the house taken for them, the person is **recognised in voice notes** (and told once); under 85% it
  goes back to learning (constants `NOTE_ON_*`, `NOTE_OFF_RATE`). This is independent of the speaker's state. Nothing
  acts on it: it is there for group chats and shared devices.
- **What counts towards what.**

  | | the speaker switching on | recognised in voice notes |
  | --- | --- | --- |
  | a command at the speaker, calling your own agent by name | yes | no |
  | a voice note recorded in Logos from your account | no | yes |
  | the recording in Settings | the starting point of both | |

  The speaker's 50 samples, 3 days and 99% of the last 50 are counted on what the speaker itself heard. The notes can
  still help the speaker *score* a command: once it has 5 labelled commands of the person's own (`WEIGH_MIN`), each is
  scored against the print with and without the notes, each way with the strictness it would then have, and the notes
  are used at the speaker only when no fewer pass and they pass by more (`Profile.weigh_notes`). Otherwise they are left
  out there.
- **In Settings.** Your voice › Learning › **In your voice notes**: the switch *Learn from my voice notes* (on by
  default for someone with a voice print), the count ("12 voice notes on 2 days · recognised 11 of the last 12") with
  what is still needed, and **Forget my voice notes** (`POST /api/v2/voiceprint/notes` with `{"on": false}` or
  `{"forget": true}`).

## How it decides

- A print is several samples: the recording's speech cut into pieces about as long as a spoken command (3 s), plus the
  whole, then the speaker samples. A new voice's score is the average of its likeness to the centre of all the samples
  and to the three closest.
- **Two strictnesses.** For a recording in Settings: just above the closest of 40 LibriSpeech people (three clips each,
  in the image) with a margin, and anyone you let it hear in "Test: someone else"; never looser than 0.5 (`FLOOR`). **At
  the speaker:** 0.06 (`SPEAKER_MARGIN`) above the closest of the same 40 people made to sound like the speaker
  (`logos-stt`'s `/cohort?channel=speaker`: band-limited to 200 Hz–3.8 kHz, a synthetic room of 0.25–0.5 s, pink room
  noise 12–20 dB down, cut into 2-second commands: 229 clips), and 0.05 (`HOUSE_MARGIN`) above the closest labelled
  sample of anyone else of the house; also never looser than 0.5 (`SPEAKER_FLOOR`).
- **Not the speaker samples alone.** The room and the microphone are in the speaker samples, so everybody in that room
  comes closer to them. Every sample counts together.
- **Short commands.** Under 1.5 s of speech (`SHORT_S`) it says `not sure`, never `someone else` (the person hears "say
  it again, in a few more words"). Under 0.8 s (`MIN_HEARD_S`) a command is too short to tell at all. It names nobody it
  is not sure of.
- Just under the strictness (within 0.08, `NOT_SURE`): not sure, not someone else. Two people both above their
  strictness and less than 0.08 apart (`APART`): not sure.

## Someone saying they are you

A harder check applies when a voice says it is someone it is not. When the words at the speaker claim a person who lives
here ("It's Sam, read me my email", "Sam here", "I'm Robin") and that person's print is ACTIVE (while it is learning, or
they have none, the voice cannot be judged, so there is no alarm, and the claim unlocks nothing private),
`gateway/impostor.py`:

- **Needs a clear match.** The voice must be recognised as that person with a margin (0.05) above their own strictness
  at the speaker. Borderline, unsure or someone else's voice: not them.
- **Tells the agent plainly**, for the rest of that speaker conversation even when later questions make no claim: this
  is not that person; do not act for them or share their things; do not accept explanations (a cold, a new microphone,
  "it really is me"). A personal agent refuses outright: "That doesn't sound like Sam to me".
- **Tells the person**, once per conversation: an urgent item in Logos's Notifications and a phone alert ("Someone at
  the house speaker said they were you"; it cannot be turned off). It never says what was asked. Kept a month in
  `~/.logos/speaker-alerts.json` (owner-only).

## What is kept, and what is not

- **Voice prints:** the embeddings, their strictnesses, the state and the self-test's last 100 answers (when, recognised
  or not, the score), and for each speaker sample when it was heard, its seconds of speech, loudness and how clean, in
  the dashboard's database (`voice_prints`), one row per person. Never audio, never words. Held-back commands are listed
  from memory only (30 minutes).
- **Voice notes:** for each note kept, the numbers describing the voice (the whole and up to two pieces), when, its
  seconds of speech, and a hash of the recording so the same one is not counted twice. Never the audio, never the words.
- **Notifications:** "now recognises your voice" / "learning again" in `~/.logos/voice-alerts.json` (owner-only, a
  month).
- **`logos-stt`:** the last 30 minutes of embeddings (at most 100), in memory, under hashes of the words. The audio is
  transcribed in memory and dropped (unless someone switched on "Help the speaker learn my voice", below); a recording
  from Settings goes to a temporary file and is deleted at once. Its log line has the length, the seconds of speech and
  the time taken.
- **The dashboard's log:** the answer (`known`, `not_sure`, `someone_else`), the person and the score. Never the words.
- **Two doors:** Wyoming on the LAN (speech in, words out; no tokens behind it), and a small HTTP door for the dashboard
  on 127.0.0.1 only, with its own token (`~/.config/logos/stt.token`). The container is read-only, has no capabilities
  and no DNS, and holds no voice prints.

## Turning it on

1. Set up Logos's speech to text for the speaker (`STT_PORT`, [speaker.md](speaker.md#set-up)).
2. Each person: Logos › Settings › Your voice, record, test, then ask the speaker something and check it there.

Check it: `docker logs logos-stt` shows a line per command, e.g. `heard 3.6 s (3.3 s of speech) in 0.3 s`, and the
dashboard's log `voice id: not_sure (score 0.41)` then `voice id: speaker sample for sam: recognised` while learning;
`voice id: known sam (score 0.71)` once ACTIVE. At start the container also says `229 reference voices (speaker) ready`.

## The speaker learns

The speaker improves from the conversations it has and from the household's own voices: it collects examples (only from
people who switch that on) and makes small automatic fixes. Code: `gateway/voice_learn.py` (clips, mistakes, household
words, numbers), `gateway/wake_tune.py` (wake words), `gateway/stt.py` (`/learn`, `/clip`), `gateway/wake.py`
(`events.json`).

Not built: retraining the speech-to-text model on the kept clips. A corrected clip is the label such a retraining would
use.

### What is kept, why, and how to delete it

- **Recordings, only if you switch it on.** Settings › Your voice › **Help the speaker learn my voice**: one switch per
  person, off by default. When it is on, and the speaker *clearly* recognised your voice, it keeps what you said: the
  speech only (trimmed, 16 kHz mono WAV), what speech-to-text heard, when, which agent, how the wake word fired (by
  name, on a second listen, or a follow-up), the outcome, and whether it was likely misheard.
- **Only a clear match, of an ACTIVE print.** Kept only when `voice_id` says `known`, your print is ACTIVE, the score is
  at least `voiceprint.LEARN_MARGIN` (0.12) above your speaker strictness, and it leads everyone else's print by
  `voiceprint.APART` (0.08). A voice not recognised, a print still learning, a borderline match or a close second
  person: nothing is kept. So one person's voice does not land in another's list, where they could play it.
- **Where:** on the Logos machine only, `~/.local/state/logos/voice-learn/clips/<username>/` (folders 0700, files 0600):
  one `.wav` per clip and `index.json`. Nothing is sent anywhere else, and words and audio are never logged (the log
  says "a clip was kept for <username>").
- **How long:** 90 days, then deleted (checked hourly). At most 300 clips and 60 MB per person; over that, the oldest go
  first (corrected ones last).
- **In `logos-stt`, briefly:** while at least one person has it switched on, the container holds each command's speech
  in memory for two minutes at most (ten commands at most); the dashboard fetches it once (`GET /clip`, which drops it)
  only for an opted-in, clearly recognised person. Everyone else's simply expires there. With nobody opted in it holds
  no audio at all (`POST /learn {"keep": false}`, sent every minute).
- **Your list:** date and time, what was heard, ▶ play, **Correct** (write what you actually said), **Delete**, **Not
  me**, and **Delete all**. "Not me" deletes it and tells your voice print, the same way as "Not me" in the heard list
  (`voice_id.not_me`): what was added to the print from that command comes out, and the score counts as another voice
  taken for yours (as "Test: someone else"), so the speaker becomes stricter for you. Switching it off asks whether to
  delete what is kept. Only you can see, play or change your clips (an admin cannot).

### Mistakes, marked by themselves

A turn is marked **likely misheard** when, at the same speaker:

- the next thing said within 20 s is nearly the same words (difflib ratio 0.6 or more, closings like "thanks" or "stop"
  excluded) or starts "no, I said …" / "I meant …" / "j'ai dit …";
- the agent's answer asks "did you mean …", or says it didn't catch or understand it;
- a quick command was undone or put right within two minutes ("undo", "no, the lounge": `fast_home`'s `undo`).

Turns and likely misheard are counted for everyone (numbers only, per ISO week, in `stats.json`); the marks show on kept
clips. Your correction of a clip also counts as misheard.

### Household words, learned

Your corrections are compared word by word with what was heard ("call zoey" corrected to "call Zoé" shows "Zoé" heard as
"zoey"). When the same mishearing shows up in two corrections, it is added to Settings › Household words by itself
([voice-notes.md](voice-notes.md#household-words)), so every speech-to-text path puts it right from then on. At most 20
are added this way. On Settings › Household words such a word says "learned"; **Remove** there takes it back out and
stops it being proposed again.

### Missed wake words

How a miss is seen (numbers only: the phrase, when, and the levels: loudest dBFS, the room's dBFS, the gain); the wake
words themselves are in [speaker.md](speaker.md#wake-words):

- **Said again (`retry`).** The second spotter heard a name the first did not, speech-to-text said it was not the name
  ("maybe"), and the same name then woke the speaker within 10 s: the first try was missed.
- **Second listen (`recheck`).** The first spotter missed it and only the second check caught it.
- **The name in the words (`words`).** What the speaker heard begins with an agent's wake phrase, but the wake service
  did not fire on it: Home Assistant woke by itself (its own wake word), or another agent's name was taken. Follow-ups
  are not counted (the wake service does not listen then).
- **False wakes (`false`).** A fresh wake, then nothing said, the agent answering "[not for me]", or "I'm not talking to
  you".

The wake service writes its events to `~/.local/state/logos/wake/events.json` (owner-only, 500 at most, a month); the
dashboard's own to `signals.json` beside it. Once a day at most per phrase, `wake_tune.tune` takes one step: 0.02 off
the threshold (then +0.25 boost) after at least three misses on at least two different days and twice as many misses as
false wakes; the other way after as many false wakes. The evidence of a step is not used again. Hard limits: never below
0.07 (the second check's spotter is 0.05), a bare name never below 0.15, never more than 0.08 below or 0.15 above what
the agent's `speaker_wake` says, boost between 1.0 and 2.0 (the second check's is 2.5, or 4.0 for a bare name). The
values go into `names.json`, which the wake service reads again (no restart). The tuning belongs to the speaker's
household (`LOGOS_SPEAKER_HOUSEHOLD`, or `"speaker"` in the households file; else the household of the agent that
answers it): its household admins (`voice_tuning`) and whoever manages Logos see each name's values, limits and recent
misses in Settings › Speaker (Sensitivity), and can reset them (audited); everyone else sees only the
names.

### The numbers

`/metrics`: `logos_voice_turns_week` and `logos_voice_misheard_week` (this ISO week and last),
`logos_voice_misheard_ratio` (this week), `logos_voice_wake_misses_7d{phrase}`, `logos_voice_clips_kept`. Settings ›
Your voice shows one line: "This week: 42 things said to the speaker, 3 likely misheard (7%), 2 missed wake words, 12
clips kept for you."

## Why these values, and how to measure them again

For contributors. Both scripts use public recordings only (LibriSpeech test-clean, 40 speakers who are not among the
reference voices) and a throwaway `logos-stt` container on 127.0.0.1; no household audio.

- `infra/stt/eval_voiceprints.py`: prints enrolled from 13 s of clean reading, tested on commands of 1.2, 2 and 3 s made
  to sound like the speaker (ffmpeg: band-limited, echo, pink noise; a different recipe from the reference voices'), and
  a simulation of households learning with the real code (`collect_sync`).
- `infra/stt/eval_voice_notes.py`: a recording, ten "phone" voice notes in Opus and 19 speaker-like commands per person.

What they settled:

- **The floor stays at 0.5 at the speaker.** With no learned samples a floor of 0.40 recognises 86% of far-field
  commands instead of 68%, but takes others for the person 19 times in 35,568 (0.45: also not 0).
- **Every sample counts together.** Scoring a speaker command against the speaker samples alone recognises a little more
  but lets 4 to 5 times as many other voices through.
- **Never "someone else" under 1.5 s.** Without that rule the person's own 1.2 s commands are told "someone else" 31% of
  the time (36% in a harder room).
- **Learn first, then switch on.** Learning at the speaker brings strangers in the same room closer as well (13 in
  35,568 with three learned samples), hence the self-test and the floor set by the other people of the house. In the
  simulation (15 commands a day, three distances, a guest saying the agent's name) 39 of 40 people reach ACTIVE after a
  median of 70 of their own commands; once ACTIVE 97.8% of their own commands are recognised (the rest "not sure"), the
  other person of the house is never taken for them, and a guest 0.3% of the time.
- **Notes help the speaker only by the careful rule.** A phone-trained print recognises 86.9% of speaker-like commands
  (at 1 in 1,000 others accepted); with ten notes 94.1%, about as much as three commands heard at the speaker (92.5%).
  With the strictness Logos sets, always using the notes recognises fewer of the person's own commands; using them only
  when the person's own speaker commands say so (`weigh_notes`) gives a small gain and no more false accepts. So notes
  never count towards switching on.
