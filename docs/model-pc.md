# The model PC's settings, kept in Logos

The PC that runs the local model serves it with llama-swap ([llama-swap.md](llama-swap.md)), whose
`config.yaml` says which models there are and how each is loaded. Since 6 Dec that file can be written
from Logos: the PC's watcher (`infra/gpu-pc/logos-gpu-watch.ps1`) asks Logos every 10 seconds which
models to serve, writes `config.yaml` from the answer, and restarts llama-swap when the settings changed
or a restart was asked for. Nothing is typed on the PC to add a model, change a setting or restart.

## Setting it up (once)

1. Copy `infra/gpu-pc/logos-gpu-watch.ps1` to `C:\llama` on the PC and start it (its first lines say
   how; if an older copy runs already: `schtasks /End /TN "Logos GPU watch"`, then `/Run`).
2. On the Logos machine: `scripts/logos-models pc link http://<Logos address>:8091`. It prints one line;
   paste it into PowerShell on the PC. It writes `C:\llama\logos-link.json` with Logos's address and
   the PC's token, and the watcher picks it up within 10 seconds.
3. Give Logos the models (below). Until Logos holds at least one, the PC's own `config.yaml` is left
   alone; the first one written from Logos keeps a copy as `config.yaml.before-logos`.

## Using it

**On the Models page** (7 Dec; for whoever manages Logos): the **Model PC** card lists the models with their settings
in words and says whether the PC is there and has applied them ("Running with these settings", "A game is running on
the PC, so the model is off", "Not heard from since …"). Change, Copy and Remove on each model, Add a model (its file
pickers offer the `.gguf` files the PC reported), Restart the model server, and Link the PC (the line to paste is shown
once). Saving a change restarts the model server on the PC within about 10 seconds. Code: `gateway/ui/model-pc.js`,
screen check `tests/ui/checks/model_pc.mjs`.

The same from the command line:

```shell
scripts/logos-models pc                    # the models, and what the PC last reported
scripts/logos-models pc files              # the .gguf files the PC has
scripts/logos-models pc set qwen/new model='C:\models\New-Q4_K_M.gguf' mmproj='C:\models\mmproj-New.gguf' n_cpu_moe=25
scripts/logos-models pc copy qwen/new qwen/new-low thinking=low     # the same model, thinking low
scripts/logos-models pc set qwen/new window=65536                   # change one setting
scripts/logos-models pc remove qwen/new-low
scripts/logos-models pc restart            # restart llama-swap on the PC
```

A model's settings:

| Setting | Meaning | Default |
| --- | --- | --- |
| `model`, `mmproj` | the `.gguf` file, and the one that lets it see photos (optional) | |
| `window` | the context window (`-c`) | 135168 |
| `parallel` | replies at once, sharing the window (`--parallel`, `--kv-unified`) | 1 |
| `gpu_layers` | layers on the GPU (`-ngl`) | 99 |
| `n_cpu_moe` | for a mixture of experts: the experts of this many layers stay on the CPU; `none` for a dense model | none |
| `kv_cache` | `q8_0`, `q4_0` or `f16` (`-ctk`, `-ctv`) | q8_0 |
| `thinking` | `default` (the model's own), `off`, or `low`, `high`, `xhigh` for a model whose template takes a reasoning effort | default |

A change restarts llama-swap, so the loaded model is dropped and a reply in progress is lost: check
on the Models page that no agent is busy. While a game runs on the PC the new settings are written and
used when the model comes back. A model whose file is not on the PC is left out and the PC says so
(`scripts/logos-models pc` shows it).

The model an agent uses is still the agent's own setting (`model.default`, or
`scripts/logos-models local use <id>`): this page is only about what the PC offers.

## What Logos can do on the PC

Logos sends settings, never a command. The watcher builds llama-server's command line itself, from the
fields above only: numbers within fixed ranges, a thinking level and cache type from fixed lists, and
paths that are plain `.gguf` files existing on the PC. The program is always `llama-server.exe` beside the
watcher. So whoever controls Logos can choose which model the PC runs and how, and nothing else.

The PC calls Logos (`POST /api/v2/model-pc/sync`); nothing new listens on the PC. The call carries the
PC's own token, of which Logos keeps only the hash (`~/.config/logos/model-pc.json`, owner-only);
without it the path answers 404. The token crosses the home network unencrypted unless the address
given at linking is an https one. `scripts/logos-models pc link` again makes a new token and ends the old.

Code: `gateway/model_pc.py`. Tests: `tests/unit/test_model_pc.py` (the PowerShell side is not run in
the tests).
