# Matrix: talking to agents privately

Matrix is the chat server under the Logos chat: people chat with their agents in Logos, and Matrix carries the messages. Every message stays on our own machines and is end-to-end encrypted. (Telegram, used until 19 Nov 2026, has been removed.)

- **Server:** Continuwuity, in the `logos-matrix` container and volume (`gateway/matrix_host.py`).
  - It listens on localhost, so `tailscale serve` can give it an HTTPS address on the tailnet.
  - It also listens on the Docker bridge, which is how agent sandboxes reach it.
  - It is not reachable from the LAN or the internet.
- **Federation is off.** The server never talks to any other Matrix server, and nothing ever looks up its name.
- **Server name:** `example.org`. It is permanent and part of every ID (`@alex:example.org`). It does not have to resolve.
- **Signing in:** people connect each browser in Logos › Settings › Chats & devices. The server's client address is the tailnet address (`logos.<tailnet>.ts.net`), and its `/.well-known/matrix/client` answers with that same address; any other Matrix app can sign in there too, but the household uses Logos only.

## Settings

Settings live in `~/.config/logos/matrix.env` on each machine, never in the repo. See the docstring in `gateway/matrix_host.py`.

- On first start, Logos creates `@logos-admin`, the server's first account and its admin. It uses the one-time token the server prints in its log.
- One-time setup per machine:

  ```
  sudo tailscale set --operator=$USER
  tailscale serve --bg --https=443 http://127.0.0.1:6167
  ```

## Agents

Each agent is set up in `agents/<name>.yaml`:

```yaml
matrix: {enabled: true, e2ee: required, allowed_users: []}
```

Put the people allowed to chat with it in the untracked `agents/<name>.local.yaml` as `@name:example.org`.

On its first `up`, the agent gets its own account, `@<name>-agent`. Its login is kept in the agent's home volume.

- **Encryption:** the agent sets up cross-signing on first connect. It writes a recovery key to `/opt/data/matrix-recovery-key` (mode 0600) and is given that key on every later start, so it stays verified when its sandbox is rebuilt.
- **Sandbox policy:** the `matrix` rule in `infra/agent-image/policy.yaml` allows encoded slashes in request paths. Matrix secret-storage key IDs need them; without this, cross-signing fails with "Server disconnected".
- **Reminders and digests:** scheduled messages (reminders, digests, urgent noticeboard alerts) go to the agent's Matrix `home_room` (`delivery()` in `gateway/agent_runtime.py`).

## Adding a person

Use People › Add a person ([people.md](people.md)): it makes their chat account with the password they choose and a chat with their own agent. By hand:

1. Create their account with a temporary password. Use `MatrixHost.register` (or a Matrix app's sign-up with the registration token).
2. They install Tailscale (for use away from home), sign in to Logos, connect the browser in Settings › Chats & devices, and change the password.
3. Add them to the agent's `allowed_users` and run `scripts/logos-agent up <name>`.
4. They start a chat with `@<name>-agent:example.org`. The agent joins by itself.

## The household room

The household agent talks to both people in one shared room.

1. Someone creates a group, for example "Household", in the Logos chat (Conversations › + New group).
2. They add the other people and the household agent. The agent joins by itself.

In the room it answers only when asked (`require_mention: true`, the household admin's choice of 4 Dec; until then it answered every message):

- an @mention: in the Logos chat, type @ and pick the agent (or tap its "@" chip above the box); in any Matrix app, a mention pill;
- "@" and its name typed in full, for example "@Home": what Logos calls it, its wake name on the house speaker, or its Matrix display name (`LOGOS_MENTION_NAMES` and the `logos-reply-mention` plugin);
- a reply to one of its own messages (the `logos-reply-mention` plugin: hermes on its own counts a reply only when the app adds the agent to `m.mentions`).

Every other message is for the people: hermes drops it before the agent, so the agent does not see it. Once it replies in a thread, follow-ups in that thread need no mention. A one-to-one chat with the agent (two members) always gets an answer, and so does the house speaker; what it says at the speaker is still posted into the room by the agent itself, which never wakes it.

It answers only people in its `allowed_users`, and any room they invite it to works.

## Someone forgot their Matrix password

```
ssh logos@<the Logos server>            # or, already on the server as yourself: sudo -iu logos
cd ~/logos && scripts/logos-matrix reset-password alex
```

It runs on the server as the `logos` user (Logos lives in /home/logos/logos). It asks first, then gives them a new random password using the server's own
admin command as `@logos-admin`. The command and the server's answer are redacted from the admin room
straight away, so the password does not stay in its history; the new password is checked by signing in
once, then printed in your terminal only. Their phone stays signed in (no other sign-in is logged out),
and their encryption is untouched: the **recovery key** is separate. If the recovery key is lost too,
a new one has to be made from a device that still holds their keys. Logos itself does not make a new recovery
key; a Matrix app with a recovery setting (another Matrix app, under its security or recovery settings) can.
