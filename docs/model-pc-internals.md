# The model PC: internals

For contributors. Setting a PC up and using it: [model-pc.md](model-pc.md).

Code: `gateway/model_pc.py` (the link, the list, the shelf, the routes), `gateway/model_fit.py` (the estimate, pure
and stdlib-only), `gateway/model_browse.py` (huggingface.co), `gateway/model_pc_watch.py` (the quiet-watcher
alert), `gateway/ui/model-pc.js`. On the PC: `infra/gpu-pc/logos-gpu-watch.ps1` and `logos-pc-setup.ps1`
(Windows), `logos-gpu-watch.py` and `logos-linux-setup.sh` (Linux).

## The watcher's call

The watcher calls `POST /api/v2/model-pc/sync` every 10 seconds with the PC's token. Logos keeps what it said in
`model-pc-seen.json` (its own file, so a call never writes over a change) and answers what the PC should run.
Everything the watcher says is cut and checked before it is kept (`_report`), and trusted for display only.

| The watcher sends | What |
| --- | --- |
| `watcher` | its version; a Linux watcher's starts with `linux.` |
| `applied`, `restart`, `running`, `error` | the `revision` it has applied, the restart count it has done, whether llama-swap runs |
| `files` | the `.gguf` files it has (path and size, at most 400) |
| `downloads` | per file: `got`, and `state` (`downloading`, `paused`, `done`, `no room`, `wrong size`, `refused`) |
| `game`, `paused_for` | the program it pauses for; the one its downloads wait for |
| `running_now`, `running_games` | every 5 minutes and after Look now: the largest programs with a window (at most 8), and which of them it counts as games |
| `hardware` | at start, hourly, after a download and when asked: what the machine has (below) |
| `models_dir` | Linux only: its models folder |
| `build` | the llama.cpp build it runs |
| `update_error`, `notice_error`, `task_error` | why it could not update itself, show a notice, or repair its task |

| Logos answers | What |
| --- | --- |
| `models`, `revision` | the list and its hash. A new revision rewrites `config.yaml` and restarts llama-swap |
| `restart` | a count: a higher one restarts llama-swap |
| `downloads` | the files wanted: project, file, exact size, and `as` (the name to keep it under) |
| `watcher` | the version and sha256 of the watcher file this Logos serves. Never script text |
| `games`, `not_games`, `look` | the two lists, and a count that asks for `running_now` on the next call |
| `need_hardware` | Logos has nothing on file: say it on the next call |
| `notify` | whether to show notices. Not part of `revision`, so changing it restarts nothing |

- **Which system a PC is** (`pc_os`): what its watcher's version says, and before its first call what was chosen
  when the line was asked for (`os`; not said: Windows). Asking for the other system's line forgets what the PC
  before reported.
- **Paths.** Windows downloads go to `C:\llama\models` (`DOWNLOAD_DIR`). On Linux Logos takes `models_dir` only as
  a plain, whole path (it starts with `/`; no quotes, `$`, backslash, `..`, `//` or control characters) and builds
  a finished download's paths from it. Until the watcher has named a folder, a finished download is not added.
- **Quiet.** The PC counts as quiet 45 s after its last call (`QUIET_AFTER`). `model_pc_watch` looks every minute
  and alerts after 300 s of silence (`SILENT_AFTER`) while the model server still answers. `load_hold` is what
  stops an agent's start from loading the model on top of a game, or behind a silent watcher.
- **Files.** `~/.config/logos/model-pc.json` (owner-only): the token's hash, `models`, `downloads`, `games`,
  `not_games`, `notify`, `first`, `os`, `found`. `model-pc-seen.json` beside it: the last report, `hardware` and
  `hardware_at`, and `seen_games` (the last 20 games the PC named: name, time, and `how`: `name` or `folder`).

### Routes

| Route | Who | What |
| --- | --- | --- |
| `POST /api/v2/model-pc/sync` | the PC's token (else 404) | the call above |
| `GET /api/v2/model-pc/status` | the PC's token (else 404) | `{heard, done, pc, watcher, model}`: plain sentences for the set-up scripts' summary. Read only. `done` once the watcher has called and Logos knows what the PC has; the scripts wait up to about 45 seconds for it, and print their summary anyway |
| `GET /api/v2/model-pc/setup.ps1`, `watch.ps1`, `linux-setup.sh`, `watch.py` | no sign-in | the files in `infra/gpu-pc/`, byte for byte |
| `GET`, `PUT /api/v2/models/pc` | admins | the view (`models`, `hardware`, `os`, `need`, `first`, `catalogue`, …); the whole list, refused with 409 when `revision` is stale |
| `POST /api/v2/models/pc/{action}` | admins | `link` (`{url, os, first}`), `unlink`, `restart`, `download`, `cancel-download`, `add-game`, `remove-game` (`{name, list}`), `look`, `notify` (`{on}`) |
| `GET`, `POST /api/v2/models/pc/find` | admins | browse and search huggingface.co (`?q=`, `?repo=`, `?browse=everyday\|photos\|small\|popular`, `?shelf=1`); ask for a found file |
| `POST /api/v2/models/pc/try` | admins | one question to the agents' model, through the guard |
| `GET /api/v2/models/pc/here` | admins | what the computer Logos is on has, and the model that would fit it ([below](#the-computer-logos-is-on)) |

## The watcher updating itself

- A watcher whose version differs from the one in the answer fetches the watcher file from the same Logos and
  checks it: the sha256 Logos named, that it is the watcher, that it says the version Logos named, and that it
  parses (PowerShell; on Linux, Python, and it is run once with `--check`).
- It keeps its own file as `.previous` and puts the new one in its place. Windows starts its scheduled task
  again through a small script it writes (`logos-gpu-restart.ps1`); a watcher holds a lock for as long as it
  runs, so there is never a second one. Linux becomes the new file in place: the same process, no service
  restarted. The model server is left running.
- A try that failed, or one for the same file, is not made again for an hour. The reason goes to Logos as
  `update_error`.
- Logos gives a watcher 300 s (`UPDATING_FOR`) before it counts as old. Versions before 4 cannot update
  themselves (`SELF_UPDATING_FROM`).
- **Why this gives Logos nothing new on the PC.** Logos already decides what the watcher is, by serving the file
  the set-up line installs. The hash ties the download (not signed in, possibly over plain `http://`) to the
  answer, which the PC asked for with its own token. Someone who alters the download changes its hash and it is
  refused; someone who can alter the answer already holds the token's traffic.

## What keeps the watcher running

- **Windows:** the task "Logos GPU watch" runs at log-on and every 5 minutes, with no time limit and parallel
  copies allowed; the lock keeps it to one watcher, and a copy that finds it alive stops without a log line. The
  watcher repairs a task that lacks these settings at start, and reports `task_error` when it may not (a task
  made from an administrator PowerShell). It starts through `conhost.exe --headless`, so no window opens.
- Every pass writes the time to `watch-alive.txt`. A copy that finds the lock held for 15 seconds and that file
  older than 3 minutes ends the stuck watcher and takes over.
- An error in one pass is logged ("pass failed: …", at most once a minute) and the loop goes on. WMI calls stop
  after 15 seconds; a pass over 30 seconds logs "slow pass".
- **Linux:** the service has `Restart=always`, and one failed pass is logged and skipped. Only the `llama-swap`
  and `llama-server` of `~/llama` are ever stopped, and the model server is started only once there is a
  `config.yaml`.

## Programs that pause the model

- **Windows constants**: `$QuietFor` (120 s), `$GameDirs` (`steamapps\common`, `Epic Games`, `XboxGames`,
  `GOG Galaxy\Games`, `EA Games`, `Riot Games`), `$NotGames` and `$NotGameLike` (launchers and helpers), `$Extra`
  (the watcher's own extra names). A name on Logos's list counts even if it looks like a helper; one on the
  never list is never counted, even in a games folder.
- **Linux**: a name is compared, without regard to case, with the program's file name, the first word of its
  command line and the system's short name for it. Steam runs every game under `reaper SteamLaunch AppId=…`;
  while one is there the watcher counts the largest program under it that is not a known helper, and the card
  says "found by the PC, started by Steam". **Running now** lists the account's largest programs that have a
  window, or on a computer with no desktop session its largest programs.
- **Running now** is ordered by memory in use, which stands in for graphics memory: Windows PowerShell 5.1 has
  no reliable way to read that per program.
- **Downloads** stop before the watcher calls Logos, so they stay stopped while Logos cannot be reached. Windows
  uses `curl.exe` (`-C -` to resume the `.part` file); Linux uses `urllib` with a `Range` header.
- **`seen_games`**: every game the PC names is remembered. A name taken off the list is not kept again for 15
  minutes (`UNLISTED_FOR`), because the PC still has the old list until its next call.
- **Notices.** A game that restarts within the two minutes gives no second notice. Each ends with where to
  change it: "Logos: Models > Pause the model". Windows: a toast sent as "Logos" (the id `Logos.ModelPC`, registered under `HKCU`), else a tray
  balloon; a watcher not on the signed-in desktop shows nothing and says so. Linux: `notify-send` on the desktop
  session's bus (`/run/user/<uid>/bus`).

## What the PC reports about itself

| Field | What | Windows reads it from | Linux reads it from |
| --- | --- | --- | --- |
| `gpus[].name` | the graphics card's name | `nvidia-smi`, else `Win32_VideoController` | `nvidia-smi`, else the maker by `/sys/class/drm/card*/device/vendor` |
| `gpus[].memory` | its memory, bytes | `nvidia-smi`, else the registry's `HardwareInformation.qwMemorySize` | `nvidia-smi`, else `mem_info_vram_total` |
| `gpus[].free` | free now, bytes (kept, not shown) | `nvidia-smi` only | `nvidia-smi`, else total less `mem_info_vram_used` |
| `memory` | system memory, bytes | `Win32_ComputerSystem.TotalPhysicalMemory` | `MemTotal` in `/proc/meminfo` |
| `disk_free` | free space where models are kept | the drive of `C:\llama` | `os.statvfs` of `~/llama/models` |
| `threads` | processor threads | `[Environment]::ProcessorCount` | `os.cpu_count()` |

- Checked by `model_fit.hardware`: at most four cards, names cut to 60 plain characters, each figure a whole
  number within bounds or "not known", any other field dropped.
- On Windows a card that is not NVIDIA's whose memory is not in the registry is listed as "graphics memory not
  known" (`AdapterRAM` stops at 4 GB, so it is never used). On Linux a card whose driver does not say its memory
  is not listed.
- Forgotten with the link and with every new set-up line (the line may be run on another computer).

## The computer Logos is on

`model_pc.host_hardware` reads the computer Logos itself runs on with the Linux watcher's own `hardware()`
(the file is loaded from `infra/gpu-pc`, so a linked computer and this one are read the same way), kept 60
seconds; the free disk is that of the home folder. `model_pc.here_view` rates the shelf for it as for a linked
PC and gives `{known, hardware, first, model}` at `GET /api/v2/models/pc/here` (for whoever manages Logos).

- `known` is false, and the pages say nothing, when Logos does not run on Linux, the memory could not be read,
  or the answer would hang on a graphics card whose memory is not known.
- It is only an offer made before linking: nothing is linked, downloaded or kept from it. A linked computer is
  judged by what its own watcher reports, on this computer or another.

## Does it fit

`model_fit.rate` (tests: `tests/unit/test_model_fit.py`). An estimate from sizes: nothing is measured on the PC
and no model is loaded to find out.

```
needed = model file + picture file + window + 1 GiB

window = tokens of the window x numbers kept per token x bits per number / 8
         bits per number: 16 (f16 cache), 8.5 (q8_0), 4.5 (q4_0)
1 GiB  = llama.cpp's working buffers and what the screen itself keeps of the card
```

- **Numbers kept per token** is layers × key/value heads × (key length + value length). For a shelf entry it is
  read from the file's own header (`kv`; at 40,960 a 135,168-token window at q8_0 costs 5.5 GiB). For a file found
  by searching it is taken as 65,536 (`KV_PER_TOKEN`).
- **The window** rated is the one Logos would give the model: the shelf entry's own, the model's own for one on
  the PC, and for a found file that of the first model on the PC (135,168 when there is none).
- **The memory that can be spared** is the system memory less the larger of 4 GiB and a fifth of it.
- The card's total memory counts, not what is free now. Two cards are not added up.

| Rating (`code`) | When |
| --- | --- |
| Fits the graphics card (`gpu`) | needed ≤ the memory of the largest card |
| Fits, partly on the processor: slower (`split`) | needed ≤ that + the memory that can be spared |
| Fits the card, with experts in memory (`split`, `well: true`) | the same, and the model is a mixture of experts |
| Fits on the processor: slow (`cpu`) | no graphics card, and needed ≤ the memory that can be spared |
| Too large (`large`) | more than that |
| Not known yet (`unknown`) | the PC has not said what it has, or not the figure the answer hangs on |

- **A mixture of experts** keeps its experts in system memory and the rest on the card, and runs close to its
  speed on the card alone; a dense model split the same way is far slower. Logos knows a model is one from its
  settings (`n_cpu_moe` set). A file found by searching is rated as a dense model.
- When the download plus 2 GiB (`DISK_RESERVE`) does not go on the free disk, the rating adds "no room on the
  PC's disk".
- Until the PC has said what it has, a file is compared with the largest model file the PC runs now (`like`,
  `larger`): "No larger than a model this PC runs now", or "3.0x the largest model this PC runs now: it may not
  fit".
- It does not know how full the card is with other programs, and for a mixture of experts it asks only that the
  card and the spare memory hold it between them, so on a small card with little memory the rating is generous.

## The shelf

`CATALOGUE` in `gateway/model_pc.py`: a few models for each size of graphics card (`TIERS`: 0, 8, 12, 16, 24 GB),
so a household finds one for the PC it has without knowing a name.

| Meant for | Model | File | Window |
| --- | --- | --- | --- |
| no graphics card | Qwen3.5 4B | `unsloth/Qwen3.5-4B-GGUF` Q4_K_M, 2.7 GB | 32,768 |
| 8 GB | Qwen3.5 4B, finer | the same project, Q6_K, 3.5 GB | 32,768 |
| 12 GB | Qwen3.5 9B | `unsloth/Qwen3.5-9B-GGUF` Q4_K_M, 5.7 GB | 65,536 |
| 16 GB | Qwen3.5 9B, finer | the same project, Q6_K, 7.5 GB | 65,536 |
| 16 GB, with experts in memory | Qwen3.6 35B A3B, smaller | `unsloth/Qwen3.6-35B-A3B-GGUF` UD-IQ3_XXS, 13 GB | 135,168 |
| 24 GB | Qwen3.8 27B | `unsloth/Qwen3.8-27B-GGUF` UD-Q4_K_M, 17 GB | 32,768 |
| 24 GB, with experts in memory | Qwen3.6 35B A3B | `unsloth/Qwen3.6-35B-A3B-GGUF` UD-Q4_K_M, 22 GB | 135,168 |
| 24 GB, with experts in memory | Qwen4 35B A3B | `lmstudio-community/Qwen4-35B-A3B-GGUF` Q4_K_M, 36 GB | 135,168 |

- All see photos (each has a picture part). All are of one family: the one the model profiles
  (`infra/model-profiles/`) have workarounds for.
- **The tier.** With its own window each entry fits a card of its tier whole, unless it says `partly` (a mixture
  of experts meant to keep experts in system memory). The entry for no graphics card fits 16 GB of system
  memory. `tests/unit/test_model_pc.py` checks every entry that way.
- **The order** (`shelf`): what fits the card and the mixtures of experts with experts in memory first, the
  largest first; then what runs partly on the processor, the least of it there first; what is too large, and what
  has too small a window, last. Until the PC has said what it has, the order is the file's.
- **The settings a download is added with** (`settings_for`):
  - a dense model rated "partly on the processor" gets as many of its layers on the card as have room there
    (`gpu_layers` = layers × the card's room after the window, the picture part and the 1 GiB, over the file's
    size);
  - a mixture of experts keeps the entry's `n_cpu_moe`; on a card that holds all of it, none of its experts stay
    on the processor; on a card under 15 GiB (`MOE_TUNED`) all of them do;
  - a found file gets the settings of the first model on the PC.
- **A model in several files** is `"model": {"parts": [{"file", "size"}, ...]}`, in order (`model_parts`,
  `model_size`). Each part is kept in the models folder under its own name without its folder. The model is added
  with the first part as its file; llama.cpp finds `-0000N-of-0000M.gguf` beside it. `group_parts` shows it once.
- **`TRIALS`** holds entries in the same form that can be asked for by id (`scripts/logos-models pc download
  <id>`) but are not on the shelf and never offered first.

### Adding an entry

1. Read `https://huggingface.co/api/models/<project>?blobs=true`: take the file name (with its folder, when it is
   in one) and `size` of the model file, and of its picture part (`mmproj-…`). Never type a size from the page:
   the watcher checks the download against it.
2. Read the file's header for `block_count`, `attention.head_count_kv`, `attention.key_length` and
   `attention.value_length` (llama.cpp's `gguf_dump.py` prints them): `kv` = layers × heads × (key + value),
   `layers` = `block_count` for a dense model.
3. Add the entry: `name`, a one-line `note`, `repo`, `model`, `mmproj`, `settings` (a `window` its card has room
   for; `n_cpu_moe` only for a mixture of experts), `tier`, `for` (`everyday`, `small`), `quant`, `kv`, `layers`.
   When the picture part is called just `mmproj-BF16.gguf`, give it `"as": "mmproj-<model>-BF16.gguf"`: two
   projects' picture parts must not be one file on the PC (a test checks no two entries share one).
4. Run `tests/unit/test_model_pc.py`: it says when the entry does not fit the tier it claims. Keep the shelf to
   about ten entries.

## The first model

- **At linking nothing is named.** The tick box goes with the link (`first: true`) and is kept as `first` in
  `model-pc.json`. Neither set-up script downloads a model file.
- **Waiting.** Until the PC's report comes, the view says `first: {state: "waiting"}` and the page "Waiting for
  the PC to say what it has…".
- **The offer** (`model_fit.first_offer`): of the shelf's entries the disk has room for and whose window is big
  enough, the first in the shelf's order for that PC. With the box ticked it is asked for in the answer to the
  very call that brought the report (`_first_download`); without, the page offers it ("<name> (<size>) fits this
  PC best.").
- **A PC that does not say.** 90 seconds (`FIRST_WAIT`) after its first call since the link, or at once when it
  reported without the figure the answer hangs on, the smallest entry is offered ("The PC has not said what it
  has. <name> (<size>) is the smallest."). Logos asks for nothing by itself then, even with the box ticked; if
  the report comes later and nothing was chosen, the ticked box still counts.
- **Nothing fits** (no card and 8 GB of memory): "No suggested model fits this PC."
- It ends when the PC has a model or one is asked for (`first: null`).

What each PC is offered first, with the shelf as it is (`tests/unit/test_model_pc.py` holds these):

| The PC has (card / memory) | First offer | How it runs |
| --- | --- | --- |
| no graphics card, 16 GB of memory or more | Qwen3.5 4B | on the processor |
| no graphics card, 8 GB of memory | none | |
| 8 GB / 16 GB, 12 GB / 16 GB | Qwen3.6 35B A3B, smaller (IQ3_XXS) | the card, with its experts in memory |
| 8 GB / 32 GB, 12 GB / 32 GB | Qwen3.6 35B A3B (Q4_K_M) | the card, with its experts in memory |
| 12 GB / 64 GB | Qwen4 35B A3B (Q4_K_M) | the card, with its experts in memory |
| 16 GB / 16 GB, 24 GB / 16 GB | Qwen3.6 35B A3B (Q4_K_M) | the card, with its experts in memory |
| 16 GB / 32 GB | Qwen4 35B A3B (Q4_K_M) | the card, with its experts in memory (just: 41.1 of 41.6 GiB) |
| 16 GB / 64 GB, 24 or 32 GB / 32 or 64 GB | Qwen4 35B A3B (Q4_K_M) | the card, with its experts in memory |
| 48 GB | Qwen4 35B A3B (Q4_K_M) | whole on the card, with its 135,168-token window |
| two cards | as for the larger one | cards are not added up |
| not said | Qwen3.5 4B, after 90 seconds | |

The shelf has no entry made for a 32 or 48 GB card: a finer file of the large mixtures of experts, or the 27B
with a longer window, would suit them better.

## The window the agents need

The household's agents carry a fixed prompt before any conversation
([models-page.md](models-page.md#fixed-prompt-size)). Logos works out from the largest of them the window they
need (`model_stats.household_need`, `model_fit.window_need`), and `GET /api/v2/models/pc` gives it as `need`.

- Each shelf entry and each model on the PC gets `window_mark`: `small` (under the least window), `tight` (under
  the comfortable one) or `ok`. The card says "66k tokens · too small" or "· tight", and a small entry's line
  says "Too small a window for these agents: they need 86k."
- The first model is one whose window is big enough; when none is, the offer says so (`first.small`). Shelf
  entries keep their catalogue window: they are marked, not raised.
- A file found on huggingface.co is rated and added with the window raised to the least window when that is
  more (`window`, `raised: true`).

## Finding models on huggingface.co

- **The lists.** For Everyday, Sees photos, Small and fast and Popular now, Logos asks for the projects of four
  accounts that publish models as their makers released them (`SOURCES` in `gateway/model_browse.py`: unsloth,
  lmstudio-community, bartowski, ggml-org), keeps those that chat and shows one entry a model. "Small" is up to 9
  billion parameters, by the size in the project's name. Each list is asked for with a 6-second wait and kept
  for an hour. The same fixed questions go from every Logos; no login, no token.
- **Search** is not narrowed to those accounts. Only the words typed leave the house.
- **Largest that fits**: the three largest shelf entries that fit the card whole or are mixtures of experts with
  experts in memory (or, when there is none, those that run partly on the processor).
- **A project's files** (`model_fit.recommend`): under "Recommended for this PC", of the files in one piece
  compressed to between 3 and 8 bits, the largest that fits the card, Q4_K_M when it fits, and the next one down;
  when none fits the card, Q4_K_M and the smallest that run partly on the processor; when the PC has not said
  what it has, Q4_K_M alone. The rest fold under "All the other files".
- Logos reads the sizes from huggingface.co itself, never from the page. At most 30 found models are kept
  (`MAX_FOUND`).

## Model cards

A model on the PC and a model on offer are the same card (`modelCard` in `gateway/ui/model-pc.js`, styles in
`gateway/ui/models.css`): the name, then these facts in this order. A fact that is missing keeps its place.

| Fact | Shows | When not known |
| --- | --- | --- |
| Fit | the rating above | "Not known yet" |
| Size | the model file and its picture part, GB | — |
| Window | tokens, as "135k" | — |
| Sees photos | Yes or No | — |
| Speed here | tokens a second, as the testing ground measured it on this PC | "Not measured" |
| Tests here | the share of this household's checks it passed, from the testing ground | "Not tested" |
| Downloads | of its project on huggingface.co | — |

Two models made from one file say what sets them apart under the name ("Thinking low"). On a phone a card takes
the row and the facts sit three across; on a computer the cards sit side by side.

## Tests

- `tests/unit/test_model_pc.py`: the link, the list, the shelf's tiers, the first-offer table, the PowerShell
  files as text (ASCII outside comments). The PowerShell side is not run.
- `tests/unit/test_model_fit.py`, `tests/unit/test_model_browse.py`, `tests/unit/test_model_pc_watch.py`,
  `tests/unit/test_model_pc_load_hold.py`.
- `tests/unit/test_linux_watcher.py` runs the Linux watcher for real, as its own process with stand-ins for the
  two programs, against the real `gateway.model_pc.sync` over HTTP: linking, a model applied to `config.yaml`, a
  download paused and resumed with `Range`, a Steam game, Look now, a restart, and the update of itself (also
  one with a wrong hash).
- `tests/unit/test_linux_setup.py` runs the set-up script in a temporary home with stand-ins for `systemctl`,
  `sudo`, `curl` and the rest.
- Screen checks: `tests/ui/checks/model_pc.mjs`, `model_cards.mjs`, `model_find.mjs`, `setup_model.mjs`.
