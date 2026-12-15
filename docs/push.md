# Phone notifications (F37, 22 Nov 2026)

Logos's web app on an Android phone (opened from its home-screen icon in Chrome) shows a notification
for each new message that Matrix says should notify you (your agents' replies and briefings, and the
people and agents in your groups), and for the other kinds of notification set to **Alert** in Settings ›
Notifications: requests (renames, homelab approvals), sites an agent wants to reach, a speaker safety alert
or voice print, permission and agent changes, event alerts and reminders, timers, calendar suggestions,
birthdays, agent problems, homelab widget problems, changes to your account, drafts to send (and a reply
that was not sent) and, for whoever manages Logos, Logos health (`push.send_to`). iPhone is not supported
for now (22 Nov). Some kinds never reach a phone: brain changes, and (16 Dec) Skills worth sharing, Logos's
suggestion to share a skill (docs/skills.md).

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
     in the link). Tapped with Logos already open, that window comes forward and goes there; no second window.

   It then sends an RFC 8291 (aes128gcm) Web Push signed with VAPID (RFC 8292). The VAPID key
   lives in `push-vapid.pem`, owner-only, beside `auth.db`. Its contact is
   `mailto:push@logos.invalid`, so no one's address leaves the machine.
3. **When a phone is gone,** the push service answers 404 or 410. Logos then forgets that phone and
   returns its pushkey to Matrix as rejected, so Matrix drops the pusher.
4. **When a room is read,** Matrix sends just its unread count, and Logos sends nothing. Android
   shows a generic notice for any push that shows nothing, so the page clears the notification when
   the chat is opened instead.

## What an agent said (23 Nov 2026, option 1)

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
  alert says "New message", as before. A reply is never delayed or stopped by this.
- **Only text.** Photos, files and voice notes keep the plain alert. Edits notify nobody.
- **The privacy trade.** The agents run on this server, so their replies are written here anyway:
  this adds no new place the text lives. On its way to the phone, the alert is encrypted to that
  phone (RFC 8291), so Google's push service cannot read it.

### An answer still being written (15 Dec 2026)

An agent that writes its answer into the chat as it comes (docs/streaming.md) first sends a word or two, then edits
that message; edits alert no one, so the alert said "Sure". Now the alert waits for the answer:

- The plugin's note carries `state`: `writing` (with the words so far, until 400 characters have gone), then `done`
  with the opening words, or `drop` for a message that gets no alert of its own. It knows from hermes's stream
  consumer, whose `run` ends in every case: finished, stopped, cancelled or failed.
- `push.py` answers the Matrix server at once and holds the alert (`alert_text.Writing`) until `done`, **two minutes
  at most** (`HOLD_S`), then sends the opening words as they are by then. Mutes, quiet and private alerts are read when
  it is sent. Logos stopping sends what it holds.
- **One alert per answer.** Words before a tool ("Let me check the calendar.") are dropped when the answer follows
  within the two minutes; if nothing follows, they are the alert. The second message of a very long answer is dropped.
- A chat muted but for mentions looks for your name in the opening words, not only in the first one.
- A message sent whole has no `state` and alerts at once, as before.

### Later: option 2, the phone reads the message itself

Option 2 would also show what **people** write (one person writing to another, a group), which option 1
cannot: only the phone has the keys. The service worker would fetch the event and decrypt it with
the phone's own Matrix keys. Not built, because:

- **Two writers on one key store.** The keys live in the app's IndexedDB. The service worker and an
  open tab would both use them, and two writers can corrupt the store. The result is "Unable to
  decrypt" messages, which are hard to recover from. Other Matrix apps have had this class of bug in their
  own notification code.
- **A few seconds of budget.** Android gives the worker a few seconds per push, and it would need to
  load the crypto code (several MB of WASM), open the store, fetch and decrypt. When it is too slow,
  Chrome shows its own "This site has been updated in the background" notice.
- **Keys that arrive late.** A key can be missing (just after signing in, or when it is shared late),
  so it would still need the "New message" fallback.
- **Hard to test.** It depends on real push timing on a real phone.

If built, the safe shape is likely: the worker decrypts **read-only** (never writes to the key store;
a key it lacks means "New message"), with a hard time limit, and only when no tab is open. Option 1
would stay for agents, since it needs no keys on the phone.

## Not for the chat you are reading; muting one chat (1 Dec 2026)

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
  closes the ones that link there. No app badge is set.
- **Muting one chat** (**Mute this chat** in the ⋯ menu of an agent's chat (on its row in the chats column from 1100 px), a group's ⋯ menu, or a long press on it in the Chats list; a muted chat shows a struck-through bell in its header): for 1 or 8
  hours, until your morning, until you turn it back on, or only when you are mentioned. This is kept
  with your login (`chat_mutes`, `gateway/notify_prefs.py`), and `handle_notify` follows it. Messages are
  end-to-end encrypted, so "mentioned" comes from three places: the Matrix server's highlight (in
  unencrypted rooms only), an agent's own words (above), or a note from the sender's Logos page
  (`POST /api/v2/push/mentions`) naming the people a message names or answers. The note never holds
  the words. It is used only when the Matrix server says the message came from that same person.
  Notifications items, such as requests waiting on you, follow Settings › Notifications and not the
  chat's mute.

## At the house speaker (2 Dec 2026)

`logos-speaker-chat` posts each exchange at the house speaker in the agent's chat: a notice (`m.notice`)
when it was answered aloud, a normal message when the answer came too late. Matrix's own
`.m.rule.suppress_notices` would keep notices quiet, but the rooms are end-to-end encrypted: the server
sees only `m.room.encrypted`, so the notices reached phones like any message. Now:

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
  message cannot be taken out of a chat. A notice was never counted as unread there; a late answer is.
- **Without the note** (an older agent, Logos not reached in time): an agent's message, as before.

## An agent that is down: planned or not, and its history (14 Dec 2026)

Before, an agent being recreated (a deploy takes about a minute for each) showed "is not running" as a problem,
alerted the phone, and left no trace once it was back.

- **The marker.** `gateway/agent_outages.py` keeps `agent-outages.json` beside `routines.json`. `AgentRuntime.up`
  sets `{agent: {reason, since}}` as it starts to recreate a sandbox and clears it when it ends, so every path that
  recreates an agent is covered: the deploy (`scripts/logos-deploy` sets `LOGOS_RESTART_REASON=update`), Apply on the
  agent's settings (`settings`), Settings › Permissions restart (`permissions`), the testing ground's model switch
  (`model`), the revive after a reboot (`reboot`), Start of a stopped agent (`start`); anything else is `restart`.
  `scripts/logos-agent up` reads the reason from `LOGOS_RESTART_REASON`. A marker expires after 10 minutes: an
  agent still down then is a problem again, and alerts, so a crashed deploy cannot hide a real outage.
- **In Notifications.** While the marker holds: "Gary's agent is restarting for an update" (`agent_restarting`,
  type `update`, id `restarting:<agent>`): not a problem, not under Needs you, no phone alert (the watch alerts only
  for type `problem`). Otherwise as before: "is not running", `agent_down`, a problem, alerted.
- **History.** When a restart Logos made works, `up` writes the line itself (start = marker time, end = Ready).
  An outage nobody explained is written by the gateway when it sees the agent back. Notifications then shows one
  `update` item, id `outage:<agent>:<start>`, linking to the agent's settings: "Gary's agent was not running
  18:13-18:14 (update)", or "(stopped unexpectedly)". Kept 30 days, at most 100 lines, in the same file, so a
  gateway restart keeps them.
- **Resolution.** An unexplained outage is timed by looks (the feed when it is open, the phone-alert watch every two
  minutes): its start and end are good to about two minutes. A planned one has the runtime's own times.
- Agents stopped on purpose (F12) and test-role agents produce nothing. Muting: all three kinds follow
  "Agent problems" in Settings › Notifications.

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
  - gone phones are rejected;
  - a read room sends nothing.
- **On dev, end to end** (22 Nov), with the real Continuwuity:
  1. two test accounts and a pusher pointing at `gateway/push.py` on the bridge;
  2. a message sent;
  3. a fake push service decrypted the push with the "phone's" key: the sender, link and unread
     count were there, and the words of the message were not;
  4. the VAPID signature checked out.
