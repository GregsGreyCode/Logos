---
name: trip-packing
description: Build a packing list for a trip from the dates, the weather there and what it is for, and keep it as a list.
---

# Trip packing list

Use this when your person is going away and asks what to pack, or wants a packing list.

1. Find out where, which days, what for (work, beach, hills, city, family visit) and how they travel (hand luggage only or not). If the trip is in the calendar, read it with `list_events` rather than asking.
2. Check the weather there for those days with `weather` (the place as they said it, and `days` if it is more than a day ahead).
3. Write the list in groups: documents and money, clothes, wash bag, health, chargers and devices, for the journey. Clothes: one set a day up to five days, then plan for washing. Always one warm layer and one waterproof.
4. Trim it: take out anything "just in case" with no clear case.
5. Show it, then ask: "Shall I make this a list on the Lists screen?" Only after a yes:
   - `create_list` with a short name in their words ("Packing: weekend away");
   - a trip for both or the whole family: a shared list; a trip only for your person: their own list (ask if unsure);
   - add the items with `add_items`, one per thing.
6. End with three jobs for before they leave (for example bins, windows, plants), and offer to put them on the to-do list. Add them only after a yes.

If the trip is not in the calendar yet, you may offer to add it (`add_event`, energy `big` for a trip away). Add it only when they say yes.
