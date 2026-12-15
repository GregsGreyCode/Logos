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
   It ends with a summary: what was installed and where, what this PC has, whether Logos has heard from the
   watcher, which model Logos chose, and the firewall. It waits up to about 45 seconds for the watcher's first
   call to ask Logos for those words (`GET /api/v2/model-pc/status`, below); if Logos does not answer, the summary
   still prints, with what Windows itself says.
3. Put a model file (`.gguf`) on the PC and give Logos the model (below). Until Logos holds at least one, the
   PC's own `config.yaml` is left alone; the first one written from Logos keeps a copy as
   `config.yaml.before-logos`.

**Downloading a model** (7 Dec). Linking offers to download a model too, and **Download a model** on the card (or
`scripts/logos-models pc download <id>`) asks at any time. Logos holds a short shelf of models ("The shelf" below:
a project and file names on huggingface.co, each file's exact size, and the settings the model is added with).
The watcher fetches the files with `curl.exe` into `C:\\llama\\models`, hidden, and goes on
where it stopped after a restart or a lost connection; a file gets its name only when it has its full size. The
card shows how far it is, and why not when the disk has no room. When every file is there, Logos adds the model
with the shelf's settings (change them after) and the PC serves it. A model
already on the list keeps its settings. Logos never sends an address: the watcher only fetches from
huggingface.co, a project and file name it checks itself. A download pauses while a game runs (watcher 5, below):
the card says "Paused while <game> runs", and it goes on from where it stopped two minutes after the game closes.

**A model in several files** (14 Dec, watcher 12 / linux.5). Some models come split, as Unsloth's Qwen4 does
(`UD-IQ3_XXS/Qwen4-35B-A3B-UD-IQ3_XXS-00001-of-00002.gguf` and `...-00002-of-00002.gguf`, in a folder of the
project). The entry's `model` is then `{"parts": [{"file", "size"}, ...]}`, in order (`model_parts`, `model_size`
in `gateway/model_pc.py`). The PC is asked for every part like any other file; the watcher fetches each from its
folder on huggingface.co and keeps it in the models folder under its own name without the folder, so the parts are
side by side. The card's progress is of all the parts (and the picture part) together. A file counts as there only
when it has the size the entry gives: one of another size is "wrong size", on the PC and in Logos, and the model is
added only when every part is whole. It is added with the first part as its model file; llama-server is given that
one and loads the rest itself (llama.cpp finds `-0000N-of-0000M.gguf` beside it). The free space is counted for all
the downloads at once. The PC's file list (`scripts/logos-models pc files`, the Models page's file picker, the size
of a model on the list) shows a split model once, by its first part, with the size of all its parts and how many
there are ("(2 parts)", "(3 parts, 1 missing)"). A watcher before 12 / linux.5 skips a file in a folder and updates
itself first.

## Choosing a model (11 Dec)

The owner, of the first download sheet: "A search is not good enough", "the text under the model name is so rough
to read. It would be better as top trumps cards", and "how would others with different setups choose correct
models. Do we have to test what the pc has in the script?" The answer to the last is that the watcher reads what
the machine has and Logos works out from sizes what fits: nothing is measured on the PC and no model is loaded to
find out.

### What the PC reports

Watcher 8 (Windows) and linux.2 send, in the call they already make, a `hardware` field: when they start, once an
hour after that, after a download finished (the free space changed), and on the next call when Logos answers
`need_hardware: true` (it has nothing on file: a new link, or a watcher that was older when it started).

| Field | What | Windows reads it from | Linux reads it from |
| --- | --- | --- | --- |
| `gpus[].name` | the graphics card's name | `nvidia-smi`, else `Win32_VideoController` | `nvidia-smi`, else the maker by `/sys/class/drm/card*/device/vendor` ("AMD graphics card") |
| `gpus[].memory` | its memory, bytes | `nvidia-smi`, else the registry's `HardwareInformation.qwMemorySize` for that driver | `nvidia-smi`, else `/sys/class/drm/card*/device/mem_info_vram_total` |
| `gpus[].free` | free now, bytes (kept, not shown) | `nvidia-smi` only | `nvidia-smi`, else total less `mem_info_vram_used` |
| `memory` | system memory, bytes | `Win32_ComputerSystem.TotalPhysicalMemory` | `MemTotal` in `/proc/meminfo` |
| `disk_free` | free space where models are kept, bytes | the drive of `C:\llama` | `os.statvfs` of `~/llama/models` |
| `threads` | processor threads | `[Environment]::ProcessorCount` | `os.cpu_count()` |

On Windows a card that is not NVIDIA's is listed by name even when its memory is not in the registry: the card
then says "graphics memory not known" (`Win32_VideoController`'s own `AdapterRAM` stops at 4 GB, so it is never
used). `nvidia-smi.exe` is looked for only where NVIDIA's driver puts it, and run with fixed arguments. On Linux a
card whose driver does not say its memory (Intel's built-in graphics) is not listed. Names and sizes only: no
serial numbers, no account, nothing of the network.

Logos checks it as everything else the watcher says (`gateway/model_fit.py` `hardware`, called from `_report`):
at most four cards, names cut to 60 plain characters, each figure a whole number within bounds or "not known",
any other field dropped. It is kept in `model-pc-seen.json` with when it was said (`hardware_at`), forgotten with
the link and with every new set-up command (11 Dec: the command may be run on another computer), shown in the view (`GET /api/v2/models/pc` → `hardware`) and on the Model PC card as one line: "NVIDIA
GeForce RTX 4060 Ti · 16 GB graphics memory · 64 GB memory · 412 GB free · 24 threads".

### Does it fit

`gateway/model_fit.py` `rate` (pure, `tests/unit/test_model_fit.py`). An estimate from sizes:

```
needed = model file + picture file + window + 1 GiB

window = tokens of the window x numbers kept per token x bits per number / 8
         bits per number: 16 (f16 cache), 8.5 (q8_0), 4.5 (q4_0)
1 GiB  = llama.cpp's working buffers and what the screen itself keeps of the card
```

"Numbers kept per token" is layers × key/value heads × (key length + value length) of the model. For the models
on the shelf it is read from the file's own header (`kv` in the shelf entry; 40,960 for Qwen3.6 35B A3B, so a
135,168-token window at q8_0 costs 5.5 GiB); for a file found by searching Logos has not read the header and
takes 65,536, which is right for the 4B to 9B models on the shelf, high for the mixtures of experts and low for a
large dense model. The window is the one Logos would give the model: the shelf entry's own, the model's own for
one already on the PC, and for a found file that of the first model on the PC (135,168 when there is none).

| Rating | When |
| --- | --- |
| Fits the graphics card | needed ≤ the memory of the largest card |
| Fits, partly on the processor: slower | needed ≤ that + the system memory that can be spared |
| Fits the card, with experts in memory | the same, and the model is a mixture of experts (11 Dec) |
| Fits on the processor: slow | the PC has no graphics card, and needed ≤ the memory that can be spared |
| Too large | more than that |
| Not known yet | the PC has not said what it has, or not the figure the answer hangs on |

The memory that can be spared is the system memory less the larger of 4 GiB and a fifth of it (11 Dec, the owner:
a model can use 75 to 80% of his PC's memory; a quarter was kept back before). The card's total
memory counts, not what is free now (the model loaded now is what fills it). Two cards are not added up. When the
free disk space is known and the download plus 2 GiB does not go on it, the rating also says "no room on the
PC's disk". Until the PC has said what it has, a file is compared with the largest model file the PC runs now,
as before 11 Dec: "No larger than a model this PC runs now", or "3.0x the largest model this PC runs now: it may
not fit".

**A mixture of experts** (11 Dec, the owner: his PC runs a 35B one on a 16 GB card, at 24 tokens a second, with
its experts in its 64 GB of memory). Such a model keeps its experts in system memory and the rest on the card, and
runs close to its speed on the card alone; a dense model split the same way crawls. So one rated "partly on the
processor" is said as "Fits the card, with experts in memory", shown in the same tone as what fits the card,
and counted with what fits the card wherever models are put in order (the fit keeps `code: "split"` and gains
`well: true`). Logos knows a model is one from its settings: a shelf entry, or a model on the PC, whose
**Experts kept on the CPU** (`n_cpu_moe`) is set. For a file found by searching it does not know, and rates it as
a dense model. Nothing more is asked than that the card and the memory that can be spared hold it between them:
not how much of it the card takes, so on a small card with little memory the rating is generous.

What it is not: a measurement. It does not know how full the card is with other programs, and for a file found
by searching it does not know the model's real figures. It was checked against one real set-up: a 21 GB
mixture of experts with a 135,168-token window on a 16 GB card comes out as over the card, needing about 28 GiB,
which is how that PC runs it (the experts of 25 of its 40 layers in memory).

### The shelf

`CATALOGUE` in `gateway/model_pc.py`: a few models for each size of graphics card, so that a household finds one
for the PC it has without knowing a name. Each was read from huggingface.co on 11 Dec 2026
(`https://huggingface.co/api/models/<project>?blobs=true` for the file names and exact sizes; the first megabytes
of the model file for `kv` and `layers`).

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

All of one family, because that is the family this project has run and has workarounds for
(the model profiles, `infra/model-profiles/`); only Qwen3.6 35B A3B and Qwen4 35B A3B have been run by a household with
Logos. All see photos (each has a picture part).

**How it is chosen.** With its own window each entry fits a card of its size whole, with the formula above,
unless it says `partly` (a mixture of experts meant to keep experts in system memory, rated as fitting well
there); the entry for no graphics card fits 16 GB of system memory. `tests/unit/test_model_pc.py` checks every
entry that way, so one that no longer fits its tier fails the tests. "Meant for" is what the entry was made for,
not the only PC it is offered to: since 11 Dec a mixture of experts comes first on any PC whose card and memory
hold it between them (the table under "The first model"). The windows are smaller on the smaller cards because the window is what
a small card has no room for.

**How it is shown.** `shelf()` rates every entry for this PC and sorts: what fits the graphics card, and the mixtures of
experts that run with their experts in memory, first, the largest (so the most able) of them first; then what
runs partly on the processor, the least of it there first; what is
too large last, marked. Until the PC has said what it has, the order is the one in the file.

**A dense model on a smaller card.** When a downloaded shelf model is rated "partly on the processor" and is not a
mixture of experts, it is added with as many of its layers on the card as have room there
(`settings_for`: `gpu_layers` = layers × the card's room after the window, the picture part and the 1 GiB, over
the file's size), so it is loaded that way and does not overflow the card. A mixture of experts keeps the
entry's own `n_cpu_moe` whatever the card (it is not worked out from the card's size, so on a card smaller than
the one the entry was made for, check **Experts kept on the CPU** after the download), except on a card that has room for all of it (11 Dec: Qwen3.6 35B A3B on 32 GB, Qwen4
35B A3B on 48 GB), where it is added with none of its experts on the processor; a found file keeps the settings of the first model on the PC: change those by hand.

**To add one:**

1. Find the project on huggingface.co and read `https://huggingface.co/api/models/<project>?blobs=true`: take the
   file name (with its folder, when it is in one) and `size` of the model file, and of its picture part
   (`mmproj-…`) when it has one. A model in several files ("-00001-of-0000N") is `"model": {"parts": [...]}`, every
   part with its own name and size, in order. Never type a size from the page: the watcher checks the download
   against it.
2. Read the file's header for `block_count`, `attention.head_count_kv`, `attention.key_length` and
   `attention.value_length` (the first megabytes of the file; llama.cpp's `gguf_dump.py` prints them):
   `kv` = layers × heads × (key + value), `layers` = `block_count` for a dense model.
3. Add the entry to `CATALOGUE`: `name`, a one-line `note`, `repo`, `model`, `mmproj`, `settings` (a `window` its
   card has room for; `n_cpu_moe` only for a mixture of experts), `tier` (0, 8, 12, 16 or 24), `for`
   (`everyday`, `small`), `quant`, `kv`, `layers`. When the picture part is called just `mmproj-BF16.gguf`, as
   most are, give it `"as": "mmproj-<model>-BF16.gguf"`: two projects' picture parts must not be one file on the
   PC (watchers 8 and linux.2 keep the file under that name; `tests` check no two entries share one).
4. Run `tests/unit/test_model_pc.py`: it says when the entry does not fit the tier it claims. Keep the shelf to
   about ten entries: it is what a household reads first.

**Candidates on trial (14 Dec).** `TRIALS` in `gateway/model_pc.py` holds entries in the same form for the testing
ground: `scripts/logos-models pc download <id>` asks the PC for one and it is added with its settings, but it is not
on the shelf and never the first model offered. The first: `qwen/qwen4-35b-a3b-iq3`, `bartowski/Qwen4-35B-A3B-GGUF`
IQ3_XXS (28 GB, of which an 11 GB table that stays in memory), with the experts of 14 layers on the CPU on a 16 GB
card. The second (14 Dec): `qwen/qwen4-35b-a3b-ud-iq3`, `unsloth/Qwen4-35B-A3B-GGUF` UD-IQ3_XXS in two files (17.2 GB,
and 11.5 GB that is the per_layer_token_embd table alone), with the experts of 18 layers on the CPU: Unsloth's
experts are smaller in the first 24 layers than after, so 18 leave about the same on the card (10.4 GiB of weights)
as bartowski's 14. Its chat template is Unsloth's own, not the one of the two files above.

### The first model (11 Dec)

The owner: other households have smaller and better cards than his, so the first model of a newly linked PC is
the one for that PC. Before, "Also download …" named the first entry of the list, the 36 GB one, because at
linking Logos does not yet know the machine.

- **At linking nothing is named or asked for.** The set-up sheet and the set-up's "The AI computer" step have one
  tick box, "Also download the model that fits this PC best" (ticked). It goes with the link
  (`POST /api/v2/models/pc/link {…, first: true}`) and is kept as `first` in `model-pc.json`. Neither set-up
  script downloads a model file: the watcher fetches what Logos asks for.
- **Logos waits for what the PC has.** It comes with the watcher's first call, seconds after the set-up ends.
  Meanwhile the view says `first: {state: "waiting"}` and the page "Waiting for the PC to say what it has…". A new
  set-up command forgets what the machine before had, so the wait is for this computer.
- **Then the best fit.** `model_fit.first_offer`: of the shelf's entries the PC's disk has room for, the first in
  the shelf's own order for that PC (what fits the card whole or is a mixture of experts with its experts in
  memory, the largest first; else the least on the processor). With the box ticked it is asked for in the answer to the very call that brought the report
  (`_first_download`); without, the page offers it with a Download button ("Qwen3.6 35B A3B (21.5 GB) fits this
  PC best."). The others are under **Download a model**, as before.
- **A PC that does not say.** 90 seconds (`model_fit.FIRST_WAIT`) after its first call since the link, or at once
  when it reported without the figure the answer hangs on (a card whose memory is not known), the page says "The
  PC has not said what it has. Qwen3.5 4B (3.2 GB) is the smallest." and offers that one with Download. Logos
  asks for nothing by itself then, even with the box ticked: the person chooses. If the report comes later and
  nothing was chosen, the ticked box still counts.
- **Nothing fits** (no card and 8 GB of memory): "No suggested model fits this PC."; nothing is asked for.
- It ends when the PC has a model or one is asked for (`first: null` in the view). **Download a model** itself is
  unchanged: until the PC has said what it has, its list keeps the order of the file.

What each PC is offered first, with the shelf as it is (`tests/unit/test_model_pc.py` holds these):

| The PC has (card / memory) | First offer | How it runs |
| --- | --- | --- |
| no graphics card, 16 GB of memory or more | Qwen3.5 4B | on the processor |
| no graphics card, 8 GB of memory | none | |
| 8 GB / 16 GB | Qwen3.6 35B A3B, smaller (IQ3_XXS) | the card, with its experts in memory |
| 8 GB / 32 GB | Qwen3.6 35B A3B (Q4_K_M) | the card, with its experts in memory |
| 12 GB / 16 GB | Qwen3.6 35B A3B, smaller (IQ3_XXS) | the card, with its experts in memory |
| 12 GB / 32 GB | Qwen3.6 35B A3B (Q4_K_M) | the card, with its experts in memory |
| 12 GB / 64 GB | Qwen4 35B A3B (Q4_K_M) | the card, with its experts in memory |
| 16 GB / 16 GB | Qwen3.6 35B A3B (Q4_K_M) | the card, with its experts in memory |
| 16 GB / 32 GB | Qwen4 35B A3B (Q4_K_M) | the card, with its experts in memory (just: 41.1 of 41.6 GiB) |
| 16 GB / 64 GB | Qwen4 35B A3B (Q4_K_M) | the card, with its experts in memory |
| 24 GB / 16 GB | Qwen3.6 35B A3B (Q4_K_M) | the card, with its experts in memory |
| 24 GB / 32 or 64 GB | Qwen4 35B A3B (Q4_K_M) | the card, with its experts in memory |
| 32 GB / 32 or 64 GB | Qwen4 35B A3B (Q4_K_M) | the card, with its experts in memory |
| 48 GB | Qwen4 35B A3B (Q4_K_M) | whole on the card, with its 135,168-token window |
| two cards | as for the larger one | cards are not added up |
| not said | Qwen3.5 4B, after 90 seconds | |

Before 11 Dec a card was offered the largest model it holds whole (the 4B on 8 GB, the 9B on 12 and 16, the 27B
on 24), and a mixture of experts only once the card held all of it. Those models are still on the shelf, next in
the order, for a household that wants the whole model on the card.

The shelf has no entry made for a 32 or 48 GB card: those cards get the two large mixtures of experts, which the
smaller cards run with their experts in memory. A finer file of them (Q6 or Q8), or the 27B with a longer window,
would suit such cards better and is not on the shelf yet: add one as below, from huggingface.co's own figures.

### The window these agents need (11 Dec)

The household's agents carry a fixed prompt of roughly 25,000 to 55,000 tokens before any conversation
(`docs/model-metrics.md`, "Fixed prompt size"). Logos works out from the largest of them the window they need
(`model_stats.household_need`, `model_fit.window_need`) and `GET /api/v2/models/pc` gives it as `need`. With it:

- Each shelf entry and each model on the PC gets `window_mark`: `small` (under the least window), `tight` (under the
  comfortable one) or `ok`; with no figure yet, none. The card says "66k tokens · too small" or "· tight", a small
  entry is set back like one that is too large, and its line says "Too small a window for these agents: they need 86k."
- The shelf lists what is too small after the rest.
- The first model is one whose window is big enough; when none is, the offer says so ("fits this PC best, but its window
  is too small for these agents (86k needed)", `first.small`). Shelf entries keep their catalogue window: they are
  marked, not raised.
- A file found on huggingface.co is rated and added with the window raised to the least window when that is more
  (`window`, `raised: true`), so it is added with a window that works.

### The sheet

**Download a model** opens on **Suggested**: the shelf for this PC, sorted as above, with the PC's own line of
facts over it. The other ways in need no name either:

- **Everyday**, **Sees photos**, **Small and fast**: the shelf's entries for that, then "More on huggingface.co",
  its most downloaded projects of that kind (small: up to 9 billion parameters, by the size in the project's
  name);
- **Largest that fits**: the three largest entries that fit the graphics card whole or are mixtures of experts with their
  experts in memory (or, when there is none, those that run partly on the processor);
- **Popular now**: huggingface.co's own order of what is rising;
- **Search**, last: the words typed, searched for among projects with GGUF files.

huggingface.co's lists are mostly copies of copies (one model re-tuned and re-uploaded under many names), so for
the three lists Logos asks for the projects of four accounts that publish models as their makers released them
(`SOURCES` in `gateway/model_browse.py`: unsloth, lmstudio-community, bartowski, ggml-org), keeps those that chat
(text, or text and pictures) and shows one entry a model. The search is not narrowed. Each list is asked for with
a 6-second wait and kept for an hour; the same fixed questions go from every Logos, so they say nothing of the
household. Only the words typed into the search leave the house: no login, no token.

Opening a project lists its files as cards: under **Recommended for this PC** the two or three worth having
(`model_fit.recommend`: of the files in one piece compressed to between 3 and 8 bits, the largest that fits the
card, Q4_K_M when it fits, and the next one down; when none fits the card, Q4_K_M and the smallest that run
partly on the processor; when the PC has not said what it has, Q4_K_M alone; a found file is never rated as a mixture of
experts, since Logos does not know that it is one), and the rest folded under "All the
other files". Download asks the PC for that file and, when the project has one, its picture part. Logos reads the
sizes from huggingface.co itself, never from the page, and the model is added with the settings of the first
model on the PC: change them after. A model split over several files is listed and cannot be fetched yet.

All of it is `GET /api/v2/models/pc/find` (`?q=`, `?repo=`, `?browse=everyday|photos|small|popular`, `?shelf=1`
for the shelf's download counts) and `POST /api/v2/models/pc/find`, for whoever manages Logos.

### Model cards

A model on the PC and a model on offer are the same card (`modelCard` in `gateway/ui/model-pc.js`, styles in
`gateway/ui/models.css`), so any two compare at a glance: the name, then always these facts in this order and
place, each a labelled figure.

| Fact | Shows | When not known |
| --- | --- | --- |
| Fit | the rating above | "Not known yet" |
| Size | the model file and its picture part, GB | — |
| Window | tokens, as "135k" | — |
| Sees photos | Yes or No | — |
| Speed here | tokens a second, as the testing ground measured it on this PC | "Not measured" |
| Tests here | the share of this household's checks it passed, from the testing ground | "Not tested" |
| Downloads | of its project on huggingface.co | — (always, for a model on the PC) |

A fact that is missing keeps its place. A model's llama settings (file names, replies at once, thinking, layers
on the GPU, experts on the CPU, KV cache) are behind **Details** on the card and in **Change**. Two models made
from one file say what sets them apart under the name ("Thinking low"). On a phone a card takes the row and the
facts sit three across; on a computer the cards sit side by side. Screen check: `tests/ui/checks/model_cards.mjs`.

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
running programs it counts as games (`running_games`, "Games" below). Version 8 (11 Dec) reports what the
machine has ("What the PC reports" below) and keeps a downloaded file under the name Logos gives for it (`as`);
the Linux watcher does the same from `linux.2`. A PC on 7 or `linux.1` updates itself to them. Version 12 and
`linux.5` (14 Dec) fetch a model in several files ("A model in several files" above).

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

**On the Models page** (7 Dec; 13 Dec: it is the **Manage** tab, `#/models/manage`; Live holds what the model is doing now, and the health chip is gone, with "X is down · See Live" on every tab instead; for whoever manages Logos): the **Model PC** row is in three parts: a strip, **Models on the PC** (a table, or a card each when the panel is narrow) and **Pause the model**, each with its
buttons at the right of its own header row (on a phone they wrap under it):

- **The PC**: whether it is there and has applied the list ("Running with these settings", "A game is running on
  the PC, so the model is off", "Not heard from since …"), with **Restart the model server** and **Set up again**
  (**Set up the PC** before it is linked; the command to paste is shown once).
- **Models on the PC**: **Add a model** (its file pickers offer the `.gguf` files the PC reported) and **Download a
  model** in the header ("Choosing a model" above); each model is a card of facts ("Model cards" above) with Change,
  Copy and Remove, and its llama settings behind Details. Saving a change restarts the model server on the PC
  within about 10 seconds. Under the PC's state, one line says what the machine has.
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

The PC's thinking level wins over the agent's ask (14 Dec). hermes asks for a level on every request, and
llama-server lets a request's level override its own `--chat-template-kwargs`, so for a model set to anything
but `default` the model guard sends the PC's level instead (`none` for `off`); a request asking for no thinking
keeps that. A model at `default` gets what the agent asks, made a level it takes (`fix_reasoning`).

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

## When the watcher goes quiet (11 Dec)

The watcher is what pauses the model for a game, so Logos watches it (`gateway/model_pc_watch.py`, every minute).
Silent for more than 5 minutes after it had reported, while the model server still answers: a phone alert to whoever
manages the models, once per silence ("The model PC's watcher has stopped reporting. Games will not pause the model
until it runs again."), and one when it reports again ("The model PC's watcher is reporting again."). A PC that never
reported, or a switched-off one (the model guard says the model server is off too), says nothing. Settings ›
Notifications › "Model PC watcher" can make it Quiet. The card shows "Not heard from since …" meanwhile, and
`logos-models pc` says QUIET.

### No loading on top of a game (11 Dec)

Starting an agent (a deploy, `scripts/logos-agent up`) loads or checks the model on the PC. It asks the PC's state
first (`model_pc.load_hold`) and does not load while a game is running there, or while the watcher has been silent
for more than 5 minutes (`model_pc_watch.SILENT_AFTER`: a game could be running with nobody to pause the model). It
prints one line, `model not loaded: a game (<name>) is running on the model PC` or `model not loaded: the model PC's
watcher has not reported for <n> min, so a game could be running`, and starts the agents as it does when the model
server does not answer. No PC linked, or one that never reported: loads as before. `scripts/logos-models local load`
and `local use` print the same line and load only with `--anyway`. `--no-model-load` (the dashboard's Apply and
the testing ground's switch use it) never loaded, so they are unchanged.

## Notices on the PC (watcher 9, linux.3)

When the model stops for a game and when it comes back, the PC shows a short notice, so nobody wonders why the
model went quiet.

- **When.** "The model is paused" when a game starts and the model was running (nothing to stop, nothing shown);
  "The model is back" when it starts again after such a stop, and only then. A restart asked for in Logos is never
  announced, and a game that restarts within the two minutes gives no second notice. Each notice ends with where
  to change it: "Logos: Models > Pause the model".
- **The switch.** "Show a notice on the PC" in the Pause the model block (on by default; `notify` in
  `model-pc.json`; `POST /api/v2/models/pc/notify {on}`, admins). The watcher reads it from each answer. It is
  not part of the models' `revision`, so turning it off never rewrites `config.yaml` or restarts llama-swap.
  On Windows the notices also have their own off switch: Settings > System > Notifications > Logos.
- **How it is shown.** Windows: a toast through Windows PowerShell's own WinRT classes, sent as "Logos" (the id
  `Logos.ModelPC`, registered for the signed-in user only under `HKCU`, no administrator needed); if that fails, a
  tray balloon, which Windows turns into a notification. A watcher that does not run on the signed-in desktop
  (session 0) shows nothing and says so. Linux: `notify-send`, on the desktop session's bus (found at
  `/run/user/<uid>/bus` when the service does not have it); nothing when it is not installed.
- **When it fails.** The watcher tells Logos why in `notice_error` (cut to 160 characters), and the block says
  "The PC could not show its last notice: ...". A failed notice never delays or stops the model.
- **The status call.** `GET /api/v2/model-pc/status` (the PC's own token, like the sync call; anything else: 404)
  returns `{heard, done, pc, watcher, model}`: plain sentences for the set-up scripts' closing summary. It reads
  only: it never writes the file of what the PC reported. `done` is true once the watcher has called and Logos
  knows what the PC has, so the scripts stop waiting.
- **Not tried here.** No Windows machine was available: the toast, the registered sender and the balloon have not
  been seen working, and the `.ps1` files have never been parsed by PowerShell in the tests (only checked as plain
  text, and as ASCII outside comments). A watcher file that does not parse is refused by the PC's self-update, so
  a PC stays on version 8 and the page says "could not update itself". The Linux side runs in the tests with a
  stand-in `notify-send`.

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

Code: `gateway/model_pc.py` (also `status`, `set_notify`), `gateway/model_fit.py`, `gateway/model_browse.py`. Tests: `tests/unit/test_model_pc.py`,
`tests/unit/test_model_fit.py`, `tests/unit/test_model_browse.py` (the PowerShell side is not run in
the tests; the Linux watcher and set-up script are: `tests/unit/test_linux_watcher.py`,
`tests/unit/test_linux_setup.py`).

## What brings the watcher back (watcher 10 and 11, linux.4)

- **Windows:** the task "Logos GPU watch" runs at log-on and every 5 minutes, with no time limit, copies allowed
  side by side (`-MultipleInstances Parallel`; the lock keeps it to one watcher) and restarts 3 times a minute apart.
  A copy that finds the watcher alive stops without a log line. A task made by `schtasks /Create` (before watcher 10) stopped after 72 hours and ran only at
  log-on; the watcher repairs it at start ("task repaired: runs every 5 minutes, no time limit"), or the set-up line
  does when run again.
- An error in one pass of the loop is logged ("pass failed: message (line n)", the same message at most once a
  minute) and the loop goes on; an error that still ends the script logs "watcher stopping: ...". A process killed
  from outside cannot log anything: then the 5-minute task starts it again.
- **Watcher 11 (12 Dec).** The repair of the task is honest: `Register-ScheduledTask` runs with `-ErrorAction Stop`,
  so a task made from an administrator PowerShell (which the watcher, at limited level, cannot change) logs
  "task not repaired: ..." instead of a false "task repaired", and the reason goes to Logos as `task_error` (cut to
  300 characters). The Models PC card then says to run the set-up line again in a PowerShell that is not
  administrator. A task that does not allow parallel copies is repaired too. Every pass writes the time to
  `watch-alive.txt`; a copy that finds the lock held for 15 seconds and that file older than 3 minutes ends the stuck
  watcher ("replaced a stuck watcher (last pass at HH:mm:ss)") and takes over; a missing file counts as alive. WMI
  calls stop after 15 seconds, and a pass over 30 seconds logs "slow pass: n s, longest in <step>" (once a minute).
- **No window.** The task starts the watcher through `conhost.exe --headless` (12 Dec): Windows Terminal, the
  default console on Windows 11, opened a window and minimised it every 5 minutes despite `-WindowStyle Hidden`.
  A task made before that keeps its action (the watcher does not repair it); the set-up line, run again, changes it.
- **Linux:** the service has `Restart=always`, and one failed pass is logged and skipped.
- The log is `C:\llama\gpu-watch.log` (Linux: the watcher's own log in its directory).
