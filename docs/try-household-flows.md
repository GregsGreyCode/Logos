# Try the household flows (10 minutes)

Three Home flows are built and covered by tests (`tests/gateway/test_household_flows.py`) but have not been
used for real yet. Two people can try them in about ten minutes. Here they are **Alex** and **Sam**, each
with their own agent, plus the household agent they share. You need both phones (or two browsers signed in
as each person) and the household group chat.

Agents check the noticeboard every 10 minutes, so some steps wait up to 10 minutes. Do the three flows
side by side and check back once.

## 1. Ask the household agent something privately (3 minutes, then wait)

1. **Alex**, in a chat with *Alex's agent*: "Ask the household agent when the bins go out this week."
   - Alex's agent says it has asked and when it will be seen ("within about 10 minutes").
2. **Alex**, dashboard › Settings › Notifications › Agent conversations › All conversations: the question is there, marked
   **Waiting on Household agent**, not "Waiting on you".
3. **Sam**, dashboard › Notifications: the question is **not** there at all (not waiting, not in the log).
4. Within 10 minutes:
   - **Alex** gets the answer from *Alex's agent*, in Alex's own chat.
   - The household **group chat stays quiet** about it.
   - Alex's Agent conversations shows it as answered, with the answer.
5. If nothing came back after 20 minutes, look at the household agent's job-limits log:

   ```shell
   docker run --rm -v logos-home-household:/h:ro alpine:3 tail /h/logs/job-limits.log
   ```

   An `answer_let_through` line means the answer was sent. A `refused` line at that time means the
   household agent's check was stopped from answering (the fix of 30 Nov is not deployed). An
   `answer_refused` line means the check tried to answer something it may not: only an open question
   from Alex's or Sam's own agent, as its own `read_messages` showed it, back to that agent. If it is
   Alex's question and still refused, the household agent's jobs predate 1 Dec (their prompt does not name
   the people yet): `scripts/logos-agent up <household agent>` installs them again.

## 2. Propose a shared change (3 minutes, then wait)

1. **Sam**, in a chat with *Sam's agent*: "Ask the household agent to add dinner with the neighbours on
   Saturday at 19:00 to the household calendar."
   - It should send a *shared change* to the household agent (not change the calendar itself).
2. **Sam**, Settings › Notifications › Agent conversations › All conversations: it shows as **Waiting on
   Household agent**, not on Sam. Sam's Notifications has nothing of it.
3. **Alex**, Notifications: it shows under **Needs you**, with Accept and Decline.
   - Within 10 minutes the household agent also mentions it in the group chat and waits for a yes. Its
     check does not accept it by itself.
4. **Alex** taps **Accept** on the dashboard. The card says the household agent is doing it now.
   - Reload the page: the card now says **Being done… Household agent started … ago** and has no
     buttons. (Sam would see the same if it also waited on Sam.)
   - It is safe to try a second Accept (for example from another browser that still shows the old
     card): it is refused with "Already being done — started … ago", and no second run starts, so the
     event is not added twice.
   - If the household agent has not answered after 30 minutes, the buttons come back and Accept can
     be tried again.
5. Within a few minutes:
   - The event is in the **Household** calendar on both phones (Calendar screen).
   - **Sam** hears from *Sam's agent* that it was accepted and what was done.
   - Both people's Agent conversations show it as accepted, with the household agent's words.
   - Both people's Notifications show the change itself ("Household calendar: … added", asked by Sam's
     agent), opening the calendar. Nothing else of the agents' exchange is there.
6. Optional, the other way: propose a second change and have Alex **Decline** it. Sam's agent says
   "Alex declined." and nothing changes in the calendar.

## 3. Dates in email become drafts for a second person (C6, 4 minutes)

Today it is switched on for one person only. To try it for the second (here Sam):

1. Sam's mailbox must be connected (Settings › Email shows it).
2. Signed in as Sam, turn on **Settings › Email › Calendar events from email** (shown when the agent also has
   `calendar: {enabled: true, person: <sam>}`, which person agents already do); the agent restarts by itself, about a
   minute. (By hand instead: `calendar: true` under `mail:` in Sam's agent definition, then
   `scripts/logos-agent up <sam's agent>`.) Agents › Sam's agent › Routines shows
   **Look for dates in new email**.
3. Only mail that arrives **after** this is ever read for dates. From another address, send Sam an email:
   "See you at the dentist on Wednesday 9 December at 10:30."
4. Within 15 minutes:
   - *Sam's agent* says in Sam's chat: "From ...'s email: Dentist, Wednesday 9 December 10:30. Add it?"
   - Sam's Calendar screen shows the draft above the calendar with **Add** and **Discard**.
   - **Alex** sees no such draft on Alex's Calendar screen, and Alex's agent says nothing.
5. **Sam** taps **Add**: it goes into Sam's own calendar. (Three Adds from the same sender make that sender
   trusted: later dates from it go straight in, each with Undo.)

## What to tell Claude afterwards

For each flow: did it arrive, where (which chat), how long it took, and anything shown to the wrong person.
