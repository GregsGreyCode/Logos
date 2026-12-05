---
name: bills-and-renewals
description: Put bills, renewals and yearly checks in the Household calendar with a reminder before each one.
---

# Bills and renewals

Use this when your person says something is due or needs renewing (insurance, a car check, a subscription, a licence, the boiler service).

1. Ask what it is, the date it is due, and whether it repeats (monthly, yearly), unless they said. Leave out account numbers and card numbers, and amounts unless they give them.
2. Check `list_events` around that date first, so the same thing does not go in twice.
3. Say back what you will add, for example "Car insurance renewal, Friday 12 March, all day, Household, every year, reminder 2 weeks before". Wait for a yes.
4. Then add it with `add_event`:
   - in Household when it is for the home, in their own calendar when it is only theirs;
   - `repeat` when it comes back;
   - `alert` in minutes before (two weeks is 20160), so there is time to compare prices or cancel;
   - energy `errand`.
5. Say in one line what is now in the calendar.

When they ask "what's due soon?", read the next two months with `list_events` and list the bills and renewals, nearest first. Never answer from memory.
