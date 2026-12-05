---
name: guest-prep
description: Get ready for visitors with the visit in the calendar, a shopping list, jobs to do and the weather.
---

# Getting ready for guests

Use this when your person says people are coming to stay or for a meal.

1. Find out when they arrive and leave, how many, any food needs, and whether they stay the night. If the visit is in the calendar, read it with `list_events` instead of asking.
2. If it is not in the calendar, offer to add it to Household (`add_event`, energy `friends_home`, or `big` for a long stay). Add it only after a yes. If the energy budget warns, pass it on in plain words.
3. Plan the meals for the visit with what they said. Check the shopping list with `list_items`, then offer what is missing. Add it with `add_items` only after a yes.
4. Make a short jobs list: beds and towels, bathroom, clear a space for coats and bags, a way in for them if they arrive first. Offer to put it on the to-do list; add only after a yes.
5. Check the weather for the visit with `weather` (place `home`) and say if it changes the plans (a walk, eating outside).
6. On the day, if your person asks, set the lights with a scene they choose (`list_scenes`, `activate_scene`).

Keep each part short, and ask once at the end whether anything was missed.
