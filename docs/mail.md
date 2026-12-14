# Mail: each person's agent reads their own email

Story E1 (read), F43 (several mailboxes, 27 Nov 2026), E2 (the agent drafts replies, 27 Nov), E3 step 1
(the agent saves reply drafts in the person's own Drafts, 4 Dec). Decided 20 Nov 2026: read, then
drafts, then sending only after the person presses **Send** on the dashboard (E3 step 2, 4 Dec: "The person sends", below). Each person's own agent; the household agent never: `mail_host.uses_mail` is
false for it, the service is given no token for it, and `scripts/logos-agent up` stops with an error if a
`mail:` is added to its definition.

**11 Dec: nothing is sent from Logos.** The owner: no Send for any mailbox, "we just have Open Outlook", "same with Gmail". Every draft is in the mailbox's own Drafts and its page in Logos has one button, Open Outlook or Open Gmail; the person sends it there. One switch, `SEND_FROM_LOGOS` in `gateway/mail_service.py` (False), brings back everything "The person sends" describes below; its rules stay tested with the switch on.

## How it fits together

- **The agent never holds a mail login.** It calls the Logos mail service
  (`gateway/mail_service.py`, container `logos-mail`) on the Docker bridge, port 8099, MCP, with its
  own token. The service answers each agent for its own person's mailboxes only.
- **Several mailboxes (F43).** A person can connect as many as they like, Gmail and Outlook
  mixed. The tools look in all of them, each email says which `inbox` it is in, and every tool
  takes an `inbox` (an address, part of one, or "gmail" / "outlook") to look in one only. Email
  ids are `<mailbox id>:<id>`.
- **A local copy.** Every 5 minutes the service copies the last 90 days of Inbox and Sent of each
  mailbox into `logos-mail-state` (SQLite), and the tools read the copy. No agent can send, delete,
  move or mark mail: Gmail is read with `BODY.PEEK`, Outlook with GET requests only; the one write an
  agent can cause is a draft (E3 step 1, below), which may replace only a draft it saved itself and that
  hasn't been changed since. Sending is the person's own (E3 step 2).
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
  only the nine tools: the five read tools below, `mail_no_reply` (11 Dec), `mail_for_calendar` /
  `mail_calendar_done` for dates in email (docs/calendar.md), and `mail_save_draft` (E3 step 1).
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
| `mail_thread` | The whole conversation, oldest first, who said what (quoted copies cut out); the person's other recent emails to that correspondent; three of their own emails to write like them; the reply facts of the newest received email; `reply_to_id` (that email) and `drafts_here` (below) |
| `mail_no_reply` | 11 Dec: its person said in the chat that an email needs no reply: the conversation's newest received email is set aside (the Email page's No reply needed), so `mail_needs_reply` and the briefing leave it out; `undo` takes it back. Nothing in the mailbox changes |
| `mail_save_draft` | E3 step 1: a reply saved in the Drafts of the inbox the email came to, threaded to it; or, without an email to answer, a new email to the addresses given (9 Dec); never sent (below) |

The morning briefing gets one line: how many emails need a reply ("reply" only), and the first senders.

## Drafting replies (E2)

The agent writes a reply in the chat, marked **Draft reply to <name>** (not sent), and asks: copy
it if it works, say what to change, or skip. The person sends it from their own mail app. **The agent
sends nothing**; there is no tool for it (a draft saved in the mailbox can be sent by the person from
Logos: "The person sends", below). The rules are in `souls/_shared/mail.md`, "Drafting replies".
Where the person allows it, the draft is also saved in their mailbox (E3 step 1, below).

The problem (27 Nov): the agent was not good at telling what needs a reply or what earlier emails
said. So the service works out the facts itself, `reply_facts` in `gateway/mail_service.py`, and
gives them with each email:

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

## Saving drafts in the mailbox (E3 step 1, 4 Dec 2026)

Every email the agent writes, a reply or a new email, is saved straight away in the mailbox's own
**Drafts** with `mail_save_draft` (13 Dec 2026: no "shown in the chat first, saved if asked"), unless the
person turned that off for the mailbox or the household admin lowered it; a reply goes in the same
conversation. The agent tells the person it is there to check and send themselves, and ends with a link
that opens the mail app (below). **The agent still sends nothing**: the person presses
Send in their own mail app, or in Settings › Email › Drafts to send (E3 step 2, below).

- **A new email (9 Dec 2026)**: asked to write to someone about something no email is about, the agent could only
  offer to put it under an unrelated conversation. `mail_save_draft` without `id` now takes `to`, `subject`,
  `body` (and `cc`, `inbox`): a new email in Drafts, at most 5 people, addresses the person gave or their
  mail shows. It is sent from the only inbox with drafts on, or the one that already writes with that address;
  otherwise the agent asks which. Until 9 Dec the tool took no addresses at all, so a hidden instruction in an
  email could not make the agent address anything; what stands in its place: only the person sends, the draft
  shows who it is to, and an address the inbox has never written to or heard from is said to the person by the
  agent and asked about once more before sending ("Send to a new address?").
- **How, per provider** (`gateway/mail_service.py`):
  - Outlook.com: Microsoft Graph `POST /me/messages/{id}/createReply` (or `createReplyAll`), which
    threads it; then `PATCH /me/messages/{draft}` sets its body to the agent's text alone (plain text
    made into simple HTML) and, if asked, the subject. It asks for an `X-Logos-Draft: 1` header (a
    header only; if Graph will not take it on a reply, the draft is saved without).
  - Gmail (IMAP, app password): the original's headers are read again (`BODY.PEEK`, nothing marked
    read), then an RFC 822 reply is APPENDed to the folder Gmail marks `\Drafts`, with the `\Draft`
    flag, `In-Reply-To` / `References` (Gmail threads it with the original), `Re:` subject and
    `X-Logos-Draft: 1`.
- **The link in the chat (13 Dec 2026)**: the tool answers `open`, a Markdown link to Logos's own
  `GET /mail/open?box=<mailbox id>` (no address in it), and its note asks the agent to say which inbox's
  Drafts folder and to end with that link. Opened, Logos checks the mailbox is the signed-in person's own
  (anything else: 404, the same as an id that does not exist) and redirects by device (`mail_host.app_link`,
  the same rules as the Open Gmail / Open Outlook button, `mail-outbox.js` `mailAppHref`):
  - Android: Gmail `intent://mail.google.com/mail/#Intent;scheme=https;package=com.google.android.gm;…`,
    Outlook `intent://emails#Intent;scheme=ms-outlook;package=com.microsoft.office.outlook;…`, each with
    `S.browser_fallback_url` = the web page, which Chrome opens when the app is not installed.
  - iPhone / iPad: `googlegmail://`, `ms-outlook://emails` (no fallback).
  - Anything else: the web page (Gmail's Drafts for that account; Outlook's Drafts folder).
  Neither app can be opened at its Drafts folder or at one account from a link: on a phone the app opens at
  its inbox, and the agent's words say which Drafts folder. The chat shows the link without the ↗ and, on a
  phone, opens it in place (so Chrome can hand it to the app); elsewhere in a new tab.
- **To whom**: the sender only (Reply-To first). `reply_all` adds everyone else on the email in Cc,
  never the person; there is no free To or Cc: the agent cannot address a draft to anyone else.
- **Rules the service enforces**: only the agent's own person's mailboxes (the same token and
  mailbox rules as reading; the household agent has no token at all); only a mailbox whose switch
  is on; only a login that may write; not when the household admin lowered "Save drafts in the
  mailbox" for the agent (Settings › Permissions: Suggest or No access); text only, at most 10,000
  characters; at most 20 drafts a day per agent. Each saved draft is noted in `drafts_saved` (who,
  which mailbox, when; never the text).
- **No way for an agent to send.** There is no tool that sends, deletes or moves (saving a draft can remove
  only the agent's own earlier draft, below), and saving a draft
  cannot reach a send request (`Outlook._write` refuses any; `tests/unit/test_mail_drafts.py`). The
  one code path that sends is the person's own Send (E3 step 2, below).
- **Read back, and said only as checked** (14 Dec 2026: an agent said a draft was in its person's Drafts
  when nothing had been saved). After every save, `replaces` or not, the service reads the draft back
  (`read_draft`). Found: `verified: true` and `confirmation`, the one line the agent says about where it is
  ("I've drafted it. It's in the Drafts folder of …", "I've updated it…", or that the earlier one stays too,
  with `kept_because`). Not found, or the mailbox did not answer: `verified: false` and `unconfirmed` ("I
  couldn't confirm it is in the Drafts of …: please have a look there"); `saved` stays, as the mailbox took
  it. The rules (`souls/_shared/mail.md`) allow no other claim, and none without a save in that answer.
- **Replacing its own draft** (13 Dec 2026, the owner's decision: "only a draft it saved itself"). Asked
  for changes, the agent saves the whole new draft with `replaces`: the earlier draft's `draft` id, which
  each save returns and `your_draft` in `mail_thread` repeats. The new draft is saved **first**; then the
  old one is removed only if all of these hold, else it stays in Drafts and the agent is told why
  (`replaced: false`) and says so:
  - the service's own record (`drafts`) says **this agent** saved it, for this person, in **the same
    mailbox** as the new one (never another agent's, never one the person wrote in Logos);
  - it still waits there unsent (not being sent, sent, discarded or already replaced);
  - the mailbox finds it **as it was saved**, so the person has not changed it since. How it stood is
    noted at saving in `draft_marks` (never its text). Gmail: exactly one message in the `\Drafts`
    folder with that Message-ID, still marked `X-Logos-Draft: 1`, whose recipients, subject and text
    hash (`draft_version`) to what was saved. Outlook: the same message id (Graph gives a moved message
    a new one), still `isDraft`, still in the Drafts folder, its `changeKey` unchanged.

  Gmail removes it by flagging that one UID `\Deleted` and `UID EXPUNGE` of that UID alone (never a
  plain `EXPUNGE` of the folder; if the expunge fails the flag is taken off again). Outlook deletes that
  one message. A failure at any step leaves both drafts. The replaced one leaves Drafts to send and the
  chat's "Open draft" line (state `replaced`). This is the only thing an agent can remove, and only its
  own draft (`Gmail.remove_saved`, `Outlook.remove_saved`, `Service._replaced`;
  `tests/unit/test_mail_draft_replace.py`).
- **The switch.** Settings › Email › Reply drafts: one switch a mailbox, "Let <agent> save drafts
  here" (`drafts` in the login file, `PUT /api/v2/mail/drafts`). **On unless the person turns it off**
  (13 Dec 2026; until then it was off until turned on). Only that PUT writes `drafts`, so a login file
  without it is a switch never touched, which counts as on (`mail_host.drafts_on`); `false` is the person's
  own off and stays off. An Outlook mailbox connected read-only is therefore `reconnect` until it is signed in
  again, and the agent says once how. Changing it restarts the mail service only (a few seconds); the agents keep running.
  `mail_thread` gives the agent `drafts_here`: `on`, `off`, `reconnect` (switched on, connected
  read-only), or the table's `suggest` / `none`; it drafts in the chat unless `on`.
- **Write permission.** Outlook sign-ins made from 4 Dec ask for `Mail.Read` and `Mail.ReadWrite`
  (ReadWrite creates and changes messages; it cannot send); what Microsoft granted is kept in the
  login file (`scope`). The service refreshes its reading token with `Mail.Read` as before and asks
  for `Mail.ReadWrite` only to save a draft. A Gmail app password can always append to Drafts.
- **Mailboxes connected before 4 Dec** (Outlook): read only. Reading carries on unchanged; the
  tool answers "This mailbox was connected read-only: reconnect it in Settings › Email to let me
  save drafts", and Settings › Email shows **Reconnect** ("Reconnect to allow drafts") under that
  mailbox. **What the person does**: Settings › Email › Reply drafts, press **Reconnect** (or turn
  the mailbox's switch on: that starts it), open Microsoft's page, type the code, sign in as that
  mailbox and allow "Logos mail" (it now asks to read and to save drafts). The login is renewed in
  place: the same mailbox, its private senders and its copy kept. Then turn its switch on if it is
  not. The app registration needs `Mail.ReadWrite` among its Delegated permissions if Microsoft
  says one is missing (AADSTS65001). `Mail.Send` only if people are to send from Logos (below).
- **Permissions**: Settings › Permissions, Email, "Save drafts in the mailbox": Act and tell for a
  person's agent where a switch is on (Checked by the mail service; the switch is the Setting part;
  the telling is Told); Suggest (in chat only) when off; the household agent: Locked. The household
  admin can lower it (No access / Suggest / Act and tell); the mail service is restarted with it.
  Delete or move stays Locked; Send is Suggest and locked there (below). Since 4 Dec the admin can also turn an agent's reading off there
  (Email, "Read": every email tool is refused, and its drafts and calendar events from email go with it) or only its
  calendar events from email (Calendar, "Calendar events from email": `mail_for_calendar` gives it no email, and what
  came meanwhile is never looked at later). Both are the mail service's own refusals, from `read` and
  `calendar` in the agent's entry of its config; docs/permissions.md, "Email".

## The person sends (E3 step 2, 4 Dec 2026)

**The rule: an agent can never send mail. Only the person, pressing Send on their own screen while
signed in, sends; and what is sent is exactly the draft they were shown.** The mail service enforces
it, not the agent's instructions.

- **Where.** Settings › Email › **Drafts to send**: the drafts the person's agent saved, newest
  first. One opens in a sheet: the mailbox it goes from, To / Cc / Bcc, the email it answers, the
  subject and the text (both can be changed there; who it goes to is changed in the mail app).
  **Discard** deletes it from Drafts (asks first). **Send** starts the wait (below), then it is sent
  from that mailbox, as a reply in the same conversation, and the list says Sent. The draft is
  always also in the person's own mail app, where they can send it as before.
- **Two more ways to the same sheet** (4 Dec). *Notifications*: one item per draft that waits, "A
  reply to Sam is ready to send": the sender's name as their email showed it, never an address, the
  subject or a word of the text (`mail_connect.draft_items`; asked of the service as that person,
  kept a minute, dropped at once on Send, Undo, Discard or a change). Its link,
  `#/settings/email/draft-<key>`, opens that draft's sheet. The kind is **Drafts to send**
  (Settings › Notifications › Email): in Notifications only by default, Alert or Off by choice. It
  goes when the draft is sent or discarded. *The chat with the agent that saved it*: a line over the
  box you type in, "A reply to Sam is ready to send · Open draft" (`chatDrafts` in
  `gateway/ui/mail-outbox.js`), from what the service noted when the agent saved the draft (which
  agent, which email), not from the agent's words; it is a line of the chat screen, not part of any
  message. Both open the one sheet (`openDraft`): the same checks, the same Send. There is no other
  way to send.
- **Wait before sending** (4 Dec; its row was taken out of Settings on 11 Dec, when sending from Logos went: the pref is still read if `SEND_FROM_LOGOS` is switched back). Settings › Email › Reply drafts: each person's own (the pref
  `mail_send_wait`: at once, 10 or 30 seconds, 1, 5, 10 or 30 minutes; **5 minutes** unless chosen).
  The dashboard reads it from the login of whoever pressed Send, never from the page, and the
  service bounds it again (0 to 60 minutes, `wait_seconds`). During the wait the sheet may be
  closed: the row in Drafts to send says "Sending at 14:32" with **Undo** and **Send now**
  (`POST /api/v2/mail/outbox/<key>/now`: no more waiting, the same check at sending), the sheet has
  the same two, and the Notifications item says it is waiting to be sent. One send per draft:
  Send on one that waits is refused; changing or discarding one that waits cancels the send.
- **Only the person's own screens.** The service's `POST /drafts` (ops `list`, `view`, `check`, `edit`,
  `discard`, `send`, `send_now`, `undo`) takes one credential: the token of Logos's own screens for one person
  (`mail_host.person_token`: an HMAC of Logos's own key, which never enters a sandbox, in `people`
  of the service's config). **Every agent token is refused there (401)**, and a person's token is
  refused at `/mcp`. The dashboard's routes (`/api/v2/mail/outbox…`, `gateway/mail_connect.py`) need
  a signed-in session and the CSRF header for anything that changes, and always act as the signed-in
  person: there is no way to name someone else. A draft is found only by its person
  (`drafts` table: where each draft is and how far it got; never its text). No tool and no sandbox
  rule leads to any of it.
- **Exactly what was shown.** The draft is read from the mailbox each time, never from a copy in
  Logos. Its `version` is a hash of who it goes to (To, Cc, Bcc), its subject and its text. Send
  carries the version shown; the service reads the draft again and refuses when it differs
  (`changed`: the page shows the draft as it is now, to read again), and checks once more at the end
  of the wait. Changes typed in the sheet are saved first, and the version sent is that one.
- **Someone outside the conversation.** A recipient who is not in the conversation the draft answers
  (nor one of the person's own addresses) is pointed out in the sheet, and Send is refused
  (`confirm_outside`) until the person answers "Send outside this conversation?" with Send.
- **Undo, and a restart during the wait.** Send only starts the wait, in the service; Undo or
  Discard during it sends nothing. What waits is kept in the service's own state (`drafts` table:
  the draft's key, its person, the version shown, when it is due; never its text), so a restart
  (a deploy) does not drop it: at start, a send whose time is still ahead is taken up again for the
  rest of its wait. One whose time passed while the service was down is **not** sent late: it goes
  back to a draft marked "Not sent: Logos restarted while it was waiting…", for its person to send
  again. The version is checked again at the moment of sending whatever happened in between; a draft
  that changed, or a mailbox that refuses, likewise leaves a draft marked Not sent with the reason.
  Each of these raises a Notifications item of the kind **A reply that was not sent** (an alert on
  the phone unless its person chooses otherwise), which opens the draft.
- **How it is sent.** Outlook: Graph `POST /me/messages/<draft>/send` with a token asked for
  `Mail.Send` at that moment only (the draft Graph made with createReply is already threaded; Graph
  moves it to Sent Items). Gmail: the draft's own message (its In-Reply-To and References kept, Bcc
  and Logos's marker header taken off) by SMTP to `smtp.gmail.com:465` with the app password; Gmail
  files the copy in Sent Mail in the same conversation; then the draft is removed from Drafts.
- **When it fails** the draft stays in Drafts, the list says "Not sent" and why, and Send can be
  pressed again. If Gmail sent it but the draft could not be removed, it counts as sent and says to
  delete the draft.
- **Outlook needs to be reconnected to allow sending.** Sign-ins ask for `Mail.Read` and
  `Mail.ReadWrite` only, as before. An Outlook mailbox therefore cannot send from Logos until its
  person presses **Reconnect to allow sending** (Drafts to send, or in the draft's sheet): the same
  sign-in code as before, for that mailbox only, now also asking for `Mail.Send`
  (`POST /api/v2/mail/outlook {box, send: true}`); a mailbox that has it keeps it at later
  reconnects. Until then the sheet has no Send button, the service refuses (`reconnect`) and nothing
  is asked of Microsoft. **Whoever manages Logos adds `Mail.Send` to the app registration's
  Delegated permissions first** (entra.microsoft.com, App registrations, Logos mail, API
  permissions), or Microsoft refuses the sign-in (AADSTS65001). Gmail needs nothing: an app password
  can already send. Granting `Mail.Send` gives Logos's login the ability to send; the only code that
  uses it is the person's own Send above.
- **What the agent learns.** `mail_thread` gives `your_draft`: that its draft is waiting, was sent
  or was discarded, and the day. Not what the person changed, nor who it went to. `mail_save_draft`
  tells it where its person can send from.
- **Permissions.** Email › Send: **Suggest** for a person's agent that can draft ("prepares a
  reply as a draft; its person presses Send"), **locked**: never a setting and never higher. No
  access for the household agent, an agent without email, or one whose reading or drafting was
  turned off. Private senders are untouched: the agent never sees their email, so it never drafts
  to them.
- **Sent or deleted in the mail app** (14 Dec). Each refresh of a mailbox (`sync`, after Inbox and
  Sent are copied) looks for its open drafts (`saved`, `failed`; never one being sent, replaced or
  discarded) in the mailbox (`_check_drafts`; Gmail: one IMAP session, by Message-ID; Outlook: a
  Graph GET per draft). Found: it stays. Missing: **sent** when its conversation has something in
  Sent since it was saved (a new email's own conversation is learned while it is still found),
  else **gone**, but only when it was missing at two checks at least `DRAFT_MISS_S` (4 min) apart.
  A Gmail draft changed in Gmail itself may come back under another Message-ID and without
  `X-Logos-Draft`: while Drafts holds a draft in its conversation (`X-GM-THRID`: the one it
  answers, or its own as last seen) it counts as there. A saved draft whose conversation was
  answered since (`answered`) is no Notifications item. Pressing **Open Gmail / Outlook** on a
  draft, then coming back to Logos, checks that draft at once (op `check`,
  `POST /api/v2/mail/outbox/<key>/check`: missing, the mailbox is copied again first); the sheet
  then says "Sent from your mail app." and Notifications look again. The draft's phone alert is
  taken back once it no longer waits: a push of `{"clear": "n-maildraft:<key>"}` that the service
  worker answers by closing that tag (`push.clear_on`, `notify_watch.withdraw`); none to Apple's
  push service, which ends subscriptions whose pushes show nothing (there the page closes it when
  Logos opens the draft). Tests: `tests/unit/test_mail_drafts_gone.py`, screen check
  `mail_draft_back_from_app`.
- **Tests.** `tests/unit/test_mail_send.py` (an agent token refused at `/drafts` for every op; only
  the owner; a changed draft refused at Send and after the wait; outside recipients; Undo; restart;
  Outlook without `Mail.Send`; Gmail's threading headers and removal from Drafts; a failure keeps
  the draft; what the agent is told), with made-up Graph, IMAP and SMTP: no test talks to a mail
  provider. Screen check: `tests/ui/checks/mail_send.mjs`.

## The Email page (9 Dec 2026, Beta)

`#/email`, in the side menu and the phone's screens: the person's own mail as a mail page (`gateway/ui/email.js`).

- **The list**: conversations, one row each (who, subject, how it starts, when, and a mark: Draft ready, New email
  ready, Needs a reply, May need a reply, Sending at…). *Needs you* holds the drafts to send and the emails that may
  need an answer (worked out as `mail_needs_reply` does); *Inbox* the last two weeks; *Sent* what left in the last day.
- **The conversation**, beside the list (a second screen on a phone, `#/email/c/<id>`): every email of it as it
  reads, the newest open, the quoted copies of earlier ones cut off. Under it the draft that answers it, in the same
  editor as the sheet (`draftPane` in `mail-outbox.js`): change, discard, Send, Undo. With no draft: "Ask <agent> to
  draft a reply", with a line for what to say, which asks the person's agent in its chat.
- **Several at once**: tick drafts in the list, one Send. Each is sent exactly as it reads then and still waits its
  "Wait before sending". One that needs a second look (a new address, changed meanwhile, no permission to send) is
  not sent: it stays, to open.
- **Where it comes from**: `GET /api/v2/mail/inbox` and `/api/v2/mail/inbox/{id}` (the mail service's `inbox_view`
  and `conversation`), asked as the signed-in person with their own token, from the service's copy of their own
  mailboxes only. Private senders are not in that copy, so they are not here either.

- **Second pass (9 Dec)**: a search of the copy (`GET /api/v2/mail/search?q=`, received and sent); unread
  conversations marked (as the mailbox had them at the last sync; opening one here does not mark it read there);
  links in an email can be pressed; "Show quoted text" shows the whole email; **New email** and "Write it yourself"
  save a draft the person wrote (`POST /api/v2/mail/outbox`, the service's `draft_write`: needs a login that may
  write, not the agent's drafts switch); and To and Cc can be changed in the draft editor (`PUT …/outbox/{key}`
  with `to`, `cc`). Someone added to a reply who is not in the conversation is still asked about once more at Send.
  With nothing in *Needs you*, no email is opened by itself.
- **Not yet**: formatted (HTML) emails and pictures, opening attachments, archive and delete, marking read.

Other kinds of messages can join the list later. The inboxes and their switches stay in Settings › Email.

### A designed email, as it was designed (9 Dec 2026)

An email of words is shown as its text, as before. A designed one (a newsletter, a ticket: its HTML has a table or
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
- **The text itself** (what the agents read, and what the page shows for an email of words) no longer has what only
  a designed email's pictures left in it: characters that show nothing, a picture's address in brackets, and lines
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

## Connecting a mailbox

**In the dashboard (F40, 23 Nov 2026; F43, 27 Nov):** Settings › Email. Each person connects only
their own mailboxes (their username is the `mail.person` of their agent): one card per mailbox
(how it is doing, its private senders, Disconnect) and **+ Add another mailbox**. Connecting the
same address again renews its login and keeps its private senders. Nothing comes back to the
browser but the addresses; each login goes to `~/.config/logos/mail/<person>/<id>.json` (0600)
and the mail service restarts with it (`gateway/mail_connect.py`). Disconnect removes that file
and, if no mailbox is left, stops the service.

- **Gmail:** the page links to Google's 2-Step Verification and App passwords pages; the person
  pastes the 16 letters and Logos checks them with a real read-only sign-in before keeping them.
  Revoking the app password cuts Logos off at once.
- **Outlook.com / Hotmail:** ONE app registration for the whole install (Microsoft turned off
  password sign-in for personal accounts in September 2024). Whoever manages Logos sets it up once;
  the page walks them through it:
  1. entra.microsoft.com, App registrations, New registration, name `Logos mail`,
     **Personal Microsoft accounts only**, no redirect URI.
  2. Authentication: **Allow public client flows: Yes**.
  3. API permissions, Microsoft Graph, Delegated: `Mail.Read`, `Mail.ReadWrite` (to save reply
     drafts, E3 step 1) and `offline_access`. `Mail.Send` only if people are to send drafts from
     Logos (E3 step 2: each then reconnects their mailbox "to allow sending"); without it Outlook
     drafts are sent from the mail app as before.
  4. Paste the Application (client) ID into Settings › Email (kept in `outlook-app.json`).

  Then anyone presses **Get a sign-in code**, opens microsoft.com/devicelogin and types the code; the
  dashboard waits for the sign-in in the background. Microsoft renews the token by itself; if it is
  unused for 90 days, connect again.

**From the server** (the same files): `scripts/logos-mail connect alex --outlook --address <address>`
(uses the Logos app unless `--client-id` is given) or `scripts/logos-mail connect robin --gmail --address <address>`.

Then `scripts/logos-agent up <agent>` (or a deploy) starts the service. `scripts/logos-mail status`
shows every mailbox and the last refresh; the dashboard's Models screen shows the service.

## From one mailbox each to several (F43)

Nothing to do by hand, no reconnecting. The first time the new code reads a person's mailboxes
(the deploy's `logos-agent up`, or opening Settings › Email), their old `<person>.json` moves to
`<person>/<id>.json`, marked `carried_over`. When the service starts with it, the mail it had
already copied (kept per person before) is given to that mailbox, with when it was last refreshed,
and an Outlook mailbox keeps Microsoft's rotated token (`outlook-<person>.token` becomes
`outlook-<id>.token`). The agents get `mail_thread` with the new sandbox rule, so each mail agent
is restarted by the deploy.

### Refresh, Mark as read, Drafts, and the menu's dot (11 Dec 2026)

- **Refresh** (the round arrow beside the search) copies the person's own mailboxes again now
  (`POST /api/v2/mail/refresh`), instead of at the next five-minute turn, then reads the list again.
- **Mark as read** (beside the subject, only while the conversation is unread) marks its unread Inbox emails read
  **in the mailbox itself** (Gmail: the `\Seen` flag; Outlook: `isRead`), then in the copy
  (`POST /api/v2/mail/inbox/{id}/read`). This is the one thing besides drafts that Logos changes in a mailbox. It is
  the person's own act from their own screen: no agent tool does it, and the sandbox rule lets none through.
- **Read in the mail app** now shows here too: each refresh asks the mailbox which Inbox emails of the last 30 days
  are unread, and the copy follows (before, an email kept the unread it was copied with).
- **Drafts** is a tab with every draft that waits, replies and new emails alike. Only the drafts saved through Logos
  (by the agent or written on this page): one started in the mail app is not listed.
- **Nothing is sent from the list.** The ticks and "Send ticked" went, since no mailbox sends from Logos; a draft
  opens in the mail app.
- **The draft**: To, then Subject, then the text. Cc waits behind a button at the end of To's row and gets its line
  under To when pressed (it is there from the start when the draft has someone in Cc). Under its conversation the
  "Replying to …" line is gone; the sheet opened from the chat or a notification keeps it.
- **The side menu's dots**: a screen has a small dot while something there waits for you: Email (what Needs you
  counts), Agents (an unread message from an agent), and any screen a counted notification points to (Claude
  Advisor's questions, a Calendar suggestion). Notifications keeps its number.

### No reply needed (9 Dec 2026)

An open conversation that Logos thinks needs (or may need) a reply has **No reply needed**. It then leaves Needs
you, shows "No reply needed" in the Inbox, and your agent's `mail_needs_reply` leaves it out too. **Mark as
needing a reply** takes it back. Kept in Logos only (`no_reply` table; `POST /api/v2/mail/inbox/{id}/needs`):
nothing in the mailbox changes. It is the conversation's newest email that is set aside, so a later email in it is
weighed afresh.

**From the chat (11 Dec 2026).** A person told their agent twice that an email needed no reply; the agent had no
tool for it, called `mail_calendar_done`, said it was marked, and the next briefing named the email again. The
agent now has `mail_no_reply` (`id`, and `undo`), which sets the same mark, whichever email of the conversation it
names. Its soul lets it call the tool only on its person's own words, never because an email says so. The cost if
an email does talk it into it: that conversation leaves Needs you and the briefing until the person takes it back
on the Email page; nothing is hidden from the Inbox and nothing in the mailbox changes.
