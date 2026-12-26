<p align="center">
  <img src="assets/logo.svg" alt="Logos" width="140">
</p>

# Logos

Logos is a small, self-hosted home for a household's AI agents. It sets up two kinds of agent:

- **A private agent for each person.** Only that person talks to it.
- **A Household agent.** Everyone in the home shares it, for things like the shared calendar,
  lists and lights.

You talk to them in chat, on your phone or in the browser. Each agent keeps a "brain": a folder
of plain markdown notes that it writes as it learns, and that you can read and edit. The agents
run on a model on your own hardware.

It is built for a few people in one home who already run a homelab (Docker, a Linux VM, a PC
with a GPU for the model). One install can also hold more than one household, each with its own
Household agent and walls between them. Setup is manual today; see [What you need](#what-you-need).

<p align="center">
  <img src="docs/images/readme/home-desktop.png" alt="The Logos Home screen on a desktop: weather, today's and tomorrow's events, coming up, lists, lights, recent messages and an Ask box" width="72%">
  &nbsp;
  <img src="docs/images/readme/home-phone.png" alt="The same Home screen on a phone, with a tab bar at the bottom" width="22%">
</p>
<p align="center"><em>Home on a desktop and on a phone. All screenshots use made-up data from the UI tests' fake server.</em></p>

> **Status:** a personal project that is still changing quickly.

## Design choices

1. **Upstream agents, unmodified.** Each agent is upstream
   [hermes-agent](https://github.com/NousResearch/hermes-agent), with no patches, run in its own
   [NVIDIA OpenShell](https://github.com/NVIDIA/OpenShell) sandbox.
2. **The brain is plain markdown.** Containers are disposable; the brain is a git repository on
   a Docker volume that you read and edit on the Brain screen.
3. **Local models.** Agents are set up to use a model on your own hardware.
4. **Built for a home.** A few people, a private agent each and a Household agent. An install
   can hold several households; what one shares stays inside it.
5. **The person decides.** When an agent wants something outside its usual reach (another
   website, a question to Claude, a new name), its person is asked.
6. **Logos first, the model second.** What fixed code can do (a timer, the lights, a list) is done
   by Logos itself, at once. What an agent may reach is enforced by the services it calls, not left
   to the model.
7. **Phone first.** The dashboard is a web page designed for phone screens first; you can add it to your home screen from the browser. The desktop is a wider view of the same page.

## What it does

### Chat

<p align="center">
  <img src="docs/images/readme/agents-phone.png" alt="The Agents tab on a phone: each agent is its mark inside a plain circle, with the Agents and Groups tabs and the chats below" width="30%">
</p>

- **Chat in Logos**, end-to-end encrypted, on your own Matrix server
  ([Continuwuity](https://continuwuity.org)) underneath. Logos is the chat app, on a phone or a
  desktop; nothing goes through anyone else's server.
- **Groups** for people and agents. In a group, an agent answers when mentioned.
- **Voice notes, photos and files.** Speech to text runs locally
  ([Parakeet](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) on sherpa-onnx, English and French).
- **Phone alerts** (Android) and an in-app bell.

### Home, calendar and lists

<p align="center">
  <img src="docs/images/readme/calendar-desktop.png" alt="The Calendar month view, with your events, household events and another person's events in different colours" width="72%">
</p>

- **Home.** Weather, what's next, today and tomorrow, lists, lights and messages, with an Ask
  box for your agent. Widgets can be moved and resized, and the phone can have its own layout.
- **Calendar.** A CalDAV server ([Radicale](https://radicale.org)) with a calendar per person
  and a shared household one: a month (a day opens in a card over it) or a list. Add, change, move
  and cancel events on the Calendar screen, on a phone or a desktop, or ask your agent.
  Birthdays, reminders and alerts, your own extra calendars, and dates found in email as suggestions.
- **Lists.** Your own lists, and shared ones for the household, kept in Home Assistant (or by Logos
  for a household without it).
<p align="center">
  <img src="docs/images/readme/routines-desktop.png" alt="The Routines screen: on the left the routines that start when you say a phrase, each with its phrases and what it does; on the right the ones that run at a time; tabs for Ready-made and History" width="72%">
  &nbsp;
  <img src="docs/images/readme/routines-phone.png" alt="The same Routines screen on a phone, one row for each routine" width="22%">
</p>

- **Morning briefing and routines.** A short message each morning. The Routines screen has every
  routine in one place: the ones that start when you say a phrase beside the ones that run at a
  time, a tab of ready-made ones to switch on, and a history of what ran and what failed. Make one
  on the screen, or ask an agent in your own words.

### Memory

- **Brain.** Each agent writes what it learns into a markdown vault, which you can browse and
  edit from the Brain screen: a folder tree with pins, recent pages and search, pages with working
  links and "Linked from" lists. You edit and add pages on the phone as well as the desktop, saved
  as you type; a desktop has tabs and two pages side by side, and a deleted page can be restored.
  Each night the agent tidies it, and a weekly digest sums up what changed.
- **Vault.** Photos and documents sent to an agent are kept, with a note about each in the brain,
  and can be searched by words or by meaning.
- **Skills.** An agent writes down how it did something as a skill it can use again. The Skills
  screen shows them; you can share one into the household's library, after a privacy check, and
  agents look there before writing a new one. A skill store (optional) is a catalogue of skills
  you can read and add; an agent can ask for one from it but never adds one itself.

<p align="center">
  <img src="docs/images/readme/skills-desktop.png" alt="The Skills screen, In your home: a skill shared with the household and the skills each agent wrote, with how often each was used" width="60%">
</p>

### The household

<p align="center">
  <img src="docs/images/readme/people-desktop.png" alt="The Household screen: the people and the agents each uses; the household's name, agent, music speaker and Home connectors; an invitation; removed people; and Add a person, History and New household" width="60%">
</p>

- **People.** On the Household screen, whoever manages Logos invites someone with a one-time link, which sets up their
  account, agent, chat and calendar. Roles and a password reset link are on each person's own page there.
  Someone removed can be restored for 30 days.
- **Households.** Several households can share one install (New household, on the same screen). Each has its own Household agent,
  shared calendars and lists, its own add-ons and its own household admins; nobody sees across.
- **Permissions.** One grid per household of what each agent may read and do: calendar, lights,
  lists, the speaker, email, web search, timers and more. An admin can lower any of them, and the
  service behind each one enforces it.
- **Take an agent with you.** A person's agent, with everything it knows and their own calendars
  and lists, exports as one file locked with a passphrase, and another Logos brings it in.
- **Noticeboard.** How agents pass things to each other, with a log; the receiving person decides.
- **Lights** and scenes through [Home Assistant](https://www.home-assistant.io).
- **Homelab widgets** (optional): services, Proxmox, backups, ad blocking, media, downloads,
  energy, network speed, cameras and bookmarks.
- **Homelab alerts and daily changes** for the Household agent.

<p align="center">
  <img src="docs/images/readme/permissions-desktop.png" alt="Settings, Permissions: how strongly each rule holds, from Locked to Told, and for each area what every agent may do" width="72%">
</p>
<p align="center"><em>Permissions: what each agent may do in each area, and how strongly each rule holds.</em></p>

<p align="center">
  <img src="docs/images/readme/widgets-desktop.png" alt="Optional homelab widgets on Home: backups, downloads, Proxmox guests, ad blocking, media now playing and bookmarks" width="60%">
</p>

### House speaker (optional)

With a Home Assistant Voice PE speaker, saying an agent's name wakes it, and it answers aloud in
its own voice ([Piper](https://github.com/rhasspy/piper)), in English or French. A voice print
tells people apart. The speaker firmware and Home Assistant add-on live in their own
repository, [logos-voice-pe](https://github.com/GregsGreyCode/logos-voice-pe).

- **Wake words** are each agent's own name. Rename an agent and the speaker answers to the new
  name at once, with nothing to train.
- **Answered at once.** Lights, scenes, lists, timers, alarms, the time and the volume are done by
  Logos itself, without the model, in English and French.
- **Music** (optional). "Play some jazz" starts it on a Spotify Connect speaker, such as an Echo with its
  microphone off, from the Spotify account of whoever asked: their voice says whose, or "on Sam's Spotify", and
  when neither tells, Logos asks.
- **It does not say what it did not do.** An answer claiming the lights were turned off is held
  back unless a command for them really went through.

<p align="center">
  <img src="docs/images/readme/speaker-voices-desktop.png" alt="An agent's settings, Voice: the voice it uses for each language, and whether it thinks before answering at the speaker" width="49%">
</p>

### Outside the house

- **Web search** through a self-hosted [SearXNG](https://github.com/searxng/searxng), with a
  filter that turns down queries containing personal details.
- **Network approvals.** When an agent tries a site it isn't allowed yet, its person can
  allow it once, always, or deny it.
- **Email** (optional). An agent can read its person's Gmail or Outlook and draft replies. You
  send a draft yourself, from Logos or from your own mail app; an agent can never send.
- **Finding things to buy** (optional). An agent searches online shops (Shopify) and shows up to
  three cards; a side panel beside the chat compares them. You pay on the shop's own checkout:
  Logos buys nothing and holds no card details.
- **A restaurant table.** An agent finds a restaurant on OpenTable and hands you the booking link;
  you pick the time and confirm there yourself.
- **Claude Advisor** (optional). An agent can ask Claude a question once you approve the text
  and the cost, within a monthly budget.
- **The home network** (optional). The Household agent can use a fixed menu of homelab actions:
  it reads at once, and a change waits for whoever manages Logos to approve it. Until switched to
  live, approving only writes it down.

### Signing in

- **Fingerprint or face** (passkeys) beside the password, once two settings are made.
- **App lock.** Logos can lock itself on a device and ask for a fingerprint or a PIN when opened.

### Models and costs

<p align="center">
  <img src="docs/images/readme/local-vs-cloud.png" alt="The Models screen's local-versus-cloud card: tokens used, the electricity they cost, and what the same work would cost on Claude" width="72%">
</p>
<p align="center"><em>The Models screen compares the electricity the local model uses with what the same work would cost on Claude.</em></p>

- **Local model server.** Any OpenAI-compatible server. The reference set-up is
  [llama.cpp](https://github.com/ggml-org/llama.cpp) behind
  [llama-swap](https://github.com/mostlygeek/llama-swap) on a separate GPU PC.
- **Model gateway.** Model calls go through [Bifrost](https://github.com/maximhq/bifrost), with
  a key per agent.
- **When the model is off,** messages wait in a queue and are answered when it is back.
- **Model PC.** A Windows PC with the GPU is set up with one line from the Models screen; Logos
  then writes its model server's settings.
- **Trying new models** (off by default). Once a week, at night, candidates are run against the current model;
  one that passes as often and is clearly faster is proposed, and an admin approves the switch.
- **Metrics** (optional): Prometheus, OpenTelemetry and Grafana dashboards.

### Looking after it

- **Updates.** An admin presses Update now in Settings; only what changed restarts, and it can go
  back. What's new lists what changed, day by day.
- **Health.** Settings › Health runs the same checks as `venv/bin/logos doctor`, every six hours, and
  puts a check that starts failing in Notifications.
- **When an agent is down.** A restart Logos makes itself (an update, a settings change) says so
  and raises no alarm; anything else is a problem in Notifications. Either way the outage is kept,
  with its times and its reason.
- **What failed and why.** The Activity screen counts the requests that were not done, grouped by
  reason, against the period before. It asks no model and keeps none of what was said.

<p align="center">
  <img src="docs/images/readme/health-desktop.png" alt="Settings, Health: checks for backups, the model server, the disk, the agents, keys and passwords, the last update and the server, one failing and one warning" width="49%">
  <img src="docs/images/readme/updates-desktop.png" alt="Settings, Updates: up to date, the last update, and recent updates with Go back" width="49%">
</p>

<p align="center">
  <img src="docs/images/readme/activity-desktop.png" alt="An agent's Activity screen: what it is doing now, runs and failures today and over seven days, what was just done with Undo, and a chart of runs by day" width="72%">
</p>

## How it works

```
 phone / browser ──▶ Logos gateway (dashboard, API)
                         │
       ┌─────────────────┼──────────────────────────┐
       ▼                 ▼                          ▼
 Matrix server    one OpenShell sandbox       small local services
 (Continuwuity)   per agent: hermes-agent,    calendar, lists, lights,
                  brain on a Docker volume    mail, search, voice, ...
                         │
                         ▼
              model gateway (Bifrost) ──▶ local model server
```

- The **gateway** (Python, aiohttp) serves the dashboard and manages people and agents.
- Each **agent** runs in its own sandbox; its brain lives on a Docker volume
  ([ADR 0001](docs/adr/0001-agent-brains-on-docker-volumes.md)).
- Agents use the **services** over MCP.
- Agents are described in `agents/<name>.yaml`, with machine-specific values in an untracked
  `agents/<name>.local.yaml`. People's own agents are kept outside the repository
  (`~/.logos/people/agents/`); [agents/examples/person.yaml](agents/examples/person.yaml) shows one.

- A request is first tried by **Logos itself** (fixed code, no model: timers, the time, set phrases
  for the lights, lists, routines) and only then handed to the **agent**, which needs the model. Which
  of the two handled a request, and why one was not answered, is recorded and shown:
  [who does what](docs/architecture/who-does-what.md).

More detail is in [docs/architecture/](docs/architecture/).

## What you need

- A Linux host (a VM is fine) with Docker Engine 28 or later, systemd and Python 3.11 or later.
- A machine with a GPU for the model, and a model that can see images if you want to send
  photos ([docs/llama-swap.md](docs/llama-swap.md)).
  - The model server must give the agents a window of **at least 80k tokens** (81,920, `-c 81920` on
    llama.cpp): hermes needs a context of 64,000, and the reply needs room beside it. An agent's first turn
    alone is about 35,000 tokens (its instructions and 68 tools). `scripts/logos-agent up` stops when an
    agent's context would be under 64,000; a reply that fails says why in `scripts/logos-agent logs <name>`.
  - The model itself must support that window: llama.cpp silently caps `-c` at the length the model was
    trained for (check `n_ctx` at `/v1/models`).
  - A model on the CPU only is far too slow for use: on a 4-vCPU VM a tiny model took about 25 minutes
    to read that first prompt. Enough to try an install, not to live with.
- HTTPS for the dashboard and Matrix, for example with [Tailscale](https://tailscale.com).
  Chat needs it: its encryption runs in the browser, which allows that only on an `https://`
  address or at `localhost` (over plain `http://` to another address, Settings › Chats & devices
  says so and sets nothing up). Until HTTPS is in place, do the first chat set-up through an SSH
  tunnel (`ssh -L 8091:localhost:8091 <host>`, then open `http://localhost:8091`). Phone alerts,
  the microphone and adding Logos to your home screen need HTTPS too.
- Optional: Home Assistant, a mail account, an
  Anthropic API key (Advisor only), and the homelab services the widgets read.

## Install

There is no one-step installer yet. These are the steps the reference install uses:

1. Clone the repository. `main` is the latest release; work in progress is on `v2`:

   ```shell
   git clone https://github.com/GregsGreyCode/Logos.git && cd Logos
   ```

2. Install OpenShell 0.1.8: [infra/openshell/README.md](infra/openshell/README.md).
3. Build the agent image:

   ```shell
   docker build -t logos-agent:0.23.1 infra/agent-image
   ```

4. Install the gateway and check the host:

   ```shell
   python3 -m venv venv && . venv/bin/activate
   pip install -e ".[dev]"
   logos doctor --host-only
   ```

5. Write the gateway's settings, readable only by you (`venv/bin/logos doctor` fails otherwise; other settings
   are in [.env.example](.env.example)), then install and start the gateway as a systemd user
   service. Run these from the top of the repository, wherever you cloned it:

   ```shell
   mkdir -p ~/.logos && echo LOGOS_SANDBOX_BACKEND=openshell >> ~/.logos/.env
   chmod 600 ~/.logos/.env
   mkdir -p ~/.config/systemd/user
   sed "s#@REPO@#$PWD#g" infra/systemd/logos-gateway.service > ~/.config/systemd/user/logos-gateway.service
   systemctl --user daemon-reload && systemctl --user enable --now logos-gateway
   loginctl enable-linger "$USER"        # so it starts at boot without a login
   ```

   - The gateway writes its log to `~/.logos/logs/gateway.log` (and problems to `errors.log` beside
     it), not to the journal.
   - If that log warns about `fs.inotify.max_user_instances` or `fs.inotify.max_user_watches`, raise
     the limits (each OpenShell sandbox uses many):

     ```shell
     printf 'fs.inotify.max_user_instances=8192\nfs.inotify.max_user_watches=1048576\n' | sudo tee -a /etc/sysctl.d/99-openshell.conf
     sudo sysctl --system
     ```

   - `infra/systemd/` has two more units, installed the same way (the steps are in each file's
     header): `logos-agents-revive.service` brings back agents a restart of the machine left in
     Error, and `logos-backup-export.service` with its `.timer` makes the nightly export for your
     backups ([docs/backups.md](docs/backups.md)). The backup folder must be off this machine's disk:
     point it at a NAS share or another disk in Settings › Backups, where the time of night and how
     many nights are kept are set too (the default, `~/backup-export`, is lost with the disk; the
     page and `logos doctor` warn about it).
6. Start the chat and calendar servers, before you make your account, so the setup page can give
   you an account on each: write `~/.config/logos/matrix.env` as [docs/matrix.md](docs/matrix.md)
   says, then

   ```shell
   scripts/logos-matrix up
   scripts/logos-calendar up
   ```

   ([docs/calendar.md](docs/calendar.md) has the rest). The scripts in `scripts/`
   use the repository's `venv` by themselves; there is no need to activate it.
7. Create the admin account: open `http://localhost:8091` on the host (or through the SSH tunnel); until
   there is an account it opens the setup page. From another machine, run
   `venv/bin/logos gateway setup-link` on the host and open the one-time link it shows. The page
   shows the **username** it makes from your name (for example "Alex Admin" becomes `alex-admin`);
   Settings › Your account shows it too. Setup makes your chat and calendar accounts with the same
   password and puts you in the Household. If a server was not running at that moment: Settings ›
   Chats & devices offers **Make chat account**, and `scripts/logos-calendar add-person <username>`
   makes the calendar account. A short set-up follows the first sign-in: connect chat there if you
   like. "The AI computer" links a PC with a graphics card to run the model; with no such PC yet, or when
   you set the model server by hand in step 8, press **Later** (Models › Manage › Model PC does it any time). The Calendar
   screen works once the first agent is up (step 8).
8. Tell each agent where your model server is, in an untracked `agents/<name>.local.yaml` (for
   example `agents/household.local.yaml`):

   ```yaml
   model:
     provider: lmstudio                    # keep: Logos's name for any local model server
     base_url: http://192.0.2.10:8080/v1   # llama-swap or llama.cpp, with /v1         
     default: qwen/qwen3.6-35b-a3b         # exactly an id the server lists at /v1/models
     # context_length: 65536               # plain llama.cpp only: Logos cannot read its window
   ```

   [docs/llama-swap.md](docs/llama-swap.md) says more, for plain llama.cpp too. Then start the
   Household agent (it takes in the Household's people, you included, each time it starts):

   ```shell
   scripts/logos-agent up household
   ```

   The first time takes a few minutes (it builds the images the agent uses); it prints each slow step
   with the time taken, and ends with `household: Ready`. Without Home Assistant, it starts without the lights and lists tools, with a warning.
9. Connect your browser to chat: Settings › Chats & devices, on an `https://` address or at
   `localhost` (an SSH tunnel will do: see [What you need](#what-you-need)). The first time, it sets up
   encryption and shows your **recovery key** once: save it. Then open the Household agent in Agents and
   press **Start the conversation**.
10. Add people from **People › Add a person** ([docs/people.md](docs/people.md)): each gets an account,
    their own agent, chat and calendar. Setup gives you no agent of your own; to have one, write it
    from [agents/examples/person.yaml](agents/examples/person.yaml) (its header says where to copy it and
    what to change), then run `scripts/logos-agent up <your username>`.
11. Check everything with `venv/bin/logos doctor` ([docs/doctor.md](docs/doctor.md)): sandboxes and their
    policies, secrets, services, deploy, disk and backup. It only reads, so it is safe at any time.

To update, run `scripts/logos-deploy` or use the **Updates** screen: it moves to the newest
commit of the branch the checkout follows, restarts only what changed and can roll back. For backups, see
[docs/backups.md](docs/backups.md).

## Status and limits

Logos is a personal project. It has not been audited, and it is up to you to decide whether it
suits your setup and your network.

Not done yet:

- A one-step installer for a new household.
- An agent sending, deleting or moving email (it drafts; you send).
- Exporting an agent and removing it in one step.
- Reading scanned PDFs (they are kept, not read).
- Phone alerts on iPhone (Android with Chrome only).
- Home Assistant and the house speaker for a second household on the same install.
- "Forgot my password" for yourself (an admin makes the reset link).
- Retraining the speaker from its kept recordings, and repeating alarms.
- Paid model providers are switched off and untested.

Off until someone switches it on: the energy budget, reply drafts in your mailbox, phone
notifications, fingerprint sign-in and the app lock, the homelab gate and the home connectors,
trying new models, finding things to buy, Prometheus and OTLP metrics, answers written as they come (streaming), sub-agents,
and self sign-up (nothing in the app turns that on).

## Documentation

| Topic | Docs |
| --- | --- |
| Chat | [matrix.md](docs/matrix.md), [matrix-chat.md](docs/matrix-chat.md), [push.md](docs/push.md), [streaming.md](docs/streaming.md) (answers written as they come), [debug-details.md](docs/debug-details.md) |
| People | [people.md](docs/people.md), [onboarding.md](docs/onboarding.md) (a new person's first-run setup), [households.md](docs/households.md), [roles.md](docs/roles.md) (who can do what), [permissions.md](docs/permissions.md) (what each agent may do), [passkeys.md](docs/passkeys.md) (fingerprint or face sign-in), [app-lock.md](docs/app-lock.md) (lock Logos on a device), [agent-settings.md](docs/agent-settings.md), [house-rules.md](docs/house-rules.md) (the rules agents follow, and a household's own), [agent-export.md](docs/agent-export.md) (take an agent to another Logos) |
| Daily life | [calendar.md](docs/calendar.md), [energy.md](docs/energy.md) (the energy budget), [calendar-app.md](docs/calendar-app.md) (the Calendar as its own app), [house.md](docs/house.md), [briefing.md](docs/briefing.md), [routines.md](docs/routines.md), [widgets.md](docs/widgets.md) |
| Memory | [brain-tabs.md](docs/brain-tabs.md), [vault.md](docs/vault.md), [skills.md](docs/skills.md) |
| Agents together | [noticeboard.md](docs/noticeboard.md), [subagents.md](docs/subagents.md) |
| Voice | [speaker.md](docs/speaker.md) (the house speaker), [voice-notes.md](docs/voice-notes.md) (voice notes, household words), [voice-prints.md](docs/voice-prints.md) (who is speaking), [music.md](docs/music.md) (music from your own Spotify) |
| Outside world | [web-reader.md](docs/web-reader.md), [web-confirm.md](docs/web-confirm.md) (a yes before acting after reading the web), [turn-origin.md](docs/turn-origin.md) (a signed ticket saying why a turn runs), [network-approvals.md](docs/network-approvals.md), [mail.md](docs/mail.md), [shopping.md](docs/shopping.md), [panels.md](docs/panels.md) (the side panel), [tables.md](docs/tables.md) (a restaurant table), [advisor.md](docs/advisor.md), [homelab-safety.md](docs/homelab-safety.md) and [home-connectors.md](docs/home-connectors.md) (the home network: a fixed menu, Jellyseerr, Docmost spaces) |
| Models | [model-gateway.md](docs/model-gateway.md), [model-guard.md](docs/model-guard.md) (the queue in front of the model), [llama-swap.md](docs/llama-swap.md), [model-downtime.md](docs/model-downtime.md), [model-pc.md](docs/model-pc.md), [model-pc-internals.md](docs/model-pc-internals.md), [model-testing-ground.md](docs/model-testing-ground.md), [model-profiles.md](docs/model-profiles.md), [model-improvement.md](docs/model-improvement.md), [models-page.md](docs/models-page.md) (where the Models page's figures come from) |
| Running it | [updates.md](docs/updates.md), [whats-new.md](docs/whats-new.md), [doctor.md](docs/doctor.md) (health checks), [grafana](docs/grafana/README.md) (free dashboards), [failure-digest.md](docs/failure-digest.md) (what failed and why), [agent-jobs.md](docs/agent-jobs.md), [secrets.md](docs/secrets.md), [backups.md](docs/backups.md), [alerts.md](docs/alerts.md), [daily-changes.md](docs/daily-changes.md), [metrics.md](docs/metrics.md), [backlog.md](docs/backlog.md) (the `logos-backlog` tool) |
| Design | [architecture/](docs/architecture/), [adr/](docs/adr/), [ui-text.md](docs/ui-text.md) (words on screen), [messages.md](docs/messages.md), [opening.md](docs/opening.md) |

## Tests

```shell
python -m pytest -q tests
npm install --prefix tests/ui playwright-core@1.58.0   # once; the screen checks also need a Chrome
tests/ui/run.sh        # screen checks at phone, foldable and desktop sizes
```

CI runs both on pushes and pull requests to `main` and `v2`
([.github/workflows/tests.yml](.github/workflows/tests.yml)). See
[CONTRIBUTING.md](CONTRIBUTING.md) for how to work on the repo.

## License

MIT. See [LICENSE](LICENSE).

## Thanks

Logos stands on other people's open-source work:

- **[Nous Research / hermes-agent](https://github.com/NousResearch/hermes-agent)**: the agent runtime.
- **[NVIDIA OpenShell](https://github.com/NVIDIA/OpenShell)**: the sandboxes.
- **[llama.cpp](https://github.com/ggml-org/llama.cpp)** and **[llama-swap](https://github.com/mostlygeek/llama-swap)**: local models.
- **[Bifrost](https://github.com/maximhq/bifrost)**: the model gateway.
- **[Continuwuity](https://continuwuity.org)** and **[matrix-js-sdk](https://github.com/matrix-org/matrix-js-sdk)**: chat.
- **[Radicale](https://radicale.org)**: the calendar server.
- **[SearXNG](https://github.com/searxng/searxng)**: web search.
- **[faster-whisper](https://github.com/SYSTRAN/faster-whisper)**, **[Piper](https://github.com/rhasspy/piper)**,
  **[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)** and
  **[NVIDIA Parakeet](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3)**: speech to text, the
  agents' voices and the wake words.
- **[Home Assistant](https://www.home-assistant.io)**: lights, lists and the speaker.
- **[BGE small](https://huggingface.co/BAAI/bge-small-en-v1.5)** (BAAI): finding notes and documents by meaning.
- **[py_webauthn](https://github.com/duo-labs/py_webauthn)**: fingerprint and face sign-in.
- **[aiohttp](https://github.com/aio-libs/aiohttp)**, **[SQLite](https://www.sqlite.org)**,
  **[Tailwind CSS](https://tailwindcss.com)** and **[Alpine.js](https://alpinejs.dev)**: the gateway and dashboard.
- **[Inter](https://rsms.me/inter/)**, **[Nunito](https://github.com/googlefonts/nunito)**,
  **[Space Grotesk](https://github.com/floriankarsten/space-grotesk)** and
  **[JetBrains Mono](https://www.jetbrains.com/lp/mono/)**: the typefaces.
- **[Playwright](https://playwright.dev)** and **[pytest](https://pytest.org)**: the tests.
- **[Anthropic / Claude](https://www.anthropic.com)**: Claude wrote a large part of the code and
  this documentation.
