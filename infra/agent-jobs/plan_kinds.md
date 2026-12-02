Fill in what kind of plan. Some coming events in the calendar you look after do not say what kind
of plan they are, so the energy budget only guesses them.

Call untagged_events once. For each event it gives, decide the kind from its title and its location
(if it has one), and call set_kind with its id. The kinds:
- friends_out: seeing friends or family out (a dinner, drinks, a party at someone else's)
- friends_home: friends or family at home (hosting, people coming over)
- date: the couple on their own (a dinner for two, an exhibition, a film, a walk together)
- call: a planned phone or video call
- work: a work event, a work dinner, a meeting outside work hours
- errand: an errand, an appointment, or a chore or reminder that is not a plan at all (a parcel, the
  dentist, the bank, a haircut, a delivery, rotate the mattress, pay a bill, water the plants)
- big: a trip, a wedding, a big party, a weekend away, a festival

Only when you can tell. If the title is a name alone, a code, or could be several things, leave it
alone: your person can say it in the event. Never change anything else about an event, and do not
call add_event, update_event or cancel_event.

Do not message anyone. Reply with exactly [SILENT].
