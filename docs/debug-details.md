# Debug details in a chat

A switch for each person, off unless chosen: **Settings › Appearance › Chat › Debug details**, under Show thinking
(the `debug` option, kept with the login). With it on, the chat with an agent shows what Logos already counts of that
agent's requests to the model. Nothing about the agent changes and the model is asked nothing more; hermes's own
"working" message stays off (it is set for a whole agent and is a chat message everyone sees).

## What shows

**While the agent works**, a second line under "… is thinking", from the first second:

`message · request 3 · thinking 20 s · ~25,400 of 101,376 tokens · waited 4 s · tool mcp__calendar__list_events`

| Part | From | How exact |
|---|---|---|
| kind (`message`, `speaker`, `scheduled`, `sub-agent`) | the guard's queue | as the queue ranks it |
| `request 3` | the guard's count of this turn's requests | exact from the message on; a request sent again counts |
| `reading` / `thinking` / `answering` and seconds | the request that has the model | this request only, to the second, read every 5 s |
| `in line 12 s, 2 ahead` | the guard's line | as the usual "waiting its turn" |
| `~25,400 of 101,376 tokens` | the guard's estimate against the model's window | an estimate, set high on purpose, with room for the reply counted in |
| `waited 4 s` | time this request stood in line | exact |
| `tool …` | the tool the turn last called, by name | exact |
| `between requests` | no request has the model: a tool runs | |

**Under a finished answer**, one line:

`58 s · 3 requests · in 61,200 · out 412 · 13.1 tok/s · tools: mcp__calendar__list_events ×2, search_web`

| Part | From | How exact |
|---|---|---|
| time | the turn's first request reaching the guard, to its last one ending | exact; the moment before the agent's first request and after its last is not in it |
| requests | the guard's finished requests of that turn (a sub-agent's included) | exact |
| `in` / `out` | what the model server reported, summed over the requests | exact; left out unless every request reported it. `in` counts the conversation once per request |
| `tok/s` | tokens written per second of writing, prompt reading left out | thinking counts as writing |
| tools | the tool results each request brought back, by name | exact; at most 12 a request |
| `stopped`, `loop_cut`, … | a request of the turn that did not end well | |

## How a turn is known

`gateway/model_guard.py`: a person's request that does not end with a tool's result is a new message, so a new turn;
each request that brings a tool's result is its next step (`turn_mark`, `turn_step`). The guard keeps of the message a
hash, in memory only, so the same request sent again is one more of the same turn. Each finished request's row in
`recent` (40 rows among all agents, a day, kept over a restart) carries `turn`, `step`, `tools_back` and `calls`;
`/guard/health` has `turns`, each agent's count now.

`gateway/model_server.py` `turn_summaries` makes a line only of a turn held whole: steps 1 to the last with none
missing, the last reply asking for no tool. A turn that is older, cut by a restart of the guard, or partly pushed out
of the 40 rows shows nothing.

The chat (`gateway/ui/chat-mx.js` `sumsFor`) puts a turn's line under the agent's last message sent between the
turn's start and 90 seconds after its end, and before the next turn's start. It is matched by time and agent: the
guard does not know chat messages. Two clocks are compared (the guard's and the chat server's); they are on one
machine.

## Who sees it

`GET /api/v2/models/queue?agent=<name>&debug=1`: the same rule as without `debug` (whoever may open that agent's
Activity page), and only that agent's rows. Counts, sizes, times and tool names; never what was asked or found. Not
shown in a group.

## Not shown

- Nothing while the answer's words are arriving (the thinking line is hidden then).
- hermes's own iteration limit ("of 40"): the guard counts requests, it does not know the agent's limit.
- A scheduled message's turn, and turns at the house speaker.
