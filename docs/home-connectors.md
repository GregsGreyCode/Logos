# Home connectors: Jellyseerr and Docmost spaces, through the homelab gate

Two services on the home network that the household agent can use on the household's behalf: ask
Jellyseerr for a film or series, and read a Docmost space. Both go through the homelab gate
(docs/homelab-safety.md), so the rules are in code and not in the model.

The gate's own menu lets an agent run an action by its id and nothing else. A connector is the same
idea for a service that needs an argument (a title, a page): still a fixed list of actions, each with
typed arguments that Logos checks. It is not a way to "run something on the network":

- The agent never has an address, a path or a key, and nothing it sends is fetched as given. It names
  an action (`search`, `request`, ...) and gives that action's arguments; an unknown action or an
  unknown argument is refused before anything is called.
- The agent's sandbox still reaches one path only, `POST /api/v2/homelab/gate`. Logos makes each
  call to Jellyseerr or Docmost itself. No redirect is followed.
- Looking is done at once. Asking for something follows what was decided for each connector (6 Dec):

| | Needs approval? | Why |
| --- | --- | --- |
| Jellyseerr: search, list the requests | No | Reading |
| Jellyseerr: request a film or series | **No: it goes straight through** | Asking for a film is low risk. It is limited and written down instead |
| Docmost: see the names of the spaces on offer | No | Names only |
| Docmost: read a space | **Yes, once for each space and agent** | A space can hold anything; whoever manages Logos decides which agent reads which |
| Docmost: write | Not built | Out of scope for now |

**Which agents.** Those that have the gate: the household agent with `homelab: {enabled: true}`. A
person's own agent does not have the gate, so it has no connectors (it keeps `search_docs` and
`read_doc`, see "Docmost" below). Looking needs the gate only. Requesting a film and asking for a
space also need `changes: true`, so lowering "Homelab menu" to Read in Settings › Permissions stops
both, and No access stops everything.

**Practice mode** (`"live": false` in the gate's menu) covers the menu's own actions only. A
connector is on as soon as its file is there.

## Jellyseerr

### Set it up

On the Logos machine, as the user Logos runs as:

```sh
cat > ~/.config/logos/jellyseerr <<'EOF'
JELLYSEERR_URL=http://192.0.2.30:5055
JELLYSEERR_API_KEY=made-up-key
EOF
chmod 600 ~/.config/logos/jellyseerr
```

- `JELLYSEERR_URL`: where Jellyseerr answers, from the Logos machine. `http://` or `https://`, no
  login in it.
- `JELLYSEERR_API_KEY`: Jellyseerr › Settings › General › API Key.
- The file must be readable only by its owner (`chmod 600`); otherwise it is not used, and Settings
  says so. It is never in git, never in a sandbox and never shown.
- In `agents/household.yaml` (or `household.local.yaml`): `homelab: {enabled: true, changes: true}`.
- Then `scripts/logos-agent up household`, so the agent gets the three tools. (After that, a change
  to the file needs no restart: it is read at each call.)

The API key acts as Jellyseerr's admin user, so a request made with it is approved in Jellyseerr at
once and shows there under that user. Logos keeps who asked on its own side (below).

### What the agent can do

| Tool | Does | Arguments (checked by the gate) |
| --- | --- | --- |
| `jellyseerr_search` | Looks a title up. Up to 8 candidates: an id, the title, the year, film or series, and where it stands (not requested, requested, being fetched, partly available, available) | `title`: 1 to 100 characters |
| `jellyseerr_request` | Requests one candidate | `id`: a candidate of that agent's own search in the last hour, like `movie:123`. `seasons` (series): `"all"` (default) or up to 50 season numbers. `asked_by`: who asked, up to 40 characters |
| `jellyseerr_requests` | The 10 latest requests in Jellyseerr with their status | none |

- A request must name a result of the agent's own search in the last hour. An id it made up, or
  one from another agent's search, is refused. The title written down is Jellyseerr's, not the
  agent's.
- A film that is already requested or available is not requested again (nothing is sent).
- **At most 10 requests an agent a day** (`REQUESTS_PER_DAY` in `gateway/home_connectors.py`), tries
  that failed included: room for a busy evening, and a stop for an agent going round in a loop. At
  most 30 searches and lists an hour.
- The agent is told to request only what a person in the chat asked for, and to ask which one when
  several fit. That is an instruction to a model, not a guarantee; the limit and the record are what
  the code holds.

### What is recorded

Each request: when, which agent, the title and year, the HTTP status, and who the agent says asked
(`for`; the gate cannot check that, as it never sees the chat). In `~/.config/logos/homelab-gate.json`
(0600, 30 days) and in the audit log (`homelab_jelly_requested`, `homelab_jelly_failed`). Whoever
manages Logos sees each request in Notifications ("Requested in Jellyseerr. No approval is needed for
these") and the latest ten in Settings › Home connectors.

A search is counted (`jelly_look`) but its words are not kept. Refusals are kept (`refused_limit`,
`refused_read_only`, `refused_unknown`).

## Docmost spaces

### How it sits with what was there

Logos already read Docmost in one way, and that is unchanged:

- **`DOCMOST_READ_ROOTS`** (docs/web-reader.md, "Homelab docs"): page ids in `~/.config/logos/docmost`.
  Every agent of the web reader, a person's agent too, reads those pages and the pages under them
  with `search_docs`, `read_doc` and `list_docs`, with no approval. It is the web reader that reads
  them.

Spaces are new and separate:

- **`DOCMOST_SPACES`**, in the same file: the names (or slugs) of the spaces that may be offered at
  all. This is the outer limit, set on the machine. A space not named there is never listed, cannot
  be asked for, and an approval for it stops counting the moment its name is taken out (no restart).
- **Approvals** narrow that for each agent: an agent reads a space on offer only after one of the
  gate's approvers said yes to that space for that agent.

So: read roots are open to every reader agent as before; a space needs to be on offer *and*
approved for the agent. A setup with no `DOCMOST_SPACES` line behaves exactly as it did.

### Set it up

Add one line to `~/.config/logos/docmost` (it already holds `DOCMOST_URL`, `DOCMOST_EMAIL` and
`DOCMOST_PASSWORD` if the web reader uses Docmost; if not, add those too, and `chmod 600` the file):

```
DOCMOST_URL=http://192.0.2.31:3000
DOCMOST_EMAIL=logos@example.org
DOCMOST_PASSWORD=made-up-password
DOCMOST_SPACES=House notes, Holiday plans
```

- Comma separated; a space's name or its slug, in any case.
- The login is Logos's own Docmost user. **Give that user only what it needs in Docmost itself**:
  member of the spaces on offer (and of those the read roots and the requests page are in), as a
  reader where it only reads. Logos's checks sit on top of that; they do not replace it. See
  "Docmost's own limits" below.
- `homelab: {enabled: true, changes: true}` for the household agent, then
  `scripts/logos-agent up household`, as for Jellyseerr.

### What the agent can do

| Tool | Does | Arguments |
| --- | --- | --- |
| `docmost_spaces` | The spaces on offer, by name, each "approved", "asked, waiting" or "not approved". Nothing from inside a space | none |
| `docmost_space_ask` | Asks the approvers for one space | `space`: its name. `asked_by`: who asked |
| `docmost_space_pages` | In an approved space: every page (title, where it sits), or with `query` a search | `space`; `query`: 2 to 200 characters |
| `docmost_space_read` | One page of an approved space, long pages in parts of about 6,000 characters | `space`; `page`: its id or exact title; `part`: 1 to 50 |

- **Asking** makes a card under **Needs you** in Notifications, with a phone alert: "Household agent
  wants to: Read the Docmost space House notes", **Approve** or **Deny**. It is the gate's own
  question, so the same people answer (Logos admins, or the menu's `approvers`), with the same limits
  (5 questions a day, 5 open, one per space, dropped after a day unanswered).
- **Approve** gives that agent that space until it is taken away. **Take away**: Settings › Home
  connectors, at once.
- **Reading** is checked at every call: the space is on offer, and approved for this agent. A page
  is read only if the space's own page list holds it and Docmost says it belongs to that space; a
  search hit from elsewhere is dropped.
- **Read only.** Logos calls Docmost's space list, page list, page info and search for this, and
  nothing that writes.
- As with the read roots, anything that looks like a key or a password is left out of what the
  agent sees. At most 60 reads an hour.

### What is recorded

Each question, answer (who approved or denied), taking away and refusal, and each read as "read the
space X" with the agent and the time: in the gate's log and the audit log (`homelab_asked`,
`homelab_granted`, `homelab_denied`, `homelab_revoked`, `homelab_refused_no_access`,
`homelab_docmost_read`). Never a page's title or text, nor what was searched for. The approvals are
in the same file, under `grants`.

### Docmost's own limits

Can a Docmost login or API token be limited to some spaces by itself? As far as could be told
without a Docmost to try it on (not checked against Docmost's code or a running one):

- Access in Docmost belongs to the **user**: a user reads the spaces they are a member of, with a
  role in each. Logos signs in as a user with an email and password, as the web reader always has.
- Docmost's API keys (an enterprise feature in the versions known here) act as the user who made
  them. Nothing was found that limits a key to chosen spaces.

So the limit that Docmost itself keeps is the membership of Logos's own user. Logos does not rely on
a token being limited: `DOCMOST_SPACES` and the approvals are checked in Logos at each call. Use
both.

## Settings › Home connectors

For whoever manages Logos (`homelab_approve`):

- Jellyseerr and Docmost spaces: set up, not set up, or what is wrong with the file. "Set up" means
  the file is there and reads well; the page calls nothing on the home network.
- The requests each agent made today against the limit, and the ten latest.
- Each agent's Docmost spaces, who approved each and when, what it has asked for, and **Take away**.

Setting a connector up is not done on the page: it is a file on the server, because it holds an
address and a key.

## Not checked against the real services

The clients were written from what is known of the two APIs and tried against stand-ins only
(`tests/unit/test_home_connectors.py`). Before relying on them, try each once on the machine. What
to look at first if something reads wrong:

- **Jellyseerr** (`gateway/jellyseerr.py`, the part "reading what Jellyseerr answers"): the field
  names of a search result (`mediaType`, `title`/`name`, `releaseDate`/`firstAirDate`,
  `mediaInfo.status`), the status numbers (media 1 to 7, request 1 to 5), the request body
  (`mediaType`, `mediaId`, `seasons`), `202` meaning "no seasons left to request", and the request
  list's query (`take`, `skip`, `sort=added`, `filter=all`) and rows (`media.tmdbId`, `requestedBy`).
- **Docmost** (`gateway/home_connectors.py`, `_rows`, `_all`, `Book.spaces`, `SpaceDocs`):
  `POST /api/spaces` answering `{data: {items: [{id, name, slug}], meta}}`; the top pages of a space
  from `POST /api/pages/sidebar-pages` with a `spaceId` and no `pageId`; `spaceId` on
  `/api/search` and in `/api/pages/info`.
