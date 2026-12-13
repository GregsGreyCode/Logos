# Side panels (Compare; phase 2: the agent makes them)

A panel is a working surface that sits beside a chat and is kept by Logos, not in the chat. Phase 1 has one kind,
**Compare**: offers from the shop reader (docs/shopping.md) side by side. Nothing is stored but ids: a Compare holds
2 to 6 offer ids (1 to 6 after a column is removed), a note of up to 120 characters on each, and which one is suggested.
Every column is drawn from Logos's own record of its offer, as the chat's card is.

## Where it is

- **Wide screen** (1200 px wide and more than 500 tall): a column to the right of the chat. 640 px for Compare, at least
  360, at most 45% of the window and never so wide that the chat falls under 520 px. A grip on its left edge resizes it
  (kept in this browser, `logos.col.panel`; double click or Home puts it back). Where the pinned chats list would leave the
  chat under 520 px it is tucked while the panel is open (not remembered).
- **Narrower or short**: a full-screen sheet. Back, Escape and the ✕ close it.
- **One right-hand slot**: opening a panel closes a chat beside it (from 1800 px; one address change), and opening a
  chat beside closes the panel.
- Opening or closing keeps the chat's place: the last message in view stays put.

## What is kept, and where

The open panel is not in the address: every address change redraws the screen. It is kept in this browser per chat
(`logos.panel.<room>|<thread>`); a wide screen opens it again by itself. A link may carry `?panel=pn_…` once; it is read
and taken out of the address. Storage and rules: `gateway/panel_kinds.py`, `gateway/panels_api.py`.

## Making a Compare

- A reply with two or more offer cards: on a wide screen a tap on a card or on Details makes (or reopens) the person's
  Compare for that message, with that column in view, instead of the popup. One per message (`from_event`).
- On a phone, or a window too narrow for the column, the cards and their popup are as before and a small **Compare** link
  under the cards opens the sheet.

## In the panel

Header: kind, title, "Changed by Sam · 14:02", Undo, ⋯ (Versions, Delete), ✕ (closes the view only). In a group one
line says everyone in the group sees it. Rows: picture, name, price (list price struck), delivery, rating, choices, the
first warning, a note (editable), and Buy at shop, See it and Details per column. An expired offer says so. ✕ on a
picture takes a column out.

Versions lists the changes (newest first) with Restore, which makes a new version. Delete asks first, and is offered only
to those who may (group admins; the person in a 1:1 agent chat).

## Live and edits

While the panel is visible it asks for changes every 4 seconds (30 in a background tab). A person's edits are shown at
once and sent 600 ms after the last one as `{v, ops}`. On a 409 the copy on screen is replaced by the server's and the
person's edit is sent again on top: for the same item the person's wins (the agent's stays in Versions) and the column
flashes.

## The agent's panels (phase 2)

An agent in a sandbox with the web tools (`logos-panel` plugin, `souls/_shared/panels.md`) has two tools:
`panel_show("compare", title, {offers: [{id, note?}], pick?})` and `panel_read(id)`. They post to
`POST /api/v2/agent-panels` (`gateway/agent_panels.py`, sandbox rule `agent_panels`, one path) signed with the agent's own
token (`LOGOS_PANELS_TOKEN`, `LOGOS_PANELS_URL`). The room and thread are hermes's session, never the model's words. Logos
checks that the agent has joined the room (its own login, 30 s cache), that every offer exists (Logos's record, else the
reader's memory) and is this agent's own, and the limits: 30 writes a minute, 60 new panels a day, 64 KB a request. The panel
has `made_by` = `updated_by` = the agent (shown as "agent"). Logs hold id, kind and version only; no offer address is read
or kept. If Logos does not answer the tool returns a plain sentence and the turn goes on.

**The chip.** After `panel_show`, `post_tool_call` posts, from the agent's account and threaded like web-confirm's questions,
`{"msgtype": "m.notice", "body": "Comparison: <title>", "org.logos.panel": {"id": "pn_…", "kind": "compare", "v": 1}}`. The
chat (`chat-mx.js` `panelChip`) trusts the field only when the sender is one of the chat's agents and the id is
`pn_` + 24 hex (as `confirmAsk` trusts `org.logos.confirm`); anything else is just its words. It draws a chip: kind icon,
kind ("Comparison"), the title from Logos, `›`, and "Updated hh:mm" when `v` is above 1. A tap opens the panel (docked from
1200 px, else the sheet).

**Auto-open.** Only on a docked layout (1200 px and 501 px tall, no chat beside). A chip opens its panel by itself when it
is the newest chip in the view, was not there at the page's first draw, and is under two minutes old. A phone, a narrow
window, an old chip and a chip already there when the chat was opened never do.

## Tests

`tests/unit/test_agent_panels.py` (token, room, offers, limits, logs), `test_panel_plugin.py` (session to room and thread,
chip, failing soft), the chip in `tests/ui/checks/panel_chip.mjs` (`window.__mx.addChip`, `localStorage fake.chip`, and
`POST /__panels {make: …}` in serve.py).


`tests/ui/checks/panel_compare.mjs`, `panel_phone.mjs`, `panel_layout.mjs`; the panel is also a route in
`looks_nothing_vanishes.mjs`. `tests/ui/serve.py` fakes the API (`/api/v2/panels*`) in memory; `POST /__panels` resets it
or makes an edit as the agent.
