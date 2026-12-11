# The model PC's settings, kept in Logos

The PC that runs the local model serves it with llama-swap ([llama-swap.md](llama-swap.md)), whose
`config.yaml` says which models there are and how each is loaded. Since 6 Dec that file can be written
from Logos: the PC's watcher (`infra/gpu-pc/logos-gpu-watch.ps1`) asks Logos every 10 seconds which
models to serve, writes `config.yaml` from the answer, and restarts llama-swap when the settings changed
or a restart was asked for. Nothing is typed on the PC to add a model, change a setting or restart.

## Setting it up (once)

One line pasted into PowerShell on the PC does all of it (7 Dec):

1. In Logos: **Models › Model PC › Set up the PC** (then **Get setup command**) (or `scripts/logos-models pc link http://<Logos address>:8091`).
   It shows the line once. The sheet asks **System**: Windows (below) or Linux (its own section, "A Linux computer").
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
huggingface.co, a project and file name it checks itself. A download pauses while a game runs (watcher 5, below):
the card says "Paused while <game> runs", and it goes on from where it stopped two minutes after the game closes.

**Finding another model** (11 Dec). The same sheet has **Find another**: a search of huggingface.co for projects
with GGUF files, the most downloaded first. Opening a project lists its model files, smallest first, each with its
compression level (Q4_K_M, IQ3_XXS…), its size, and how that compares with the largest model this PC runs now
(more than that may not fit, or run slowly). Download asks the PC for that file and, when the project has one,
its picture part (so the model sees photos). Logos reads the sizes from huggingface.co itself, never from the
page, and the model is added with the settings of the first model on the PC: change them after. A model split
over several files is listed and cannot be fetched yet. Only the words typed leave the house: no login, no
token (`gateway/model_browse.py`, `GET`/`POST /api/v2/models/pc/find`, for whoever manages Logos).

The two scripts are served at `/api/v2/model-pc/setup.ps1` and `/api/v2/model-pc/watch.ps1` (for Linux:
`/api/v2/model-pc/linux-setup.sh` and `/api/v2/model-pc/watch.py`) without a sign-in:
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
Version 5 (7 Dec) adds games by process name and pauses downloads during a game ("Games" below); a PC on
version 4 updates itself to it. Version 6 counts Riot's folder as a games folder; version 7 also reports which
running programs it counts as games (`running_games`, "Games" below).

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

## A Linux computer (11 Dec)

The same set-up for a computer that runs Linux: Ubuntu, Debian, Fedora or Arch with systemd, on a 64-bit
Intel/AMD or ARM processor. Two files do it, the counterparts of the two PowerShell ones:
`infra/gpu-pc/logos-linux-setup.sh` (the set-up) and `infra/gpu-pc/logos-gpu-watch.py` (the watcher: Python 3
with its standard library only, nothing to `pip install`).

1. In Logos: **Models › Model PC › Set up the PC**, choose **Linux** under **System**, then **Get setup command**
   (or `scripts/logos-models pc link http://<Logos address>:8091 linux`). The first-run set-up's "The AI computer"
   step has the same choice. The line is shown once:

   ```shell
   curl -fsSL 'http://<Logos address>:8091/api/v2/model-pc/linux-setup.sh' | bash -s -- --url 'http://<Logos address>:8091' --token '<token>'
   ```

2. On the computer, open a terminal **as the person who uses it, not as root** (the script refuses root), and
   paste it. The script:
   - downloads llama.cpp into `~/llama/llama.cpp` and llama-swap into `~/llama`, from their GitHub releases, and
     checks each download against the sha256 GitHub gives for it. Skipped when they are there already; `--update`
     at the end of the line fetches the newest;
   - fetches the watcher from Logos into `~/llama/logos-gpu-watch.py` and makes it a systemd service **of that
     account** (`~/.config/systemd/user/logos-gpu-watch.service`), enabled and started. It also tries
     `loginctl enable-linger`, so the service runs from the moment the computer starts, with nobody signed in;
     where the system wants a password for that, the summary gives the one line to run;
   - writes `~/llama/logos-link.json` (Logos's address and the computer's token), mode 600;
   - **only where a firewall is on** (ufw enabled, or firewalld running): lets the local network, and only it,
     reach the model server on port 8080. This is the one step that uses `sudo`, and the script says so before it
     does. With no firewall on, nothing is changed and `sudo` is never used.
   It is safe to run again, never touches `config.yaml` or the model files, installs nothing outside the home
   folder, and ends with a summary: what was installed and where, that it starts by itself, where the log is, how
   to stop and start it, and where programs that pause the model are added.

**Which llama.cpp build.** llama.cpp publishes Linux builds for CUDA 12 and 13 (with the CUDA libraries as a
second download, so no CUDA toolkit is installed), Vulkan, and CPU only. The script takes:

| The computer has | Build |
| --- | --- |
| an NVIDIA card whose driver answers (`nvidia-smi`), driver 580 or newer | CUDA 13 |
| the same with driver 525 to 579 (Intel/AMD processors only) | CUDA 12 |
| any other card (AMD, Intel), or an NVIDIA card with an older driver, and the Vulkan library (`libvulkan.so.1`) | Vulkan |
| no card, or no Vulkan library | CPU only |

When the releases hold no build of the kind chosen, or that build does not start on the computer, the next one
down is taken, and the summary says so under "To know", with what to install to do better. The builds are made
on Ubuntu and need a system no older than Ubuntu 22.04, Debian 12 or Fedora 36 (glibc 2.34, OpenSSL 3). llama.cpp
also publishes a ROCm build for AMD cards; the script uses Vulkan for those, which needs nothing installed beyond
the card's ordinary driver.

**Where things are** (all in `~/llama`; nothing elsewhere but the service file):

| | |
| --- | --- |
| `llama.cpp/`, `llama-swap` | the programs (`llama.cpp/logos-build.txt` says which build) |
| `models/` | the model files Logos asked for |
| `config.yaml` | llama-swap's settings, written by the watcher from Logos |
| `logos-link.json` | Logos's address and the token; delete it to unlink |
| `logos-gpu-watch.py`, `.previous` | the watcher, and the version before its last update |
| `logos-gpu-watch.log`, `llama-swap.log` | the watcher's log; the model server's own, since it last started |

**The service.** `systemctl --user status logos-gpu-watch` says whether it runs; `systemctl --user stop
logos-gpu-watch` stops it and the model with it; `start` starts both again; `systemctl --user disable --now
logos-gpu-watch` and deleting `~/llama` removes everything. The watcher never runs as root.

**How it differs from Windows.**

- **Paths.** Logos cannot know the home folder of whoever set the computer up, so the watcher says where its
  models folder is (`models_dir` in every call, such as `/home/alex/llama/models`). Logos takes it only as a
  plain, whole path (it starts with `/`; no quotes, `$`, backslash, `..`, `//` or control characters), and builds
  a finished download's paths from it and the catalogue's own file names. Until the watcher has named a folder,
  a finished download is not added. A model's path on a Linux computer must be such a path too: in one that
  starts with `/`, a backslash is refused.
- **Which system a PC is.** What its watcher says: a Linux watcher's version starts with `linux.` (`linux.1`).
  Before the watcher's first call, it is what was chosen when the line was asked for
  (`POST /api/v2/models/pc/link {url, os: "windows" | "linux"}`; not said: Windows). Asking for the line of the
  other system forgets what the PC before reported. The view (`GET /api/v2/models/pc`) says `os`.
- **Updating itself.** The answer to a Linux watcher names the version and sha256 of `logos-gpu-watch.py`, served
  at `/api/v2/model-pc/watch.py`. The watcher checks the file as the Windows one does (hash, that it is the
  watcher, the version, that Python reads it, and that it starts: it is run once with `--check`), keeps
  `logos-gpu-watch.py.previous`, and then becomes the new file in place: the same process, so the model server
  keeps running and no service is restarted. The same one try an hour.
- **Programs that pause the model.** By name only: there are no games folders. A name on **Pauses for** is
  compared, without regard to case, with the name of the program's file, the first word of its command line and
  the system's short name for it, with `.exe` left off, so a Windows game run by Proton or Wine is found by the
  name it has on Windows. **Games started by Steam** count without being listed: Steam runs every game under a
  small program (`reaper SteamLaunch AppId=…`), and while one is there the watcher counts the largest program under
  it that is not a known helper. The card says "found by the PC, started by Steam" for those. A name under
  **Never pauses for** is never counted. This rule was written from how Steam for Linux starts games and tried
  with a stand-in, not on a computer with Steam.
- **Running now** lists the largest programs of the account that have a window (those started in a desktop
  session), or on a computer with no desktop session the account's largest programs.
- **Downloads** are fetched by the watcher itself (Python's `urllib`, with a `Range` header to go on where the
  `.part` file ends), not by `curl`. They stop with the watcher and go on when it starts again.
- **The model server** is started only once there is a `config.yaml` (after the first model is added in Logos),
  and only the `llama-swap` and `llama-server` of `~/llama` are ever stopped: another one on the computer is left
  alone.

Tests: `tests/unit/test_linux_watcher.py` runs the watcher for real, as its own process with stand-ins for the two
programs, against the real `gateway.model_pc.sync` over HTTP: linking, a model applied to `config.yaml`, a download
paused for a named program and resumed with `Range`, a Steam game, Look now, a restart, and the update of itself
(also one with a wrong hash). `tests/unit/test_linux_setup.py` runs the set-up script in a temporary home with
stand-ins for `systemctl`, `sudo`, `curl` and the rest. Not tried on a computer with a graphics card: the
downloads from GitHub, llama.cpp starting, the real service, lingering and the firewall rules.

## Using it

**On the Models page** (7 Dec; for whoever manages Logos): the **Model PC** card is in three parts, each with its
buttons at the right of its own header row (on a phone they wrap under it):

- **The PC**: whether it is there and has applied the list ("Running with these settings", "A game is running on
  the PC, so the model is off", "Not heard from since …"), with **Restart the model server** and **Set up again**
  (**Set up the PC** before it is linked; the command to paste is shown once).
- **Models on the PC**: **Add a model** (its file pickers offer the `.gguf` files the PC reported) and **Download a
  model** in the header; Change, Copy and Remove on each model. Saving a change restarts the model server on the PC
  within about 10 seconds.
- **Games** (below).

Every button on the card is one height (44 px): the app-wide `.btn.ghost` has a `margin-top` for ghost buttons under
text, which set ghost and primary buttons apart in a row, so the card takes margins off its buttons (`.m-pc .btn`).
Code: `gateway/ui/model-pc.js`, screen check `tests/ui/checks/model_pc.mjs`.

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

## Games (watcher 5, 7 Dec)

The watcher stops the model while a game runs and starts it again two minutes (`$QuietFor`) after the last one
closed. A game is:

- a program run from a games folder (`$GameDirs` in the watcher: `steamapps\common`, `Epic Games`, `XboxGames`,
  `GOG Galaxy\Games`, `EA Games`, and since watcher version 6 `Riot Games` for Valorant and League of Legends), unless its name is a known launcher or helper (`$NotGames`, `$NotGameLike`);
- or a program whose **process name** is on the **Games** list kept in Logos (or in the watcher's own `$Extra`),
  wherever it is installed. A name given this way counts even if it looks like a helper;
- but never one whose name is on the **Never a game** list (or the watcher's `$NotGames`), even in a games folder.

The lists are kept in `~/.config/logos/model-pc.json` (`games`, `not_games`) and sent to the PC in every answer
as plain names; the watcher checks each name (letters, digits, space, `.`, `-`, `_`, at most 60) and compares
them without regard to case, as Windows does. A name is what Task Manager shows on its Details tab, with or
without `.exe` (Logos takes `.exe` off); at most 50 names per list, and a name is on one list only. Changing
the lists never restarts the model server. A watcher before version 5 ignores them (it updates itself first).

On the card, under **Pause the model** (8 Dec: was Games; a program that is not a game, such as a photo
editor that needs the graphics card, goes on the same list):

- **Pauses for**: one row per program, each with why it is there and one thing to do: the names added here
  ("added here", **Remove**), then the games the PC has counted that nobody typed (found by folder), each with when
  it was last seen ("Valorant-Win64-Shipping · found by the PC in a games folder · seen 2 h ago") and nothing to
  press: the PC pauses for it by itself, as it should. One that is not a game (a launcher) is typed in the field
  with **Never pause for it**. Logos remembers, in `model-pc-seen.json`, the last 20 games the PC
  named (`seen_games`: name, time, and `how`: `name` when it was on the games list then, else `folder`): the game
  it pauses for, sent on every call by any watcher, and from watcher 7 every running program it counts
  (`running_games`). Names only, each checked as above; never a path. A name from the watcher's own `$Extra` also
  shows as "found by the PC in a games folder".
- A name taken off the list is forgotten from what the PC reported, and for 15 minutes what the PC counts by that
  name is not kept: the PC still has the old list until its next call, and its next report would otherwise bring the
  name back as "in a games folder". A program really in a games folder is counted again after that.
- **Never pauses for**, a row each with **Remove**, when there is one; then one field to add a name to pause for or never to pause for.
- **Running now** · Seen … ago, with **Look now** at the right of that header: the process names of the largest
  programs with a window on the PC (by memory in use, at most 8). Each says what it is to the PC: "Pauses" (on the
  list), "Pauses · games folder" (counted by the PC: in `running_games`, the game it pauses for, or seen counted),
  "Never pauses", or **Pause for this**. Look now asks the PC (it answers within about 20 seconds); the card reads
  again every 3 seconds and draws the list anew when the answer is in.

The watcher sends running_now (and from version 7 running_games) every 5 minutes, and on the call after Look now;
names only: no paths, window titles or user names. Memory in use stands in for graphics memory, which Windows
PowerShell 5.1 has no reliable way to read per program.

From the command line:

```shell
scripts/logos-models pc games                  # both lists, the game running now, games counted by folder, and what the PC last saw running
scripts/logos-models pc games add javaw        # a game by process name (javaw.exe is the same)
scripts/logos-models pc games remove javaw
scripts/logos-models pc games never ExampleLauncher     # never a game; `allow` takes it off that list
scripts/logos-models pc games look             # ask the PC what runs now
```

**Downloads wait for a game.** While a game runs, and for the same two minutes after it, the watcher stops every
`curl.exe` it started for a download (those fetching into `C:\llama\models`) and starts none; the `.part` file
stays, so the download goes on from there afterwards (`curl -C -`). It stops them before it calls Logos, so they
also stay stopped while Logos cannot be reached. The PC reports such a download as `paused`, with the game it
waits for (`paused_for`), and the card says "Paused while <game> runs".

## Which model each agent uses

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
the tests; the Linux watcher and set-up script are: `tests/unit/test_linux_watcher.py`,
`tests/unit/test_linux_setup.py`).
