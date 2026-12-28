# Phone notifications

Logos's web app on an Android phone (opened from its home-screen icon in Chrome) shows a notification
for each new message that Matrix says should notify you (your agents' replies and briefings, and the
people and agents in your groups), and for the other kinds of notification set to **Alert** in Settings ›
Notifications: requests (renames, homelab approvals), sites an agent wants to reach, a speaker safety alert
or voice print, permission and agent changes, event alerts and reminders, timers, calendar suggestions,
birthdays, agent problems, homelab widget problems, changes to your account, drafts to send (and a reply
that was not sent) and, for whoever manages Logos, Logos health (`push.send_to`). Android is what has been
tried; an iPhone (Safari web push) is handled in the code but not tried on a real phone. Some kinds never reach
a phone: brain changes, and Skills worth sharing, Logos's suggestion to share a skill (docs/skills.md).

A notification says **who** wrote (and the group's name). For an **agent's** reply it also says
**what**: the agent hands Logos the first words as it sends them (see "What an agent said" below).
A **person's** message stays "New message": messages are end-to-end encrypted, and Logos cannot
read them. Whoever chose private alerts in Settings gets only "Logos · New message". Tapping a
notification opens that chat. A new message from the same chat replaces the earlier notification, and opening the chat
in Logos removes it.

## Turning it on

Settings › Notifications › **Phone notifications**: switch it on, on each phone. The phone asks for
permission once. **Send a test** checks that it works. Switching it off removes the phone. The browser
must be connected to the chat first (Settings › Chats & devices). Each kind of notification is Alert,
Quiet or Off further down the same page.

## How it works

```
message ──► Matrix server (Continuwuity) ──push rules──► POST /_matrix/push/v1/notify
                                                         (the dashboard, on the Docker bridge)
            gateway/push.py: who wrote + room ──Web Push, encrypted to the phone──► Google's push
            service ──► the phone's service worker (gateway/ui/sw.js) shows the notification
```

1. **Turn on** (`gateway/ui/push.js`) has four steps:
   1. The phone asks for permission.
   2. It subscribes to Web Push with Logos's public key (`GET /api/v2/push`).
   3. It posts the subscription to `POST /api/v2/push/subscribe`. Logos keeps it in `push.db`
      beside `auth.db`, under a random **pushkey**.
   4. It registers that pushkey on your Matrix account as an HTTP pusher (`app_id` `logos.web`)
      whose gateway is `http://<docker bridge>:<dashboard port>/_matrix/push/v1/notify`.
2. **When a message notifies you,** Matrix posts to that gateway. Only the Docker bridge and this
   machine may post there. For each Logos pushkey in the request, `gateway/push.py` builds:
   - the title (the group's name, or the sender's name);
   - the text: an agent's first words when it handed them over, otherwise "New message" or
     "N new messages";
   - a link to `#/chat/room/<room>?event=<event id>`, which the app turns into the agent's chat or the group, scrolled to
     that message and lit for a moment (it goes back through the room for it; the id is not secret, the words never go
     in the link). The alert also names the conversation the message is in (`conv`: the thread's first-message id, or `main`),
     which the app uses to open the chat on it (docs/matrix-chat.md). Tapped with Logos already open, that window comes forward and goes there; no second window.

   It then sends an RFC 8291 (aes128gcm) Web Push signed with VAPID (RFC 8292). The VAPID key
   lives in `push-vapid.pem`, owner-only, beside `auth.db`. Its contact is
   `mailto:push@logos.invalid`, so no one's address leaves the machine.
3. **When a phone's subscription ends,** the push service answers 404 or 410. Logos marks the phone gone and
   sends it nothing, but keeps its pushkey, and so its Matrix pusher, for 30 days: see "A phone that is gone".
   After that the next message returns the pushkey to Matrix as rejected, and Matrix drops the pusher.
4. **When a room is read,** Matrix sends just its unread count, and Logos sends nothing. Android
   shows a generic notice for any push that shows nothing, so the page clears the notification when
   the chat is opened instead.

## A phone that is gone

Chrome can end or swap a phone's subscription. Alerts to that phone then stop until it has a new one; the messages are in
the chat all the same. An alert missed meanwhile is not sent again. The phone gets a new subscription in two ways:

- **By itself, with no page open.** The service worker (`sw.js` `renewPush`) subscribes afresh and gives Logos the new
  subscription under the same pushkey (`POST /api/v2/push/renew`), so the Matrix account needs no change. It runs when
  the browser says the subscription changed (`pushsubscriptionchange`) and when the browser lets an installed app look in
  (periodic background sync, asked for every 6 hours; Chrome decides when, and whether at all). It needs the server in
  reach and the person still signed in. Neither is certain on a given phone, so the second way stays.
- **When Logos is opened** or comes back to the screen (`push.js` `heal`, at most once an hour, or after a minute if it failed).

While the phone is marked gone, neither hands in the subscription that ended, which Chrome may still hold. The route needs
the person signed in. It takes no CSRF token, which a worker cannot read: the pushkey stands in for it, random and known
only to that person's login and devices and the Matrix server.

**What did not get through, and phones turned on or renewed,** is kept in `push.db` for 90 days, with the time, person and device, never what the alert
said: `refused` (with the push service's status and reason), `unreachable`, `gone`, `missed` (an alert for a phone that
is gone), `renewed` and `on`. To list the newest 200: `venv/bin/python -m gateway.push <data folder>`. An alert the push
service accepted may still not be shown by the phone; that is not known here.

## What an agent said

```
agent sends a reply ──► Matrix server ──push──► dashboard waits up to 2.5 s for ─┐
      └─ logos-alert-text plugin ──POST /api/v2/alert-text──► the reply's words ──┴─► the alert
```

- **Who can hand words over.** Each agent's plugin (`infra/agent-plugins/logos-alert-text`) posts
  `{agent, token, event_id, text}` after its message is sent. The token is an HMAC of the agent's
  name under `~/.config/logos/alert-text.key` (owner-only), so Logos checks it without reading the
  agent's files. The sandbox policy (`alerts`) lets the agent reach only that one path, POST only.
- **Only its own messages.** The words are used only when Matrix says the message's sender is
  `@<that agent>-agent`. An agent cannot put words in another agent's or a person's alert.
- **Kept briefly.** Logos keeps the first 180 characters (Markdown marks removed, cut at a word)
  in memory for two minutes, for the push that follows. Never on disk, never logged.
- **When it doesn't arrive.** If the words come too late, or the plugin can't reach Logos, the
  alert says "New message". A reply is never delayed or stopped by this.
- **Only text.** Photos, files and voice notes keep the plain alert. Edits notify nobody.
- **The privacy trade.** The agents run on this server, so their replies are written here anyway:
  this adds no new place the text lives. On its way to the phone, the alert is encrypted to that
  phone (RFC 8291), so Google's push service cannot read it.

### An answer still being written

An agent that writes its answer into the chat as it comes (docs/streaming.md) first sends a word or two, then edits
that message; edits alert no one. So the alert waits for the answer:

- The plugin's note carries `state`: `writing` (with the words so far, until 400 characters have gone), then `done`
  with the opening words, or `drop` for a message that gets no alert of its own. It knows from hermes's stream
  consumer, whose `run` ends in every case: finished, stopped, cancelled or failed.
- `push.py` answers the Matrix server at once and holds the alert (`alert_text.Writing`) until `done`, **two minutes
  at most** (`HOLD_S`), then sends the opening words as they are by then. Mutes, quiet and private alerts are read when
  it is sent. Logos stopping sends what it holds.
- **One alert per answer.** Words before a tool ("Let me check the calendar.") are dropped when the answer follows
  within the two minutes; if nothing follows, they are the alert. The second message of a very long answer is dropped.
- A chat muted but for mentions looks for your name in the opening words, not only in the first one.
- A message sent whole has no `state` and alerts at once.

### Not built: what a person wrote

Showing what **people** write would need the phone's service worker to decrypt the message with the phone's own
Matrix keys. Not built: the worker and an open tab would both write to one key store, and Android gives a push
only a few seconds.

## Not for the chat you are reading; muting one chat

- **The worker also keeps a copy of the app** for when the server is out of reach; what makes opening quick is
  the browser's own copy (docs/opening.md).
- **The chat on screen gets no notification.** When a push arrives, the service worker (`gateway/ui/sw.js`)
  asks each Logos window that is on screen, over a `MessageChannel` with a 450 ms limit, whether it shows
  that very chat and has the focus (`push.js` `showing`). If one says yes, nothing is shown. Chrome asks a
  `userVisibleOnly` push for a notification only when no window of the site is in the foreground, so this
  is allowed; "show it and close it at once" is not used, because Chrome counts the notifications still
  open when the push is handled. If Chrome ever shows its own "updated in the background" notice
  (tag `user_visible_auto_notification`), the page closes it along with the chat's own.
- **Opening a chat clears it.** Notifications are tagged by room, so a newer one replaces the last one.
  Opening a chat, or coming back to it, closes that room's notifications. Opening Notifications
  closes the ones that link there on that device, and takes back the rest (below). No app badge is set.
- **An alert is taken back when what it was about is over**, on every phone of the person. `push.send_to` notes
  each alert it sends by its tag (`push-shown.json` beside `push.db`, the newest 200 for each person), and
  `push.take_back` sends `{"clear": <tag>}` for it, which the service worker answers by closing that
  notification. This happens when a request is answered (a homelab or rename request for all its approvers, a
  site request for the person who answered, and for everyone once no agent's part of it still waits), a calendar suggestion is added or discarded, a ringing timer is
  stopped, and when anything the two-minute watch alerted for is gone (`notify_watch.withdraw`: a problem over, a
  suggestion or a draft no longer waiting, once its service has answered). Looking at Notifications takes back
  every alert still out for that person (`POST /api/v2/push/looked`), several tags to a push. Opening any other
  screen takes back the alerts that lead to it (the same route with `{at: "#/…"}`; `push.same_screen`: the same
  path, and the same `?…` when the alert's link has one), since `send_to` also notes where each alert leads;
  the page asks on arriving at a screen an alert still out leads to (`alerts` of `GET /api/v2/notifications`)
  or coming back to the page there, never on its minute's count. On that
  screen a notification that leads there is also read (`notify.js` `visited`), unless it needs an answer.
  Reading a notification, or all of them, takes its alert back as well. Chat messages are
  not among these: their alert goes when the chat is opened on that device. None of this reaches Apple's push
  service, which ends a subscription whose pushes show nothing: on an iPhone only the page closes alerts (a chat's
  when it is opened, those that link to Notifications or to another screen when that is opened, a draft's with its draft), and any other
  stays until it is swiped away or tapped.
- **Muting one chat** (**Mute this chat** in the ⋯ menu of an agent's chat (on its row in the chats column from 1100 px), a group's ⋯ menu, or a long press on it in the Chats list; a muted chat shows a struck-through bell in its header): for 1 or 8
  hours, until your morning, until you turn it back on, or only when you are mentioned. This is kept
  with your login (`chat_mutes`, `gateway/notify_prefs.py`), and `handle_notify` follows it. Messages are
  end-to-end encrypted, so "mentioned" comes from three places: the Matrix server's highlight (in
  unencrypted rooms only), an agent's own words (above), or a note from the sender's Logos page
  (`POST /api/v2/push/mentions`) naming the people a message names or answers. The note never holds
  the words. It is used only when the Matrix server says the message came from that same person.
  Notifications items, such as requests waiting on you, follow Settings › Notifications and not the
  chat's mute.
- **Muting a kind from a notification.** A notification opened on the Notifications page has **Mute…**: a sheet
  of the choices of the line of Settings › Notifications it belongs to (Alert, Quiet and Off, or Show and Off
  for a kind that never alerts; a kind without Off offers only Alert and Quiet, with its reason when it has one). It saves the same choice as that page
  (`notify_levels`; a shared change follows `conversations_off`). The cards under Needs you have no Mute.
- **Pulling down marks what was seen.** On the Notifications page of a phone, pulling down refreshes the list and
  marks the updates on the screen that are still new as read, so their rings go, on every device. Nothing leaves
  the list: it shows the week, read or not. A message stays new until it is read, and everything under Needs you
  stays until it is answered.

## At the house speaker

`logos-speaker-chat` posts each exchange at the house speaker in the agent's chat: a notice (`m.notice`)
when it was answered aloud, a normal message when the answer came too late. Matrix's own
`.m.rule.suppress_notices` would keep notices quiet, but the rooms are end-to-end encrypted: the server
sees only `m.room.encrypted`, so the rule cannot tell a notice from a message. Instead:

- **The note says it is one.** The post goes through the agent's send, which `logos-alert-text` wraps; its
  note to Logos (above) also carries `speaker: {who, late}` from the message's `org.logos.speaker`. Logos
  turns `who` (the name the speaker recognised) into a login, only when exactly one person has that name,
  and keeps it with the words for two minutes.
- **Settings › Notifications › At the house speaker**: Alert, Quiet (the default) or Off.
  `notify_prefs.speaker_chat_alerts` decides per person:
  - Off: never.
  - Your own exchange: never (you were there), but a late answer alerts you at Alert and at Quiet.
  - Someone else's, or a voice not recognised (no login): only at Alert.
  - A pause and a muted chat hold it back as any other alert.
- **Off also leaves it out of Notifications** (the page, `notify.js`, by `hidden`). It stays in the chat: a
  message cannot be taken out of a chat. A notice is not counted as unread there; a late answer is.
- **Without the note** (an older agent, Logos not reached in time): treated as any agent's message.

## An agent that is down

A restart Logos made itself (a settings change, a model switch) shows in Notifications and does not alert the phone;
an outage nobody explained does. A Logos update shows nothing at all, unless an agent is still down 5 minutes after
the update ended: then it is a problem and alerts (at Alert) like any other. See [agent-jobs.md](agent-jobs.md), "An
agent that is down: planned or not, and its history".

## The AI computer off

Part of "Problems with an agent" (Quiet unless chosen). Notifications has **one line a day** for the off periods
that are over ("AI computer was off 3 times", "5.2 h in all"; with one, its times), kept in place as the day goes
on (id `ai-day:<date>`, in the time zone of the person's own agent); opening it lists each period. An outage still
going on is its own live line, red, never under Needs you nor on the bell. Built from the on/off record
(`ai-events.json`) by `ai_items` in `gateway/dashboard_api.py`, so nothing older needs changing.

At **Alert**, the phone hears of it only once an outage has lasted **30 minutes** (`AI_OFF_ALERT_S`), and **once a
day at most** (`notify_watch.py`: its cool-down key is the day, `ai-off:<date>`): the PC is often off on purpose, and
short gaps (a reload, a reboot) never buzz. The day's line never alerts. Settings › Health ("Logos health") has its
own alert for the AI computer and is not changed by this.

## The Matrix server's setting

Continuwuity refuses to call private addresses by default (`ip_range_denylist`). Logos keeps that
default but leaves out `172.17.0.0/16`, the Docker bridge where the dashboard listens
(`gateway/matrix_host.py` `IP_DENYLIST`). With federation off, push is the only thing the server
sends out. The deploy restarts the Matrix server when its settings change; chat reconnects within
seconds.

## Checked

- **Unit tests** (`tests/unit/test_push.py`):
  - encryption, checked against an RFC 8291 decryption written separately in the test;
  - the VAPID signature;
  - the key file is owner-only;
  - subscriptions;
  - what a notification says, and that message content never appears in it;
  - only the bridge may post;
  - a gone phone keeps its pushkey, renews itself, and is rejected after 30 days;
  - every refusal is kept, without words or addresses;
  - a read room sends nothing.
