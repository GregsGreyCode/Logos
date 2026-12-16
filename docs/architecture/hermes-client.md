# Hermes API client (`gateway/hermes_client.py`)

Logos talks to a v2 agent (upstream hermes v0.23.1 in an OpenShell sandbox) through
hermes' own HTTP API, using one small async client. It is used for chat and history
(`gateway/agent_chat.py`, `gateway/agent_links.py`). It takes a `base_url` and an API
key and knows nothing about how that URL reaches the sandbox; that is decided at the
bottom of this note.

**Why the runs API and not `/v1/chat/completions`:** `/v1/runs` gives a run id up front,
a stop endpoint, a resumable event stream with tool and reasoning events, and a
pollable status. Chat completions gives text deltas only.

## Upstream endpoints used

References are to the source in the `logos-agent:0.23.1` image under
`/opt/hermes/gateway/platforms/`. Every path, method, payload and event name below was
read from that source, not inferred.

| Client method | Upstream endpoint | Route | Handler |
|---|---|---|---|
| `health()` | `GET /health` (no auth) | `api_server.py:1555` | `api_server.py:2266-2268` |
| `start_run()` | `POST /v1/runs` → 202 `{"run_id","status":"started","replayed"}` | `api_server_runs.py:286` | `api_server_runs.py:768`, reply `:549-555` |
| `get_run()` | `GET /v1/runs/{run_id}` | `api_server_runs.py:286` | `api_server_runs.py:1249-1253` |
| `stream_events()` | `GET /v1/runs/{run_id}/events` (SSE) | `api_server_runs.py:287` | `api_server_runs.py:1256-1346` |
| `stop_run()` | `POST /v1/runs/{run_id}/stop` | `api_server_runs.py:292` | `api_server_runs.py:1497-1528` |
| `list_sessions()` | `GET /api/sessions` | `api_server.py:1563` | `api_server.py:2520-2571` |
| `get_session()` | `GET /api/sessions/{session_id}` | `api_server.py:1565` | `api_server.py:2645-2650` |
| `get_session_messages()` | `GET /api/sessions/{session_id}/messages` | `api_server.py:1568` | `api_server.py:2730-2763` |

`chat()` is `start_run()` followed by `stream_events()`.

Cross-cutting:

- **Auth**: `Authorization: Bearer <API_SERVER_KEY>`; failure is 401 with
  `error.code = "gateway_auth_failed"` (`api_server.py:1407-1411`, `:1413-1435`). The
  server refuses to start without a key of at least 16 characters
  (`api_server.py:3906-3935`). Logos makes the key per agent when it is
  created (`gateway/agent_runtime.py`, `API_SERVER_KEY`).
- **Errors**: OpenAI-style envelope `{"error": {"message","type","param","code"}}`
  (`api_server.py:740-743`). Too many concurrent runs is 429 (`api_server.py:3565-3567`).
- **Listen address**: port 8642 by default (`api_server.py:155`).

### `POST /v1/runs` body

`input` is required: a string, or a list of `{"role","content"}` messages whose last
item is the user turn (`api_server_runs.py:793`, `:718-728`). There is no `messages`
field on this route; the client's `messages=` argument is sent as `input`. Optional:
`session_id` (`:806`), `instructions` (`:498`), `conversation_history` (`:501-511`),
`previous_response_id` (`:499`), `model` (`:807`), and the `Idempotency-Key` header
(`:786-790`).

Two behaviours worth knowing before wiring this in:

- Without `session_id`, the run id becomes the session id (`api_server_runs.py:841`).
  The 202 does not return the session id; read it from `GET /v1/runs/{run_id}`.
- A multi-message `input` is treated as history-plus-last-turn
  (`api_server_runs.py:522-529`) and then takes precedence over the stored history of
  `session_id` (`:851-852`). To continue a session, send only the new user text.

### Event stream

Frames are `id: <seq>\ndata: <json>\n\n` with no `event:` line; the name is the
`"event"` key of the JSON, next to `run_id`, `timestamp` and `seq`
(`api_server.py:195-201`, `api_server_runs.py:224-226`, `:1294-1297`). The stream
opens with a `: open` comment (`:1307`), sends `: keepalive` every 10 s while idle
(`:1330`, `api_server.py:173`), and `: stream closed` before a normal end (`:1319`,
`:1323`, `:1336`). `Last-Event-ID` resumes from a 1000-event backlog (`:1277-1281`,
`:167`).

| Upstream event | Normalised type | Source |
|---|---|---|
| `message.delta` `{delta}` | `token` | `api_server_runs.py:1073-1077` |
| `message.interim` `{text, already_streamed}` | `message` | `api_server_runs.py:1079-1087` |
| `reasoning.available` `{text}` | `reasoning` | `api_server_runs.py:145` |
| `tool.started` `{tool, preview, tool_call_id?}` | `tool_started` | `api_server_runs.py:141` |
| `tool.completed` `{tool, duration, error, preview, tool_call_id?}` | `tool_completed`, or `tool_failed` when `error` is true | `api_server_runs.py:142-144`, `:387-388` |
| `subagent.start` / `subagent.complete` | `subagent_started` / `subagent_completed` | `api_server_runs.py:390-400` |
| `approval.request` | `approval_request` | `api_server.py:90-102` |
| `run.queued` | `run_queued` (not terminal) | `api_server_runs.py:1177-1182` |
| `run.completed` `{output, usage, runtime, ...}` | `run_completed` | `api_server_runs.py:1089-1100` |
| `run.failed` `{error, ...}` | `run_failed` | same |
| `run.cancelled` | `run_cancelled` | same |
| `run.interrupted` (gateway shutdown) | `run_interrupted` | same; terminal set `api_server_run_idempotency.py:21` |
| anything else (`replay.truncated`, control prompts, future names, undecodable frames) | `other` | - |

Every normalised event keeps the upstream payload in `raw`.

Differences from what one might assume:

- **There is no `run.started` event** in v0.23.1; the 202 is the start signal.
  `chat()` synthesises a `run_started` event (marked `"synthetic": true` in `raw`) so a
  renderer gets the run id before the first token.
- **There is no streaming reasoning delta.** Reasoning arrives as whole
  `reasoning.available` blocks; hermes deliberately drops `_thinking` from this stream
  (`api_server_runs.py:381-382` comment).
- **Tool failure is a flag, not an event name**: `tool.completed` with `error: true`.
- **No tool arguments or full results** are on the stream, only a short preview
  (500 characters, secret-redacted, `api_server_runs.py:146-158`).

### Errors raised

All derive from `HermesError`: `HermesConnectionError` (refused, reset),
`HermesTimeoutError` (request timeout, or a stream silent past the idle timeout),
`HermesHTTPError` (any non-2xx; subclasses `HermesAuthError` for 401/403 and
`HermesNotFoundError` for 404), `HermesStreamError` (stream ended with neither a
terminal event nor `: stream closed`; carries `last_seq` for resuming) and
`HermesProtocolError` (2xx with an unexpected body).

## Not covered yet

- Approvals: `POST /v1/runs/{run_id}/approval` and `/clarify`
  (`api_server_runs.py:288-289`). `approval_request` events are surfaced, but the client
  cannot answer them. A run that asks for approval will wait until it is stopped.
- Steering (`/steer`), session create/patch/delete/fork, jobs, `/v1/responses`.
- Automatic reconnect. `stream_events(run_id, last_seq=...)` supports resuming; the
  retry policy belongs to the caller.

## How Logos reaches port 8642 (decided)

The API listens on `127.0.0.1:8642` **inside** the sandbox; the Logos gateway runs on the host.
Built: one `openshell forward service <name> --target-port 8642` per agent, which binds a free
loopback port on the host and tunnels it over the OpenShell gateway's channel.
`gateway/agent_links.py` (`AgentLinks`) keeps one forward process and one `HermesClient` per agent,
starts them on first use and replaces them when they die (for example after the sandbox was
recreated).

The options weighed before (a host port forward, or `openshell sandbox exec ... curl` per call) are
in this file's git history.

## The dashboard's own chat path (`/chat`)

Everyday chat is Matrix, inside Logos (`gateway/ui/chat-mx.js`). `POST /chat` is the other, older path: it goes
straight from the browser through the gateway to the agent, without the chat server, and is still used where a
conversation is not a Matrix room (`gateway/ui/chat.js`, `gateway/ui/brain.js`).

```
browser  --POST /chat-->  gateway  --openshell forward service-->  hermes API (127.0.0.1:8642 in the sandbox)
```

1. **Agent list.** Every `agents/<name>.yaml` gets a row in the gateway's `agents` table, at boot and whenever the
   list is requested. A definition with `dashboard: false` is left out. `owners: [username, ...]` makes an agent
   visible only to those accounts; admins get no exception. Without `owners`, every signed-in user sees the agent.
2. **Boot check.** At start the gateway logs, per agent, whether its sandbox is running and whether hermes answers
   `/health`.
3. **Turn.** `/chat` starts a hermes run and translates its events into the stream the page reads (`token`,
   `thinking`, `tool_start`, `tool_end`, `done`, `error`). Code: `gateway/agent_chat.py`.
4. **Stop.** `/chat/<run id>/cancel` stops the run. The text already shown is kept.

Each such conversation is one hermes session named `web-<user id>-<chat id>`, so the agent keeps the history itself
and two users can never continue each other's conversation. Matrix chats are different sessions of the same agent:
memory and brain are shared, message history is not.
