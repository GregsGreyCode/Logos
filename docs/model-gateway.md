# Model gateway

Every agent with `model.gateway: true` sends its model calls through one gateway container instead of talking
to a model server itself.

```
agent sandbox --(its own capped key)--> model gateway --> model guard --> local model server
```

- **A budget per agent.** Each agent has `budget.monthly_usd` (5 when not set). Past it, the gateway answers
  HTTP 402 until the month rolls over. Local model calls cost nothing and never count.
- **No real key in a sandbox.** An agent holds only its own gateway key, and its network policy allows the
  gateway's address, nothing behind it.
- **The queue is the guard's.** Whose turn it is on the model, Stop, and what a caller is told when the model
  cannot be had: [model-guard.md](model-guard.md).

## Setting it up

Nothing is installed by hand. `scripts/logos-agent up <name>` starts the gateway when the agent needs it and
restarts it when budgets or agents change. To manage it directly:

```shell
scripts/logos-models up       # write the config from agents/*.yaml, start or restart the gateway and the guard
scripts/logos-models status   # the address, paid providers, each agent's monthly budget
scripts/logos-models down     # stop both (spend history stays on the logos-models volume)
```

In an agent definition:

```yaml
model:
  provider: lmstudio                     # Logos's config value for any local model server
  base_url: http://192.0.2.117:8080/v1   # the real address goes in agents/<name>.local.yaml
  default: qwen/qwen3.6-35b-a3b
  context_length: 65536        # fallback only: set from the server's window when the agent starts
  gateway: true
  allow: []                    # must stay empty (below)
budget:
  monthly_usd: 5
```

What each `model` field means, and how the context length follows the server's window: [llama-swap.md](llama-swap.md).

## How it works

- **The image.** The gateway is [Bifrost](https://github.com/maximhq/bifrost), pinned by image digest (`IMAGE`
  in `gateway/model_gateway.py`). Its config file is generated: do not edit it.
- **The address.** `PORT = 8089` on the Docker bridge address (usually `172.17.0.1`), which sandboxes can reach
  and the LAN cannot. Its admin API and web UI stay locked.
- **Keys.** Each agent's gateway key is generated on its first `up` and kept in its home volume (`.env`,
  `LOGOS_MODEL_KEY`). hermes is configured with `provider: custom` pointing at the gateway.
- **Time limit.** `REQUEST_TIMEOUT` is 900 s: for a whole reply, and for the longest silence within one.
- **Spend** is tracked in the `logos-models` Docker volume (`logs.db`) and survives restarts and config changes.
- **Which model answered.** Every reply carries it: `model` in the body and the `x-bifrost-provider` and
  `x-bifrost-resolved-model` headers.
- **Names.** In the gateway the local provider is called `lm-studio` (`LOCAL_PROVIDER`), so an agent's model is
  asked for as `lm-studio/<model id>`. It is a fixed name, whatever server runs behind it.

## The brain stays local

Every agent request carries its memories and brain index, so a request that reaches a cloud provider takes the
brain out of the house. `BRAIN_STAYS_LOCAL` in `gateway/model_gateway.py` enforces that in code. It is not a
setting.

- The gateway config gives each agent only the local model.
- The gateway container never receives `~/.config/logos/models.env`.
- `scripts/logos-agent up` refuses a definition with `model.fallbacks`, a paid provider in `model.allow`, a
  model provider in `providers`, a `model.provider` other than `lmstudio`, a `base_url` outside the home network,
  or a paid model for the consolidation or digest job.
- When the local model is off, agents say so and do not answer: [model-downtime.md](model-downtime.md).

### Paid fallbacks: switched off

The gateway code can route an agent to paid models in order (`model.fallbacks`, a share of the budget per
provider, one Bifrost routing rule per agent), and its tests still run. No agent may use it while
`BRAIN_STAYS_LOCAL` is true. Keys in `~/.config/logos/models.env` (mode 600; `ANTHROPIC_API_KEY`,
`OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `GEMINI_API_KEY`) are read by other parts only, such as the model
review ([model-improvement.md](model-improvement.md)).

## The local model server

Local calls end at the local model server. Logos tells two kinds apart by asking (`gateway/local_models.py`
`kind`):

- **llama-swap** (the one the set-up installs, [llama-swap.md](llama-swap.md)): it loads each model with the
  settings in its own `config.yaml`. Logos only lists, wakes (`/upstream/<model>/health`) and unloads models.
- **A server with its own load call** (`/api/v1/models/load`): Logos loads the agent's model with its window
  (`model.load_context_length` when set, else `context_length`), replaces one loaded with too small a window,
  and never loads a second copy.

```shell
scripts/logos-models local                  # what the agents need, what is loaded, anything extra
scripts/logos-models local load [--anyway]  # load what the agents need, with their context size
scripts/logos-models local unload <id>      # unload one model
scripts/logos-models local tidy             # unload loaded models that no agent uses
scripts/logos-models local use <id>         # switch every agent to another model on the server
scripts/logos-models local use default      # back to the model in each agent's definition
```

- **`use`** writes the model into the untracked `agents/all.local.yaml` (which applies to every agent), unloads
  the model the agents were using, loads the new one and restarts the agents, about two minutes in all. If the
  model server is off it still switches the agents; the model loads when the server is back.
- **`load` and `use`** do not load while a game runs on the model PC or its watcher is silent, unless `--anyway`
  ([model-pc.md](model-pc.md#troubleshooting)).
- **Web chat** checks before each message. If the model was unloaded, the chat says "Loading the model" while
  it waits.
- **Matrix messages** go straight from the agent to the gateway, so there the server's own loading on request
  applies.
- The model PC's own commands (`scripts/logos-models pc ...`): [model-pc.md](model-pc.md).

## What is tested

With a made-up price on the local model: a key over its cap is refused (HTTP 402) for plain and streaming
requests, a wrong key gets 401, spend survives a restart, and a changed cap takes effect on restart. A real
paid provider has not been tested: no key has been attached.
