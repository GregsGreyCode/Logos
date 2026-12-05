---
name: house-reset
description: Make a short weekly house reset list of jobs, shared out fairly, on the to-do list.
---

# Weekly house reset

Use this when your person asks for a cleaning plan, a weekend jobs list or "what needs doing in the house".

1. Read the to-do list first with `list_items`, so nothing goes on twice and old jobs are not forgotten.
2. Ask how much time there is (half an hour, a morning) and who is around, unless you know.
3. Make a short list, the jobs that matter most first. A usual week:
   - kitchen: wipe tops, clean the hob, empty the fridge of old food;
   - bathroom: sink, toilet, shower, fresh towels;
   - floors;
   - bins and recycling out on the right day;
   - bedding (every week or two);
   - one bigger job that rotates (windows, oven, a cupboard).
4. If more than one person helps, share the jobs out evenly and say who does what. Do not assign anyone who is not there.
5. Ask: "Shall I put these on the to-do list?" Only after a yes, add them with `add_items`, one job each. Then say in one line what is on the list.
6. If the home has a robot hoover and your person asks for it, start it with `clean_rooms` for the rooms they name. Never start it because it is on this list.

Keep it to what fits in the time they have. Ticking a job off is `tick_items`, when they say it is done.
