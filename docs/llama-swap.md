# The local model server

The agents' model runs on llama.cpp's `llama-server` behind
[llama-swap](https://github.com/mostlygeek/llama-swap). Every setting (window, slots, GPU layers, experts on
the CPU, KV-cache type) is in one `config.yaml` on the model PC, so a model is only ever loaded with those
settings.

- **Setting the PC up** is one pasted line, and after it Logos writes `config.yaml` itself:
  [model-pc.md](model-pc.md). Nothing below needs doing by hand on a linked PC.
- **This page** is what Logos needs to know about the server: the address each agent is given, and how the
  agents' context follows the server's window.
- **The queue in front of it:** [model-guard.md](model-guard.md). The gateway the agents call:
  [model-gateway.md](model-gateway.md).

## What to put in each agent's `.local.yaml`

The agent definitions in the repo carry a placeholder address. Give each agent the address of your model server
and the id it serves, in the untracked `agents/<name>.local.yaml` (one for each agent you start, for example
`household`):

```yaml
model:
  provider: lmstudio                    # keep this: Logos's config value for any local model server
  base_url: http://192.0.2.10:8080/v1   # llama-swap's address, with /v1
  default: qwen/qwen3.6-35b-a3b         # exactly an id the server lists at GET /v1/models
  # context_length: 65536               # plain llama.cpp only (below)
```

- **`provider`** stays `lmstudio` whatever the server is. It is a fixed config value that means "the local model
  server"; `scripts/logos-agent up` refuses any other (`model_gateway.LOCAL_ONLY_PROVIDERS`).
- **`default`** must be exactly an id the server lists at `http://<model PC>:8080/v1/models`. On llama-swap that
  is the key under `models:` in its `config.yaml`. If they differ, `up` warns "llama-swap serves no model called
  ..." and every reply fails.
- **The window.** The agents need a context of at least 64,000 tokens, so a window of at least 81,920 once the
  reply's room is kept beside it: an agent's first turn is about 35,000 tokens before anyone has said anything.
  `up` stops with "its context is … under the 64,000 hermes needs" when it would be smaller. See "What you
  need" in the [README](../README.md#what-you-need), and for the window your own agents need,
  [models-page.md](models-page.md#fixed-prompt-size).
- **Photos.** The model needs its picture part (`--mmproj`) for the agents to see photos; without it a photo
  fails.
- **When a reply fails**, the agent's own log says why: `scripts/logos-agent logs <name>` (its last 100 lines;
  `--errors` for the errors only).

## How Logos reads the window and slots

- **Which server it is.** `gateway/local_models.py` tells llama-swap from other servers by asking (llama-swap
  answers `/running`) and gives its lists in one shape, so the Models page, the model picker and the chat's
  "Loading the model" work from it. Waking the model asks `/upstream/<model>/health`.
- **The window** is read from llama-swap's model list. **The slots** are read from llama-server itself
  (`/upstream/<model>/props`, `total_slots`), and from `--parallel` in `/running`'s command line only when that
  does not answer, since the command line is the config llama-swap started with and may be stale. The model
  guard, the Models page and the agents' context use the same numbers.
- **Each agent's context length** (what hermes compresses against) follows them (`local_models.auto_context`).
  It is set whenever the agent is started: a deploy, or `scripts/logos-agent up <name>`.

  | The server runs | The agent's context | Example, a 135,168 window |
  | --- | --- | --- |
  | one slot (`--parallel 1`) | the window less 16,384 tokens (`REPLY_RESERVE`) | 118,784 |
  | several slots, or not known | 3/4 of the window (`AUTO_SHARE` 0.75) | 101,376 |

  In whole 1,024s, never under 16,384 (`AUTO_MIN`).
- **Why the reserve.** hermes sends no `max_tokens` to the local model, so llama-server writes until the window
  is full. Compression keeps the conversation under the agent's context, which leaves that room for the reply
  and its thinking.
- **While the PC is off.** The last window and slots seen are kept in `~/.logos/model-windows.json` (with the
  context each agent was last started with, for the Models page). Before any, the definition's
  `context_length` is used.
- **A fixed size.** A size picked in Agents › Settings, or `model.context_auto: false` in the definition, keeps
  that number.
- **After changing the slots or the window:** "Restart the model" on the Models page, then, with the agents
  idle, start each agent again (`scripts/logos-agent up <name>`, or the next deploy). The Models page shows each
  agent's context, and "runs with … until restarted" while one still has the old number.
- **The Models page** shows what is running (window, slots, KV cache, experts on the CPU), the context each
  agent gets and the guard's queue. While the PC runs more than one slot it warns: "The model PC still runs 3
  slots: set --parallel 1 in config.yaml and Restart the model".

## Plain llama.cpp

`llama-server` on its own, without llama-swap, works too.

- `base_url` is `http://<host>:<its --port>/v1`, and `default` is the id it lists (start it with `--alias` to
  choose one, for example `--alias local-model`).
- Logos cannot load or swap anything there, so `up` prints a one-line note and goes on.
- Logos cannot read the window either, so set `context_length` yourself: the `-c` it was started with less about
  16,384 tokens for the reply, and **never under 64,000** (hermes refuses a smaller one, and every message then
  fails). So start it with `-c 81920` or more: 81,920 less 16,384 is 65,536.
- The model must have been trained for that length: llama.cpp caps `-c` at it without an error, so check `n_ctx`
  at `/v1/models`.

## By hand, without linking a PC

A PC that runs llama-swap with a `config.yaml` you write yourself works with everything above. The Models page
cannot then add models, change settings or pause for games.

```yaml
models:
  "qwen/qwen3.6-35b-a3b":            # the id the agents' model.default must match
    cmd: >
      <path>/llama-server --port ${PORT}
      -m "<path>/<model>.gguf"
      --mmproj "<path>/mmproj-<model>.gguf"
      -c 135168 --parallel 1 --kv-unified
      -ngl 99 -b 2048 -ub 2048 --load-mode none
      -fa on -ctk q8_0 -ctv q8_0
      --jinja --metrics
    ttl: 0
```

Start it with `llama-swap --config config.yaml --listen 0.0.0.0:8080 -watch-config`.

- **Flags the watcher writes itself**, which a hand-written config must add: `--parallel N --kv-unified` (write
  `--parallel 1` out: without it llama-server picks several slots itself), and `--jinja --metrics`
  (`infra/gpu-pc/logos-gpu-watch.ps1`, `logos-gpu-watch.py`). Without `--metrics` the Models page has no speed
  figures ([metrics.md](metrics.md#the-model-pcs-numbers)).
- **`--n-cpu-moe N`** (a mixture of experts only): the experts of N layers stay on the CPU, the rest go to the
  GPU. Lower is faster until the graphics memory is full.
- **`-watch-config`**: llama-swap reads `config.yaml` again when it is saved. Without it, llama-swap reads the
  file only when it starts, and "Restart the model" loads the model again with the settings it already had.
- Keep every line of the `>` block at the same indent.
- What each setting means, with its default: [model-pc.md](model-pc.md#a-models-settings).
