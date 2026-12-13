# Side panels (phase 1: Compare)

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

## Tests

`tests/ui/checks/panel_compare.mjs`, `panel_phone.mjs`, `panel_layout.mjs`; the panel is also a route in
`looks_nothing_vanishes.mjs`. `tests/ui/serve.py` fakes the API (`/api/v2/panels*`) in memory; `POST /__panels` resets it
or makes an edit as the agent.
