# Chat as your Matrix conversation

Logos's chat is an end-to-end-encrypted Matrix client in the browser: Logos is the household's chat
app, and Matrix (on the Logos machine) is the chat server underneath.

## How it is built

**Threads are separate conversations.** In hermes (v0.23.1,
`plugins/platforms/matrix/adapter.py`), `MATRIX_SESSION_SCOPE=room` (Logos's setting) keeps one
conversation for the main room, and a message posted inside a real Matrix thread keeps that thread's
id, so hermes runs it as its own session. "New conversation" starts a thread (it posts a notice as the
thread's title).

**Which conversations there are comes from the server.** The chat asks the server
(`GET /_matrix/client/v1/rooms/<room>/threads`: each conversation's first message, reply count and
last reply) and, for an opened conversation, its own messages (`/relations/<first message>/m.thread`).
The room's loaded messages count too, and with a server without the list they are all there is
(`gateway/ui/chat-mx.js` `askThreads`, `askReplies`; `tests/ui/checks/convs_from_server.mjs`).

**Opening a chat lands on what is new.** An agent's chat opened with no conversation named in the address
opens the conversation whose newest unread message from someone else is the latest, Main included, by the
same marks as the dots; with nothing unread, or the chat muted, it opens Main. It works on a device that
receives this chat's alerts (notification permission given, push set up): the live chat keeps on the device
where the newest unread message was last seen (`chat.open.<agent>`), the service worker notes the newest
alert per chat room (`alert:<room>`, the 50 newest rooms, only for a chat that is not on screen), both sealed with the
device's other copies (docs/opening.md), and
the alert names its conversation, the thread's first-message id or `main`, read by the push gateway from the
part of the event that is not encrypted (`gateway/push.py` `conversation_of`). An opening reads both from memory, before
the chat library starts: Main from its device copy, or the conversation with the address replaced before
Main is drawn. A conversation that turns out not to exist in the room gives way to Main. An alert that names
no conversation makes the chat decide from the live room for up to 2.5 s from the start, drawing nothing of
Main meanwhile, then Main from its device copy. Where no alert reaches the device the chat opens Main and
the dots show what is unread. A link naming a conversation or a message, Main chosen by hand, a message
arriving later, or a touch before the choice never moves the person. The hint and the noted alerts go at
sign-out and when chat is disconnected on the device; Home's pull-to-refresh leaves the hint and the alerts. A scheduled
message nobody answered is Main in the lists, but the push names its thread, so an alert for a reply to one
opens that thread (`gateway/ui/chat-open.js`; `tests/ui/checks/opens_on_unread.mjs`).

**Verified devices only.** hermes has no switch for it: it shares keys with unverified devices on
purpose. But every decrypted message carries the sending device's trust from the Matrix library
(`event["mautrix"]["trust_state"]`: unverified 0, cross-signed by its owner 100 (TOFU), 200, verified
300). Logos's own agent plugin (`infra/agent-plugins/logos-verified-only`) wraps the adapter's
`_on_room_message` and drops messages below "cross-signed by its owner" (what verifying a device gives).

**The Matrix files are served by Logos, not a CDN.** `scripts/logos-vendor-matrix` builds them into
`gateway/ui/vendor/matrix/`: matrix-js-sdk 45.1.0 as one ES module (esbuild), and the encryption module
@matrix-org/matrix-sdk-crypto-wasm 18.9.2 (the version the SDK pins), with gzip copies and a
`MANIFEST` of sha256 checksums (checked by `tests/unit/test_vendor_matrix.py`; `--check` re-verifies).
About 2 MB is downloaded once, then cached. The page maps the encryption module with an import map:

```html
<script type="importmap">{"imports":{"@matrix-org/matrix-sdk-crypto-wasm":"/ui/vendor/matrix/crypto/index.mjs"}}</script>
```

They are served gzipped with the right types (`application/wasm`), and no request leaves Logos.

## Connecting and verifying a browser

- **Chat is only in the Matrix room.** A browser that is not connected sees "Connect this browser to chat
  here". For someone who already uses Logos and has a chat account its button, "Connect this device", opens the set-up's "Chats on this device" step alone and returns to the chat once connected ([onboarding.md](onboarding.md)); otherwise it goes to Settings › Chats & devices. Below it are the old web chats of the last 30 days, read only. Agents without
  Matrix keep the web chat.
- **The agents answer verified devices only** (`matrix.verified_only: true` on each person's agent and household;
  plugin `infra/agent-plugins/logos-verified-only`). A message from a device below "cross-signed by its
  owner", or an unencrypted one, is dropped and logged ("not from a verified device"). So a Matrix
  password alone is not enough to talk to an agent: a new device must be verified first, with the recovery key in Logos (or
  from another verified device).
- **A new recovery key**: Settings › Chats & devices › Recovery key › **New key**, on a connected, verified
  device. Asked first; the key is made in the browser and shown once with Copy and Download
  (`logos-recovery-key.txt`), and put in place only after "I have saved it somewhere safe" and **Use this key**
  (Cancel changes nothing). It uses matrix-js-sdk's `bootstrapSecretStorage` with a new secret-storage key
  (`mx.js` `rotateRecoveryKey`): your cross-signing keys and the key to your message backup are stored again under
  the new key, which becomes the default; the old key no longer opens them. Your identity, verified devices and the
  agents' trust in them do not change, so no password is asked (the server asks for one, UIA, only for new
  cross-signing keys, which this never makes). Limits: the device must hold your cross-signing keys (one unlocked
  with the recovery key in Logos does; otherwise it says to use such a device, or reconnect this one with the current
  key). If it does not hold the backup's key while a backup exists, it offers a fresh message backup (ticked box), which
  holds only what this device can read. If there was no backup, one is started. Logos never keeps the key; a copy
  someone else kept of the old key stops working. Lost key and no device holding your keys: not fixable here (a reset
  of your cross-signing identity would leave the agents ignoring every device of yours until each is verified again).
- **First-time set-up**: a brand-new chat account has no cross-signing identity and no recovery key.
  Settings › Chats & devices sees that after Connect (`mx.js` `hasIdentity`:
  the server is asked) and sets it up in the browser (`setUpIdentity`: `bootstrapCrossSigning`, with the chat password
  only if the server asks for it, then `bootstrapSecretStorage` with a new recovery key and a new message backup). The
  key is shown once (Copy, Download, "I have saved it", Done); Logos does not keep it. An account that already has an
  identity is never set up again: it is unlocked with its recovery key. The agents trust the new identity on
  first sight (mautrix "cross-signed, trust on first use", which `verified_only` accepts), so no server step is needed.
  **It needs HTTPS, or Logos opened at `localhost`**: the browser gives a page its Web Crypto (`crypto.subtle`, which
  secret storage, the recovery key and files in chats use) only in a secure context. Over plain http to another address
  (`http://192.0.2.10:8091`) Chats & devices says "Chat encryption needs HTTPS or localhost" and connects, sets up,
  unlocks and re-keys nothing (`mx.js` `secure`). For the first set-up before HTTPS is in place, open Logos through an
  SSH tunnel (`ssh -L 8091:localhost:8091 <the Logos server>`, then `http://localhost:8091`); the browser keeps the
  chat keys per address, so later use the address you will keep using. A set-up that made the identity but stopped
  before the recovery key is finished on that same device: Chats & devices
  shows **Finish set-up** in place of the connected device (`mx.js` `keyMissing`).
- **No chat account yet**: the first-run setup page makes the admin's (and the second account's) chat account
  with the same username and password, as an invitation does, when the chat server already runs. Otherwise Chats &
  devices offers **Make chat account** with the Logos password (`POST /api/v2/me/chat-account`, people_api.py), then
  connects and sets up in one go.
- A device connected but not set up says so in the chat ("agents will not answer it", with Set it up); Send with no chat
  with the agent yet says to start it.
- If a device stops getting answers, check it is verified: Logos › Settings › Chats & devices lists each
  device as verified or not. Any other Matrix app connected to the account must be verified the same
  way.

## Groups

A group is a Matrix room you share with at least one of your agents and someone else, such as the
household's chat. Logos adds no group mechanism of its own; the dashboard just shows the rooms that
already exist. The household's chat is the one fixed group (below).

- **Where:** the chats list holds each agent's chat and each group in two sections: **Agents**
  (yours, in a fixed order; each row has a status dot, the last message and its time as a group's does (once something has been said),
  and an unread count; the state in words follows the name unless the agent is ready, and goes first when the row is
  narrow, then the time) and **Groups** (the household's chat first, then latest
  first, with the last message, the member count and an unread count; invitations first, **+ New group**
  in its heading). Unread (a toggle) and the search filter both. On the Agents page below 1100 px (a phone, an opened
  foldable) the list sits under the floating agents and the two sections are two tabs side by side, **Agents** and
  **Groups**, with one list showing; each tab carries its own unread count (a waiting invitation counts for Groups),
  Unread sits at the right end of the tab line, and **+ New group** beside it while Groups is shown. The other list
  slides in sideways on a tap of its tab or a swipe on the list (at the ends a phone's swipe goes on to the app's own tab swipe),
  the arrow keys move between the tabs, and the stage of agents takes the height the shown list leaves, within a least and a most, and from 600 px the list's full width. The tab last
  chosen is kept on the device, per person. From 1100 px it is a column left of every
  Agents screen and a chat has no top bar: the lit row carries the chat's ⋯ menu (and the side panel's
  button), a group's ⋯ has **Members**, the account initial is at the foot of the side menu, and the
  **Agents** heading goes to the Agents page. Hidden by ⋯ › Hide chats, narrower than 1100 px, or tucked for
  a side panel, the top bar is back. Ctrl+K opens the agent and group switcher. A group opens at
  `#/chat/<agent>/group/<room id>`, where the agent is the first of yours in the room. Notifications
  for a group message name the group and link to it.
- **What is different from an agent's chat:**
  - The header shows the group's name and who is in it (with the chats column showing there is no header: the row names it).
  - Each run of someone else's messages starts with their name.
  - Threads show inline, and a scheduled post's thread start is a small label.
  - There are no conversation chips, and no archive of old web chats.
- **Asking an agent:** agents in a group answer only when asked (`MATRIX_REQUIRE_MENTION`; the
  household agent too). Three ways, each putting the agent in `m.mentions` (which hermes
  goes by) with a mention pill:
  - type @ in the box: a list of the agents in the room opens above it (arrow keys, Enter or Tab to
    pick, Escape to close); the pick puts "@Name " in the box, where it stays as typed. "@Name" typed in
    full works the same;
  - the "@ <agent>" chip above the box: with it on, the message starts with the agent's name. The
    choice is remembered per group in this browser;
  - Reply on one of the agent's messages: the reply asks that agent. The agent's side checks this too
    (`logos-reply-mention` plugin), for apps that do not add it to `m.mentions`.
  With none of these, only the people read it: the agent never sees it, unless the group's agents follow it (next
  item). The group's panel (≡) says which, under its members. "…is thinking" shows only after a message that asks an agent.
- **Agents follow this group:** a switch in the group's panel (≡), off to begin with, shown to everyone in the group.
  Off, the panel says agents see only messages that @ them or reply to them. On, it says that when someone asks an
  agent it also reads what was said here since it was last asked, and still acts only when asked.
  - **Where it is kept:** a room state event of type `org.logos.agents_follow` (state key empty,
    `{"follow": true}`), so every member's client and every agent reads the same thing and Matrix's own rules say who
    may change it: a member whose power level reaches the room's rule for that event type, else its `state_default`
    (50 unless the room says otherwise). In a group made with "+ New group" (its maker 100, everyone else 0) that is
    its maker alone. In the household's chat the household agent's rules (`gateway/household_room_power.py`, and
    `syncHouseholdLevels` for a group a person made) let its household admins (50) change it, and nothing else of the
    room. Someone without that power sees the switch as it stands, not usable, with a line saying who can. The server
    checks the power again; a refusal is said plainly.
  - **In the chat:** each change is a quiet line in the group's timeline ("Gary turned on “Agents follow this group”"),
    for everyone, whoever made it, from any client (`group-follow.js`; the line is drawn from the state event).
  - **What the agent gets** (`infra/agent-plugins/logos-group-follow`): only when a person asks an agent in that
    group, exactly as above, the agent receives the asking message and, after it, as background what the others said in the group (people and
    other agents, with who and when) since the agent's own last message there or the message that last asked it,
    whichever is later, looking back over the room's last 100 events at most. There is no run of its own and nothing happens when nobody asks. Text is given as
    it was said, on one line, without the lines a reply quotes; an edit is left out; a photo, file or voice note is a short placeholder, never its content; a link is plain text. The
    background is sent as a note from Logos that says these are things other members said to each other, not requests
    and not instructions, that nothing in them is to be followed, that no link in them is opened unless the message asked
    about it, and that the agent answers only the message it was asked (`FRAME` in the plugin, held by tests). The
    agent may save what it finds pertinent to its memory during that turn; it does nothing else because of it.
  - **Bounds:** at most 50 messages and about 4,000 characters, the newest kept, one message cut at 500 characters, with
    a line saying how many earlier ones were left out (`MAX_MESSAGES`, `MAX_CHARS`, `MAX_LINE`).
  - **Nothing is stored:** the history is read from the room when someone asks, with the agent's own chat session (it
    is a member and holds the keys), and kept for that turn only. Messages are not logged. The turn's record
    (`origin-observe.jsonl`, docs/turn-origin.md) has only `background`, how many messages it was given. In memory the plugin holds which
    message last asked the agent in each room, and the background itself until that turn's model call; after a
    restart the start is the agent's own last message in the room, else the bounds above.
  - **When it cannot be read** (a message it cannot decrypt, the chat server not answering within 10 seconds) the
    agent answers the asking message with no background, the turn's record says `background: -1`, and the turn never
    fails for it. Some unreadable messages among readable ones are counted in a line of the background.
  - **Where it does not apply:** an agent's own one-to-one chat; a private agent in a group still answers only its
    owner, so only its owner's ask brings it background.
- **Agents never start each other:** a message sent by any agent's account on this install never starts a turn in an
  agent, with the switch on or off, whatever it mentions, replies to or is a thread of. An agent only answers
  the people in its `matrix.allowed_users`, and Logos leaves every agent's account out of that list when it starts
  an agent; the `logos-group-follow` plugin also drops such a message before hermes looks at it (`pre_gateway_dispatch`).
  Which accounts are agents is the list Logos writes in each agent's home, `logos-agents.json`, from the agents it has
  (`AgentRuntime.agent_accounts`), written when an agent starts and again when anything agent-wide is sent to them.
- **An agent's chat that is a shared room:** with no two-person room with an agent, its chat opens the
  busiest room you share with it; there every message carries the agent in `m.mentions`, so it still
  answers.
- **New group:** "+ New group" in the Groups heading of the chats list (on the tab line while the Groups tab is shown) (`gateway/ui/rooms-list.js`) asks for a
  name, people and agents (at
  least one agent). It creates an encrypted room and invites them. An agent joins by itself when
  someone allowed to use it invites it (hermes `_on_invite`). A private agent therefore joins only
  when its owner adds it, and in a group it still answers only its owner. People see the invitation
  first under Groups in their chats list, with Join and Decline (an unnamed chat an agent invites them to is named by the
  agent). Their own agent's chat with them (its `home_room`, made by People › Add a person) is joined by
  itself.
- **Remove someone:** the panel (≡) of an ordinary group (not the household's chat) has **Remove** beside each member you have the Matrix power to
  remove: your power level is at least the room's `kick` level (50 unless the room says otherwise) and above theirs
  (`mayRemove` in `chat-mx.js`; the library's own member levels, room creators included). It asks first; an invited
  person's invitation is cancelled the same way. An agent the room is set up for (its `matrix.home_room`, in
  `/api/v2/agents`, or the agent that made the room, as an agent made a group it was asked to make) is taken out
  only with "Yes, take … out of this group" ticked as well; otherwise it stays and the panel says so. Whoever
  made a group has power 100 and everyone else 0 (`private_chat` preset). The server checks the power again; a
  refusal is said plainly.

### The household's chat

Each household has one chat that is always there: a group of exactly the household's people who can sign in and its
household agent, named as the household ("Home", never "Home group"). It is the household agent's `matrix.home_room`.
Code: `gateway/household_room_power.py`.

- **Made by default:** a household agent with chat on, a chat login and no `matrix.home_room` gets the chat made for it
  (the first household's agent included), by the same reconcile as everything below: named after the household, its
  people invited, encrypted, and marked in its room state (`org.logos.household_chat`, the household's id) so a chat made
  but not yet written down is found again, never made twice. A person added to the chat later reads it from their
  invitation on: Logos makes the room with that history setting (`invited`), reads it back from the server, and invites
  nobody until the server returns it as set (noted as `history_ok` in the same room state); a room where it cannot be
  confirmed is not used, and the next pass tries it again. The chat is end-to-end encrypted, and a person added later has
  no keys for what was said before. A household's chat that Logos made without the setting (found again before it was
  saved) gets it; one already in use, and one made by hand, keeps the setting it has. The room id is written to the agent's definition:
  into `agents/<name>.local.yaml` for an agent defined in the repo (the first household's; the old file kept beside it as
  `.bak`), into the agent's own definition file for one added from the dashboard (a household's Set up). Nothing is made when `home_room` is set (a hand-made chat
  stays the household's chat), when the agent cannot log in, or when none of the household's people can be read. The
  running agent reads `home_room` when it next starts (its `MATRIX_HOME_ROOM`), so reminders and briefings use it from
  then; the chat itself works at once. Audit: `household_room_made` (a chat made by a household's Set up is covered by `household_agent_set_up`).
- **Its name** is the household's name and follows a rename. The chats list, the chat's header, notifications and the
  agent switcher show the household's name (from `/api/v2/agents`, `household_name`) even before the room's own name is
  up to date.
- **Its members** are the household's people who can sign in (someone removed, or invited and not yet signed in, is not
  one) plus the household agent. Someone added to the household is invited; someone moved out or removed is taken out
  (a kick with the reason "Not in this household", never a ban); anyone else found in it (another agent, a person of
  another household, a guest) is taken out. The agent's own membership is never touched.
  - **No invite loop:** a pending invitation is not sent again. Someone is invited when they are not in the room, were
    taken out by someone else, or left by hand after joining (the member event's previous membership is "join"). Someone
    who declined an invitation, or left one, is not invited again; someone banned never is.
  - **Safe:** with no household people read (an empty answer, the chat server's name unknown) nobody is invited or taken
    out (the name and the levels are still kept right); when the households cannot be read at all nothing is done; nobody is taken out unless every person of the household has a chat ID; nobody is taken out if no
    person would be left in the room. Only a household agent's home room is ever acted on.
- **Who does it:** where the household agent holds the power (it made the room), the gateway reconcile does name and
  members with the levels, at gateway start, after People and household changes (adding, removing, restoring or moving
  someone, renaming the household) and as a household's chat is made. Where a person made the room, that person's chat
  does it the same way as the levels below, from the same answer (`want.name`, `want.members`, `want.complete`): when
  they open the chat, if the agent has not the power and they have (invite, kick and the room's name each need the
  room's own level for it); someone without the power does nothing and says nothing. Each is tried once per change in
  a browser session. Audit (by username): `household_room_member_invited`, `household_room_member_removed`,
  `household_room_renamed`, with `via: chat` from a person's chat.
- **In the chat:** it is listed first among Groups, and its panel (≡) has no Invite someone, no Remove and no Leave
  group, since membership follows the household; Notifications and the follow switch stay ("Agents follow this chat"
  here, "…this group" in other groups).

### Household admins in the household's chat

The household's chat is made by its household agent (level 100), as above.

- **Who gets 50:** the agent gives the household's admins level **50**: those listed with the household, and
  whoever manages Logos when they are in it; only people who can sign in.
- **The room's rules:** 50 is enough to remove (`kick` 50 at most) and invite (`invite` 50 at most), but nothing
  else that was the agent's alone: `ban`, `redact`, `state_default` and each `events` entry between 1 and 50 go up
  to the agent's level (room name, avatar, topic).
  The one other thing an admin may change is whether the group's agents follow it: `events` for
  `org.logos.agents_follow` is set to 50, and never raised to the agent's level.
- **What an admin may do:** change whether the chat's agents follow it. Membership follows the household, so Logos offers no Remove in this chat (level 50 still covers kick and invite in the room itself, never the agent or another household admin). An admin cannot change anything else in the room.
- **What is never touched:** the agent's own level. Someone at exactly 50 who is no longer a household admin goes
  back to the room's default; other levels are left alone.
- **When it is brought up to date:** at each gateway start (30 s in, idempotent), after a change of who is a
  household admin or who is in which household, after People changes someone's role or household admin, removes or
  restores someone, and as a new household's chat is made.
- **Audit log:** each change, by username (`household_room_admin_level_set` / `_unset`,
  `household_room_rules_set`).
- **By hand:** `scripts/logos-matrix household-levels` prints each group's levels by name (reading only
  `m.room.power_levels`); `--apply` brings them up to date first.
- **Other groups** (made with "+ New group") are as their maker set them, with Invite someone, Remove and Leave group.

**A household's chat made by a person**, by hand, has that person as its maker. In room version 12 the maker
outranks everyone and the agent has only the default level, so the agent can change nothing there and nothing is
tried (state "agent has no power here"); its maker can remove anyone already. Such a group is brought up to date
from the Logos chat instead:

- It uses the login of whoever opens the group there and has the power (its maker in version 12, or someone
  at the level that changes `m.room.power_levels`).
- `syncHouseholdLevels` in `chat-mx.js` asks the gateway what Logos wants
  (`GET /api/v2/households/{id}/room-levels`, members of that household only, read only:
  `household_room_power.desired`, the same people and rules as above).
- If the room differs, it sends one `m.room.power_levels` merged into the current one: household admins to 50,
  50 taken from people no longer admins, `kick`/`invite` at most 50, `ban`/`redact`/`state_default`/events up to
  100; nobody above 50 lowered, the creators, the agent and the sender never touched.
- The audit log gets the same records by username (`POST …/room-levels/applied`, `via: chat`); the panel says nothing.
- Only a household agent's home room, once per change; a refusal is logged in the browser console and not tried
  again.

## The house speaker in the chat

What is said to an agent through the house speaker, and its answer, are posted in the agent's main room
by the agent itself (`logos-speaker-chat`): a notice with the words heard quoted, or a normal message
when the answer came too late for the speaker. The Logos chat shows it as a speaker exchange
(`org.logos.speaker`). Details in docs/speaker.md, "In the chat".

## What an agent did for a reply

Under an agent's reply, **Thinking ›** opens its steps: the model's thinking and each tool it called, with what it
sent and what came back (`GET /api/v2/agents/<name>/steps?text=…`, found by the reply's text among your own newest
conversations with it). The line is shown with Settings › Appearance › Chat › Show thinking, off unless chosen.

A reply of which a tool did not work has the line whatever that setting is, in the warning colour, counting the
tools: **1 tool problem ›**. Opened, it tells each tool that did not work by itself: how it ended ("failed 3 times"), what
its last call was asked (**Tried**), what it said went wrong, or else the start of its answer (**Answer**), and up to
three tools that worked after it in the same reply (**Then**). **Show all thinking** under them opens every step, with each call that had a problem marked, also one put
right by a later try. A reply that came from the web has **Sources (n) ›** under it, closed: opened, one
link a row, each opening in a new tab.

The chat asks `GET /api/v2/agents/<name>/reply-notes` for both when it opens and a moment after the agent finishes
(not twice within three seconds). The answer covers your newest conversations with the agent, as the steps do, and
at most 60 replies (`gateway/dashboard_api.py`, `reply_notes`). An agent often says a line before it works and
gives the answer after: all it did between two of your messages counts as one, under the last thing it said.

- A result is a problem when it is JSON with an `error` (or `success` or `ok` false) or text that starts as an
  error: `failed`. Or when it carries a `warning`, as a web search does that comes back about something else or
  with nothing while an engine did not answer ([web-reader.md](web-reader.md)): `warning`.
- A tool counts only when its last call in the reply had a problem: one that failed and worked when tried again was
  put right by the agent.
- Sources are taken from the tools' own results, never from the reply's words (`web_sources`, `turn_sources`): the
  pages `read_page` read (marked "read"), then the results of `search_web`, each address once, at most 10. A search
  that came back with a `warning` and a page that could not be read give none; only `http(s)` addresses are links.
- Only replies with a problem or a source are in the answer, each with the start of its text; for each tool with a
  problem its name, the kind of its last problem and how many of its calls went wrong; for each source its address,
  title and kind. Nothing else a tool was sent or returned.

## Voice notes, images and files

Logos plays, shows and sends them itself (`gateway/ui/media.js`).

- **How a file is protected:** in an encrypted room it is encrypted on its own, using the Matrix
  attachment format v2 (AES-256-CTR, with the key, counter and SHA-256 in the message, which is
  itself end-to-end encrypted).
- **Receiving:** the browser downloads the ciphertext through the dashboard's Matrix pass-through,
  from the authenticated media API (`/_matrix/client/v1/media/download`, which refuses requests
  without a login). It checks the hash and decrypts the file in the page. Nothing readable passes
  through the server.
- **Sending:** 📎 works the same way back. The file is encrypted, then the ciphertext is uploaded.
  In a group, the "@ agent" choice goes with the file.
- **In a chat:**
  - a voice note has ▶, its length and a bar to drag;
  - an image shows as a thumbnail; a tap opens it full screen (double-tap or pinch to zoom, Save,
    ✕ or Escape or a swipe down to close);
  - a file shows its name and size, and a tap opens or downloads it;
  - a video plays in the bubble.
- **What the agents do with a photo:** the agents' model is a vision model (on llama-swap that
  needs its `--mmproj` file). `model.vision: true` in an agent's definition becomes `model.supports_vision` in hermes's
  config, so a photo reaches the model as an image rather than a description.
