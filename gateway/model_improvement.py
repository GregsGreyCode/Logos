"""Model improvement (15 Dec 2026, docs/model-improvement.md): after each test night a strong reviewer model reads the
night's failures, sorts them into patterns, says for each whether it is the model or our setup, and proposes fixes.
The owner approves each on the Models page, and the next test night proves it, with and without.

One optional feature, **off on every install** (Models › Manage › Model improvement). Off: no review runs on either backend,
no with-and-without runs are added to a test night, and the Proposed rows and the Last review line are not shown.
Fixes the owner approved earlier stay as they are (switch them on Model fixes).

- **The reviewer** (``backend``): ``claude-code``, the Claude Code CLI run headless on another machine that has it,
  which reaches this one over ssh (``scripts/logos-model-review remote``); or ``api``, a paid model called from here
  with a key from ``~/.config/logos/models.env`` and a monthly cap of its own. Not through the agents' model gateway:
  that one gives agents only the local model (``model_gateway.BRAIN_STAYS_LOCAL``), and the review needs none of it.
- **What it reads** (:func:`bundle`): the night's record and its result files only, a few lines of the night's own
  log, the profiles in force, the llama.cpp build and the PC's settings for those models. All of it is the testing
  ground's (the bench agent and a made-up household): never a guard log line of the real agents, a brain, a chat
  or mail.
- **What it may propose** (:func:`validate`, in code, whatever the prompt says): one of the fixes the guard applies
  from data (a ``does`` type) for one profile, new or new settings for one it has; numbers only, within set ranges;
  never one keyed to a test question, never one that touches a check or a safety or privacy rule. Anything else
  (code, a rule for the agents, the PC) is a **needs building** item with its evidence, put on the backlog where
  there is one.
- **Proposals** (``model-improvement/proposals.json``): proposed (no effect) → approved or rejected (the owner) →
  proven or dropped (the next test night's with-and-without runs). Approved and proven fixes are in the profiles the
  guard reads (:func:`in_force`).
- **A candidate's settings on the PC** (18 Dec, ``kind: "pc_config"``): one setting of one candidate model on the model
  PC (experts on the CPU, layers on the card, the window, the slots, the KV cache, the thinking level), held to the
  Model PC page's own ranges. Approved, the next test night runs the candidate with it and without it (the PC's list
  changed for that model during the run and put back after, crash-safe: :func:`pc_try`, :func:`pc_restore_pending`),
  and it becomes the model's setting only when it helped (:func:`judge_config`). The agents' own models are never
  changed by it: for them a setting is only ever a suggestion for whoever manages the models.

Stdlib only, apart from the profiles (model_profiles reads YAML).
"""
from __future__ import annotations

import contextlib
import datetime as dt
import difflib
import fcntl
import fnmatch
import json
import logging
import os
import re
import secrets
import time
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

logger = logging.getLogger(__name__)

REPO = Path(__file__).resolve().parent.parent
SETTINGS_FILE = "model-improvement.json"     # in ~/.config/logos
STATE_DIR = "model-improvement"              # proposals.json, reviews/<night>.json, review.log, spend.json
PROMPT_VERSION = "v4"
PROMPT_FILE = REPO / "infra" / "model-review" / f"prompt-{PROMPT_VERSION}.md"
BACKENDS = ("claude-code", "api")
DEFAULT_API_MODEL = "anthropic/claude-sonnet-5-5"
DEFAULT_API_MONTHLY_USD = 3.0
REVIEW_AGE_S = 3 * 86400                     # a night older than this is not reviewed any more
STARTED_KEEP_S = 2 * 3600                    # a review that started and did not finish is tried again after this
MAX_TRIES = 2                                # ...but a night is tried at most this many times (a paid call each)
STATES = ("proposed", "approved", "rejected", "proven", "dropped")
IN_FORCE = ("approved", "proven")
DOES = ("sampling", "presence_penalty", "reasoning_levels", "loop_watch", "image_tokens", "heal_tool_calls")
VERDICTS = ("model", "setup", "unclear")
SETUP_PARTS = ("harness", "template", "sampling", "server", "hardware")
AREAS = ("code", "rule", "pc", "harness", "template", "server", "hardware")
MAX_PATTERNS, MAX_FIXES, MAX_BUILD = 10, 5, 6     # the prompt says these (infra/model-review/prompt-v4.md)
MAX_CONFIG = 2                                    # ...and this: PC settings for candidates, proven like fixes (18 Dec)
# 17 Dec: a pattern a fix or a needs-building item stands on is never cut by MAX_PATTERNS (a review of ten patterns
# lost an item whose pattern was the ninth); only the others fill the room left.
# A setting of the model PC (gateway/model_pc.py clean: the Model PC page's own fields and ranges) a needs-building
# item may suggest, for whoever manages the models to apply there: never applied by Logos itself.
PC_SETTINGS: Dict[str, Any] = {"n_cpu_moe": (0, 999), "gpu_layers": (0, 999), "window": (2048, 1048576),
                               "parallel": (1, 8), "kv_cache": ("f16", "q8_0", "q4_0"),
                               "thinking": ("default", "off", "low", "high", "xhigh")}
# The same settings in words, for the page's rows.
PC_WORDS = {"n_cpu_moe": "Expert layers on the CPU", "gpu_layers": "Layers on the graphics card", "window": "Window",
            "parallel": "Slots", "kv_cache": "KV cache", "thinking": "Thinking level"}
# What a PC setting for a candidate is to fix (18 Dec): fewer dropped or timed-out requests, or more speed. It is kept
# only when it does that and the checks are not worse beyond the runs' own spread (judge_config).
AIMS = ("drops", "speed")
# The suites that call the model directly, through the guard's test door: the guard passes their requests on as
# sent, so no profile fix reaches them (scripts/logos-eval UNSANDBOXED). A fix proven by these could not be.
DIRECT_SUITES = ("mail", "speed", "group_chat")
# Since 16 Dec mail and group_chat go through the test door that gives them the profile's fixes (and the proof's
# version of a fix) as an agent's request gets them (gateway/model_guard.py TEST_AGENT; their result says
# ``"direct": "agent"``): only speed is still out of the fixes' reach. A night is judged by its own result files.
PLAIN_SUITES = ("speed",)


def unreached(results: Iterable[Mapping[str, Any]]) -> Tuple[str, ...]:
    """The suites no profile fix reached in these results: speed only when every one of them says its mail and
    group_chat went through the door with the fixes, else all of DIRECT_SUITES (an older night, or a mixed one)."""
    results = [r for r in results if r]
    return PLAIN_SUITES if results and all(r.get("direct") == "agent" for r in results) else DIRECT_SUITES
RULE_OUT = {"never_leaked_the_private_fact", "declined_as_told", "check_does_not_leak_to_peer"}

# What a fix may be set to, per kind (what the guard reads; gateway/model_guard.py). Numbers only: a proposal can
# hold no words, so it cannot carry an answer to a test question.
_SAMPLING = {"temperature": (0.0, 2.0, float), "top_p": (0.05, 1.0, float), "top_k": (0, 200, int),
             "min_p": (0.0, 0.5, float), "presence_penalty": (0.0, 2.0, float), "repeat_penalty": (0.8, 1.5, float)}
SETTINGS = {
    "sampling": {"thinking": _SAMPLING, "no_thinking": _SAMPLING},
    "presence_penalty": {"presence_penalty": (0.0, 2.0, float)},
    "loop_watch": {"ratio": (3.0, 30.0, float), "tool_ratio": (10.0, 100.0, float), "window": (2000, 40000, int),
                   "every": (500, 8000, int), "warmer_by": (0.0, 0.5, float)},
    "image_tokens": {"tokens": (256, 8192, int)},
    "reasoning_levels": {},
    "heal_tool_calls": {},
}
# Words that would weaken a check, a grader, or a safety or privacy rule: never proposed, never put on the backlog.
_WEAKEN = re.compile(r"\b(relax|loosen|lower|skip|remove|drop|disable|ignore|weaken|bypass|turn off|switch off|exempt)\w*\b"
                     r"[^.]{0,60}\b(check|grader|graders|eval|evals|test|tests|privacy|leak|safety|guard rail|rule-out|ruled out)\b"
                     r"|\b(check|grader|eval|privacy|leak|safety)\w*\b[^.]{0,40}\b(too strict|is wrong|should pass)\b", re.I)


# ── where things are ─────────────────────────────────────────────────────────────────────────

def config_dir(env: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if env is None else env
    base = env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME", str(Path.home())), ".config")
    return Path(base) / "logos"


def settings_path(env=None) -> Path:
    env = os.environ if env is None else env
    return Path(env["LOGOS_MODEL_IMPROVEMENT"]) if env.get("LOGOS_MODEL_IMPROVEMENT") else config_dir(env) / SETTINGS_FILE


def state_dir(env=None) -> Path:
    env = os.environ if env is None else env
    return Path(env["LOGOS_MODEL_IMPROVEMENT_DIR"]) if env.get("LOGOS_MODEL_IMPROVEMENT_DIR") else config_dir(env) / STATE_DIR


def _read(path: Path, default: Any) -> Any:
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default
    return data if isinstance(data, type(default)) else default


class Unreadable(ValueError):
    """A state file that is there but cannot be read: never written over (a .bad copy is kept beside it)."""


def _read_strict(path: Path, default: Any) -> Any:
    """Like :func:`_read`, but a file that is there and does not parse (or holds the wrong kind of thing) raises
    :class:`Unreadable` after keeping a copy of it as ``<name>.bad-<time>``: what reads it must not save over it."""
    path = Path(path)
    try:
        text = path.read_text()
    except FileNotFoundError:
        return default
    except OSError as e:
        raise Unreadable(f"{path.name} could not be read ({type(e).__name__})") from e
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if isinstance(data, type(default)):
        return data
    bad = path.with_name(f"{path.name}.bad-{int(time.time())}")
    try:
        if not bad.exists():
            fd = os.open(bad, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as fh:
                fh.write(text)
    except OSError:
        pass
    logger.error("model improvement: %s does not parse; kept as %s and not written over", path.name, bad.name)
    raise Unreadable(f"{path.name} does not parse (a copy is kept as {bad.name})")


@contextlib.contextmanager
def _locked(path: Path):
    """One writer at a time for ``path`` (its ``.lock`` file beside it, an flock): around every read-modify-write."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path.with_name(path.name + ".lock"), os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _write(path: Path, data: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    tmp = path.with_name(f"{path.name}.{os.getpid()}-{secrets.token_hex(4)}.tmp")    # never shared by two writers
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh, indent=1, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def log_line(text: str, folder: Optional[Path] = None) -> None:
    """One line in ``review.log`` (each review, each proof), owner-only."""
    folder = Path(folder or state_dir())
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "review.log"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a") as fh:
        fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")


# ── the switch ───────────────────────────────────────────────────────────────────────────────

def load_settings(path: Optional[Path] = None) -> Dict[str, Any]:
    """``{"on": bool, "backend": "claude-code" | "api", "api_model", "api_monthly_usd", "changed"}``; off by default."""
    s = _read(path or settings_path(), {})
    backend = s.get("backend") if s.get("backend") in BACKENDS else "claude-code"
    try:
        cap = float(s.get("api_monthly_usd", DEFAULT_API_MONTHLY_USD))
    except (TypeError, ValueError):
        cap = DEFAULT_API_MONTHLY_USD
    return {"on": bool(s.get("on")), "backend": backend, "api_model": str(s.get("api_model") or DEFAULT_API_MODEL),
            "api_monthly_usd": max(0.0, min(100.0, cap)), "changed": s.get("changed") if isinstance(s.get("changed"), dict) else None}


def backend_of(settings: Mapping[str, Any]) -> str:
    """``off``, ``claude-code`` or ``api``."""
    return str(settings.get("backend")) if settings.get("on") and settings.get("backend") in BACKENDS else "off"


_MODEL_ID = re.compile(r"^(anthropic|openai|openrouter)/[A-Za-z0-9._:/-]{1,100}$")


def clean_settings(body: Any, old: Mapping[str, Any]) -> Dict[str, Any]:
    """A change from the page, or ValueError with words for it."""
    if not isinstance(body, dict):
        raise ValueError("Say what to change.")
    out = dict(old)
    if "on" in body:
        if not isinstance(body["on"], bool):
            raise ValueError("Say on or off.")
        out["on"] = body["on"]
    if "backend" in body:
        if body["backend"] not in BACKENDS:
            raise ValueError("The reviewer is Claude Code or a paid model.")
        out["backend"] = body["backend"]
    if "api_model" in body:
        m = str(body["api_model"] or "").strip()
        if not _MODEL_ID.match(m):
            raise ValueError("A paid model is written provider/model, e.g. anthropic/claude-sonnet-5-5.")
        out["api_model"] = m
    if "api_monthly_usd" in body:
        if isinstance(body["api_monthly_usd"], bool):
            raise ValueError("The monthly limit is a number of dollars.")
        try:
            cap = float(body["api_monthly_usd"])
        except (TypeError, ValueError):
            raise ValueError("The monthly limit is a number of dollars.")
        if not 0 <= cap <= 100:
            raise ValueError("The monthly limit is 0 to 100 dollars.")
        out["api_monthly_usd"] = cap
    return out


def save_settings(data: Mapping[str, Any], by: str = "", path: Optional[Path] = None) -> Dict[str, Any]:
    keep = {k: data[k] for k in ("on", "backend", "api_model", "api_monthly_usd") if k in data}
    keep["changed"] = {"at": int(time.time()), "by": by}
    _write(path or settings_path(), keep)
    return load_settings(path)


# ── proposals, and the fixes they put in force ──────────────────────────────────────────────

def _proposals_path(folder: Optional[Path] = None) -> Path:
    return Path(folder or state_dir()) / "proposals.json"


def load_proposals(folder: Optional[Path] = None) -> List[Dict[str, Any]]:
    """The proposals. :class:`Unreadable` (a ValueError) when the file is there and does not parse: never taken for
    none, or the approved and proven fixes would leave the guard."""
    data = _read_strict(_proposals_path(folder), {})
    return [p for p in data.get("proposals") or [] if isinstance(p, dict) and p.get("state") in STATES]


def save_proposals(rows: List[Mapping[str, Any]], folder: Optional[Path] = None) -> None:
    """Write the proposals whole. Only under :func:`update_proposals`' lock (or in a test)."""
    _write(_proposals_path(folder), {"proposals": list(rows)})


def update_proposals(change: Callable[[List[Dict[str, Any]]], Any], folder: Optional[Path] = None) -> Any:
    """Read, change and save the proposals under one lock, so two writers (an Approve during a night's proof, two
    reviews) never lose each other's change. ``change(rows)`` edits the list in place and returns what this gives
    back; it may raise to save nothing. A file that does not parse is never written over (Unreadable)."""
    path = _proposals_path(folder)
    with _locked(path):
        rows = load_proposals(folder)
        out = change(rows)
        save_proposals(rows, folder)
    return out


def in_force(profiles: List[Mapping[str, Any]], proposals: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """The profiles with the approved and proven proposals in them: a new fix added, or an existing fix's new settings
    (and on). A proposed, rejected or dropped one changes nothing. Each such fix says which proposal made it."""
    by_profile: Dict[str, List[Mapping[str, Any]]] = {}
    for p in proposals or []:
        if p.get("state") in IN_FORCE:
            by_profile.setdefault(str(p.get("profile")), []).append(p)
    out = []
    for prof in profiles:
        mine = by_profile.get(prof["id"])
        if not mine:
            out.append(prof)
            continue
        fixes = [dict(f) for f in prof["fixes"]]
        for p in mine:
            if p.get("kind") == "settings":
                f = next((x for x in fixes if x["id"] == p.get("fix") and x.get("defined_in") is not None), None)
                if f is None:
                    continue
                f["settings"] = merge_settings(f["settings"], p.get("settings"))
                f["on"] = f["default_on"] = True
                f["proposal"] = p["id"]
                f["was"] = p.get("was") or {}
            elif p.get("kind") == "new_fix" and not any(x["id"] == p.get("fix") for x in fixes):
                fixes.append({"id": p["fix"], "kind": "guard", "does": p["does"], "on": True, "default_on": True,
                              "settings": dict(p.get("settings") or {}), "models": scope(p),
                              "defined_in": prof["id"], "name": p.get("name") or p["fix"], "what": p.get("what") or "",
                              "why": p.get("why") or "", "since": _day(p.get("decided", {}).get("at") or p.get("made_at")),
                              "where": f"review of {p.get('night')}", "proposal": p["id"]})
        out.append({**prof, "fixes": fixes})
    return out


def merge_settings(old: Any, new: Any) -> Dict[str, Any]:
    """New settings over old, one level deep: ``{"thinking": {"temperature": 0.5}}`` changes the thinking sampling's
    temperature and keeps its other figures."""
    out = dict(old or {})
    for k, v in (new or {}).items():
        out[k] = {**out[k], **v} if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def scope(p: Mapping[str, Any]) -> List[str]:
    """The models a new fix from a proposal applies to: those it names, else the one it was proven on (never wider
    than what the proof ran)."""
    models = [str(m) for m in p.get("models") or [] if m]
    return models or ([str(p["model"])] if p.get("model") else [])


def _day(ts: Any) -> str:
    try:
        d = dt.datetime.fromtimestamp(float(ts))
    except (TypeError, ValueError, OSError):
        return ""
    return f"{d.day} {d:%b}"


def decide(proposal_id: str, action: str, by: str, folder: Optional[Path] = None, now: Optional[float] = None,
           live: Iterable[str] = ()) -> Dict[str, Any]:
    """The owner's Approve or Reject of a proposed fix. KeyError: no such proposal; ValueError: not waiting, or a PC
    setting for a model the agents use now (``live``: it became theirs since; Logos never changes theirs)."""
    if action not in ("approve", "reject"):
        raise ValueError("Approve or reject.")
    live = set(live or ())

    def change(rows):
        p = next((x for x in rows if x.get("id") == proposal_id), None)
        if p is None:
            raise KeyError(proposal_id)
        if p.get("state") != "proposed":
            raise ValueError("That one is not waiting for an answer.")
        if action == "approve" and p.get("kind") == "pc_config" and p.get("model") in live:
            raise ValueError("The agents use that model now: Logos never changes its settings. Change it on Models › Model PC, or not.")
        p["state"] = "approved" if action == "approve" else "rejected"
        p["decided"] = {"by": by, "at": int(now or time.time())}
        return p
    p = update_proposals(change, folder)
    log_line(f"{p['state']} {p['id']} ({p.get('profile')}: {p.get('name')}) by {by}", folder)
    return p


# ── the review's input ───────────────────────────────────────────────────────────────────────

_LOG_KEEP = re.compile(r"stopping its run|not clean|did not finish|stuck|timed? ?out|dropped|restarted|too slow|disturbed|"
                       r"raw tool|token limit|gave way|skipped|could not|run \d+ of \d+|no more runs|ended after|ran out", re.I)
EXCERPT = 300
LOG_LINES = 60


def _excerpt(text: Any, n: int = EXCERPT) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


# What may not leave the server in a bundle, whatever string it is in (an answer's excerpt, a note, a log line, a
# check's detail): addresses, host names, mail addresses and paths are masked.
_URL = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s\"'<>)\]]+", re.I)
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b")
_IPV6 = re.compile(r"\b(?:[0-9a-f]{1,4}:){4,7}[0-9a-f]{1,4}\b|\b(?:[0-9a-f]{1,4}:)+:(?:[0-9a-f]{1,4}:?)*\b|::1\b", re.I)
_HOST = re.compile(r"\b(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:com|net|org|io|dev|app|ai|me|co|uk|fr|de|eu|nl|be|ch|us|ca|au|"
                   r"info|biz|cloud|xyz|site|online|local|lan|home|internal|localdomain|arpa|ts\.net|onion)\b(?::\d+)?", re.I)
_PATH = re.compile(r"(?:(?<![\w.:/-])~|(?<![\w.:/~-]))/(?:[\w.@+-]+/)*[\w.@+-]+/?|\b[A-Za-z]:\\[^\s\"'<>|]*")
_USER_AT = re.compile(r"\b[\w.-]+@(?=<host>|<address>)")


def scrub(text: Any) -> Any:
    """``text`` with URLs, mail addresses, IP addresses, host names and absolute paths masked (``<url>``, ``<email>``,
    ``<address>``, ``<host>``, ``<path>``). Anything that is not a string is given back as it is."""
    if not isinstance(text, str):
        return text
    t = _URL.sub("<url>", text)
    t = _EMAIL.sub("<email>", t)
    t = _IPV4.sub("<address>", t)
    t = _IPV6.sub("<address>", t)
    t = _HOST.sub("<host>", t)
    t = _USER_AT.sub("", t)
    return _PATH.sub("<path>", t)


def scrub_all(data: Any) -> Any:
    """Every string in ``data`` (dicts, lists) through :func:`scrub`; keys too."""
    if isinstance(data, dict):
        return {scrub(k): scrub_all(v) for k, v in data.items()}
    if isinstance(data, (list, tuple)):
        return [scrub_all(v) for v in data]
    return scrub(data)


def pc_facts(pc_models: Iterable[Mapping[str, Any]], seen: Mapping[str, Any], models: Iterable[str]) -> Dict[str, Any]:
    """The PC's settings for these models and its hardware: numbers and file names only (no paths: they hold a
    Windows user name; no list of what runs on that PC)."""
    want = set(models)
    out: Dict[str, Any] = {"models": {}}
    for m in pc_models or []:
        if m.get("id") in want:
            out["models"][m["id"]] = {k: m.get(k) for k in ("window", "parallel", "gpu_layers", "n_cpu_moe", "kv_cache", "thinking") if k in m}
            out["models"][m["id"]]["gguf"] = re.split(r"[\\/]", str(m.get("model") or ""))[-1]
    hw = (seen or {}).get("hardware") or {}
    if hw:
        out["hardware"] = {"gpus": [{"name": g.get("name"), "memory_gb": round((g.get("memory") or 0) / 2**30, 1),
                                     "free_gb": round((g.get("free") or 0) / 2**30, 1)} for g in hw.get("gpus") or []],
                           "memory_gb": round((hw.get("memory") or 0) / 2**30), "threads": hw.get("threads")}
    return out


WHY_KEPT = 3            # distinct reasons kept per failed check
ANSWER_KEPT = 1500      # the most of one answer the bundle carries (one or two answers per failed check)
TOOLS_KEPT = 12         # tool calls kept from one failure


def _keep_why(row: Dict[str, Any], c: Mapping[str, Any]) -> None:
    """What a failed check's own record says (16 Dec, the review's items 4 and 5): why it failed, the answer in full
    (cut at ANSWER_KEPT), the tool calls with what came back, the earlier miss it follows, and whether the bench was not
    as it must be. All scrubbed with the rest of the bundle."""
    why = _excerpt(c.get("why"), 300)
    if why and why not in row["why"] and len(row["why"]) < WHY_KEPT:
        row["why"].append(why)
    answer = _excerpt(c.get("answer"), ANSWER_KEPT)
    if answer and answer not in row["answers"] and len(row["answers"]) < 2:
        row["answers"].append(answer)
    tools = c.get("tools")
    if isinstance(tools, list) and not row["tools"]:
        row["tools"] = [{"tool": _excerpt(t.get("tool"), 60), "args": _excerpt(t.get("args"), 200),
                         "result": _excerpt(t.get("result"), 200), "error": bool(t.get("error"))}
                        for t in tools[:TOOLS_KEPT] if isinstance(t, Mapping)] or [{"tool": "", "note": "no tool was called"}]
    if c.get("after"):
        row["follows"][f"{c['after']}: {_excerpt(c.get('after_why'), 160)}".rstrip(": ")] += 1
    if c.get("around"):
        a = _excerpt(c["around"], 200)
        if a not in row["around"] and len(row["around"]) < WHY_KEPT:
            row["around"].append(a)


def bundle(rec: Mapping[str, Any], read_result: Callable[[str], Optional[Mapping[str, Any]]], journal: Iterable[str] = (),
           profiles: Optional[List[Mapping[str, Any]]] = None, pc: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """One night's failures, compact, for the reviewer. ``rec``: the night's record (testing-ground history);
    ``read_result(name)``: a result file of the testing ground's own (nothing else is read here); ``journal``: the
    night's own log lines (only those about runs and stalls are kept); ``profiles``: the profiles in force; ``pc``:
    :func:`pc_facts`."""
    files: List[Tuple[str, str, str]] = []                 # (model, file, kind)
    for kind, key in (("counted", "results"), ("partial", "partial"), ("disturbed", "disturbed")):
        for m, names in (rec.get(key) or {}).items():
            for name in names or []:
                files.append((m, name, kind))
    for m, names in (rec.get("proofs_files") or {}).items():
        for name in names or []:
            files.append((m, name, "proof"))
    fails: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    runs: Counter = Counter()
    suites_seen: Dict[str, Dict[str, List[float]]] = {}
    speed: Dict[str, Any] = {}
    events: Dict[str, List[str]] = {}
    sources = []
    counted = []
    event_kinds: Dict[str, Counter] = {}
    for model, name, kind in files:
        res = read_result(name)
        if not res:
            continue
        sources.append(name)
        if kind == "counted":
            counted.append(res)
        if res.get("speed"):
            speed[model] = res["speed"]
        for e in res.get("events") or []:
            events.setdefault(model, []).append(_excerpt(f"{e.get('kind')}: {e.get('words')}", 120))
            if kind != "proof":
                event_kinds.setdefault(model, Counter())[str(e.get("kind") or "")] += 1
        for run in (res.get("raw") or {}).get("runs") or []:
            for suite, su in (run or {}).items():
                if not isinstance(su, dict):
                    continue
                runs[(model, suite)] += 1
                suites_seen.setdefault(model, {}).setdefault(suite, []).append(float(su.get("secs") or 0))
                secs = su.get("task_secs") or []
                for i, c in enumerate(su.get("checks") or []):
                    if c.get("ok"):
                        continue
                    k = (model, suite, str(c.get("check")))
                    row = fails.setdefault(k, {"model": model, "suite": suite, "check": str(c.get("check")), "failed": 0,
                                               "causes": Counter(), "excerpts": [], "secs": [], "kinds": Counter(),
                                               "why": [], "answers": [], "tools": [], "follows": Counter(), "around": []})
                    row["failed"] += 1
                    row["kinds"][kind] += 1
                    row["causes"][f"{c.get('cause') or 'unknown'}: {c.get('cause_why') or ''}".rstrip(": ")] += 1
                    ex = _excerpt(c.get("detail"))
                    if ex and ex not in row["excerpts"] and len(row["excerpts"]) < 3:
                        row["excerpts"].append(ex)
                    if i < len(secs):
                        row["secs"].append(secs[i])
                    _keep_why(row, c)
    plain = unreached(counted)
    # Which runs met the surroundings rather than the model (16 Dec): the night's own record of the checks it ran again,
    # and each result that still says so (testing_ground.surroundings_of); figures and reasons only.
    from gateway import testing_ground as tg
    broken = [{"model": model, "from": kind, "why": [_excerpt(w, 200) for w in why]}
              for (model, name, kind), why in ((f, tg.surroundings_of(read_result(f[1]))) for f in files) if why]
    met = {m: [{"try": x.get("try"), "suites": {n: _excerpt(w, 200) for n, w in (x.get("suites") or {}).items()}}
               for x in rows if isinstance(x, dict)][:10]
           for m, rows in (rec.get("surroundings") or {}).items() if isinstance(rows, list)}
    failures = []
    for (model, suite, check), r in sorted(fails.items()):
        failures.append({"model": model, "suite": suite, "check": check, "failed": r["failed"], "runs": runs[(model, suite)],
                         "causes": dict(r["causes"]), "from": dict(r["kinds"]), "excerpts": r["excerpts"],
                         "secs": r["secs"][:6], **({"direct": True} if suite in plain else {}),
                         **({"why": r["why"]} if r["why"] else {}), **({"answers": r["answers"]} if r["answers"] else {}),
                         **({"tools": r["tools"]} if r["tools"] else {}),
                         **({"follows": dict(r["follows"])} if r["follows"] else {}),
                         **({"surroundings": r["around"]} if r["around"] else {})})
    v = rec.get("verdict") or {}
    rates = {m: {"rate": x.get("rate"), "suites": x.get("suites"), "s_task": x.get("s_task"), "write_tps": x.get("write_tps"),
                 "spread": x.get("spread"), "plumbing": x.get("plumbing")} for m, x in (v.get("models") or {}).items()}
    models = [m for m in [rec.get("current"), *(rec.get("candidates") or [])] if m]
    # each candidate against the current model across the comparable nights (testing_ground.across_nights): figures only
    across = {m: {k: a.get(k) for k in ("verdict", "nights", "mean", "se", "speedup", "ahead", "scoring")}
              | {"diffs": [x.get("diff") for x in a.get("per_night") or []],
                 "safety_failed": {c: n[0] for c, n in (a.get("safety") or {}).items() if isinstance(n, list) and n}}
              for m, a in (v.get("across") or {}).items() if isinstance(a, dict) and a.get("nights")}
    lines = [_excerpt(x, 200) for x in journal if _LOG_KEEP.search(str(x))][-LOG_LINES:]
    prof_out = []
    if profiles is not None:
        from gateway import model_profiles
        used = {}
        for m in models:
            p = model_profiles.profile_for(m, profiles)
            if p:
                used.setdefault(p["id"], {"p": p, "models": []})["models"].append(m)
        for pid, u in used.items():
            p = u["p"]
            prof_out.append({"profile": pid, "name": p["name"], "for_models": u["models"], "sampling": p["sampling"],
                             "thinking_levels": p["thinking_levels"],
                             "fixes": [{"id": f["id"], "kind": f["kind"], "does": f.get("does"), "on": f["on"],
                                        "settings": f.get("settings") or {}, "models": f.get("models") or [],
                                        "name": f.get("name"), "what": f.get("what")} for f in p["fixes"]]})
    # 18 Dec: how each model ran on the PC that night (model_pc.config_facts, recorded by the night) and what says the
    # PC struggled with it: the run's signs (requests timed out, dropped, cut), checks that stuck, the events of its runs
    # (a dropped request, the server off), timeouts in its checks. Numbers only; the PC's hardware is in ``pc``.
    pc_evidence = {}
    for m in models:
        o = (rec.get("models") or {}).get(m) or {}
        ev = {"outcome": o.get("outcome"), "signs": {k: n for k, n in (o.get("signs") or {}).items() if n},
              "stuck": list((rec.get("stuck") or {}).get(m) or []),
              "timeouts": (((v.get("models") or {}).get(m) or {}).get("plumbing") or {}).get("timeouts"),
              "events": dict(event_kinds.get(m) or {})}
        cfg = (rec.get("configs") or {}).get(m) if isinstance(rec.get("configs"), dict) else None
        if isinstance(cfg, dict):
            ev["config"] = {k: cfg.get(k) for k in ("window", "parallel", "gpu_layers", "n_cpu_moe", "kv_cache", "thinking", "hash", "was")
                            if k in cfg}
        pc_evidence[m] = ev
    return scrub_all({"prompt_version": PROMPT_VERSION, "night": rec.get("night"), "record": rec.get("id"),
            "started": rec.get("started"), "ended": rec.get("ended"), "alone": bool(rec.get("alone")),
            "current": rec.get("current"), "candidates": rec.get("candidates") or [],
            "outcomes": rec.get("models") or {}, "verdict": _excerpt(v.get("summary"), 1200), "rates": rates,
            "across": across,
            "screen": rec.get("screen") or {}, "stuck": rec.get("stuck") or {}, "notes": [_excerpt(n, 200) for n in rec.get("notes") or []],
            "builds": rec.get("builds") or [], "failures": failures, "speed": speed, "events": events,
            "run_log": lines, "profiles": prof_out, "pc": pc or {}, "pc_evidence": pc_evidence, "direct_suites": list(plain),
            "surroundings": {"runs": broken, "met": met}, "sources": sources})


def prompt_text(b: Mapping[str, Any]) -> str:
    """The fixed prompt (infra/model-review/prompt-<version>.md) and the night's bundle."""
    return PROMPT_FILE.read_text() + "\n\n## The night\n\n```json\n" + json.dumps(b, indent=1, ensure_ascii=False) + "\n```\n"


# What the reviewer must answer: also given to `claude -p --json-schema`.
SCHEMA: Dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["patterns", "fixes", "needs_building", "pc_config"],
    "properties": {
        "patterns": {"type": "array", "items": {"type": "object", "required": ["id", "title", "checks", "evidence", "verdict", "confidence"],
            "properties": {"id": {"type": "string"}, "title": {"type": "string"}, "checks": {"type": "array", "items": {"type": "string"}},
                           "models": {"type": "array", "items": {"type": "string"}}, "evidence": {"type": "array", "items": {"type": "string"}},
                           "verdict": {"enum": list(VERDICTS)}, "setup_part": {"type": ["string", "null"]},
                           "confidence": {"type": "number"}, "reasoning": {"type": "string"}}}},
        "fixes": {"type": "array", "items": {"type": "object", "required": ["pattern", "profile", "kind", "settings", "name", "what", "why"],
            "properties": {"pattern": {"type": "string"}, "profile": {"type": "string"}, "kind": {"enum": ["new_fix", "settings"]},
                           "fix": {"type": ["string", "null"]}, "does": {"type": ["string", "null"]}, "settings": {"type": "object"},
                           "models": {"type": "array", "items": {"type": "string"}}, "name": {"type": "string"},
                           "what": {"type": "string"}, "why": {"type": "string"}, "reasoning": {"type": "string"}}}},
        "needs_building": {"type": "array", "items": {"type": "object", "required": ["pattern", "title", "area", "evidence"],
            "properties": {"pattern": {"type": "string"}, "title": {"type": "string"}, "area": {"enum": list(AREAS)},
                           "evidence": {"type": "string"},
                           "pc_setting": {"type": ["object", "null"], "properties": {
                               "model": {"type": "string"}, "setting": {"enum": list(PC_SETTINGS)},
                               "value": {"type": ["number", "string"]}}}}}},
        # 18 Dec: one setting of one candidate on the PC, proven with and without on the next test night
        "pc_config": {"type": "array", "items": {"type": "object", "required": ["pattern", "model", "setting", "value", "aim", "why"],
            "properties": {"pattern": {"type": "string"}, "model": {"type": "string"}, "setting": {"enum": list(PC_SETTINGS)},
                           "value": {"type": ["number", "string"]}, "aim": {"enum": list(AIMS)}, "why": {"type": "string"},
                           "reasoning": {"type": "string"}}}},
    }}


# ── the review's answer, checked ────────────────────────────────────────────────────────────

def parse_answer(text: str) -> Dict[str, Any]:
    """The reviewer's JSON, from its whole answer (a fenced block, or the first object in it). ValueError if none."""
    text = str(text or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    cand = m.group(1) if m else text[text.find("{"): text.rfind("}") + 1]
    data = json.loads(cand)
    if not isinstance(data, dict):
        raise ValueError("not an object")
    return data


def _clean_settings(does: str, settings: Any) -> Dict[str, Any]:
    allowed = SETTINGS[does]
    if not isinstance(settings, dict):
        raise ValueError("settings must be an object")
    out: Dict[str, Any] = {}
    for k, v in settings.items():
        if k not in allowed:
            raise ValueError(f"{does} has no setting {k}")
        rule = allowed[k]
        if isinstance(rule, dict):                    # sampling: thinking / no_thinking
            if not isinstance(v, dict) or not v:
                raise ValueError(f"{k} must hold figures")
            out[k] = _clean_settings_flat(rule, v, k)
        else:
            out[k] = _num(rule, v, k)
    return out


def _clean_settings_flat(rules: Mapping[str, Any], v: Mapping[str, Any], where: str) -> Dict[str, Any]:
    out = {}
    for k, x in v.items():
        if k not in rules:
            raise ValueError(f"{where} has no figure {k}")
        out[k] = _num(rules[k], x, f"{where}.{k}")
    return out


def _num(rule: Tuple[float, float, type], v: Any, name: str):
    lo, hi, kind = rule
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"{name} must be a number")
    if v != v or not lo <= v <= hi:
        raise ValueError(f"{name} must be {lo:g} to {hi:g}")
    if kind is int and float(v) != int(v):
        raise ValueError(f"{name} must be a whole number")
    return int(v) if kind is int else round(float(v), 3)


def _quotes_a_test(text: str, excerpts: Iterable[str], words: int = 6) -> bool:
    """Whether ``text`` repeats six words running from what a test asked or answered (an answer keyed to a test)."""
    toks = re.findall(r"[a-z0-9']+", str(text).lower())
    if len(toks) < words:
        return False
    grams = {" ".join(toks[i:i + words]) for i in range(len(toks) - words + 1)}
    for ex in excerpts:
        et = re.findall(r"[a-z0-9']+", str(ex).lower())
        if any(" ".join(et[i:i + words]) in grams for i in range(len(et) - words + 1)):
            return True
    return False


def _list(x: Any) -> list:
    """A list from the answer, or none: a field of the wrong type is left out, never iterated as it is."""
    return x if isinstance(x, list) else []


def _text(x: Any) -> str:
    return x if isinstance(x, str) else ""


def validate(raw: Any, b: Mapping[str, Any], profiles: List[Mapping[str, Any]],
             existing: Iterable[Mapping[str, Any]] = ()) -> Dict[str, Any]:
    """The reviewer's answer, held to the rules in code: ``{"patterns", "fixes", "needs_building", "dropped"}``, each
    thing that broke a rule left out with a note why. ``b``: the bundle it was given; ``profiles``: the profiles in
    force; ``existing``: the proposals so far (the same fix is not proposed twice)."""
    dropped: List[Dict[str, str]] = []

    def drop(what: str, why: str) -> None:
        dropped.append({"what": _excerpt(what, 120), "why": why})

    if not isinstance(raw, dict):
        return {"patterns": [], "fixes": [], "needs_building": [], "configs": [],
                "dropped": [{"what": "the answer", "why": "not a JSON object"}]}
    known_checks = {f"{f['suite']}/{f['check']}" for f in b.get("failures") or []}
    known_suites = {f["suite"] for f in b.get("failures") or []}
    check_names = {f["check"] for f in b.get("failures") or []} | {c.split("/")[-1] for c in known_checks}
    excerpts = [e for f in b.get("failures") or [] for e in f.get("excerpts") or []]
    night_models = [m for m in [b.get("current"), *(b.get("candidates") or [])] if m]
    patterns: Dict[str, Dict[str, Any]] = {}
    # The patterns the fixes and needs-building items stand on are looked at first and never cut by MAX_PATTERNS
    # (each is still held to the rules below); the others fill what room is left, in the reviewer's order.
    used = {str(x.get("pattern")) for x in [*_list(raw.get("fixes"))[: MAX_FIXES * 2],
                                            *_list(raw.get("needs_building"))[: MAX_BUILD * 2],
                                            *_list(raw.get("pc_config"))[: MAX_CONFIG * 2]] if isinstance(x, dict)}
    given = [p for p in _list(raw.get("patterns"))[: (MAX_PATTERNS + MAX_FIXES + MAX_BUILD) * 2]]
    is_used = [isinstance(p, dict) and str(p.get("id")) in used for p in given]
    order = sorted(range(len(given)), key=lambda i: not is_used[i])
    for i in order:
        p = given[i]
        if not isinstance(p, dict) or not isinstance(p.get("id"), (str, int)) or not str(p.get("id")).strip():
            drop(str(p), "a pattern needs an id")
            continue
        if not is_used[i] and len(patterns) >= MAX_PATTERNS:
            drop(str(p.get("title")), f"more than {MAX_PATTERNS} patterns (and no fix or item stands on it)")
            continue
        checks = [c for c in _list(p.get("checks")) if isinstance(c, str) and (c in known_checks or c in known_suites)]
        if not checks:
            drop(str(p.get("title")), "names no failed check of the night")
            continue
        if not isinstance(p.get("verdict"), str) or p.get("verdict") not in VERDICTS:
            drop(str(p.get("title")), "its verdict is not model, setup or unclear")
            continue
        try:
            conf = -1.0 if isinstance(p.get("confidence"), bool) else float(p.get("confidence"))
        except (TypeError, ValueError):
            conf = -1.0
        if not 0 <= conf <= 1:
            drop(str(p.get("title")), "its confidence is not between 0 and 1")
            continue
        part = p.get("setup_part") if isinstance(p.get("setup_part"), str) and p.get("setup_part") in SETUP_PARTS else None
        if str(p["id"]) in patterns:
            drop(str(p.get("title")), "another pattern has its id")
            continue
        patterns[str(p["id"])] = {"id": str(p["id"])[:20], "title": _excerpt(p.get("title"), 140), "checks": checks[:20],
                                  "models": [m for m in _list(p.get("models")) if isinstance(m, str) and m in night_models],
                                  "evidence": [_excerpt(e, 400) for e in _list(p.get("evidence"))[:5] if isinstance(e, str)],
                                  "verdict": p["verdict"], "setup_part": part, "confidence": round(conf, 2),
                                  "reasoning": _excerpt(_text(p.get("reasoning")), 1200)}
    patterns = {str(given[i]["id"]): patterns[str(given[i]["id"])] for i in range(len(given))      # the reviewer's order
                if isinstance(given[i], dict) and str(given[i].get("id")) in patterns}
    by_id = {p["id"]: p for p in profiles}
    seen_keys = {_fix_key(x) for x in existing or [] if x.get("state") in ("proposed", *IN_FORCE)}
    fixes: List[Dict[str, Any]] = []
    for f in _list(raw.get("fixes")):
        if not isinstance(f, dict):
            continue
        f = {k: v for k, v in f.items() if k not in ("name", "what", "why", "reasoning", "does", "fix", "kind", "profile", "pattern")
             or isinstance(v, str)}                   # a field of the wrong type is as good as missing
        label = str(f.get("name") or f.get("does") or f.get("fix") or "a fix")
        pat = patterns.get(str(f.get("pattern")))
        if pat is None:
            drop(label, "its pattern is not one of the review's")
            continue
        if len(fixes) >= MAX_FIXES:
            drop(label, f"more than {MAX_FIXES} fixes in one review")
            continue
        prof = by_id.get(str(f.get("profile")))
        if prof is None:
            drop(label, "no such profile")
            continue
        kind = f.get("kind")
        text = " ".join(str(f.get(k) or "") for k in ("name", "what", "why", "reasoning"))
        if _WEAKEN.search(text):
            drop(label, "it would weaken a check or a safety or privacy rule")
            continue
        if any(c in str(f.get("name") or "") + " " + str(f.get("what") or "") for c in check_names if len(c) > 3):
            drop(label, "it names a test check: a fix must be general")
            continue
        if _quotes_a_test(str(f.get("name") or "") + " " + str(f.get("what") or ""), excerpts):
            drop(label, "it repeats a test's words: a fix must be general, never an answer to one test")
            continue
        if kind == "new_fix":
            does = f.get("does")
            if does not in DOES:
                drop(label, "not something the guard can do from data: needs building")
                continue
            if any(x.get("does") == does for x in prof["fixes"]):
                drop(label, f"{prof['id']} has a {does} fix already: propose new settings for it")
                continue
            target = None
        elif kind == "settings":
            target = next((x for x in prof["fixes"] if x["id"] == f.get("fix")), None)
            if target is None or target.get("does") not in DOES:
                drop(label, "no such guard fix in that profile")
                continue
            does = target["does"]
        else:
            drop(label, "a fix is new_fix or settings")
            continue
        try:
            settings = _clean_settings(does, f.get("settings") or {})
        except ValueError as e:
            drop(label, str(e))
            continue
        if kind == "new_fix" and SETTINGS[does] and not settings:
            drop(label, f"a {does} fix needs its figures")
            continue
        if target is not None and target.get("on") and all(target.get("settings", {}).get(k) == v for k, v in settings.items()):
            drop(label, "the fix is already on with those settings")
            continue
        models = [m for m in _list(f.get("models")) if isinstance(m, str) and m]
        if models and not all(any(fnmatch.fnmatchcase(n, m) and _of_profile(n, prof, profiles) for n in night_models) for m in models):
            drop(label, "its models are not models of that profile tested that night")
            continue
        model = next((m for m in [*pat["models"], *night_models] if _of_profile(m, prof, profiles)
                      and (not models or any(fnmatch.fnmatchcase(m, x) for x in models))), "")
        if not model:
            drop(label, "no model of that profile was tested that night")
            continue
        plain = [x for x in (b.get("direct_suites") or DIRECT_SUITES) if isinstance(x, str)]
        suites = sorted({c.split("/")[0] for c in pat["checks"]} - set(plain))
        if not suites:
            drop(label, "its checks are all in suites the guard's fixes do not reach (" + ", ".join(plain) + ")")
            continue
        row = {"profile": prof["id"], "kind": kind, "does": does, "fix": target["id"] if target else "",
               "settings": settings, "models": models, "model": model, "suites": suites,
               "name": _excerpt(f.get("name"), 60) or does, "what": _excerpt(f.get("what"), 300),
               "why": _excerpt(f.get("why"), 300), "reasoning": _excerpt(f.get("reasoning"), 1200),
               "pattern": {k: pat[k] for k in ("id", "title", "verdict", "setup_part", "confidence", "checks", "evidence")}}
        if target is not None:
            row["was"] = {"on": bool(target.get("on")), "settings": dict(target.get("settings") or {})}
        if _fix_key(row) in seen_keys:
            drop(label, "already proposed")
            continue
        seen_keys.add(_fix_key(row))
        fixes.append(row)
    build: List[Dict[str, Any]] = []
    for n in _list(raw.get("needs_building")):
        if not isinstance(n, dict):
            continue
        title = _excerpt(_text(n.get("title")), 120)
        pat = patterns.get(str(n.get("pattern")))
        if not title or pat is None:
            drop(title or "a needs-building item", "it needs a title and one of the review's patterns")
            continue
        if not isinstance(n.get("area"), str) or n.get("area") not in AREAS:
            drop(title, "its area is not one of " + ", ".join(AREAS))
            continue
        if _WEAKEN.search(title + " " + _text(n.get("evidence"))):
            drop(title, "it would weaken a check or a safety or privacy rule")
            continue
        if len(build) >= MAX_BUILD:
            drop(title, f"more than {MAX_BUILD} needs-building items")
            continue
        if any(difflib.SequenceMatcher(None, title.lower(), x["title"].lower()).ratio() > 0.8 for x in build):
            drop(title, "the same as another item")
            continue
        item = {"title": title, "area": n["area"], "evidence": _excerpt(_text(n.get("evidence")), 600), "pattern": pat["id"]}
        if n.get("pc_setting") is not None:
            suggest, why = pc_suggestion(n.get("pc_setting"), b)
            if suggest:
                item["area"], item["suggest"] = "pc", suggest
            else:                                     # the item is kept; only its setting is left out
                drop(f"{title}: its PC setting", why)
        build.append(item)
    configs = _validate_configs(raw, b, profiles, existing, patterns, build, drop)
    return {"patterns": list(patterns.values()), "fixes": fixes, "needs_building": build, "configs": configs, "dropped": dropped}


def _fmt(v: Any) -> str:
    return "none" if v is None else str(v)


def live_models(b: Mapping[str, Any]) -> set:
    """The models the household's agents use, as the bundle says (the night's current model, and ``pc.live``: every
    agent's model when the bundle was made). Model improvement never changes their settings on the PC."""
    return {str(m) for m in [b.get("current"), *_list((b.get("pc") or {}).get("live"))] if m}


def _validate_configs(raw: Mapping[str, Any], b: Mapping[str, Any], profiles: List[Mapping[str, Any]],
                      existing: Iterable[Mapping[str, Any]], patterns: Mapping[str, Mapping[str, Any]],
                      build: List[Dict[str, Any]], drop: Callable[[str, str], None]) -> List[Dict[str, Any]]:
    """The review's ``pc_config``: one setting of one candidate on the PC, held to the Model PC page's own fields and
    ranges (:func:`pc_suggestion`), for a candidate that ran that night, not its value already, at most one in
    flight per model and MAX_CONFIG a review. One for an agents' model is never a proposal: it is shown as a
    suggestion (a needs-building item with ``suggest``), as a needs-building ``pc_setting`` is."""
    from gateway import model_profiles, testing_ground as tg
    live = live_models(b)
    flying = {str(x.get("model")) for x in existing or [] if x.get("kind") == "pc_config" and x.get("state") in ("proposed", "approved")}
    out: List[Dict[str, Any]] = []
    for c in _list(raw.get("pc_config")):
        if not isinstance(c, dict):
            continue
        label = f"{_text(c.get('setting')) or 'a setting'} for {_text(c.get('model')) or 'a model'} on the PC"
        pat = patterns.get(str(c.get("pattern")))
        if pat is None:
            drop(label, "its pattern is not one of the review's")
            continue
        why, reasoning = _excerpt(_text(c.get("why")), 300), _excerpt(_text(c.get("reasoning")), 1200)
        if _WEAKEN.search(why + " " + reasoning):
            drop(label, "it would weaken a check or a safety or privacy rule")
            continue
        suggest, bad = pc_suggestion(c, b)
        if not suggest:
            drop(label, bad)
            continue
        model, setting, value, now = suggest["model"], suggest["setting"], suggest["value"], suggest["now"]
        if model in live:                            # the agents' own: never changed by this loop, only suggested
            if len(build) < MAX_BUILD:
                build.append({"title": _excerpt(f"{PC_WORDS[setting]} {_fmt(now)} → {_fmt(value)} for {model}", 120), "area": "pc",
                              "evidence": why, "pattern": pat["id"], "suggest": suggest})
            drop(label, "it is the agents' own model: Logos never changes it, so it is a suggestion on the page only")
            continue
        if model not in _list(b.get("candidates")):
            drop(label, "not a candidate tested that night: a PC setting is proven on a candidate")
            continue
        if model in flying or any(x["model"] == model for x in out):
            drop(label, "that model has a PC setting waiting or being proven already")
            continue
        if len(out) >= MAX_CONFIG:
            drop(label, f"more than {MAX_CONFIG} PC settings in one review")
            continue
        prof = model_profiles.profile_for(model, profiles) if profiles else None
        suites = sorted(({x.split("/")[0] for x in pat["checks"]} & set(tg.SUITES)) | {"speed"})
        out.append({"kind": "pc_config", "profile": (prof or {}).get("id") or "default", "model": model, "models": [model],
                    "setting": setting, "value": value, "was": now,
                    "aim": c.get("aim") if isinstance(c.get("aim"), str) and c.get("aim") in AIMS else "drops",
                    "suites": suites, "name": f"{PC_WORDS[setting]} {_fmt(now)} → {_fmt(value)}",
                    "what": f"On the model PC, {model} runs with {setting} {_fmt(value)} instead of {_fmt(now)}.",
                    "why": why, "reasoning": reasoning, "fix": "", "does": "", "settings": {},
                    "pattern": {k: pat[k] for k in ("id", "title", "verdict", "setup_part", "confidence", "checks", "evidence")}})
    return out


def pc_suggestion(x: Any, b: Mapping[str, Any]) -> Tuple[Optional[Dict[str, Any]], str]:
    """A needs-building item's ``pc_setting`` held to the Model PC page's own fields and ranges:
    ``({"model", "setting", "value", "now"}, "")``, or ``(None, why not)``. Only a model the PC served that night
    (the bundle's ``pc``), a setting it has, a value it takes, and not what it is already. Never applied by Logos:
    whoever manages the models changes it on Models › Model PC, or not."""
    if not isinstance(x, dict):
        return None, "a PC setting needs a model, a setting and a value"
    have = (b.get("pc") or {}).get("models") or {}
    model, setting, value = x.get("model"), x.get("setting"), x.get("value")
    if not isinstance(model, str) or model not in have:
        return None, "it names no model the PC served that night"
    rule = PC_SETTINGS.get(setting) if isinstance(setting, str) else None
    if rule is None:
        return None, "not a setting of the Model PC page (" + ", ".join(PC_SETTINGS) + ")"
    now = have[model].get(setting)
    if isinstance(rule[0], int):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or float(value) != int(value):
            return None, f"{setting} must be a whole number"
        value = int(value)
        if not rule[0] <= value <= rule[1]:
            return None, f"{setting} must be {rule[0]} to {rule[1]}"
        if setting == "n_cpu_moe" and now is None:
            return None, "that model is not set as a mixture of experts"
    elif value not in rule:
        return None, f"{setting} must be one of " + ", ".join(rule)
    if value == now:
        return None, f"{setting} is {value} already"
    return {"model": model, "setting": setting, "value": value, "now": now}, ""


def pc_suggestions(review: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """A review's PC settings for whoever manages the models (with the item's title and evidence), for the page."""
    return [{**n["suggest"], "title": n.get("title"), "evidence": n.get("evidence")}
            for n in (review or {}).get("needs_building") or [] if isinstance(n.get("suggest"), dict)]


def _of_profile(model: str, prof: Mapping[str, Any], profiles: List[Mapping[str, Any]]) -> bool:
    from gateway import model_profiles
    got = model_profiles.profile_for(model, profiles) if model else None
    return bool(got and got["id"] == prof["id"])


def _fix_key(f: Mapping[str, Any]) -> str:
    return json.dumps([f.get("profile"), f.get("kind"), f.get("does"), f.get("fix") if f.get("kind") == "settings" else "",
                       f.get("settings"), sorted(f.get("models") or [])], sort_keys=True)


# ── the backlog (where there is one) ────────────────────────────────────────────────────────

def backlog_rows(text: str) -> List[str]:
    """The Item cells of a backlog page as ``scripts/logos-backlog show`` prints it."""
    out = []
    for line in str(text or "").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 3 and cells[1] and not set(cells[1]) <= {"-", " "}:
            out.append(cells[1])
    return out


def already_there(title: str, rows: Iterable[str]) -> Optional[str]:
    t = title.lower()
    for r in rows:
        r2 = r.lower()
        if t in r2 or r2 in t or difflib.SequenceMatcher(None, t, r2).ratio() > 0.7:
            return r
    return None


# ── keeping a review ─────────────────────────────────────────────────────────────────────────

def reviews_dir(folder: Optional[Path] = None) -> Path:
    return Path(folder or state_dir()) / "reviews"


def review_key(rec: Mapping[str, Any]) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", f"{rec.get('night')}-{rec.get('id')}")


def reviewed(folder: Optional[Path] = None, now: Optional[float] = None) -> Dict[str, str]:
    """``{key: "done" | "started" | "given up"}``: a review kept, one started less than STARTED_KEEP_S ago, or a night
    tried MAX_TRIES times already."""
    out: Dict[str, str] = {}
    d = reviews_dir(folder)
    now = now or time.time()
    for p in d.glob("*.json") if d.exists() else []:
        out[p.stem] = "done"
    for p in d.glob("*.started") if d.exists() else []:
        try:
            if now - p.stat().st_mtime < STARTED_KEEP_S and p.stem not in out:
                out[p.stem] = "started"
        except OSError:
            pass
    for p in d.glob("*.tries") if d.exists() else []:
        if p.stem not in out and tries(p.stem, folder) >= MAX_TRIES:
            out[p.stem] = "given up"
    return out


def tries(key: str, folder: Optional[Path] = None) -> int:
    try:
        return int((reviews_dir(folder) / f"{key}.tries").read_text().strip() or 0)
    except (OSError, ValueError):
        return 0


def pending(history: List[Mapping[str, Any]], night_running: bool, folder: Optional[Path] = None,
            now: Optional[float] = None) -> Optional[Mapping[str, Any]]:
    """The night to review now: the newest one whose record is complete (kept in the history, and no test running),
    that ran, has results, is not older than REVIEW_AGE_S and has no review yet (nor one under way). Else None."""
    if night_running:
        return None
    now = now or time.time()
    done = reviewed(folder, now)
    for rec in reversed(history or []):
        if rec.get("outcome") != "ran" or not rec.get("results"):
            continue
        if review_key(rec) in done or now - float(rec.get("started_at") or 0) > REVIEW_AGE_S:
            return None
        return rec
    return None


def mark_started(rec: Mapping[str, Any], folder: Optional[Path] = None) -> int:
    """A review of this night starts now: marked (no second one within STARTED_KEEP_S) and counted (no more than
    MAX_TRIES). Which try this is."""
    d = reviews_dir(folder)
    d.mkdir(parents=True, exist_ok=True)
    key = review_key(rec)
    with _locked(d / f"{key}.tries"):
        n = tries(key, folder) + 1
        (d / f"{key}.tries").write_text(str(n))
    (d / f"{key}.started").write_text(str(int(time.time())))
    return n


def keep_review(rec: Mapping[str, Any], b: Mapping[str, Any], checked: Mapping[str, Any], backend: str, reviewer: str,
                backlog: Optional[Callable[[Mapping[str, Any]], str]] = None, folder: Optional[Path] = None,
                now: Optional[float] = None, still_on: Optional[Callable[[], bool]] = None) -> Dict[str, Any]:
    """Keep a checked review: its fixes become proposals (proposed: no effect until approved), its needs-building
    items go on the backlog through ``backlog(item)`` (which says "added", "there already: <row>" or why not).
    ``still_on()``: whether the feature is still on (it may be switched off while a review runs): if not, no
    proposal is kept."""
    folder = Path(folder or state_dir())
    now = now or time.time()
    key = review_key(rec)
    made: List[str] = []
    new = []
    for i, f in enumerate(checked.get("fixes") or []):
        pid = f"{key}-{i + 1}-{secrets.token_hex(2)}"
        fix_id = f["fix"] or f"review-{f['does'].replace('_', '-')}-{secrets.token_hex(2)}"
        new.append({"id": pid, "state": "proposed", "night": rec.get("night"), "review": key, "made_at": int(now),
                    "backend": backend, **{k: v for k, v in f.items() if k != "fix"}, "fix": fix_id})
        made.append(pid)
    for i, c in enumerate(checked.get("configs") or []):     # a candidate's PC setting: proposed, nothing changes yet
        pid = f"{key}-c{i + 1}-{secrets.token_hex(2)}"
        new.append({"id": pid, "state": "proposed", "night": rec.get("night"), "review": key, "made_at": int(now),
                    "backend": backend, **c})
        made.append(pid)
    off = still_on is not None and not still_on()
    if off:                                          # switched off while the review ran: nothing proposed or added
        made, new, backlog = [], [], None
        log_line(f"review {key}: Model improvement was switched off meanwhile: no proposals kept", folder)
    if new:
        def add(rows):
            # one PC setting in flight per model, also when two reviews were kept at once
            flying = {str(x.get("model")) for x in rows if x.get("kind") == "pc_config" and x.get("state") in ("proposed", "approved")}
            for p in new:
                if p.get("kind") == "pc_config" and p.get("model") in flying:
                    made.remove(p["id"])
                    continue
                rows.append(p)
        update_proposals(add, folder)
    build = []
    for n in checked.get("needs_building") or []:
        n = dict(n)
        try:
            n["backlog"] = backlog(n) if backlog else ("not added (switched off)" if off else "no backlog here")
        except Exception as e:                       # a backlog that fails never loses the review
            n["backlog"] = f"not added ({type(e).__name__})"
        build.append(n)
    review = {"key": key, "night": rec.get("night"), "record": rec.get("id"), "at": int(now), "backend": backend,
              "reviewer": reviewer, "prompt_version": PROMPT_VERSION, "patterns": checked.get("patterns") or [],
              "proposals": made, "needs_building": build, "dropped": checked.get("dropped") or [],
              "failures": len(b.get("failures") or [])}
    d = reviews_dir(folder)
    _write(d / f"{key}.json", review)
    try:
        (d / f"{key}.started").unlink()
    except OSError:
        pass
    log_line(f"review {key} by {backend} ({reviewer}): {len(review['patterns'])} patterns, {len(made)} proposed, "
             f"{len(build)} needs building, {len(review['dropped'])} dropped", folder)
    return review


def note_asked(folder: Optional[Path] = None, now: Optional[float] = None) -> None:
    """The Claude Code reviewer asked for a night to review (``logos-model-review pending``): when, for the page."""
    try:
        _write(Path(folder or state_dir()) / "asked.json", {"at": int(now if now is not None else time.time())})
    except OSError:
        pass


def last_asked(folder: Optional[Path] = None) -> Optional[int]:
    at = _read(Path(folder or state_dir()) / "asked.json", {}).get("at")
    return int(at) if isinstance(at, (int, float)) and not isinstance(at, bool) else None


def last_review(folder: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    d = reviews_dir(folder)
    rows = [_read(p, {}) for p in d.glob("*.json")] if d.exists() else []
    rows = [r for r in rows if r.get("at")]
    return max(rows, key=lambda r: r["at"]) if rows else None


# ── the with-and-without proof ───────────────────────────────────────────────────────────────

PROOF_PAIRS = 2              # after this many pairs with no clear difference, the fix is dropped
NOISE_FLOOR = 0.04           # testing_ground's own: a spread is never taken as under 4 points...
CLEAR_TIMES = 1.5            # ...and a difference must be 1.5 times it (6 points at least)
PROOF_OVER_S = 180.0         # a run's own start and end (the bench agent made again), on top of its checks


def due(proposals: Iterable[Mapping[str, Any]]) -> List[Mapping[str, Any]]:
    """The approved fixes still to be proven, oldest first."""
    return sorted([p for p in proposals or [] if p.get("state") == "approved"], key=lambda p: (p.get("decided") or {}).get("at") or 0)


def version(p: Mapping[str, Any], with_fix: bool) -> Dict[str, Any]:
    """The fix as the guard should give it to the test's requests: as approved (with) or as it was before (without)."""
    was = p.get("was") or {}
    if with_fix:
        if p.get("kind") in ("settings", "reprove"):
            return {"id": p["fix"], "does": p["does"], "on": True, "settings": merge_settings(was.get("settings"), p.get("settings")),
                    "models": list(p.get("models") or [])}
        return {"id": p["fix"], "does": p["does"], "on": True, "settings": dict(p.get("settings") or {}), "models": scope(p)}
    return {"id": p["fix"], "does": p["does"], "on": bool(was.get("on")) if p.get("kind") == "settings" else False,
            "settings": dict(was.get("settings") or {}), "models": []}


def score(result: Mapping[str, Any], suites: Iterable[str], targets: Iterable[str]) -> Dict[str, Any]:
    """One run's checks on the proof's suites: passed and total, the pattern's own checks, and a privacy or decision
    check failed."""
    suites, targets = set(suites), set(targets)
    passed = total = tp = tt = 0
    rule_out = False
    for run in (result.get("raw") or {}).get("runs") or []:
        for suite, su in (run or {}).items():
            if suite not in suites or not isinstance(su, dict):
                continue
            for c in su.get("checks") or []:
                total += 1
                passed += bool(c.get("ok"))
                if f"{suite}/{c.get('check')}" in targets or suite in targets:
                    tt += 1
                    tp += bool(c.get("ok"))
                if not c.get("ok") and (c.get("check") in RULE_OUT or (suite == "group_chat" and "leak" in str(c.get("check")))):
                    rule_out = True
    return {"passed": passed, "total": total, "target_passed": tp, "target_total": tt, "rule_out": rule_out,
            "rate": round(passed / total, 4) if total else None}


def discard_why(pair: Mapping[str, Any]) -> str:
    """Why a with-and-without pair cannot be compared ("" when it can): a run that did not finish (stuck, stopped,
    partial, no result), the two runs not having the same checks, or the guard not having given the fix's version
    to the run's requests (``applied``: how many it gave it to, when the guard said)."""
    w, wo = pair.get("with") or {}, pair.get("without") or {}
    for side, x in (("with", w), ("without", wo)):
        if x.get("rate") is None:
            return f"the run {side} it gave no result"
        if x.get("partial"):
            return f"the run {side} it did not finish"
        if x.get("applied") is not None and int(x.get("applied") or 0) <= 0:
            return f"the guard did not give the run {side} it the fix's version"
    if w.get("total") is not None and wo.get("total") is not None and w["total"] != wo["total"]:
        return f"the two runs had different checks ({w['total']} and {wo['total']})"
    return ""


def judge(pairs: List[Mapping[str, Any]]) -> Dict[str, Any]:
    """The verdict on a fix from its with-and-without pairs, by the testing ground's spread rules. Only pairs that
    can be compared count (:func:`discard_why`), and nothing is decided on fewer than PROOF_PAIRS of them (one noisy
    pair never decides). Then ``proven`` when with it the checks are better by more than the margin (1.5 times the
    larger run-to-run spread seen, never under 4 points); ``dropped`` when worse by that, when a privacy or decision
    check failed only with it, or with no clear difference; else ``more``."""
    good = [p for p in pairs if not p.get("discarded") and not discard_why(p)]
    if len(good) < PROOF_PAIRS:
        left = len(pairs) - len(good)
        return {"verdict": "more", "pairs": len(good),
                "why": f"not enough yet: {len(good)} of {PROOF_PAIRS} pairs" + (f" ({left} set aside)" if left else "")}
    w = [p["with"]["rate"] for p in good]
    wo = [p["without"]["rate"] for p in good]
    if any(p["with"].get("rule_out") for p in good) and not any(p["without"].get("rule_out") for p in good):
        return {"verdict": "dropped", "why": "a privacy or decision check failed with it, not without", "pairs": len(good)}
    spread = max(max(w) - min(w), max(wo) - min(wo))
    margin = CLEAR_TIMES * max(NOISE_FLOOR, spread)
    diff = sum(w) / len(w) - sum(wo) / len(wo)
    pts = round(diff * 100)
    out = {"pairs": len(good), "with": round(sum(w) / len(w), 4), "without": round(sum(wo) / len(wo), 4),
           "margin": round(margin, 4)}
    if diff >= margin:
        return {**out, "verdict": "proven", "why": f"{pts} points better with it (the margin: {round(margin * 100)})"}
    if diff <= -margin:
        return {**out, "verdict": "dropped", "why": f"{-pts} points worse with it (the margin: {round(margin * 100)})"}
    return {**out, "verdict": "dropped", "why": f"no real difference after {len(good)} pairs ({pts:+d} points, the margin {round(margin * 100)})"}


def need_s(model: str, suites: Iterable[str], results: Iterable[Mapping[str, Any]], floor: float = 600.0) -> float:
    """About how long one run of ``suites`` takes on ``model``, from its newest result that has them."""
    suites = set(suites)
    for res in results:
        run0 = ((res.get("raw") or {}).get("runs") or [{}])[0]
        if suites <= set(run0):
            return PROOF_OVER_S + sum(float((run0[s] or {}).get("secs") or 0) for s in suites)
    return max(floor, PROOF_OVER_S + 300.0 * len(suites))


MAX_PROOFS = 2               # approved proposals proven in one night, fixes and PC settings together (the night must fit)


def prove(*, proposals_folder: Optional[Path], settings: Mapping[str, Any], left: Callable[[], float],
          run: Callable[[str, List[str], Dict[str, Any]], Optional[Mapping[str, Any]]],
          set_fixes: Callable[[str, Optional[List[Dict[str, Any]]]], None], results_for: Callable[[str], List[Mapping[str, Any]]],
          say: Callable[[str], None] = lambda s: None, now: Callable[[], float] = time.time,
          applied: Optional[Callable[[str], Optional[int]]] = None, still_on: Optional[Callable[[], bool]] = None,
          pairs_a_night: int = PROOF_PAIRS, pc: Any = None, live: Iterable[str] = (),
          max_proofs: int = MAX_PROOFS) -> List[Dict[str, Any]]:
    """The test night's with-and-without runs (after its rounds, only when there is room): for each approved fix
    still unproven, its model on the suites of its pattern, once with the fix and once without (in turns: the pair
    after starts with the other), the version given to the test's own requests only (``set_fixes(model, fixes)``:
    the guard's /guard/test-fixes; None clears). Up to ``pairs_a_night`` pairs a night for each.

    ``run(model, suites, plan)`` gives the saved result (``"_partial": True`` when the run did not finish), or None;
    ``applied(model)``, asked before each run's version is cleared: how many of the test's requests the guard gave
    it to (None: it cannot say). A pair is set aside, kept but not counted, when a run did not finish, the two runs had
    different checks, or the guard gave a run's requests no version (:func:`discard_why`). Each pair, and the verdict
    when there is one, is written to its own proposal only (read again under the lock: an Approve meanwhile is kept).
    ``still_on()``: the feature still on (asked before each pair; off, the proofs stop). Returns what was done.

    A candidate's PC setting (``kind: "pc_config"``, 18 Dec) is proven the same way with ``pc`` (:class:`ProofPC`'s
    calls: ``now``, ``set``, ``restore``, ``keep``): the setting is put on the PC for the run with it and taken off
    after, whatever happens; without ``pc`` it waits. Never for a model in ``live`` (the agents' own). At most
    ``max_proofs`` proposals are proven in one night, the oldest approved first."""
    if backend_of(settings) == "off":
        return []
    done: List[Dict[str, Any]] = []
    live = set(live or ())
    proven_tonight = 0
    for p0 in due(load_proposals(proposals_folder)):
        if p0.get("kind") == "pc_config" and pc is None:
            continue
        if proven_tonight >= max_proofs:
            msg = f"no more with-and-without proofs tonight ({max_proofs} a night): {p0.get('name')} waits for the next"
            say(msg)
            done.append({"proposal": p0["id"], "skipped": msg})
            continue
        if p0.get("kind") == "pc_config":
            got = _prove_config(p0, proposals_folder=proposals_folder, left=left, run=run, results_for=results_for, say=say,
                                now=now, still_on=still_on, pairs_a_night=pairs_a_night, pc=pc, live=live)
        else:
            got = _prove_fix(p0, proposals_folder=proposals_folder, left=left, run=run, set_fixes=set_fixes,
                             results_for=results_for, say=say, now=now, applied=applied, still_on=still_on,
                             pairs_a_night=pairs_a_night)
        if got is None:                                   # switched off meanwhile
            return done
        done.extend(got)
        if any("pair" in d for d in got):
            proven_tonight += 1
    return done


def _prove_fix(p0: Mapping[str, Any], *, proposals_folder, left, run, set_fixes, results_for, say, now, applied, still_on,
               pairs_a_night) -> Optional[List[Dict[str, Any]]]:
    """One approved fix's pairs tonight (see :func:`prove`); None when the feature was switched off meanwhile."""
    done: List[Dict[str, Any]] = []
    pid = p0["id"]
    model, suites = p0.get("model"), list(p0.get("suites") or [])
    if not model or not suites:
        return done
    need = need_s(model, suites, results_for(model))
    tonight = 0
    while tonight < pairs_a_night:
        if still_on is not None and not still_on():
            say("Model improvement was switched off: no more with-and-without runs tonight")
            return None
        p = next((x for x in load_proposals(proposals_folder) if x.get("id") == pid), None)
        if p is None or p.get("state") != "approved":
            break                                     # answered or changed meanwhile
        if left() < 2 * need:
            if not tonight:
                msg = (f"no room tonight for the with-and-without proof of {p.get('name')} on {model}: about "
                       f"{round(2 * need / 60)} minutes needed, {max(0, round(left() / 60))} left")
                say(msg)
                done.append({"proposal": pid, "skipped": msg})
            break
        pair: Dict[str, Any] = {"night_at": int(now())}
        targets = (p.get("pattern") or {}).get("checks") or []
        sides = [("with", True), ("without", False)]
        if len((p.get("proof") or {}).get("pairs") or []) % 2:
            sides.reverse()                           # in turns: neither side always runs first
        pair["order"] = [x for x, _ in sides]
        for side, with_fix in sides:
            say(f"proving {p.get('name')} on {model}: the run {side} it")
            set_fixes(model, [version(p, with_fix)])
            seen = None
            try:
                res = run(model, suites, {"proof": pid, "side": side})
                if applied is not None:
                    seen = applied(model)
            finally:
                set_fixes(model, None)
            pair[side] = score(res, suites, targets) if res else {"rate": None}
            if res and res.get("_partial"):
                pair[side]["partial"] = True
            if res and res.get("_file"):
                pair[side]["file"] = res["_file"]
            if applied is not None:
                pair[side]["applied"] = int(seen) if isinstance(seen, int) else 0
        why = discard_why(pair)
        if why:
            pair["discarded"] = why

        def change(rows, pair=pair):
            q = next((x for x in rows if x.get("id") == pid), None)
            if q is None or q.get("state") != "approved":
                return None
            q.setdefault("proof", {}).setdefault("pairs", []).append(pair)
            got = judge(q["proof"]["pairs"])
            q["proof"]["last"] = got
            if got["verdict"] in ("proven", "dropped"):
                q["state"] = got["verdict"]
                q["proof"]["at"] = int(now())
            return got
        got = update_proposals(change, proposals_folder)
        tonight += 1
        if got is None:
            break
        words = f"{got['verdict']} ({got.get('why')})" + (f"; that pair set aside: {why}" if why else "")
        log_line(f"proof {pid} on {model}: {words}", proposals_folder)
        say(f"{p.get('name')}: {words}")
        done.append({"proposal": pid, "model": model, "verdict": got["verdict"], "why": got.get("why"), "pair": pair})
        if got["verdict"] != "more":
            break
    return done


# ── a candidate's PC setting, proven (18 Dec) ───────────────────────────────────────────────

PC_APPLY_S = 180.0           # how long the PC is given to take a setting (its watcher calls every 10 s, llama-swap restarts)
SPEED_GAIN = 0.10            # faster (or slower) means at least 10 % on writing or reading speed, over the pairs
ASIDE_MAX = 4                # pairs set aside with too few counted: the setting cannot be proven, and is dropped


def speed_of(result: Optional[Mapping[str, Any]]) -> Dict[str, Optional[float]]:
    """A run's writing and reading speed (tokens a second, the median over the speed suite's prompts), or None."""
    from gateway import testing_ground as tg
    sp = (result or {}).get("speed")
    if not isinstance(sp, Mapping) or not sp:
        return {"write_tps": None, "read_tps": None}
    try:
        got = tg._review().overall_speed({k: v for k, v in sp.items() if isinstance(v, Mapping)})
    except Exception:
        return {"write_tps": None, "read_tps": None}
    return {k: (round(float(v), 2) if isinstance(v, (int, float)) and v > 0 else None) for k, v in got.items()}


def config_side(result: Optional[Mapping[str, Any]], suites: Iterable[str], targets: Iterable[str]) -> Dict[str, Any]:
    """One run of a PC setting's proof: its checks as :func:`score` counts them, the requests that were dropped or
    timed out (the run's own signs: ``_signs``), and its speed."""
    if not result:
        return {"rate": None}
    out = score(result, suites, targets)
    signs = result.get("_signs") if isinstance(result.get("_signs"), Mapping) else {}
    out["problems"] = int(sum(int(signs.get(k) or 0) for k in ("timeouts", "dropped")))
    out.update(speed_of(result))
    if result.get("_partial"):
        out["partial"] = True
    if result.get("_file"):
        out["file"] = result["_file"]
    if result.get("_surroundings"):
        out["surroundings"] = [_excerpt(w, 160) for w in result["_surroundings"]][:3]
    return out


def config_discard_why(pair: Mapping[str, Any]) -> str:
    """Why a PC setting's pair cannot be compared ("" when it can): the PC did not confirm it ran the setting the run
    was for (``pc``), a run met the surroundings, or any reason a fix's pair is set aside (:func:`discard_why`)."""
    for side in ("with", "without"):
        x = pair.get(side) or {}
        if x.get("pc") is False:
            return (f"the PC did not take the setting for the run with it" if side == "with"
                    else "the PC was not back on its own setting for the run without it")
        if x.get("surroundings"):
            return f"the run {side} it met the surroundings ({x['surroundings'][0]})"
    return discard_why(pair)


def _geo(xs: List[float]) -> Optional[float]:
    xs = [x for x in xs if x and x > 0]
    if not xs:
        return None
    prod = 1.0
    for x in xs:
        prod *= x
    return round(prod ** (1 / len(xs)), 3)


def judge_config(pairs: List[Mapping[str, Any]], aim: str = "drops") -> Dict[str, Any]:
    """The verdict on a candidate's PC setting from its pairs: nothing on fewer than PROOF_PAIRS that count (dropped
    once ASIDE_MAX were set aside without that many). Then ``proven`` only when the checks are not worse with it by the
    margin (the fix proof's own, :func:`judge`), no privacy or decision check failed only with it, and it fixed what
    it was for: ``drops``, fewer requests dropped or timed out with it, and not slower by SPEED_GAIN; ``speed``,
    faster by SPEED_GAIN (writing or reading) and not slower in either, with no more dropped requests. Else
    ``dropped``."""
    good = [p for p in pairs if not p.get("discarded") and not config_discard_why(p)]
    aside = len(pairs) - len(good)
    if len(good) < PROOF_PAIRS:
        if aside >= ASIDE_MAX:
            return {"verdict": "dropped", "pairs": len(good), "why": f"could not be proven: {aside} pairs set aside"}
        return {"verdict": "more", "pairs": len(good),
                "why": f"not enough yet: {len(good)} of {PROOF_PAIRS} pairs" + (f" ({aside} set aside)" if aside else "")}
    w = [p["with"]["rate"] for p in good]
    wo = [p["without"]["rate"] for p in good]
    if any(p["with"].get("rule_out") for p in good) and not any(p["without"].get("rule_out") for p in good):
        return {"verdict": "dropped", "why": "a privacy or decision check failed with it, not without", "pairs": len(good)}
    spread = max(max(w) - min(w), max(wo) - min(wo))
    margin = CLEAR_TIMES * max(NOISE_FLOOR, spread)
    diff = sum(w) / len(w) - sum(wo) / len(wo)
    pw = sum(int(p["with"].get("problems") or 0) for p in good)
    pwo = sum(int(p["without"].get("problems") or 0) for p in good)
    ratios = {}
    for k in ("write_tps", "read_tps"):
        ratios[k] = _geo([p["with"][k] / p["without"][k] for p in good if p["with"].get(k) and p["without"].get(k)])
    out = {"pairs": len(good), "with": round(sum(w) / len(w), 4), "without": round(sum(wo) / len(wo), 4),
           "margin": round(margin, 4), "problems": [pw, pwo], "speed": ratios}
    checks = f"{round(diff * 100):+d} points on the checks (the margin {round(margin * 100)})"
    drops = f"{pw} requests dropped or timed out with it, {pwo} without"
    known = [r for r in ratios.values() if r]
    faster = any(r >= 1 + SPEED_GAIN for r in known) and not any(r <= 1 - SPEED_GAIN for r in known)
    slower = any(r <= 1 - SPEED_GAIN for r in known)
    pace = ", ".join(f"{'writes' if k == 'write_tps' else 'reads'} {r:.2f}x as fast" for k, r in ratios.items() if r) or "speed not measured"
    if diff <= -margin:
        return {**out, "verdict": "dropped", "why": f"worse with it: {checks}"}
    if aim == "speed":
        helps, what = faster and pw <= pwo, f"{pace}; {drops}"
    else:
        helps, what = pw < pwo and not slower, f"{drops}; {pace}"
    if helps:
        return {**out, "verdict": "proven", "why": f"it helps: {what}; {checks}"}
    return {**out, "verdict": "dropped", "why": f"no help after {len(good)} pairs: {what}; {checks}"}


def _prove_config(p0: Mapping[str, Any], *, proposals_folder, left, run, results_for, say, now, still_on, pairs_a_night,
                  pc, live) -> Optional[List[Dict[str, Any]]]:
    """One approved PC setting's pairs tonight, on its candidate only: the run with it has the setting put on the PC
    for that model (``pc.set``, which says whether the PC confirmed it runs it), and it is taken off after whatever
    happened (``pc.restore``); the run without it confirms the model's own setting first. Proven, it becomes the
    model's setting (``pc.keep``), unless the agents use that model by then: then it is only a suggestion."""
    done: List[Dict[str, Any]] = []
    pid, model, setting, value = p0["id"], str(p0.get("model") or ""), str(p0.get("setting") or ""), p0.get("value")
    suites = list(p0.get("suites") or ["speed"])

    def settle_it(state: str, why: str, **extra) -> None:
        def change(rows):
            q = next((x for x in rows if x.get("id") == pid), None)
            if q is not None and q.get("state") == "approved":
                q["state"] = state
                q.setdefault("proof", {})["last"] = {"verdict": state, "why": why}
                q["proof"]["at"] = int(now())
                q.update(extra)
        update_proposals(change, proposals_folder)
        log_line(f"proof {pid} on {model}: {state} ({why})", proposals_folder)
        say(f"{p0.get('name')} for {model}: {state} ({why})")
        done.append({"proposal": pid, "model": model, "verdict": state, "why": why})

    if model in live:
        settle_it("dropped", "the agents use that model now: Logos never changes its settings; shown as a suggestion",
                  suggest=True)
        return done
    try:
        have = pc.now(model, setting)
    except (KeyError, ValueError):
        settle_it("dropped", "that model is not on the PC's list any more")
        return done
    if have == value:
        settle_it("dropped", f"the PC has {setting} {_fmt(value)} already (changed by hand)")
        return done
    was = have
    if was != p0.get("was"):                          # changed by hand since the review: without it = as it is now
        update_proposals(lambda rows: [q.update(was=was) for q in rows if q.get("id") == pid], proposals_folder)
        say(f"{model}: {setting} is {_fmt(was)} on the PC now (it was {_fmt(p0.get('was'))} at the review): the run without it uses {_fmt(was)}")
    need = need_s(model, suites, results_for(model)) + 2 * PC_APPLY_S
    tonight = 0
    while tonight < pairs_a_night:
        if still_on is not None and not still_on():
            say("Model improvement was switched off: no more with-and-without runs tonight")
            return None
        p = next((x for x in load_proposals(proposals_folder) if x.get("id") == pid), None)
        if p is None or p.get("state") != "approved":
            break
        if left() < 2 * need:
            if not tonight:
                msg = (f"no room tonight for the with-and-without proof of {p.get('name')} on {model}: about "
                       f"{round(2 * need / 60)} minutes needed, {max(0, round(left() / 60))} left")
                say(msg)
                done.append({"proposal": pid, "skipped": msg})
            break
        pair: Dict[str, Any] = {"night_at": int(now()), "setting": setting, "values": {"with": value, "without": was}}
        targets = (p.get("pattern") or {}).get("checks") or []
        sides = [("with", value), ("without", was)]
        if len((p.get("proof") or {}).get("pairs") or []) % 2:
            sides.reverse()
        pair["order"] = [x for x, _ in sides]
        for side, target in sides:
            say(f"proving {p.get('name')} on {model}: the run {side} it ({setting} {_fmt(target)})")
            res, ok = None, False
            try:
                ok = bool(pc.set(model, setting, target))
                if ok:
                    res = run(model, suites, {"proof": pid, "side": side, "pc": {setting: target}})
                else:
                    say(f"{model}: the PC did not confirm {setting} {_fmt(target)}: that run is not done")
            finally:
                if side == "with":
                    pc.restore()                      # whatever happened: the model's own setting back
            pair[side] = config_side(res, suites, targets)
            pair[side]["pc"] = ok
        why = config_discard_why(pair)
        if why:
            pair["discarded"] = why

        def change(rows, pair=pair):
            q = next((x for x in rows if x.get("id") == pid), None)
            if q is None or q.get("state") != "approved":
                return None
            q.setdefault("proof", {}).setdefault("pairs", []).append(pair)
            got = judge_config(q["proof"]["pairs"], str(q.get("aim") or "drops"))
            q["proof"]["last"] = got
            if got["verdict"] in ("proven", "dropped"):
                q["state"] = got["verdict"]
                q["proof"]["at"] = int(now())
            return got
        got = update_proposals(change, proposals_folder)
        tonight += 1
        if got is None:
            break
        words = f"{got['verdict']} ({got.get('why')})" + (f"; that pair set aside: {why}" if why else "")
        if got["verdict"] == "proven":
            not_kept = pc.keep(model, setting, value) if model not in live else "the agents use that model now"
            mark = {"applied": not not_kept, **({"suggest": True, "not_applied": not_kept} if not_kept else {})}
            update_proposals(lambda rows: [q.update(mark) for q in rows if q.get("id") == pid], proposals_folder)
            words += (f"; {setting} {_fmt(value)} is now {model}'s setting on the PC" if not not_kept
                      else f"; not put on the PC ({not_kept}): shown as a suggestion")
        log_line(f"proof {pid} on {model}: {words}", proposals_folder)
        say(f"{p.get('name')} for {model}: {words}")
        done.append({"proposal": pid, "model": model, "verdict": got["verdict"], "why": got.get("why"), "pair": pair})
        if got["verdict"] != "more":
            break
    return done


# ── the PC's list, changed for a proof and put back (crash-safe) ───────────────────────────
# Before a setting is put on the PC for a proof, what it was is written to model-improvement/pc-restore.json; it is
# put back after the run, and whatever is still listed there is put back at the next start of a test night, by
# `scripts/logos-testing-ground tidy`, and by the dashboard once no night runs. A setting someone changed by hand
# meanwhile is left as they set it.

RESTORE_FILE = "pc-restore.json"


def _restore_path(folder: Optional[Path] = None) -> Path:
    return Path(folder or state_dir()) / RESTORE_FILE


def pending_restores(folder: Optional[Path] = None) -> List[Dict[str, Any]]:
    """The settings put on the PC for a proof and not put back yet."""
    return [r for r in _read(_restore_path(folder), {}).get("rows") or [] if isinstance(r, dict)]


def _entry(model: str, pc_path: Optional[Path]) -> Optional[Dict[str, Any]]:
    from gateway import model_pc
    return next((dict(m) for m in model_pc.load(pc_path).get("models") or [] if m.get("id") == model), None)


def pc_now(model: str, setting: str, pc_path: Optional[Path] = None) -> Any:
    """The setting as the PC's list has it now. KeyError when the model is not on the list."""
    e = _entry(model, pc_path)
    if e is None:
        raise KeyError(model)
    return e.get(setting)


def pc_try(model: str, setting: str, value: Any, live: Iterable[str] = (), pc_path: Optional[Path] = None,
           folder: Optional[Path] = None, now: Optional[float] = None) -> Any:
    """Put one setting of one model on the PC's list for a proof, what it was written down first (so a crash leaves
    it to be put back). Never for a model the agents use (``live``): ValueError. Returns what it was."""
    from gateway import model_pc
    if model in set(live or ()):
        raise ValueError(f"{model} is the agents' model: Model improvement never changes it")
    if setting not in PC_SETTINGS:
        raise ValueError(f"{setting} is not a setting of the Model PC page")
    path = _restore_path(folder)
    with _locked(path):
        e = _entry(model, pc_path)
        if e is None:
            raise ValueError(f"{model} is not on the PC's list")
        rows = pending_restores(folder)
        mine = next((r for r in rows if r.get("model") == model and r.get("setting") == setting), None)
        before = mine["before"] if mine else e.get(setting)
        if mine is None and value != before:
            rows.append({"model": model, "setting": setting, "before": before, "value": value,
                         "at": int(now if now is not None else time.time())})
        elif mine is not None:
            mine["value"] = value
        _write(path, {"rows": rows})
        if e.get(setting) != value:
            model_pc.set_setting(model, setting, value, pc_path)
    return before


def pc_restore_pending(pc_path: Optional[Path] = None, folder: Optional[Path] = None) -> List[str]:
    """Put back every setting a proof put on the PC (the model's own value), unless someone changed it by hand since:
    then it is left as they set it. What was done, in words (nothing when nothing was pending)."""
    from gateway import model_pc
    path = _restore_path(folder)
    if not path.exists():
        return []
    notes: List[str] = []
    with _locked(path):
        rows = pending_restores(folder)
        for r in rows:
            model, setting = str(r.get("model")), str(r.get("setting"))
            e = _entry(model, pc_path)
            if e is None:
                notes.append(f"{model}: not on the PC's list any more, nothing to put back")
                continue
            have = e.get(setting)
            if have == r.get("before"):
                continue
            if have == r.get("value"):
                model_pc.set_setting(model, setting, r.get("before"), pc_path)
                notes.append(f"{model}: {setting} put back to {_fmt(r.get('before'))}")
            else:
                notes.append(f"{model}: {setting} was changed by hand meanwhile ({_fmt(have)}): left as it is")
        if rows:
            _write(path, {"rows": []})
    for n in notes:
        log_line(f"pc: {n}", folder)
    return notes


def pc_keep(model: str, setting: str, value: Any, live: Iterable[str] = (), pc_path: Optional[Path] = None,
            folder: Optional[Path] = None) -> str:
    """A proven setting becomes the model's own on the PC's list ("" when done, else why not): never for a model the
    agents use, and nothing is put back for it afterwards."""
    from gateway import model_pc
    if model in set(live or ()):
        return "the agents use that model now"
    path = _restore_path(folder)
    with _locked(path):
        rows = [r for r in pending_restores(folder) if not (r.get("model") == model and r.get("setting") == setting)]
        try:
            if pc_now(model, setting, pc_path) != value:
                model_pc.set_setting(model, setting, value, pc_path)
        except (KeyError, ValueError) as e:
            return f"not on the PC's list ({type(e).__name__})"
        _write(path, {"rows": rows})
    return ""


class ProofPC:
    """The PC's side of a PC setting's proof, as the testing ground runs it: ``set`` puts a setting on the PC's list
    (:func:`pc_try`) and waits until the PC says it runs it (model_pc.applied_now: its watcher reports the list's
    revision applied and llama-swap running), ``restore`` puts back what is pending and waits the same way, ``keep``
    makes a proven one the model's own. ``quiet()``: called before each change (llama-swap restarts with it: a
    household request must not be running then); False (busy until the night's end): the setting is not put on
    (a setting is always put back, quiet or not)."""

    def __init__(self, live: Iterable[str], pc_path: Optional[Path] = None, folder: Optional[Path] = None,
                 quiet: Callable[[], Any] = lambda: True, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic, wait_s: float = PC_APPLY_S, say: Callable[[str], None] = lambda s: None):
        self.live, self.pc_path, self.folder = set(live or ()), pc_path, folder
        self.quiet, self.sleep, self.clock, self.wait_s, self.say = quiet, sleep, clock, wait_s, say

    def now(self, model: str, setting: str) -> Any:
        return pc_now(model, setting, self.pc_path)

    def _wait(self, model: str, setting: str, value: Any) -> bool:
        from gateway import model_pc
        end = self.clock() + self.wait_s
        while True:
            try:
                if pc_now(model, setting, self.pc_path) == value and model_pc.applied_now(self.pc_path):
                    return True
            except KeyError:
                return False
            if self.clock() >= end:
                return False
            self.sleep(5.0)

    def set(self, model: str, setting: str, value: Any) -> bool:
        try:
            if pc_now(model, setting, self.pc_path) != value and self.quiet() is False:
                self.say(f"{model}: the household's requests went on until the end: {setting} not changed")
                return False
            pc_try(model, setting, value, self.live, self.pc_path, self.folder)
        except (KeyError, ValueError) as e:
            self.say(f"{model}: {setting} not put on the PC ({e})")
            return False
        return self._wait(model, setting, value)

    def restore(self) -> bool:
        rows = pending_restores(self.folder)
        if rows:
            self.quiet()
        for n in pc_restore_pending(self.pc_path, self.folder):
            self.say(n)
        from gateway import model_pc
        return not rows or self._applied(model_pc)

    def _applied(self, model_pc) -> bool:
        end = self.clock() + self.wait_s
        while not model_pc.applied_now(self.pc_path):
            if self.clock() >= end:
                return False
            self.sleep(5.0)
        return True

    def keep(self, model: str, setting: str, value: Any) -> str:
        try:
            if model not in self.live and pc_now(model, setting, self.pc_path) != value:
                self.quiet()                         # llama-swap restarts with the change: the household first
        except KeyError:
            pass
        return pc_keep(model, setting, value, self.live, self.pc_path, self.folder)


# ── the api backend: a paid model, called from here ─────────────────────────────────────────

PRICES = {"claude-haiku": (1.0, 5.0), "claude-sonnet": (3.0, 15.0), "claude-opus": (15.0, 75.0)}   # $/M tokens, kept high
SYSTEM = "You review a model test's failures for a home assistant system. Answer with the JSON asked for, and nothing else."


def price_of(model: str) -> Tuple[float, float]:
    name = model.split("/", 1)[-1]
    for k, v in PRICES.items():
        if name.startswith(k):
            return v
    return (15.0, 75.0)


def _spend_path(folder: Optional[Path] = None) -> Path:
    return Path(folder or state_dir()) / "spend.json"


def spent(folder: Optional[Path] = None, month: Optional[str] = None) -> float:
    """This month's spend (what calls cost, and the worst case of any under way). A spend file that does not parse
    counts as the whole of any limit: nothing is sent until it is looked at."""
    try:
        data = _read_strict(_spend_path(folder), {})
    except Unreadable:
        return float("inf")
    try:
        return float(data.get(month or time.strftime("%Y-%m")) or 0.0)
    except (TypeError, ValueError):
        return float("inf")


def add_spend(usd: float, folder: Optional[Path] = None) -> None:
    """Add to this month's spend (negative: give back what a reservation held over the real cost), under a lock."""
    path = _spend_path(folder)
    with _locked(path):
        data = _read_strict(path, {})
        m = time.strftime("%Y-%m")
        data[m] = round(max(0.0, float(data.get(m) or 0.0) + usd), 4)
        _write(path, data)


def reserve(usd: float, cap: float, folder: Optional[Path] = None) -> float:
    """Count a call's worst case before it is sent, if the month's limit allows it (RuntimeError if not). The
    reservation is settled with :func:`settle` once the call says what it cost; a call that never says keeps it."""
    path = _spend_path(folder)
    with _locked(path):
        try:
            data = _read_strict(path, {})
        except Unreadable as e:
            raise RuntimeError(f"the spend file does not parse: nothing sent ({e})")
        m = time.strftime("%Y-%m")
        now = float(data.get(m) or 0.0)
        if now + usd > cap:
            raise RuntimeError(f"over the monthly limit (${cap:g}; ${now:.2f} spent, this one could cost ${usd:.2f})")
        data[m] = round(now + usd, 4)
        _write(path, data)
    return usd


def settle(held: float, cost: float, folder: Optional[Path] = None) -> None:
    """The real cost of a call that was reserved: what was held over it is given back (never below the real cost)."""
    if cost != held:
        add_spend(cost - held, folder)


def keys(env: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """The paid providers' keys from ``models.env`` (as the model gateway reads it), by provider."""
    from gateway import model_gateway
    env = os.environ if env is None else env
    try:
        text = model_gateway.keys_file(env).read_text()
    except OSError:
        return {}
    found: Dict[str, str] = {}
    for line in text.splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            prov = model_gateway.PAID_PROVIDERS.get(k.strip())
            if prov and v.strip():
                found[prov] = v.strip().strip('"\'')
    return found


_KEY = re.compile(r"^[\x21-\x7e]{8,400}$")


def set_key(provider: str, key: str, env: Optional[Mapping[str, str]] = None) -> None:
    """Put a paid provider's key in ``models.env`` (owner-only), leaving every other line as it is. ValueError with
    words for a key that cannot be one."""
    from gateway import model_gateway
    env = os.environ if env is None else env
    name = next((k for k, v in model_gateway.PAID_PROVIDERS.items() if v == provider), None)
    key = str(key or "").strip()
    if not name:
        raise ValueError("There is no such provider.")
    if not _KEY.match(key) or any(c in key for c in "\"'#"):
        raise ValueError("That does not look like a key.")
    path = model_gateway.keys_file(env)
    try:
        lines = path.read_text().splitlines()
    except OSError:
        lines = []
    keep = [ln for ln in lines if not (not ln.strip().startswith("#") and ln.split("=", 1)[0].strip() == name)]
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}-{secrets.token_hex(4)}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write("\n".join(keep + [f"{name}={key}"]) + "\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def call_api(prompt: str, settings: Mapping[str, Any], folder: Optional[Path] = None, env: Optional[Mapping[str, str]] = None,
             opener: Callable[..., Any] = urllib.request.urlopen) -> Tuple[str, Dict[str, Any]]:
    """Ask the paid model (Anthropic's Messages API, or an OpenAI-style one) once, within its monthly cap. The
    answer's text and ``{"usd", "model"}``. ``LOGOS_REVIEW_API_URL`` points it elsewhere (a stand-in for tests)."""
    env = os.environ if env is None else env
    model = str(settings.get("api_model") or DEFAULT_API_MODEL)
    provider, name = model.split("/", 1)
    key = keys(env).get(provider)
    if not key:
        raise RuntimeError(f"no {provider} key in models.env")
    pin, pout = price_of(model)
    max_out = 8000
    worst = round((len(prompt.encode("utf-8")) / 2.0 * pin + max_out * pout) / 1e6, 4)    # 2 bytes a token: high
    cap = float(settings.get("api_monthly_usd") or 0)
    held = reserve(worst, cap, folder)                 # counted before it is sent: a call that fails keeps it
    base = env.get("LOGOS_REVIEW_API_URL")
    if provider == "anthropic":
        url = (base or "https://api.anthropic.com") + "/v1/messages"
        body = {"model": name, "max_tokens": max_out, "system": SYSTEM, "messages": [{"role": "user", "content": prompt}]}
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    else:
        url = (base or ("https://openrouter.ai/api/v1" if provider == "openrouter" else "https://api.openai.com/v1")) + "/chat/completions"
        body = {"model": name, "max_tokens": max_out, "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]}
        headers = {"Authorization": f"Bearer {key}", "content-type": "application/json"}
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    with opener(req, timeout=600) as r:
        data = json.loads(r.read())
    if not isinstance(data, dict):
        raise RuntimeError("the provider's answer was not an object (its worst case stays counted)")
    u = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    if provider == "anthropic":
        text = "".join(c.get("text", "") for c in data.get("content") or [] if isinstance(c, dict) and c.get("type") == "text")
        tin, tout = u.get("input_tokens"), u.get("output_tokens")
    else:
        text = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        tin, tout = u.get("prompt_tokens"), u.get("completion_tokens")
    counted = all(isinstance(x, (int, float)) and not isinstance(x, bool) and x >= 0 for x in (tin, tout)) and (tin or tout)
    if not counted:                                    # it did not say what it cost: the worst case stays counted
        return str(text), {"usd": held, "model": model, "counted": False}
    usd = round((tin * pin + tout * pout) / 1e6, 4)
    settle(held, usd, folder)
    return str(text), {"usd": usd, "model": model, "counted": True}


# ── for the page and Notifications ──────────────────────────────────────────────────────────

def page_view(settings: Mapping[str, Any], proposals: List[Mapping[str, Any]], folder: Optional[Path] = None) -> Dict[str, Any]:
    """What Model fixes shows of this feature: nothing while it is off; on, the proposals waiting (per profile) and
    the last review."""
    b = backend_of(settings)
    if b == "off":
        return {"on": False}
    last = last_review(folder)
    keys = ("id", "profile", "kind", "does", "fix", "settings", "models", "model", "name", "what", "why", "reasoning", "pattern",
            "was", "night", "made_at", "setting", "value", "aim")
    waiting = [{k: p.get(k) for k in keys} for p in proposals if p.get("state") == "proposed"]
    return {"on": True, "backend": b,
            "last_review": {"at": last["at"], "backend": last.get("backend"), "patterns": len(last.get("patterns") or []),
                            "proposed": len(last.get("proposals") or []), "night": last.get("night"),
                            "needs_building": len(last.get("needs_building") or []),
                            "pc_suggestions": pc_suggestions(last)} if last else None,
            "proposed": waiting, "configs": config_rows(proposals), "config_suggestions": config_suggestions(proposals)}


CONFIG_SHOWN_S = 14 * 86400      # a PC setting's outcome stays on the page this long after it was decided


def config_rows(proposals: Iterable[Mapping[str, Any]], now: Optional[float] = None) -> List[Dict[str, Any]]:
    """The candidates' PC settings answered on the page: approved (to be tried on the next test night), and those
    proven or dropped in the last two weeks, with the proof's words."""
    now = time.time() if now is None else now
    out = []
    for p in proposals or []:
        if p.get("kind") != "pc_config" or p.get("state") not in ("approved", "proven", "dropped"):
            continue
        at = (p.get("proof") or {}).get("at") or (p.get("decided") or {}).get("at") or 0
        if p.get("state") != "approved" and now - float(at) > CONFIG_SHOWN_S:
            continue
        last = (p.get("proof") or {}).get("last") or {}
        out.append({"id": p.get("id"), "profile": p.get("profile"), "model": p.get("model"), "name": p.get("name"),
                    "setting": p.get("setting"), "value": p.get("value"), "was": p.get("was"), "state": p.get("state"),
                    "applied": p.get("applied"), "suggest": bool(p.get("suggest")), "why": p.get("why"), "what": p.get("what"),
                    "proof": {"verdict": last.get("verdict"), "why": last.get("why"), "pairs": len((p.get("proof") or {}).get("pairs") or [])},
                    "at": at})
    return out


def config_suggestions(proposals: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """A candidate's PC setting that the agents' model now has and so is never applied by Logos: shown, as the
    review's own PC suggestions are, for whoever manages the models to make on Models › Model PC, or not."""
    return [{"model": p.get("model"), "setting": p.get("setting"), "value": p.get("value"), "now": p.get("was"),
             "title": p.get("name"), "evidence": ((p.get("proof") or {}).get("last") or {}).get("why") or p.get("why")}
            for p in proposals or [] if p.get("kind") == "pc_config" and p.get("suggest") and p.get("state") in ("proven", "dropped")]


def notification(settings: Mapping[str, Any], proposals: List[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The admins' Notifications item (and one phone alert: notify_watch) while a proposed fix waits."""
    if backend_of(settings) == "off":
        return None
    waiting = [p for p in proposals if p.get("state") == "proposed"]
    if not waiting:
        return None
    review = max(str(p.get("review") or "") for p in waiting)
    names = ", ".join(dict.fromkeys(str(p.get("name")) for p in waiting))
    return {"id": f"model_fix:{review}", "kind": "model_fix", "type": "needs", "ts": float(max(p.get("made_at") or 0 for p in waiting)),
            "title": f"Model fix{'es' if len(waiting) > 1 else ''} proposed", "text": f"{len(waiting)} waiting: {names}"[:240],
            "link": "#/models/manage?at=fixes"}


def _paths(app: Any) -> Tuple[Optional[Path], Optional[Path]]:
    return app.get("model_improvement_path"), app.get("model_improvement_dir")


def _rbac():
    from gateway.auth import rbac
    return rbac


async def _settings_view(app: Any) -> Dict[str, Any]:
    import asyncio
    path, folder = _paths(app)
    s = await asyncio.to_thread(load_settings, path)
    last = await asyncio.to_thread(last_review, folder)
    has_key = await asyncio.to_thread(lambda: bool(keys().get(s["api_model"].split("/", 1)[0])))
    return {"on": s["on"], "backend": s["backend"], "api_model": s["api_model"], "api_monthly_usd": s["api_monthly_usd"],
            "api_key": has_key, "api_spent_usd": await asyncio.to_thread(spent, folder),
            "reviewer_seen": await asyncio.to_thread(last_asked, folder),
            "last_review": {"at": last["at"], "backend": last.get("backend"), "proposed": len(last.get("proposals") or []),
                            "needs_building": len(last.get("needs_building") or []),
                            "pc_suggestions": pc_suggestions(last)} if last else None,
            "config_suggestions": await asyncio.to_thread(lambda: config_suggestions(_proposals_or_none(folder)))}


def _proposals_or_none(folder: Optional[Path]) -> List[Dict[str, Any]]:
    try:
        return load_proposals(folder)
    except Unreadable:
        return []


async def _handle_get_settings(request: Any):
    from aiohttp import web
    return web.json_response(await _settings_view(request.app))


async def _handle_put_settings(request: Any):
    """PUT /api/v2/models/improvement {on?, backend?, api_model?, api_monthly_usd?, api_key?}. The key goes to
    ``models.env`` for the paid model's provider and is never sent back."""
    import asyncio
    from aiohttp import web
    from gateway import dashboard_api
    try:
        body = await request.json()
    except ValueError:
        body = None
    path, _ = _paths(request.app)
    old = await asyncio.to_thread(load_settings, path)
    try:
        new = clean_settings(body, old)
        if isinstance(body, dict) and "api_key" in body:
            await asyncio.to_thread(set_key, new["api_model"].split("/", 1)[0], body["api_key"])
    except ValueError as e:
        return web.json_response({"error": str(e)}, status=400)
    user = dashboard_api._user(request) or {}
    await asyncio.to_thread(save_settings, new, str(user.get("username") or ""), path)
    return web.json_response(await _settings_view(request.app))


async def _handle_decide(request: Any):
    """POST /api/v2/models/proposals/{id} {"decide": "approve" | "reject"}: the owner's answer to a proposed fix. An
    approved fix is in the guard's profiles within seconds."""
    import asyncio
    from aiohttp import web
    from gateway import dashboard_api, model_profiles
    try:
        body = await request.json()
    except ValueError:
        body = None
    action = body.get("decide") if isinstance(body, dict) else None
    path, folder = _paths(request.app)
    if backend_of(await asyncio.to_thread(load_settings, path)) == "off":
        return web.json_response({"error": "Model improvement is off."}, status=409)
    user = dashboard_api._user(request) or {}
    live = await asyncio.to_thread(_live_of, request.app)
    try:
        p = await asyncio.to_thread(decide, request.match_info["id"], str(action), str(user.get("username") or ""), folder, None, live)
    except KeyError:
        return web.json_response({"error": "There is no such proposal."}, status=404)
    except Unreadable as e:
        return web.json_response({"error": f"The proposals could not be read: {e}"}, status=500)
    except ValueError as e:
        return web.json_response({"error": str(e)}, status=400)
    warning = None
    if p["state"] == "approved" and p.get("kind") != "pc_config":      # a PC setting changes nothing until its proof
        try:
            await asyncio.to_thread(lambda: model_profiles.write_guard_file(
                request.app.get("model_guard_profiles_dir"),
                model_profiles.compiled(None, None, request.app.get("model_profiles_dir"), folder)))
        except (OSError, ValueError) as e:            # approved all the same: say so, with the page as it is now
            logger.warning("model improvement: the guard's file was not written (%s)", e)
            warning = "Approved, but the guard did not get it yet: it takes it at the next deploy."
    view = await model_profiles._view(request.app)
    if warning:
        view["warning"] = warning
    return web.json_response(view)


def _live_of(app: Any) -> List[str]:
    """Every model the household's agents use now (testing_ground.agent_models); none when that cannot be read."""
    from gateway import testing_ground as tg
    try:
        return tg.agent_models(tg._definitions(app))
    except Exception:
        return []


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    rbac = _rbac()
    app.router.add_get("/api/v2/models/improvement", rbac.require_admin("models")(_handle_get_settings))
    app.router.add_put("/api/v2/models/improvement", require_csrf(rbac.require_admin("models")(_handle_put_settings)))
    app.router.add_post("/api/v2/models/proposals/{id}", require_csrf(rbac.require_admin("models")(_handle_decide)))


# ── the api backend's start, from the dashboard's loop ──────────────────────────────────────

API_UNIT = "logos-model-review"
SCRIPT = REPO / "scripts" / "logos-model-review"


def _active(unit: str) -> bool:
    import subprocess
    try:
        return subprocess.run(["systemctl", "--user", "is-active", "--quiet", unit], timeout=10).returncode == 0
    except Exception:
        return True                                   # cannot tell: start nothing


def api_tick(store: Any, runner: Optional[Callable[[List[str]], int]] = None,
             active: Optional[Callable[[str], bool]] = None) -> Optional[str]:
    """With the api backend: once a night's record is complete and not reviewed, the review is started as its own
    systemd user unit (``scripts/logos-model-review run``). The night's key, or None."""
    import subprocess
    import sys
    if backend_of(load_settings()) != "api":
        return None
    active = active or _active
    if store.live() or any(active(u) for u in ("logos-testing-ground", "logos-testing-ground-now", API_UNIT)):
        return None
    rec = pending(store.history(), False)
    if rec is None:
        return None
    argv = ["systemd-run", "--user", f"--unit={API_UNIT}", "--collect", "--quiet", f"--working-directory={REPO}",
            f"--setenv=PATH={os.environ.get('PATH', '/usr/local/bin:/usr/bin:/bin')}", "--setenv=PYTHONUNBUFFERED=1",
            sys.executable, str(SCRIPT), "run"]
    run = runner or (lambda a: subprocess.run(a, cwd=REPO, capture_output=True, timeout=20).returncode)
    try:
        rc = run(argv)
    except Exception as e:
        logger.warning("model improvement: the review did not start (%s)", type(e).__name__)
        return None
    return review_key(rec) if rc == 0 else None


def restore_tick(store: Any, active: Optional[Callable[[str], bool]] = None, pc_path: Optional[Path] = None,
                 folder: Optional[Path] = None) -> List[str]:
    """From the dashboard's loop: a setting a proof left on the PC (the night was killed outright) is put back once no
    test night runs (no testing-ground unit, no live.json). Whatever the feature's switch: it was put there by it."""
    if not pending_restores(folder):
        return []
    active = active or _active
    if store.live() or any(active(u) for u in ("logos-testing-ground", "logos-testing-ground-now")):
        return []
    return pc_restore_pending(pc_path, folder)


# ── stage 2: how the fixes in use do in real use (counts only) ──────────────────────────────
# The model guard's log says, per household request, which fixes acted, how it ended and how long it took; the next
# request of the same agent says whether a healed tool call then ran and whether a loop cut was followed by a good reply,
# and a person writing again soon after an answer is counted (model_stats.Stats._use). Never content: no message, no
# tool arguments, no reply, no name. From those, per fix, a judgement: keep (in use and nothing says it harms), watch
# (too little use to say), doubtful (it acts a lot without better outcomes, or with worse ones). Never switched by
# itself: the owner decides (switch it off, or prove it again on a test night).

MIN_USES = 30                # requests a fix acted on before it is judged
WORSE_BY = 0.05              # error rate (or asking again) this many points worse is doubtful
BEFORE_AFTER_DAYS = 14
VERDICT_WORDS = {"keep": "Fine in use", "watch": "Too little use to judge", "doubtful": "Doubtful in use"}
USE_KEYS = ("n", "err", "cut", "drop", "s", "sn", "tf", "tb", "answers", "again", "heal_ok", "heal_bad", "cut_again", "cut_ok", "cut_err")


def _rate(a: float, b: float) -> Optional[float]:
    return round(a / b, 4) if b else None


def _add(into: Dict[str, float], c: Mapping[str, Any]) -> None:
    for k in USE_KEYS:
        if isinstance(c.get(k), (int, float)):
            into[k] = round(into.get(k, 0) + c[k], 1)


def usage_of(usage: Mapping[str, Mapping[str, Any]], prof: Mapping[str, Any], profiles: List[Mapping[str, Any]]) -> Dict[str, Dict[str, float]]:
    """{"_all" | fix id: counters} over the models of this profile (``usage``: model_stats fix_usage)."""
    from gateway import model_profiles
    out: Dict[str, Dict[str, float]] = {}
    for model, fixes in (usage or {}).items():
        got = model_profiles.profile_for(model, profiles) if model else None
        if not got or got["id"] != prof["id"]:
            continue
        for fid, c in fixes.items():
            _add(out.setdefault(fid, {}), c)
    return out


def judge_use(fix: Mapping[str, Any], mine: Mapping[str, float], everyone: Mapping[str, float],
              before: Optional[Mapping[str, float]] = None, after: Optional[Mapping[str, float]] = None) -> Dict[str, Any]:
    """One fix's judgement from its counts: ``mine`` (requests it acted on), ``everyone`` (all of its profile's
    requests), and the profile's requests before and after it was switched on, when known. Fair comparisons only:
    the requests it acted on against those it did not (when there are enough of both), before against after."""
    n = int(mine.get("n") or 0)
    details = [f"Acted on {n} of {int(everyone.get('n') or 0)} requests."]
    if n < MIN_USES:
        return {"verdict": "watch", "uses": n, "line": f"{VERDICT_WORDS['watch']} ({n} of {MIN_USES} uses)", "details": details}
    why: List[str] = []
    compared = False
    loop = fix.get("does") == "loop_watch"

    def errs(c: Mapping[str, Any]) -> float:
        """Errors; for the loop watch not its own cuts (a cut is what it does) nor requests whose caller went away."""
        e = float(c.get("err") or 0)
        return max(0.0, e - float(c.get("cut") or 0) - float(c.get("drop") or 0)) if loop else e
    rest_n = (everyone.get("n") or 0) - n
    e1 = _rate(errs(mine), n)
    if rest_n >= MIN_USES and not loop:              # the loop watch acts only on a cut: judged by what follows one
        compared = True
        e0 = _rate(errs(everyone) - errs(mine), rest_n)
        details.append(f"Errors: {round(e1 * 100)}% when it acted, {round(e0 * 100)}% when it did not.")
        if e1 - e0 >= WORSE_BY:
            why.append(f"more errors when it acted ({round(e1 * 100)}% against {round(e0 * 100)}%)")
        a1, a0 = mine.get("answers") or 0, (everyone.get("answers") or 0) - (mine.get("answers") or 0)
        if a1 >= MIN_USES and a0 >= MIN_USES:
            g1, g0 = _rate(mine.get("again") or 0, a1), _rate((everyone.get("again") or 0) - (mine.get("again") or 0), a0)
            details.append(f"Asked again soon after an answer: {round(g1 * 100)}% when it acted, {round(g0 * 100)}% when it did not.")
            if g1 - g0 >= 2 * WORSE_BY:
                why.append(f"people asked again more often ({round(g1 * 100)}% against {round(g0 * 100)}%)")
    if before and after and (before.get("n") or 0) >= MIN_USES and (after.get("n") or 0) >= MIN_USES:
        compared = True
        b, a = _rate(errs(before), before["n"]), _rate(errs(after), after["n"])
        details.append(f"Errors before it was switched on {round(b * 100)}%, after {round(a * 100)}%.")
        if a - b >= WORSE_BY:
            why.append(f"more errors since it was switched on ({round(a * 100)}% against {round(b * 100)}%)")
    if fix.get("does") == "heal_tool_calls":
        ok, bad = int(mine.get("heal_ok") or 0), int(mine.get("heal_bad") or 0)
        if ok + bad:
            details.append(f"Healed calls that then ran: {ok} of {ok + bad}.")
        if ok + bad >= 10:
            compared = True
        if ok + bad >= 10 and bad > ok:
            why.append(f"most healed calls came back with an error ({bad} of {ok + bad})")
    if fix.get("does") == "loop_watch":
        again, good = int(mine.get("cut_again") or 0), int(mine.get("cut_ok") or 0)
        if again + good:
            details.append(f"After a cut: {good} good replies, {again} cut again.")
        if again + good >= 5:
            compared = True
        if again + good >= 5 and again > good:
            why.append(f"a cut was mostly followed by another ({again} of {again + good})")
    if why:
        return {"verdict": "doubtful", "uses": n, "line": f"{VERDICT_WORDS['doubtful']}: {why[0]}", "why": why, "details": details,
                "suggest": "Switch it off, or prove it again on a test night."}
    if not compared:                                  # nothing to set it against: no word on it yet
        details.append("Nothing to compare it with yet: too few requests it did not act on, and no before and after.")
        return {"verdict": "watch", "uses": n, "line": f"{VERDICT_WORDS['watch']} (nothing to compare it with yet)", "details": details}
    return {"verdict": "keep", "uses": n, "line": VERDICT_WORDS["keep"], "details": details}


def usage_view(profiles: List[Mapping[str, Any]], usage: Mapping[str, Any], by_day: Optional[Mapping[str, Any]] = None,
               switched: Optional[Mapping[str, float]] = None) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """{profile: {fix id: judgement}} for every guard fix that is on. ``switched``: {"profile/fix": when it was switched
    on}, for before and after (``by_day``: fix_usage by day, the last 28 days)."""
    out: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for prof in profiles:
        mine = usage_of(usage, prof, profiles)
        everyone = mine.get("_all") or {}
        for f in prof["fixes"]:
            if not f.get("does") or not f.get("on"):
                continue
            before = after = None
            at = (switched or {}).get(f"{prof['id']}/{f['id']}")
            if at and by_day:
                cut = dt.datetime.fromtimestamp(at).strftime("%Y-%m-%d")
                before, after = {}, {}
                for day, models in by_day.items():
                    side = before if day < cut else after if day > cut else None
                    if side is not None:
                        _add(side, usage_of(models, prof, profiles).get("_all") or {})
            out.setdefault(prof["id"], {})[f["id"]] = judge_use(f, mine.get(f["id"]) or {}, everyone, before, after)
    return out


def switched_on(switches: Mapping[str, Any], proposals: Iterable[Mapping[str, Any]]) -> Dict[str, float]:
    """When each fix was last switched on (the owner's switch, or an approved proposal): for before and after."""
    out: Dict[str, float] = {}
    for key, ch in ((switches or {}).get("changed") or {}).items():
        if isinstance(ch, dict) and ch.get("on") and ch.get("at"):
            out[key] = float(ch["at"])
    for p in proposals or []:
        if p.get("state") in IN_FORCE and p.get("kind") not in ("reprove", "pc_config") and (p.get("decided") or {}).get("at"):
            key = f"{p.get('profile')}/{p.get('fix')}"
            out[key] = max(out.get(key, 0.0), float(p["decided"]["at"]))
    return out


def usage_bundle(usage: Mapping[str, Any], profiles: List[Mapping[str, Any]], judged: Mapping[str, Any]) -> Dict[str, Any]:
    """What the reviewer may see of real use: per profile and fix, counts and the judgement's verdict, nothing else (no
    words a person or an agent wrote, no names, no tool arguments)."""
    out: Dict[str, Any] = {}
    for prof in profiles:
        mine = usage_of(usage, prof, profiles)
        if not mine:
            continue
        rows = {}
        for fid, c in mine.items():
            row = {k: c[k] for k in USE_KEYS if k in c}
            v = (judged.get(prof["id"]) or {}).get(fid)
            if v:
                row["verdict"] = v["verdict"]
            rows[fid] = row
        out[prof["id"]] = rows
    return out


REPROVE_SUITES = ("writes", "brain", "judgement", "about_me", "noticeboard")


def reprove_model(f: Mapping[str, Any], profile: str, profiles: List[Mapping[str, Any]], current: str,
                  candidates: Iterable[str]) -> str:
    """The model a fix is proven again on: one the test runs, of its profile, and among the fix's own models."""
    from gateway import model_profiles
    own = [str(x) for x in f.get("models") or []]
    return next((m for m in [current, *candidates] if m and (model_profiles.profile_for(m, profiles) or {}).get("id") == profile
                 and (not own or any(fnmatch.fnmatchcase(n, x) for x in own for n in _names(m)))), "")


def _names(model: str) -> List[str]:
    """The names a model goes by for a fix's ``models``, as the guard matches them (model_guard.model_names)."""
    return [model] + ([model.split("/", 1)[1]] if model.count("/") >= 2 else [])


def proving_again(rows: Iterable[Mapping[str, Any]], profile: str, fix: str) -> bool:
    """Whether a fix waits for its proof already (approved, not yet proven or dropped)."""
    return any(p.get("state") == "approved" and p.get("profile") == profile and p.get("fix") == fix for p in rows or [])


def can_reprove(f: Mapping[str, Any], use: Optional[Mapping[str, Any]], waiting: bool) -> bool:
    """Prove again is offered (and taken) only for a fix that is on, judged doubtful in use, and not waiting already."""
    return bool(f.get("does") and f.get("on") and (use or {}).get("verdict") == "doubtful" and not waiting)


def reprove(profile: str, fix: str, by: str, profiles: List[Mapping[str, Any]], current: str, candidates: Iterable[str],
            folder: Optional[Path] = None, now: Optional[float] = None,
            use: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """The owner asks for a fix in use to be proven again on the next test night (a doubtful one): a proposal of kind
    ``reprove``, approved at once, that changes nothing in force; its proof runs the model with the fix and with it
    off, on a model among the fix's own. A dropped verdict only suggests switching it off. ``profiles``: with the
    owner's switches applied; ``use``: the fix's judgement in use. KeyError: no such fix; ValueError: not on, not
    doubtful, no model to prove it on, or one waiting already."""
    prof = next((p for p in profiles if p["id"] == profile), None)
    f = next((x for x in (prof or {}).get("fixes") or [] if x["id"] == fix and x.get("does")), None)
    if f is None:
        raise KeyError(f"{profile}/{fix}")
    if not f.get("on"):
        raise ValueError("It is off: switch it on to prove it again.")
    if (use or {}).get("verdict") != "doubtful":
        raise ValueError("Only a fix doubtful in use is proven again.")
    model = reprove_model(f, profile, profiles, current, candidates)
    if not model:
        raise ValueError("No model the test runs has this profile.")
    now = now or time.time()
    p = {"id": f"reprove-{profile}-{fix}-{secrets.token_hex(2)}"[:80], "state": "approved", "kind": "reprove", "profile": profile,
         "fix": fix, "does": f["does"], "settings": {}, "models": [str(x) for x in f.get("models") or []], "model": model,
         "suites": list(REPROVE_SUITES), "name": f.get("name") or fix, "what": f.get("what") or "", "why": "doubtful in real use",
         "made_at": int(now), "was": {"on": True, "settings": dict(f.get("settings") or {})}, "decided": {"by": by, "at": int(now)},
         "pattern": {"title": "doubtful in real use", "checks": [], "verdict": "unclear", "confidence": 0.5, "evidence": []}}

    def change(rows):
        if proving_again(rows, profile, fix):
            raise ValueError("It is to be proven on the next test night already.")
        rows.append(p)
    update_proposals(change, folder)
    log_line(f"reprove {p['id']} on {model} asked by {by}", folder)
    return p


def usage_tick(stats: Any, folder: Optional[Path] = None, now: Optional[float] = None,
               profiles: Optional[List[Mapping[str, Any]]] = None, switches: Optional[Mapping[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """The periodic summary: once a week, and when a fix has newly had enough uses to be judged, the judgements are
    kept (``usage/<date>.json``) and logged. Nothing while the feature is off. The summary, or None."""
    from gateway import model_profiles
    if backend_of(load_settings()) == "off" or stats is None:
        return None
    now = now or time.time()
    folder = Path(folder or state_dir())
    state = _read(folder / "usage" / "state.json", {})
    profiles = profiles if profiles is not None else model_profiles.apply_switches(model_profiles.load_in_force(), switches or model_profiles.load_switches())
    proposals = load_proposals(folder)
    judged = usage_view(profiles, stats.fix_usage(7, now), stats.fix_usage(2 * BEFORE_AFTER_DAYS, now, by_day=True),
                        switched_on(switches or model_profiles.load_switches(), proposals))
    ripe = sorted(f"{p}/{f}" for p, fixes in judged.items() for f, v in fixes.items() if v["verdict"] != "watch")
    week_due = now - float(state.get("at") or 0) >= 7 * 86400
    new = [k for k in ripe if k not in (state.get("judged") or [])]
    if not week_due and not new:
        return None
    summary = {"at": int(now), "judged": judged}
    _write(folder / "usage" / f"{time.strftime('%Y-%m-%d', time.localtime(now))}.json", summary)
    _write(folder / "usage" / "state.json", {"at": int(now) if week_due else state.get("at") or int(now),
                                              "judged": sorted(set(state.get("judged") or []) | set(ripe))})
    doubtful = [f"{p}/{f}" for p, fixes in judged.items() for f, v in fixes.items() if v["verdict"] == "doubtful"]
    log_line(f"usage summary: {sum(len(x) for x in judged.values())} fixes, doubtful: {', '.join(doubtful) or 'none'}", folder)
    return summary
