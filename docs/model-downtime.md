# When the model server is offline

Stories D1 and D2 (the **Model downtime** tab of the spec doc). All agents think with the local
model server (llama-swap; LM Studio before 28 Nov) on the model PC. The PC is usually on, but the model server is
sometimes off while the PC is in other use, and two large
requests at once can fill its shared context. The brain stays local, so there is no cloud
fallback: agents wait, and nothing is lost. People see this as "the AI computer is off"
(docs/messages.md).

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
| A request at the house speaker | Logos tries it itself first (timers, quick commands, lists, routines work without the model). What it cannot do would go to the agent: it looks whether the model can answer (`gateway/model_ready.py`: the guard's state and the AI computer's watcher) and says one line at once, with the reason it knows: "... the AI computer is busy with a game, so Home can't work it out right now." or "... the AI computer is off, ...". The request is noted in the agent's chat as not done; it is **not** answered later (docs/voice.md, "What handled a request") |
| Web chat (dashboard) | The message waits on the page (keep it open) and is sent by itself when the model server is back. The Logos logo shows it on every screen: grey while the AI computer is off. |

## The parts

- **Model guard** (`gateway/model_guard.py`, container `logos-model-guard`, port 8094): sits in
  front of the model server.
  - It waits up to a minute for a model request (`GUARD_WAIT`), and resends on the server's
    "Context size has been exceeded" (LM Studio's wording).
  - After one full minute in vain, it answers "off" at once for the next 2 minutes, so hermes'
    own retries do not each wait another minute.
  - It watches each reply's thinking as it streams (F33). Thinking that goes round in circles
    compresses far better than real thinking, so when the newest 12,000 characters compress 8 times
    or more (`GUARD_LOOP_RATIO`; real replies stay under 5, loops score 27 or more) it drops the
    connection. hermes takes that as a dropped stream and asks again by itself, and the guard sends
    that same request on with a little more temperature (+0.3) so it does not loop the same way.
    Answers are not watched: hermes's own check covers them. Each chat log line has `loop_ratio`,
    and a cut logs `"status": "loop_cut"`.
  - `/guard/health` lists the replies streaming now (`live`: seconds, thinking and answer
    characters, loop score; numbers only). The chat's "is thinking" line reads it through
    `GET /api/v2/models/progress`: after a minute it shows the time since your message and how far
    the reply has got.
  - `GET /guard/health` tests the connection to the model server (for at most a second, so it answers
    inside the dashboard's 3 s limit) and says since when it is off.
- **`logos-waitlist`** (`infra/agent-plugins/logos-waitlist/`): a hermes plugin that `logos-agent
  up` copies into every agent's home and enables.
  - It tells hermes the guard's "off" is final for that turn.
  - It remembers the conversation in `/opt/data/waitlist.json` (session and time, never text).
  - It asks `/guard/health` every 30 seconds while anything waits, then re-sends each waiting
    conversation's last message with hermes' own `/retry`.
  - It checks that the re-sent turn was answered (the transcript's last row is not hermes's
    `failed_turn` mark). A model just loaded can loop in its thinking until hermes cuts it, so a
    re-sent turn that failed for any reason but the model being off again is sent once more.
    The log says `retried`, `retried twice`, `off again` or `failed: <why>`.
  - Its log is `/opt/data/logs/waitlist.log`.
- **`rerun-after-outage`** (`infra/agent-jobs/rerun_after_outage.py`): every 5 minutes, no
  model, in every agent. A scheduled job that failed because the model was off is queued and
  runs once when it is back, the same day (the nightly tidy only before 09:00). Not the morning
  briefing (its plain version went out) nor the noticeboard checks (they retry by themselves).
- **The chat notice for such a job** (`logos-waitlist`): one line, "⏸️ 'daily-question' is queued:
  the AI computer is off. It will run as soon as it's back on today", in place of hermes's
  "failed: the AI model service is overloaded ... add a backup provider" notice.
- **`model-watch`** (`infra/agent-jobs/model_watch.py`): every minute, no model, household
  agent only. It posts to the group chat on the two changes.
- **`noticeboard_state.py`**: the half-hour retry stamp while a message is unread.
- **Sandbox rule `model_health`**: `GET /guard/health` only.

## One list of what is waiting

The agent does the work, Logos knows about it (9 Dec). Each kind of work still looks after its own second try,
exactly as above. What an agent has parked it **tells Logos**, and Logos keeps one stored list, shown on the Models
page under the live queue ("The model now", **Waiting for the AI computer (n)**), as a count in the Model queue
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
- **Not in it**: web chat (the message waits in the browser) and the house speaker (answered at once, never kept).
- **Not built**: one releaser. Each agent still watches for the model and re-sends by itself.
- **Sandbox rule `parked_work`**: `POST /api/v2/agent-parked` only, every agent.

## Limits

- A voice note sent while the model server is offline cannot be re-sent by `/retry` (hermes cannot
  rebuild an attachment); the agent's reply then asks for it again.
- The plugin starts watching on the first message or error after an agent starts. If an agent
  is re-created during an outage, its waiting list is kept and is answered after its next message.
- If the person sends the message again themselves after the model server is back but before the agent
  noticed (up to 30 seconds), it can be answered twice.

## Checking

```shell
docker exec logos-model-guard python3 -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8094/guard/health').read().decode())"
docker logs logos-model-guard | tail          # "model server not answering", "answering again"
scripts/logos-agent exec alex -- sh -c 'cat /opt/data/waitlist.json; tail /opt/data/logs/waitlist.log'
```
