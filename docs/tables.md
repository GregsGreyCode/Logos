# Booking a restaurant table

Your agent finds a restaurant on OpenTable and hands you a booking link. You open it, pick the time and confirm on
OpenTable yourself. Logos books nothing and never contacts OpenTable.

```
you ask --> agent --find_table--> web reader --search--> search engines (restaurant and area only)
                                       |
                                       '--> link built by Logos: <restaurant page>?covers=2&dateTime=2026-12-12T19%3A30
agent's answer: [Book 19:30 for 2 at The Example Arms](link)  -->  the chat shows a Book card  -->  you open OpenTable
```

## The tool

`find_table(restaurant, area, date, time, party)` is a tool of the web reader (docs/web-reader.md), for the agents
that have the web: each person's own agent, never the household agent.

- **Checked first:** the date is today up to 365 days ahead, the time is `HH:MM`, the party is 1 to 20, the name is 2 to
  100 characters and the area at most 60. The restaurant and area pass the privacy filter like a search.
- **Searched:** through the same search engines as `search_web` (a search on `site:` the household's OpenTable, then
  once more with "opentable"). It counts as a search, and has its own cap of 40 a day.
- **Kept:** only a restaurant's own page on OpenTable: `https` on exactly the household's OpenTable site (by country:
  the UK, Ireland or the US site; the UK one when none is set), at `/r/<name>` or `/restaurant/profile/<number>`.
  Look-alike hosts and any other path are dropped.
- **The link is built by Logos**, never typed by the model: the page's own address with its query and fragment removed,
  and the party and the time added. `LINK_SHAPE` in `gateway/web_service.py` says how (`covers` and `dateTime`; the
  older `partysize` and `datetime` is one switch away).
- **The answer:** up to three restaurants (`name`, `page`, `link`, `markdown`), up to three results from other sites
  (`other`, which `read_page` may then open), and a fixed note: not booked, free times not checked.
- **The log** says how many were found, never the restaurant, the area, the day or the party.
- `read_page` refuses any OpenTable address: OpenTable's terms do not allow automated reading.

Free times are not checked: OpenTable shows them when the link opens. A restaurant that is not on OpenTable gives
`found: []`; the agent then gives its own booking page or phone number, or offers an email request as a draft in
the person's mailbox (docs/mail.md; the person sends it).

## The Book card in the chat

A link of exactly that shape in an agent's message shows as a Book card (`gateway/ui/util.js`, `tableOf`): the time, the
day and the number of people are read from the link itself, so what the card says is what OpenTable opens with. The
restaurant is the words of the link. Any other link, or a link with a bad time or party, stays an ordinary link. A
message of your own is never turned into a card. At the house speaker the link goes to the chat, and the card is there.

## After the booking

Nothing is put in the calendar before OpenTable's confirmation email. The calendar-from-email job
(docs/calendar.md, "From email") then does the rest:

- **Confirmation:** a booking in the person's name goes into their own calendar, or Household when the email shows
  it is for the household together. Title "<Restaurant> (table for n)", two hours long unless the email says otherwise,
  the energy kind friends out (or a date), the note "Booked on OpenTable. Change or cancel in OpenTable or from its
  email.", and **one phone alert two hours before** (`alert: 120`). No confirmation number, link, phone number or card
  detail is kept.
- **Changed:** the new time updates the event (or is suggested, as for any email that moves an event).
- **Cancelled:** nothing is cancelled by itself. If the booking is in the calendar, the chat gets one line, "<Restaurant>
  cancelled your table, <day>. Take it out of your calendar?", and a yes takes it out.
- **Changing or cancelling** a booking is done in OpenTable (its app or the confirmation email). Logos keeps no manage link.

## Permissions and approvals

- **Settings › Permissions › Websites › Restaurant booking links:** No access or Suggest (the default). No access, or
  No access to Search and read the web, takes `find_table` away (`web.tables`; the reader's config says `"tables": "none"`).
- A link is not an action, so it asks for no approval. In a turn that read the web, adding to Household or saving an
  email draft still waits for Allow (docs/web-reader.md, "After reading the web"); `find_table` counts as reading the web.
- OpenTable is listed in Settings › Sites as not needed: an agent never reaches it directly.

## Not built

The agent completing the booking itself is not built: OpenTable's terms bar automated booking and its booking API is for
partners only.
