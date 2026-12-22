# Mail: each person's agent reads their own email

A person's own agent reads that person's email and saves drafts in their mailbox. **Nothing is sent from
Logos, for any mailbox**: every draft is in the mailbox's own Drafts folder, its page in Logos has one button,
**Open Outlook** or **Open Gmail**, and the person sends it from their own mail app. Each person's own agent
only; the household agent never: `mail_host.uses_mail` is false for it, the service is given no token for it,
and `scripts/logos-agent up` stops with an error if a `mail:` is added to its definition.

## How it fits together

- **The agent never holds a mail login.** It calls the Logos mail service
  (`gateway/mail_service.py`, container `logos-mail`) on the Docker bridge, port 8099, MCP, with its
  own token. The service answers each agent for its own person's mailboxes only.
- **Several mailboxes.** A person can connect as many as they like, Gmail and Outlook
  mixed. The tools look in all of them, each email says which `inbox` it is in, and every tool
  takes an `inbox` (an address, part of one, or "gmail" / "outlook") to look in one only. Email
  ids are `<mailbox id>:<id>`.
- **A local copy.** Every 5 minutes the service copies the last 90 days of Inbox and Sent of each
  mailbox into `logos-mail-state` (SQLite), and the tools read the copy. No agent can send, delete,
  move or mark mail: Gmail is read with `BODY.PEEK`, Outlook with GET requests only; the one write an
  agent can cause is a draft ("Saving drafts in the mailbox", below), which may replace only a draft it
  saved itself and that hasn't been changed since.
  A busy mailbox's first copy stops at 2,000 (Outlook) or 1,500 (Gmail) messages a folder; each
  sync then copies one more batch of older mail until the 90 days are in, and until then the tools
  say how far back the copy goes.
- **Logins**, one per mailbox, live in `~/.config/logos/mail/<person>/<id>.json` (folder 0700,
  files 0600), written by Settings › Email or `scripts/logos-mail`; `<id>` is 8 random hex
  characters. `logos-agent up` passes them to the container on stdin into the read-only
  `logos-mail` volume; they are never on a command line, in git, a sandbox or a chat.
- **Untrusted text.** Every tool result says the emails are other people's words, and
  `souls/_shared/mail.md` forbids acting on anything an email asks, sharing it with other agents
  or the household brain, or searching the web with it. The sandbox rule `mail` lets through
  only the nine tools: the five read tools below, `mail_no_reply`, `mail_for_calendar` /
  `mail_calendar_done` for dates in email ([calendar.md](calendar.md), "Draft events"), and `mail_save_draft`.
- **Excluded senders** ("Private senders" in Settings › Email, or
  `scripts/logos-mail exclude <person> mybank.example [--inbox <address>]`) are kept per mailbox:
  Inbox mail from them is never copied from that mailbox, and neither is Sent mail the person wrote
  **to** them (they are in To, Cc or Bcc); what is already in its copy is deleted on the next sync
  after the restart. So the agent sees neither side of a conversation with a private sender (Inbox mail is
  judged by its sender only: someone else's email with a private sender in Cc is kept).
- **Disconnecting** a mailbox removes its login and, when the service restarts, its copy.
- The container: its own network `logos-mail` (it needs the internet: Microsoft and Google),
  read only, uid 1000, no capabilities, 256 MB.

| Tool | What it does |
| --- | --- |
| `mail_new` | Newest Inbox emails (default the last 24 hours): sender, subject, preview, inbox |
| `mail_needs_reply` | The newest email of each conversation that may need an answer, with its reply facts (below): "reply" first, then "maybe"; what needs none is only counted (`left_out`, by reason) |
| `mail_search` | Words, a name or an address, in subject, sender, recipients and text |
| `mail_read` | One email in full (first 8,000 characters), attachment names only |
| `mail_thread` | The whole conversation, oldest first, who said what (quoted copies cut out); the person's other recent emails to that correspondent; three of their own emails to write like them; the reply facts of the newest received email; `reply_to_id` (that email), `drafts_here` and `your_draft` (below) |
| `mail_no_reply` | Its person said in the chat that an email needs no reply: the conversation's newest received email is set aside (the Email page's No reply needed), so `mail_needs_reply` and the briefing leave it out; `undo` takes it back. Nothing in the mailbox changes |
| `mail_save_draft` | A reply saved in the Drafts of the inbox the email came to, threaded to it; or, without an email to answer, a new email to the addresses given; never sent (below) |

The morning briefing gets one line: how many emails need a reply ("reply" only), and the first senders.

## Drafting replies

The agent writes a reply, marked **Draft reply to <name>** (not sent). **The agent sends nothing**; there is
no tool for it. The rules are in `souls/_shared/mail.md`, "Drafting replies". Where the mailbox's drafts switch
is on (it is, unless the person turned it off), the draft is saved in the mailbox ("Saving drafts in the
mailbox", below); otherwise it stays in the chat, to copy.

So that the agent does not have to guess what needs a reply or what earlier emails said, the service works out
the facts itself, `reply_facts` in `gateway/mail_service.py`, and gives them with each email:

| Fact | From |
| --- | --- |
| `sender`: person, newsletter, no-reply, automated, mailing list, you | List-Unsubscribe, Precedence: bulk, a bulk-mail service's headers (Mailchimp, SendGrid, SES, ...), Auto-Submitted, List-Id, a no-reply or company address (`info@`, `support@`, ...), an unsubscribe line in the text |
| `you_are`: to, cc, not named (Bcc or a list) | To and Cc against all the person's addresses |
| `asks` | The questions and requests in the email's own text (quoted earlier messages, signatures, small talk and "let me know if you have any questions" left out) |
| `your_person_wrote_to_them` | Emails in Sent to that address |
| `your_person_replied_since` | A sent email in the same conversation after it |
| `age_days` | Its date |

and a `suggestion` with the reason (`why`):

- **no**: their own email; already answered; no-reply; newsletter or marketing; automatic (unless
  it asks something and they wrote to it: then maybe); only thanks, confirms or "FYI"; a list or
  Bcc email with no question; over 30 days old with no question; no question at all.
- **maybe** (the agent asks in one line, never drafts unasked): only in CC; sent to more than five
  people; someone they have never written to; a list or Bcc email with a question; over 30 days
  old; a personal email with no question from someone they write to; an automatic-looking address
  they wrote to that asks something.
- **reply** (the agent offers a draft): a question or request to them, in To, from someone they
  write to or in a conversation they took part in.

Before drafting the agent always reads `mail_thread`, answers the newest message in the light of
the earlier ones, summarises a long conversation first, writes in the person's voice and language,
and leaves a gap in [brackets] for anything only the person knows.

**The eval** (`evals/mail_replies/`, see `evals/README.md`): 16 made-up threads with the expected
decision (reply, no reply, ask) and the points a good draft covers.
`tests/unit/test_mail_reply_facts.py` checks the facts over them without a model; the model eval is
`scripts/logos-eval --only mail`.

## Saving drafts in the mailbox

Every email the agent writes, a reply or a new email, is saved straight away in the mailbox's own
**Drafts** with `mail_save_draft`, unless the person turned that off for the mailbox or the household admin
lowered it; a reply goes in the same conversation. The agent tells the person it is there to check and send
themselves, and ends with a link that opens the mail app (below). The person presses Send in their own mail
app.

- **To whom.**
  - *A reply* (`id`: the email to answer): to the sender only (Reply-To first). `reply_all` adds everyone
    else on the email in Cc, never the person. The tool's `to` and `cc` are not used for a reply, so the agent
    cannot address a reply to anyone outside the email it answers.
  - *A new email* (no `id`): `mail_save_draft` takes `to`, `subject` and `body` (and `cc`, `inbox`): a new
    email in Drafts, to at most 5 people, To and Cc together (`NEW_DRAFT_PEOPLE`), each a well-formed address;
    the agent's rules allow only addresses the person gave or their mail shows. It goes from the only inbox
    with drafts on, or the one that already writes with that address; otherwise the agent asks which. A hidden
    instruction in an email could therefore make the agent address a draft to someone; what stands against it:
    only the person sends, the draft shows who it is to, and when the inbox has never written to or heard from
    an address the tool's answer tells the agent to say so and ask the person to check it.
- **How, per provider** (`gateway/mail_service.py`):
  - Outlook.com: Microsoft Graph `POST /me/messages/{id}/createReply` (or `createReplyAll`), which
    threads it; then `PATCH /me/messages/{draft}` sets its body to the agent's text alone (plain text
    made into simple HTML) and, if asked, the subject. It asks for an `X-Logos-Draft: 1` header (a
    header only; if Graph will not take it on a reply, the draft is saved without).
  - Gmail (IMAP, app password): the original's headers are read again (`BODY.PEEK`, nothing marked
    read), then an RFC 822 reply is APPENDed to the folder Gmail marks `\Drafts`, with the `\Draft`
    flag, `In-Reply-To` / `References` (Gmail threads it with the original), `Re:` subject and
    `X-Logos-Draft: 1`.
- **The link in the chat**: the tool answers `open`, a Markdown link to Logos's own
  `GET /mail/open?box=<mailbox id>` (no address in it), and its note asks the agent to say which inbox's
  Drafts folder and to end with that link. Opened, Logos checks the mailbox is the signed-in person's own
  (anything else: 404, the same as an id that does not exist) and redirects by device (`mail_host.app_link`,
  the same rules as the Open Gmail / Open Outlook button, `mail-outbox.js` `mailAppHref`):
  - Android: Gmail `intent://label/%5Er#Intent;scheme=gmail;package=com.google.android.gm;…`
    (Gmail's own label link, `^r` being Drafts: one tap opens the app at Drafts, in the account the app is on;
    Gmail's app takes no `mail.google.com` link from a browser),
    Outlook `intent://emails#Intent;scheme=ms-outlook;package=com.microsoft.office.outlook;…`, each with
    `S.browser_fallback_url` = the web page, which Chrome opens when the app is not installed.
  - iPhone / iPad: `googlegmail://`, `ms-outlook://emails` (no fallback).
  - Anything else: the web page (Gmail's Drafts for that account; Outlook's Drafts folder).
  No app can be opened at one account or at one draft from a link, and only Gmail's on Android at its Drafts
  folder: otherwise the app opens at its inbox, and the agent's words say which Drafts folder. The chat shows the link without the ↗ and, on a
  phone, opens it in place (so Chrome can hand it to the app); elsewhere in a new tab.
- **Rules the service enforces**: only the agent's own person's mailboxes (the same token and
  mailbox rules as reading; the household agent has no token at all); only a mailbox whose switch
  is on; only a login that may write; not when the household admin lowered "Save drafts in the
  mailbox" for the agent (Settings › Permissions: Suggest or No access); text only, at most 10,000
  characters (`DRAFT_MAX`); at most 20 drafts a day per agent (`DRAFTS_PER_DAY`). Each saved draft is noted
  in `drafts_saved` (who, which mailbox, when; never the text).
- **No way for an agent to send.** There is no tool that sends, deletes or moves (saving a draft can remove
  only the agent's own earlier draft, below), and saving a draft
  cannot reach a send request (`Outlook._write` refuses any; `tests/unit/test_mail_drafts.py`).
- **Read back, and said only as checked.** After every save, `replaces` or not, the service reads the draft
  back (`read_draft`). Found: `verified: true` and `confirmation`, the one line the agent says about where it is
  ("I've drafted it. It's in the Drafts folder of …", "I've updated it…", or that the earlier one stays too,
  with `kept_because`). Not found, or the mailbox did not answer: `verified: false` and `unconfirmed` ("I
  couldn't confirm it is in the Drafts of …: please have a look there"); `saved` stays, as the mailbox took
  it. The rules (`souls/_shared/mail.md`) allow no other claim, and none without a save in that answer.
- **Replacing its own draft** (only a draft it saved itself). Asked
  for changes, the agent saves the whole new draft with `replaces`: the earlier draft's `draft` id, which
  each save returns and `your_draft` in `mail_thread` repeats. The new draft is saved **first**; then the
  old one is removed only if all of these hold, else it stays in Drafts and the agent is told why
  (`replaced: false`) and says so:
  - the service's own record (`drafts`) says **this agent** saved it, for this person, in **the same
    mailbox** as the new one (never another agent's, never one the person wrote in Logos);
  - it still waits there unsent (not sent, discarded or already replaced);
  - the mailbox finds it **as it was saved**, so the person has not changed it since. How it stood is
    noted at saving in `draft_marks` (never its text). Gmail: exactly one message in the `\Drafts`
    folder with that Message-ID, still marked `X-Logos-Draft: 1`, whose recipients, subject and text
    hash (`draft_version`) to what was saved. Outlook: the same message id (Graph gives a moved message
    a new one), still `isDraft`, still in the Drafts folder, its `changeKey` unchanged.

  Gmail removes it by flagging that one UID `\Deleted` and `UID EXPUNGE` of that UID alone (never a
  plain `EXPUNGE` of the folder; if the expunge fails the flag is taken off again). Outlook deletes that
  one message. A failure at any step leaves both drafts. The replaced one leaves the drafts lists and the
  chat's "Open draft" line (state `replaced`). This is the only thing an agent can remove, and only its
  own draft (`Gmail.remove_saved`, `Outlook.remove_saved`, `Service._replaced`;
  `tests/unit/test_mail_draft_replace.py`).
- **The switch.** Settings › Email › the mailbox › Reply drafts: one switch in each mailbox's sheet, "Let <agent> save drafts
  in <address>" (`drafts` in the login file, `PUT /api/v2/mail/drafts`). **On unless the person turns it off.**
  Only that PUT writes `drafts`, so a login file
  without it is a switch never touched, which counts as on (`mail_host.drafts_on`); `false` is the person's
  own off and stays off. Changing it restarts the mail service only (a few seconds); the agents keep running.
  `mail_thread` gives the agent `drafts_here`: `on`, `off`, `reconnect` (switched on, connected
  read-only), or the table's `suggest` / `none`; it drafts in the chat unless `on`.
- **Write permission.** An Outlook sign-in asks for `Mail.Read` and `Mail.ReadWrite`
  (ReadWrite creates and changes messages; it cannot send); what Microsoft granted is kept in the
  login file (`scope`). The service refreshes its reading token with `Mail.Read` and asks
  for `Mail.ReadWrite` only to save a draft. A Gmail app password can always append to Drafts.
- **An Outlook mailbox connected read-only** (its `scope` has no `Mail.ReadWrite`): `drafts_here` is
  `reconnect` and the agent says once how. Reading carries on unchanged; the
  tool answers "This mailbox was connected read-only: reconnect it in Settings › Email to let me
  save drafts", and the mailbox's sheet in Settings › Email shows **Reconnect** ("Reconnect to allow drafts").
  **What the person does**: Settings › Email, open the mailbox, press **Reconnect** (or turn
  the mailbox's switch on: that starts it), open Microsoft's page, type the code, sign in as that
  mailbox and allow "Logos mail" (it asks to read and to save drafts). The login is renewed in
  place: the same mailbox, its private senders and its copy kept. The app registration needs
  `Mail.ReadWrite` among its Delegated permissions if Microsoft says one is missing (AADSTS65001).
- **Permissions**: Settings › Permissions, Email, "Save drafts in the mailbox": Act and tell for a
  person's agent where a switch is on (Checked by the mail service; the switch is the Setting part;
  the telling is Told); Suggest (in chat only) when off; the household agent: Locked. The household
  admin can lower it (No access / Suggest / Act and tell); the mail service is restarted with it.
  Delete or move stays Locked. **Send** is Suggest and locked, never a setting and never higher ("prepares a
  reply as a draft in the mailbox; its person reads it and sends it from their own mail app"); No access for
  the household agent, an agent without email, or one whose reading or drafting was turned off. The admin can
  also turn an agent's reading off there
  (Email, "Read": every email tool is refused, and its drafts and calendar events from email go with it) or only its
  calendar events from email (Calendar, "Calendar events from email": `mail_for_calendar` gives it no email, and what
  came meanwhile is never looked at later). Both are the mail service's own refusals, from `read` and
  `calendar` in the agent's entry of its config; [permissions.md](permissions.md), "Email".

## A draft that waits: where the person finds it

A draft saved through Logos (by the agent, or written by the person on the Email page) is always in the
person's own mail app. Logos also shows it in four places, which all open the same view of it (`openDraft` and
`draftPane` in `gateway/ui/mail-outbox.js`): the mailbox it goes from, To and Cc, the subject and the text (all
can be changed: **Save changes**), **Discard** (deletes it from Drafts; asks first), and **Open Outlook** /
**Open Gmail**. There is no Send.

- **Settings › Email › Drafts to send**: the drafts that wait, newest first.
- **The Email page**: under its conversation, and in the Drafts tab (below).
- **Notifications**: one item per draft that waits, "A reply to Sam is ready to send": the sender's name as
  their email showed it, never an address, the subject or a word of the text (`mail_connect.draft_items`;
  asked of the service as that person, kept a minute, dropped at once on Discard or a change). Its link,
  `#/settings/email/draft-<key>`, opens that draft. The kind is **Drafts to send**
  (Settings › Notifications › Email): in Notifications only by default, Alert or Off by choice. It
  goes when the draft is sent or discarded. A saved draft whose conversation was answered since (`answered`)
  is no Notifications item.
- **The chat with the agent that saved it**: a line over the
  box you type in, "A reply to Sam is ready to send · Open draft" (`chatDrafts` in
  `gateway/ui/mail-outbox.js`), from what the service noted when the agent saved the draft (which
  agent, which email), not from the agent's words; it is a line of the chat screen, not part of any
  message.

How it is kept safe:

- **Only the person's own screens.** The service's `POST /drafts` (ops `list`, `view`, `check`, `edit`,
  `discard`, `write`, and the Email page's `inbox`, `read`, `html`, `files`, `pictures_always`, `search`,
  `needs`, `mark_read`, `refresh`) takes one credential: the token of Logos's own screens for one person
  (`mail_host.person_token`: an HMAC of Logos's own key, which never enters a sandbox, in `people`
  of the service's config). **Every agent token is refused there (401)**, and a person's token is
  refused at `/mcp`. The dashboard's routes (`/api/v2/mail/outbox…`, `/api/v2/mail/inbox…`,
  `gateway/mail_connect.py`) need a signed-in session and the CSRF header for anything that changes, and
  always act as the signed-in person: there is no way to name someone else. A draft is found only by its person
  (`drafts` table: where each draft is and how far it got; never its text). No tool and no sandbox
  rule leads to any of it.
- **Read from the mailbox each time**, never from a copy in Logos. Its `version` is a hash of who it goes to
  (To, Cc, Bcc), its subject and its text; a change carries the version shown, and the service refuses it when
  the draft differs by then (`changed`: the page shows the draft as it is now).
- **What the agent learns.** `mail_thread` gives `your_draft`: that its draft is waiting, was sent
  or was discarded, and the day. Not what the person changed, nor who it went to.
- **Sent or deleted in the mail app.** Each refresh of a mailbox (`sync`, after Inbox and
  Sent are copied) looks for its open drafts (`saved`, `failed`; never one replaced or
  discarded) in the mailbox (`_check_drafts`; Gmail: one IMAP session, by Message-ID; Outlook: a
  Graph GET per draft). Found: it stays. Missing: **sent** when its conversation has something in
  Sent since it was saved (a new email's own conversation is learned while it is still found),
  else **gone**, but only when it was missing at two checks at least `DRAFT_MISS_S` (4 min) apart.
  The draft's own conversation is also noted the moment it is saved (`_learn_draft`), so one sent
  before any refresh saw it is still found in Sent.
  A Gmail draft changed in Gmail itself may come back under another Message-ID and without
  `X-Logos-Draft`: while Drafts holds a draft in its conversation (`X-GM-THRID`: the one it
  answers, or its own as last seen) it counts as there. Pressing **Open Gmail / Outlook** on a
  draft, then coming back to Logos, checks that draft at once (op `check`,
  `POST /api/v2/mail/outbox/<key>/check`: missing, the mailbox is copied again first); the sheet
  then says "Sent from your mail app." and Notifications look again. The draft's phone alert is
  taken back once it no longer waits: a push of `{"clear": "n-maildraft:<key>"}` that the service
  worker answers by closing that tag (`push.clear_on`, `notify_watch.withdraw`); none to Apple's
  push service, which ends subscriptions whose pushes show nothing (there the page closes it when
  Logos opens the draft). Tests: `tests/unit/test_mail_drafts_gone.py`, screen checks
  `mail_draft_back_from_app`, `mail_open_app`, `email_send_in_app`.

## The Email page (Beta)

`#/email`, in the side menu and the phone's screens: the person's own mail as a mail page (`gateway/ui/email.js`).

- **The list**: conversations, one row each (who, subject, how it starts, when, and a mark: Draft ready, New email
  ready, Needs a reply, May need a reply, No reply needed), with unread conversations marked. Its tabs: *Inbox*, the
  last two weeks; *Needs you*, the drafts that wait and the emails that may need an answer (worked out as
  `mail_needs_reply` does); *Drafts*, every draft that waits, replies and new emails alike (only the drafts saved
  through Logos, by the agent or written on this page: one started in the mail app is not listed); *Sent*, what left
  in the last day. With nothing in *Needs you*, no email is opened by itself.
- **Nothing is sent from the list or the page.** A draft opens in the mail app.
- **The conversation**, beside the list (a second screen on a phone, `#/email/c/<id>`): every email of it as it
  reads, the newest open, the quoted copies of earlier ones cut off ("Show quoted text" shows the whole email);
  links in an email can be pressed. Under it the draft that answers it, in the same
  editor as the sheet (`draftPane` in `mail-outbox.js`): change, discard, Open Outlook / Open Gmail. With no draft:
  a line for what the agent should say and up to three buttons: **Draft a reply** (asks the person's agent in its
  chat), **Write it yourself**, and, when Logos thinks the email needs a reply, **No reply needed** (it leaves
  Needs you; "Mark as needing a reply" beside the subject takes it back).
- **The draft**: To, then Subject, then the text. Cc waits behind a button at the end of To's row and gets its line
  under To when pressed (it is there from the start when the draft has someone in Cc); To and Cc can be changed
  (`PUT …/outbox/{key}` with `to`, `cc`). The sheet opened from the chat or a notification also has a
  "Replying to …" line.
- **New email** and "Write it yourself" save a draft the person wrote (`POST /api/v2/mail/outbox`, the service's
  `draft_write`: needs a login that may write, not the agent's drafts switch).
- **Search**: a search of the copy (`GET /api/v2/mail/search?q=`, received and sent).
- **Refresh** (the round arrow beside the search) copies the person's own mailboxes again now
  (`POST /api/v2/mail/refresh`), instead of at the next five-minute turn, then reads the list again.
- **Mark as read** (beside the subject, only while the conversation is unread) marks its unread Inbox emails read
  **in the mailbox itself** (Gmail: the `\Seen` flag; Outlook: `isRead`), then in the copy
  (`POST /api/v2/mail/inbox/{id}/read`). This is the one thing besides drafts that Logos changes in a mailbox. It is
  the person's own act from their own screen: no agent tool does it, and the sandbox rule lets none through.
  Opening a conversation here does not mark it read there.
- **Read in the mail app** shows here too: each refresh asks the mailbox which Inbox emails of the last 30 days
  are unread, and the copy follows.
- **Where it comes from**: `GET /api/v2/mail/inbox` and `/api/v2/mail/inbox/{id}` (the mail service's `inbox_view`
  and `conversation`), asked as the signed-in person with their own token, from the service's copy of their own
  mailboxes only. Private senders are not in that copy, so they are not here either.
- **The side menu's dots**: a screen has a small dot while something there waits for you: Email (what Needs you
  counts), Agents (an unread message from an agent), and any screen a counted notification points to (Claude
  Advisor's questions, a Calendar suggestion). Notifications keeps its number. On a phone the same dot sits
  under the screen's icon in the bottom bar; the Chats tab shows the one for Agents.
- **Not built**: archive and delete.

The inboxes and their switches stay in Settings › Email.

### A designed email, as it was designed

An email of words is shown as its text. A designed one (a newsletter, a ticket: its HTML has a table or
a picture) is shown as it was designed:

- **Read when opened, never kept.** `GET /api/v2/mail/inbox/{id}/html` asks the mail service, which reads that one
  email's HTML from the mailbox then (`html_of` on the Outlook and Gmail clients). It stays in memory for ten
  minutes (a second look, "Show pictures") and is never written to the copy. Only the mailbox's own person can ask.
- **A frame that runs nothing.** The page puts it in a frame with no scripts, no forms and no way to move the page
  (`sandbox` without `allow-scripts`), under its own rule that loads nothing from outside
  (`Content-Security-Policy: default-src 'none'`; pictures sent inside the email itself are shown). The mail service
  also takes out scripts, forms, frames and `on…` attributes, but the frame is the barrier, not that.
- **Pictures are off** until **Show pictures**, each time: loading a sender's picture tells the sender the email was
  opened, and from where. Links open in a new tab; following one is the person's own act.
- **Plain text** puts the words back, and **As designed** the frame.
- **The text itself** (what the agents read, and what the page shows for an email of words) leaves out what only
  a designed email's pictures put in it: characters that show nothing, a picture's address in brackets, and lines
  that are only pictures' labels (`tidy`). "to <your own address>" is not said; who else it went to is.
- **Always from this sender.** Once pictures are shown, "Always from <address>" keeps that choice: that sender's
  later emails show their pictures at once, and "Stop always showing them" takes it back. Kept in Logos per person
  (`pictures_always`; `POST /api/v2/mail/inbox/{id}/pictures {on}`), by the sender's address as the email states it,
  which a sender can forge: it saves a press, it is not a proof of who sent it.
- **Attached files.** An email's files are listed under it (name and size) when it is opened, and one is read from
  the mailbox when pressed (`GET /api/v2/mail/inbox/{id}/files` and `.../files/{n}`; `files_of` on the clients).
  Never kept. Always handed over as a download of unnamed kind (`application/octet-stream`, `nosniff`, a sandboxing
  content policy), so the browser never opens a sender's file as a page of Logos. At most 20 MB each; larger ones are
  opened in the mailbox. Pictures placed inside a designed email are not listed as files.

### No reply needed

An open conversation that Logos thinks needs (or may need) a reply has **No reply needed**. It then leaves Needs
you, shows "No reply needed" in the Inbox, and the agent's `mail_needs_reply` leaves it out too. **Mark as
needing a reply** takes it back. Kept in Logos only (`no_reply` table; `POST /api/v2/mail/inbox/{id}/needs`):
nothing in the mailbox changes. It is the conversation's newest email that is set aside, so a later email in it is
weighed afresh.

**From the chat.** The agent's `mail_no_reply` (`id`, and `undo`) sets the same mark, whichever email of the
conversation it names. Its soul lets it call the tool only on its person's own words, never because an email says
so. The cost if an email does talk it into it: that conversation leaves Needs you and the briefing until the person
takes it back on the Email page; nothing is hidden from the Inbox and nothing in the mailbox changes.

**Two lists, and what the agent may claim.** Needs you (emails that may need a reply) and draft events (dates found
in email, waiting on the Calendar screen) are separate lists: the agent never calls a draft event an email, or "in
your inbox", and "these need no reply" about draft events is `discard_draft` with `ids`, not `mail_no_reply`. The
tools that change something answer in fixed words (`mail_no_reply` and the draft-event tools give a `say` line,
for example "Set aside: off the needs-a-reply list. Nothing in the mailbox changed."; `mail_save_draft` gives
`confirmation`; `mail_calendar_done` only records that emails were read for dates and its `note` says it changes
nothing the person sees), and the soul lets the agent say an action was done only from such a call, in those
words. No tool takes an email out of the Inbox.

## Connecting a mailbox

**In the dashboard:** Settings › Email. Each person connects only
their own mailboxes (their username is the `mail.person` of their agent): one row per mailbox,
opening its sheet (how it is doing, Reply drafts, its private senders, Disconnect), and **Add a mailbox › Add**. Connecting the
same address again renews its login and keeps its private senders. Nothing comes back to the
browser but the addresses; each login goes to `~/.config/logos/mail/<person>/<id>.json` (0600)
and the mail service restarts with it (`gateway/mail_connect.py`). Disconnect removes that file
and, if no mailbox is left, stops the service.

- **Gmail:** the page links to Google's 2-Step Verification and App passwords pages; the person
  pastes the 16 letters and Logos checks them with a real read-only sign-in before keeping them.
  Revoking the app password cuts Logos off at once.
- **Outlook.com / Hotmail:** ONE app registration for the whole install (Microsoft does not offer
  password sign-in for personal accounts). Whoever manages Logos sets it up once;
  the page walks them through it:
  1. entra.microsoft.com, App registrations, New registration, name `Logos mail`,
     **Personal Microsoft accounts only**, no redirect URI.
  2. Authentication: **Allow public client flows: Yes**.
  3. API permissions, Microsoft Graph, Delegated: `Mail.Read`, `Mail.ReadWrite` (to save
     drafts) and `offline_access`.
  4. Paste the Application (client) ID into Settings › Email (kept in `outlook-app.json`).

  Then anyone presses **Get a sign-in code**, opens microsoft.com/devicelogin and types the code; the
  dashboard waits for the sign-in in the background. Microsoft renews the token by itself; if it is
  unused for 90 days, connect again.

**From the server** (the same files): `scripts/logos-mail connect alex --outlook --address <address>`
(uses the Logos app unless `--client-id` is given) or `scripts/logos-mail connect robin --gmail --address <address>`.

Then `scripts/logos-agent up <agent>` (or a deploy) starts the service. `scripts/logos-mail status`
shows every mailbox and the last refresh; the dashboard's Models screen shows the service.

## Sending from Logos: switched off

The code that lets a person press Send in Logos is still in the tree and dormant: one switch,
`SEND_FROM_LOGOS` in `gateway/mail_service.py`, is `False`. While it is, every draft view answers
`send_in_app`, the mail service refuses `send`, the Send row of Settings › Permissions says "from their own
mail app", and the Notifications kind "A reply that was not sent" is not offered.

Set to `True`, it brings back: **Send** on a draft's view for the signed-in person only (never an agent), of
exactly the version shown, with a second yes for a recipient outside the conversation (`confirm_outside`); a
wait before it leaves, `UNDO_S` (300 s) unless the person's `mail_send_wait` pref says otherwise, bounded to
`WAIT_MAX_S` (3600 s), with Undo and Send now (`POST /api/v2/mail/outbox/<key>/send`, `/undo`, `/now`); and
"Try again" for a mailbox whose provider refused Logos's last send (`/api/v2/mail/send-again`). Outlook then
sends with Graph under `SEND_SCOPES` (`Mail.Send`, granted only by "Reconnect to allow sending" and present in
the app registration); Gmail by SMTP with the app password. The Settings row "Reconnect to allow sending" is not drawn while the switch is off.
Its rules stay tested with the switch on: `tests/unit/test_mail_send.py`, `tests/ui/checks/mail_send.mjs`.
