# Matrix: talking to agents privately

Matrix is the chat server under the Logos chat: people chat with their agents in Logos, and Matrix carries the messages. Every message stays on the household's own machines and is end-to-end encrypted.

- **Server:** Continuwuity, in the `logos-matrix` container and volume (`gateway/matrix_host.py`).
  - It listens on localhost, so `tailscale serve` can give it an HTTPS address on the tailnet.
  - It also listens on the Docker bridge, which is how agent sandboxes reach it.
  - It is not reachable from the LAN or the internet.
- **Federation is off.** The server never talks to any other Matrix server, and nothing ever looks up its name.
- **Server name:** `example.org`. It is permanent and part of every ID (`@alex:example.org`). It does not have to resolve.
- **Signing in:** people connect each browser in Logos › Settings › Chats & devices. The server's client address is the tailnet address (`logos.<tailnet>.ts.net`), and its `/.well-known/matrix/client` answers with that same address; any other Matrix app can sign in there too, but the household uses Logos only.

## Settings

Settings live in `~/.config/logos/matrix.env` on the Logos machine, never in the repo. Make the file
before starting the server or any agent:

```shell
mkdir -p ~/.config/logos
cat > ~/.config/logos/matrix.env <<EOF
MATRIX_SERVER_NAME=example.org
MATRIX_REGISTRATION_TOKEN=$(openssl rand -hex 24)
MATRIX_ADMIN_PASSWORD=$(openssl rand -hex 24)
EOF
chmod 600 ~/.config/logos/matrix.env
```

- `MATRIX_SERVER_NAME` (required): the end of every chat ID, `@alex:example.org`. Pick any name; it
  never has to resolve, but it **cannot be changed later**. A name you own, or a made-up one, is fine.
- `MATRIX_REGISTRATION_TOKEN` (required): the secret new accounts are made with. Logos uses it for
  agents and for people added from People › Add a person.
- `MATRIX_ADMIN_PASSWORD`: the password of `@logos-admin`, the server's own admin account. Logos makes
  that account on the server's first start (with the one-time token the server prints in its log) and
  needs it for password resets and removing people.
- `MATRIX_CLIENT_URL` (optional): the HTTPS address other Matrix apps would use, for example the
  Tailscale address below. The Logos chat does not need it: it reaches the server through the
  dashboard, at the dashboard's own address, on a plain LAN as well as over Tailscale.

**When the server starts.** The server (the `logos-matrix` container) is started by the first
`scripts/logos-agent up <name>` of an agent with Matrix on, and restarted only when `matrix.env`
changes. To start it on its own, for example before any agent:

```shell
scripts/logos-matrix up
```

It keeps running after that: Docker starts it again when the machine restarts.

**The admin account.** Every `up` (this one, and an agent's) checks that `@logos-admin` can sign in and
makes it when it does not exist, with the first-user token a new server prints in its log a moment after it
starts (Logos waits up to 15 seconds for it). `scripts/logos-matrix up` then says "Admin account made:
@logos-admin" or "Admin account already there: @logos-admin" (never the password). If it says "@logos-admin cannot sign in and the server offers no
first-user token", the server already has accounts and `MATRIX_ADMIN_PASSWORD` is not that account's
password: put the right one back in `matrix.env`. Agents still start without it; only password resets and
removing someone need it.

- To reach it from other Matrix apps over Tailscale, once per machine:

  ```
  sudo tailscale set --operator=$USER
  tailscale serve --bg --https=443 http://127.0.0.1:6167
  ```

## Agents

Each agent is set up in `agents/<name>.yaml`:

```yaml
matrix: {enabled: true, e2ee: required, allowed_users: []}
```

Who may chat with it is filled in by Logos: a person's own agent allows its person, and the household agent
its household's people (the first admin at setup, People › Add a person, the person's own page). List someone
in the untracked `agents/<name>.local.yaml` (as `@name:example.org`) only for an agent you set up by hand.

On its first `up`, the agent gets its own account, `@<name>-agent`. Its login is kept in the agent's home volume.

- **Encryption:** the agent sets up cross-signing on first connect. It writes a recovery key to `/opt/data/matrix-recovery-key` (mode 0600) and is given that key on every later start, so it stays verified when its sandbox is rebuilt.
- **Sandbox policy:** the `matrix` rule in `infra/agent-image/policy.yaml` allows encoded slashes in request paths. Matrix secret-storage key IDs need them; without this, cross-signing fails with "Server disconnected".
- **Reminders and digests:** scheduled messages (reminders, digests, urgent noticeboard alerts) go to the agent's Matrix `home_room` (`delivery()` in `gateway/agent_runtime.py`).

## Your own chat account

The first-run setup page makes the admin's chat account (`@<username>`, same password) when the chat server is already running. If chat was set up after that, open Settings › Chats & devices: **Make chat account** asks for your Logos password, makes the account, connects the browser and sets up encryption. The recovery key is shown once: save it ([matrix-chat.md](matrix-chat.md)).

## Adding a person

Use People › Add a person ([people.md](people.md)): it makes their chat account with the password they choose and a chat with their own agent. By hand:

1. Create their account with a temporary password. Use `MatrixHost.register` (or a Matrix app's sign-up with the registration token).
2. They install Tailscale (for use away from home), sign in to Logos, connect the browser in Settings › Chats & devices, and change the password.
3. For an agent set up by hand, add them to its `allowed_users` and run `scripts/logos-agent up <name>`.
4. They start a chat with `@<name>-agent:example.org`. The agent joins by itself.

## The household room

The household agent talks to the household's people in one shared room, the household's chat. Nobody creates it: it is made by default, named after the household, as soon as the household agent has a chat account, and its members follow the household (its people who can sign in, and the agent). People accept the invitation in the Logos chat, under Groups (matrix-chat.md, "The household's chat").

In the room it answers only when asked (`require_mention: true`): an @mention, "@" and its name typed in full, or a reply to one of its own messages. The ways of asking are in [matrix-chat.md](matrix-chat.md) ("Asking an agent"). The names that count when typed in full are what Logos calls it, its wake name on the house speaker and its Matrix display name (`LOGOS_MENTION_NAMES` and the `logos-reply-mention` plugin). A group can also say that its agents follow it: an agent that is asked there is given what was said since it was last asked, as background, by the `logos-group-follow` plugin (matrix-chat.md, "Agents follow this group").

Every other message is for the people: hermes drops it before the agent, so the agent does not see it, unless the group's agents follow it ([matrix-chat.md](matrix-chat.md), Groups). Once it replies in a thread, follow-ups in that thread need no mention. A one-to-one chat with the agent (two members) always gets an answer, and so does the house speaker; what it says at the speaker is still posted into the room by the agent itself, which never wakes it.

It answers only people in its `allowed_users`, and any room they invite it to works.

## Someone forgot their Matrix password

```
ssh logos@<the Logos server>            # or, already on the server as yourself: sudo -iu logos
cd <the Logos repository> && scripts/logos-matrix reset-password alex
```

It runs on the server as the user Logos runs as, from the repository the gateway runs from. It asks first, then gives them a new random password using the server's own
admin command as `@logos-admin`. The command and the server's answer are redacted from the admin room
straight away, so the password does not stay in its history; the new password is checked by signing in
once, then printed in your terminal only. Their phone stays signed in (no other sign-in is logged out),
and their encryption is untouched: the **recovery key** is separate. If the recovery key is lost too,
a new one has to be made from a device that still holds their keys: in Logos, Settings › Chats & devices › Recovery key
› New key on a connected, verified device (docs/matrix-chat.md, "A new recovery key").
