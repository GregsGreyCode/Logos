# Home connectors: Jellyseerr and Docmost spaces, through the homelab gate

Two services on the home network that the agents can use on the household's behalf (the household
agent, and each person's own agent): ask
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
- Looking is done at once. Asking for something depends on the connector:

| | Needs approval? | Why |
| --- | --- | --- |
| Jellyseerr: search, list the requests | No | Reading |
| Jellyseerr: request a film or series | **No: it goes straight through** | Asking for a film is low risk. It is limited and written down instead |
| Docmost: see the names of the spaces on offer | No | Names only |
| Docmost: read a space | **Yes, once for each space and agent** | A space can hold anything. Whoever manages Logos decides; for a person's own agent, that person may decide too |
| Docmost: write | Not built | Out of scope for now |

## Which agents, and what a person's agent does not get

- **The household agent**, when it has the gate (`homelab: {enabled: true}`). Looking needs no
  more; requesting a film and asking for a space also need `changes: true`.
- **Each person's own agent** (one owner), with the same actions, limits, checks and records. It is
  on by default once a connector is set up on the machine, like the skills library; `connectors: false`
  in its definition opts it out.

A person's agent gets the connectors and **nothing else of the gate**: not the menu, not one action
from it. How that holds:

- What an agent may call at the gate is an allow-list worked out by Logos from its definition
  (`homelab_gate.ops_for`), never from what it sends: `menu`, `run` and the connectors for an agent
  with the gate; the connectors' two ops for a person's agent. Anything else is refused at the door
  (403), before the menu is read, and written down (`refused_not_allowed`).
- The menu's own code refuses again (`act`, `menu_for`: "not an agent with the gate"), so no other
  branch of the door leads to an action.
- A person's agent cannot be given the gate by its definition: `uses_gate` is the household agent
  only, as before.
- Its plugin does not offer `homelab_actions` or `homelab_run` (that is for the model's sake; the
  two points above are what hold).

Its sandbox gets the same single path, `POST /api/v2/homelab/gate`, and only once a connector is set
up on the machine.

**Settings › Permissions**, Home network, "Jellyseerr and Docmost", one cell per agent: Act and tell
(look, request, ask), Read (look only: search Jellyseerr, read the spaces it already has) or No
access. It can only lower what the definition gives. It applies at the next call; lowering it also
cancels that agent's questions about spaces that still wait. For the household agent, "Homelab menu"
at Read or No access lowers its connectors the same way.

**Who asked.** A person's agent has one person, so that person is recorded, taken from its
definition (whatever the agent says). The household agent is shared, so it can only say who asked
(`asked_by`); that is recorded as its claim, and shown as "as it says".

**Practice mode** (`"live": false` in the gate's menu) covers the menu's own actions only. A
connector is on as soon as its file is there.

## Jellyseerr

### Set it up

In Household › Home connectors: the **Address** and the **API key**, then **Test**. The page writes the file
below (the first household's; another household's is in its own folder, see Household › Home connectors); writing it by hand on the Logos machine, as the user Logos runs as, does the same:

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
- The household agent: in `agents/household.yaml` (or `household.local.yaml`),
  `homelab: {enabled: true, changes: true}`, then `scripts/logos-agent up household`.
- Each person's own agent: nothing to write. Run `scripts/logos-agent up <name>` once for each (or
  let the next update do it), so it gets the tools and its sandbox the gate's path. To leave one out,
  put `connectors: false` in its definition before that; to turn one down or off later without a
  restart, use Settings › Permissions.
- After that, a change to the file needs no restart: it is read at each call.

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

Each request: when, which agent, the title and year, the HTTP status, and who it was for (`for`): a
person's agent's own person (`for_known`), or what the household agent said, which the gate cannot
check, as it never sees the chat. In `~/.config/logos/homelab-gate.json`
(0600, 30 days) and in the audit log (`homelab_jelly_requested`, `homelab_jelly_failed`). Whoever
manages Logos sees each request in Notifications ("Requested in Jellyseerr. No approval is needed for
these") and the latest ten in Household › Home connectors.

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

In Household › Home connectors: the **Address**, **Email**, **Password** and **Spaces on offer**, then **Test**
(it says when a named space is not found). The page writes `~/.config/logos/docmost` (the first household's; another household's is in its own folder) and leaves its other
lines alone; by hand, add one line to that file (it already holds `DOCMOST_URL`, `DOCMOST_EMAIL` and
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
- The agents: as for Jellyseerr above (the household agent's definition and `up`; `up` once for
  each person's agent).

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
- **A person's own agent:** its person gets the card and the alert too, and may answer it, as may
  the admins. The person is taken from the agent's definition when it asks. That is the only thing
  someone who does not manage Logos can answer here: never the household agent's question, another
  person's agent's, or a change from the menu.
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

Can a Docmost login or API token be limited to some spaces by itself? Not checked against Docmost's code or a
running one:

- Access in Docmost belongs to the **user**: a user reads the spaces they are a member of, with a
  role in each. Logos signs in as a user with an email and password, as the web reader always has.
- Docmost's API keys (an enterprise feature in the versions known here) act as the user who made
  them. Nothing was found that limits a key to chosen spaces.

So the limit that Docmost itself keeps is the membership of Logos's own user. Logos does not rely on
a token being limited: `DOCMOST_SPACES` and the approvals are checked in Logos at each call. Use
both.

## More connectors: MCP servers

**Add a connector** on the page adds an MCP server on the home network to that household: a name, its address, and
a key if it wants one (sent as `Authorization: Bearer`). `gateway/mcp_connectors.py`; one file for each household,
`mcp.json` beside its other connector files, mode 0600; at most 10 servers.

- **Access is set for each agent and each server**: No access (every agent, until changed: the server is not named
  to it), Read-only tools, or All tools. The household's "Jellyseerr and Docmost" cell in Settings › Permissions is
  over it: No access there refuses these too, and Read leaves only the read-only tools.
- **A read-only tool** (the server marks it `readOnlyHint: true`) runs at once: 60 calls an hour for each agent,
  counted in the gate's own store.
- **Any other tool is a change and waits for an approval.** The agent's call becomes a question in Notifications
  for whoever manages Logos, naming the server, the tool and every character of the arguments (a change whose
  arguments are over 600 characters is refused, never cut short). They are the gate's own questions: the same
  limits, phone alert and log as a homelab change, except that the menu's practice mode does not apply: an
  approval makes the call. Approve makes that call, with those arguments; the server, the agent's access to it and
  its Permissions cell are read again first, so a server removed or an agent lowered meanwhile is not called, and
  lowering the Permissions cell cancels what still waits.
- **The server's mark is its own word**, which Logos cannot check: a server could mark a tool that changes things
  as read only. Add only servers you trust.
- **Home network only.** The address must be `http://` or `https://` and every address its name resolves to must
  be private (10/8, 172.16/12, 192.168/16, fc00::/7), loopback, link-local or in 100.64.0.0/10; checked when
  saved and again at each call. No redirect is followed and no proxy is used. The check and the connection each
  look the name up, so use a name or address whose DNS you control. Changing a server's address forgets its key.
- **The agent's side**: two tools, `home_services` (its servers, the tools it may use with their arguments, and
  what became of what it asked for in the last day) and `home_service_call` (a server, a tool, its arguments). It
  gets them at its next `scripts/logos-agent up <name>` after the household's first server is added; servers
  added or changed after that need no restart. It never gets an address or a key.
- The transport is MCP's Streamable HTTP (a JSON or event-stream answer). A server that only speaks stdio, or
  that wants a sign-in in a browser (OAuth), cannot be added.
- `POST /api/v2/homelab/more`, `PUT` and `DELETE …/more/{id}`, `POST …/more/{id}/test` (it asks the server for
  its tools and says how many, and how many read only), each with `?household=<id>`.

## Household › Home connectors

Setting a connector up is for whoever manages Logos (`homelab_approve`): its address, key or login, the Docmost
spaces on offer, its test, removing it, and adding an MCP server. They choose what on the home network the agents can
reach. The household's own admin (`home_connectors`, a household capability: an admin of another household is refused)
opens the same page without those rows and without any address: they see what is set up, choose which of the
household's agents use each MCP server, and take a Docmost space away from one of its agents. A household admin, who
sees no household card, has a Home connectors row of their own on the Household page. A new address never gets the key or password saved for the old one: for Jellyseerr and Docmost the
change is refused until it is typed again with the address; an MCP server's saved key is dropped.
**Each household has its own set-up and its own page**, opened from
the household's card on the Household page (`#/people/_connectors/<household>`; an old `#/settings/connectors` link
opens the first household's). A household's agents (its household agent and its people's own agents) use only their
household's connectors. The first household's files are the ones in `~/.config/logos` (`jellyseerr`, `docmost`);
another household's are in `~/.config/logos/households/<household>/` (a folder of mode 0700), the same two names,
mode 0600. The connectors' own calls below (`/api/v2/homelab/connectors…`) take `?household=<id>` (none: the first
household); Access and Take away are about one agent, so they need none.

The page has no text over it: what keeps a connector safe is behind its first row's ⓘ.


- Jellyseerr and Docmost spaces: set up, not set up, or what is wrong, in plain words. "Set up" means what is
  saved reads well; only **Test** calls the service, once, and says whether it connects.
- Each agent's **Access** (Look, request and ask; Look only; No access): the same cell as Settings › Permissions,
  Home network, saved through the same call. An agent is not offered more than its definition gives.
- Jellyseerr's **Requests a day, for each agent** (1 to 50, 10 unless changed), in its sheet.
- **Disconnect** (Jellyseerr: its file is deleted) and **Stop offering spaces** (Docmost: the login stays, as the
  web reader uses it too; no space is on offer). `DELETE /api/v2/homelab/connectors/{name}`.
- Each connector's own fields (`home_connectors.SETUP` declares them, and the page draws its form from that),
  typed in one sheet for each connector and saved together (`PUT /api/v2/homelab/connectors/{name}`, `POST …/{name}/test`). The address is
  shown; a key or a password is written and never sent back. A change is in force at the next call. The web
  reader shares Docmost's login and reads it when it starts.
- Every agent that has the connectors, the household agent and each person's own: the requests it
  made today against the limit, its Docmost spaces, who approved each and when, what it has asked
  for, **Take away**, and whether it was lowered in Settings › Permissions.
- The ten latest requests, each with its agent and who it was for.

## Not checked against the real services

The clients were tried against stand-ins only (`tests/unit/test_home_connectors.py`, and for MCP servers
`tests/unit/test_mcp_connectors.py`): try each once on the machine.
If something reads wrong, look first at `gateway/jellyseerr.py` ("reading what Jellyseerr answers") and, for
Docmost, at `_rows`, `_all`, `Book.spaces` and `SpaceDocs` in `gateway/home_connectors.py`.
