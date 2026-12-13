# People: adding and removing someone

People › Add a person (backlog F38) does in one flow what used to be done by hand for each new person:
a dashboard account, an agent definition, `scripts/logos-agent up`, a Matrix account, `scripts/logos-calendar add-person`,
and joining the household agent. Several households can share one Logos (decision D7): which household someone is in is
set in Settings › Households ([households.md](households.md)).

Code: `gateway/people.py` (the work), `gateway/people_api.py` (the endpoints), `gateway/html/invite.html` and
`gateway/html/reset.html` (the pages the person opens), `gateway/ui/people.js` (the screens). Tests: `tests/unit/test_people.py`, `tests/ui/checks/people_admin.mjs`.

## Adding someone

1. **An admin invites them.** People › Add a person: their name, a username (lowercase; it is also their agent's name, their
   chat name and their calendar name), an optional email, and what to set up: chat in Logos, their own calendar, joining
   the household agent, and whether their agent may read their email once they connect it. Logos makes their account in the
   *pending* state (it cannot sign in) and shows a link **once**: `https://<logos>/invite#<secret>`. Send it to them privately.
   It works once, for 1 to 14 days (7 by default). A lost link: open their page and make a new one (the old one stops working),
   or cancel the invitation.
   The link starts with the install's own address: `LOGOS_PUBLIC_URL` in `~/.logos/.env` (for example
   `https://logos.example.org`), else the first `https://` address in `LOGOS_PASSKEY_ORIGINS`. Without either it is the
   address of the page you made it on; made through an SSH tunnel that is `http://localhost:…`, which works only on this
   machine, so the page says so: send them the address they open Logos on, with the `/invite#…` part kept. The same goes
   for a password reset link.
2. **They open the link and choose a password** (at least 10 characters). Their account becomes active and they are signed in.
   The same password makes their chat account (`@<username>:<server>`) and their calendar account, while they wait; it is
   not kept anywhere else. If one of those fails, the rest still happens and their page says what failed.
   Their first screen is the set-up ([onboarding.md](onboarding.md)): their name, their agent's name and colour,
   the look, alerts, layout.
3. **In the background** (a minute or two):
   - their agent's definition is written from the template (below), outside the repo;
   - the agent gets its chat account, named as it will be in the chats, and a direct chat with the person, encrypted, is
     made from the agent's side: their Logos chat joins it by itself (no Join to press) and it shows in their chats. It is
     the agent's home room, where reminders and briefings go;
   - the agent is started (`up`, without loading a model on the model server). The new agent needs its own key in the
     model gateway (Bifrost, the `logos-models` container), which reads its keys only when it starts, so the model
     gateway restarts once: a reply being written at that moment, for anyone, is cut off and has to be asked again.
     Add people when the agents are quiet;
   - if they joined the household agent and it runs on this machine, it is restarted so it answers them and sees their busy
     times. If it does not run here, it knows them from its next start.

Their page (People › their name; 4 Dec: a header card with their role, household and last sign-in, then a table per section: set up, their agents, what their agent can reach, who can see what is theirs, the admin actions about them, and at the bottom their role, password and removing) shows each step. A failed step can be run again with **Run the setup again**; what is done
is kept. A restart of Logos in the middle marks the step as interrupted.

Changing their dashboard password later does not change their chat or calendar password.

**Passwords and sign-in.** Every Logos password is at least 10 characters (first setup, an invite, Settings › Your account,
an admin setting one). A new password signs that person out of their other devices at once; the device they changed it
on stays signed in (when whoever manages Logos resets it, every device of theirs is signed out: below). Ten wrong passwords in a row from one
address lock that address out of the account for 15 minutes; when the lock runs out the count starts again. The person
themselves, signing in from another address, is not held (7 Dec: before, anyone who could reach the sign-in page could
keep any account locked). A hundred wrong passwords within an hour, from wherever, lock the account for everyone for 15
minutes; a passkey still signs in. A locked sign-in is answered exactly as a wrong password is, so nothing says which
accounts exist. Usernames are always lowercase: one typed with capitals is stored without them, and a name that differs
from an existing one only in its case is refused.

**Fingerprint or face sign-in** (passkeys, 5 Dec) is beside the password, not instead of it, and is off until two
settings are made: [passkeys.md](passkeys.md). Removing someone stops their passkeys at once; restoring them within
the 30 days brings them back. A password reset keeps them.

### The template

The new agent is like the example person's agent (`agents/examples/person.yaml`): the general soul, the noticeboard, voice notes, web
search, the nightly tidy-up, the weekly digest, the morning briefing (with chat and a calendar), owners `[<username>]` and
chat only with them. The model, image and timezone are copied from the household agent. The Claude advisor starts **off**
(5 Dec): the definition has `advisor: {enabled: false, person: <username>}`, so turning it on later is setting
`enabled: true` and running `scripts/logos-agent up <username>` (docs/advisor.md). Once on, nothing is sent or spent unless
they approve each question, within the default monthly budget, and Settings › Permissions can turn "Ask Claude" off again.
They are never the budget admin (`admin: true`). Not included: the house speaker and the lights; add them to the definition
by hand if wanted. People added before 5 Dec have no advisor until `advisor:` is added to their definition and
`scripts/logos-agent up <username>` is run.

### Where it is kept

The repo is public, so nothing that names a person is written into it. Definitions made here live in
`~/.logos/people/agents/<name>.yaml` (0600, folder 0700; `LOGOS_PEOPLE_DIR` moves the whole folder). The runtime reads that
folder beside `agents/`: `scripts/logos-agent up <name>` works for them as for anyone, and a `<name>.local.yaml` beside the
definition is laid over it. An agent in `agents/` always wins over one of the same name there.

Joining the household agent is not an edit of `agents/household.yaml`: when the household agent's definition is loaded,
every person here with `person.household: true` is added to its `owners`, its `matrix.allowed_users`, and (with a calendar)
its `calendar.free_busy`.

A person's agent can also be written by hand: copy `agents/examples/person.yaml` to
`~/.logos/people/agents/<name>.yaml`, change its names, and run `scripts/logos-agent up <name>`. It has no `person:`
block, so it does not join the household agent by itself: put its person in `owners` and `calendar.free_busy` of the
untracked `agents/household.local.yaml`. The repo ships no person's agent; `agents/` holds only the household, dev and
bench agents.

## Their role and their password (4 Dec)

On a person's page, under **Role and sign-in**:

| What | Who may | Rules |
|---|---|---|
| **Logos admin / Member** (`PUT /api/v2/people/{username}/role` `{role}`) | Whoever manages Logos (`roles`) | Only someone who can sign in (not invited, not removed). Never the last Logos admin: making the only one an ordinary member is refused, themselves included ("make someone else a Logos admin first"). Takes effect at once: their open pages fetch a new session (`auth_db.renew_sessions`), so they keep working with the new role without signing in again. |
| **Household admin** on or off (`PUT /api/v2/people/{username}/household-admin` `{on}`) | Whoever manages Logos, for anyone in a household; a household admin, for the people of their own household (`household_admins`, the household checked by the route) | The same change as Settings › Households (`households.set_admin`): only a person of that household; someone in no household cannot be one. A household admin can make another person of their household one, or stop being one themselves. |
| **Reset password** (`POST /api/v2/people/{username}/password-reset` `{days?}`) | Whoever manages Logos (`password_reset`) | Not for yourself (Settings › Your account), not for someone invited (make a new invitation link) or removed. |

A **password reset** is a one-time link, like an invitation, so whoever manages Logos never knows the new password:
`https://<logos>/reset#<secret>`, shown once, working once for 1 day (`days`: 1, 3 or 7). At once: their old password
stops working (it becomes one nobody knows), every session of theirs ends on every device (`auth_db.end_sessions`), and an
earlier link stops working. They open the link (`gateway/html/reset.html`, `/auth/reset/check` and `/auth/reset/accept`,
the same protections as the invitation's: the secret in the `#fragment`, JSON only, rate limited, single use in one
database statement, only its SHA-256 kept in `password_resets`), choose a password of at least 10 characters, and are
signed in. Their chat and calendar passwords are not changed (as with Settings › Your account). Whoever holds the link can
set the password, so send it to them alone; if someone else used it, they would notice: their password no longer works.

**They are told.** Each of these, made by someone else, is a notification of kind "Changes to your account"
(`gateway/account_notices.py`; Alert or Quiet, never Off) and a phone alert at Alert, which reaches their phone even while
they are signed out: only what happened and who did it ("Your password was reset by Sam", "Sam made you a Logos admin",
"Sam made you the household admin of The Rivers"), never a link or a password.

Every change is in the admin actions (`person_role_set`, `household_admin_set` / `household_admin_unset`,
`password_reset_link`, `password_reset_done`), and on the person's page its own few.

## Taking an agent elsewhere (7 Dec)

Someone's agent as one encrypted file for another Logos, made from their page (Export agent) or by themselves in
Settings › Your account: [agent-export.md](agent-export.md). Nothing changes here when it is made.

Someone who had an agent on another Logos brings that file into their agent here themselves, once they are added and
their agent has started: Settings › Your account › Agent from another Logos (the same doc, "Bringing one in"). A copy of
the agent as it was is kept for 30 days.

## Removing someone

Their page › Remove (type their username to confirm). Not possible for yourself, for a Logos admin (make them an ordinary
member first, above), or for people whose agent is defined in the repo (set up by hand, removed by hand). Then, in the background:

- their account is suspended, their sessions end at once, and open invitations are cancelled;
- their agent is stopped and its two volumes (home: memories, chats, settings; brain) are archived into
  `~/.logos/people/graveyard/<name>/` (each archive is read back before anything is deleted), then the volumes are deleted;
  their definition moves there too;
- their calendar login is removed and nobody sees their calendar any more (it stays in the calendar volume);
- their mailbox login is deleted (they connect it again after a restore);
- the shared services forget their agent's keys, and the household agent of each household they belong to (with several
  households: every household agent that has them among its people) is restarted without them (the list is kept with
  the archives).

For **30 days** their page has **Restore**: volumes, definition, calendar login and account (with the password they had)
come back, the agent is started and each household agent they were one of (and that of the household they are in now) told. After 30 days Logos deletes everything for good, checking
every hour: the archives, their calendar, their dashboard account, their agent's secrets kept on this machine
(`~/.config/logos/agent-secrets/<name>.env`, and what OpenShell held of them), and it closes their chat account and
their agent's.

Until then their chat account stays open: they can still read rooms they are in (the household room) but no agent answers
them. Logos does not take them out of group chats by itself; if that matters, someone with the power in that room
removes them with Remove in the group's panel (≡). In the household's group that is any of its household admins
(level 50 there, docs/matrix-chat.md); a removed person loses their own level there at once.

## Who can see what

Each person's page lists the agents they use (and who shares them), what their own agent can reach, and who can see what is
theirs: their agent's chats and brain (only them; admins get no exception), their calendar (their agent, the other people's
agents and phones read only, the household agent busy times only), their email (their agent only, read only).
Whoever manages Logos opens the People screen and every page; a household admin opens it for their own households
(`people_view`: those households' people and agents, and those people's pages; never the sign-in email, the setup
steps, invitations or removals). A plain member does not open it at all, not even their own page (4 Dec:
`GET /api/v2/people` and `GET /api/v2/people/{username}` refuse them). Each person sees what is theirs in Settings ›
Who can see what; the
names other screens need (chat invites, the Advisor, notifications) come from `GET /api/v2/me/people`: the people of
your own household (everyone, for whoever manages Logos or when there are no households), name and sign-in name only.

## Admin actions

Every change an admin made to people, newest first (`audit_logs`, `GET /api/v2/people/audit`): on a wide screen a table
(When, Who, Action, About), grouped by day; on a phone one line each ("Alex removed Sam", the time under it). Filters:
All, People, Roles & passwords, Removals. Each row opens its detail: the exact time and, when the row kept any, what it
changed (the role now, the household, what was set up with an invitation, until when its link works). Who it was about
is named from their account, never by email. No secret is ever written there or in the logs: the invitation's secret
exists only in the admin's browser and the link; Logos keeps its SHA-256.

There is no "remove all accounts and start again" button any more (removed 4 Dec: nobody should be one press from
signing the whole household out). Rows it left in the log still read "reset all accounts".

## Security, in short

- Admin only (`people`, `roles`, `password_reset`; a household admin `people_view` and `household_admins` for their own
  household), with the CSRF check, for everything but the invitation and reset pages and their endpoints.
- The invitation secret is 256 bits, single use (marked used in the same database statement that checks it), expiring,
  stored only as a hash, and travels in the address's `#fragment` (never sent to a server, so not in any log or Referer) and
  then in a JSON body. The invitation page removes it from the address bar at once and sends no Referer. Its endpoints are
  rate limited and accept JSON only.
- Usernames that could pass for something else are refused: `*-agent` (agents' chat accounts), `logos*`, `household`, test
  agents, and a name whose old agent volumes still exist or that is in the graveyard.
- A taken chat name is refused before anything is made; an existing chat account is never taken over.
- The middleware refuses a session whose account is no longer active, so removing someone takes effect immediately.
- Adding or removing someone never loads or reloads the model on the AI computer.

## Backups

The nightly export (`scripts/logos-backup-export`) has their brains and memories like everyone's (it finds agents by their volumes) and the definitions as `people-agents.tar.gz`. Since 13 Dec it also has the graveyard: each removed person's 30-day copy as `kept-removed-<name>.tar`, checked against its recorded checksums first, so a removal can still be undone after losing the machine ([backups.md](backups.md#a-kept-copy)). Settings › Backups › Agents shows, per person, whether last night's backup has it.
