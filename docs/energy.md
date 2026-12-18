# The energy budget

Part of the calendar ([calendar.md](calendar.md)): each person's own limits on how much they plan, and what the Calendar
screen and the agents say when a plan goes over them.

Space in the calendar is not the same as energy for what fills it. Each person may set their own limits; the calendar and the agents then say when a plan goes over
them. **Nothing is ever refused**: a change is saved and the warning said; the person decides.

- **What counts** (social energy). Each event says what kind of plan it is, in the event itself
  (`X-LOGOS-ENERGY`, so it travels with it): `friends_out`, `friends_home` (hosting), `date` (the couple on their
  own: a dinner, an exhibition; light by default), `call` (a planned call),
  `work`, `errand` (an errand or appointment), `big` (a trip, a wedding, a weekend away), or `rest` (a day kept free).
  Each person sets what each kind costs them (Settings › Energy budget › What each plan costs you: nothing, light ½, an
  outing 1, big); the defaults: errands nothing, big days big, the rest an outing. Time with friends of 4 hours or
  more (the "long" rule, its own number) counts as big, out or at home. The older tags `home` (0), `light` (½),
  `normal` (1) and `heavy` are still read as the weight itself. An event added on a phone with no tag counts as a
  normal outing when it is timed and busy, marked as a **guess** (`energy_guessed` in `list_events`); all-day, free,
  yearly, birthday and anniversary entries without a tag count for nothing.
- **Filled in for you.** An event saved without a kind (in the form, or on a phone) gets one from its
  agent, from the title and location: the `plan-kinds` job looks every quarter of an hour (`plan_kinds_state.py`
  asks `untagged_events` with `peek`; the model runs only when a new one appears) and calls `set_kind`. A person's
  agent fills in their own calendar, the household agent Household; Other is left alone. `set_kind` writes only
  `X-LOGOS-ENERGY`, on a repeating event too, and never over a kind already there. An event it cannot tell stays a
  guess.
- **Whose budget.** An event in someone's own calendar counts for them (a private one too, and only for them: no one else's view of their load has it); a Household event for everyone in that
  household; an Other event for no one (there is no "who goes"; an `X-LOGOS-ENERGY-WHO` on an event is ignored).
  An event over several days is a day out each day but one outing (its weight once a week it touches).
- **The rules**, each the person's own, each can be switched off (defaults in brackets): at most n outings a week,
  Monday to Sunday (3); at most n days out in a row (2); at least n weekday evenings free, from 17:00 (2); at least n
  days of each weekend free (1); at least n quiet weekends a month, nothing out on the Saturday or Sunday (1); what a
  big event counts (2); n quiet days after a big event (off; asked when switched on). Days kept free (`rest`) are
  always protected.
- **Off by default.** Settings › Energy budget shows one row, Turn on, which asks two questions first (how many outings a
  week feel right, what is needed after a big day). On, the page shows an agent's suggestion to accept or not (when there
  is one), the rules with one choice list each (Off or a number) and a weekly check-in switch (off), what each kind of
  plan costs you, then Back to the usual numbers and Turn off. Days are kept free from the Calendar's + (a third kind,
  "Keep free", beside Event and Reminder, while the budget is on).
- **Where they are kept.** In the calendar service's own state (`logos-calendar-drafts` volume, table `energy`), one
  row per person, next to the drafts: the service is what checks them, for every agent, and no sandbox can reach it.
  Only the person's own editor key changes them (`set_energy`, from Settings); agents can only `suggest_energy_rules`.
- **The service** (`gateway/calendar_service.py`, the "energy" section):
  - `add_event`, `update_event` (and `accept_draft`) save, then add `energy_warning` ("3 days out in a row, Thu–Sat;
    4 this week (7–13 Dec), your budget is 3") and `energy_note` when the change goes over a rule of anyone it counts
    for. Only rules about the event's own days are said. Someone else's warning starts with their name.
  - `find_free_time` (with `energy`, default normal) gives `free` times inside the budget of the person it plans for
    (a person's agent: its person; the household agent: each of its people), then `also_possible` with what each
    would break.
  - `energy_check` says the same as a save would, saving nothing (the form uses it before saving).
  - `energy_load` (week or month): each week's outings against the budget, days out, free evenings, guesses, rest
    days, each month's free and kept weekends with one to keep, and what is over. Titles (`counted`) only for the
    agent's own person; for anyone else only the shared Household calendar counts (`counts: "shared
    plans only"`): their own calendar is never counted, shown, or the cause of "over", it is for their own agent.
    The same goes for the warning on `add_event`/`update_event`: it warns another person only if the Household
    events alone take them over. Who may be seen follows the calendars an agent has:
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
  and `update` take `energy` (a `who` is accepted but ignored). All with the person's own keys.
- Code: `gateway/calendar_service.py`, `gateway/home.py` (`energy_*`), `gateway/ui/energy.js`, `gateway/ui/calendar.js`.
  Tests: `tests/unit/test_calendar_energy.py`, `tests/ui/checks/calendar_energy.mjs`.

## In Calendar settings

The gear on the Calendar screen opens **Calendar settings** ([calendar.md](calendar.md), "The Calendar screen in the
dashboard"), which holds the everyday choices of the budget:

- **Energy bar**: each week's line on the month, *below the week* (the default), *above the week*, or *hidden*.
  Each person's own (`energy_bar` in their preferences); the day's card and the warnings say the load either way.
- **Every rule** of the energy budget (Outings a week, Days out in a row, Quiet days after a big event and the
  rest) and the **weekly check-in**: the same values as Settings › Energy budget, saved the same way.
- **All energy settings** leads to Settings › Energy budget.
- **The bar counts**: *Outings* against the week's budget (the default), or *Free evenings*: weekday evenings still
  free out of five, amber when fewer than you keep (`energy_bar_shows`).
- **Days not counted**: time off the budget (a holiday, visitors), as first and last day. What happens on those
  days counts for nothing: no rule is broken by it, adding an event there gives no warning, and a week wholly off
  is drawn hatched and says "time off, not counted". Kept in the person's energy settings as `off: [{from, to}]`
  (at most 24, each at most a year); only the person changes it.

## Fewer outings during an event type

Calendar settings › **Fewer outings during**: each event type of your own (for example one that tracks a period,
or a busy spell at work) can lower the budget while it is on: *Usual budget*, *No outings*, or *At most 1–5*.
The days of that type's events, run together, are one stretch; more outings than that inside it is a warning
when adding an event, shows in the week's line and turns the bar amber. The type's name is said to that person
(and their own agent) only: anyone else who sees the load is told the days and the number, never the name.
Kept as `during: {type key: n}` in the person's energy settings.
