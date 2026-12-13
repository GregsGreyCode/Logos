# Chat as your Matrix conversation (option 3)

Logos's chat is an end-to-end-encrypted Matrix client in the browser: Logos is the household's chat
app, and Matrix (on the Logos machine) is the chat server underneath. Stories M0 to M5 are in the spec doc's tab "Settings, fixes,
Matrix chat". The spike on 21 Nov 2026 showed it works (a browser device talked to the dev agent,
verified itself, restored history with the recovery key, and used threads).

## M0 findings (21 Nov 2026)

**Threads are separate conversations.** In the deployed hermes (v0.23.1,
`plugins/platforms/matrix/adapter.py`), `MATRIX_SESSION_SCOPE=room` (Logos's setting) keeps one
conversation for the main room, and a message posted inside a real Matrix thread keeps that thread's
id, so hermes runs it as its own session. "New conversation" in the dashboard will start a thread.

**Which conversations there are comes from the server (5 Dec).** The list was worked out from the
room's loaded messages (the last 200 or so), so a conversation whose last reply was further back
was missing after a reload, until enough visits had loaded more. The chat now asks the server
(`GET /_matrix/client/v1/rooms/<room>/threads`: each conversation's first message, reply count and
last reply) and, for an opened conversation, its own messages (`/relations/<first message>/m.thread`).
The loaded messages still count too, and a server without the list leaves it as it was
(`gateway/ui/chat-mx.js` `askThreads`, `askReplies`; `tests/ui/checks/convs_from_server.mjs`).

**Verified devices only (M5).** hermes has no switch for it: it shares keys with unverified devices on
purpose. But every decrypted message carries the sending device's trust from the Matrix library
(`event["mautrix"]["trust_state"]`: unverified 0, cross-signed by its owner 100 (TOFU), 200, verified
300). Logos's own agent plugin will wrap the adapter's `_on_room_message` and drop messages below
"cross-signed by its owner" (what verifying a device in Element gives), once everyone's
browsers are verified.

**The Matrix files are served by Logos, not a CDN.** `scripts/logos-vendor-matrix` builds them into
`gateway/ui/vendor/matrix/`: matrix-js-sdk 45.1.0 as one ES module (esbuild), and the encryption module
@matrix-org/matrix-sdk-crypto-wasm 18.9.2 (the version the SDK pins), with gzip copies and a
`MANIFEST` of sha256 checksums (checked by `tests/unit/test_vendor_matrix.py`; `--check` re-verifies).
About 2 MB is downloaded once, then cached. The page maps the encryption module with an import map:

```html
<script type="importmap">{"imports":{"@matrix-org/matrix-sdk-crypto-wasm":"/ui/vendor/matrix/crypto/index.mjs"}}</script>
```

Checked on dev: served gzipped with the right types (`application/wasm`), and the encryption starts
in a headless browser in about 0.3 s with no request leaving Logos.

## M5: the switch-over (21 Nov 2026)

Everyone's browsers are connected and verified (checked from the server: their Element X,
Element and Logos devices all carry their own cross-signing signature). Since then:

- **Chat is only in the Matrix room.** A browser that is not connected sees "Connect this browser to chat
  here", with a button to Settings › Chats & devices, and the old web chats of the last 30 days, read only. Agents without
  Matrix (none on prod) keep the web chat.
- **The agents answer verified devices only** (`matrix.verified_only: true` on each person's agent and household;
  plugin `infra/agent-plugins/logos-verified-only`). A message from a device below "cross-signed by its
  owner", or an unencrypted one, is dropped and logged ("not from a verified device"). So a Matrix
  password alone is not enough to talk to an agent: a new device must be verified first, with the recovery key in Logos (or
  from another verified device). Tested on dev: a verified browser's messages were let through;
  an unverified device of the same account, same password, was ignored.
- **A new recovery key** (4 Dec): Settings › Chats & devices › Recovery key › **New key**, on a connected, verified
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
- **First-time set-up** (12 Dec): a brand-new chat account has no cross-signing identity and no recovery key (the
  accounts before got theirs from Element). Settings › Chats & devices sees that after Connect (`mx.js` `hasIdentity`:
  the server is asked) and sets it up in the browser (`setUpIdentity`: `bootstrapCrossSigning`, with the chat password
  only if the server asks for it, then `bootstrapSecretStorage` with a new recovery key and a new message backup). The
  key is shown once (Copy, Download, "I have saved it", Done); Logos does not keep it. An account that already has an
  identity is never set up again: it is unlocked with its recovery key as before. The agents trust the new identity on
  first sight (mautrix "cross-signed, trust on first use", which `verified_only` accepts), so no server step is needed.
  **It needs HTTPS, or Logos opened at `localhost`**: the browser gives a page its Web Crypto (`crypto.subtle`, which
  secret storage, the recovery key and files in chats use) only in a secure context. Over plain http to another address
  (`http://192.0.2.10:8091`) Chats & devices says "Chat encryption needs HTTPS or localhost" and connects, sets up,
  unlocks and re-keys nothing (`mx.js` `secure`). For the first set-up before HTTPS is in place, open Logos through an
  SSH tunnel (`ssh -L 8091:localhost:8091 <the Logos server>`, then `http://localhost:8091`); the browser keeps the
  chat keys per address, so later use the address you will keep using. A set-up that made the identity but stopped
  before the recovery key (such as one over plain http before 12 Dec) is finished on that same device: Chats & devices
  shows **Finish set-up** in place of "Connected and secure" (`mx.js` `keyMissing`).
- **No chat account yet** (12 Dec): the first-run setup page makes the admin's (and the second account's) chat account
  with the same username and password, as an invitation does, when the chat server already runs. Otherwise Chats &
  devices offers **Make chat account** with the Logos password (`POST /api/v2/me/chat-account`, people_api.py), then
  connects and sets up in one go.
- A device connected but not set up says so in the chat ("agents will not answer it", with Set it up); Send with no chat
  with the agent yet says to start it.
- If a device stops getting answers, check it is verified: Logos › Settings › Chats & devices lists each
  device as verified or not. (Any other Matrix app connected to the account must be verified the same
  way; the household uses Logos only.)

## F36: groups (22 Nov 2026)

A group is a Matrix room you share with at least one of your agents and someone else, such as the
Household Group. Logos adds no group mechanism of its own; the dashboard just shows the rooms that
already exist.

- **Where:** the chats list holds each agent's chat and each group in two sections (13 Dec): **Agents**
  (yours, in a fixed order, compact rows with an unread count and a status dot) and **Groups** (latest
  first, with the last message, the member count and an unread count; invitations first, **+ New group**
  in its heading). Unread (a toggle) and the search filter both. From 1100 px it is a column left of every
  Agents screen and a chat has no top bar: the lit row carries the chat's ⋯ menu (and the side panel's
  button), a group's ⋯ has **Members**, the account initial is at the foot of the side menu, and the
  **Agents** heading goes to the Agents page. Hidden by ⋯ › Hide chats, narrower than 1100 px, or tucked for
  a side panel, the top bar is back. Ctrl+K still opens the agent and group switcher. (22 Nov, 13 Dec) A group opens at
  `#/chat/<agent>/group/<room id>`, where the agent is the first of yours in the room. Notifications
  for a group message name the group and link to it.
- **What is different from an agent's chat:**
  - The header shows the group's name and who is in it (with the chats column showing there is no header: the row names it).
  - Each run of someone else's messages starts with their name.
  - Threads show inline, and a scheduled post's thread start is a small label.
  - There are no conversation chips, and no archive of old web chats.
- **Asking an agent:** agents in a group answer only when asked (`MATRIX_REQUIRE_MENTION`; the
  household agent too since 4 Dec). Three ways, each putting the agent in `m.mentions` (which hermes
  goes by) with a mention pill:
  - type @ in the box: a list of the agents in the room opens above it (arrow keys, Enter or Tab to
    pick, Escape to close); the pick puts "@Name " in the box, where it stays as typed. "@Name" typed in
    full works the same;
  - the "@ <agent>" chip above the box: with it on, the message starts with the agent's name. The
    choice is remembered per group in this browser;
  - Reply on one of the agent's messages: the reply asks that agent. The agent's side checks this too
    (`logos-reply-mention` plugin), for apps that do not add it to `m.mentions`.
  With none of these, only the people read it: the agent never sees it. The group's panel (≡) says so
  under its members. "…is thinking" shows only after a message that asks an agent.
- **An agent's chat that is a shared room:** with no two-person room with an agent, its chat opens the
  busiest room you share with it; there every message carries the agent in `m.mentions`, so it still
  answers.
- **New group** (F36 part 2): "+ New group" at the top of Chats asks for a name, people and agents (at
  least one agent). It creates an encrypted room and invites them. An agent joins by itself when
  someone allowed to use it invites it (hermes `_on_invite`). A private agent therefore joins only
  when its owner adds it, and in a group it still answers only its owner. People see the invitation
  at the top of their Chats, with Join and Decline (an unnamed chat an agent invites them to is named by the
  agent). Their own agent's chat with them (its `home_room`, made by People › Add a person) is joined by
  itself.
- **Remove someone** (4 Dec): the group's panel (≡) has **Remove** beside each member you have the Matrix power to
  remove: your power level is at least the room's `kick` level (50 unless the room says otherwise) and above theirs
  (`mayRemove` in `chat-mx.js`; the library's own member levels, room creators included). It asks first; an invited
  person's invitation is cancelled the same way. An agent the room is set up for (its `matrix.home_room`, now in
  `/api/v2/agents`, or the agent that made the room, as the household agent made the household's group) is taken out
  only with "Yes, take … out of this group" ticked as well; otherwise it stays and the panel says so. Whoever
  made a group has power 100 and everyone else 0 (`private_chat` preset). The server checks the power again; a
  refusal is said plainly.
- **Household admins in the household's group** (4 Dec, `gateway/household_room_power.py`): the household's group is
  made by its household agent (100). The agent gives the household's admins (those listed with the household, and
  whoever manages Logos when they are in it; only people who can sign in) level **50**, and keeps the room's rules so
  that 50 is enough to remove (`kick` 50 at most) and invite (`invite` 50 at most) but nothing else that was the
  agent's alone: `ban`, `redact`, `state_default` and each `events` entry between 1 and 50 go up to the agent's level
  (room name, avatar, topic). So a household admin sees Remove beside the household's people, never beside the agent
  (above them) or another household admin (the same level), and cannot change the room. The agent's own level is never
  changed; someone at exactly 50 who is no longer a household admin goes back to the room's default; other levels are
  left alone. Kept in sync: at each gateway start (30 s in, idempotent), after Settings › Households changes who is a
  household admin or who is in which household, after People changes someone's role or household admin, removes or
  restores someone, and as a new household's group is made. Each change is in the audit log by username
  (`household_room_admin_level_set` / `_unset`, `household_room_rules_set`). `scripts/logos-matrix household-levels`
  prints each group's levels by name (reading only `m.room.power_levels`); `--apply` brings them up to date first.
  Other groups (made with "+ New group") are as their maker set them. A household group made by a person instead
  (as a first household's may have been, by hand) has that person as its maker: in room version 12 the maker outranks
  everyone and the agent has only the default level, so the agent can change nothing there and nothing is tried
  (state "agent has no power here"); its maker can remove anyone already. Such a group is brought up to date from the
  Logos chat instead, with the login of whoever opens it there and has the power (its maker in version 12, or someone
  at the level that changes `m.room.power_levels`): `syncHouseholdLevels` in `chat-mx.js` asks the gateway what Logos
  wants (`GET /api/v2/households/{id}/room-levels`, members of that household only, read only:
  `household_room_power.desired`, the same people and rules as above) and, if the room differs, sends one
  `m.room.power_levels` merged into the current one (household admins to 50, 50 taken from people no longer admins,
  `kick`/`invite` at most 50, `ban`/`redact`/`state_default`/events up to 100; nobody above 50 lowered, the creators,
  the agent and the sender never touched). The panel says "Household admins can now remove people here", and the
  audit log gets the same records by username (`POST …/room-levels/applied`, `via: chat`). Only a household agent's
  home room, once per change; a refusal is logged in the browser console and not tried again.

## The house speaker in the chat (V1.3, 27 Nov 2026)

What is said to an agent through the house speaker, and its answer, are posted in the agent's main room
by the agent itself (`logos-speaker-chat`): a notice with the words heard quoted, or a normal message
when the answer came too late for the speaker. The Logos chat shows it as a speaker exchange
(`org.logos.speaker`). Details in docs/voice.md, "The house speaker".

## Voice notes, images and files (22 Nov 2026)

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
  needs its `--mmproj` file; LM Studio lists a vision model as one). `model.vision: true` in an agent's definition becomes `model.supports_vision` in hermes's
  config, so a photo reaches the model as an image rather than a description.

Checked:
- **The format:** a file encrypted in the browser was decrypted by an independent implementation
  of the spec, and a tampered file was refused.
- **The dev server:** an upload downloaded through the client v1 API with a login, and was refused
  (401) without one.
