"""The model PC's settings, kept in Logos (6 Dec).

The PC that runs the local model (llama-swap, docs/llama-swap.md) has a small watcher,
``infra/gpu-pc/logos-gpu-watch.ps1``. Every 10 seconds it asks Logos, at ``POST /api/v2/model-pc/sync``,
which models llama-swap should serve and with which settings, writes llama-swap's ``config.yaml`` from the
answer and restarts llama-swap when that changed or when someone asked for a restart. So a model is added,
changed or restarted from Logos (Models page, or ``scripts/logos-models pc``) and nothing is typed on the PC.

- **Settings, never a command.** Logos sends fields (a model file, a window, a thinking level…). The
  watcher builds llama-server's command line itself, from those fields only, and only for ``.gguf`` files
  that exist on the PC. Whoever controls Logos can choose which model runs, not which program.
- **The PC calls Logos**, never the other way: nothing new listens on the PC.
- **Its own token.** The link is off until whoever manages Logos makes a token (shown once; Logos keeps
  only its hash, in ``~/.config/logos/model-pc.json``, owner-only; what the PC last reported is in
  ``model-pc-seen.json`` beside it). A wrong token, or no link: 404.
- **An empty list changes nothing.** Until Logos holds at least one model, the watcher leaves the PC's
  own ``config.yaml`` alone.
- **Games, by process name** (7 Dec, watcher 5). Besides the games its folder rule finds, the watcher counts the
  process names kept here as games, and those on the "never a game" list as not. While a game runs (and for the
  same quiet time as the model after it) the PC's downloads pause. To help fill the list the watcher reports,
  every few minutes or when asked ("Look now"), the names of the largest programs with a window: names only.
  Logos remembers the last 20 games the PC counted (by name, with when), so games found by folder show too;
  watcher 7 also says which running programs it counts as games (``running_games``).
- **The watcher keeps itself current.** The answer names the version of the watcher this Logos serves and
  the file's sha256; a watcher of another version fetches the file (the one in this repo, served without
  sign-in), checks it against that hash and restarts as it. Never script text in the answer.
- **What the machine has** (11 Dec, watcher 8 / linux.2). At start and hourly the watcher says which graphics cards
  the PC has and their memory, its system memory, free disk space and processor threads: names and sizes only,
  each checked here (``gateway/model_fit.py``). From them Logos says which models fit, and puts those first on
  its shelf of models to download (``CATALOGUE``, ``shelf``): nothing is measured and no model loaded for it.
- **Windows or Linux** (11 Dec). A Linux computer has its own watcher, ``infra/gpu-pc/logos-gpu-watch.py``, and
  set-up script; both speak the same call. Which one a PC is: what its watcher says (a Linux watcher's version
  starts with ``linux.``), and before its first call the choice made when the line was asked for (``os``). The
  version and hash in the answer, the paths Logos builds and the line to paste all follow from that (``pc_os``).
- **The first model waits for what the machine has** (11 Dec). A newly linked PC is offered no model, and none is
  asked for, until its watcher has said what it has; then the one of the shelf that fits it best (``first_offer``).
  When the link was made with "also download", that one is asked for in the call that brought the report
  (``_first_download``). A PC that has not said after ``model_fit.FIRST_WAIT`` seconds is offered the smallest.
- **Notices on the PC, and the closing summary** (11/12 Dec, watcher 9 / linux.3). When the model stops for a game
  and when it comes back, the watcher shows a short notice on the PC, unless the switch kept here (``notify``, on
  unless set off: ``set_notify``) says not; a notice it could not show is reported (``notice_error``) and shown on
  the page. The switch is not part of ``revision``: changing it never rewrites ``config.yaml`` or restarts
  llama-swap. The set-up scripts end by asking ``STATUS_PATH`` (token checked, read only: it never writes the seen
  file) for a summary of what Logos knows about the PC and which model it chose (``status``).
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from gateway import model_fit
from gateway.auth import rbac

logger = logging.getLogger(__name__)

CONFIG_FILE = "model-pc.json"
SYNC_PATH = "/api/v2/model-pc/sync"
STATUS_PATH = "/api/v2/model-pc/status"
_CTRL = re.compile(r"[\x00-\x1f\x7f]")
QUIET_AFTER = 45                       # seconds without a call from the watcher before the PC counts as quiet
MAX_MODELS, MAX_FILES = 24, 400

THINKING = ("default", "off", "low", "high", "xhigh")
KV_CACHE = ("f16", "q8_0", "q4_0")
# The ranges of a model's numeric settings (clean): Model improvement's PC settings are held to these too
# (gateway/model_improvement.py PC_SETTINGS, checked equal by a test).
RANGES = {"window": (2048, 1048576), "parallel": (1, 8), "gpu_layers": (0, 999), "n_cpu_moe": (0, 999)}
# The fields that say how a model runs on the PC: what a test night records of each model it ran (config_facts), so
# that nights before and after a change of them are never pooled as one (gateway/testing_ground.py config_key).
CONFIG_FIELDS = ("window", "parallel", "gpu_layers", "n_cpu_moe", "kv_cache", "thinking")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,79}")
_BAD_PATH = re.compile(r'["\'`\r\n\t%$<>|&^*?]')     # nothing a shell or YAML could read as more than a path


# Models the PC can be asked to download (7 Dec): a project and file names on huggingface.co, their exact
# sizes (how the PC knows a file is whole) and the settings the model is added with once the files are there.
#
# 11 Dec, the shelf (the owner: "how would others with different setups choose correct models"): a few models for
# each size of graphics card, so a household finds one for the PC it has. Each entry also says:
#   tier     the graphics memory, in GB, it is meant for (TIERS; 0 = a PC without a graphics card). With its window it
#            fits a card of that size whole, unless ``partly`` (a mixture of experts meant to run there with experts
#            kept in system memory: rated as fitting well, 11 Dec). tests/unit/test_model_pc.py checks this with
#            gateway/model_fit.py. The tier says what the entry was made for, not the only PC it is offered to: since
#            11 Dec a mixture of experts is listed first on any PC whose card and memory hold it between them.
#   for      what it is for: "everyday", "small" (small and fast). Seeing photos follows from ``mmproj``.
#   quant    its compression level, as the file name has it.
#   kv       numbers kept per token of the window (layers x key/value heads x (key + value length)), read from the
#            file's own header: what the window costs in memory (gateway/model_fit.py).
#   layers   (a dense model) how many layers it has, from the same header: when the PC's card has room for part of it
#            only, that share of the layers goes on the card and the rest on the processor (``settings_for``).
#   as       (in ``mmproj``) the name the picture part is kept under on the PC, when the project's own name for it
#            ("mmproj-BF16.gguf") is one every project uses. Watchers from 8 / linux.2 keep it under that name.
# Every project, file name and size here was read from huggingface.co (api/models/<project>?blobs=true) on 11 Dec
# 2026; docs/model-pc-internals.md, "The shelf", says how to add one.
TIERS = (0, 8, 12, 16, 24)
# The catalogue's splits of a mixture of experts (n_cpu_moe) were worked out on a 16 GB card. On a smaller one that
# split would overflow the card, so all the experts are kept in memory there (11 Dec; slower, but it loads).
MOE_TUNED = 15 * 2**30
PURPOSES = ("everyday", "photos", "small")
DOWNLOAD_DIR = "C:\\llama\\models"
# On Linux the folder is in the home of whoever set the PC up (~/llama/models), which Logos cannot know: the
# watcher says where it is (``models_dir``), and Logos takes it only as a plain, whole path (``_linux_dir``).
OS = ("windows", "linux")
LINUX_VERSION = "linux."               # how a Linux watcher's version starts: "linux.1"
_LINUX_DIR = re.compile(r"/[^\x00-\x1f\x7f\\]{1,300}")


def _linux_dir(v: Any) -> str:
    """The models folder a Linux PC reported, or '' when it is not a plain, whole path Logos would put in a setting."""
    s = v if isinstance(v, str) else ""
    if not _LINUX_DIR.fullmatch(s) or _BAD_PATH.search(s) or s.endswith("/") or "/../" in s + "/" or "//" in s:
        return ""
    return s


def pc_os(conf: Mapping[str, Any], seen: Optional[Mapping[str, Any]] = None) -> str:
    """'windows' or 'linux': what the PC's watcher last said it is, else what was chosen when it was linked."""
    watcher = str((seen or {}).get("watcher") or "")
    if watcher:
        return "linux" if watcher.startswith(LINUX_VERSION) else "windows"
    return "linux" if conf.get("os") == "linux" else "windows"


def _download_path(os_name: str, folder: str, file: str) -> str:
    return f"{folder}/{file}" if os_name == "linux" else DOWNLOAD_DIR + "\\" + file
CATALOGUE: Dict[str, Dict[str, Any]] = {
    "qwen/qwen4-35b-a3b": {
        "name": "Qwen4 35B A3B", "note": "Q4_K_M, a 36 GB file. For a graphics card with 16 GB and 32 GB of memory spare for it, on top of "
                               "what Windows and other programs use.",
        "repo": "lmstudio-community/Qwen4-35B-A3B-GGUF",
        "model": {"file": "Qwen4-35B-A3B-Q4_K_M.gguf", "size": 36_078_191_840},
        "mmproj": {"file": "mmproj-Qwen4-35B-A3B-BF16.gguf", "size": 902_821_984},
        "settings": {"window": 135168, "parallel": 1, "gpu_layers": 99, "n_cpu_moe": 25, "kv_cache": "q8_0",
                     "thinking": "default"},
        "tier": 24, "partly": True, "for": ("everyday",), "quant": "Q4_K_M", "kv": 41_984,
    },
    # A smaller copy of the agents' own model (7 Dec, the owner: "add the smaller 3.6 as a candidate"): 3-bit, so with
    # its picture part it is about 14 GB and nearly all of it fits on a 16 GB card, where the 21 GB Q4_K_M runs the
    # experts of 25 layers on the CPU. Faster, at some cost in accuracy: the testing ground measures both.
    "qwen/qwen3.6-35b-a3b-iq3": {
        "name": "Qwen3.6 35B A3B, smaller", "note": "IQ3_XXS, a 13 GB file: faster than Q4_K_M on a 16 GB graphics card, "
                                                    "and less accurate. Try it in the testing ground before using it.",
        "repo": "unsloth/Qwen3.6-35B-A3B-GGUF",
        "model": {"file": "Qwen3.6-35B-A3B-UD-IQ3_XXS.gguf", "size": 13_211_155_424},
        "mmproj": {"file": "mmproj-BF16.gguf", "size": 902_822_624},     # a plain name: the PC keeps it beside the model
        "settings": {"window": 135168, "parallel": 1, "gpu_layers": 99, "n_cpu_moe": 4, "kv_cache": "q8_0",
                     "thinking": "default"},
        "tier": 16, "partly": True, "for": ("everyday",), "quant": "UD-IQ3_XXS", "kv": 40_960,
    },
    # The shelf (11 Dec). Dense models (no experts to keep on the processor) with a window their card has room for.
    "qwen/qwen3.5-4b": {
        "name": "Qwen3.5 4B", "note": "Q4_K_M, a 2.7 GB file. For a PC without a graphics card, or a small one.",
        "repo": "unsloth/Qwen3.5-4B-GGUF",
        "model": {"file": "Qwen3.5-4B-Q4_K_M.gguf", "size": 2_740_937_888},
        "mmproj": {"file": "mmproj-BF16.gguf", "size": 675_569_344, "as": "mmproj-Qwen3.5-4B-BF16.gguf"},
        "settings": {"window": 32768, "parallel": 1, "gpu_layers": 99, "n_cpu_moe": None, "kv_cache": "q8_0",
                     "thinking": "default"},
        "tier": 0, "for": ("small",), "quant": "Q4_K_M", "kv": 65_536, "layers": 32,
    },
    "qwen/qwen3.5-4b-q6": {
        "name": "Qwen3.5 4B, finer", "note": "Q6_K, a 3.5 GB file. For a graphics card with 8 GB.",
        "repo": "unsloth/Qwen3.5-4B-GGUF",
        "model": {"file": "Qwen3.5-4B-Q6_K.gguf", "size": 3_525_956_768},
        "mmproj": {"file": "mmproj-BF16.gguf", "size": 675_569_344, "as": "mmproj-Qwen3.5-4B-BF16.gguf"},
        "settings": {"window": 32768, "parallel": 1, "gpu_layers": 99, "n_cpu_moe": None, "kv_cache": "q8_0",
                     "thinking": "default"},
        "tier": 8, "for": ("small",), "quant": "Q6_K", "kv": 65_536, "layers": 32,
    },
    "qwen/qwen3.5-9b": {
        "name": "Qwen3.5 9B", "note": "Q4_K_M, a 5.7 GB file. For a graphics card with 12 GB.",
        "repo": "unsloth/Qwen3.5-9B-GGUF",
        "model": {"file": "Qwen3.5-9B-Q4_K_M.gguf", "size": 5_680_522_464},
        "mmproj": {"file": "mmproj-BF16.gguf", "size": 921_705_024, "as": "mmproj-Qwen3.5-9B-BF16.gguf"},
        "settings": {"window": 65536, "parallel": 1, "gpu_layers": 99, "n_cpu_moe": None, "kv_cache": "q8_0",
                     "thinking": "default"},
        "tier": 12, "for": ("everyday", "small"), "quant": "Q4_K_M", "kv": 65_536, "layers": 32,
    },
    "qwen/qwen3.5-9b-q6": {
        "name": "Qwen3.5 9B, finer", "note": "Q6_K, a 7.5 GB file. For a graphics card with 16 GB: all of it on the card.",
        "repo": "unsloth/Qwen3.5-9B-GGUF",
        "model": {"file": "Qwen3.5-9B-Q6_K.gguf", "size": 7_458_301_152},
        "mmproj": {"file": "mmproj-BF16.gguf", "size": 921_705_024, "as": "mmproj-Qwen3.5-9B-BF16.gguf"},
        "settings": {"window": 65536, "parallel": 1, "gpu_layers": 99, "n_cpu_moe": None, "kv_cache": "q8_0",
                     "thinking": "default"},
        "tier": 16, "for": ("everyday",), "quant": "Q6_K", "kv": 65_536, "layers": 32,
    },
    "qwen/qwen3.8-27b": {
        "name": "Qwen3.8 27B", "note": "Q4_K_M, a 17 GB file. For a graphics card with 24 GB: all of it on the card.",
        "repo": "unsloth/Qwen3.8-27B-GGUF",
        "model": {"file": "Qwen3.8-27B-UD-Q4_K_M.gguf", "size": 16_564_259_744},
        "mmproj": {"file": "mmproj-BF16.gguf", "size": 931_146_432, "as": "mmproj-Qwen3.8-27B-BF16.gguf"},
        "settings": {"window": 32768, "parallel": 1, "gpu_layers": 99, "n_cpu_moe": None, "kv_cache": "q8_0",
                     "thinking": "default"},
        "tier": 24, "for": ("everyday",), "quant": "UD-Q4_K_M", "kv": 133_120, "layers": 65,
    },
    # The same file name for its picture part as the smaller copy above (the same project, the same file).
    "qwen/qwen3.6-35b-a3b-q4": {
        "name": "Qwen3.6 35B A3B", "note": "Q4_K_M, a 22 GB file. For a graphics card with 16 or 24 GB and 32 GB of memory.",
        "repo": "unsloth/Qwen3.6-35B-A3B-GGUF",
        "model": {"file": "Qwen3.6-35B-A3B-UD-Q4_K_M.gguf", "size": 22_134_528_992},
        "mmproj": {"file": "mmproj-BF16.gguf", "size": 902_822_624},
        "settings": {"window": 135168, "parallel": 1, "gpu_layers": 99, "n_cpu_moe": 25, "kv_cache": "q8_0",
                     "thinking": "default"},
        "tier": 24, "partly": True, "for": ("everyday",), "quant": "UD-Q4_K_M", "kv": 40_960,
    },
}


def _saved(part: Mapping[str, Any]) -> str:
    """The name a catalogue file has on the PC: its own (without the project's folder, 14 Dec), or the one it is kept
    as (``as``)."""
    return str(part.get("as") or str(part["file"]).rsplit("/", 1)[-1])


# A model split over several files (14 Dec, the owner could not try Unsloth's Qwen4: every one of its files comes in
# two). Its entry's ``model`` is {"parts": [{"file", "size"}, ...]}, in order, each named "<name>-0000N-of-0000M.gguf"
# and kept in one folder on the PC under those names: llama-server is given the first and loads the rest itself.
_SPLIT = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.I)


def model_parts(c: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """A catalogue entry's model files: the one file, or its parts in order (the first is the one llama-server gets)."""
    m = c["model"]
    return [dict(p) for p in m["parts"]] if m.get("parts") else [dict(m)]


def model_size(c: Mapping[str, Any]) -> int:
    """The size of the model itself, all its parts together (without the picture part)."""
    return sum(int(p["size"]) for p in model_parts(c))


def entry_files(c: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Every file the PC fetches for an entry: the model's parts, then its picture part."""
    return model_parts(c) + ([dict(c["mmproj"])] if c.get("mmproj") else [])


def group_parts(files: Any) -> List[Dict[str, Any]]:
    """The .gguf files the PC reported, a split model's later parts folded into its first: that row has the size of
    all of them, ``parts`` (how many the model is in) and ``missing`` (how many of those the PC did not list). A later
    part without its first stays a row of its own. What is not split is as it was."""
    rows, later = [], {}
    for f in files or []:
        if not isinstance(f, Mapping):
            continue
        path = str(f.get("path") or "")
        m = _SPLIT.search(path)
        if m and int(m.group(1)) > 1:
            later.setdefault((path[:m.start()].lower(), m.group(2)), []).append(dict(f))
        else:
            rows.append(dict(f))
    for row in rows:
        path = str(row.get("path") or "")
        m = _SPLIT.search(path)
        if m and int(m.group(2)) > 1:
            more = later.pop((path[:m.start()].lower(), m.group(2)), [])
            row["size"] = int(row.get("size") or 0) + sum(int(x.get("size") or 0) for x in more)
            row["parts"] = int(m.group(2))
            row["missing"] = max(0, int(m.group(2)) - 1 - len({str(x.get("path")).lower() for x in more}))
    return rows + [x for more in later.values() for x in more]
DOWNLOAD_STATES = ("downloading", "paused", "done", "no room", "wrong size", "refused")

# Games by process name (7 Dec, the owner: "we should be able to update what games for it to recognise by name").
# A name is a process name as Windows shows it, without ".exe"; the watcher compares without regard to case.
GAME_LISTS = ("games", "not_games")
MAX_GAMES, MAX_GAME_NAME, MAX_RUNNING_NOW = 50, 60, 8
# 7 Dec (the owner: "how do I see the list of already accepted games?"): the games the PC has counted, remembered
# by name with when it last saw each, so those found by folder (never typed here) show on the card too.
MAX_SEEN_GAMES = 20
_GAME_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,%d}" % (MAX_GAME_NAME - 1))


def game_name(name: Any) -> str:
    """A process name, checked: ".exe" taken off, letters, digits, space, dot, dash and underscore, at most 60."""
    s = name.strip() if isinstance(name, str) else ""
    if s.lower().endswith(".exe"):
        s = s[:-4].rstrip()
    if not _GAME_NAME.fullmatch(s):
        raise ValueError(f"A process name: letters, digits, spaces, . - _ only, at most {MAX_GAME_NAME}.")
    return s


def _which(kind: str) -> str:
    if kind not in GAME_LISTS:
        raise ValueError("That list is not one Logos keeps.")
    return kind


def add_game(name: Any, kind: str = "games", path: Optional[Path] = None) -> Dict[str, Any]:
    """Add a process name to the games (or to the names that are never a game). Raises ValueError with words."""
    kind, name = _which(kind), game_name(name)
    conf = load(path)
    have = list(conf.get(kind) or [])
    if any(n.lower() == name.lower() for n in have):
        raise ValueError(f"{name} is on the list already.")
    other = "not_games" if kind == "games" else "games"
    if any(n.lower() == name.lower() for n in conf.get(other) or []):
        raise ValueError(f"{name} is on the {'never a game' if other == 'not_games' else 'games'} list: remove it there first.")
    if len(have) >= MAX_GAMES:
        raise ValueError(f"At most {MAX_GAMES} names.")
    conf[kind] = have + [name]
    save(conf, path)
    return conf


# A name taken off the games list (8 Dec, the owner: a chat app, taken off, came back as "games folder"): the PC
# has the old list until its next call, so its next report still counts it, and that was then taken for its folder
# rule. For UNLISTED_FOR after it is taken off, a name the PC counts is not remembered; what the PC said of it before
# is forgotten at once. A program really in a games folder is counted again after that.
UNLISTED_FOR = 15 * 60


def _unlisted(conf: Mapping[str, Any], now: float) -> set:
    got = conf.get("unlisted")
    return {k for k, at in (got.items() if isinstance(got, Mapping) else []) if isinstance(at, (int, float)) and now - at < UNLISTED_FOR}


def remove_game(name: Any, kind: str = "games", path: Optional[Path] = None) -> Dict[str, Any]:
    kind = _which(kind)
    conf = load(path)
    low = name.strip().lower() if isinstance(name, str) else ""
    low = low[:-4].rstrip() if low.endswith(".exe") else low
    conf[kind] = [n for n in conf.get(kind) or [] if n.lower() != low]
    if kind == "games" and low:
        now = int(time.time())
        conf["unlisted"] = {**{k: conf["unlisted"][k] for k in _unlisted(conf, now)}, low: now}
        seen = load(seen_path(path))
        if seen:
            seen["seen_games"] = [e for e in seen.get("seen_games") or [] if not (isinstance(e, Mapping) and str(e.get("name", "")).lower() == low)]
            seen["running_games"] = [n for n in seen.get("running_games") or [] if not (isinstance(n, str) and n.lower() == low)]
            save(seen, seen_path(path))
    save(conf, path)
    return conf


def ask_look(path: Optional[Path] = None) -> int:
    """Ask the PC which programs run now (it says within about 20 seconds); a count, as a restart is asked for."""
    conf = load(path)
    conf["look"] = int(conf.get("look") or 0) + 1
    save(conf, path)
    return conf["look"]


def _names(raw: Any, cap: int) -> List[str]:
    """Process names from the PC, cut to what Logos keeps: names only (no paths, titles or users), each checked."""
    out: List[str] = []
    for n in raw if isinstance(raw, list) else []:
        if not isinstance(n, str) or len(n) > 200:
            continue
        try:
            n = game_name(n)
        except ValueError:
            continue
        if n.lower() not in [x.lower() for x in out]:
            out.append(n)
        if len(out) >= cap:
            break
    return out


def _seen_games(prev: Any, now_games: List[str], named: List[str], at: int) -> List[Dict[str, Any]]:
    """The games the PC has counted, newest first, at most MAX_SEEN_GAMES: {name, at, how}. ``how`` is 'name' when
    the name was on the games list kept here when the PC saw it, else 'folder' (its folder rule, or the watcher's own
    $Extra). Names only, each checked; never a path."""
    keep: Dict[str, Dict[str, Any]] = {}
    for e in prev if isinstance(prev, list) else []:
        if isinstance(e, Mapping) and isinstance(e.get("at"), int) and e.get("how") in ("name", "folder"):
            for n in _names([e.get("name")], 1):
                keep.setdefault(n.lower(), {"name": n, "at": e["at"], "how": e["how"]})
    low = {n.lower() for n in named}
    for n in now_games:
        keep[n.lower()] = {"name": n, "at": at, "how": "name" if n.lower() in low else "folder"}
    return sorted(keep.values(), key=lambda e: -e["at"])[:MAX_SEEN_GAMES]

# The watcher Logos serves (7 Dec): its version and the file's sha256 go in every answer, so a PC whose
# watcher is another version fetches the file and checks it against the hash. Watchers before version 4 do
# not do this: the setup command is run once more on those PCs.
SCRIPT_DIR = Path(__file__).resolve().parents[1] / "infra" / "gpu-pc"
WATCHER_FILE = "logos-gpu-watch.ps1"
WATCHER_FILES = {"windows": WATCHER_FILE, "linux": "logos-gpu-watch.py"}
SELF_UPDATING_FROM = 4                 # the first watcher version that updates itself
UPDATING_FOR = 300                     # seconds a watcher that can update itself is given before it counts as old
_VERSION = re.compile(r"^(?:\$Version|VERSION)\s*=\s*'([0-9A-Za-z.]{1,20})'", re.M)
_served: Dict[str, Dict[str, Any]] = {}


def watcher_version(text: str) -> str:
    """The version a watcher file says it is (its ``$Version = '…'`` line; ``VERSION = '…'`` in the Linux one), or
    '' when it has none."""
    m = _VERSION.search(text or "")
    return m.group(1) if m else ""


def served_watcher(file: Optional[Path] = None) -> Dict[str, str]:
    """The version and sha256 of the watcher file this Logos serves, read again only when the file changed.
    Both empty when the file is missing or names no version: the PC's watcher then leaves itself alone."""
    file = file or SCRIPT_DIR / WATCHER_FILE
    try:
        st = file.stat()
        key = (st.st_mtime_ns, st.st_size)
        got = _served.get(str(file))
        if not got or got["key"] != key:
            data = file.read_bytes()
            version = watcher_version(data.decode("utf-8", "replace"))
            got = _served[str(file)] = {"key": key, "version": version, "sha256": hashlib.sha256(data).hexdigest() if version else ""}
    except OSError:
        return {"version": "", "sha256": ""}
    return {"version": got["version"], "sha256": got["sha256"]}


def served_for(os_name: str) -> Dict[str, str]:
    """The watcher this Logos serves to a PC of that kind: the PowerShell one, or the Python one for Linux."""
    return served_watcher(SCRIPT_DIR / WATCHER_FILES["linux"]) if os_name == "linux" else served_watcher()


def _updates_itself(version: Any) -> bool:
    v = str(version or "")
    return v.startswith(LINUX_VERSION) or (v.isdigit() and int(v) >= SELF_UPDATING_FROM)       # every Linux watcher does


def _behind(report: Mapping[str, Any], prev: Mapping[str, Any], served: str) -> Optional[Dict[str, Any]]:
    """Since when the PC's watcher has been another version than the one served, counted over calls that
    follow one another: a PC that was off starts again, so it gets its few minutes to update itself."""
    if not served or report.get("watcher") == served:
        return None
    old = prev.get("behind") if isinstance(prev.get("behind"), Mapping) else {}
    going_on = (old.get("served") == served and prev.get("watcher") == report.get("watcher")
                and isinstance(old.get("since"), int) and isinstance(prev.get("at"), int)
                and report["at"] - prev["at"] <= QUIET_AFTER)
    return {"since": old["since"] if going_on else report["at"], "served": served}


def _watcher_state(seen: Mapping[str, Any], served: str, heard: bool, now: float) -> str:
    """'' (the served version, or nothing to say), 'updating' (it will fetch the new one by itself) or 'old'
    (it cannot, could not, or has not for some minutes: the setup command is run again)."""
    if not heard or not served or seen.get("watcher") == served:
        return ""
    if seen.get("update_error") or not _updates_itself(seen.get("watcher")):
        return "old"
    behind = seen.get("behind") if isinstance(seen.get("behind"), Mapping) else {}
    since = behind.get("since") if behind.get("served") == served else None
    return "old" if isinstance(since, int) and now - since > UPDATING_FOR else "updating"


MAX_FOUND = 30                         # models found on huggingface.co and asked for, kept with their sizes


# Candidates for the testing ground (docs/model-testing-ground.md), in the catalogue's own form: the PC can be asked for
# one (`scripts/logos-models pc download <id>`) and it is added with these settings, but it is not on the shelf and
# never offered first, until the testing ground has shown it is worth offering.
TRIALS: Dict[str, Dict[str, Any]] = {
    # A smaller Qwen4 (14 Dec, the owner: try one in the testing ground). No Unsloth one comes in one file (each keeps
    # its 11 GB table apart, "-00002-of-00002"), which the PC could not fetch then (it can since watcher 12 / linux.5,
    # the entry below); bartowski's IQ3_XXS does, and has the
    # very chat template of the Q4_K_M above. 10.7 GiB of its 26 GiB is that table (per_layer_token_embd), which
    # llama.cpp keeps in memory like the token table; the experts are 12.7 GiB over 41 layers. With those of 14 layers
    # on the CPU the card holds about 10.4 GiB of it, as the Qwen3.6 IQ3_XXS above does with 4 (10.9 GiB).
    "qwen/qwen4-35b-a3b-iq3": {
        "name": "Qwen4 35B A3B, smaller", "note": "IQ3_XXS, a 28 GB file: faster than Q4_K_M on a 16 GB graphics card, "
                                                  "and less accurate. On trial in the testing ground.",
        "repo": "bartowski/Qwen4-35B-A3B-GGUF",
        "model": {"file": "Qwen4-35B-A3B-IQ3_XXS.gguf", "size": 27_919_995_168},
        "mmproj": {"file": "mmproj-Qwen4-35B-A3B-bf16.gguf", "size": 902_822_112},
        "settings": {"window": 135168, "parallel": 1, "gpu_layers": 99, "n_cpu_moe": 14, "kv_cache": "q8_0",
                     "thinking": "default"},
        "tier": 16, "partly": True, "for": ("everyday",), "quant": "IQ3_XXS", "kv": 41_984,
    },
    # Unsloth's own IQ3_XXS of it (14 Dec), in two files: the first holds all but the 10.7 GiB per_layer_token_embd
    # table, which is the second alone and stays in memory like the one above. Its experts are 13.6 GiB and not even
    # over the layers (0.30 GiB each in layers 0-23, up to 0.42 after), and llama.cpp keeps those of the first N on the
    # CPU: with 18 the card holds 10.4 GiB of weights (16.0 GiB less the token table, 0.3, and those experts, 5.4), as
    # the entry above meant to (its 14 leave 10.2 GiB there) and less than Qwen3.6's IQ3_XXS with 4 (10.9 GiB).
    "qwen/qwen4-35b-a3b-ud-iq3": {
        "name": "Qwen4 35B A3B, smaller (Unsloth)", "note": "UD-IQ3_XXS, 29 GB in two files: Unsloth's own smaller "
                                                            "Qwen4. On trial in the testing ground.",
        "repo": "unsloth/Qwen4-35B-A3B-GGUF",
        "model": {"parts": [{"file": "UD-IQ3_XXS/Qwen4-35B-A3B-UD-IQ3_XXS-00001-of-00002.gguf", "size": 17_214_963_808},
                            {"file": "UD-IQ3_XXS/Qwen4-35B-A3B-UD-IQ3_XXS-00002-of-00002.gguf", "size": 11_520_258_240}]},
        # Its picture part has the very name lmstudio-community's has once kept ("mmproj-Qwen4-35B-A3B-BF16.gguf"), and
        # another size: so the project's name is in it.
        "mmproj": {"file": "mmproj-BF16.gguf", "size": 902_822_144, "as": "mmproj-unsloth-Qwen4-35B-A3B-BF16.gguf"},
        "settings": {"window": 135168, "parallel": 1, "gpu_layers": 99, "n_cpu_moe": 18, "kv_cache": "q8_0",
                     "thinking": "default"},
        "tier": 16, "partly": True, "for": ("everyday",), "quant": "UD-IQ3_XXS", "kv": 41_984,
    },
}


def catalogue(conf: Optional[Mapping[str, Any]] = None) -> Dict[str, Dict[str, Any]]:
    """What can be downloaded: Logos's own shelf, its candidates on trial (``TRIALS``), and the models someone found
    on huggingface.co (``found``)."""
    found = (conf or {}).get("found")
    return {**(found if isinstance(found, dict) else {}), **TRIALS, **CATALOGUE}


def add_found(found: Mapping[str, Any], file: str, picture: bool = True, path: Optional[Path] = None,
              need: Optional[Mapping[str, Any]] = None) -> str:
    """Ask the PC for a model found on huggingface.co (gateway/model_browse.py ``files``): one of the project's model
    files, with its picture part when it has one and ``picture`` is true. Its sizes are the ones Logos read from
    huggingface.co itself; its settings start as those of the first model on the PC, with the window raised to what the
    household's agents need (``need``: model_fit.window_need) when that is more. Returns its id."""
    from gateway import model_browse
    conf = load(path)
    if not conf.get("hash"):
        raise ValueError("Link the PC first.")
    m = next((x for x in found.get("models") or [] if x.get("file") == file), None)
    if not m:
        raise ValueError("That file is not in the project.")
    if m.get("in_parts"):
        raise ValueError("That model is split over several files, which the PC cannot fetch yet.")
    mid = model_browse.model_id(str(found["repo"]), file)
    pic = model_browse.picture_for(found) if picture else None
    base = next(iter(conf.get("models") or []), None) or CATALOGUE["qwen/qwen4-35b-a3b"]["settings"]
    settings = {k: base.get(k) for k in ("window", "parallel", "gpu_layers", "n_cpu_moe", "kv_cache", "thinking") if k in base}
    if need and int(need.get("window_min") or 0) > int(settings.get("window") or 0):
        settings["window"] = int(need["window_min"])
    kept_as = model_browse.picture_name(str(found["repo"]), pic["file"]) if pic else ""
    entry = {"name": file[:-5], "note": f"{m.get('quant') or 'GGUF'}, from {found['repo']}.", "repo": str(found["repo"]),
             "model": {"file": file, "size": int(m["size"])}, "settings": settings,
             **({"mmproj": {"file": pic["file"], "size": int(pic["size"]),
                            **({"as": kept_as} if pic and kept_as != pic["file"] else {})}} if pic else {})}
    clean({"id": mid, "model": DOWNLOAD_DIR + "\\" + file, **settings})          # the id and the path are ones Logos takes
    kept = dict(conf.get("found") or {})
    kept.pop(mid, None)
    kept[mid] = entry
    conf["found"] = dict(list(kept.items())[-MAX_FOUND:])
    if mid not in (conf.get("downloads") or []):
        conf["downloads"] = list(conf.get("downloads") or []) + [mid]
    save(conf, path)
    return mid


def _wanted_files(ids: Any, cat: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    out = []
    cat = CATALOGUE if cat is None else cat
    for mid in ids or []:
        c = cat.get(mid)
        # ``as``: the name to keep it under, for a watcher that knows of it (8, linux.2); an older one keeps the file
        # under its own name and updates itself within minutes. A file in a folder of the project ("UD-IQ3_XXS/...",
        # 14 Dec) is kept under its own name without the folder, by watchers from 12 / linux.5 (an older one skips it
        # and updates itself first).
        for f in entry_files(c) if c else []:
            out.append({"repo": c["repo"], "file": f["file"], "size": f["size"], **({"as": f["as"]} if f.get("as") else {})})
    return out


def ask_download(model_id: str, path: Optional[Path] = None) -> None:
    """Ask the PC to fetch a model from the catalogue. Logos adds it to the models when the files are there."""
    conf = load(path)
    if model_id not in catalogue(conf):
        raise ValueError("That model is not one Logos can ask the PC to download.")
    if not conf.get("hash"):
        raise ValueError("Link the PC first.")
    if model_id not in (conf.get("downloads") or []):
        conf["downloads"] = list(conf.get("downloads") or []) + [model_id]
        save(conf, path)


def cancel_download(model_id: str, path: Optional[Path] = None) -> None:
    """Stop asking: the PC stops fetching, and keeps what it has so asking again goes on from there."""
    conf = load(path)
    if model_id in (conf.get("downloads") or []):
        conf["downloads"] = [d for d in conf["downloads"] if d != model_id]
        save(conf, path)


def _download_view(model_id: str, reported: Mapping[str, Any], paused_for: str = "",
                   cat: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    c = (CATALOGUE if cat is None else cat)[model_id]
    parts = entry_files(c)                         # every part of a split model: the progress is of all of them
    got = sum(min(int((reported.get(_saved(f)) or {}).get("got") or 0), f["size"]) for f in parts)
    states = [_file_state(reported.get(_saved(f)), f) for f in parts]
    problem = next((st for st in states if st in ("no room", "wrong size", "refused")), "")
    state = problem or ("done" if states and all(st == "done" for st in states) else
                        "paused" if "paused" in states else "downloading" if any(states) else "asked")
    return {"id": model_id, "name": c["name"], "got": got, "size": sum(f["size"] for f in parts), "state": state,
            **({"game": paused_for} if state == "paused" else {})}


def _file_state(reported: Optional[Mapping[str, Any]], f: Mapping[str, Any]) -> str:
    """What the PC said of one file; "done" only with the size the catalogue gives for it (14 Dec): a file of that
    name and another size is not the one asked for."""
    state = str((reported or {}).get("state") or "")
    if state == "done" and int((reported or {}).get("got") or 0) != int(f["size"]):
        return "wrong size"
    return state


def config_path(env: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if env is None else env
    base = env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME", str(Path.home())), ".config")
    return Path(base) / "logos" / CONFIG_FILE


def seen_path(path: Optional[Path] = None) -> Path:
    """What the watcher last reported, apart from the settings (so its calls never write over a change)."""
    path = path or config_path()
    return path.with_name(path.stem + "-seen.json")


def load(path: Optional[Path] = None) -> Dict[str, Any]:
    try:
        data = json.loads((path or config_path()).read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def thinking_levels(path: Optional[Path] = None) -> Dict[str, str]:
    """Each model's ``thinking`` on the PC, for those not set to ``default``: the model guard lets it stand over
    the agent's own ask (gateway/model_guard.py fix_reasoning)."""
    out = {}
    for m in load(path).get("models") or []:
        th = str(m.get("thinking") or "default") if isinstance(m, dict) else "default"
        if th != "default" and th in THINKING and m.get("id"):
            out[str(m["id"])] = th
    return out


def save(data: Mapping[str, Any], path: Optional[Path] = None) -> None:
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)
    os.chmod(path, 0o600)


# ── one model's settings ─────────────────────────────────────────────────────────────────────

def _int(v: Any, name: str, low: int, high: int) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise ValueError(f"{name}: a number is needed")
    try:
        n = int(v)
    except ValueError:
        raise ValueError(f"{name}: a number is needed") from None
    if not low <= n <= high:
        raise ValueError(f"{name}: between {low} and {high}")
    return n


def _gguf(v: Any, name: str, needed: bool) -> str:
    s = str(v or "").strip()
    if not s:
        if needed:
            raise ValueError(f"{name}: the model file is needed")
        return ""
    if len(s) > 400 or _BAD_PATH.search(s) or not s.lower().endswith(".gguf"):
        raise ValueError(f"{name}: a path to a .gguf file, without quotes or special characters")
    # A Linux path starts with "/": in one, a backslash is not part of a folder's name but an escape to whatever
    # reads the command line, and ".." or "//" have no place in a whole path.
    if s.startswith("/") and ("\\" in s or "/../" in s or "//" in s):
        raise ValueError(f"{name}: a path to a .gguf file, without quotes or special characters")
    return s


def clean(entry: Mapping[str, Any]) -> Dict[str, Any]:
    """One model's settings, checked. Raises ValueError with words for the person."""
    if not isinstance(entry, Mapping):
        raise ValueError("a model's settings are needed")
    mid = str(entry.get("id") or "").strip()
    if not _ID.fullmatch(mid):
        raise ValueError("id: letters, digits and . _ / - only, at most 80")
    thinking = str(entry.get("thinking") or "default")
    if thinking not in THINKING:
        raise ValueError("thinking: one of " + ", ".join(THINKING))
    kv = str(entry.get("kv_cache") or "q8_0")
    if kv not in KV_CACHE:
        raise ValueError("kv_cache: one of " + ", ".join(KV_CACHE))
    moe = entry.get("n_cpu_moe")
    return {
        "id": mid,
        "model": _gguf(entry.get("model"), "model", True),
        "mmproj": _gguf(entry.get("mmproj"), "mmproj", False),
        "window": _int(entry.get("window", 135168), "window", *RANGES["window"]),
        "parallel": _int(entry.get("parallel", 1), "parallel", *RANGES["parallel"]),
        "gpu_layers": _int(entry.get("gpu_layers", 99), "gpu_layers", *RANGES["gpu_layers"]),
        "n_cpu_moe": None if moe in (None, "") else _int(moe, "n_cpu_moe", *RANGES["n_cpu_moe"]),
        "kv_cache": kv,
        "thinking": thinking,
    }


def clean_all(entries: Any) -> List[Dict[str, Any]]:
    if not isinstance(entries, list) or len(entries) > MAX_MODELS:
        raise ValueError(f"a list of at most {MAX_MODELS} models is needed")
    out = [clean(e) for e in entries]
    ids = [e["id"] for e in out]
    if len(set(ids)) != len(ids):
        raise ValueError("two models have the same id")
    return out


def revision(conf: Mapping[str, Any]) -> str:
    """Changes whenever the models' settings do: what the watcher compares with what it last applied."""
    return hashlib.sha256(json.dumps(conf.get("models") or [], sort_keys=True).encode()).hexdigest()[:16]


# ── the store ────────────────────────────────────────────────────────────────────────────────

class Stale(Exception):
    """The list changed since the page read it (a download finished, or another admin saved)."""


def set_models(entries: Any, path: Optional[Path] = None, expect: Optional[str] = None) -> Dict[str, Any]:
    conf = load(path)
    # 7 Dec review: a save made from an older copy of the list would drop what was added since.
    if expect is not None and expect != revision(conf):
        raise Stale()
    conf["models"] = clean_all(entries)
    save(conf, path)
    return conf


def put_model(entry: Mapping[str, Any], path: Optional[Path] = None) -> Dict[str, Any]:
    """Add a model, or replace the one with the same id."""
    one = clean(entry)
    conf = load(path)
    models = [m for m in conf.get("models") or [] if m.get("id") != one["id"]] + [one]
    return set_models(models, path)


def set_setting(model_id: str, setting: str, value: Any, path: Optional[Path] = None) -> Dict[str, Any]:
    """One setting of one model changed in place (the list keeps its order), checked as any change is. ValueError
    when the model is not on the list or the value is not one the page takes."""
    if setting not in CONFIG_FIELDS:
        raise ValueError(f"{setting} is not a setting of a model")
    conf = load(path)
    models = [dict(m) for m in conf.get("models") or []]
    i = next((n for n, m in enumerate(models) if m.get("id") == model_id), None)
    if i is None:
        raise ValueError(f"{model_id} is not on the PC's list")
    models[i][setting] = value
    return set_models(models, path)


def config_facts(entry: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """How one model runs on the PC: its settings and its files' names (never their folders), with ``hash``, a short
    sha256 of them that changes whenever any does. None for a model that is not on the PC's list."""
    if not isinstance(entry, Mapping) or not entry.get("id"):
        return None
    facts: Dict[str, Any] = {k: entry.get(k) for k in CONFIG_FIELDS}
    for k in ("model", "mmproj"):
        facts[k] = re.split(r"[\\/]", str(entry.get(k) or ""))[-1]
    facts["hash"] = hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()[:12]
    return facts


def config_of(model_id: str, path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """:func:`config_facts` of the model with that id on the PC's list now (None when it is not there)."""
    return config_facts(next((m for m in load(path).get("models") or [] if m.get("id") == model_id), None))


def applied_now(path: Optional[Path] = None, now: Optional[float] = None) -> bool:
    """Whether the PC runs the list as it is now: its watcher was heard lately, reports the list's revision as the one
    it applied (it rewrote llama-swap's config and restarted it) and llama-swap running."""
    conf, seen = load(path), load(seen_path(path))
    now = time.time() if now is None else now
    heard = isinstance(seen.get("at"), (int, float)) and now - float(seen["at"]) <= QUIET_AFTER
    return bool(heard and seen.get("applied") == revision(conf) and seen.get("running")
                and int(seen.get("restart") or 0) >= int(conf.get("restart") or 0))


def remove_model(model_id: str, path: Optional[Path] = None) -> Dict[str, Any]:
    conf = load(path)
    return set_models([m for m in conf.get("models") or [] if m.get("id") != model_id], path)


def set_notify(on: bool, path: Optional[Path] = None) -> Dict[str, Any]:
    """Whether the watcher shows notices on the PC. Not part of ``revision``: nothing restarts."""
    conf = load(path)
    conf["notify"] = bool(on)
    save(conf, path)
    return conf


def ask_restart(path: Optional[Path] = None) -> int:
    conf = load(path)
    conf["restart"] = int(conf.get("restart") or 0) + 1
    save(conf, path)
    return conf["restart"]


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token(path: Optional[Path] = None, os_name: Optional[str] = None, first: bool = False) -> str:
    """Link the PC (or link it again): a new token, returned once. Only its hash is kept. ``os_name`` ('windows' or
    'linux') is what the line was asked for: what the PC is taken to be until its watcher has called. With one
    given, what the PC before reported is forgotten, since it may be another computer. What the machine has is
    forgotten with every new token (the watcher says it again in its first call), so the first model is never
    chosen for the computer linked before. ``first``: also download the model that fits the PC best, once it has
    said what it has (``_first_download``)."""
    if os_name is not None and os_name not in OS:
        raise ValueError("Windows or Linux.")
    conf = load(path)
    token = secrets.token_urlsafe(32)
    conf.update(hash=_hash(token), since=int(time.time()))
    conf.pop("first", None)
    if first:
        conf["first"] = True
    seen = load(seen_path(path))
    if any(k in seen for k in ("hardware", "hardware_at", "first_at")):
        save({k: v for k, v in seen.items() if k not in ("hardware", "hardware_at", "first_at")}, seen_path(path))
    if os_name:
        if os_name != pc_os(conf, load(seen_path(path))):
            try:
                seen_path(path).unlink()
            except OSError:
                pass
        conf["os"] = os_name
    save(conf, path)
    return token


def unlink(path: Optional[Path] = None) -> None:
    conf = load(path)
    for k in ("hash", "since", "first"):
        conf.pop(k, None)
    save(conf, path)
    try:
        seen_path(path).unlink()
    except OSError:
        pass


def token_ok(conf: Mapping[str, Any], header: str) -> bool:
    if not conf.get("hash"):
        return False
    scheme, _, token = (header or "").partition(" ")
    return scheme.lower() == "bearer" and bool(token) and hmac.compare_digest(_hash(token.strip()), str(conf["hash"]))


def _report(body: Mapping[str, Any]) -> Dict[str, Any]:
    """What the watcher said about the PC, cut to what Logos shows (never trusted for anything else)."""
    files = []
    for f in (body.get("files") or [])[:MAX_FILES]:
        if isinstance(f, Mapping) and isinstance(f.get("path"), str) and not _BAD_PATH.search(f["path"]):
            try:
                files.append({"path": f["path"][:400], "size": int(f.get("size") or 0)})
            except (TypeError, ValueError):
                continue
    downloads = []
    for d in (body.get("downloads") or [])[:20]:
        if isinstance(d, Mapping) and isinstance(d.get("file"), str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,150}\.gguf", d["file"]):
            try:
                downloads.append({"file": d["file"], "got": max(0, int(d.get("got") or 0)),
                                  "state": d.get("state") if d.get("state") in DOWNLOAD_STATES else ""})
            except (TypeError, ValueError):
                continue
    return {"at": int(time.time()), "files": files, "downloads": downloads,
            "applied": str(body.get("applied") or "")[:32],
            "restart": int(body.get("restart") or 0) if str(body.get("restart") or "0").lstrip("-").isdigit() else 0,
            "running": bool(body.get("running")), "game": str(body.get("game") or "")[:80],
            # Downloads wait while a game runs (watcher 5): the game they wait for.
            "paused_for": str(body.get("paused_for") or "")[:80],
            "error": str(body.get("error") or "")[:300], "watcher": str(body.get("watcher") or "")[:20],
            "update_error": str(body.get("update_error") or "")[:300],
            # Why the PC could not show a notice (watcher 9 / linux.3), shown on the page.
            "notice_error": _CTRL.sub("", str(body.get("notice_error") or ""))[:160],
            # Why the watcher could not repair its own scheduled task (watcher 11), shown on the page.
            "task_error": _CTRL.sub("", str(body.get("task_error") or ""))[:300],
            # A Linux watcher: the folder its downloads go to (checked; '' from a Windows one, whose folder is fixed).
            "models_dir": _linux_dir(body.get("models_dir")),
            # The llama.cpp build the PC runs, when its watcher says (the testing ground keeps it with each night).
            "build": re.sub(r"[^A-Za-z0-9._ +-]", "", str(body.get("build") or ""))[:60],
            # What the machine has (watcher 8, linux.2; sent at start and hourly): bounded numbers and short plain
            # names (gateway/model_fit.py hardware). None when this call said nothing of it.
            "hardware": model_fit.hardware(body.get("hardware")) if "hardware" in body else None}


def sync(body: Mapping[str, Any], path: Optional[Path] = None, need: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """The watcher's call: keep what it reported, answer what the PC should run. ``need``: the window the household's
    agents need (model_fit.window_need), for the first download."""
    conf = load(path)
    report = _report(body if isinstance(body, Mapping) else {})
    served = served_for(pc_os(conf, report))            # the Python watcher's version and hash for a Linux PC
    prev = load(seen_path(path))
    behind = _behind(report, prev, served["version"])
    if behind:
        report["behind"] = behind
    # What the machine has is said rarely: kept from the call that said it (checked again as it is read back).
    if report["hardware"] is not None:
        report["hardware_at"] = report["at"]
    else:
        report["hardware"] = model_fit.hardware(prev.get("hardware"))
        if report["hardware"] is not None and isinstance(prev.get("hardware_at"), int):
            report["hardware_at"] = prev["hardware_at"]
    # Its first call since it was linked: what the wait for what it has is counted from (``first_offer``).
    since = conf.get("since") if isinstance(conf.get("since"), int) else 0
    report["first_at"] = prev["first_at"] if isinstance(prev.get("first_at"), int) and since <= prev["first_at"] <= report["at"] else report["at"]
    # What runs on the PC now, when the watcher looked this time (watcher 5); otherwise what it saw last.
    # Watcher 7 adds which programs it counts as games at that moment (running_games, same rules as the game it pauses for).
    looked = isinstance(body, Mapping) and "running_now" in body
    if looked:
        report.update(running_now=_names(body.get("running_now"), MAX_RUNNING_NOW), running_now_at=report["at"],
                      running_games=_names(body.get("running_games"), MAX_RUNNING_NOW))
    elif isinstance(prev.get("running_now"), list):
        report.update(running_now=_names(prev["running_now"], MAX_RUNNING_NOW), running_now_at=prev.get("running_now_at"),
                      running_games=_names(prev.get("running_games"), MAX_RUNNING_NOW))
    # Every game the PC names (the one it pauses for, on every call; all it counts, when it looked) is remembered.
    gone = _unlisted(conf, report["at"])
    if gone:
        report["running_games"] = [n for n in report.get("running_games", []) if n.lower() not in gone]
    counted = [n for n in _names([report["game"]] + (report.get("running_games", []) if looked else []), MAX_RUNNING_NOW + 1)
               if n.lower() not in gone]
    report["seen_games"] = _seen_games(prev.get("seen_games"), counted, list(conf.get("games") or []), report["at"])
    save(report, seen_path(path))   # its own file: a call never writes over a change
    conf = _finish_downloads(conf, report, path)
    if conf.get("first"):
        conf = _first_download(conf, report, path, need)
    # "watcher" is a version and a hash, never script text: the file itself is only ever the repo's, fetched
    # by the watcher from SCRIPT_PATHS and checked against this hash.
    return {"models": conf.get("models") or [], "revision": revision(conf), "restart": int(conf.get("restart") or 0),
            "downloads": _wanted_files(conf.get("downloads"), catalogue(conf)), "watcher": served,
            # Watcher 5: process names that are games, or never one, besides its own rules, and "look now" (a count,
            # as restart). A watcher before 5 does not read these fields.
            "games": list(conf.get("games") or []), "not_games": list(conf.get("not_games") or []),
            "look": int(conf.get("look") or 0),
            # Watcher 8 / linux.2: Logos does not know what the machine has (a new link, or a watcher that was
            # older when it started): say it on the next call instead of within the hour.
            "need_hardware": report["hardware"] is None,
            # Watcher 9 / linux.3: show a notice on the PC when the model stops for a game and comes back (on unless set off).
            "notify": conf.get("notify") is not False}


def _finish_downloads(conf: Dict[str, Any], report: Mapping[str, Any], path: Optional[Path]) -> Dict[str, Any]:
    """A download whose files are all on the PC becomes a model, with the catalogue's settings, and is no longer
    asked for. A model with that name already is left as its people set it. The paths are Logos's own (the folder
    the watcher downloads into and the catalogue's file names), never a file path the PC reported. For a Linux PC
    that folder is in someone's home, so it is the one its watcher names (``models_dir``, checked by ``_linux_dir``
    and again by ``clean``); until it has named one, nothing is finished."""
    reported = {d["file"]: d for d in report.get("downloads") or []}
    os_name, folder = pc_os(conf, report), str(report.get("models_dir") or "")
    if os_name == "linux" and not folder:
        return conf
    for mid in list(conf.get("downloads") or []):
        c = catalogue(conf).get(mid)
        # Every file, each part of a split model too, there and of its full size.
        if c and not all(_file_state(reported.get(_saved(f)), f) == "done" for f in entry_files(c)):
            continue
        if c and not any(m.get("id") == mid for m in conf.get("models") or []):
            put_model({"id": mid, "model": _download_path(os_name, folder, _saved(model_parts(c)[0])),
                       "mmproj": _download_path(os_name, folder, _saved(c["mmproj"])) if c.get("mmproj") else "",
                       **settings_for(c, model_fit.hardware(report.get("hardware")))}, path)
        conf = load(path)
        conf["downloads"] = [d for d in conf.get("downloads") or [] if d != mid]
        save(conf, path)
    return conf


def first_offer(conf: Mapping[str, Any], seen: Mapping[str, Any], now: float,
                need: Optional[Mapping[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """The first model of a newly linked PC: None once it has a model or one is asked for (or it is not linked), else
    {state, id, wanted} (``model_fit.first_offer``): 'waiting' until the PC has said what it has, then 'ready' with
    the shelf's best fit for it; 'fallback' with the smallest when it has not said FIRST_WAIT seconds after its first
    call since it was linked. ``wanted``: the link asked for that model to be downloaded too. ``need``: the window the
    agents need: an entry whose window is big enough comes first, and ``small`` says when none is."""
    if not conf.get("hash") or conf.get("models") or conf.get("downloads"):
        return None
    first_at, since = seen.get("first_at"), conf.get("since") if isinstance(conf.get("since"), int) else 0
    waited = now - first_at if isinstance(first_at, int) and first_at >= since else None
    out = model_fit.first_offer(shelf(conf, seen, need), model_fit.hardware(seen.get("hardware")) is not None, waited)
    return {**out, "wanted": bool(conf.get("first"))}


def _first_download(conf: Dict[str, Any], report: Mapping[str, Any], path: Optional[Path],
                    need: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """The link asked for the first model to be downloaded too: once the PC has said what it has, the one that fits
    it best is asked for (in the answer to this same call). Never before, and never a guess: a PC that does not
    say is offered the smallest on the page, and the person chooses. Asked once: choosing a model ends it."""
    offer = first_offer(conf, report, report["at"], need)
    if offer and offer["state"] in ("waiting", "fallback"):
        return conf
    conf = load(path)
    conf.pop("first", None)
    if offer and offer["state"] == "ready" and not conf.get("models") and not conf.get("downloads"):
        conf["downloads"] = [offer["id"]]
    save(conf, path)
    return conf


def _here(conf: Mapping[str, Any], seen: Mapping[str, Any]) -> List[int]:
    """The sizes of the model files the PC's own list names, as the PC reported them: what is known to run there."""
    named = {str(m.get("model") or "").lower() for m in conf.get("models") or []}
    return sorted(int(f.get("size") or 0) for f in group_parts(seen.get("files")) if str(f.get("path") or "").lower() in named)


def model_facts(conf: Mapping[str, Any], seen: Mapping[str, Any], need: Optional[Mapping[str, Any]] = None) -> Dict[str, Dict[str, Any]]:
    """For each model on the PC's list: the size of its files as the PC reported them (None when it did not list
    them) and how it fits the machine with the window it has (gateway/model_fit.py)."""
    sizes = {str(f.get("path") or "").lower(): int(f.get("size") or 0) for f in group_parts(seen.get("files"))}
    hw, cat, out = model_fit.hardware(seen.get("hardware")), catalogue(conf), {}
    for m in conf.get("models") or []:
        size = sizes.get(str(m.get("model") or "").lower())
        picture = sizes.get(str(m.get("mmproj") or "").lower()) if m.get("mmproj") else 0
        if size:
            fit = model_fit.rate(size, picture or 0, int(m.get("window") or 0), hw, kv_cache=str(m.get("kv_cache") or "q8_0"),
                                 kv=(cat.get(str(m.get("id"))) or {}).get("kv"), experts=m.get("n_cpu_moe") is not None)
        else:
            fit = {"code": "unknown", "words": model_fit.WORDS["unknown"]}
        out[str(m.get("id"))] = {"size": size + (picture or 0) if size else None, "fit": fit,
                                 "window_mark": model_fit.window_mark(int(m.get("window") or 0), need)}
    return out


def settings_for(c: Mapping[str, Any], hw: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """The settings a downloaded model is added with on this PC: the catalogue's, except for a dense model (one
    with ``layers``) that fits the card only in part. That one gets as many of its layers on the card as the card
    has room for beside the window and the picture part, so "partly on the processor" is how it is loaded and not
    an overflow. A mixture of experts keeps the catalogue's own split (``n_cpu_moe``), except on a card that has
    room for all of it (11 Dec: a 32 or 48 GB card): there none of its experts stay on the processor."""
    s = dict(c.get("settings") or {})
    layers, size = c.get("layers"), model_size(c)
    picture = int(c["mmproj"]["size"]) if c.get("mmproj") else 0
    fit = model_fit.rate(size, picture, int(s.get("window") or 0), hw, kv_cache=str(s.get("kv_cache") or "q8_0"), kv=c.get("kv"))
    if s.get("n_cpu_moe") is not None:
        if fit["code"] == "gpu":
            s["n_cpu_moe"] = None
        elif (model_fit.card_memory(hw) or MOE_TUNED) < MOE_TUNED:
            s["n_cpu_moe"] = 99        # a smaller card than the split was worked out on: every expert in memory
        return s
    if layers and fit["code"] == "split":
        room = model_fit.card_memory(hw) - (fit["needed"] - size)
        s["gpu_layers"] = max(0, min(int(layers), int(layers * room / size)))
    return s


def shelf_entry(mid: str, c: Mapping[str, Any], conf: Mapping[str, Any], seen: Mapping[str, Any],
                need: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """One model on offer, with the facts its card shows and how it fits this PC with the window it is added with."""
    size = model_size(c)
    picture = int(c["mmproj"]["size"]) if c.get("mmproj") else 0
    s = c.get("settings") or {}
    fit = model_fit.rate(size, picture, int(s.get("window") or 0), model_fit.hardware(seen.get("hardware")),
                         kv_cache=str(s.get("kv_cache") or "q8_0"), kv=c.get("kv"), here=_here(conf, seen), download=size + picture,
                         experts=s.get("n_cpu_moe") is not None)
    return {"id": mid, "name": c["name"], "note": c["note"], "size": size + picture,
            "have": any(m.get("id") == mid for m in conf.get("models") or []),
            "repo": c["repo"], "quant": c.get("quant") or "", "window": int(s.get("window") or 0), "sees_photos": bool(picture),
            "tier": c.get("tier"), "for": [*c.get("for", ()), *(["photos"] if picture else [])], "fit": fit,
            "window_mark": model_fit.window_mark(int(s.get("window") or 0), need)}


def shelf(conf: Mapping[str, Any], seen: Mapping[str, Any], need: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """Logos's own models on offer. Once the PC has said what it has: what fits its graphics card, and the mixtures
    of experts it runs with their experts in memory, first (the largest first), then what runs partly on the
    processor, and what is too large last. Until then, in the order kept here. With ``need`` (the window the household's
    agents need), an entry whose window is too small for them goes after the rest."""
    rows = [shelf_entry(k, c, conf, seen, need) for k, c in CATALOGUE.items()]
    if model_fit.hardware(seen.get("hardware")) is None:
        return rows
    order = {r["id"]: i for i, r in enumerate(rows)}
    return sorted(rows, key=lambda r: (r.get("window_mark") == "small", model_fit.sort_key(r["fit"], order[r["id"]])))


# ── the computer Logos itself runs on (22 Dec) ────────────────────────────────────────────────────────────────
# Before any PC is linked, the set-up can already say what the computer Logos runs on would manage: its graphics
# card, memory and free disk are read here with the Linux watcher's own reading (the same file a linked computer
# runs, so both are judged from the same figures), and the shelf is rated for it exactly as for a linked PC.
# Once a computer is linked, here or elsewhere, what its own watcher reports is what counts (``view``).
HOST_KEEP_S = 60.0
_host: Dict[str, Any] = {}


def host_hardware(now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """What this computer has, as a watcher would report it ({gpus, memory, disk_free, threads}), or None when it
    cannot be read (not Linux, or the watcher file is not here). Kept HOST_KEEP_S seconds. Never raises."""
    now = time.monotonic() if now is None else now
    if _host and now - _host["at"] < HOST_KEEP_S:
        return _host["hw"]
    hw: Optional[Dict[str, Any]] = None
    try:
        if sys.platform.startswith("linux"):
            import importlib.util
            spec = importlib.util.spec_from_file_location("logos_gpu_watch_here", SCRIPT_DIR / WATCHER_FILES["linux"])
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)                      # constants and functions only: its loop is under __main__
            hw = mod.hardware(models_dir=str(Path.home()))
    except Exception as e:
        logger.info("model pc: this computer's hardware was not read (%s)", type(e).__name__)
    _host.update(at=now, hw=hw)
    return hw


def here_view(need: Optional[Mapping[str, Any]] = None, raw: Any = ...) -> Dict[str, Any]:
    """What the computer Logos runs on has, and the shelf's best fit for it: {known, hardware, first: {state, id,
    small?}, model: the shelf row}. ``known`` false when it could not be read or its memory is not known."""
    raw = host_hardware() if raw is ... else raw
    hw = model_fit.hardware(raw)
    if hw is None or hw.get("memory") is None:
        return {"known": False}
    rows = shelf({}, {"hardware": raw}, need)
    first = model_fit.first_offer(rows, True, None)
    if first.get("state") not in ("ready", "none"):           # a card whose memory is not known: nothing is said
        return {"known": False}
    return {"known": True, "hardware": hw, "first": first,
            "model": next((r for r in rows if r["id"] == first.get("id")), None)}


def rated_files(found: Dict[str, Any], conf: Mapping[str, Any], seen: Mapping[str, Any],
                need: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """A project's files (gateway/model_browse.py ``files``) with how each fits this PC, and which two or three to
    offer first. The window is the one the model would be added with: that of the first model on the PC, or what the
    household's agents need (``need``) when that is more (``raised``)."""
    from gateway import model_browse
    base = next(iter(conf.get("models") or []), None) or CATALOGUE["qwen/qwen4-35b-a3b"]["settings"]
    window, kv_cache = int(base.get("window") or 135168), str(base.get("kv_cache") or "q8_0")
    raised = bool(need) and int(need.get("window_min") or 0) > window
    if raised:
        window = int(need["window_min"])
    pic = model_browse.picture_for(found)
    picture = int(pic["size"]) if pic else 0
    hw, here = model_fit.hardware(seen.get("hardware")), _here(conf, seen)
    for m in found.get("models") or []:
        m["fit"] = model_fit.rate(int(m["size"]), picture, window, hw, kv_cache=kv_cache, here=here, download=int(m["size"]) + picture)
    first = model_fit.recommend(found.get("models") or [], lambda m: m["fit"])
    for m in found.get("models") or []:
        m["recommended"] = m["file"] in first
    return {**found, "window": window, "picture_size": picture, "here": here, **({"raised": True} if raised else {})}


def view(path: Optional[Path] = None, now: Optional[float] = None, need: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """For the Models page and the command line: never the token or its hash. ``need``: the window the household's
    agents need (model_fit.window_need, with whose it is), which marks what is too small for them."""
    conf = load(path)
    seen = load(seen_path(path))
    now = time.time() if now is None else now
    rev, restart = revision(conf), int(conf.get("restart") or 0)
    heard = bool(seen.get("at")) and now - int(seen["at"]) <= QUIET_AFTER
    has_models = bool(conf.get("models"))
    os_name = pc_os(conf, seen)
    served = served_for(os_name)["version"]
    return {"linked": bool(conf.get("hash")), "since": conf.get("since"), "os": os_name,
            "models": conf.get("models") or [], "revision": rev,
            "heard": heard, "seen_at": seen.get("at"),
            "applied": bool(seen) and (not has_models or seen.get("applied") == rev) and int(seen.get("restart") or 0) >= restart,
            "running": bool(seen.get("running")), "game": seen.get("game") or "", "error": seen.get("error") or "",
            "files": group_parts(seen.get("files")), "watcher": seen.get("watcher") or "",
            "watcher_served": served, "watcher_state": _watcher_state(seen, served, heard, now),
            "watcher_error": seen.get("update_error") or "",
            "notify": conf.get("notify") is not False, "notice_error": seen.get("notice_error") or "",
            "task_error": seen.get("task_error") or "",
            "downloads": [_download_view(d, {x["file"]: x for x in seen.get("downloads") or []}, str(seen.get("paused_for") or ""),
                                         catalogue(conf))
                          for d in conf.get("downloads") or [] if d in catalogue(conf)],
            "games": list(conf.get("games") or []), "not_games": list(conf.get("not_games") or []),
            "running_now": seen.get("running_now") or [], "running_now_at": seen.get("running_now_at"),
            "running_games": seen.get("running_games") or [], "seen_games": seen.get("seen_games") or [],
            "look": int(conf.get("look") or 0),
            "hardware": model_fit.hardware(seen.get("hardware")), "hardware_at": seen.get("hardware_at"),
            "facts": model_facts(conf, seen, need),
            "catalogue": shelf(conf, seen, need),
            "need": dict(need) if need else None,
            # The first model of a newly linked PC (11 Dec): waits for what the PC has, then the best fit.
            "first": first_offer(conf, seen, now, need),
            "choices": {"thinking": list(THINKING), "kv_cache": list(KV_CACHE)}}


def load_hold(path: Optional[Path] = None, now: Optional[float] = None) -> str:
    """Why the model must not be loaded on the PC right now ("" when it may be): a game runs there, or the watcher
    that would pause the model for one has been silent for more than ``model_pc_watch.SILENT_AFTER``.
    No PC linked, or one that never reported: "" (nothing known, nothing to wait for). Used by the start-up of
    agents (deploy, ``scripts/logos-agent up``) and ``scripts/logos-models local load``; a person's message,
    the model guard and the testing ground load by their own rules."""
    from gateway import model_pc_watch
    conf, seen = load(path), load(seen_path(path))
    if not conf.get("hash") or not seen.get("at"):
        return ""
    now = time.time() if now is None else now
    silent = now - float(seen["at"])
    if silent > model_pc_watch.SILENT_AFTER:
        return (f"the model PC's watcher has not reported for {int(silent // 60)} min, "
                "so a game could be running")
    game = _CTRL.sub("", str(seen.get("game") or "")).strip()
    if game:
        return f"a game ({game}) is running on the model PC"
    return ""


# ── the summary the set-up scripts print ─────────────────────────────────────────────────────

def _words(v: Any) -> str:
    return " ".join(_CTRL.sub("", str(v)).split())[:200]


def _gb(n: Any) -> str:
    return f"{int(n or 0) / 2 ** 30:.1f} GB"


def hardware_words(hw: Optional[Mapping[str, Any]]) -> str:
    """What the PC has, in one line (the page's ``hardwareWords``); '' until it has said."""
    if not hw:
        return ""
    gpus = hw.get("gpus") or []
    cards = [f"{g['name']} with {round(g['memory'] / 2 ** 30)} GB" if g.get("memory") else f"{g['name']} (its memory is not known)"
             for g in gpus]
    parts = cards or ["no graphics card"]
    if hw.get("memory"):
        parts.append(f"{round(hw['memory'] / 2 ** 30)} GB of memory")
    if hw.get("disk_free") is not None:
        parts.append(f"{round(hw['disk_free'] / 2 ** 30)} GB free for models")
    return ", ".join(parts)


def _model_sentence(v: Mapping[str, Any], conf: Mapping[str, Any]) -> str:
    cat = catalogue(conf)
    name = lambda i: str((cat.get(i) or {}).get("name") or i)
    if v.get("models"):
        return "Logos already has a model for this PC: " + ", ".join(str(m.get("name") or m.get("id")) for m in v["models"]) + "."
    rows = {r["id"]: r for r in v.get("catalogue") or []}
    if v.get("downloads"):
        d = v["downloads"][0]
        n, size = name(d["id"]), _gb(d.get("size"))
        st = d.get("state")
        if st in ("downloading", "asked"):
            return f"Logos chose {n} ({size}) for this PC. It is downloading now: {d.get('got', 0) / 2 ** 30:.1f} of {size}."
        if st == "paused":
            return f"Logos chose {n} ({size}) for this PC. It waits while {d.get('game') or 'a game'} runs."
        if st == "no room":
            return f"Logos chose {n} ({size}), but the disk has no room for it."
        if st == "done":
            return f"Logos chose {n}: it is downloaded, and Logos is adding it."
        return f"Logos chose {n}, but its download went wrong: see the Logos page."
    first = v.get("first")
    if first:
        st = first.get("state")
        if st == "ready":
            r = rows.get(first.get("id")) or {}
            return f"Logos suggests {name(first.get('id'))} ({_gb(r.get('size'))}) for this PC: press Download on the Logos page."
        if st == "waiting":
            return "Logos is waiting for the watcher to say what this PC has."
        if st == "none":
            return "None of the models Logos offers fits this PC: find one on the Logos page."
        if st == "fallback":
            return f"Logos could not tell what this PC has, so it suggests the smallest: {name(first.get('id'))}."
    return ""


def status(path: Optional[Path] = None, now: Optional[float] = None) -> Dict[str, Any]:
    """For the set-up scripts' closing summary: whether the watcher has called, what the PC has and which model Logos
    chose. Words only, cut and free of control characters. Reads, never writes."""
    v = view(path, now)
    conf = load(path)
    heard = bool(v["heard"])
    first = v.get("first")
    return {"heard": heard, "done": heard and not (first and first.get("state") == "waiting"),
            "pc": _words(hardware_words(v.get("hardware"))),
            "watcher": "running: Logos has heard from it." if heard else "started, but Logos has not heard from it yet.",
            "model": _words(_model_sentence(v, conf))}


# ── the HTTP side ────────────────────────────────────────────────────────────────────────────

async def _need(request: Any) -> Optional[Dict[str, Any]]:
    """The window the household's agents need (gateway/model_stats.py household_need), None when not known. Never fails."""
    try:
        from gateway import model_stats
        return await model_stats.household_need(request.app)
    except Exception:
        return None


async def handle_sync(request: Any) -> Any:
    """POST /api/v2/model-pc/sync — the watcher on the model PC. Its own token; anything else: 404."""
    from aiohttp import web
    path = request.app["model_pc_path"]
    if not token_ok(load(path), request.headers.get("Authorization", "")):
        raise web.HTTPNotFound()
    try:
        body = await request.json()
    except ValueError:
        body = {}
    need = await _need(request)
    return web.json_response(await asyncio.to_thread(sync, body if isinstance(body, dict) else {}, path, need))


async def handle_status(request: Any) -> Any:
    """GET /api/v2/model-pc/status — what the set-up scripts print at the end. The PC's own token; anything else: 404.
    Read only: it never saves anything."""
    from aiohttp import web
    path = request.app["model_pc_path"]
    if not token_ok(load(path), request.headers.get("Authorization", "")):
        raise web.HTTPNotFound()
    return web.json_response(await asyncio.to_thread(status, path))


@rbac.require_admin("models", body=None)
async def handle_get(request: Any) -> Any:
    """GET /api/v2/models/pc — the PC's models and settings, and what the watcher last reported."""
    from aiohttp import web
    need = await _need(request)
    return web.json_response(await asyncio.to_thread(view, request.app["model_pc_path"], None, need))


@rbac.require_admin("models", body=None)
async def handle_here(request: Any) -> Any:
    """GET /api/v2/models/pc/here — what the computer Logos runs on has, and the model that would fit it."""
    from aiohttp import web
    need = await _need(request)
    return web.json_response(await asyncio.to_thread(here_view, need))


@rbac.require_admin("models", body=None)
async def handle_put(request: Any) -> Any:
    """PUT /api/v2/models/pc {models: [...], revision?} — the whole list; the PC applies it within about 10 s.
    With the revision the page read, a list that changed since is refused (409, with the list as it is now)."""
    from aiohttp import web
    path = request.app["model_pc_path"]
    try:
        body = await request.json()
        body = body if isinstance(body, dict) else {}
        expect = body.get("revision")
        await asyncio.to_thread(set_models, body.get("models"), path, None if expect is None else str(expect))
    except Stale:
        return web.json_response({**await asyncio.to_thread(view, path, None, await _need(request)),
                                  "error": "The list changed meanwhile: try again."}, status=409)
    except (ValueError, TypeError) as e:
        return web.json_response({"error": str(e) or "bad request"}, status=400)
    return web.json_response(await asyncio.to_thread(view, path, None, await _need(request)))


@rbac.require_admin("models", body=None)
async def handle_action(request: Any) -> Any:
    """POST /api/v2/models/pc/{action}: restart llama-swap, make (or forget) the PC's token, ask for a download,
    add or remove a game by process name ({name, list: games|not_games}), or ask what runs now (look)."""
    from aiohttp import web
    path, action = request.app["model_pc_path"], request.match_info["action"]
    token, url, os_name, first = None, "", None, False
    if action == "link":                 # the address the PC reaches Logos at, checked before the old token is dropped
        try:
            body = await request.json() if request.can_read_body else {}
        except ValueError:
            body = {}
        body = body if isinstance(body, dict) else {}
        url = str(body.get("url") or "")
        first = body.get("first") is True    # also download the model that fits the PC best, once it has said what it has
        os_name = body.get("os")         # "windows" (also when not said, as before 11 Dec) or "linux"
        if os_name is not None and os_name not in OS:
            return web.json_response({"error": "Windows or Linux."}, status=400)
        if url:
            try:
                setup_line(url, "x" * 20, os_name or "windows")
            except ValueError as e:
                return web.json_response({"error": str(e)}, status=400)
    if action in ("download", "cancel-download"):
        try:
            body = await request.json() if request.can_read_body else {}
            mid = str(body.get("id") or "") if isinstance(body, dict) else ""
            await asyncio.to_thread(ask_download if action == "download" else cancel_download, mid, path)
        except ValueError as e:
            return web.json_response({"error": str(e) or "That was not understood."}, status=400)
    elif action in ("add-game", "remove-game"):
        try:
            body = await request.json() if request.can_read_body else {}
            body = body if isinstance(body, dict) else {}
            await asyncio.to_thread(add_game if action == "add-game" else remove_game, body.get("name"),
                                    str(body.get("list") or "games"), path)
        except ValueError as e:
            return web.json_response({"error": str(e) or "That was not understood."}, status=400)
    elif action == "look":
        await asyncio.to_thread(ask_look, path)
    elif action == "notify":
        try:
            body = await request.json() if request.can_read_body else {}
        except ValueError:
            body = {}
        if not isinstance(body, dict) or not isinstance(body.get("on"), bool):
            return web.json_response({"error": "On or off."}, status=400)
        await asyncio.to_thread(set_notify, body["on"], path)
    elif action == "restart":
        await asyncio.to_thread(ask_restart, path)
    elif action == "link":
        token = await asyncio.to_thread(new_token, path, os_name, first)    # shown now, never again
    elif action == "unlink":
        await asyncio.to_thread(unlink, path)
    else:
        raise web.HTTPNotFound()
    out = await asyncio.to_thread(view, path, None, await _need(request))
    if token:
        out["token"] = token
        if url:
            # Sets the PC up and links it (infra/gpu-pc/logos-pc-setup.ps1, or logos-linux-setup.sh).
            out["line"] = setup_line(url, token, os_name or "windows")
    return web.json_response(out)


def _models_here(path: Optional[Path]) -> List[int]:
    return _here(load(path), load(seen_path(path)))


@rbac.require_admin("models", body=None)
async def handle_find(request: Any) -> Any:
    """GET /api/v2/models/pc/find?q=words — projects with GGUF files on huggingface.co, the most downloaded first;
    ?browse=everyday|photos|small|popular — projects to choose from without a name (model_browse.browse);
    ?shelf=1 — how often the projects of Logos's own shelf were downloaded ({downloads: {project: n}});
    ?repo=owner/name — that project's model files and picture parts, each with how it fits this PC (``fit``) and
    whether it is one to offer first (``recommended``). Only the words typed go to huggingface.co."""
    from aiohttp import web
    from gateway import model_browse
    repo, q = request.query.get("repo") or "", request.query.get("q") or ""
    path = request.app["model_pc_path"]
    try:
        if repo:
            found = await asyncio.to_thread(model_browse.files, repo)
            need = await _need(request)
            return web.json_response(await asyncio.to_thread(lambda: rated_files(found, load(path), load(seen_path(path)), need)))
        if request.query.get("browse"):
            return web.json_response({"results": await asyncio.to_thread(model_browse.browse, request.query["browse"])})
        if request.query.get("shelf"):
            repos = sorted({c["repo"] for c in CATALOGUE.values()})
            return web.json_response({"downloads": await asyncio.to_thread(model_browse.downloads_of, repos)})
        return web.json_response({"results": await asyncio.to_thread(model_browse.search, q)})
    except ValueError as e:
        return web.json_response({"error": str(e)}, status=400)
    except model_browse.Unreachable:
        return web.json_response({"error": "huggingface.co did not answer just now."}, status=502)


@rbac.require_admin("models", body=None)
async def handle_find_download(request: Any) -> Any:
    """POST /api/v2/models/pc/find {repo, file, picture?} — ask the PC to download that file of that project (and
    its picture part). The sizes are read from huggingface.co here, never taken from the page."""
    from aiohttp import web
    from gateway import model_browse
    try:
        body = await request.json()
        body = body if isinstance(body, dict) else {}
        found = await asyncio.to_thread(model_browse.files, body.get("repo"))
        mid = await asyncio.to_thread(add_found, found, str(body.get("file") or ""), body.get("picture") is not False,
                                      request.app["model_pc_path"], await _need(request))
    except ValueError as e:
        return web.json_response({"error": str(e) or "That was not understood."}, status=400)
    except model_browse.Unreachable:
        return web.json_response({"error": "huggingface.co did not answer just now."}, status=502)
    out = await asyncio.to_thread(view, request.app["model_pc_path"], None, await _need(request))
    out["asked"] = mid
    return web.json_response(out)


TRY_QUESTION = "Say hello to this household in one short sentence."


def try_result(out: Mapping[str, Any], seconds: float) -> Dict[str, Any]:
    """What one answered question shows: the model's words, how long it took, and its speed where the server says."""
    msg = ((out.get("choices") or [{}])[0].get("message") or {})
    timings = out.get("timings") if isinstance(out.get("timings"), Mapping) else {}
    tps = timings.get("predicted_per_second")
    return {"ok": True, "model": str(out.get("model") or ""), "answer": str(msg.get("content") or "").strip()[:600],
            "seconds": round(seconds, 1), "tokens_per_s": round(float(tps), 1) if isinstance(tps, (int, float)) and tps > 0 else None}


@rbac.require_admin("models", body=None)
async def handle_try(request: Any) -> Any:
    """POST /api/v2/models/pc/try — one real question to the agents' own local model, to show it answers (the set-up's
    "The AI computer" step, 11 Dec). Through the model guard when the agents use it, so it waits its turn. No tools,
    no memory: nothing of the household is in it. 503 with ``message`` when no model answers."""
    import aiohttp
    from aiohttp import web
    from gateway import model_gateway, testing_ground, agent_chat
    definitions = await asyncio.to_thread(testing_ground._definitions, request.app)
    model = next((d.get("model") or {} for d in definitions.values()
                  if str((d.get("model") or {}).get("provider") or "") in model_gateway.LOCAL_ONLY_PROVIDERS
                  and (d.get("model") or {}).get("default")), None)
    if not model:
        return web.json_response({"ok": False, "message": "No agent here has a local model yet."}, status=503)
    bind = ""
    if model.get("gateway"):
        runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
        bind = await asyncio.to_thread(model_gateway.ModelGateway(runtime).bind_address) if runtime else ""
    url = model_gateway.local_chat_url(model, bind) if bind or not model.get("gateway") else ""
    if not url:
        return web.json_response({"ok": False, "message": "No agent here has a local model yet."}, status=503)
    body = {"model": model["default"], "max_tokens": 120, "reasoning_effort": "none",
            "messages": [{"role": "user", "content": TRY_QUESTION}]}
    started = time.monotonic()
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=240)) as s:
            async with s.post(url, json=body) as r:
                r.raise_for_status()
                out = await r.json()
    except Exception:
        return web.json_response({"ok": False, "message": "The model did not answer."}, status=503)
    return web.json_response(try_result(out, time.monotonic() - started))


# The two scripts the PC needs, served to it by its own Logos so setting a PC up is one pasted line (7 Dec), and
# the two for a Linux computer (11 Dec).
# They are the files in the public repo, with nothing of this household in them, so they need no token; the
# token is in the pasted line and never in what is served.
SCRIPTS = {"setup.ps1": "logos-pc-setup.ps1", "watch.ps1": WATCHER_FILE,
           "linux-setup.sh": "logos-linux-setup.sh", "watch.py": WATCHER_FILES["linux"]}
SCRIPT_PATHS = tuple(f"/api/v2/model-pc/{name}" for name in SCRIPTS)


def setup_line(url: str, token: str, os_name: str = "windows") -> str:
    """The line to paste into PowerShell on the PC (into a terminal, for ``os_name`` 'linux'): fetch the setup
    script from this Logos and run it with Logos's address and the PC's token. The address and the token are
    checked, since they go inside quotes: single quotes, which neither PowerShell nor a Linux shell reads into."""
    url = str(url or "").strip().rstrip("/")
    if not re.fullmatch(r"https?://[A-Za-z0-9.\-\[\]:]+(/[A-Za-z0-9._~/\-]*)?", url):
        raise ValueError("An address like http://192.0.2.10:8091 is needed.")
    if not re.fullmatch(r"[A-Za-z0-9_\-]{20,200}", str(token or "")):
        raise ValueError("That is not a token Logos made.")
    if os_name == "linux":
        return f"curl -fsSL '{url}/api/v2/model-pc/linux-setup.sh' | bash -s -- --url '{url}' --token '{token}'"
    if os_name != "windows":
        raise ValueError("Windows or Linux.")
    return (f"& ([scriptblock]::Create((irm '{url}/api/v2/model-pc/setup.ps1'))) "
            f"-Url '{url}' -Token '{token}'")


async def handle_script(request: Any) -> Any:
    from aiohttp import web
    name = SCRIPTS.get(request.path.rsplit("/", 1)[-1])
    path = SCRIPT_DIR / (name or "")
    if not name or not path.is_file():
        raise web.HTTPNotFound()
    # The file's own bytes, so what the PC fetches has the sha256 the sync answer names (served_watcher).
    return web.Response(body=await asyncio.to_thread(path.read_bytes), content_type="text/plain", charset="utf-8",
                        headers={"Cache-Control": "no-store"})


def register(app: Any, path: Optional[Path] = None) -> None:
    from gateway.auth.middleware import require_csrf
    app["model_pc_path"] = path or config_path()
    app.router.add_post(SYNC_PATH, handle_sync)
    app.router.add_get(STATUS_PATH, handle_status)
    for script in SCRIPT_PATHS:
        app.router.add_get(script, handle_script)
    app.router.add_get("/api/v2/models/pc", handle_get)
    app.router.add_put("/api/v2/models/pc", require_csrf(handle_put))
    app.router.add_post("/api/v2/models/pc/try", require_csrf(handle_try))
    app.router.add_get("/api/v2/models/pc/here", handle_here)
    app.router.add_get("/api/v2/models/pc/find", handle_find)
    app.router.add_post("/api/v2/models/pc/find", require_csrf(handle_find_download))
    app.router.add_post("/api/v2/models/pc/{action}", require_csrf(handle_action))
