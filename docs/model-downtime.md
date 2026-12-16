# When the model server is offline, held or busy

Stories D1 and D2 (the **Model downtime** tab of the spec doc). All agents think with the local
model server (llama-swap) on the model PC. The PC is usually on, but the model server is
sometimes off while the PC is in other use, and two large
requests at once can fill its shared context. The brain stays local, so there is no cloud
fallback: agents wait, and nothing is lost. People see this as "the AI computer is off"
(docs/messages.md).

Since 11 Dec the same holds when the model is there but **not free** for an agent: held for a model test for
hours, its line too long, or simply too slow to answer in time. See "Busy, tested, or too slow" below: work that
could not get the model is parked and done later, whatever the reason.

## What happens

| Moment | What happens |
| --- | --- |
| The model server reloads, closes briefly, or its context is full | The model guard waits up to a minute and sends the request again. The reply is just slower. |
| Still offline after that minute | The person gets one line at once: "I can't answer right now: the AI computer is off. I'll reply here as soon as it's back on." Once the group chat has been told (next row), the household agent answers a group message meant for it (one that @mentions it or replies to it) with one short line instead: "Noted. I'll answer this when the AI computer is back on." That line replaces hermes's own failed-turn text ("temporarily unavailable ... add a backup provider ... Send it again"), which before 20 Nov arrived instead of it (`patch_failed_turn_notice` in the waitlist plugin). |
| Offline for over 2 minutes | The household agent tells the household group chat ("**The AI computer is off.** ..."); again when it is back on. |
| The model server is back | Each agent answers its waiting conversations by itself, oldest first, one at a time (within about 30 seconds). |
| A message waited over 12 hours | A short note instead of an answer: ask again if you still need it. |
| Scheduled jobs | The weekly digest runs again the same day; the nightly brain tidy before 09:00. The morning briefing has already sent its plain version at 07:15. |
| Noticeboard requests | Checked again every half hour until the agent has read them. |
| A request at the house speaker | Logos tries it itself first (timers, quick commands, lists, routines work without the model). What it cannot do would go to the agent: it looks whether the model can answer (`gateway/model_ready.py`: the guard's state and the AI computer's watcher). If not, **the speaker says nothing** and stops listening; its reply carries `"ring": "cannot"`: the ring flashes red once. While the model stays off the speakers' ring breathes faintly in red (after a minute off, never for a short reload; `gateway/speaker_ring.py`, docs/voice.md "The LED ring"); it needs integration 0.5.0 and the new firmware. The request is noted in the agent's chat as not done, with the reason; it is **not** kept and **not** answered later (docs/voice.md, "What handled a request") |
| Web chat (dashboard) | The message waits on the page (keep it open) and is sent by itself when the model server is back. The Logos logo shows it on every screen: grey while the AI computer is off. |

## Busy, tested, or too slow (11 Dec)

Until 11 Dec an agent's work survived one failure only: the AI computer being off. A request the model was merely
not free for waited until its caller gave up (the model gateway, after 15 minutes of silence; hermes asks a few
times more). Then a chat message ended as "Your request was not processed" and was never sent again, and a
scheduled job failed and was not run again until its next scheduled time. On the night of 10 to 11 Dec the
household's scheduled jobs were dropped this way after waiting over an hour behind a model test. Now:

| Why the model could not be had | What the guard does | A chat message | A scheduled job |
| --- | --- | --- | --- |
| The AI computer is off | 503 `model_server_off` after a minute | "I can't answer right now: the AI computer is off. I'll reply here as soon as it's back on." Parked, sent again when it is back. | Queued, run again the same day (the rules above). |
| The model is held for a model test ("Test now, on its own", docs/model-testing-ground.md) | 503 `model_busy`, reason `testing`, **at once**, with until when | "I can't answer right now: the model is being tested until 14:00. I'll answer when it's done." Parked, sent again when the test is done. | "⏸️ 'daily-question' is queued: the model is being tested. It will run as soon as the test is done today; nothing to do." Run again by the same rules. |
| The line is too long: it has waited 10 minutes for its turn | 503 `model_busy`, reason `line` | "I can't answer right now: the model is busy. I'll answer when it's free." Parked, sent again when the line is short. | "... is queued: the model is busy. It will run as soon as it's free today ..." Run again by the same rules. |
| It gave up waiting, or the model did not answer (the caller gave up first; the model hung) | nothing: no refusal reached anyone | hermes's own "Your request was not processed", then one line from the agent: "That took too long, so you got no answer. No need to send it again: I'll try once more when the model is free." Sent again **once**. | "... is queued: the model took too long. ..." Run again by the same rules, **once a day**. |
| The conversation was too long for the model, or the model got stuck repeating itself | (the guard cuts a loop; hermes shortens a conversation) | Never sent again by itself: it would fail again. The agent is told at its next turn, as before. | Not run again (nor a job Logos stopped for going round in circles or running out of steps). |

- **The guard's second refusal** (`gateway/model_guard.py`, `BUSY_CODE`): `{"error": {"code": "model_busy", "type":
  "model_busy_testing" | "model_busy_line", "reason": "testing" | "line", "until": <epoch or null>, "says": "14:00",
  "message": <the plain line>}}`, logged as `chat_busy` (a name of its own, as `chat_off` is).
  - During a hold a household request is refused **at once** instead of waiting in the line for hours; one that
    was already waiting when the hold began is refused then. A reply already being written finishes.
  - Outside a hold, a person's message or a scheduled job that has waited `LINE_BOUND` (10 minutes,
    `GUARD_LINE_BOUND`; time held is not counted) is refused rather than left to time out. Ten minutes because
    the model gateway gives a silent request 15: the refusal always arrives while the caller is still there,
    with five minutes to spare, and an ordinary wait behind one long reply (the longest lately: 3 to 6 minutes)
    is never refused.
  - `/guard/health` says when the model is free for parked work again: `busy` is `null`, or `{"reason":
    "testing", "until", "says"}` while a hold lasts, or `{"reason": "line", "waited_s"}` while something of the
    household's has waited 2 minutes or more (`LINE_FREE`). The waiting list and the rerun script send again only
    when the model server answers **and** `busy` is `null`.
- **Who is refused, and who still waits in the line.** Only an agent that can park: one whose instructions carry
  the mark `<!-- logos:parks -->`, which `scripts/logos-agent up` writes at the end of SOUL.md at the same moment
  it copies the plugin that understands the refusal (`agent_runtime.PARKS_MARK`; nothing else writes it). These
  still wait in the line exactly as before 11 Dec:
  - **an agent made before 11 Dec** (no mark). Its plugin declines an unknown 503, so hermes would take it for an
    overloaded provider, ask three more times and tell the person to "add a backup provider": worse than waiting;
  - **a sub-agent's request** (its failure would only fail one step of its parent's turn);
  - **a request that names no agent** (anything that reaches the guard without an agent's instructions);
  - the **model test's own requests** (never refused: the hold is theirs).
  The **house speaker** says nothing either way, and never keeps the request.
- **The waiting list** (`logos-waitlist`) treats the refusal exactly as off: final for the turn (no retries, no
  "add a backup provider"), one plain line in the chat, the conversation kept in `waitlist.json` with `why`
  (`testing`, `busy`; never text), asked of `/guard/health` every 30 seconds, re-sent oldest first one at a time,
  a note instead of an answer after 12 hours ("The model was busy when you sent your last message, more than 12
  hours ago, ..."), and the check that the re-sent turn got through. The **household agent**, once it has said the
  full line, answers each further message with one short line ("Noted. I'll answer this when the model test is
  done." / "... when the model is free."), as it does when the AI computer is off; it says the full line again
  for another test (another end time), or after half an hour for a long line.
- **A turn that gave up waiting** (the same plugin). A failed model call alone parks nothing: hermes asks again
  by itself and often gets its answer, and a call that succeeds forgets the failure. When no turn is running and
  the conversation's last row is hermes's failed-turn mark, written since that call, and its cause is "took too
  long" or "did not answer", the conversation is parked (`why: timeout`), the person gets the one line above, and
  it is re-sent once when the model is next free.
  - **No loops.** Never for a turn that failed because the conversation was too long or the model got stuck
    repeating itself. Once per message: `.waitlist_resent` keeps when each conversation was re-sent (times
    only), and a later timeout there is parked only if the person has written since (two or more of their
    messages after the re-send: the re-sent one is itself the first), and three times a day at most. A message
    parked for off or busy that times out when re-sent is not parked a second time either.
  - **No double answers.** Before the re-send the last row is looked at again: if it is no longer that failed
    turn (the person wrote again, or the agent has replied), nothing is sent (`answered since` in the log).
- **Scheduled jobs** (`rerun_after_outage.py`): a job whose last run failed for the refusal, or for a timeout
  waiting on the model (hermes's "timed out" / "timeout", or its "idle for 4210s (limit 1800s)"; never the job's
  own script timing out), is run again by the same rules as for off: the same day, the nightly tidy before 09:00,
  not the morning briefing or the noticeboard checks. A refused job is parked again each time it is refused; a
  job that **timed out** is run again once a day at most (a stamp `<job id> timeout <date>` in
  `.rerun_after_outage`), so one that times out every time is not run for ever.
- **The marks** that tell the reasons apart in a failure's text are in one place (`gateway/outage_rules.py`
  `MARKS`, `TIMEOUT`, `NOT_TIMEOUT`, `failure_reason`), with the same tuples in the agent's own files
  (`logos_parked.py`, `rerun_after_outage.py`, the plugin; a test holds them together). Each is named for what it
  is: `off`, `testing`, `busy`, `timeout`.
- **Web chat** (the old kind, straight to the agent): a message sent while the model is held is not handed to
  the agent at all; the page keeps it ("The model is being tested until 14:00. This message will be sent when
  it's done (keep this page open).") and sends it when `/api/v2/model` says the model is up, not held and not busy
  (`testing_until`, `busy`). A run that ends with the guard's refusal is kept the same way. Chats in Matrix (the
  ordinary ones) are the agent's own waiting list, so the chat's line "Being tested until 14:00. Messages will be
  answered after." is now true.
- **What each list says.** The Models page's "Kept for later" rows (not only while the AI computer is off: a model test, a long line or a
  timed-out turn park work too) say when each is tried: "when the
  AI computer is back", "when the model test is done", "when the model is free", "once more, when the model is
  free" (each item's `why`, sent by the agent only when it is not `off`). The Activity page says "the model was
  being tested" / "the model was busy" for a failed run and shows a parked one as Queued; the failure digest has
  a line for each; the week's figures count a refusal as "the model was busy or being tested", not as off.
- **A routine's agent step** (`gateway/routine_waits.py`, docs/routines.md). The last step of a routine may be the
  agent's. When it starts and the model is not free (held for a test, a long line, the AI computer off or on a game:
  `model_ready.check` and the guard's `busy`), the step itself is parked in `routine-waits.json`, not the phrase and
  not a chat turn: Logos's other steps are done at once, the answer says when the last one will be ("... does the
  last step when the model test is done, and puts the answer in the chat"), and the Routines page shows "Waits for
  the model". Every 30 seconds, while any waits, Logos asks again and hands the step to the agent once, in a
  conversation of its own, told when it began; the answer is posted in the chat. At most once: it is marked as
  being done before the agent is called, and one found so after a restart is closed as failed, not run again.
  Dropped with a line after 12 hours. Where nothing can be asked (the model is not Logos's local one, no answer
  from the guard in time) the step is handed over as before.
- **Not changed**: noticeboard checks still retry by themselves every half hour (and are listed with their
  reason); the house speaker still says nothing and never keeps the request; what is told to the group chat (only the
  AI computer going off and coming back; no notice for a model test).

## The parts

- **Model guard** (`gateway/model_guard.py`, container `logos-model-guard`, port 8094): sits in
  front of the model server.
  - It waits up to a minute for a model request (`GUARD_WAIT`), and resends on the server's
    "Context size has been exceeded".
  - After one full minute in vain, it answers "off" at once for the next 2 minutes, so hermes'
    own retries do not each wait another minute.
  - It watches each reply's thinking as it streams (F33). Thinking that goes round in circles
    compresses far better than real thinking, so when the newest 12,000 characters compress 8 times
    or more (`GUARD_LOOP_RATIO`; real replies stay under 5, loops score 27 or more) it drops the
    connection. hermes takes that as a dropped stream and asks again by itself, and the guard sends
    that same request on with a little more temperature (+0.3) so it does not loop the same way.
    Answers are not watched: hermes's own check covers them. Each chat log line has `loop_ratio`,
    and a cut logs `"status": "loop_cut"`.
  - Tool-call arguments are watched the same way, per tool call (13 Dec: a model wrote one line
    into a memory call for four minutes). Arguments are alike by nature, so the bar is higher: a cut
    needs a score of 50 or more over the newest 12,000 characters, or those characters being one
    piece repeated word for word at least 3 times. Files, emails and docs score 2 to 4, tables 5,
    JSON lists 9 to 11, objects identical but for an id about 35; one line written over and over
    scores over 100. Same retry, a little warmer; the log line adds `"loop_in": "tool_args"`.
  - `/guard/health` lists the replies streaming now (`live`: seconds, thinking and answer
    characters, loop score; numbers only). The chat's "is thinking" line reads it through
    `GET /api/v2/models/progress`: after a minute it shows the time since your message and how far
    the reply has got.
  - `GET /guard/health` tests the connection to the model server (for at most a second, so it answers
    inside the dashboard's 3 s limit) and says since when it is off.
- **`logos-waitlist`** (`infra/agent-plugins/logos-waitlist/`): a hermes plugin that `logos-agent
  up` copies into every agent's home and enables.
  - It tells hermes the guard's "off" is final for that turn (and its "busy", since 11 Dec).
  - It remembers the conversation in `/opt/data/waitlist.json` (session, time and, when it is not "off", why:
    never text).
  - It asks `/guard/health` every 30 seconds while anything waits, then re-sends each waiting
    conversation's last message with hermes' own `/retry`.
  - It checks that the re-sent turn was answered (the transcript's last row is not hermes's
    `failed_turn` mark). A model just loaded can loop in its thinking until hermes cuts it, so a
    re-sent turn that failed for any reason but the model being off again is sent once more.
    The log says `retried`, `retried twice`, `off again` or `failed: <why>`.
  - Its log is `/opt/data/logs/waitlist.log`.
- **`rerun-after-outage`** (`infra/agent-jobs/rerun_after_outage.py`): every 5 minutes, no
  model, in every agent. A scheduled job that failed because the model was off (or held, busy or too
  slow: see above) is queued and
  runs once when it is back, the same day (the nightly tidy only before 09:00). Not the morning
  briefing (its plain version went out) nor the noticeboard checks (they retry by themselves).
- **The chat notice for such a job** (`logos-waitlist`): one line, "⏸️ 'daily-question' is queued:
  the AI computer is off. It will run as soon as it's back on today", in place of hermes's
  "failed: the AI model service is overloaded ... add a backup provider" notice.
- **`model-watch`** (`infra/agent-jobs/model_watch.py`): every minute, no model, household
  agent only. It posts to the group chat on the two changes. The notice carries `org.logos.event` (`kind: ai`, `state: off|on`, `since`), put on by logos-fast-home.
- **`noticeboard_state.py`**: the half-hour retry stamp while a message is unread.
- **Sandbox rule `model_health`**: `GET /guard/health` only.

## One list of what is waiting

The agent does the work, Logos knows about it (9 Dec). Each kind of work still looks after its own second try,
exactly as above. What an agent has parked it **tells Logos**, and Logos keeps one stored list, shown on the Models
page under the live queue ("The model now", **Kept for later (n)** (work waits for a model that is busy or being tested as well as for an AI computer that is off)), as a count in the Model queue
widget and in the block's folded line.

```
 AGENT (each one)                                   LOGOS
 waitlist.json ─┐                                   POST /api/v2/agent-parked
 cron/jobs.json ─┼─ logos_parked.py ── its whole ──► parked_work.db ── in memory ──► Models page
 .rerun stamp  ─┘   (when it changed)   parked set   (replaces that agent's rows)    (asks every 2.5 s)
 still retries its own work                         retries nothing
```

- **A report is the agent's whole parked set**, never one event (`infra/agent-plugins/logos_parked.py`). Logos
  replaces that agent's rows with it in one transaction, so a lost report is put right by the next and nothing is
  reconciled. A report older than the one kept (`seq`) is dropped.
- **When one is sent**: when the set changed (the waiting list was written: changes within 2 seconds are one
  report; the five-minute rerun job looks too, which is how a failed job is noticed), and every 10 minutes while
  something is parked. **An agent with nothing parked and nothing changed sends nothing.** Its first report ever is
  sent even when empty, so Logos knows the agent reports. Sending takes at most 3 seconds on its own thread (or
  after the job script's work); a failure is swallowed and carried by the next.
- **What is sent and stored**, per item: its kind (`message`, `job`, `noticeboard`), an opaque key (a hash salted in
  the agent's own home: Logos cannot turn it back into a session), the platform's name or the job's name, when it
  was parked and until when it is tried. **Never** message text, a session id or a room id; a report carrying any
  other field is refused, not stored. At most 200 items and 32 KiB, 30 reports a minute per agent.
- **Where**: `~/.config/logos/parked_work.db` (`gateway/parked_work.py`), two small tables: `parked (agent, key, kind,
  label, since, until)` and `reporters (agent, seq, reported_at)`. The page's answer is a list in memory; the
  database is read again only after a report changed it.
- **A row**: whose agent, what ("a message in Matrix", the job's name, or "a noticeboard check"), since when, and
  when it is tried ("when the AI computer is back", for a job "today", for the nightly tidy "before 09:00"; a
  message past 12 hours gets a note instead of an answer; a noticeboard check "within 30 minutes, by itself").
  Messages first, then jobs, then noticeboard checks, the oldest first.
- **Noticeboard checks** are in the list now: the agent knows its last check could not run because the AI computer
  was off (the job's own last failure). It does not know which notices are unread, and does not say.
- **An agent not heard from** for half an hour while it has rows: its rows stay as last told, greyed, "not heard
  from this agent since 14:05". After a day they are dropped (an agent that was removed).
- **Who sees what**: whoever manages the models sees the rows; anyone else only how many of each kind
  (`GET /api/v2/models/queue`: `parked`, `parked_n`, `parked_kinds`, `parked_more`).
- **The rules are in one place** (`gateway/outage_rules.py`): 12 hours for a message, the same day for a job, the
  nightly tidy before 09:00, and the jobs never run again. Logos writes them into each agent's home
  (`outage_rules.json`) when the agent is made; the waiting list and the rerun script read that file. A job
  catching up on a later day is one line of that table (`days`); no value was changed by moving them.
- **An agent made before 9 Dec** has no reporter, no path and no rules file: it behaves exactly as before (its own
  constants), and Logos reads its files the way it did on 8 Dec (`gateway/waiting_work.py`: a short-lived helper
  container, no network, the home read-only), at most every five minutes, until the agent is made again
  (`scripts/logos-agent up <name>`) and reports once. Then that read never happens for it again.
- **Since 11 Dec** an item says why it is parked when that is not the AI computer being off (`why`: `testing`,
  `busy`, `timeout`; a column added to the stored list), and its row says when it is tried accordingly.
- **Not in it**: web chat (the message waits in the browser) and the house speaker (it says nothing and never keeps the request).
- **Not built**: one releaser. Each agent still watches for the model and re-sends by itself.
- **Sandbox rule `parked_work`**: `POST /api/v2/agent-parked` only, every agent.

## Limits

- A voice note sent while the model server is offline cannot be re-sent by `/retry` (hermes cannot
  rebuild an attachment); the agent's reply then asks for it again.
- The plugin starts watching on the first message or error after an agent starts. If an agent
  is re-created during an outage, its waiting list is kept and is answered after its next message.
- If the person sends the message again themselves after the model server is back but before the agent
  noticed (up to 30 seconds), it can be answered twice. (A message parked for a timeout is checked first, and is
  not sent again then; one parked for off or busy is sent as before.)
- A turn refused or timed out half-way (the model went away between two of its steps) is sent again from its
  start, as it always was when the AI computer went off mid-turn: a step it had already done can be done twice.
- A turn that gave up waiting is noticed at the watcher's next look (within 30 seconds of the turn ending), and
  only while the agent process that saw the failure still runs: an agent re-created in between does not park it
  (the agent is then told at its next turn, as before 11 Dec).
- The old web chat keeps a message only while its page is open.

## Checking

```shell
docker exec logos-model-guard python3 -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8094/guard/health').read().decode())"
docker logs logos-model-guard | tail          # "model server not answering", "answering again"
scripts/logos-agent exec alex -- sh -c 'cat /opt/data/waitlist.json; tail /opt/data/logs/waitlist.log'
```
