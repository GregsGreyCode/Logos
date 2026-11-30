<p align="center">
  <img src="assets/logo.svg" alt="Logos" width="140">
</p>

# Logos

Logos is a small, self-hosted home for a household's personal AI agents. Each person has a
private agent, and the household shares one more. You talk to them in an end-to-end encrypted
chat, on your phone or in the browser. Each agent keeps a "brain": a folder of plain markdown
notes that it writes as it learns, and that you can read and edit. The agents think on a model
running on your own hardware. Their brains never leave the house.

The aim is narrow on purpose: a few people in one home who use their agents every day, and
agents that build a memory that outlasts any container or model.

**Who it's for:** a household that already runs a homelab (Docker, a Linux VM, a PC with a GPU
for the model) and wants private agents it fully owns. Setup is manual today; see
[What you need](#what-you-need).

<p align="center">
  <img src="docs/images/readme/home-desktop.png" alt="The Logos Home screen on a desktop: weather, today's and tomorrow's events, coming up, lists, lights, recent messages and an Ask box" width="72%">
  &nbsp;
  <img src="docs/images/readme/home-phone.png" alt="The same Home screen on a phone, with a tab bar at the bottom" width="22%">
</p>
<p align="center"><em>Home on a desktop and on a phone. All screenshots use made-up data from the UI tests' fake server.</em></p>

> **Status:** this is Logos v2. It is used daily by one household and is still changing
> quickly. Coming from Logos v1? See [Why v2](#why-v2).

## Principles

1. **Upstream, unmodified.** Each agent is upstream hermes-agent, pinned by digest, with no
   patches. Logos wraps it; it does not fork it.
2. **Every agent in a sandbox.** Each agent runs in its own [NVIDIA
   OpenShell](https://github.com/NVIDIA/OpenShell) sandbox, and the network is deny-by-default.
   Agents never hold real passwords or API keys, only placeholders.
3. **The brain is plain markdown, and it outlasts everything.** Containers are disposable.
   The brain is a git repository on a Docker volume that you can open in Obsidian.
4. **The brain stays local.** Agents only think on a model on your own hardware. This is
   enforced in code: Logos refuses to start an agent with a cloud model. The one way out to a
   cloud model is the Claude Advisor (below), which never sees the brain.
5. **Private by default.** Chat runs on your own Matrix server, end-to-end encrypted, with
   federation off. Agents do not call home, and web search goes through a private search engine
   behind a privacy filter.
6. **Made for one household.** One install is one household: a few people, a private agent each
   and a shared household agent. It is not a multi-tenant platform.
7. **The person decides.** Agents can only ask each other for a fixed menu of things, and the
   person answers. A blocked website, a cloud question or a rename all wait for a person.
8. **Phone first.** Logos is built as an installable phone app first, with the desktop as a
   wider view of the same thing.
9. **Small and boring beats clever.** Each part does one job. Features are judged by whether the
   household uses them, not by how many there are.

## What it does

[Chat](#chat) · [Home, calendar and lists](#home-calendar-and-lists) · [Memory](#memory) ·
[The household](#the-household) · [House speaker](#house-speaker) ·
[Outside the house](#outside-the-house) · [Models and costs](#models-and-costs)

### Chat

<p align="center">
  <img src="docs/images/readme/agents-phone.png" alt="The Agents tab on a phone: two agents with microphone buttons, and a list of chats including a group invitation" width="30%">
</p>

- **Encrypted chat.** Logos runs its own Matrix server ([Continuwuity](https://continuwuity.org)).
  The web chat is an in-browser Matrix client, so it is the same conversation you see in
  [Element X](https://element.io) on your phone. Agents only answer verified devices, so a
  password alone is not enough to talk to one.
- **Groups.** Shared rooms for people and agents. In a group, an agent answers only when
  mentioned.
- **Voice notes, photos and files.** Speech to text runs locally
  ([faster-whisper](https://github.com/SYSTRAN/faster-whisper), English and French) and keeps
  nothing. Several photos and a message count as one turn.
- **Phone alerts** (Android). Web Push for new messages; iPhone is not supported yet.
- **In-app bell.** Brain changes, agent requests, and the model going offline and coming back.

### Home, calendar and lists

<p align="center">
  <img src="docs/images/readme/calendar-desktop.png" alt="The Calendar week view, with your events, household events and another person's events in different colours" width="72%">
</p>

- **Home.** Weather, what's next, today and tomorrow, lists, lights and recent messages, with an
  Ask box that hands a question to your agent. Widgets can be moved and resized, and the phone
  can have its own layout.
- **Calendar.** Logos runs its own CalDAV server ([Radicale](https://radicale.org)). Each person
  has a calendar, plus a shared household one. You can see it as month, week, day or list, change
  it by asking your agent, and sync it to your phone with DAVx5. The household agent only sees
  busy times.
- **Lists.** Private lists, and shared lists that also appear in the Home Assistant app. Agents
  can add to them.
- **Morning briefing and routines.** A short message each morning with the weather and today's
  events. You can switch routines on or off, change their times, or ask an agent for a new one.
- **Looks.** Five looks per person, most in light, dark or follow-the-device.

### Memory

- **Brain.** Each agent writes what it learns into a markdown vault. You can browse it, edit
  it, or ask the agent to add to it from the Brain screen.
- **Upkeep.** Each night the agent tidies its brain. The vault is committed to git every hour,
  and a weekly digest sums up what changed.
- **Obsidian.** One [Syncthing](https://syncthing.net) container shares each brain only with
  its owner's devices.
- **Vault.** Photos and documents sent to an agent are kept, and a written note about each one
  appears in the brain. Voice notes are never stored.

### The household

<p align="center">
  <img src="docs/images/readme/people-desktop.png" alt="The People screen: Add a person, the current people and the agents each uses, an invitation, a removed person and a log of admin actions" width="60%">
</p>

- **People.** The admin invites someone with a one-time link. Setup makes their account,
  agent, chat account and calendar. Someone removed can be restored for 30 days. Admins cannot
  read other people's chats or brains (they can see everyone's Advisor log and budget).
- **Noticeboard.** The only way agents talk to each other: a fixed set of message kinds, a daily
  limit and a full log, and the recipient's person always decides.
- **Lights.** Lights and scenes through [Home Assistant](https://www.home-assistant.io), using a
  limited account. The agent never holds the Home Assistant login.
- **Homelab widgets** (optional). Services, Proxmox, backups, ad blocking, media, downloads,
  energy, network speed, cameras and bookmarks. Each one stays a "Set it up" card until it is
  configured.
- **Homelab alerts and daily changes** (household agent). Ask "is anything wrong?", and get a
  short daily post about what changed in the homelab.

<p align="center">
  <img src="docs/images/readme/widgets-desktop.png" alt="Optional homelab widgets on Home: backups, downloads, Proxmox guests, ad blocking, media now playing and bookmarks" width="60%">
</p>

### House speaker

*Needs a separate add-on that is not in this repository.*

With a Home Assistant Voice PE speaker, saying an agent's name wakes that agent, and it answers
aloud in its own voice ([Piper](https://github.com/rhasspy/piper)), in English or French. A
voice print tells people apart. Private details are only read aloud when the voice print
recognises the person and their phone is at home; otherwise they go to the chat. Agents can
also speak up on their own, outside quiet hours.

The speaker is optional and the hardest part to set up. The Home Assistant integration and the
custom speaker firmware live in a separate, private repository, so **you cannot reproduce the
speaker from this repository alone.**

<p align="center">
  <img src="docs/images/readme/speaker-voices-desktop.png" alt="Settings, Speaker: each agent's languages and the voice it uses for each" width="49%">
</p>

### Outside the house

- **Web search.** A private [SearXNG](https://github.com/searxng/searxng) instance behind a filter
  that refuses queries containing private names, email addresses, phone numbers, postcodes,
  account numbers or keys, and tells the agent why so it can rephrase. The household agent
  cannot search the web.
- **Network approvals.** When an agent hits a blocked site, its person gets a card: allow once,
  always, deny, or ask the agent why.
- **Email** (optional). An agent can read its person's own mailboxes (Gmail and Outlook) from a
  local copy and draft replies in chat. It cannot send: you send from your own mail app.
- **Claude Advisor** (optional). An agent can ask Claude one question. The question goes through
  the privacy filter, then you approve the exact text, model and maximum cost. It has a budget
  and a log, and never includes the brain.

### Models and costs

<p align="center">
  <img src="docs/images/readme/local-vs-cloud.png" alt="The Models screen's local-versus-cloud card: tokens used, the electricity they cost, and what the same work would cost on Claude" width="72%">
</p>
<p align="center"><em>Running at home is not always cheaper: this card shows the real trade-off, including when a small cloud model would cost less.</em></p>

- **Local model server.** Any OpenAI-compatible local server works. The reference set-up is
  [llama.cpp](https://github.com/ggml-org/llama.cpp) behind
  [llama-swap](https://github.com/mostlygeek/llama-swap) on a separate GPU PC;
  [LM Studio](https://lmstudio.ai) also works.
- **Model gateway.** All model calls go through [Bifrost](https://github.com/maximhq/bifrost),
  with a key per agent. Real keys never enter a sandbox.
- **When the model is off.** Logos says so quickly instead of timing out, queues messages
  (people before scheduled jobs) and answers them when the model is back.
- **Models screen.** What's loaded, the queue, speed, a restart button, and what running at home
  costs in electricity against the same work on Claude.
- **Metrics** (off by default). A Prometheus `/metrics` endpoint, OpenTelemetry export and Grafana
  dashboards.

## How it works

```
 phone / browser ──HTTPS──▶ Logos gateway (dashboard, API, Matrix proxy)
                                │
          ┌─────────────────────┼─────────────────────────────┐
          ▼                     ▼                             ▼
   Matrix server        one OpenShell sandbox per agent   small local services
   (Continuwuity,       hermes-agent, deny-by-default     calendar, lists and lights,
    E2EE, no            network, brain on a Docker        mail, web search, voice,
    federation)         volume                            noticeboard, advisor
                                │
                                ▼
                     model gateway (Bifrost) ──▶ local model server on a GPU PC
```

- The **gateway** (Python, aiohttp) serves the dashboard and manages people and agents.
- Each **agent** is hermes-agent in its own OpenShell sandbox on Docker, restarted
  automatically. Its brain lives on a labelled Docker volume
  ([ADR 0001](docs/adr/0001-agent-brains-on-docker-volumes.md)).
- Agents reach the **services** over MCP, each with its own token. The services hold the real
  logins, so the agents never do.
- Agents are described in `agents/<name>.yaml`. Machine-specific values go in an untracked
  `agents/<name>.local.yaml`, and secrets in `~/.config/logos/`.

More detail is in [docs/architecture/](docs/architecture/).

## Why v2

**What v1 was.** Logos v1 ran from March to April 2026. Its last release was v1.0.20, and the
last v1 code is tagged [`v1-final`](https://github.com/GregsGreyCode/Logos/tree/v1-final). It
set out to be a general "control plane for agentic AI": any agent, any model provider, many
chat channels and many users, all from one install. The headline idea was STAMP (Soul, Tools,
Agent, Model, Permissions), a record of every run. There was a setup wizard that benchmarked
your models, seven messaging channels, IDE integration, a game-style "world view" of the agents
and a side-by-side Compare tab.

**What we learnt.** In practice it had one user, and most of the effort went into
infrastructure rather than into the agents being useful:

- **Too much infrastructure.** Each model route needed its own sandbox gateway running a k3s
  cluster in Docker. The way work was dispatched to an agent was rebuilt several times in a
  month, and the sandbox tooling had to be pinned to old versions to keep installs working.
- **Promises ahead of the code.** STAMP run records, per-user model routing and editable
  policies never got past the data model.
- **Fragile.** After seven idle months it did not survive a host reboot, and the patched agent
  runtime no longer built against upstream.

**What changed.** Rather than repair it, v2 was stripped down in place on the `v2` branch,
from November 2026; the strip-down alone removed over 160,000 lines. What stayed is what
worked: the upstream [hermes-agent](https://github.com/NousResearch/hermes-agent) runtime inside
a sandbox, a web chat and local models. Everything else was rebuilt around the narrower aim at
the top of this page. v1's dashboard was desktop-only; v2 is built for the phone first.

**If you ran v1.** There is no upgrade path: v2 is a fresh install, and it does not read v1's
settings, STAMP data or agent configs. v1's documents are kept for history in
[docs/archive/v1/](docs/archive/v1/), and the old README is on the
[`v1-final` tag](https://github.com/GregsGreyCode/Logos/blob/v1-final/README.md).

## What you need

- A Linux host (a VM is fine) with Docker Engine 28 or later, systemd and Python 3.11 or later.
- A machine with a GPU for the model. The reference is a 16 GB card running Qwen3.6 35B-A3B
  through llama-swap, which writes about 64 tokens a second
  ([docs/llama-swap.md](docs/llama-swap.md)); replies with long thinking still take a while. A
  model that can see images is needed for photos.
- [Tailscale](https://tailscale.com), or another way to give the dashboard and Matrix HTTPS.
  Phone alerts and the installable app need a secure address.
- A network you trust. Matrix, the calendar and the agents' services listen only on localhost
  or Docker networks, but the dashboard (port 8091), the alert ingest and the speaker's voice
  services listen on the LAN.
- Optional: Home Assistant (lights, lists, energy, speaker), Element X, DAVx5, Obsidian with
  Syncthing, a Gmail app password or an Outlook app registration, an Anthropic API key (Advisor
  only), and the homelab services the widgets read.

## Install

There is no one-step installer yet. These are the steps the reference install uses:

1. Clone the repository and switch to the `v2` branch, which updates follow:

   ```shell
   git clone https://github.com/GregsGreyCode/Logos.git && cd Logos
   git switch v2
   ```

2. Install OpenShell 0.1.8: [infra/openshell/README.md](infra/openshell/README.md).
3. Build the agent image (nothing is published to a registry):

   ```shell
   docker build -t logos-agent:0.23.1 infra/agent-image
   ```

4. Install the gateway and check the host:

   ```shell
   python3 -m venv venv && . venv/bin/activate
   pip install -e ".[dev]"
   logos doctor
   ```

5. Install the systemd unit in `infra/systemd/logos-gateway.service` (instructions are in its
   header) and set `LOGOS_SANDBOX_BACKEND=openshell` in `~/.logos/.env`. Other settings are in
   [.env.example](.env.example).
6. Create the admin account. Open `http://localhost:8091` on the host itself, or, from another
   machine, the one-time setup link the gateway prints at startup (`logos gateway setup-link`
   shows it again). For phones, put the dashboard behind HTTPS, for example with
   `tailscale serve`.
7. Set up chat and calendar: [docs/matrix.md](docs/matrix.md) and
   [docs/calendar.md](docs/calendar.md).
8. Put machine-specific values, such as your model server's address (for example
   `http://192.0.2.10:8080/v1`), in `agents/<name>.local.yaml`, then start each agent. This also
   starts the services it needs:

   ```shell
   scripts/logos-agent up <name>
   ```

9. Add people from **People › Add a person** ([docs/people.md](docs/people.md)).

After that, update with `scripts/logos-deploy` or the **Updates** screen. It moves a clean
checkout to the newest commit on `v2`, restarts only what changed, checks health, and can roll
back. For backups, install the nightly export timer: [docs/backups.md](docs/backups.md).

## Privacy and safety

The rules in [Principles](#principles) are enforced in code, not just policy: see
[docs/secrets.md](docs/secrets.md) and [docs/network-approvals.md](docs/network-approvals.md).
Speech to text keeps no audio and logs no words. This is a personal project, not audited
software. Run it on a network you trust.

## Status and limits

Not done yet, or limited:

- No one-step installer for a new household.
- Email sending is on hold: for now the agent drafts and you send.
- The vault cannot search by meaning yet, and does not read scanned PDFs.
- Phone alerts work on Android only.
- Homelab alerts do not wake the agent for critical problems yet.
- Paid model providers are switched off and untested.
- The house speaker depends on a private repository (see above).

## Documentation

| Topic | Docs |
| --- | --- |
| Chat | [matrix.md](docs/matrix.md), [matrix-chat.md](docs/matrix-chat.md), [push.md](docs/push.md) |
| People | [people.md](docs/people.md), [agent-settings.md](docs/agent-settings.md) |
| Daily life | [calendar.md](docs/calendar.md), [house.md](docs/house.md), [briefing.md](docs/briefing.md), [widgets.md](docs/widgets.md) |
| Memory | [brain-sync.md](docs/brain-sync.md), [vault.md](docs/vault.md) |
| Agents together | [noticeboard.md](docs/noticeboard.md) |
| Voice | [voice.md](docs/voice.md) |
| Outside world | [web-reader.md](docs/web-reader.md), [network-approvals.md](docs/network-approvals.md), [mail.md](docs/mail.md), [advisor.md](docs/advisor.md) |
| Models | [model-gateway.md](docs/model-gateway.md), [llama-swap.md](docs/llama-swap.md), [model-downtime.md](docs/model-downtime.md) |
| Running it | [secrets.md](docs/secrets.md), [backups.md](docs/backups.md), [alerts.md](docs/alerts.md), [daily-changes.md](docs/daily-changes.md), [metrics.md](docs/metrics.md), [model-metrics.md](docs/model-metrics.md) |
| Design | [architecture/](docs/architecture/), [adr/](docs/adr/), [project/REPO_STRUCTURE.md](docs/project/REPO_STRUCTURE.md) |
| History | [archive/v1/](docs/archive/v1/) |

## Tests

```shell
python -m pytest -q tests
npm install --prefix tests/ui playwright-core@1.58.0   # once; the screen checks also need a Chrome
tests/ui/run.sh        # screen checks at phone, foldable and desktop sizes
```

CI runs both on pushes and pull requests to `main` and `v2`
([.github/workflows/tests.yml](.github/workflows/tests.yml)). The screen checks run the real
dashboard against a fake server; the screenshots in this README were taken against the same
fake server. See [CONTRIBUTING.md](CONTRIBUTING.md) for how to work on the repo.

## License

MIT. See [LICENSE](LICENSE).

## Thanks

Logos stands on other people's open-source work:

- **[Nous Research / hermes-agent](https://github.com/NousResearch/hermes-agent)**: the agent
  runtime, run unchanged in every sandbox.
- **[NVIDIA OpenShell](https://github.com/NVIDIA/OpenShell)**: the sandboxes and their policies.
- **[llama.cpp](https://github.com/ggml-org/llama.cpp)**, **[llama-swap](https://github.com/mostlygeek/llama-swap)**
  and **[LM Studio](https://lmstudio.ai)**: local models.
- **[Bifrost](https://github.com/maximhq/bifrost)**: the model gateway.
- **[Continuwuity](https://continuwuity.org)**, **[matrix-js-sdk](https://github.com/matrix-org/matrix-js-sdk)**
  and **[Element X](https://element.io)**: chat.
- **[Radicale](https://radicale.org)**: the calendar server.
- **[SearXNG](https://github.com/searxng/searxng)**: private web search.
- **[faster-whisper](https://github.com/SYSTRAN/faster-whisper)**, **[Piper](https://github.com/rhasspy/piper)**,
  **[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)** and
  **[NVIDIA Parakeet](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3)**: speech.
- **[Home Assistant](https://www.home-assistant.io)**: lights, lists and the speaker.
- **[Syncthing](https://syncthing.net)** and **[Obsidian](https://obsidian.md)**: brains on your
  own devices.
- **[aiohttp](https://github.com/aio-libs/aiohttp)**, **[marked.js](https://github.com/markedjs/marked)**
  and **[SQLite](https://www.sqlite.org)**: the gateway and dashboard;
  **[Tailwind CSS](https://tailwindcss.com)** and **[Alpine.js](https://alpinejs.dev)**: the
  sign-in and setup pages.
- **[Anthropic / Claude](https://www.anthropic.com)**: Claude wrote a large part of the code and
  this documentation.
