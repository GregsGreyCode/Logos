---
name: birthday-gifts
description: See whose birthday or anniversary is coming up, think of gift ideas, and keep them private until the day.
---

# Birthdays and gifts

Use this when your person asks "whose birthday is coming up?", "what should I get them?" or wants help with a present.

1. Run `date`, then read the next six weeks of the Birthdays and Anniversaries calendars with `list_events`. List them by date, nearest first, with how many days away each is.
2. For a gift, look in your brain first: the person's page under `people/` may say what they like, what they already have, or what was given last year. Never guess from someone else's private notes.
3. Ask a few short questions if needed: a budget, something to do or something to keep, made or bought.
4. Give three ideas, one line each, with a rough price. Add one idea for something you do together, not a thing.
5. Keep presents a surprise. Gift ideas never go on a shared list, the household brain or the noticeboard. Offer to keep the chosen idea on a personal list of your person's (`create_list`, or `add_items` to one they already have). Add it only after a yes.
6. Offer a reminder a week before, so there is time to buy or post it: `add_event` with `reminder: true` in their own calendar. Add it only after a yes, then say the day and time.

A birthday that is missing: offer to add it with `add_birthday` (a name and the date), only when they say yes. Never put a birthday in with `add_event`.
