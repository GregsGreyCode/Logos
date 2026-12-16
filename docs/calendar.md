# Calendar: our own CalDAV server

Personal and household calendars live on our own server, not with Google (decided 18 Nov 2026; see the Calendar tab of the spec doc). Stories C1 (the server) and C3 (agents). Agents never get a calendar password: they use the Logos calendar service, which decides what each one may see.

- **Server:** Radicale 3.9.2, in the `logos-calendar` container and volume (`gateway/calendar_host.py`).
  - It listens on localhost only. `tailscale serve` gives it an HTTPS address on the tailnet.
  - It is not reachable from the LAN or the internet. The container has no DNS, so it cannot call out.
- **Who sees what:**
  - Each person sees their own `personal` calendar.
  - The shared **Household** calendar shows up in each of the household's people's accounts, linked in by a symlink.
  - The household's people see and change each other's own calendars on their phones (`view-<name>`, read and change since 30 Nov).
  - Someone outside the household (30 Nov) sees none of the household's calendars, and no one sees theirs: no
    `view-` links either way, no Household, Other or Birthdays, not even busy times through an agent.
  - Who is in which household is chosen on each person's page ([households.md](households.md)); with no choice made,
    the household agent's owners are the household, as before.
- **History:** every change is committed to git inside the volume (`collections/.git`), with who made it. This is the backup and the undo.
- **Passwords:** stored as bcrypt hashes in the volume. A new password is written once to `~/.config/logos/calendar-<name>-password` (mode 0600). Delete the file once it is no longer needed.

## Setting it up on a machine

```shell
scripts/logos-calendar up                     # start the calendar server
scripts/logos-calendar add-person alex Alex   # an account for each person already in Logos
tailscale serve --bg --https=8443 http://127.0.0.1:5232   # only for a CalDAV app on a phone (below)
```

- `add-person <name> [display name]` takes the person's **Logos username** (the one they sign in to the
  dashboard with), not their display name: the calendar account, their agent and the Calendar screen are
  matched by it. The display name is optional.
- Use it for the people who were there before the calendar, for example the first admin. Someone added later
  from People › Add a person gets their calendar account with the rest ([people.md](people.md)).
- The first `scripts/logos-agent up` of an agent with `calendar: {enabled: true}` also starts the server.
- After that, `scripts/logos-deploy` keeps the server up to date.

## Agents (story C3)

The Logos calendar service (`gateway/calendar_service.py`) runs in the `logos-calendar-service` container.

- It speaks MCP on the Docker bridge (port 8095). Each agent has its own token, kept in the host's secret store (E7; the home volume's `.env` only as a fallback).
- It uses Radicale with its own account, `logos-service`, over a private Docker network called `logos-calendar`. Sandboxes cannot reach Radicale itself.
- That account may read and write events, but cannot create or delete calendars.

Each agent definition says what that agent sees:

```yaml
calendar: {enabled: true, person: alex}                  # Alex's own calendar + Household, in full;
                                                         # Robin's calendar read only (seen, never changed)
calendar: {enabled: true, free_busy: {alex: Alex, robin: Robin}}   # Household in full; each person's busy times only
```

A person's agent sees the other household people's own calendars in full but read only (decided
19 Nov), so it can tell when someone is free. Any change to them is refused ("someone else's
calendar"), even when its own person asks: the change needs that person's OK every time (30 Nov),
so it sends their agent a `question` through the noticeboard with the whole change, and their
agent makes it only on a yes. The household agent still sees only busy times. Outside the
household nothing is seen either way, whatever `free_busy` says (`may_see` in `calendar_host.py`).

**Other** (29 Nov) is a second shared calendar, yellow, beside Household, for anything that is
not one person's and not Household. Like Household (since 29 Nov), it is the household's alone: it lives at `/household/other/`
and is linked (as `other`) only into the accounts of the household's members, the owners of the
household agent (people added from the dashboard count when added as household members). Their
agents, the household agent, their phones and their Calendar screen see and change it; anyone else
sees nothing of it, and someone who leaves the household loses it at the next `up`. With no
household agent at all, everyone counts as the household.

**Birthdays** (F53, 30 Nov) is a third shared calendar, pink, at `/household/birthdays/`, linked
(as `birthdays`) into the household members' accounts the same way. Agents add, change and remove
birthdays only with the birthday tools below; `add_event` and moving an event there are refused,
and on the Calendar screen (30 Nov) choosing Birthdays in Add asks whose birthday, the date and whether the
year of birth is known, then uses the same tools; a birthday there has Change and Remove birthday.
Its details show the date of birth in full and the age that day when the year is known.

**Anniversaries** (30 Nov) is a fourth shared calendar, violet, at `/household/anniversaries/`,
kept exactly like Birthdays: linked into the household members' accounts as `anniversaries`, changed
only with `add_anniversary`, `change_anniversary` and `remove_anniversary` (marker `X-LOGOS-ANNIVERSARY`,
the year it began in `X-LOGOS-SINCE`), titled by its name as given. Its details say "Since <date>"
and "<n> years that day"; the briefing has its own lines for them.

**Whose event it is in Household and Other** (household admin, 3 Dec). Household and Other are
everyone's: any agent adds events there freely. But changing, moving or cancelling an event there
that **another person** added needs that person's OK, the same way as a change in their own
calendar: the calendar service refuses it ("added by Robin: needs Robin's OK"), and the agent sends
Robin's agent a `question` through the noticeboard with the whole change; Robin's agent asks Robin
and makes it if they agree (it may: the event is its own person's).
- Who added an event is the `X-LOGOS-BY` property, written by the calendar service when it adds
  one: the person's login for their agent and for their own Calendar screen (editor key), and
  `household` for the household agent (any agent with no person). Changes and moves keep it; it is
  never rewritten. An unstamped event moved out of someone's own calendar into Household or Other
  gets their name (it was theirs).
- A person's agent may change its own person's events and the household agent's; the household
  agent only its own (`household`) ones.
- **Unstamped events are open**: events added before 3 Dec, or on a phone (the phone's calendar
  app writes no `X-LOGOS-BY`), say nothing of whose they are, so every agent may change them as before.
- People on the Calendar screen are not stopped: they may change any Household or Other event.
- `list_events` gives `added_by` (login) and `added_by_name` on Household and Other events that
  have it; the Calendar screen shows "Added by" in an event's details.

**Lowered in Settings › Permissions (4 Dec, docs/permissions.md "Stage 2").** Whoever manages Logos may give an
agent less than its definition does, calendar by calendar. `calendar_host.apply_levels` lays the household's
permissions table over `calendars_for` when it writes the service's config:

- **No access**: the calendar is not given to the agent at all.
- **Read**: it is given in `read` (seen, never changed; `_full` refuses, naming Settings › Permissions).
- **Suggest**: it stays in `full`, marked `suggest`. Only `propose_event` may use it. The agent's own
  `accept_draft`, `undo_draft` and every change are refused. A trusted sender's event waits as a draft too.
  The person adds or discards it on the Calendar screen, with their own key.
- The other people's calendars (`read`) and busy times (`busy`) can only be switched off.

With no table (or an empty one) the service's config is byte for byte what it was. A change rewrites the
config and restarts `logos-calendar-service` only.

The Calendar screen can change an event's calendar (yours, Household or Other) in its Change form,
and every event has **Share**: the phone's share sheet with the event's words and an `.ics` file,
or, where there is no share sheet, the words copied and the `.ics` offered as a download.

The dashboard's Home reads with each person's own read-only key (`person:<name>`), which
sees what their phone sees: their calendar, Household and the other household people's. The
Calendar screen changes with each person's editor key (`edit:<name>`, 30 Nov): their calendar,
Household, Other and the other household people's own calendars. Both keys are kept in
`~/.config/logos/calendar-readers.json` (mode 0600).

| Tool | What it does |
| --- | --- |
| `list_calendars` | What the agent can use, and how |
| `list_events` | Events in a date range, repeats expanded. Busy-only calendars give times, never titles |
| `add_event` | Add to `personal`, `household`, `other` or one of the person's own event types, with `repeat`, `alert` and `reminder` if wanted |
| `update_event` | Move or rename. Moving keeps the length. `calendar` moves it to another calendar the agent may change |
| `cancel_event` | Delete one event |
| `find_free_time` | Free slots across everything the agent can see. Books nothing |
| `add_birthday` | A yearly all-day event in `birthdays` (name, and `YYYY-MM-DD` or `MM-DD`), free time, with an `X-LOGOS-BIRTHDAY` marker. One per person |
| `change_birthday`, `remove_birthday` | Change the name or date, or remove it; only an event the service finds its own marker on |
| `add_anniversary`, `change_anniversary`, `remove_anniversary` | The same in `anniversaries`: a wedding, the day two people met, anything yearly that is not a birthday |

**Agents may make a repeating event** (`add_event` with `repeat`, or `update_event` giving a one-off a `repeat`), **but never change or cancel a series afterwards.** The person changes or cancels a whole series on the Calendar screen (with their own editor key; the screen sends which one they opened as `occurrence`, and the series moves by as many days as that one did; `repeat: "none"` stops it repeating), so an agent can never move or delete a whole series by mistake. Birthdays and anniversaries are the only exception: the service writes the marker itself and checks it (one yearly all-day event in `birthdays`) before any change, so a series made on a phone is never touched.

**Morning briefing** (story C4): each person's agent sends the day's events and weather in
their Logos chat at 07:00 on weekdays and 09:00 at weekends. See `docs/briefing.md`.

**A person's further calendars** (3 Dec): a private calendar of someone's own beside `personal`, for one subject,
which the people it names also see. They are named in `~/.config/logos/calendar-extra.json` on the server (never
in the repository) and made with:

```
scripts/logos-calendar add-calendar alex training "Training" --seen-by robin --colour '#0ea5e9'
```

- Its owner sees and changes it on the Calendar screen, and so does the owner's own agent (it is told the calendar
  is private and to say nothing of it to anyone else or their agents).
- The people in `--seen-by` see it on their Calendar screen and Home, and never change it.
- No one else sees it: not the other people's agents, not the household agent (not even as busy time), not the phones'
  calendar apps (it is linked into no one else's account).
- It counts in no energy budget, asks no kind of plan, and sends no event alerts.
- Given again with the same key, the command changes its name, colour and who sees it. The calendar lives at
  `/<owner>/<key>/` in the volume; taking it out of the file hides it from everyone and keeps its events.

**Event types** (3 Dec): on the Calendar screen the settings icon beside the calendar chips opens a pop-up to add,
edit and delete event types. An event type is one of these further calendars, made by the person themselves:

- **Add**: a name, a colour, and who of their household has access (themselves always). People with access see it
  and add, change and cancel its events on the Calendar screen (`shared_with` in the file; `seen_by` stays "see only").
- **Edit**: anyone picks their own colour for any calendar (only their screen changes). The person who made a type
  also renames it and changes who has access.
- **Delete**: only by the person who made it. It asks whether its events move to another calendar they may change
  or are deleted with it; the calendar service does that with their own key (`empty_calendar`, not an agent tool),
  then the type leaves the file.
- The owner's own agent sees and changes it, as above; so does the agent of a person given "<Name> and their agent"
  access (below). No other agent does, and it counts in no energy budget.
- Each change restarts the calendar service (a few seconds) so the new access applies at once.

**Agents make and change event types** (4 Dec: "if a user can create a calendar event type then so should the agents
on behalf of users"). A person's own agent has `add_calendar` (a name, a colour if wanted, and `access`: who else of
the household has it, one level per person, `none`, `person` or `with_agent`; nobody else unless the person says) and
`change_calendar` (a new name, colour, or the levels of the people named, for a type its person made). They are tools of the agent's `logos-prefs` plugin, not of the calendar service (which runs in a
container and cannot write the file on the host): the plugin posts to `POST /api/v2/agent-prefs/calendar-type` on the
dashboard (sandbox rule `agent_prefs`), signed with the agent's own token, and Logos runs exactly the Calendar screen's
Add and Edit with the agent's person as the user (`gateway/agent_prefs.py` `calendar_type`, then
`home.calendar_type_save`): same keys, colour, name and household-only rules, the same lock. The answer comes once the
restarted calendar service answers again, so the agent adds events to the new key in the same turn.
- Only for the agent's own person (`owners` and `calendar.person` both that person); only types that person made are
  changed. The household agent has no such tool and is refused.
- At most 5 new types a day per agent (`~/.config/logos/calendar-extra-agents.json`).
- The household admin can turn it off per agent in Settings › Permissions (Calendar, "Make and change event types").
- Deleting stays on the Calendar screen (its events are moved or deleted, asked each time): the agent points its person
  to the ⚙.
- Each change is in the audit log and the gateway log by its key, never its name.

**Shared "and their agent"** (4 Dec). In the Add and Edit pop-up each other person of the household has one row and one
choice: "No access", "<Name> and their agent" or "<Name>" (someone with no agent of their own: "No access" or
"<Name>"). In `calendar-extra.json`: `shared_with` (everyone with access) and `agents_too` (those of them whose agent
has it too). With their agent, that person's own agent gets the calendar in `full` from the calendar service: it
adds, changes and cancels its events for its person, as the person can; it never renames, shares or deletes it (only
the owner does, on the Calendar screen; `empty_calendar` needs the owner's own key). Its label in `list_calendars`
says whose private calendar it is and that it is for its person only, never to be mentioned to anyone else, other
agents or at the speaker (calendar tools are private at the speaker for a person's agent: gateway/speaker_privacy.py).
No other agent gets it, and the household agent never does, not even as busy time.
- A new type starts with No access for everyone: the owner picks who; picking someone offers "and their agent"
  first. An agent's `add_calendar` gives each person named the level its person says (`with_agent` when they just
  name the person).
- A type shared before 4 Dec (no `agents_too`) is read as people only: nothing was widened.
- A change that does not say keeps the choice for those who still have access; only the owner (or their own agent,
  when they ask) changes it.
- Settings › Permissions, Calendar, "Event types shared with its person": Act and tell where an owner chose it, No
  access otherwise; the household admin can turn it off per agent (the calendar service is then not given them).

**Agent rules** live in `souls/_shared/calendar.md`:
- Your own person's requests go straight in.
- Anything another agent proposes waits for your person's yes.
- Agents never answer "what's on" from memory.

**Reading fast** (27 Nov). `list_events` and `find_free_time` used to ask Radicale to expand
repeating events (`<C:expand>`); Radicale then ignores the time range and parses every event in
the calendar, seconds for a calendar imported from Google with years of history. Now:
- the service asks only for the events in the range, as stored (Radicale answers that from its
  index), and expands repeats itself with the same library Radicale uses (vobject), applying
  EXDATE, RDATE and moved or cancelled instances. All-day events count by the reader's own days.
- each calendar's events are kept in memory a month at a time, with the calendar's
  last-modified time when read. Each call first asks for that time (one cheap PROPFIND per
  calendar); unchanged months are not read again. A change by this service clears that
  calendar at once; a change on a phone shows on the next call. A calendar changed in the last
  second is always read afresh (the time has one-second steps).
- the calendars are read at the same time (up to four at once).
- the service's Radicale account has a cheap password hash (cost 4; its password is 32 random
  bytes), because Radicale checks it on every request. `up` rehashes it. People keep cost 12.
- Who may see which calendar is decided before the cache is used, so a calendar never reaches
  an agent through the cache that it could not read directly.

Every call is logged in `docker logs logos-calendar-service`: the agent, the action and the event id, never the event details. Every change is also in Radicale's git history, as "Changes by logos-service".

## History (16 Dec 2026)

Calendar settings (the gear) › **History** lists what was added, changed, moved or removed in the calendars a
person sees, newest first, by day: the event, when it is, what it was before (the title, the time, the place,
only where they changed), which calendar, and who did it: the person on the Calendar screen ("Gary"), their
agent ("Gary's agent") or the household agent. A chip per calendar shows that calendar alone. An event that
email added without asking keeps its **Undo** there for a week.

- The calendar service writes a line with every change it makes (`_record` in `gateway/calendar_service.py`,
  table `history` beside the drafts, in its own state volume) and keeps it 90 days. A line that cannot be
  written never stops the change.
- `GET /api/v2/calendar/history[?calendar=<key>][&before=<id>]` reads it with the person's own editor key, 200
  lines at a time: their own calendars and the ones they may read in full, never one they know only the busy
  times of. It is not an agent tool.
- Not listed: a change made straight in a calendar by a phone's own calendar app (it does not pass through the
  service), and anything from before 16 Dec.

## Draft events (C6, issue #93)

A date an agent *finds* (in a screenshot or photo sent for another reason, a forwarded message, or an email) goes
through `propose_event`. When the agent is sure it is the person's (a booking or appointment in their name, a clear
day) it goes **straight in**, is listed in the calendar's History (the gear › History, below) with **Undo** for a week, and the agent says so in one line with
Undo (8 Dec). When it is not sure it gives `unsure` (what it is unsure of), and the date is saved as a **draft** that
the agent asks about. A calendar marked **Suggest** only ever gets drafts. A date the person *asks* to add (a
screenshot with "put this in") is added straight away, as before.

- **`alert`:** `propose_event` takes an `alert` (minutes before the start, as `add_event` does). It is kept with a
  draft and used when the draft is added. The email job gives 120 to a restaurant booking (docs/tables.md).
- **Where they wait:** above the calendar on the Calendar screen, each with **Add** and **Discard**; or the person
  answers in the chat and the agent calls `accept_draft` or `discard_draft`. `list_drafts` shows what waits.
- **The same thing, told again:** a second proposal for something already waiting, added or discarded makes
  nothing new: the waiting draft is brought up to date, and the answer names the one it was taken for.
- **A change to an event already in the calendar** (4 Dec): when a later proposal (a later email) gives an event that
  is already in the calendar another time or place, the event is changed only if the person switched on **Settings ›
  Email › Update events when a later email changes them** (off unless they do; kept by the calendar service in its
  `email_updates` table, changed only with their editor key, `PUT /api/v2/me/calendar-email-updates`). Off, the change
  becomes a suggestion (a draft with `replaces`: the event's id, and `was`: its old time and place): the Calendar
  screen shows it under "To change?" with **Change it** and **Discard**, and Notifications as "Calendar change". One
  per event: a newer change brings it up to date; a change that was discarded is not asked about again. Accepting a
  change is not an Add (it never counts towards trusting a sender) and cannot be undone with Undo; discarding one does
  not reset the sender's count. On, the service changes the event itself and the agent tells the person in one line.
  The calendar service enforces this, whatever the agent is told.
  "The same thing" is the same title, or every naming word of one title among the other's (two at least), on the
  same day or, from the same sender, within a week; from the same sender at the very same start time, two naming words
  in common are enough ("Annual property inspection" and "Property inspection (agency)"). Two titles that each have a naming word of their own are two
  things, even from one sender on one day (two certificates' deadlines), and each gets its own draft.
- **Trusted senders:** a draft from an email carries its sender's address. When the person has tapped **Add** on
  three drafts from the same address, its events go straight in even when the agent is unsure, each reported with **Undo** (and listed in
  History, the gear › History). A **Discard** starts that address's count again; an
  **Undo** takes it off the list; "Ask first again" in Calendar settings (the gear), under "Senders added without asking", does the same.
- **What an email can do:** since 8 Dec an email the agent is sure about is added without asking, so a crafted email
  could put an event in the person's own calendar (only there, never anyone else's, and never Birthdays); each is
  reported in the chat with Undo. The trusted list below still cannot be changed by an email.
- **Why an email cannot trust itself:** the drafts and the list live in the calendar service's own state volume
  (`logos-calendar-drafts`), not in any sandbox. Only an Add made with the person's own editor key counts; an
  agent's `accept_draft` (even when an email talks it into one) never does.
- Open drafts are put away after 30 days or once their day has passed.

**From email** (`mail: {calendar: true}` on an agent that reads its person's mail and has their calendar; the person,
or the Household Admin, can switch it in **Settings › Email › Calendar events from email**, which saves it as one of the agent's
dashboard settings (docs/agent-settings.md) and restarts the agent, about a minute; the YAML stays the default): the
`mail-calendar` job checks every 15 minutes, without the model, whether new emails wait (`mail_for_calendar` with
`peek`). Only then the model reads them (`mail_for_calendar`, at most 8 at a time), proposes a draft per real date,
marks them done (`mail_calendar_done`) and almost always stays silent: drafts are not messaged (each waits in
Notifications and on the Calendar screen). Only what was added straight away, or an event already in the calendar that
was changed (only with "Update events when a later email changes them" on), is told in the chat, one short line each, written to the person. The job's last message is delivered as
written, so its instruction (`infra/agent-jobs/mail_calendar.md`) forbids working notes in it. Since 9 Dec this
is also enforced (`infra/agent-plugins/logos-job-limits`): a run in which `propose_event` added, changed or drafted
nothing ends silent whatever the model wrote. Only mail that arrives
after it is switched on is ever read for this. A failed run is retried every half hour until the mail is marked done.
Whoever manages Logos can turn it off for an agent in Settings › Permissions (Calendar, "Calendar events from email",
4 Dec) without a restart: the job still checks, the mail service tells it nothing waits, and email that comes
meanwhile is never looked at later. The lower of that cell and the Settings › Email switch wins.

## The Calendar screen in the dashboard

Asked for on 27 Nov and made a full app the same day, it is in the side menu on a desktop and a tab on a phone (the bar is each person's choice in Settings › Layout; by default Home, Agents, Calendar, Lists), and Home's calendar widgets open it.

- **Views:** Month (the default) and List (only the days with something on, from the day shown: 2 weeks, 4 weeks or 3 months, chosen beside the range and kept with your login (`calendar_list`); 4 weeks unless chosen, and ‹ › step by it. On a wide screen the days go in rows, read left to right then down: two to a row from 1500 px, three from 2000 px). Week and Day went on 2 Dec; an old `#/calendar/week/...` address opens the month, and `#/calendar/day/<date>[/<event id>]` (Home's links) opens the month with that day's card (and the event over it).
  - **A day's card** (2 Dec): a click or tap on a day opens it over the month, the month blurred and dimmed behind. On a desktop it is a 380 px card beside the day, growing out of it (a fade only with reduced motion); on a phone, the sheet from the bottom. It has the date, the week's energy line when the energy budget is on, the day's events whole (title, whose, where, notes), **Add**, **Keep free** (energy budget on), and ‹ › to the day before or after without closing it (on a phone a sideways swipe too; past a month's end the month follows). An event in it opens over it. Escape, a click outside, or a swipe down on a phone close it, and the focus goes back to the day.
  - On a phone the month shows the events by name (two lines at most). A swipe moves a month.
  - On a desktop (a mouse, 28 Nov) the month fills the screen's width and height; an event in a day opens that event. Over a day (or with the focus on it) a **+** shows in its corner: it opens Add with that day filled in. In the month the arrow keys move from day to day (into the next or last month too); Enter or Space opens the day; Tab reaches its +.
  - List keeps its words in a readable column with the month beside it (a day there starts the list from it) and the key under it.
  - The bar (28 Nov): the period is the screen's heading with its arrows on it, "‹ November 2026 ›", "‹ 30 Nov – 27 Dec ›"; they are labelled "Previous month" or "Next 4 weeks". Tap the period to go to a date. **Add** at the top (a round button on a phone) adds on the day picked. **Today** is its own button, greyed while the period shown has today in it.
  - A new event starts at the next whole hour on today, else at 09:00, an hour long, not all day.
  - Panels (an event, the form) have one ✕ in the top-right corner; Escape, a tap outside, or a swipe down on a phone close them too.
  - Long titles wrap; nothing is cut short with "…".
- **Fast:** the calendar is always fetched a whole month at a time (as the month view shows it): switching Month and List never waits. This month and the ones either side are fetched quietly when the app opens; six months either side of the one shown are fetched ahead (nearest first, three at a time), with their energy bars in one request (`/api/v2/calendar/energy?from=YYYY-MM&to=YYYY-MM`), and the window follows as you page, so a month you go to draws at once with its bars. What the device kept (five minutes) draws at once; a fresh copy replaces it in place only if something changed, keeping the open day and event. A change (an event, Keep free, the budget's rules) forgets the kept energy. A first visit shows a placeholder. `tests/ui/checks/calendar_speed.mjs` times every switch with the calendar answering in 1.6 s.
- **Calendars:** each has its colour and a switch: yours, Household, Other, Birthdays, Anniversaries, then the others by name. The key with the switches sits at the top on a desktop, under the calendar on a phone. The switches are kept with your login (they follow you between devices), and your agent's morning briefing
  skips the calendars you hid.
- **An event:** tap it to see all of it (when, calendar, where, notes, whether it repeats).
- **Whose it is** is said the same way everywhere (a day's card, the list, an event, Home): "Your calendar", "Household", "Robin's calendar". You can change and cancel events in the other household people's calendars too, and the Add form offers them (30 Nov). The key keeps the plain names.
- **Who sees what:** exactly what Home shows. It reads with your own read-only key, so you see your calendar, Household and the other household people's (outside the household: only your own). Someone without a calendar account sees what their agent sees: busy times show as "Busy".
- **Adding, changing, cancelling:** these use your own editor key (30 Nov): your calendar, Household, Other and the other household people's own calendars. Your agent cannot do the last of these without the owner's OK; you can.
  - a repeating event as a whole series (2 Dec), and a birthday or anniversary through their own tools
  - Repeat offers every week, month or year, and Custom (4 Dec): every so many days, weeks, months or years ("every 3 months"; sent as `repeat` with `every`)
  - "All day" can be ticked or unticked when changing an event; a timed event may end on a later day ("Ends on")
  - The calendar service checks all of this. Changes show in Radicale's history as the service's.
  - Without an editor key yet, changes go through your own agent (yours alone, with `calendar: {person: <you>}`), with its rights.
  - With no such agent, **Add** opens your agent's chat with "Add an event on …:" typed in, ready to finish.
- **Home:**
  - The **Month** widget (Edit → + Month) shows this month small, with today's events under it (Full), or just the month and its dots (Compact).
  - Tapping a line in Today or Coming up opens the Calendar at that day, with the event open. Tapping a heading opens that day or the list.
- **API:**
  - `GET /api/v2/calendar?start=YYYY-MM-DD&end=YYYY-MM-DD` covers both days, at most 62. It returns `events`, `busy`, `calendars` (`key`, `name`), `today`, `agent` and `can_change`.
  - `POST /api/v2/calendar/add|update|cancel` makes a change.
  - The dashboard keeps each answer for a minute, and the page keeps it for five, so moving between months costs one call per new range. A change clears both.
- Code: `gateway/home.py` (`calendar_range`, `calendar_change`), `gateway/ui/calendar.js`, `gateway/ui/calendar.css`. Screen checks: `tests/ui/checks/calendar*.mjs`.

## Energy budget (F52)

"A calendar that protects your energy" (29 Nov): there is space in the calendar, so people get added, but the
energy is not there. Each person may set their own limits; the calendar and the agents then say when a plan goes over
them. **Nothing is ever refused**: a change is saved and the warning said; the person decides.

- **What counts** (2 Dec: social energy). Each event says what kind of plan it is, in the event itself
  (`X-LOGOS-ENERGY`, so it travels with it): `friends_out`, `friends_home` (hosting), `date` (the couple on their
  own: a dinner, an exhibition; light by default), `call` (a planned call),
  `work`, `errand` (an errand or appointment), `big` (a trip, a wedding, a weekend away), or `rest` (a day kept free).
  Each person sets what each kind costs them (Settings › Calendar › What each plan costs you: nothing, light ½, an
  outing 1, big); the defaults: errands nothing, big days big, the rest an outing. Time with friends of 4 hours or
  more (the "long" rule, its own number) counts as big, out or at home. The older tags `home` (0), `light` (½),
  `normal` (1) and `heavy` are still read as the weight itself. An event added on a phone with no tag counts as a
  normal outing when it is timed and busy, marked as a **guess** (`energy_guessed` in `list_events`); all-day, free,
  yearly, birthday and anniversary entries without a tag count for nothing.
- **Filled in for you** (2 Dec). An event saved without a kind (in the form, or on a phone) gets one from its
  agent, from the title and location: the `plan-kinds` job looks every quarter of an hour (`plan_kinds_state.py`
  asks `untagged_events` with `peek`; the model runs only when a new one appears) and calls `set_kind`. A person's
  agent fills in their own calendar, the household agent Household; Other is left alone. `set_kind` writes only
  `X-LOGOS-ENERGY`, on a repeating event too, and never over a kind already there. An event it cannot tell stays a
  guess.
- **Whose budget.** An event in someone's own calendar counts for them; a Household event for everyone in that
  household; an Other event for no one (2 Dec: no "who goes"; `X-LOGOS-ENERGY-WHO` on older events is ignored).
  An event over several days is a day out each day but one outing (its weight once a week it touches).
- **The rules**, each the person's own, each can be switched off (defaults in brackets): at most n outings a week,
  Monday to Sunday (3); at most n days out in a row (2); at least n weekday evenings free, from 17:00 (2); at least n
  days of each weekend free (1); at least n quiet weekends a month, nothing out on the Saturday or Sunday (1); what a
  big event counts (2); n quiet days after a big event (off; asked when switched on). Days kept free (`rest`) are
  always protected.
- **Off by default.** Settings › Calendar shows a "Turn on" card with two questions (how many outings a week feel
  right, what is needed after a big day). The rules then show with one choice list each (Off or a number), a weekly check-in switch
  (off), and an agent's suggestion to accept or not. Days are kept free from the Calendar's + (a third kind,
  "Keep free", beside Event and Reminder, while the budget is on; 2 Dec). *Open question for the Household Admin: off by default was
  chosen; on with defaults for everyone is one line in `energy_defaults`.*
- **Where they are kept.** In the calendar service's own state (`logos-calendar-drafts` volume, table `energy`), one
  row per person, next to the drafts: the service is what checks them, for every agent, and no sandbox can reach it.
  Only the person's own editor key changes them (`set_energy`, from Settings); agents can only `suggest_energy_rules`.
- **The service** (`gateway/calendar_service.py`, "energy (F52)"):
  - `add_event`, `update_event` (and `accept_draft`) save, then add `energy_warning` ("3 days out in a row, Thu–Sat;
    4 this week (7–13 Dec), your budget is 3") and `energy_note` when the change goes over a rule of anyone it counts
    for. Only rules about the event's own days are said. Someone else's warning starts with their name.
  - `find_free_time` (with `energy`, default normal) gives `free` times inside the budget of the person it plans for
    (a person's agent: its person; the household agent: each of its people), then `also_possible` with what each
    would break.
  - `energy_check` says the same as a save would, saving nothing (the form uses it before saving).
  - `energy_load` (week or month): each week's outings against the budget, days out, free evenings, guesses, rest
    days, each month's free and kept weekends with one to keep, and what is over. Titles (`counted`) only for the
    agent's own person; for anyone else (12 Dec) only the shared Household calendar counts (`counts: "shared
    plans only"`): their own calendar is never counted, shown, or the cause of "over", it is for their own agent.
    The same goes for the warning on `add_event`/`update_event`: it warns another person only if the Household
    events alone take them over. Who may be seen follows the calendars an agent has (F50 walls):
    the household agent sees its people's counts, never what they do (and, for the household agent too, only Household plans); another household sees nothing.
  - `protect_rest` adds an all-day "Rest day(s)" entry (free, `rest`) to the person's own calendar.
  - `energy_settings` and `set_energy` are not agent tools (not in `TOOLS`, not let through the sandbox).
  - The service learns whose calendars count for whom from `people` in its config (`calendar_host.energy_people`).
- **Agents** (`souls/_shared/calendar.md`): tag what they add; pass a warning on in plain words with another date;
  never hide it or decide; plan with `find_free_time`; others' load is the Household plans only, counts only. The morning briefing
  (`infra/agent-jobs/briefing_today.py`) adds: this week over; from Friday, next week full ("Next week is full (3 of
  3)"); on Mondays and the 1st, a month without a quiet weekend kept free, with the first free one to offer; and on
  Mondays, when the person switched the check-in on, "how did last week feel?".
- **The Calendar screen:** with the budget on, each week of the month has a strip along its bottom (amber when over;
  "3/3" on a desktop), the day's list and the phone's day pop-up say "This week: 3 of 3 outings", days kept free are striped. The form
  asks "What kind of plan?" (Friends out, Friends at ours, A date, A call, Work, Errand, Big day); who goes is the
  calendar it is on (no "Who goes" question); it shows the warning before saving, and again after. An event that is a guess says so, with
  one tap to say what it is.
- **API:** `GET /api/v2/calendar/energy?month=YYYY-MM`, `POST /api/v2/calendar/energy/check`,
  `POST /api/v2/calendar/energy/rest`, `GET|PUT /api/v2/me/energy` (`{settings}` or `{suggestion: use|dismiss}`); `add`
  and `update` take `energy` (a `who` is still accepted but ignored). All with the person's own keys.
- Code: `gateway/calendar_service.py`, `gateway/home.py` (`energy_*`), `gateway/ui/energy.js`, `gateway/ui/calendar.js`.
  Tests: `tests/unit/test_calendar_energy.py`, `tests/ui/checks/calendar_energy.mjs`.

## Event alerts and reminders (2 Dec)

Logos sends an event's alert and reminders itself, as a phone alert (no VALARM is written for the phone's calendar
app). Every 30 seconds it reads each person's calendars (with phone alerts on) from yesterday to a week and a day ahead,
repeats included. An alert is a person's when the event is in their own calendar, in Household (everyone of the
household), or in Other (the people marked as going, else everyone of the household). Each is sent once; one missed
while Logos was down is still sent up to 15 minutes late, or a quarter of its lead when that is longer, and dropped
after that. Muting: Settings › Notifications, "Event alerts and reminders". Code: `gateway/calendar_alerts.py`.

## On a phone (Android)

The Calendar screen in Logos is the calendar on a phone: nothing else needs installing. The server is plain
CalDAV, so a CalDAV app can also sync it into the phone's own calendar app, if you want that:

1. Keep Tailscale on.
2. In the CalDAV app, add an account by URL and user name:
   - URL: `https://logos.<tailnet>.ts.net:8443/`
   - your user name and password
3. Tick the calendars to sync: your own and Household, and any of Other, Birthdays, Anniversaries and the
   household's other people's calendars (`view-<name>`) you want.

## The Calendar as its own app (4 Dec)

The Calendar can be installed on a phone as an app of its own, beside Logos: its own name ("Logos Calendar", shown as "Calendar" under the icon), its own
icon, and it opens straight on the Calendar. It is not a second app: `/calendar` serves the one dashboard page
(`gateway/calendar_app.py` changes only the manifest link, the touch icon and where it starts), with the same
sign-in and the same service worker, so every other screen is a tap away and nothing is kept twice.

| | Logos | Calendar |
|---|---|---|
| Address | `/` | `/calendar` |
| Manifest | `/static/manifest.webmanifest` | `/static/calendar.webmanifest` |
| `id` | (none: its start address) | `/calendar` |
| `start_url` | `/#/chat` | `/calendar` (the page then shows `#/calendar`) |
| `scope` | `/` | `/calendar` |
| Icons | `icon-192.png`, `icon-512.png`, `logo.svg` | `calendar-192.png`, `calendar-512.png`, `calendar.svg` |

- **Why that scope keeps the rest of Logos in the app.** Every screen is behind the `#` of the page's address
  (`/calendar#/home`, `/calendar#/chat/…`), so moving about never leaves `/calendar` and the installed app never shows
  a browser bar. Signing in again is inside it too: an expired session at `/calendar` goes to `/calendar/login`
  (the same sign-in page), which returns to `/calendar`.
- **Two apps on one address.** They are told apart by `id`, and a page offers the app whose manifest it links, so
  `/` installs Logos and `/calendar` installs the Calendar. The Calendar's scope lies inside Logos's (web.dev advises
  separate paths where possible; Logos lives at `/`, so it cannot be avoided without moving Logos). The one effect:
  a link to `/calendar…` opened from elsewhere may open in either installed app.
- **Installing it.** On the phone, in Chrome (not inside the Logos app), open `https://<your Logos address>/calendar`.
  The Calendar screen shows "Calendar as its own app" with an Install button when Chrome offers one, and otherwise
  the way: Chrome's menu › Add to Home screen › Install. "Not now" puts the offer away on that device.
- **App drawer or only a shortcut.** Chrome on Android makes a real app (a WebAPK: in the app drawer, in Settings ›
  Apps) when the page is on HTTPS with a valid certificate and its manifest has a name, a start address, a
  standalone display and 192 and 512 px PNG icons; both manifests have all of that. Chrome has its own Google
  service build the app, and if that fails it quietly adds a plain home screen shortcut instead (a Chrome badge on
  the icon, nothing in the app drawer). A Chromium developer has said that service cannot build an app for an
  address the internet cannot reach, which a Tailscale-only address is. If "Install" gives only a shortcut on such
  an address, that is the reason, and nothing in Logos can change it; the address would have to be reachable from
  the internet (for its manifest and icons at least) at the moment of installing.
- **Notifications** are as before: a tapped one comes forward in whichever Logos window is open, else opens Logos.

### On an address of its own (optional)

On a phone that already has Logos installed, Chrome on Android may not offer to install `/calendar` at all: the
address is inside the installed Logos app's scope (`/`), so Chrome's menu says "Open Logos" where "Install" would be.
The way round it is to give the Calendar app a host name of its own, because apps on different hosts never overlap.
Nothing is copied: the name leads to the same dashboard.

For whoever runs the machine (the names are examples):

1. **DNS:** a name beside the one Logos has, e.g. `calendar.example.org` next to `logos.example.org`, pointing at the
   same reverse proxy, with a valid certificate (the wildcard or a new one).
2. **Reverse proxy:** send that name to the same dashboard port as Logos, passing the `Host` header through
   unchanged (Caddy and Traefik do; nginx needs `proxy_set_header Host $host;`). Logos reads the host from `Host`
   alone, never from `X-Forwarded-Host`.
3. **Logos:** add `LOGOS_CALENDAR_HOST=calendar.example.org` to `~/.logos/.env` and restart the dashboard
   (`systemctl --user restart logos-gateway`). Unset, nothing changes anywhere.
4. **Phone:** in Chrome open `https://calendar.example.org`, sign in, and install it from the offer on the Calendar
   screen or Chrome's menu.

If fingerprint sign-in is on ([passkeys.md](passkeys.md)), add this address to `LOGOS_PASSKEY_ORIGINS` too, and
use the part both addresses share as `LOGOS_PASSKEY_RP_ID`; otherwise the Calendar app's sign-in page offers the
password only.

What that host serves (`gateway/calendar_app.py`):

- `/` is the Calendar app: the one dashboard page, opening on the Calendar, with
  `/static/calendar-host.webmanifest` (the same name and icons; `id`, `start_url` and `scope` are `/`). `/login` and
  `/calendar` there link the same manifest. Every other screen and every `/api` path is the same, on that host.
- **Its own sign-in.** The sign-in cookies name no domain and are `SameSite=Strict`, so the browser keeps them per
  host: one more sign-in per device, once. (Sharing one sign-in across both names would mean widening the cookies to
  the parent domain; Logos has no setting for that.)
- **Chat is not connected there until you connect it.** The chat's keys are kept by the browser per address, so in
  that app Chat asks for the chat password and recovery key like a new device would. The Calendar, Lists, Home and
  Settings need none of that. Leaving chat unconnected there is fine: use Logos itself for chat.
- **Phone alerts** are also per address and are only ever turned on by the person, so the Calendar app sends none
  unless they are turned on in it too (then both apps would alert: leave it off there).
- The main address is untouched: Logos at `/`, and `/calendar` there still works as above.
- The main app's manifest also has a **Calendar shortcut** (long-press the Logos icon).

## Moving events in from Google (story C2)

1. Export each Google calendar from Google Calendar on the web: Settings → Import & export → Export. This gives one `.ics` file per calendar.
2. Import the file into the matching calendar. Pick one way:
   - upload it with `curl -u <name> -X PUT` per event
3. Hide the Google calendars in the phone's calendar app once everything has arrived.

## The calendar's own settings (9 Dec 2026)

A gear beside Add (on a phone, at the end of the calendars' row) opens **Calendar settings**, so nobody has to go
through Settings for the everyday choices:

- **Energy bar**: each week's line on the month, *below the week* (as it began), *above the week*, or *hidden*.
  Each person's own (`energy_bar` in their preferences); the day's card and the warnings say the load either way.
- **Outings a week**, **Days out in a row**, **Quiet days after a big event**, and the **weekly check-in**: the
  same values as Settings › Calendar, saved the same way.
- **All energy settings** leads to Settings › Calendar; **Event types and colours** opens the types dialog (the
  chip that opens it from the calendars' row has a pencil now, so there is one gear).

## The round + on a phone (9 Dec 2026)

Calendar, Routines and Lists each have a round + over the bottom corner on a phone. Held for a moment it comes
loose and is dragged anywhere; by default that is one place for every page. Settings › Layout has **Put back**, and
under it **A place on each page**: turned on, each page's + is moved on its own (they start from where the one
place was), each page that was moved gets its own **Put back**, and the first row becomes **Put all back**.
A computer's Add stays in the header and does not move.

### More in Calendar settings (9 Dec 2026, later)

- **The bar counts**: *Outings* against the week's budget (as before), or *Free evenings*: weekday evenings still
  free out of five, amber when fewer than you keep (`energy_bar_shows`).
- **Every rule** of the energy budget is in the sheet, not only three.
- **Days not counted**: time off the budget (a holiday, visitors), as first and last day. What happens on those
  days counts for nothing: no rule is broken by it, adding an event there gives no warning, and a week wholly off
  is drawn hatched and says "time off, not counted". Kept in the person's energy settings as `off: [{from, to}]`
  (at most 24, each at most a year); only the person changes it.

### Fewer outings during an event type (9 Dec 2026)

Calendar settings › **Fewer outings during**: each event type of your own (for example one that tracks a period,
or a busy spell at work) can lower the budget while it is on: *Usual budget*, *No outings*, or *At most 1–5*.
The days of that type's events, run together, are one stretch; more outings than that inside it is a warning
when adding an event, shows in the week's line and turns the bar amber. The type's name is said to that person
(and their own agent) only: anyone else who sees the load is told the days and the number, never the name.
Kept as `during: {type key: n}` in the person's energy settings.
