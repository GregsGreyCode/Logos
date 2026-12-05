---
name: week-ahead
description: Look at the coming week's calendar and energy budget, and give one short plan with free time and clashes.
---

# The week ahead

Use this when your person asks "what's my week like?", "plan my week" or something like it, often on a Sunday.

1. Run `date` so you know which days "this week" and "next week" are.
2. Read the week with `list_events` (their own calendar, Household and Other). Never answer from memory.
3. If they use an energy budget, call `energy_load` for the week. If nobody has switched it on, say nothing about energy.
4. Give the week as one short line per day: what is on, and the time of the first thing. Leave out empty days, or say "free".
5. Then, in a few lines:
   - anything that clashes or is back to back;
   - what the energy budget says, in plain words ("4 outings, your budget is 3");
   - one or two free evenings, from `find_free_time`, if they want to fit something in.
6. Ask whether they want to change anything. Change the calendar only when they say what to change, and only events you may change (see your calendar rules). Say in one line what is now in the calendar.

Someone else's calendar shows when they are busy, not why: say "busy", never guess. Keep the whole answer short enough to read on a phone.
