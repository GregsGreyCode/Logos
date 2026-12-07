# The model PC's settings, kept in Logos

The PC that runs the local model serves it with llama-swap ([llama-swap.md](llama-swap.md)), whose
`config.yaml` says which models there are and how each is loaded. Since 6 Dec that file can be written
from Logos: the PC's watcher (`infra/gpu-pc/logos-gpu-watch.ps1`) asks Logos every 10 seconds which
models to serve, writes `config.yaml` from the answer, and restarts llama-swap when the settings changed
or a restart was asked for. Nothing is typed on the PC to add a model, change a setting or restart.

## Setting it up (once)

One line pasted into PowerShell on the PC does all of it (7 Dec):

1. In Logos: **Models › Model PC › Set up the PC** (then **Get setup command**) (or `scripts/logos-models pc link http://<Logos address>:8091`).
   It shows the line once.
2. On the PC, open PowerShell **as administrator** (right-click Start, then Terminal (Admin) or Windows
   PowerShell (Admin)) and paste it. It fetches `infra/gpu-pc/logos-pc-setup.ps1` from your own Logos and
   runs it with Logos's address and the PC's token. That script:
   - downloads llama.cpp (CUDA 13 for an NVIDIA card with driver 580 or newer, CUDA 12 for an older driver,
     Vulkan for any other card) and llama-swap from their GitHub releases into `C:\llama`, unless they are
     there already (`-Update` at the end of the line fetches the newest);
   - fetches the watcher from Logos and makes it start when you sign in;
   - writes `C:\llama\logos-link.json` (Logos's address and the PC's token);
   - adds a Windows Firewall rule so the local network, and only it, reaches the model server on port 8080.
     This is the step that needs an administrator; in a PowerShell not opened as one, Windows asks at this
     point. The watcher itself never runs as administrator. Sign in as the person who uses the PC: the
     watcher starts when the account that ran the line signs in.
   It is safe to run again, and never touches `config.yaml` or the model files.
3. Put a model file (`.gguf`) on the PC and give Logos the model (below). Until Logos holds at least one, the
   PC's own `config.yaml` is left alone; the first one written from Logos keeps a copy as
   `config.yaml.before-logos`.

**Downloading a model** (7 Dec). Linking offers to download a model too, and **Download a model** on the card (or
`scripts/logos-models pc download <id>`) asks at any time. Logos holds a short catalogue (`CATALOGUE` in
`gateway/model_pc.py`: a project and file names on huggingface.co, each file's exact size, and the settings the
model is added with). The watcher fetches the files with `curl.exe` into `C:\\llama\\models`, hidden, and goes on
where it stopped after a restart or a lost connection; a file gets its name only when it has its full size. The
card shows how far it is, and why not when the disk has no room. When every file is there, Logos adds the model
with the catalogue's settings (they suit a 16 GB graphics card; change them after) and the PC serves it. A model
already on the list keeps its settings. Logos never sends an address: the watcher only fetches from
huggingface.co, a project and file name it checks itself. A download goes on while a game runs.

The two scripts are served at `/api/v2/model-pc/setup.ps1` and `/api/v2/model-pc/watch.ps1` without a sign-in:
they are the files in this repo and hold nothing of the household. The token is only in the pasted line. The
line is fetched over the address you give, so on plain `http://` anyone on the same network could alter it in
passing: use it on a network you trust, or give an `https://` address.

**Updating the watcher** (7 Dec, watcher version 4). After Logos is updated the PC's watcher updates itself, so
the setup command is not pasted again. Every answer to the watcher names the version of the watcher file this Logos
serves and that file's sha256. A watcher of another version fetches `/api/v2/model-pc/watch.ps1` from the same
Logos, checks that the file has that sha256, that it is the watcher, that it says the version Logos named and that
it reads as PowerShell, keeps its own file as `logos-gpu-watch.ps1.previous`, puts the new one in its place and
starts its scheduled task again (a small script it writes, `logos-gpu-restart.ps1`, waits for the old watcher to
stop and then runs the task; a watcher holds a lock for as long as it runs, so there is never a second one). The
model server is left running; if Windows stops it with the old watcher, the new one starts it within seconds
and the model loads again on the next message. A try that failed, or one for the same file, is not made again
for an hour, and the reason shows on the card. The card says "The PC's watcher is updating itself" meanwhile, and
"The PC's watcher is old: run the setup command again" when it has not after five minutes, could not, or is a
watcher before version 4 (those cannot update themselves: run the line once more on a PC set up before 7 Dec).

Why this gives Logos nothing new on the PC: Logos already decides what the watcher is, by serving the file the
setup command installs. The answer still carries settings and never script text; the only file that can arrive
is the one Logos serves, and the hash ties that download (not signed in, possibly over plain `http://`) to the
answer, which the PC asked for with its own token from its own Logos. Someone on the network who alters the
download changes its hash and it is refused; someone who can alter the answer itself already holds the token's
traffic, which is the case the `https://` advice above is for. To go back by hand: end the task
(`schtasks /End /TN "Logos GPU watch"`), copy `logos-gpu-watch.ps1.previous` over `logos-gpu-watch.ps1` and run
the task; while Logos serves another version the watcher updates again an hour after its last try.

Not tried on a PC that had nothing installed (7 Dec): the script was written without a Windows machine to run
it on; the same goes for the watcher updating itself. A PC set up by hand can still be linked with the `Set-Content` line `scripts/logos-models pc link` prints.

## Using it

**On the Models page** (7 Dec; for whoever manages Logos): the **Model PC** card lists the models with their settings
in words and says whether the PC is there and has applied them ("Running with these settings", "A game is running on
the PC, so the model is off", "Not heard from since …"). Change, Copy and Remove on each model, Add a model (its file
pickers offer the `.gguf` files the PC reported), Restart the model server, and Set up the PC (the command to paste is shown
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
watcher. So whoever controls Logos can choose which model the PC runs and how, and nothing else, short of
changing the watcher file Logos serves, which the setup command and the watcher's own update install
("Updating the watcher" above).

The PC calls Logos (`POST /api/v2/model-pc/sync`); nothing new listens on the PC. The call carries the
PC's own token, of which Logos keeps only the hash (`~/.config/logos/model-pc.json`, owner-only);
without it the path answers 404. The token crosses the home network unencrypted unless the address
given at linking is an https one. `scripts/logos-models pc link` again makes a new token and ends the old.

Code: `gateway/model_pc.py`. Tests: `tests/unit/test_model_pc.py` (the PowerShell side is not run in
the tests).
