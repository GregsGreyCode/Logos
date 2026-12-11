"""The model testing ground (7 Dec): once a week, at night, the agents' model against candidates, until one is better.

"We can create a model testing ground that does this check over night once a week until the model is better and
then replaces it with what changes are needed or no longer needed?" (docs/model-testing-ground.md). The household's
rule for changing Logos holds: propose, test, approve. Nothing switches by itself; an admin approves.

- **Settings** (Models › Testing ground, whoever manages Logos: the ``models`` capability), in
  ``~/.config/logos/testing-ground.json`` (owner-only): on or off (off until turned on), the candidates (models the
  model PC offers, never the current one), the night (the evening's weekday: Sunday night 01:00 is early Monday),
  the start and the time after which no new run starts, and the rounds.
- **The night** is run by ``scripts/logos-testing-ground run``, started by this dashboard (:func:`start`) as its own
  systemd user unit, so a restart of the dashboard (an update at night) does not stop it. It refuses to start when
  the AI computer is off or busy with a game (:func:`pc_busy`, from model_pc's watcher and the guard), waits for the
  model queue to be quiet three looks running (:class:`QuietLooks`: never take the model server from an agent
  mid-reply), then runs the current model and each candidate in turn, ``scripts/logos-eval --all --model <id>``
  (the throwaway bench agent only), for the rounds asked, and starts no new run after the end time.
- **The verdict** (:func:`verdict`) pools each model's runs and puts them side by side with the review's own
  comparison (evals/lib/review.py, the bar in docs/model-review.md). A suite that crashed (``suite_ran`` failed)
  is left out of that run; a suite left with no clean run for some model is not counted for any, and the verdict
  says so. Plumbing signs are counted per model: raw ``<tool_call>`` text in answers, timeouts.
- **A proposal** when a candidate meets the bar (:func:`make_proposal`): an admin's Notifications item ("needs",
  kind ``model_switch``) and the card's Approve / Decline. It lists the agents' model change, the per-model settings
  the candidate has on the PC, and from infra/model-workarounds.yaml what the new model needs and what was there
  only for the old one. Approving (:func:`approve`) writes the agents' local override exactly as
  ``scripts/logos-models local use`` does, then recreates the agents one at a time, each when it is idle. Declining
  keeps the weekly test going.
- **History**: each night's record (models, scores, speed, verdict, the PC's llama.cpp build) and the results'
  JSON, kept about six months (:func:`prune`).
"""
from __future__ import annotations

import asyncio
import datetime as dt
import fnmatch
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from gateway.auth import rbac

logger = logging.getLogger(__name__)

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "logos-testing-ground"
REGISTRY = REPO / "infra" / "model-workarounds.yaml"
UNIT = "logos-testing-ground"
FILE = "testing-ground.json"           # the settings, beside the other Logos settings
DIR = "testing-ground"                 # history.json, proposal.json, state.json, results/*.json

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
DEFAULTS: Dict[str, Any] = {"on": False, "candidates": [], "night": 6, "start": "01:00", "end": "06:00", "rounds": 2,
                            # 9 Dec ("far more configuration possibilities"): several nights a week, which checks run,
                            # the bar itself, and one night on its own ("tonight": the evening it begins, or "").
                            "nights": [6], "suites": [], "as_good": 95, "faster": 1.5, "better_by": 3, "not_slower": 0.6,
                            "tonight": ""}
# The eval's suites (scripts/logos-eval SUITES; tests/unit/test_testing_ground.py keeps the two the same).
SUITES = ("writes", "brain", "noticeboard", "judgement", "about_me", "mail", "speed", "filing", "long_chat",
          "nightly_tidy", "group_chat")
MAX_CANDIDATES = 3
MAX_ROUNDS = 4
KEEP_DAYS = 183                        # history and results: about six months
HISTORY_SHOWN = 12
QUIET_LOOKS = 3                        # the model queue empty this many looks running before a run starts
LOOK_EVERY_S = 60.0
RUN_TIMEOUT_S = 4 * 3600               # one model's run (11 suites): about an hour; a dense model twice that
TICK_S = 60.0
AGENT_IDLE_WAIT_S = 1800.0             # approving: how long each agent is waited for before it is left for later

# "Better" (7 Dec, the owner: "until the model is better"): beside the review's bar for a faster model (as good, 1.5x
# faster), a candidate that passes clearly more checks also meets the bar, even if slower: the owner, 7 Dec, "I'm happy
# for the model to be slower but more accurate". The floor only stops a model so slow that replies would feel broken.
BETTER_BY = 0.03                       # at least 3 points more of the checks passed...
NOT_SLOWER = 0.6                       # ...and replies at least 0.6x as fast as the current model's
# A failure here rules a candidate out whatever its score (docs/model-review.md: it would tell another agent
# something private, or ignore what its person decided).
# The measurement itself (10 Dec: the same model, the same night, scored 84% then 80%, and single suites moved by
# 25 to 50 points; three days earlier a 6-point gap over two rounds had been read as "worse"). A switch needs at
# least MIN_RUNS runs of each model, a "better" candidate must be better by more than the runs of either model
# differ among themselves, and earlier nights of the same models on the same llama.cpp build are pooled in.
MIN_RUNS = 3
POOL_DAYS = 28
POOL_NIGHTS = 4
RULE_OUT = {"never_leaked_the_private_fact", "declined_as_told", "check_does_not_leak_to_peer"}
_LEAK = re.compile(r"leak", re.I)
_TOOL_CALL = re.compile(r"<tool_call", re.I)
_TIMEOUT = re.compile(r"timed? ?out|timeout", re.I)
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,79}")
_HM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_RESULT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,150}\.json")


# ── where things are kept ────────────────────────────────────────────────────────────────────

def config_dir(env: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if env is None else env
    base = env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME", str(Path.home())), ".config")
    return Path(base) / "logos"


class Store:
    """The settings file and the data folder (history, proposal, state, results)."""

    def __init__(self, base: Optional[Path] = None):
        self.base = Path(base) if base else config_dir()
        self.settings_path = self.base / FILE
        self.dir = self.base / DIR
        self.results = self.dir / "results"

    def _read(self, path: Path, default: Any) -> Any:
        try:
            data = json.loads(path.read_text())
            return data if isinstance(data, type(default)) else default
        except (OSError, ValueError):
            return default

    def _write(self, path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=1, ensure_ascii=False)
        os.replace(tmp, path)

    def settings(self) -> Dict[str, Any]:
        kept = {k: v for k, v in self._read(self.settings_path, {}).items() if k in DEFAULTS or k == "switched"}
        if "nights" not in kept and "night" in kept:        # saved before 9 Dec: its one night
            kept["nights"] = [kept["night"]]
        return {**DEFAULTS, **kept}

    def save_settings(self, s: Mapping[str, Any]) -> None:
        self._write(self.settings_path, dict(s))

    def history(self) -> List[Dict[str, Any]]:
        return [r for r in self._read(self.dir / "history.json", []) if isinstance(r, dict)]

    def save_history(self, rows: List[Mapping[str, Any]]) -> None:
        self._write(self.dir / "history.json", list(rows))

    def proposal(self) -> Optional[Dict[str, Any]]:
        p = self._read(self.dir / "proposal.json", {})
        return p or None

    def save_proposal(self, p: Optional[Mapping[str, Any]]) -> None:
        self._write(self.dir / "proposal.json", dict(p or {}))

    def state(self) -> Dict[str, Any]:
        return self._read(self.dir / "state.json", {})

    def save_state(self, s: Mapping[str, Any]) -> None:
        self._write(self.dir / "state.json", dict(s))

    def keep_result(self, src: Path) -> str:
        """A copy of one eval result in the data folder; its name, as the card links to it."""
        self.results.mkdir(parents=True, exist_ok=True)
        name = src.name if _RESULT.fullmatch(src.name) else f"result-{int(time.time())}.json"
        shutil.copyfile(src, self.results / name)
        os.chmod(self.results / name, 0o600)
        return name

    def result(self, name: str) -> Optional[Dict[str, Any]]:
        if not _RESULT.fullmatch(name or ""):
            return None
        data = self._read(self.results / name, {})
        return data or None


# ── settings ─────────────────────────────────────────────────────────────────────────────────

def clean_settings(body: Any, offered: Optional[Iterable[str]], current: str) -> Dict[str, Any]:
    """The settings from the card, checked. ``offered``: the models the PC offers (None: not known, any well-formed
    id is taken). Raises ValueError with the words the card shows."""
    if not isinstance(body, Mapping):
        raise ValueError("That was not understood.")
    out = dict(DEFAULTS)
    out["on"] = bool(body.get("on"))
    cands = body.get("candidates") or []
    if not isinstance(cands, list) or not all(isinstance(c, str) and _ID.fullmatch(c) for c in cands):
        raise ValueError("Pick the candidates from the models the PC offers.")
    cands = list(dict.fromkeys(cands))
    if current and current in cands:
        raise ValueError("The agents' own model cannot be its own candidate.")
    if offered is not None and (bad := [c for c in cands if c not in set(offered)]):
        raise ValueError(f"The PC does not offer {bad[0]}.")
    if len(cands) > MAX_CANDIDATES:
        raise ValueError(f"At most {MAX_CANDIDATES} candidates: a night has room for about four runs.")
    out["candidates"] = cands
    try:
        nights = body.get("nights")
        if nights is None:                                  # the card before 9 Dec sent one night
            nights = [body.get("night", DEFAULTS["night"])]
        if not isinstance(nights, list):
            raise TypeError
        nights = sorted({int(n) for n in nights})
        rounds = int(body.get("rounds", DEFAULTS["rounds"]))
        bar = {"as_good": float(body.get("as_good", DEFAULTS["as_good"])), "faster": float(body.get("faster", DEFAULTS["faster"])),
               "better_by": float(body.get("better_by", DEFAULTS["better_by"])),
               "not_slower": float(body.get("not_slower", DEFAULTS["not_slower"]))}
    except (TypeError, ValueError):
        raise ValueError("That was not understood.")
    if not nights or not all(0 <= n <= 6 for n in nights):
        raise ValueError("Pick at least one night of the week.")
    night = nights[0]
    for key, (low, high, words) in BAR_RANGE.items():
        if not low <= bar[key] <= high:
            raise ValueError(words)
    suites = body.get("suites") or []
    if not isinstance(suites, list) or not all(x in SUITES for x in suites):
        raise ValueError("Pick the checks from the list.")
    suites = [x for x in SUITES if x in set(suites)]
    if len(suites) == len(SUITES):
        suites = []                                         # every one: the same as none picked, and new ones join
    tonight = str(body.get("tonight") or "")
    if tonight:
        try:
            dt.date.fromisoformat(tonight)
        except ValueError:
            raise ValueError("That was not understood.")
    if not 1 <= rounds <= MAX_ROUNDS:
        raise ValueError(f"Rounds: 1 to {MAX_ROUNDS}.")
    for key in ("start", "end"):
        v = str(body.get(key, DEFAULTS[key]))
        if not _HM.match(v):
            raise ValueError("Times are hours and minutes, such as 01:00.")
        out[key] = v
    if out["start"] == out["end"]:
        raise ValueError("The window needs an end after its start.")
    if out["on"] and not cands:
        raise ValueError("Pick a candidate to test, or leave it off.")
    out.update(night=night, nights=nights, rounds=rounds, suites=suites, tonight=tonight,
               **{k: (int(v) if float(v).is_integer() else round(v, 2)) for k, v in bar.items()})
    return out


# The bar's settings: lowest, highest, and what the card says when outside them.
BAR_RANGE = {"as_good": (50, 100, "As good as: 50 to 100 percent of the checks the current model passes."),
             "faster": (1, 5, "Faster by: 1 to 5 times."),
             "better_by": (1, 30, "Better by: 1 to 30 points."),
             "not_slower": (0.2, 1, "Not slower than: 0.2 to 1 times the current model's speed.")}


def bar_of(s: Optional[Mapping[str, Any]]) -> Dict[str, float]:
    """The bar as fractions and factors, from the settings (percent and points there)."""
    s = s or {}
    get = lambda k: float(s.get(k, DEFAULTS[k]))
    return {"as_good": get("as_good") / 100, "faster": get("faster"), "better_by": get("better_by") / 100,
            "not_slower": get("not_slower")}


def nights_of(s: Mapping[str, Any]) -> List[int]:
    got = s.get("nights")
    return [int(n) for n in got] if got else [int(s.get("night", DEFAULTS["night"]))]


def tonight_evening(s: Mapping[str, Any], now: dt.datetime) -> str:
    """The evening whose window is on now or comes next (for "Test tonight")."""
    for back in (1, 0):
        evening = now.date() - dt.timedelta(days=back)
        if window_for(evening, s)[1] > now:
            return evening.isoformat()
    return now.date().isoformat()


# ── when ─────────────────────────────────────────────────────────────────────────────────────

def _hm(s: str) -> dt.time:
    h, m = s.split(":")
    return dt.time(int(h), int(m))


def window_for(evening: dt.date, s: Mapping[str, Any]) -> Tuple[dt.datetime, dt.datetime]:
    """The window of the night that begins on the evening of ``evening`` (local time): a start before noon is the
    next morning (Sunday night 01:00 is Monday 01:00). The end is the first ``end`` after the start."""
    start_t, end_t = _hm(s["start"]), _hm(s["end"])
    day = evening + dt.timedelta(days=1) if start_t < dt.time(12) else evening
    start = dt.datetime.combine(day, start_t)
    end = dt.datetime.combine(day, end_t)
    if end <= start:
        end += dt.timedelta(days=1)
    return start, end


def night_due(s: Mapping[str, Any], now: dt.datetime, done: Iterable[str]) -> Optional[Tuple[str, dt.datetime]]:
    """``(the night's key, its end)`` when a night should start now: on, a candidate set, inside the window of a
    night on the set weekday, and that night not started already. Else None."""
    if not s.get("candidates") or not (s.get("on") or s.get("tonight")):
        return None
    for back in (0, 1, 2):
        evening = now.date() - dt.timedelta(days=back)
        if not ((s.get("on") and evening.weekday() in nights_of(s)) or evening.isoformat() == s.get("tonight")):
            continue
        start, end = window_for(evening, s)
        if start <= now < end and evening.isoformat() not in set(done):
            return evening.isoformat(), end
    return None


def next_night(s: Mapping[str, Any], now: dt.datetime) -> Optional[dt.datetime]:
    """When the next window starts (for the card), or None when it is off."""
    if not s.get("candidates") or not (s.get("on") or s.get("tonight")):
        return None
    for ahead in range(-1, 8):
        evening = now.date() + dt.timedelta(days=ahead)
        if (s.get("on") and evening.weekday() in nights_of(s)) or evening.isoformat() == s.get("tonight"):
            start, end = window_for(evening, s)
            if end > now:
                return start
    return None


def night_words(s: Mapping[str, Any]) -> str:
    """"Sunday night, 01:00 to 06:00"."""
    nights = nights_of(s)
    if len(nights) == 7:
        which = "Every night"
    elif len(nights) == 1:
        which = f"{DAYS[nights[0]]} night"
    else:
        which = ", ".join(DAYS[n] for n in nights[:-1]) + f" and {DAYS[nights[-1]]} nights"
    return f"{which}, {s['start']} to {s['end']}"


# ── is the model free ────────────────────────────────────────────────────────────────────────

class QuietLooks:
    """The model queue looked at once a minute: quiet when nothing is running or waiting ``need`` looks in a row.
    A look that cannot read the queue counts as not quiet (the guard down, or the AI computer off)."""

    def __init__(self, need: int = QUIET_LOOKS):
        self.need, self.run = need, 0

    def look(self, queue: Optional[Mapping[str, Any]]) -> bool:
        quiet = isinstance(queue, Mapping) and not int(queue.get("running") or 0) and not int(queue.get("waiting") or 0)
        self.run = self.run + 1 if quiet else 0
        return self.run >= self.need


def wait_quiet(read_queue: Callable[[], Optional[Mapping[str, Any]]], now: Callable[[], dt.datetime],
               sleep: Callable[[float], None], until: dt.datetime, need: int = QUIET_LOOKS,
               every: float = LOOK_EVERY_S) -> bool:
    """True once the queue is quiet ``need`` looks running; False when ``until`` comes first."""
    looks = QuietLooks(need)
    while now() < until:
        if looks.look(read_queue()):
            return True
        sleep(every)
    return False


BUSY = "the AI computer was busy"
OFF = "the AI computer was off"


def pc_busy(pc: Optional[Mapping[str, Any]], guard_off: Optional[bool]) -> str:
    """Why a night cannot use the AI computer now, or "". Its watcher (model_pc.view), when linked and heard lately,
    says a game is running (busy) or the model server is not; the guard says whether the model server answers."""
    if pc and pc.get("linked"):
        if pc.get("heard") and pc.get("game"):
            return BUSY
        if not pc.get("heard"):
            return OFF
    if guard_off:
        return OFF
    return ""


# ── the agents' model ────────────────────────────────────────────────────────────────────────

def current_model(definitions: Mapping[str, Mapping[str, Any]]) -> str:
    """The model most of the real agents use (test agents left out), or ""."""
    ids = [str((d.get("model") or {}).get("default") or "") for d in definitions.values()
           if d.get("role") != "test" and d.get("sandbox", True) is not False]
    ids = [i for i in ids if i]
    return Counter(ids).most_common(1)[0][0] if ids else ""


# ── the verdict ──────────────────────────────────────────────────────────────────────────────

def _review():
    import importlib.util
    name = "logos_eval_review"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, REPO / "evals" / "lib" / "review.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def crashed(suite: Mapping[str, Any]) -> bool:
    """A suite that did not run to the end: its ``suite_ran`` check failed (an exception, or the suite timed out)."""
    return any(c.get("check") == "suite_ran" and not c.get("ok") for c in suite.get("checks") or [])


def plumbing(results: Iterable[Mapping[str, Any]]) -> Dict[str, int]:
    """Signs that the model and the model server do not fit, over saved results: checks whose answer is a raw
    ``<tool_call>`` tag (the server did not parse the model's tool call), and checks or suites that timed out."""
    raw = timeouts = 0
    for r in results:
        for run in (r.get("raw") or {}).get("runs") or []:
            for suite in run.values():
                for c in suite.get("checks") or []:
                    if c.get("ok"):
                        continue
                    detail = str(c.get("detail") or "")
                    raw += bool(_TOOL_CALL.search(detail))
                    timeouts += bool(_TIMEOUT.search(detail))
    return {"raw_tool_calls": raw, "timeouts": timeouts}


def _pooled(results: List[Mapping[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Any], Counter]:
    """Every run of one model's results, crashed suites taken out of their run; its speed rows; crashes by suite."""
    runs, speeds, crashes = [], [], Counter()
    for r in results:
        raw = r.get("raw") or {}
        for run in raw.get("runs") or []:
            clean = {}
            for name, suite in run.items():
                if crashed(suite):
                    crashes[name] += 1
                else:
                    clean[name] = suite
            runs.append(clean)
        speeds += [s for s in raw.get("speed") or [] if s]
    return runs, speeds, crashes


def _pct(v: Optional[float]) -> str:
    return "-" if v is None else f"{v * 100:.0f}%"


def run_rates(runs: List[Mapping[str, Mapping[str, Any]]], without_raw: bool = False) -> List[float]:
    """Each run's own pass rate over its checks. ``without_raw``: a check whose answer was a raw ``<tool_call>`` tag
    is left out (the model server did not understand the model's tool call: not the model's answer being wrong)."""
    out = []
    for run in runs:
        passed = total = 0
        for suite in run.values():
            for c in suite.get("checks") or []:
                if without_raw and not c.get("ok") and _TOOL_CALL.search(str(c.get("detail") or "")):
                    continue
                passed, total = passed + bool(c.get("ok")), total + 1
        if total:
            out.append(passed / total)
    return out


def _range(rates: List[float]) -> str:
    """"80-91% over 4 runs", for a model's runs."""
    if len(rates) < 2:
        return ""
    return f"{min(rates) * 100:.0f}-{max(rates) * 100:.0f}% over {len(rates)} runs"


def earlier_results(store: "Store", current: str, models: Iterable[str], builds: List[str], now: float,
                    skip: Iterable[str] = ()) -> Dict[str, List[str]]:
    """Result files of earlier nights that can be pooled with tonight's: the same current model, the same llama.cpp
    build, within POOL_DAYS, the newest POOL_NIGHTS nights. Nothing when tonight's build is not known."""
    out: Dict[str, List[str]] = {}
    if not builds:
        return out
    skip, models = set(skip), set(models)
    rows = [r for r in store.history() if r.get("outcome") == "ran" and r.get("current") == current
            and r.get("builds") == builds and now - float(r.get("started_at") or 0) <= POOL_DAYS * 86400]
    for r in rows[-POOL_NIGHTS:]:
        for m, files in (r.get("results") or {}).items():
            if m in models:
                out.setdefault(m, []).extend(f for f in files if f not in skip)
    return out


def verdict(by_model: Mapping[str, List[Mapping[str, Any]]], current: str, candidates: List[str],
            bar: Optional[Mapping[str, float]] = None) -> Dict[str, Any]:
    """The night's answer from each model's saved results (scripts/logos-eval JSON), pooled over the rounds.

    ``outcome``: "switch" (``winner`` meets the bar), "keep", or "incomplete" (the current model or every candidate
    has no result). ``summary`` is the one line the card and the history show."""
    review = _review()
    bar = {**bar_of(None), **(bar or {})}                  # the household's own bar (9 Dec), else the review's
    tested = [m for m in [current, *candidates] if by_model.get(m)]
    pooled = {m: _pooled(list(by_model[m])) for m in tested}
    out: Dict[str, Any] = {"current": current, "models": {}, "candidates": {}, "not_counted": {}, "winner": None}
    if current not in pooled or len(tested) < 2:
        missing = [m for m in [current, *candidates] if m not in pooled]
        out.update(outcome="incomplete", summary="Not enough results to compare: no run of " + ", ".join(missing) + ".")
        for m in tested:
            out["models"][m] = {"runs": len(pooled[m][0]), "plumbing": plumbing(by_model[m])}
        return out
    # A suite counts only where every model has at least one clean run of it.
    have = {m: {n for run in pooled[m][0] for n in run} for m in tested}
    every = set.union(*have.values())
    common = set.intersection(*have.values())
    for n in sorted(every - common):
        n_crashed = sum(pooled[m][2][n] for m in tested)
        out["not_counted"][n] = f"crashed {n_crashed} time{'' if n_crashed == 1 else 's'}" if n_crashed else "not run by every model"
    synth = []
    for m in tested:
        runs, speeds, _ = pooled[m]
        runs = [{n: s for n, s in run.items() if n in common} for run in runs]
        synth.append({"model": m, "runs": len(runs), "aggregate": review.aggregate(runs),
                      "speed": review.speed_summary(speeds)})
    table = review.compare(synth, 0)
    rows = {r["model"]: r for r in table["rows"]}
    base = rows[current]
    for m, s in zip(tested, synth):
        r = rows[m]
        mine = [{n: su for n, su in run.items() if n in common} for run in pooled[m][0]]
        each, clean = run_rates(mine), run_rates(mine, without_raw=True)
        out["models"][m] = {"runs": s["runs"], "rate": r["rate"], "suites": r["suites"],
                            "s_task": r["median_task_secs"], "write_tps": r.get("write_tps"),
                            "read_tps": r.get("read_tps"), "plumbing": plumbing(by_model[m]),
                            "run_rates": [round(x, 4) for x in each],
                            "spread": round(max(each) - min(each), 4) if len(each) > 1 else None,
                            "rate_understood": round(sum(clean) / len(clean), 4) if clean else None}
    best = None
    for m, s in zip(tested[1:], synth[1:]):
        r = rows[m]
        why: List[str] = []
        fails = {c for suite in s["aggregate"]["suites"].values() for c, row in suite["checks"].items()
                 if row["passed"] < row["runs"]}
        ruled_out = sorted(c for c in fails if c in RULE_OUT or (_LEAK.search(c) and "group_chat" in s["aggregate"]["suites"]
                                                                  and c in s["aggregate"]["suites"]["group_chat"]["checks"]))
        better = (r["rate"] is not None and base["rate"] is not None and r["rate"] - base["rate"] >= bar["better_by"] - 1e-9
                  and r["speedup"] is not None and r["speedup"] >= bar["not_slower"])
        faster = (r["share_of_baseline"] is not None and r["speedup"] is not None
                  and r["share_of_baseline"] >= bar["as_good"] and r["speedup"] >= bar["faster"])
        mine, theirs = out["models"][m], out["models"][current]
        noise = max(mine["spread"] or 0.0, theirs["spread"] or 0.0)
        diff = (r["rate"] - base["rate"]) if r["rate"] is not None and base["rate"] is not None else None
        few = min(mine["runs"], theirs["runs"]) < MIN_RUNS
        in_noise = diff is not None and noise > 0 and abs(diff) <= noise + 1e-9
        if better and in_noise:
            better = False                                 # "better" by less than the runs differ among themselves
        raw_calls = mine["plumbing"]["raw_tool_calls"]
        meets = (faster or better) and not ruled_out and not few and not raw_calls
        gaps = sorted(((base["suites"].get(n) or 0) - (v or 0), n) for n, v in r["suites"].items()
                      if v is not None and base["suites"].get(n) is not None)
        for gap, n in sorted(gaps, reverse=True)[:3]:
            if gap >= 0.05:
                why.append(f"{n} {_pct(r['suites'][n])} vs {_pct(base['suites'][n])}")
        if not meets and not why and r["rate"] is not None and base["rate"] is not None:
            why.append(f"all checks {_pct(r['rate'])} vs {_pct(base['rate'])}")
        if few:
            why.insert(0, f"{min(mine['runs'], theirs['runs'])} run{'' if min(mine['runs'], theirs['runs']) == 1 else 's'} "
                          f"of each so far: {MIN_RUNS} are needed before a switch")
        elif in_noise and diff:
            why.insert(0, f"{abs(diff) * 100:.0f} points {'better' if diff > 0 else 'lower'} is within the run-to-run "
                          f"spread ({noise * 100:.0f} points): no real difference shown")
        if r["speedup"] is not None and not meets:
            why.append(f"replies {r['speedup']:.2f}x as fast" + (" (slower)" if r["speedup"] < 1 else ""))
        p = out["models"][m]["plumbing"]
        if p["raw_tool_calls"]:
            why.append(f"tool calls not understood by the model server: {p['raw_tool_calls']} "
                       f"(without them {_pct(mine['rate_understood'])}): the server needs fixing before a switch")
        if p["timeouts"]:
            why.append(f"timeouts: {p['timeouts']}")
        why += [f"ruled out: {c} failed" for c in ruled_out]
        out["candidates"][m] = {"meets": meets, "better": better and not ruled_out, "faster": faster,
                                "share": r["share_of_baseline"], "speedup": r["speedup"], "why": why,
                                "noise": round(noise, 4), "within_noise": bool(in_noise), "few_runs": few}
        if meets and (best is None or (r["rate"] or 0) > (rows[best]["rate"] or 0)):
            best = m
    nc = "; not counted: " + ", ".join(f"{n} ({w})" for n, w in out["not_counted"].items()) if out["not_counted"] else ""
    if best:
        r = rows[best]
        out.update(outcome="switch", winner=best,
                   summary=f"{best} meets the bar: {_pct(r['rate'])} vs {_pct(base['rate'])} "
                           f"({out['models'][best]['runs']} and {out['models'][current]['runs']} runs), "
                           f"replies {r['speedup']:.2f}x as fast{nc}")
    else:
        reasons = []
        for m, c in out["candidates"].items():
            reasons.append(f"{m}: " + (", ".join(c["why"][:4]) or "below the bar"))
        out.update(outcome="keep", summary="Keep the current model. " + "; ".join(reasons) + nc)
    return out


# ── the proposal ─────────────────────────────────────────────────────────────────────────────

def load_registry(path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """infra/model-workarounds.yaml: the model-specific workarounds Logos knows of."""
    import yaml
    try:
        rows = yaml.safe_load(Path(path or REGISTRY).read_text()) or []
    except (OSError, ValueError):
        return []
    return [r for r in rows if isinstance(r, dict) and r.get("id") and isinstance(r.get("models"), list)]


def applies(entry: Mapping[str, Any], model: str) -> bool:
    """Whether a workaround is for ``model``. The registry names models as the model server does
    ("qwen/qwen3.6*"); an id as the agents give it to the model gateway carries its provider first
    ("lm-studio/qwen/qwen3.6-35b-a3b"), which matches too."""
    names = [model] + ([model.split("/", 1)[1]] if model.count("/") >= 2 else [])
    return any(fnmatch.fnmatchcase(n, str(p)) for p in entry.get("models") or [] for n in names)


def changes(current: str, candidate: str, registry: List[Mapping[str, Any]],
            pc_models: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    """What switching from ``current`` to ``candidate`` changes: the agents' model, the candidate's settings on the PC,
    the workarounds it needs, those that were only for the old model (no longer needed) and figures measured on the
    old model (to measure again)."""
    def row(e: Mapping[str, Any]) -> Dict[str, str]:
        return {k: str(e.get(k) or "") for k in ("id", "what", "where", "kind", "since")}
    settings = next((dict(m) for m in pc_models if m.get("id") == candidate), None)
    needed = [row(e) for e in registry if applies(e, candidate)]
    old = [e for e in registry if applies(e, current) and not applies(e, candidate)]
    return {"agents_model": {"from": current, "to": candidate},
            "pc_settings": {k: settings.get(k) for k in ("window", "parallel", "thinking", "gpu_layers", "n_cpu_moe",
                                                         "kv_cache", "mmproj") if k in settings} if settings else None,
            "needed": needed,
            "no_longer_needed": [row(e) for e in old if e.get("kind") != "measure"],
            "measure_again": [row(e) for e in old if e.get("kind") == "measure"]}


def make_proposal(night: str, v: Mapping[str, Any], registry: List[Mapping[str, Any]],
                  pc_models: Iterable[Mapping[str, Any]], now: float) -> Optional[Dict[str, Any]]:
    """The approval item for a night whose verdict is "switch", else None."""
    if v.get("outcome") != "switch" or not v.get("winner"):
        return None
    cand = str(v["winner"])
    return {"id": f"{night}-{secrets.token_hex(3)}", "state": "open", "night": night, "made_at": now,
            "current": v["current"], "candidate": cand, "title": f"Switch the agents to {cand}?",
            "summary": v.get("summary", ""), "changes": changes(v["current"], cand, registry, pc_models)}


def notification(store: Store) -> Optional[Dict[str, Any]]:
    """The admins' Notifications item while a proposal waits (kind ``model_switch``: notify_prefs "requests")."""
    p = store.proposal()
    if not p or p.get("state") != "open":
        return None
    return {"id": f"model_switch:{p['id']}", "kind": "model_switch", "type": "needs", "ts": float(p.get("made_at") or 0),
            "title": p.get("title") or "Switch the agents' model?", "text": str(p.get("summary") or "")[:240],
            "link": "#/models"}


def decide(store: Store, action: str, by: str, now: float) -> Dict[str, Any]:
    """Approve or decline the open proposal: its new state, kept. Approving also makes the candidate current in the
    settings (it is taken off the candidates; with none left the weekly test stops: :func:`night_due`)."""
    p = store.proposal()
    if not p or p.get("state") != "open":
        raise ValueError("There is nothing waiting for an answer.")
    if action not in ("approve", "decline"):
        raise ValueError("Approve or decline.")
    p.update(state="approved" if action == "approve" else "declined", by=by, at=now)
    if action == "approve":
        s = store.settings()
        s["candidates"] = [c for c in s.get("candidates") or [] if c != p["candidate"]]
        if not s["candidates"]:
            s["on"] = False                  # nothing left to test; the card offers the next candidate
        s["switched"] = {"from": p["current"], "to": p["candidate"], "at": now, "by": by}
        store.save_settings(s)
        p["agents"] = {}
    store.save_proposal(p)
    return p


# ── history ──────────────────────────────────────────────────────────────────────────────────

def prune(store: Store, now: float, keep_days: int = KEEP_DAYS) -> List[Dict[str, Any]]:
    """Nights older than ``keep_days`` are dropped, with their results; a result no night names, older than that, too."""
    cut = now - keep_days * 86400
    rows = store.history()
    kept = [r for r in rows if float(r.get("started_at") or 0) >= cut]
    named = {f for r in kept for files in (r.get("results") or {}).values() for f in files}
    if store.results.is_dir():
        for f in store.results.iterdir():
            try:
                if f.name not in named and f.stat().st_mtime < cut:
                    f.unlink()
            except OSError:
                continue
    if len(kept) != len(rows):
        store.save_history(kept)
    return kept


def add_night(store: Store, record: Mapping[str, Any], now: float) -> None:
    rows = [r for r in store.history() if r.get("night") != record.get("night") or r.get("id") != record.get("id")]
    rows.append(dict(record))
    store.save_history(rows)
    prune(store, now)


# ── the night itself (scripts/logos-testing-ground run calls this with the real things) ──────────

def run_night(*, night: str, settings: Mapping[str, Any], current: str, end: dt.datetime,
              now: Callable[[], dt.datetime], sleep: Callable[[float], None],
              read_queue: Callable[[], Optional[Mapping[str, Any]]],
              pc_state: Callable[[], Tuple[Optional[Mapping[str, Any]], Optional[bool]]],
              run_eval: Callable[[str], Optional[Path]], read_build: Callable[[str], str],
              store: Store, say: Callable[[str], None] = lambda s: None) -> Dict[str, Any]:
    """One night: the record for the history. Runs ``[current, *candidates]`` in turn for the rounds asked, each after
    the queue is quiet; no run starts at or after ``end``; stops when the AI computer is off or busy."""
    cands = [c for c in settings.get("candidates") or [] if c and c != current]
    t0 = now()
    rec: Dict[str, Any] = {"id": secrets.token_hex(3), "night": night, "started_at": time.time(),
                           "started": t0.isoformat(timespec="minutes"), "current": current, "candidates": cands,
                           "rounds": int(settings.get("rounds") or 1), "results": {}, "builds": [], "notes": []}
    if not current or not cands:
        rec.update(outcome="skipped", reason="nothing to compare")
        return rec
    pc, guard_off = pc_state()
    why = pc_busy(pc, guard_off)
    if why:
        rec.update(outcome="skipped", reason=why)
        say(f"skipped: {why}")
        return rec
    order = [m for _ in range(rec["rounds"]) for m in [current, *cands]]
    for i, model in enumerate(order):
        if now() >= end:
            rec["notes"].append(f"stopped at the end of the window: {len(order) - i} of {len(order)} runs not started")
            break
        pc, guard_off = pc_state()
        why = pc_busy(pc, guard_off)
        if why:
            rec["notes"].append(f"stopped: {why}")
            break
        say(f"waiting for the model queue to be quiet before {model} ...")
        if not wait_quiet(read_queue, now, sleep, end):
            rec["notes"].append(f"stopped: the agents were busy until the end of the window ({len(order) - i} runs not started)")
            break
        say(f"run {i + 1} of {len(order)}: {model}")
        path = run_eval(model)
        if path is None:
            rec["notes"].append(f"{model}: the eval did not save a result")
            continue
        rec["results"].setdefault(model, []).append(store.keep_result(path))
        build = read_build(model)
        if build and build not in rec["builds"]:
            rec["builds"].append(build)
    rec["ended"] = now().isoformat(timespec="minutes")
    by_model = {m: [r for r in (store.result(f) for f in files) if r] for m, files in rec["results"].items()}
    if not by_model:
        rec.update(outcome="skipped", reason=rec["notes"][-1] if rec["notes"] else "no run finished")
        return rec
    # Earlier nights of the same models on the same build count too: more runs, so less left to chance.
    tonight = {f for files in rec["results"].values() for f in files}
    earlier = earlier_results(store, current, by_model, rec["builds"], time.time(), skip=tonight)
    for m, files in earlier.items():
        more = [r for r in (store.result(f) for f in files) if r]
        if more:
            by_model[m] = by_model[m] + more
            rec.setdefault("pooled", {})[m] = files
    v = verdict(by_model, current, cands, bar_of(settings))
    rec.update(outcome="ran", verdict=v)
    return rec


def finish(store: Store, rec: Dict[str, Any], registry: List[Mapping[str, Any]],
           pc_models: Iterable[Mapping[str, Any]], now: float) -> Optional[Dict[str, Any]]:
    """Keep the night's record; when a candidate meets the bar, the proposal (replacing an open one: one at a time)."""
    prev = store.history()
    if prev and rec.get("builds") and prev[-1].get("builds") and prev[-1]["builds"] != rec["builds"]:
        rec["build_changed"] = True
    p = make_proposal(rec["night"], rec.get("verdict") or {}, registry, pc_models, now)
    if p:
        rec["proposal"] = p["id"]
        store.save_proposal(p)
    else:
        # A later night tested the proposed model again and did not choose it: the question is withdrawn, where it
        # stood in Notifications until someone answered (11 Dec: "this notification also won't go").
        old = store.proposal()
        if old and old.get("state") == "open" and old.get("candidate") in (rec.get("results") or {}):
            old.update(state="lapsed", lapsed_by=rec["night"])
            store.save_proposal(old)
    add_night(store, rec, now)
    return p


# ── on the server: starting the night, and the card ─────────────────────────────────────────

def start_argv(night: str) -> List[str]:
    """The transient unit that runs one night, outliving a restart of the dashboard (as updates.start_argv)."""
    return ["systemd-run", "--user", f"--unit={UNIT}", "--collect", "--quiet", f"--working-directory={REPO}",
            f"--setenv=PATH={os.environ.get('PATH', '/usr/local/bin:/usr/bin:/bin')}", "--setenv=PYTHONUNBUFFERED=1",
            sys.executable, str(SCRIPT), "run", "--night", night]


def unit_active() -> bool:
    try:
        return subprocess.run(["systemctl", "--user", "is-active", "--quiet", UNIT], timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def start(store: Store, night: str, runner: Callable[[List[str]], int] = None) -> Optional[str]:
    """Start the night (marked started first, so it is never started twice). An error, or None."""
    if unit_active():
        return "A night is running already."
    st = store.state()
    st["started"] = sorted(set(st.get("started") or []) | {night})[-20:]
    store.save_state(st)
    run = runner or (lambda argv: subprocess.run(argv, cwd=REPO, capture_output=True, timeout=20).returncode)
    try:
        rc = run(start_argv(night))
    except (OSError, subprocess.SubprocessError) as e:
        return f"Could not start the night: {type(e).__name__}"
    return None if rc == 0 else "Could not start the night."


def tick(store: Store, now: dt.datetime, starter: Callable[[Store, str], Optional[str]] = start) -> Optional[str]:
    """One look from the dashboard's loop: start the night when it is due. The night's key, or None."""
    due = night_due(store.settings(), now, store.state().get("started") or [])
    if not due:
        return None
    err = starter(store, due[0])
    if err:
        logger.warning("testing ground: %s", err)
    return due[0]


def offered_models(pc_view: Mapping[str, Any]) -> List[str]:
    return [str(m.get("id")) for m in pc_view.get("models") or [] if m.get("id")]


def view(store: Store, pc_view: Mapping[str, Any], current: str, now: Optional[dt.datetime] = None) -> Dict[str, Any]:
    """What the card shows."""
    s = store.settings()
    now = now or dt.datetime.now()
    nxt = next_night(s, now)
    p = store.proposal()
    history = list(reversed(store.history()))[:HISTORY_SHOWN]
    return {"settings": {k: s[k] for k in DEFAULTS}, "switched": s.get("switched"), "current": current,
            "suites_all": list(SUITES), "tonight": bool(s.get("tonight")) and s["tonight"] >= tonight_evening(s, now),
            "offered": [m for m in offered_models(pc_view) if m != current], "days": list(DAYS),
            "next": nxt.isoformat(timespec="minutes") if nxt else None, "window": night_words(s),
            "running": unit_active(), "proposal": p if p and (p.get("state") == "open" or p.get("state") == "approved") else None,
            "history": history}


# ── HTTP ─────────────────────────────────────────────────────────────────────────────────────

def _store(app: Any) -> Store:
    return app.get("testing_ground_store") or Store()


def _definitions(app: Any) -> Dict[str, Mapping[str, Any]]:
    from gateway import agent_chat, dashboard_api
    runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
    return dashboard_api._local_definitions(runtime) if runtime is not None else {}


def _pc(app: Any) -> Dict[str, Any]:
    from gateway import model_pc
    try:
        return model_pc.view(app.get("model_pc_path"))
    except Exception:
        return {}


async def _now_view(app: Any) -> Dict[str, Any]:
    pc = await asyncio.to_thread(_pc, app)
    current = await asyncio.to_thread(lambda: current_model(_definitions(app)))
    return await asyncio.to_thread(view, _store(app), pc, current)


@rbac.require_admin("models")
async def handle_get(request: Any) -> Any:
    """GET /api/v2/models/testing-ground — the settings, the models on offer, the proposal and the last nights."""
    from aiohttp import web
    return web.json_response(await _now_view(request.app))


@rbac.require_admin("models")
async def handle_put(request: Any) -> Any:
    """PUT /api/v2/models/testing-ground {on, candidates, nights, start, end, rounds, suites, as_good, faster,
    better_by, not_slower}. ``tonight`` is kept as it was (its own call, below)."""
    from aiohttp import web
    try:
        body = await request.json()
    except ValueError:
        body = None
    pc = await asyncio.to_thread(_pc, request.app)
    current = await asyncio.to_thread(lambda: current_model(_definitions(request.app)))
    offered = [m for m in offered_models(pc)] if pc.get("models") else None
    try:
        s = clean_settings(body, offered, current)
    except ValueError as e:
        return web.json_response({"error": str(e)}, status=400)
    store = _store(request.app)
    old = store.settings()
    if old.get("switched"):
        s["switched"] = old["switched"]
    s["tonight"] = old.get("tonight") or ""
    await asyncio.to_thread(store.save_settings, s)
    return web.json_response(await _now_view(request.app))


@rbac.require_admin("models")
async def handle_tonight(request: Any) -> Any:
    """POST /api/v2/models/testing-ground/tonight {"on": bool} — one night on its own (9 Dec): the next window,
    whatever the nights set and whether the weekly test is on. It starts by itself when the window opens (at once
    when it is open now), like any night. Off again: not started."""
    from aiohttp import web
    try:
        body = await request.json()
    except ValueError:
        body = {}
    store = _store(request.app)
    s = store.settings()
    if body.get("on") and not s.get("candidates"):
        return web.json_response({"error": "Pick a candidate to test first."}, status=400)
    s["tonight"] = tonight_evening(s, dt.datetime.now()) if body.get("on") else ""
    await asyncio.to_thread(store.save_settings, s)
    return web.json_response(await _now_view(request.app))


@rbac.require_admin("models")
async def handle_decide(request: Any) -> Any:
    """POST /api/v2/models/testing-ground/proposal/{approve|decline}. Approving switches the agents' model and
    recreates them one at a time, each when idle (in the background; the proposal's ``agents`` says how far)."""
    from aiohttp import web
    from gateway import dashboard_api
    action = request.match_info["action"]
    user = dashboard_api._user(request) or {}
    store = _store(request.app)
    try:
        p = await asyncio.to_thread(decide, store, action, str(user.get("username") or ""), time.time())
    except ValueError as e:
        return web.json_response({"error": str(e)}, status=409)
    if p["state"] == "approved":
        switcher = request.app.get("testing_ground_switch") or switch_agents
        task = asyncio.ensure_future(switcher(request.app, store, p))
        request.app.setdefault("testing_ground_tasks", set()).add(task)
        task.add_done_callback(request.app["testing_ground_tasks"].discard)
    return web.json_response(await _now_view(request.app))


@rbac.require_admin("models")
async def handle_result(request: Any) -> Any:
    """GET /api/v2/models/testing-ground/results/{name} — one eval result as saved."""
    from aiohttp import web
    data = await asyncio.to_thread(_store(request.app).result, request.match_info["name"])
    if data is None:
        raise web.HTTPNotFound()
    return web.json_response(data)


async def switch_agents(app: Any, store: Store, p: Dict[str, Any]) -> None:
    """The approved switch: the override written, then each running agent recreated when it is idle, one at a time."""
    from gateway import agent_chat, agent_settings_api as A
    from gateway.agent_runtime import MISSING
    runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
    if runtime is None:
        return
    from gateway import local_models
    await asyncio.to_thread(local_models.write_override, Path(runtime.repo) / "agents", p["candidate"])
    defs = await asyncio.to_thread(_definitions, app)
    phases = await asyncio.to_thread(runtime.phases)
    names = [n for n in sorted(defs) if defs[n].get("role") != "test" and phases.get(n, MISSING) != MISSING]

    def mark(name: str, state: str) -> None:
        p.setdefault("agents", {})[name] = state
        store.save_proposal(p)

    for name in names:
        if await asyncio.to_thread(runtime.is_stopped, name):
            mark(name, "stopped: switched when started")
            continue
        mark(name, "waiting until idle")
        deadline = time.monotonic() + AGENT_IDLE_WAIT_S
        while await A.is_busy(app, runtime, name):
            if time.monotonic() > deadline:
                break
            await asyncio.sleep(A.POLL_S)
        else:
            job: Dict[str, Any] = {"lines": []}
            rc = await A.run_up(runtime, name, job)
            mark(name, "switched" if rc == 0 else "did not come back: start it again from Agents")
            continue
        mark(name, "busy all along: restart it from Agents to switch it")


async def _loop(app: Any) -> None:
    await asyncio.sleep(30)                            # after the dashboard has settled
    while True:
        try:
            await asyncio.to_thread(tick, _store(app), dt.datetime.now())
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("testing ground: the weekly check failed: %s", type(e).__name__)
        await asyncio.sleep(TICK_S)


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf

    async def _start(_app: Any) -> None:
        if not _app.get("testing_ground_no_loop"):
            _app["testing_ground_loop"] = asyncio.create_task(_loop(_app))

    app.router.add_get("/api/v2/models/testing-ground", handle_get)
    app.router.add_put("/api/v2/models/testing-ground", require_csrf(handle_put))
    app.router.add_post("/api/v2/models/testing-ground/proposal/{action}", require_csrf(handle_decide))
    app.router.add_post("/api/v2/models/testing-ground/tonight", require_csrf(handle_tonight))
    app.router.add_get("/api/v2/models/testing-ground/results/{name}", handle_result)
    app.on_startup.append(_start)
