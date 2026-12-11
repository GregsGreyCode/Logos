# What failed and why

For whoever manages Logos, and anyone who wants to know how their own agent is doing.

Logos counts what was not done or not answered, groups it by its reason, and compares it with the
period before. It is the evidence for getting better over time: which reason costs the most
requests, and whether last week's change made it smaller.

    House speaker: 6 requests not answered because the AI computer was busy with a game
    House speaker: 4 quick commands went to the agent because nothing matched
    Scheduled jobs: 2 jobs failed because the AI computer was off
    Routines: 2 scene steps were not done

It is arithmetic over records Logos already keeps (`gateway/failure_digest.py`). No AI model is
asked, nothing new is recorded, and it holds no words: never what was said, a person's name, or the
name of a scene, a light or a list item.

## Where to see it

- **Activity** (an agent's pill › Activity): the card "What failed and why", folded to one line just above the list of runs (9 Dec); opened, it shows the days and the reasons.
  Choose Yesterday, Today or 7 days. Each line says where it happened, which layer it belongs to
  (Logos's fixed code and its checks, or the agent and the model it thinks with), how many, and how
  that compares with the period before ("▲ 2 more than the day before"). Where the rows behind a
  line are in the timeline, the line opens them: the same page, filtered to that kind and reason.
- **Ask the agent**: "What went wrong this week?", "How did yesterday go?" The agent's read-only
  tool `recent_requests` takes a period (`yesterday`, `today`, `week`) and gets the same lines for
  itself alone. Chat replies and scheduled jobs of today are not in the agent's answer yet (reading
  them takes a few seconds, and the tool is also used at the speaker); the card has them.
- **The API**: `GET /api/v2/failure-digest?period=yesterday|today|week`, signed in like every other
  dashboard route.

## Who sees what

The same rule as the Activity page, because the same rows are counted:

- A person sees the failures of the agents that are theirs. On a shared agent: its speaker
  requests, scheduled jobs and routines, and their own chats, not anyone else's.
- Whoever manages Logos sees every agent's, and a household admin every agent's of their household,
  as counts and fixed reasons only. Each line then says how many belong to which agent.
- The homelab gate's lines are for whoever approves homelab actions. The misheard count is for
  whoever manages Logos.
- An agent gets only its own.

## What is counted

| From | What becomes a line | The record |
| --- | --- | --- |
| The house speaker | A request not answered, by its reason (the AI computer busy with a game, or off; the agent not reached; something went wrong; it said "done" with nothing sent). An answer too long to say aloud. A request that sounded like a quick command when none matched, so it went to the agent | Each request's record, kept 14 days (`gateway/request_record.py`) |
| Chat replies, scheduled jobs, noticeboard checks | Failed (the AI computer off, the model being tested or busy, or no answer came; a job or check Logos stopped because it went round in circles or ran out of steps), did not run at its time, left waiting for the model (off, being tested, busy: it runs by itself when the model is free) | The Activity page's runs (`gateway/run_timeline.py`, `gateway/activity_history.py`) |
| Routines | A step that was not done, by the kind of step (scene, lights, list and so on) | The runs kept with each routine (`gateway/routines.py`) |
| The homelab gate | An approved action that did not work; a question nobody answered in a day | The gate's log (`gateway/homelab_gate.py`) |

One request can be on two lines, and is still one thing in the total: a scene asked for in words
the quick commands did not know (Logos's miss), which then was not answered because a game was
running (why it failed).

**Not answered on purpose** is listed apart, folded, and never in the total: heard without the wake
word, refused by a permission or because the voice was not one of the agent's people, private so
not said aloud, taken by the agent as not meant for it, refused or denied at the homelab gate.
Those are rules working as set. They are still shown, because a rule that fires far more often
than expected is worth a look.

**Beside the lines**, not counted: how long the AI computer was off in the period, and, for the
7 days, how many speaker requests sounded misheard since Monday (those are kept by calendar week,
`gateway/voice_learn.py`).

## The periods

| Period | Counted | Compared with |
| --- | --- | --- |
| Yesterday | The day that just ended | The day before it |
| Today | Since midnight | The whole of yesterday |
| 7 days | Today and the six days before | The seven days before those |

A request's record is kept 14 days, which is exactly the 7 days and the 7 before. Where the
records do not go back far enough (the first days after this was installed), a line has no
comparison rather than a wrong one.

The digest is worked out when someone opens it, not written down at night. A finished day's
numbers no longer change, so a nightly job would store what one pass over a fortnight of records
gives anyway, and would be one more thing that can fail.

## What is not recorded, so not in it

- **Why the speaker stopped listening.** Home Assistant decides that and does not tell Logos, so
  "stopped at the listening limit" cannot be counted.
- **What a permission or the sandbox's network policy refused an agent in a chat.** The services
  refuse and say so to the agent; there is no count kept that this could read.
- **Thinking the model guard cut for going round in circles.** It is in the guard's own log only.
- **A chat message Logos answered itself that did the wrong thing.** The record says it was done.

## Not built

The digest is the first step of a plan, and the only one built:

- Agents do **not** propose changes to a rule or a quick command from the digest.
- Nothing tests such a change against a set of example requests.
- Nothing asks the owner to approve one.

Until then the digest is for a person to read and act on: add a quick command's phrase in
Routines › When you say, change a routine, or move a scheduled job away from the hours the AI
computer is busy.
