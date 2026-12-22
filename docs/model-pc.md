# The model PC

The computer that runs the local model serves it with llama-swap ([llama-swap.md](llama-swap.md)). Once it is
linked to Logos, nothing is typed on it again: a small watcher on the PC asks Logos every 10 seconds which
models to serve, writes llama-swap's `config.yaml` from the answer, downloads the model files Logos asks for, and
stops the model while a game runs.

- This page is for whoever manages Logos: setting the PC up, choosing models, the settings, and what to do when
  something is wrong.
- How it works underneath (the fit estimate, the shelf of models, the watcher's call):
  [model-pc-internals.md](model-pc-internals.md).

## Set up on Windows

1. In Logos: **Models › Manage › Model PC › Set up the PC**, **System**: Windows, then **Get setup command**
   (or `scripts/logos-models pc link http://<Logos address>:8091`). The line is shown once.
2. On the PC, sign in as the person who uses it. Open PowerShell **as administrator** (right-click Start, then
   Terminal (Admin) or Windows PowerShell (Admin)) and paste the line. It fetches
   `infra/gpu-pc/logos-pc-setup.ps1` from your own Logos and runs it. That script:
   - downloads llama.cpp and llama-swap from their GitHub releases into `C:\llama`, unless they are there
     already (`-Update` at the end of the line fetches the newest). The build is CUDA 13 for an NVIDIA card with
     driver 580 or newer, CUDA 12 for an older driver, Vulkan for any other card;
   - fetches the watcher from Logos and makes it start when you sign in (the task "Logos GPU watch"). The
     watcher never runs as administrator;
   - writes `C:\llama\logos-link.json` (Logos's address and the PC's token);
   - adds a Windows Firewall rule ("Logos model server") so the local network, and only it, reaches the model
     server on port 8080. This is the step that needs an administrator.
3. It ends with a summary: what was installed and where, what this PC has, whether Logos has heard from the
   watcher, which model Logos chose, and the firewall.

It is safe to run again, and never touches `config.yaml` or the model files. Until Logos holds at least one
model, the PC's own `config.yaml` is left alone; the first one written from Logos keeps a copy as
`config.yaml.before-logos`.

## Set up on Linux

For Ubuntu, Debian, Fedora or Arch with systemd, on a 64-bit Intel/AMD or ARM processor. The builds need a system
no older than Ubuntu 22.04, Debian 12 or Fedora 36 (glibc 2.34, OpenSSL 3).

1. In Logos: **Set up the PC**, **System**: Linux, then **Get setup command** (or
   `scripts/logos-models pc link http://<Logos address>:8091 linux`). The line is shown once:

   ```shell
   curl -fsSL 'http://<Logos address>:8091/api/v2/model-pc/linux-setup.sh' | bash -s -- --url 'http://<Logos address>:8091' --token '<token>'
   ```

2. On the computer, open a terminal **as the person who uses it, not as root** (the script refuses root), and
   paste it. The script (`infra/gpu-pc/logos-linux-setup.sh`):
   - downloads llama.cpp into `~/llama/llama.cpp` and llama-swap into `~/llama` from their GitHub releases, and
     checks each download against the sha256 GitHub gives. Skipped when they are there already; `--update` at
     the end of the line fetches the newest;
   - fetches the watcher (`logos-gpu-watch.py`: Python 3, standard library only) and makes it a systemd service
     of that account (`~/.config/systemd/user/logos-gpu-watch.service`), enabled and started. It also tries
     `loginctl enable-linger`, so the service runs with nobody signed in; where the system wants a password for
     that, the summary gives the one line to run;
   - writes `~/llama/logos-link.json`, mode 600;
   - **only where a firewall is on** (ufw enabled, or firewalld running): lets the local network, and only it,
     reach port 8080. This is the one step that uses `sudo`, and the script says so first.

It is safe to run again, never touches `config.yaml` or the model files, and installs nothing outside the home
folder but the service file.

| The computer has | llama.cpp build |
| --- | --- |
| an NVIDIA card whose driver answers (`nvidia-smi`), driver 580 or newer | CUDA 13 |
| the same with driver 525 to 579 (Intel/AMD processors only) | CUDA 12 |
| any other card, or an NVIDIA card with an older driver, and the Vulkan library (`libvulkan.so.1`) | Vulkan |
| no card, or no Vulkan library | CPU only |

When the releases hold no build of the kind chosen, or it does not start, the next one down is taken and the
summary says so under "To know".

| In `~/llama` | |
| --- | --- |
| `llama.cpp/`, `llama-swap` | the programs (`llama.cpp/logos-build.txt` says which build) |
| `models/` | the model files Logos asked for |
| `config.yaml` | llama-swap's settings, written by the watcher |
| `logos-link.json` | Logos's address and the token; delete it to unlink |
| `logos-gpu-watch.py`, `.previous` | the watcher, and the version before its last update |
| `logos-gpu-watch.log`, `llama-swap.log` | the watcher's log; the model server's own |

`systemctl --user status logos-gpu-watch` says whether it runs; `stop` stops it and the model with it; `start`
starts both. `systemctl --user disable --now logos-gpu-watch` and deleting `~/llama` removes everything.

**Not tried on real hardware:** the Linux set-up and watcher run in the tests with stand-ins. The downloads from
GitHub, llama.cpp starting on a graphics card, lingering, the firewall rules and the Steam rule have not been
tried on such a computer. The PowerShell files are not run by the tests at all.

## Using it

**Models › Manage** (for whoever manages Logos) has the **Model PC** row, in three parts:

- **The PC**: whether it is there and has applied the list ("Running with these settings", "A game is running on
  the PC, so the model is off", "Not heard from since …"), one line of what the machine has, and **Restart the
  model server** and **Set up again**.
- **Models on the PC**: **Add a model** (its file pickers offer the `.gguf` files on the PC) and **Download a
  model**. Each model is a card of facts with **Change**, **Copy** and **Remove**, and its settings behind
  **Details**.
- **Pause the model** (below).

### The computer Logos is on

Before any computer is linked, the set-up's "The AI computer" step and the **Set up the PC** sheet say what the
computer Logos itself runs on has (graphics card and memory) and which suggested model would fit it, or that
none does. It is the same estimate as for a linked PC. Not said when Logos does not run on Linux or its
graphics card's memory cannot be read.

- **Use this computer** (the set-up step, when a model fits) makes the Linux set-up line, to paste into a
  terminal on that same computer.
- On any other computer, get the line as above. Either way, once the computer is linked, what its own watcher
  reports decides which model is offered.

### Choose and download a model

- **The first model.** Linking has one tick box, "Also download the model that fits this PC best". Logos waits
  for the watcher to say what the PC has (seconds after the set-up ends), then asks for the best fit, or offers
  it with a Download button when the box was not ticked. A PC that does not say within 90 seconds is offered
  the smallest model, and nothing is downloaded without a press.
- **Download a model** opens on **Suggested**: Logos's shelf, sorted for this PC. Other ways in: **Everyday**,
  **Sees photos**, **Small and fast**, **Largest that fits**, **Popular now** and **Search** (huggingface.co).
  Only the words typed into Search leave the house.
- **Each card says how it fits:** "Fits the graphics card", "Fits the card, with experts in memory", "Fits,
  partly on the processor: slower", "Fits on the processor: slow", "Too large" or "Not known yet"; and "too
  small" or "tight" when its window is under what your agents need. It is an estimate from sizes, not a
  measurement.
- **The download.** The watcher fetches the files from huggingface.co into `C:\llama\models` (Linux:
  `~/llama/models`) and goes on where it stopped after a restart or a lost connection. The card shows how far it
  is, and why not when the disk has no room. When every file is there with its exact size, Logos adds the model
  with the shelf's settings and the PC serves it. A model already on the list keeps its settings.
- **A model in several files** from the shelf is fetched part by part and shown once ("(2 parts)"). One found by
  searching cannot be fetched yet.
- **Downloads wait for a game**: "Paused while <game> runs", and on from where they stopped two minutes after.
- **Try it.** The set-up's "The AI computer" step asks the agents' model one question ("Say hello to this
  household in one short sentence.") and shows the answer, the seconds and the speed
  (`POST /api/v2/models/pc/try`, for whoever manages Logos; 503 with a `message` when no model answers).

### From the command line

```shell
scripts/logos-models pc                    # the models, and what the PC last reported
scripts/logos-models pc files              # the .gguf files the PC has
scripts/logos-models pc download           # the models the PC can be asked to download
scripts/logos-models pc download <id>      # ask for one
scripts/logos-models pc download-stop <id> # stop asking (what was fetched stays on the PC)
scripts/logos-models pc set qwen/new model='C:\models\New-Q4_K_M.gguf' mmproj='C:\models\mmproj-New.gguf' n_cpu_moe=25
scripts/logos-models pc copy qwen/new qwen/new-low thinking=low     # the same model, thinking low
scripts/logos-models pc set qwen/new window=65536                   # change one setting
scripts/logos-models pc remove qwen/new-low    # off the list (its files stay)
scripts/logos-models pc restart                # restart llama-swap on the PC
scripts/logos-models pc notify [on|off]        # the notice on the PC
scripts/logos-models pc link <Logos address> [linux]   # a new set-up line, and a new token
```

### Which model each agent uses

That is the agent's own setting (`model.default`, or `scripts/logos-models local use <id>`,
[model-gateway.md](model-gateway.md#the-local-model-server)). This page is only about what the PC offers.

## A model's settings

| Setting | Meaning | Default |
| --- | --- | --- |
| `model`, `mmproj` | the `.gguf` file, and the one that lets it see photos (optional) | |
| `window` | the context window (`-c`) | 135168 |
| `parallel` | replies at once, sharing the window (`--parallel`, `--kv-unified`) | 1 |
| `gpu_layers` | layers on the GPU (`-ngl`) | 99 |
| `n_cpu_moe` | for a mixture of experts: the experts of this many layers stay on the CPU; `none` for a dense model | none |
| `kv_cache` | `q8_0`, `q4_0` or `f16` (`-ctk`, `-ctv`) | q8_0 |
| `thinking` | `default` (the model's own), `off`, or `low`, `high`, `xhigh` for a model whose template takes a reasoning effort | default |

- **A change restarts llama-swap** on the PC within about 10 seconds, so the loaded model is dropped and a reply
  in progress is lost: check on the Models page that no agent is busy.
- While a game runs on the PC the new settings are written and used when the model comes back.
- A model whose file is not on the PC is left out and the PC says so (`scripts/logos-models pc` shows it).
- **The PC's thinking level wins over the agent's ask.** hermes asks for a level on every request. For a model
  set to anything but `default` the model guard sends the PC's level instead (`none` for `off`); a request
  asking for no thinking keeps that. A model at `default` gets what the agent asks, made a level it takes.
- After changing `window` or `parallel`, start the agents again so they take the new context
  ([llama-swap.md](llama-swap.md#how-logos-reads-the-window-and-slots)).
- **A change counts in the testing ground.** Each test night records how every model it ran was set here (these
  settings and the file names, `model_pc.config_facts`), and runs of nights where a model was set another way are
  never pooled together ([model-testing-ground.md](model-testing-ground.md#how-each-model-was-set-on-the-pc)).
- **Model improvement may try a candidate's setting** (off unless switched on, and only after the owner's Approve):
  during a test night the candidate's line here is changed for one run and put back after; kept only when it helped.
  The agents' own model is never changed by it ([model-improvement.md](model-improvement.md#a-candidates-settings-on-the-pc)).

## Pause for programs and games

The watcher stops the model while a game runs and starts it again two minutes after the last one closed. A
program that is not a game but needs the graphics card (a photo editor) goes on the same list.

- **Windows** counts a program run from a games folder (Steam, Epic, Xbox, GOG, EA, Riot) unless it is a known
  launcher or helper, and any program whose process name is on the list.
- **Linux** has no games folders. It counts names on the list (a Windows game run by Proton or Wine is found by
  the name it has on Windows, `.exe` left off) and games started by Steam, without their being listed.
- A name is what Task Manager shows on its Details tab, with or without `.exe`: letters, digits, space, `.`, `-`,
  `_`, at most 60 characters, at most 50 names a list. Changing the lists never restarts the model server.

On the card, under **Pause the model**:

- **Pauses for**: the names added here ("added here", **Remove**), then the games the PC counted by itself, each
  with when it was last seen ("Valorant-Win64-Shipping · found by the PC in a games folder · seen 2 h ago").
- **Never pauses for**: for a launcher the PC takes for a game. Type its name and pick **Never pause for it**.
- A name taken off the list is not counted again for 15 minutes; a program really in a games folder is counted
  again after that.
- **Running now**, with **Look now**: the largest programs with a window on the PC (at most 8). Each says
  "Pauses", "Pauses · games folder", "Never pauses", or offers **Pause for this**. The PC answers within about
  20 seconds. Names only: no paths, window titles or user names.
- **Show a notice on the PC** (on by default): "The model is paused" when a game starts and the model was
  running, "The model is back" when it starts again after such a stop. A restart asked for in Logos is never
  announced. On Windows the notices also have their own switch: Settings > System > Notifications > Logos. On
  Linux they need `notify-send`.

```shell
scripts/logos-models pc games                  # both lists, the game running now, games counted by folder, what the PC last saw
scripts/logos-models pc games add javaw        # a game by process name (javaw.exe is the same)
scripts/logos-models pc games remove javaw
scripts/logos-models pc games never ExampleLauncher     # never a game; `allow` takes it off that list
scripts/logos-models pc games look             # ask the PC what runs now
```

## What Logos can do on the PC

- **Logos sends settings, never a command.** The watcher builds llama-server's command line itself, from the
  settings above only: numbers within fixed ranges, a thinking level and cache type from fixed lists, and paths
  that are plain `.gguf` files existing on the PC. The program is always the `llama-server` beside the watcher.
- **Downloads** come only from huggingface.co: Logos sends a project and file name, never an address, and the
  watcher checks both.
- **The PC calls Logos** (`POST /api/v2/model-pc/sync`); nothing new listens on the PC. The call carries the PC's
  own token, of which Logos keeps only the hash (`~/.config/logos/model-pc.json`, owner-only). Without it the
  path answers 404. `scripts/logos-models pc link` again makes a new token and ends the old.
- **The watcher updates itself** from the Logos it is linked to, and only to the file whose sha256 Logos named
  in its answer. So whoever controls Logos can choose which model the PC runs and how, and which watcher file
  the PC runs: nothing else.
- **The network.** The set-up scripts and the watcher file are served without a sign-in: they are the files in
  this repo and hold nothing of the household. The token is only in the pasted line. On plain `http://` the token
  crosses the home network unencrypted and someone on that network could alter the line in passing: use it on a
  network you trust, or give an `https://` address.
- **What the PC tells Logos**: names and sizes only (its graphics cards, memory, free disk, the `.gguf` files,
  process names). No serial numbers, no account, nothing of the network.

## Troubleshooting

| What you see | What it means, and what to do |
| --- | --- |
| "Not heard from since …" on the card; `logos-models pc` says QUIET | the watcher has stopped calling. Windows: sign in on the PC, or run the task "Logos GPU watch"; the log is `C:\llama\gpu-watch.log`. Linux: `systemctl --user status logos-gpu-watch`; the log is `~/llama/logos-gpu-watch.log` |
| A phone alert: "The model PC's watcher has stopped reporting. Games will not pause the model until it runs again." | silent for more than 5 minutes while the model server still answers. Sent once per silence to whoever manages the models, and "The model PC's watcher is reporting again." after. A PC that is switched off says nothing. Settings › Notifications › "Model PC watcher" makes it quiet |
| `model not loaded: a game (<name>) is running on the model PC`, or `... watcher has not reported for <n> min, so a game could be running` | starting an agent (a deploy, `scripts/logos-agent up`) does not load the model on top of a game. The agents start anyway and the model loads later. `scripts/logos-models local load --anyway` (or `local use <id> --anyway`) loads regardless |
| "The PC's watcher is updating itself" | after Logos is updated the watcher fetches its new version by itself. Nothing to do |
| "The PC's watcher is old: run the setup command again" | it has not updated after five minutes, or could not. **Set up again** gives a new line. The card says why |
| "The PC's watcher cannot fix its own task: run the setup line again in a PowerShell that is not administrator." | Windows: the scheduled task was made in a way the watcher may not change |
| "The PC could not show its last notice: ..." | the notice failed. The model is not affected |
| A download says "the PC's disk has no room for it", "the file is not the size expected" or "the PC refused it" | free disk space on the PC; a file of another size is left on the PC for a person to look at; a refusal usually means the watcher is older than this Logos |
| The model does not come back after a game | it waits two minutes after the last counted program closed. **Running now** shows what the PC counts |

- **Back to the watcher before an update, by hand.** Windows: `schtasks /End /TN "Logos GPU watch"`, copy
  `logos-gpu-watch.ps1.previous` over `logos-gpu-watch.ps1` and run the task. The Linux watcher keeps
  `logos-gpu-watch.py.previous` the same way. While Logos serves another version the watcher updates again an
  hour after its last try.
- **A PC set up by hand** can be linked with the `Set-Content` line `scripts/logos-models pc link` prints
  ([llama-swap.md](llama-swap.md#by-hand-without-linking-a-pc)).
