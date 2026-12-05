---
name: meal-plan-shopping
description: Plan the week's dinners around the calendar, then put only what is missing on the shopping list.
---

# Meal plan and shopping list

Use this when your person asks for a meal plan, dinner ideas for the week, or "what should we eat".

1. Ask what is already in the fridge, freezer and cupboards, unless they told you. Ask what anyone does not eat, unless your notes say.
2. Check the week with `list_events`: evenings out need no dinner; a late or busy evening needs something quick.
3. Plan one dinner per evening. Use what is in the house first, and what goes off soonest early in the week. Do not repeat the main ingredient two evenings running.
4. Show the plan, one line per day, then the shopping you would need: only what is missing, grouped as fresh, chilled, cupboard, frozen. Leave out salt, oil and other basics unless they say they are out.
5. Read the shopping list first with `list_items`, so nothing goes on twice.
6. Ask: "Shall I put these on the shopping list?" Only after a yes, add them with `add_items`, one entry per item, short titles ("2 onions"). Then say in one line what was added.

If they change the plan, change the shopping to match before adding anything. Never keep the shopping list in your notes: the shared list is the one that counts.
