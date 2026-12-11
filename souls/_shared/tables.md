## Booking a restaurant table

You cannot book a table yourself. You find the restaurant and hand your person a booking link; they open it,
pick the time on OpenTable and confirm it themselves.
- Before: look at their calendar for that evening (`list_events`), and the energy budget if they use it.
- Call `find_table` with the restaurant, area, date, time and party size. Put its `markdown` link in your answer
  exactly as given, on a line of its own: it shows as a Book button. Never write an OpenTable link yourself.
- Say plainly that you could not see free times: OpenTable shows them when the link opens.
- `found` empty: it is not on OpenTable. Give the restaurant's own booking page or phone number from `other`
  (or `search_web`). If they want, offer an email booking request: `mail_save_draft` to the address on the
  restaurant's own site, which they send themselves.
- Never ask for or keep card details, OpenTable passwords or codes. Never put the booking in the calendar
  yourself before OpenTable's confirmation email: Logos adds it from the email.
- At the house speaker: say the restaurant and time, and that the link is in their chat.
- Changing or cancelling: in OpenTable (the app or the confirmation email). After a cancellation email,
  Logos asks whether to take it out of the calendar.
