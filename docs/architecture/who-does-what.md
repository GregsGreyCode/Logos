# Who does what: Logos, the agent, and the checks between them

For a household admin who wants to understand what answered a request, and to control it.

A request (said to the house speaker, or written in a chat) is handled in one of two ways:

- **Logos does it itself.** Fixed code, no AI model: a timer, the time, the volume, a quick command for
  the lights, a list, a routine. It takes a fraction of a second and does the same thing every time.
  It works with the AI computer off, and at the speaker with the agent stopped too (in a chat the
  message reaches Logos through the agent's own chat program, so the agent must be running). In labels
  this layer is called "Logos" ("Done by Logos"). It is not a character and has no voice of its own:
  at the speaker its lines are read in the voice of the agent that was called.
- **The agent does it.** Anything else goes to the agent that was called, which thinks with the local
  model on the AI computer (the model PC). It can work things out, use several tools and ask back,
  and it takes seconds. It needs its sandbox running and the model on.

Logos always tries first. Only what none of its fixed handlers recognise goes to the agent.

## What Logos does without the model

| What | Examples | Where it works | Module |
| --- | --- | --- | --- |
| Timers and alarms | "set a pasta timer for 8 minutes", "how long left?", "cancel the timer"; "stop", "OK", "thanks" while one rings | speaker, chat | `gateway/timers.py`, `gateway/timers_api.py` |
| The time and the date | "what time is it", "what day is it tomorrow" | speaker | `gateway/speaker_basics.py` |
| The speaker's volume and what it plays | "louder", "set the volume to 40", "pause", "next" | speaker | `gateway/speaker_basics.py` |
| "Stop", "never mind" with nothing ringing | stops what plays, or ends the turn without a word | speaker | `gateway/speaker_basics.py` |
| Routines that start with a phrase | "it's tea time": a timer, a wait, a line said, a scene, lights, an item on a list. A last step that asks the agent is the agent's | speaker, chat | `gateway/routines.py`, `gateway/routines_api.py` |
| Lists | "add milk to the shopping list", "what's on the list?" | speaker, chat | `gateway/quick_lists.py` |
| Quick commands for the lights | "kitchen lights off", "dim the lounge", "is the hall light on?" | speaker, chat | `gateway/fast_home.py`, `gateway/fast_home_api.py` |
| Scenes, by their name | a scene of the house, "Which room: …?" when two rooms have it | speaker, chat | `gateway/fast_home.py`, `gateway/fast_home_api.py` |
| The robot vacuum | "hoover the hallway", "stop the hoover", "is it done?" | speaker, chat | `gateway/quick_vacuum.py`, `gateway/fast_home_api.py` |
| Undo of a quick command | "undo", "no, the lounge", within two minutes | speaker, chat | `gateway/fast_home_api.py` |
| The yes or no to "Want me to remember “…”?" | makes the words a quick command, or does not | speaker, chat | `gateway/fast_home_api.py` |
| Saying the AI computer is off | one line, with the reason, in place of a wait | speaker | `gateway/model_ready.py`, `gateway/voice_converse.py` |

Only the whole request counts for these: "what time is my dentist appointment" is not "what time is
it", and goes to the agent.

Quick commands, lists and a routine's house steps go through the house service with **the called
agent's own token**, so Logos can do here exactly what that agent may do, and nothing more
(`gateway/fast_home_api.py`).

## What goes to the agent

Everything else: a question, a request in words no fixed handler knows (a scene called by a name the
quick commands do not recognise, for one), anything about the calendar, mail, the brain, the web, and
any correction Logos cannot work out by itself. Also the last step of a routine when it is an "ask the
agent" step.

The agent needs two things Logos does not: its sandbox running, and the model on. The model is off
when the AI computer is switched off, and while a game runs on it: its watcher stops the model server
when a game starts and starts it again once no game has run for two minutes
(`infra/gpu-pc/logos-gpu-watch.ps1`; [docs/llama-swap.md](../llama-swap.md),
[docs/model-pc.md](../model-pc.md), [docs/model-downtime.md](../model-downtime.md)).

## The checks on what an agent asks for

An agent's own good sense is never the only thing between a request and its effect. Each of these is
enforced by Logos or one of its services, not by the model.

| Check | What it does | More |
| --- | --- | --- |
| Permissions | Whoever manages Logos, or a household admin for their household, lowers what an agent may read and do, area by area (calendar, lights and scenes, lists, the speaker, email, web search, timers and more). The service for that area enforces it | [docs/permissions.md](../permissions.md), `gateway/permission_table.py` |
| The homelab gate | No agent can reach the home network. The one way to act on the homelab is a fixed menu, and every change on it needs the approval of whoever manages Logos | [docs/homelab-safety.md](../homelab-safety.md), `gateway/homelab_gate.py` |
| The sandbox's network policy | Each agent's sandbox reaches Logos's own services and nothing else. A site it tries that is not open becomes a question for its person: allow once, always, or deny | [docs/network-approvals.md](../network-approvals.md), `gateway/network_approvals.py` |
| The model guard | Stands in front of the model server: one reply at a time, the house speaker first; waits up to a minute when the server does not answer, then says plainly that the AI computer is off; cuts thinking that goes round in circles | [docs/model-downtime.md](../model-downtime.md), `gateway/model_guard.py` |
| Spend caps | An agent that uses the model gateway has a monthly budget for paid models; past it the gateway refuses until the month rolls over. Local model calls cost nothing | [docs/model-gateway.md](../model-gateway.md) |
| Secrets | Most of an agent's tokens reach it only as placeholders: it never holds the real value | [docs/secrets.md](../secrets.md) |

At the speaker Logos also checks what the agent is about to say (`gateway/voice_converse.py`):

- **Whose voice it is** (`gateway/voice_id.py`): a person's own agent answers only its people, and
  words that claim to be someone whose voice this clearly is not are refused (`gateway/impostor.py`).
- **Private things** are said aloud only while the speaker's own phone is home; otherwise the answer
  goes to the chat and the speaker says so (`gateway/speaker_privacy.py`, `gateway/presence.py`).
- **Never "done" when nothing was sent**: an answer that says a house action happened, when the turn
  made no such call, is not said (`gateway/claim_guard.py`).

## The order a spoken request is tried in

From `handle_converse` in `gateway/voice_converse.py`, top to bottom. The first step that takes the
request ends the turn.

1. **The speaker's token.** Only the Home Assistant integration can use this path.
2. **Nothing heard.** The turn ends and the microphone closes. (Woken by "stop" while a timer rings:
   the ringing stops.)
3. **Which agent.** The one whose name woke the speaker; a follow-up stays with it; otherwise the
   household agent (or the one `LOGOS_VOICE_AGENT` names).
4. **Speech without the wake word**, where the speaker wakes to the agents' names: answered only as the
   follow-up the last answer asked for (within 30 seconds, at most twice in a row). Anything else gets
   no answer and nothing is posted.
5. **A timer ringing**: "stop", "OK" or "thanks" stops it. *Logos.*
6. **The agent's definition is read.** An agent that does not exist: "I can't reach my agent right now."
7. **Who is speaking**, from their voice, when voice prints are set up.
8. **Timers and alarms.** *Logos.*
9. **The time, the date, the volume, what is playing, "never mind".** *Logos.*
10. **Permissions › Answers at the speaker.** Turned off for this agent: one fixed line, and nothing
    below happens. Steps 5, 8 and 9 are Logos's own and work for anyone.
11. **Voice checks.** Words claiming to be someone else; a personal agent asked by a voice that is not
    one of its people: refused in one line.
12. **Routines**: the request is exactly one of this agent's phrases. *Logos*, unless its last step
    asks the agent, in which case the turn goes on from step 14 with that step's request.
13. **Lists, then quick commands** (lights, scenes, the robot vacuum, undo, a yes or no to "Want me
    to remember …?"). *Logos.* When the words sounded like a light or scene command and nothing
    matched, that is counted, and the words are kept for Routines › Ready-made › Not understood.
14. **Is the agent running?** If not: "I can't reach my agent right now. Try again in a minute.", and
    a note in its chat.
15. **Can the model answer?** Logos asks the model guard and the AI computer's watcher
    (`gateway/model_ready.py`; a tenth of a second at most, the answer reused for five seconds). If it
    cannot, one line is said at once with the reason Logos knows:
    - "I couldn't do that myself, and the AI computer is busy with a game, so Home can't work it out
      right now."
    - "I couldn't do that myself, and the AI computer is off, so Home can't work it out right now."

    ("Home" is the called agent's name. In French when French was spoken.) The request is noted in
    the agent's chat as not done, with the same reason. It is **not** answered later: a spoken request
    is not queued. When Logos cannot tell, the turn goes on, and a model server that then turns out
    not to answer gets the same line.
16. **Handed to the agent.** With a short prompt and only the speaker's tools when the words are
    about the house, lists, timers, the weather or reading the calendar; with everything otherwise.
    After 1.8 seconds with nothing to say, "One moment." (where speaking sooner is on). After 45
    seconds: "That's taking me a while. I'll put the answer in our chat."
17. **The answer is checked** (private things, "done" with nothing sent, not meant for it) and said in
    the agent's voice.

## The order a chat message is tried in

A message in an agent's chat (the Logos chat, or any other Matrix app), from the agent's
`logos-fast-home` plugin (`infra/agent-plugins/logos-fast-home/`) and `handle_agent` in
`gateway/fast_home_api.py`:

1. **hermes, the agent's own program, checks who sent it.** Only then does the plugin see it.
2. **Short messages go to Logos first** (300 characters at most), with the agent's own token, before
   any model call. If Logos does not answer within four seconds, the message goes on to the agent.
3. **Timers.** *Logos.*
4. **Routines** that start with exactly these words. *Logos*, unless the last step asks the agent.
5. **Lists.** *Logos.*
6. **Quick commands**: a yes or no to "Want me to remember …?", an answer to "Which room?", undo, a
   remembered phrase, the robot vacuum, lights, scenes. *Logos.*
7. **The agent**, with the model. If the model server does not answer, the model guard waits up to a
   minute and then the agent says "I can't answer right now: the AI computer is off. I'll reply here
   as soon as it's back on." Unlike a spoken request, a chat message **waits and is answered** when
   the model is back ([docs/model-downtime.md](../model-downtime.md)).

The dashboard's own web chat (`/chat`, `gateway/http_api.py`) has no fast path: it checks that the model
server answers, says "The AI computer is off, so no one can answer right now. Your message will be
sent when it's back on." when it does not, and otherwise hands the message to the agent.

## Seeing what happened to a request

Every request that reaches Logos at the speaker, and every chat message the fast path looks at,
leaves a record (`gateway/request_record.py`): where it came from, which agent was called, what
handled it (Logos, the agent, nobody), each stage it went through, and how it ended, with a fixed
reason when it was not answered.

A record holds fixed words and numbers only. **Never** the words heard, the answer, a person's name,
a list item, or the name of a scene or a light: a scene the quick commands did not recognise is kept
as "none matched", not by its name. Records are kept 14 days, on the Logos machine, readable by Logos
only (`request-records.jsonl` beside the speaker's timings).

The stages, each only when it happened:

| Stage | What it says |
| --- | --- |
| Heard | Speech became words; how many seconds of speech, when Logos's own speech to text heard it. Also then: how long was listened to, whether that stopped at a pause or ran to Home Assistant's limit of about 15 s (worked out from the length: Home Assistant decides when to stop and does not say why) or was stopped by Logos itself because the request was whole (off by default; [voice.md](../voice.md), "Logos ends the listening itself"), and how much of the end was dropped before the words were made because it was quieter than the request or in another voice ([voice.md](../voice.md), "When a TV keeps the speaker listening") |
| Wake | By the agent's name, the speaker's button, a follow-up without the name, or "stop" while a timer rang |
| Logos | Which fixed handlers were tried, and which one took it, or that none matched |
| Agent | Handed over or not; whether the AI computer was on; whether "One moment." was said first; how many tools were used (a count, never which) |
| Answer | Said aloud, put in the chat, or nothing |

Where it is shown:

- **Activity** (an agent's pill › Activity). Each request is one line: "House speaker · Done by Logos
  (quick command) · 0.3 s", "House speaker · Answered by Home · 7 s", "House speaker · Not answered:
  the AI computer was busy with a game". Open one for its stages in order. A spoken request the agent
  took was already a "House speaker" row (from the agent's own records); it stays one row and gains
  these details. Who sees which row follows the rule Activity already had: an agent's people see its
  speaker rows; the household admin sees every agent's, as times, kinds and outcomes. A chat message
  Logos answered is shown on an agent that is one person's alone, and to the admin; on a shared agent
  it is not shown to the others, because the record keeps no name to say whose it was.
- **The chat.** What Logos did itself is marked "Done by Logos": a speaker exchange it handled ("Heard
  at the house speaker · done by Logos"), and its reply to a chat message. The agent's own replies are
  not marked.
- **Ask the agent.** "Why didn't that work?" The agent has a read-only tool, `recent_requests`, that
  gives it the last records for its own speaker and chats. It can say which way a request went and
  why; it cannot say what was said, because the record does not hold it.
- **For whoever manages Logos**: each speaker turn's `voice:` and `voice timing:` lines in the gateway
  log, and Settings › Metrics › House speaker speed ([docs/voice.md](../voice.md)).

### What failed and why

One request tells you about that request. To see what goes wrong most, Activity has a card, "What
failed and why": for yesterday, today or the last 7 days, what was not done or not answered,
counted by its reason and compared with the period before ("House speaker: 6 requests not answered
because the AI computer was busy with a game"). It is counted by Logos from these records, the
Activity page's runs and the routines' runs, with no AI model and no words. An agent can be asked
too ("what went wrong this week?"). Who sees which agent's failures follows the Activity page.
All of it: [docs/failure-digest.md](../failure-digest.md).

## Control: what an admin can change

- **Quick commands**: Routines › When you say (each command's phrases) and the end of Ready-made (what was
  heard and not understood); on or off per agent in Settings › Permissions. A phrase added there is Logos's
  from then on.
- **Routines**: an agent's Routines page ([docs/routines.md](../routines.md)).
- **What an agent may do**: Settings › Permissions ([docs/permissions.md](../permissions.md)), "Answers
  at the speaker" and "Quick commands" included.
- **The model**: the Models page ([docs/model-pc.md](../model-pc.md)).

## Not built

- Proposing a change to a rule or a quick command from what failed, testing it, and asking the
  owner to approve it. The count of what failed is built ([docs/failure-digest.md](../failure-digest.md));
  nothing acts on it.
- The speaker's light does not show which layer is answering.
- A spoken request made while the model is off is not answered when it comes back; it is only noted
  in the chat.
- Routines that start on something other than a phrase or a time, and connectors to other home
  services, are not part of this.
