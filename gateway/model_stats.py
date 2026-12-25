"""The Models page's week (9 Dec): how the local model served the household, kept request by request.

The Models page had the model's speed, its cache, the queue as it is now and what it costs. People who run agents at
home also watch: how long before the first word comes, how full each agent's window is, what failed, the slow replies
and not only the middle one, model loads, time the model was not there, the tools, who used it, when it was busy,
and the GPU over the day. This keeps what those need and adds them up.

Sources, both already read every 15 s by the Local vs cloud ledger (gateway/local_cost.py ``step``), which hands
them on:

- **The model guard's log**: one ``{"event": "chat", …}`` line per request (who, agent, waited, seconds, first word,
  tokens, status; and since 9 Dec whether the reply called a tool, was cut off, and the names of the tools whose
  results the request brought back, with which of them reported a failure), and ``chat_off`` for a request refused
  because the model was known to be off (``chat_busy``: refused to be done later, the model held for a test or its
  line too long). Never any text.
- **The model PC's looks** (gateway/model_server_metrics.py): what is loaded and in which state, and the GPU.

Kept in ``~/.logos/model-stats.json`` (owner-only), for the Models dashboard's 1 h to 30 d ranges (13 Dec):

- ``rows``: a row per request for :data:`ROW_DAYS` days (at most :data:`ROWS_MAX`); the prompt-size fields ``tb tf fx tk``
  only for the last :data:`KEEP_DAYS` days (the fixed-prompt floors and the tools are shown for a week).
  A row's ``w`` is person, speaker, scheduled, sub, or test (the model test and the test agents). ``split.tests``: when
  the file first kept "test" apart; before it, a test's request was stored as "person" (model_series sorts those out).
- ``off`` / ``seen``: seconds the model was not there / watched, per hour, :data:`ROW_DAYS` days.
- ``loads``: each load, :data:`ROW_DAYS` days.
- ``spans`` ``[[t0, t1, why]]``, why in off / game / loading / ready: written on a change of state, gaps under 90 s merged.
- ``gpu_m``: one-minute GPU points, last :data:`GPU_MIN_HOURS` hours. ``gpu``: five-minute points, :data:`GPU_HOURS` hours
  (8 days). ``gpu_h``: hourly, :data:`ROW_DAYS` days, made from the five-minute points as they age out.
- ``fixes`` ``{day: {model: {fix id: n}}}``: the model profiles' fixes that acted on a request (the guard's ``fixes``,
  15 Dec), :data:`ROW_DAYS` days, for the Models page's Model fixes.
- ``tok`` ``[[slot, read, cached, gen]]``: llama-server's token counters' increase per five minutes, 8 days; ``tok_h``
  the same per hour, 31 days.

A saved file over :data:`MAX_BYTES` is logged and its rows cut to :data:`ROWS_SHORT_DAYS` days. Files saved before these
keys existed load with them empty. Stdlib only.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import statistics
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

logger = logging.getLogger(__name__)

FILE = "model-stats.json"
KEEP_DAYS = 8                # a week shown, and the day it began (floors, tools, the prompt-size fields of a row)
ROW_DAYS = 31                # request rows, loads, spans, hourly figures
USE_AGAIN_S = 120.0          # a person writing again this soon after an answer counts as asking again (fix_use)
ROWS_SHORT_DAYS = 15         # rows kept when the file is over MAX_BYTES
MAX_BYTES = 4 * 1024 * 1024
ROWS_MAX = 40000
GPU_HOURS = 192              # five-minute points: 8 days
GPU_STEP = 300               # seconds a GPU point covers
GPU_MIN_HOURS = 3            # one-minute points
GPU_MIN_STEP = 60
SPAN_KEYS = ("off", "game", "loading", "ready")
STRIP = ("tb", "tf", "fx", "tk")
MAX_GAP = 90.0               # two looks further apart than this: the time between is not counted
SAVE_EVERY = 60.0
NEAR = 0.85                  # a prompt this share of the window is "near the limit"
WHO = ("person", "speaker", "scheduled", "sub")
# The fixed prompt (11 Dec; docs/models-page.md "Fixed prompt size"): the guard logs the sizes of the parts of each named
# agent's prompt; the server's own token count is shared out by them.
CLEAN_TALK = 4096           # tokens of conversation at most for a sample to count as "the fixed part, measured"
FLOOR_KINDS = ("person", "speaker", "scheduled")      # the kinds whose prompt the window must hold ("short", "sub" are shown, not counted)
FRESH_DAYS = 7              # a clean sample older than this gives way to the latest one
PARTS = ("persona", "rules", "memory", "skills", "other", "tools")
CHARS_PER_TOKEN = 4.0       # prose
USER_PROFILE_CHARS = 1375   # hermes's user_char_limit default (agent image 0.23.1, tools/memory_tool.py)
SKILLS_TOKENS = 2000        # provisional, until a measured agent says (learned()["skills"])
BUILT_IN_TOOLS_TOKENS = 12000   # provisional, likewise (learned()["groups"]["built_in"])
SERVER_TOOLS_TOKENS = 2500  # per tool server with no measured figure
CACHE_TTL = 600.0
FAILS = ("model_off", "model_busy", "dropped", "loop_cut", "error", "cut")     # model_busy: refused to be parked (11 Dec)


def path(env: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if env is None else env
    return Path(env.get("LOGOS_HOME") or str(Path(env.get("HOME") or Path.home()) / ".logos")) / FILE


def counter_delta(a: Mapping[str, float], b: Mapping[str, float]) -> Dict[str, float]:
    """The increase of llama-server's counters between two looks; a counter that went down means the server restarted
    and counts from 0 again."""
    out = {}
    for k in b:
        d = b[k] - a.get(k, 0)
        out[k] = b[k] if d < 0 else d
    return out


def pct(values: List[float], q: float) -> Optional[float]:
    """The q-th percentile (nearest rank), None for no values."""
    if not values:
        return None
    v = sorted(values)
    return v[min(len(v) - 1, max(0, int(round(q / 100 * len(v) + 0.5)) - 1))]


def _num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None


def apportion(prompt_tokens: int, shape: Mapping) -> Optional[dict]:
    """The server's prompt_tokens shared out by the size of each part of the prompt. Pictures count
    model_guard.IMAGE_TOKENS each and go to the conversation. {"fixed", "talk", "parts": {persona, rules, memory, skills,
    other, tools}, "groups", "big", "tools_n", "msgs", "clean", "cpt"}; None when there is nothing to share."""
    from gateway.model_guard import IMAGE_TOKENS
    c = shape.get("c") if isinstance(shape, Mapping) else None
    if not isinstance(c, Mapping) or not isinstance(prompt_tokens, (int, float)) or prompt_tokens <= 0:
        return None
    chars = {k: max(0, int(c.get(k) or 0)) for k in (*PARTS, "talk")}
    total = sum(chars.values())
    pics = max(0, int(shape.get("pics") or 0))
    if total <= 0:
        return None
    p = int(prompt_tokens)
    r = max(0.0, (p - pics * IMAGE_TOKENS) / total)
    parts = {k: int(round(chars[k] * r)) for k in PARTS}
    talk = int(round(chars["talk"] * r)) + pics * IMAGE_TOKENS
    fixed = max(0, p - talk)
    if parts and sum(parts.values()) != fixed:           # rounding: the largest part takes the difference
        big = max(parts, key=lambda k: parts[k])
        parts[big] = max(0, parts[big] + fixed - sum(parts.values()))
    groups = {str(g): int(round(n * r)) for g, n in (shape.get("groups") or {}).items() if isinstance(n, (int, float))}
    big = [[str(n), int(round(v * r))] for n, v in (shape.get("big") or []) if isinstance(n, str) and isinstance(v, (int, float))]
    msgs = int(shape.get("msgs") or 0)
    return {"fixed": fixed, "talk": talk, "parts": parts, "groups": groups, "big": big,
            "tools_n": int(shape.get("tools_n") or 0), "msgs": msgs, "clean": talk <= CLEAN_TALK or msgs <= 1,
            "cpt": round(1 / r, 2) if r > 0 else None}


class Stats:
    def __init__(self, file: Optional[Path] = None, clock: Callable[[], float] = time.time):
        self.file, self.clock, self.lock = Path(file) if file else path(), clock, threading.Lock()
        self.data, self.dirty, self.saved_at = self._load(), False, 0.0
        self.prev: Optional[dict] = None           # the look before this one
        self.loading: Dict[str, float] = {}        # model -> when it was first seen not ready

    def _load(self) -> dict:
        try:
            d = json.loads(self.file.read_text())
            if isinstance(d, dict) and isinstance(d.get("rows"), list):
                for k, empty in (("off", {}), ("seen", {}), ("loads", []), ("gpu", []), ("floors", {}), ("gpu_h", []),
                                 ("gpu_m", []), ("spans", []), ("tok", []), ("tok_h", []), ("fixes", {})):
                    if not isinstance(d.get(k), type(empty)):
                        d[k] = empty
                if not isinstance(d.get("split"), dict):
                    d["split"] = {"tests": self.clock()}   # rows before this stored a test's request as "person"
                return d
        except (OSError, ValueError):
            pass
        return {"since": self.clock(), "last": [0, 0], "rows": [], "off": {}, "seen": {}, "loads": [], "gpu": [], "floors": {},
                "gpu_h": [], "gpu_m": [], "spans": [], "tok": [], "tok_h": [], "fixes": {}, "split": {"tests": 0}}

    def save(self, force: bool = False) -> None:
        with self.lock:
            if not self.dirty and not force:
                return
            self._prune()
            text = json.dumps(self.data, separators=(",", ":"))
            if len(text) > MAX_BYTES:
                logger.warning("model stats: %d bytes saved, over %d: keeping %d days of rows", len(text), MAX_BYTES, ROWS_SHORT_DAYS)
                cut = self.clock() - ROWS_SHORT_DAYS * 86400
                self.data["rows"] = [r for r in self.data["rows"] if r.get("t", 0) >= cut]
                text = json.dumps(self.data, separators=(",", ":"))
            self.dirty, self.saved_at = False, self.clock()
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, self.file)

    def maybe_save(self) -> None:
        if self.dirty and self.clock() - self.saved_at >= SAVE_EVERY:
            self.save()

    def _prune(self) -> None:
        now = self.clock()
        old = now - KEEP_DAYS * 86400
        long = now - ROW_DAYS * 86400
        d = self.data
        d["rows"] = [r for r in d["rows"] if r.get("t", 0) >= long][-ROWS_MAX:]
        for r in d["rows"]:
            if r.get("t", 0) < old:
                for k in STRIP:
                    r.pop(k, None)
        d["loads"] = [r for r in d["loads"] if r.get("t", 0) >= long][-500:]
        self._fold_gpu(now)
        self._fold_tok(now)
        d["gpu_m"] = [g for g in d["gpu_m"] if g[0] >= now - GPU_MIN_HOURS * 3600]
        d["gpu_h"] = [g for g in d["gpu_h"] if g[0] >= long]
        d["tok_h"] = [g for g in d["tok_h"] if g[0] >= long]
        d["spans"] = [s for s in d["spans"] if s[1] >= long]
        floors = {}
        for agent, kinds in (d.get("floors") or {}).items():
            left = {kind: {w: smp for w, smp in pair.items() if isinstance(smp, dict) and smp.get("t", 0) >= old}
                    for kind, pair in kinds.items() if isinstance(pair, dict)}
            left = {kind: pair for kind, pair in left.items() if pair}
            if left:
                floors[agent] = left
        d["floors"] = floors
        keep_long = datetime.fromtimestamp(long).strftime("%Y-%m-%dT%H")
        for k in ("off", "seen"):
            d[k] = {h: v for h, v in d[k].items() if h >= keep_long}
        keep_day = keep_long[:10]
        d["fixes"] = {day: v for day, v in (d.get("fixes") or {}).items() if day >= keep_day}
        d["fix_use"] = {day: v for day, v in (d.get("fix_use") or {}).items() if day >= keep_day}

    def _fold_gpu(self, now: float) -> None:
        """Five-minute points older than :data:`GPU_HOURS` become part of an hourly one:
        [hour, avg used GB, max used GB, max temp, avg W, avg util %, looks]."""
        d = self.data
        cut = now - GPU_HOURS * 3600
        gone = [g for g in d["gpu"] if g[0] < cut]
        if not gone:
            return
        d["gpu"] = [g for g in d["gpu"] if g[0] >= cut]
        hours = {h[0]: h for h in d["gpu_h"]}
        for g in gone:
            hour = int(g[0] // 3600) * 3600
            n = g[6] if len(g) > 6 else 1
            h = hours.get(hour)
            if h is None:
                hours[hour] = [hour, g[1], g[1], g[3], g[4], g[5], n]
                continue
            t = h[6] + n
            h[1], h[4], h[5] = round((h[1] * h[6] + g[1] * n) / t, 2), round((h[4] * h[6] + g[4] * n) / t, 0), \
                round((h[5] * h[6] + g[5] * n) / t, 0)
            h[2], h[3], h[6] = max(h[2], g[1]), max(h[3], g[3]), t
        d["gpu_h"] = sorted(hours.values())

    def _fold_tok(self, now: float) -> None:
        d = self.data
        cut = now - GPU_HOURS * 3600
        gone = [t for t in d["tok"] if t[0] < cut]
        if not gone:
            return
        d["tok"] = [t for t in d["tok"] if t[0] >= cut]
        hours = {h[0]: h for h in d["tok_h"]}
        for t in gone:
            hour = int(t[0] // 3600) * 3600
            h = hours.setdefault(hour, [hour, 0, 0, 0])
            for i in (1, 2, 3):
                h[i] += t[i]
        d["tok_h"] = sorted(hours.values())

    def add_tokens(self, delta: Optional[Mapping[str, float]], now: Optional[float] = None) -> None:
        """The increase of llama-server's token counters since the last look (local_cost.step hands it on; a restart of
        the server is already counted from 0 by :func:`counter_delta`): [slot, read, cached, generated] per five minutes."""
        if not delta:
            return
        now = self.clock() if now is None else now
        read, cached, gen = (max(0, int(delta.get(k) or 0)) for k in
                             ("prompt_tokens_total", "prompt_tokens_cached_total", "tokens_predicted_total"))
        if not (read or cached or gen):
            return
        slot = int(now // GPU_STEP) * GPU_STEP
        with self.lock:
            t = self.data["tok"]
            if t and t[-1][0] == slot:
                t[-1][1:] = [t[-1][1] + read, t[-1][2] + cached, t[-1][3] + gen]
            else:
                t.append([slot, read, cached, gen])
            self.dirty = True

    # ── the guard's log ──

    def feed(self, lines: List[str]) -> int:
        """Lines of ``docker logs --timestamps``; each newer than this ledger's own high-water mark counts once."""
        from gateway.model_server_metrics import _TS, _stamp, outcome
        n = 0
        with self.lock:
            last = tuple(self.data.get("last") or (0, 0))
            for line in lines:
                m = _TS.match(line.strip())
                if not m or not m.group(3).startswith("{"):
                    continue
                stamp = _stamp(m.group(1), m.group(2))
                if stamp <= last:
                    continue
                last = stamp
                self.data["last"] = list(stamp)
                self.dirty = True
                try:
                    r = json.loads(m.group(3))
                except ValueError:
                    continue
                if not isinstance(r, dict) or r.get("event") not in ("chat", "chat_off", "chat_busy"):
                    continue
                # "test": the model test and the test agents (the guard's TEST kind). Kept apart so the household's
                # figures are the household's; before 13 Dec they were stored as "person" (see ``split``).
                who = r.get("who") if r.get("who") in WHO or r.get("who") == "test" else "person"
                row: Dict[str, Any] = {"t": stamp[0], "w": who}
                if isinstance(r.get("agent"), str) and r["agent"]:
                    row["a"] = r["agent"][:40]
                if r["event"] == "chat_off":
                    row["st"] = "model_off"
                elif r["event"] == "chat_busy":            # held for a model test, or the line too long: its agent parked it
                    row["st"] = "model_busy"
                else:
                    st = "stopped" if r.get("status") == "stopped" else outcome(r.get("status"))
                    if st != "ok":
                        row["st"] = st
                    for src, dst in (("waited_s", "q"), ("seconds", "s"), ("first_s", "f")):
                        v = _num(r.get(src))
                        if v is not None:
                            row[dst] = round(v, 1)
                    for src, dst in (("prompt_tokens", "p"), ("completion_tokens", "c")):
                        v = _num(r.get(src))
                        if v is not None:
                            row[dst] = int(v)
                    if r.get("calls"):
                        row["k"] = 1
                    if r.get("cut"):
                        row["x"] = 1
                    fixes = [str(x)[:60] for x in r.get("fixes") or [] if isinstance(x, str)][:12] if isinstance(r.get("fixes"), list) else []
                    if fixes:                              # the model profiles' fixes that acted (15 Dec)
                        day = datetime.fromtimestamp(stamp[0]).strftime("%Y-%m-%d")
                        per = self.data.setdefault("fixes", {}).setdefault(day, {}).setdefault(str(r.get("m") or "")[:80], {})
                        for fid in fixes:
                            per[fid] = per.get(fid, 0) + 1
                    for src, dst in (("tools_back", "tb"), ("tools_failed", "tf")):
                        names = [str(x)[:80] for x in r.get(src) or [] if isinstance(x, str)][:12] if isinstance(r.get(src), list) else []
                        if names:
                            row[dst] = names
                    if who != "test" and self._improving():   # how each fix does in real use: counts only (15 Dec)
                        self._use(r, row, fixes, stamp[0])
                    shared = apportion(row["p"], r["shape"]) if "p" in row and isinstance(r.get("shape"), dict) \
                        and r.get("who") != "test" and row.get("a") else None
                    if shared:
                        short = bool(r.get("short"))
                        row["fx"], row["tk"] = shared["fixed"], shared["talk"]
                        if short:
                            row["sh"] = 1
                        self._floor(row["a"], "short" if short else who, shared, stamp[0])
                self.data["rows"].append(row)
                n += 1
        return n

    # ── how each fix does in real use (Model improvement, stage 2, 15 Dec) ──
    # Counts and times only, per day and model: every household request ("_all"), and those each fix acted on. Never a
    # message, a tool's arguments, a reply or a name. What follows a request is read from the next request of the same
    # agent: whether a tool call the guard healed then ran (its result came back without an error), whether a loop cut
    # was followed by a good reply or another cut, and whether a person wrote again within USE_AGAIN_S of an answer.

    def _improving(self) -> bool:
        """Model improvement is on (read at most once a minute): only then is real use counted."""
        now = time.monotonic()
        seen = getattr(self, "_imp_seen", None)
        if seen is None or now - seen[0] > 60:
            try:
                from gateway import model_improvement
                on = model_improvement.backend_of(model_improvement.load_settings()) != "off"
            except Exception:
                on = False
            seen = self._imp_seen = (now, on)
        return seen[1]

    def _use(self, r: Mapping[str, Any], row: Mapping[str, Any], fixes: List[str], at: float) -> None:
        day = datetime.fromtimestamp(at).strftime("%Y-%m-%d")
        per = self.data.setdefault("fix_use", {}).setdefault(day, {}).setdefault(str(r.get("m") or "")[:80], {})
        st = row.get("st") or "ok"
        bad = st not in ("ok", "stopped", "model_off", "model_busy")
        secs = row.get("s")
        for key in ("_all", *fixes):
            c = per.setdefault(key, {})
            c["n"] = c.get("n", 0) + 1
            if bad:
                c["err"] = c.get("err", 0) + 1
            if st == "loop_cut":
                c["cut"] = c.get("cut", 0) + 1
            elif st == "dropped":                           # the caller went away: not the model's or a fix's doing
                c["drop"] = c.get("drop", 0) + 1
            if isinstance(secs, (int, float)):
                c["s"] = round(c.get("s", 0.0) + float(secs), 1)
                c["sn"] = c.get("sn", 0) + 1
            if row.get("tf"):
                c["tf"] = c.get("tf", 0) + 1
            if row.get("tb"):
                c["tb"] = c.get("tb", 0) + 1
        agent = row.get("a")
        if not agent:
            return
        seq = self.data.setdefault("fix_seq", {})
        before = seq.get(agent) or {}

        def bump(fid: str, key: str) -> None:
            c = per.setdefault(fid, {})
            c[key] = c.get(key, 0) + 1
        if before:
            if before.get("healed") and row.get("tb"):          # the healed call's result came back
                bump(before["healed"], "heal_bad" if row.get("tf") else "heal_ok")
            if before.get("cut"):                               # asked again after a loop cut
                bump(before["cut"], "cut_again" if st == "loop_cut" else "cut_ok" if not bad else "cut_err")
            if before.get("answer") and not row.get("tb") and r.get("who") == "person" and at - float(before.get("t") or 0) <= USE_AGAIN_S:
                for fid in before.get("fixes") or ["_all"]:     # a person wrote again soon after an answer
                    bump(fid, "again")
                if before.get("fixes"):
                    bump("_all", "again")
        nxt: Dict[str, Any] = {"t": round(at)}
        if r.get("healed"):
            healer = next((f for f in fixes if "heal" in f), "guard-heal-tool-calls")
            nxt["healed"] = healer
        if st == "loop_cut":
            nxt["cut"] = next((f for f in fixes if "loop" in f), "guard-loop-watch")
        if not r.get("calls") and not bad and r.get("who") == "person":
            nxt["answer"], nxt["fixes"] = True, [f for f in fixes][:12]
            for fid in ["_all", *fixes]:
                c = per.setdefault(fid, {})
                c["answers"] = c.get("answers", 0) + 1
        seq[agent] = nxt

    def fix_usage(self, days: int = 7, now: Optional[float] = None, by_day: bool = False) -> Dict[str, Any]:
        """{model: {"_all" | fix id: counters}} over the last ``days`` days; ``by_day``: {day: that} instead."""
        now = self.clock() if now is None else now
        first = datetime.fromtimestamp(now - (days - 1) * 86400).strftime("%Y-%m-%d")
        out: Dict[str, Any] = {}
        with self.lock:
            for day, models in (self.data.get("fix_use") or {}).items():
                if day < first:
                    continue
                into = out.setdefault(day, {}) if by_day else out
                for model, fixes in models.items():
                    mine = into.setdefault(model, {})
                    for fid, c in fixes.items():
                        tot = mine.setdefault(fid, {})
                        for k, v in c.items():
                            tot[k] = round(tot.get(k, 0) + v, 1)
        return out

    def fixes_acted(self, days: int = 7, now: Optional[float] = None) -> Dict[str, Dict[str, int]]:
        """{model: {fix id: requests it acted on}} over the last ``days`` days (today included)."""
        now = self.clock() if now is None else now
        first = datetime.fromtimestamp(now - (days - 1) * 86400).strftime("%Y-%m-%d")
        out: Dict[str, Dict[str, int]] = {}
        with self.lock:
            for day, models in (self.data.get("fixes") or {}).items():
                if day < first:
                    continue
                for model, fixes in models.items():
                    mine = out.setdefault(model, {})
                    for fid, n in fixes.items():
                        mine[fid] = mine.get(fid, 0) + int(n)
        return out

    # ── the fixed prompt ──

    def _floor(self, agent: str, kind: str, shared: dict, at: float) -> None:
        """Keeps what the newest request of this kind said (``latest``), and the newest that carried almost no conversation
        (``clean``: the fixed part, measured). Called with the lock held. Sizes only, never text."""
        sample = {"t": int(at), "fixed": shared["fixed"], "talk": shared["talk"], "parts": shared["parts"],
                  "groups": shared["groups"], "big": shared["big"], "tools_n": shared["tools_n"], "m": shared["msgs"],
                  "cpt": shared["cpt"]}
        pair = self.data["floors"].setdefault(agent[:40], {}).setdefault(kind, {})
        pair["latest"] = sample
        if shared["clean"]:
            pair["clean"] = sample
        self.dirty = True

    def _pick(self, agent: str, kind: str, now: float) -> Optional[tuple]:
        """(sample, clean) for one kind of request: the clean one while it is fresh, else the latest."""
        pair = (self.data.get("floors") or {}).get(agent, {}).get(kind) or {}
        c, l = pair.get("clean"), pair.get("latest")
        if c and now - c.get("t", 0) <= FRESH_DAYS * 86400:
            return c, True
        return (l, False) if l else None

    def floor_of(self, agent: str, estimates: Optional[Mapping] = None, now: Optional[float] = None) -> Optional[dict]:
        """This agent's fixed prompt: {fixed, parts, groups, big, tools_n, kind, t, clean, estimated, need_fixed}. The
        first available of: a person's clean request, the speaker's, a scheduled one's; else the newest request of those
        kinds (``clean`` false); else the estimate from its files. ``need_fixed``: the largest over those kinds, since
        every kind runs in the same window."""
        now = self.clock() if now is None else now
        with self.lock:
            picks = [(k, self._pick(agent, k, now)) for k in FLOOR_KINDS]
        picks = [(k, p[0], p[1]) for k, p in picks if p]
        if picks:
            first = next(((k, smp, c) for k, smp, c in picks if c), None)
            k, smp, clean = first or max(picks, key=lambda x: x[1].get("t", 0))
            return {**smp, "kind": k, "clean": clean, "estimated": False, "need_fixed": max(x[1]["fixed"] for x in picks)}
        est = (estimates or {}).get(agent)
        if est and est.get("fixed"):
            return {**est, "kind": "person", "clean": False, "estimated": True, "need_fixed": est["fixed"]}
        return None

    def learned(self, now: Optional[float] = None) -> dict:
        """What the measured agents say, for estimating the others: per tool group the largest tokens; the median
        skills part and built-in tools; the median characters a token holds."""
        now = self.clock() if now is None else now
        groups: Dict[str, int] = {}
        skills, built, cpt = [], [], []
        with self.lock:
            names = list((self.data.get("floors") or {}))
        for name in names:
            with self.lock:
                picks = [self._pick(name, k, now) for k in FLOOR_KINDS]
            for p in picks:
                if not p:
                    continue
                smp = p[0]
                for g, n in (smp.get("groups") or {}).items():
                    groups[g] = max(groups.get(g, 0), int(n))
                skills.append(int((smp.get("parts") or {}).get("skills") or 0))
                built.append(int((smp.get("groups") or {}).get("built_in") or 0))
                if smp.get("cpt"):
                    cpt.append(float(smp["cpt"]))
        med = lambda v: int(statistics.median(v)) if v else None
        return {"groups": groups, "skills": med([v for v in skills if v]), "built_in": med([v for v in built if v]),
                "cpt": round(statistics.median(cpt), 2) if cpt else None}

    def need(self, estimates: Optional[Mapping] = None, agents: Optional[Any] = None) -> Optional[dict]:
        """The window the household's agents need: ``model_fit.window_need`` of the largest fixed prompt, and whose it is.
        ``agents``: the names to count (the test agents left out); None counts every one known."""
        from gateway import model_fit
        with self.lock:
            names = set((self.data.get("floors") or {}))
        names |= set(estimates or ())
        if agents is not None:
            names &= set(agents)
        best, who = 0, ""
        for name in sorted(names):
            f = self.floor_of(name, estimates)
            if f and f["need_fixed"] > best:
                best, who = f["need_fixed"], name
        out = model_fit.window_need(best)
        return {**out, "agent": who} if out else None

    def prompt(self, windows: Optional[Mapping[str, int]], only: Optional[set], rows: List[dict],
               estimates: Optional[Mapping] = None, now: Optional[float] = None) -> dict:
        """The Models page's "Fixed prompt size": per agent what its prompt is made of, the conversation it carries, how
        much room it has before summarising; and the window all of them need."""
        from gateway import model_fit
        now = self.clock() if now is None else now
        with self.lock:
            names = set((self.data.get("floors") or {}))
        names |= set(estimates or ())
        out = []
        for name in sorted(names):
            if only is not None and name not in only:
                continue
            f = self.floor_of(name, estimates, now)
            if not f:
                continue
            mine = [r for r in rows if r.get("a") == name and r.get("w") in FLOOR_KINDS and not r.get("sh") and "fx" in r]
            tk = [r["tk"] for r in mine]
            fx = [r["fx"] for r in mine]
            with self.lock:
                short = self._pick(name, "short", now)
            context = int((windows or {}).get(name) or 0)
            groups = sorted(({"group": g, "tokens": n} for g, n in (f.get("groups") or {}).items()), key=lambda x: (-x["tokens"], x["group"]))
            entry = {"agent": name, "kind": f["kind"], "fixed": f["fixed"], "at": f.get("t"), "clean": f["clean"],
                     "estimated": f["estimated"], "parts": dict(f.get("parts") or {}),
                     "tools": {"count": f.get("tools_n"), "groups": groups,
                               "largest": [{"tool": n, "tokens": v} for n, v in (f.get("big") or [])]},
                     "talk": {"median": int(statistics.median(tk)), "p90": int(pct(tk, 90)), "largest": max(tk)} if tk else None,
                     "fixed_range": {"least": min(fx), "most": max(fx)} if fx else None,
                     "short": short[0]["fixed"] if short else None, "context": context or None, "room": None, "mark": ""}
            if context:
                entry["room"] = model_fit.room_before_summary(context, f["need_fixed"])
                entry["mark"] = model_fit.window_mark(context, model_fit.window_need(f["need_fixed"]), "context")
            out.append(entry)
        need = self.need(estimates)
        if need and only is not None and need.get("agent") not in only:
            need = {k: v for k, v in need.items() if k != "agent"}        # whose it is is not for this person to see
        return {"agents": out, "need": need}

    # ── the model PC's looks ──

    def sample(self, snaps: List[Optional[Mapping[str, Any]]], guard_off: Optional[bool] = None, game: bool = False,
               now: Optional[float] = None) -> None:
        """One look at every model server: time the model was not there (and why), loads, and the GPU."""
        now = self.clock() if now is None else now
        ups = [s for s in snaps if s and s.get("up")]
        swaps = [s for s in ups if s.get("kind") == "llama-swap"]
        there = bool(ups) and guard_off is not True
        models = {str(m.get("model")): str(m.get("state") or "") for s in swaps for m in s.get("models") or []}
        gpus = [g for s in swaps for g in s.get("gpus") or []]
        cur = {"at": now, "there": there}
        with self.lock:
            prev, self.prev = self.prev, cur
            # loads: a model first seen not ready, until it is ready (to the nearest look)
            for name, state in models.items():
                if state != "ready":
                    self.loading.setdefault(name, now)
                elif name in self.loading:
                    self.data["loads"].append({"t": int(now), "m": name[:80], "s": round(now - self.loading.pop(name), 0)})
                    self.dirty = True
                elif prev is not None and name not in (prev.get("models") or {}):
                    self.data["loads"].append({"t": int(now), "m": name[:80], "s": 0})     # loaded between two looks
                    self.dirty = True
            for gone in [k for k in self.loading if k not in models]:
                self.loading.pop(gone, None)
            cur["models"] = models
            self._span(now, there, game, models)
            if prev is not None and 0 < now - prev["at"] <= MAX_GAP:
                dt, hour = now - prev["at"], datetime.fromtimestamp(now).strftime("%Y-%m-%dT%H")
                self.data["seen"][hour] = round(self.data["seen"].get(hour, 0) + dt, 1)
                if not there and not prev["there"]:
                    why = "game" if game else "off"
                    row = self.data["off"].setdefault(hour, {})
                    row[why] = round(row.get(why, 0) + dt, 1)
                self.dirty = True
            if gpus:
                used = sum(float(g.get("memory_used_bytes") or 0) for g in gpus) / 2 ** 30
                total = sum(float(g.get("memory_total_bytes") or 0) for g in gpus) / 2 ** 30
                temp = max([float(g["temperature_celsius"]) for g in gpus if isinstance(g.get("temperature_celsius"), (int, float))] or [0])
                watts = sum(float(g.get("power_watts") or 0) for g in gpus)
                util = max([float(g["util_percent"]) for g in gpus if isinstance(g.get("util_percent"), (int, float))] or [0])
                slot = int(now // GPU_STEP) * GPU_STEP
                g = self.data["gpu"]
                if g and g[-1][0] == slot:               # a running average over the five minutes
                    t, u, tot, te, w, ut, n = g[-1]
                    g[-1] = [slot, round((u * n + used) / (n + 1), 2), round(total, 1), round(max(te, temp), 0),
                             round((w * n + watts) / (n + 1), 0), round((ut * n + util) / (n + 1), 0), n + 1]
                else:
                    g.append([slot, round(used, 2), round(total, 1), round(temp, 0), round(watts, 0), round(util, 0), 1])
                m = self.data["gpu_m"]
                mslot = int(now // GPU_MIN_STEP) * GPU_MIN_STEP
                if m and m[-1][0] == mslot:
                    t, u, tot, te, w, ut, n = m[-1]
                    m[-1] = [mslot, round((u * n + used) / (n + 1), 2), round(total, 1), round(max(te, temp), 0),
                             round((w * n + watts) / (n + 1), 0), round((ut * n + util) / (n + 1), 0), n + 1]
                else:
                    m.append([mslot, round(used, 2), round(total, 1), round(temp, 0), round(watts, 0), round(util, 0), 1])
                self.dirty = True

    def _span(self, now: float, there: bool, game: bool, models: Mapping[str, str]) -> None:
        """The model's state as spans [t0, t1, why]: off, game (the PC is used for a game), loading, ready. A look in the
        same state extends the last span; a change closes it at this look and opens the next; the same state again
        after less than :data:`MAX_GAP` seconds is one span. Called with the lock held."""
        if not there:
            why = "game" if game else "off"
        elif any(st != "ready" for st in models.values()):
            why = "loading"
        else:
            why = "ready"
        spans = self.data["spans"]
        last = spans[-1] if spans else None
        if last and last[2] == why and 0 <= now - last[1] < MAX_GAP:
            last[1] = round(now, 1)
        else:
            if last and 0 <= now - last[1] < MAX_GAP:
                last[1] = round(now, 1)               # the old state lasted to this look
            spans.append([round(now, 1), round(now, 1), why])
        self.dirty = True

    # ── what the page shows ──

    def summary(self, windows: Optional[Mapping[str, int]] = None, only: Optional[set] = None,
                now: Optional[float] = None, days: int = 7, estimates: Optional[Mapping] = None) -> dict:
        """The last ``days`` days. ``windows``: each agent's window in tokens, for how full it is. ``only``: the agents
        this person may see (None: all); the per-agent parts name no others, the totals count everyone."""
        now = self.clock() if now is None else now
        start = now - days * 86400
        with self.lock:
            rows = [r for r in self.data["rows"] if r.get("t", 0) >= start]
            off = dict(self.data["off"])
            seen = dict(self.data["seen"])
            loads = [l for l in self.data["loads"] if l.get("t", 0) >= start]
            gpu = [g[:6] for g in self.data["gpu"] if g[0] >= now - 24 * 3600]
            since = float(self.data.get("since") or now)
        ok = [r for r in rows if "st" not in r]
        asked = [r for r in ok if r["w"] in ("person", "speaker")]          # someone was waiting for these
        firsts = [r["f"] for r in asked if "f" in r]
        waited_first = [r["f"] + r.get("q", 0) for r in asked if "f" in r]
        secs = [r["s"] for r in asked if "s" in r]

        def spread(v: List[float]) -> dict:
            return {"n": len(v), "median": round(statistics.median(v), 1) if v else None,
                    "p95": pct(v, 95), "worst": max(v) if v else None}

        fails = {k: 0 for k in FAILS}
        for r in rows:
            if r.get("st") in fails:
                fails[r["st"]] += 1
            if r.get("x"):
                fails["cut"] += 1
        # who used it
        by_who: Dict[str, dict] = {}
        by_agent: Dict[str, dict] = {}
        for r in ok:
            for key, into in ((r["w"], by_who), (r.get("a") or "", by_agent)):
                if into is by_agent and (not key or (only is not None and key not in only)):
                    continue
                b = into.setdefault(key, {"requests": 0, "busy_s": 0.0, "prompt": 0, "completion": 0})
                b["requests"] += 1
                b["busy_s"] = round(b["busy_s"] + r.get("s", 0), 1)
                b["prompt"] += r.get("p", 0)
                b["completion"] += r.get("c", 0)
        # how full each agent's window gets (its own conversations: not its sub-agents', whose prompts are their own)
        context = []
        for agent in sorted(by_agent):
            ps = [r["p"] for r in ok if r.get("a") == agent and r["w"] != "sub" and r.get("p")]
            window = int((windows or {}).get(agent) or 0)
            if not ps:
                continue
            context.append({"agent": agent, "window": window or None, "last": ps[-1], "largest": max(ps),
                            "median": int(statistics.median(ps)),
                            "near": sum(1 for p in ps if window and p >= NEAR * window), "requests": len(ps)})
        # when it was busy: by hour of the day, and by day
        hours = [{"hour": h, "requests": 0, "wait": 0.0, "worst": 0.0} for h in range(24)]
        by_day: Dict[str, List[float]] = {}
        for r in ok:
            lt = time.localtime(r["t"])
            h = hours[lt.tm_hour]
            q = r.get("q", 0)
            h["requests"] += 1
            h["wait"] += q
            h["worst"] = max(h["worst"], q)
            by_day.setdefault(time.strftime("%Y-%m-%d", lt), []).append(q)
        for h in hours:
            h["wait"] = round(h["wait"] / h["requests"], 1) if h["requests"] else 0.0
        daily = [{"day": d, "requests": len(v), "wait": round(sum(v) / len(v), 1), "p95": pct(v, 95),
                  "waited": sum(1 for q in v if q >= 1)} for d, v in sorted(by_day.items())]
        # tools: a reply that calls a tool is a step; one that calls none is the turn's answer
        steps = sum(1 for r in asked if r.get("k"))
        answers = sum(1 for r in asked if not r.get("k"))
        used: Dict[str, List[int]] = {}
        for r in rows:
            for name in r.get("tb") or []:
                used.setdefault(name, [0, 0])[0] += 1
            for name in r.get("tf") or []:
                used.setdefault(name, [0, 0])[1] += 1
        tools = sorted(({"tool": k, "used": v[0], "failed": v[1]} for k, v in used.items()), key=lambda x: (-x["used"], x["tool"]))
        # time the model was not there
        first_hour = datetime.fromtimestamp(start).strftime("%Y-%m-%dT%H")
        watched = sum(v for h, v in seen.items() if h >= first_hour)
        lost = {"game": 0.0, "off": 0.0}
        for h, row in off.items():
            if h >= first_hour:
                for why in lost:
                    lost[why] += float(row.get(why) or 0)
        lost_s = sum(lost.values())
        load_s = [float(l.get("s") or 0) for l in loads]
        return {
            "days": days, "since": since, "requests": len(rows), "answered": len(ok),
            "first": spread(firsts), "first_with_wait": spread(waited_first), "reply": spread(secs),
            "failures": {**fails, "stopped": sum(1 for r in rows if r.get("st") == "stopped"),
                         "total": sum(fails.values()),
                         "tools": sum(t["failed"] for t in tools)},
            "who": [{"who": k, **by_who[k]} for k in WHO if k in by_who],
            "agents": sorted(({"agent": k, **v} for k, v in by_agent.items()), key=lambda x: -x["busy_s"]),
            "context": context,
            "prompt": self.prompt(windows, only, rows, estimates, now),
            "hours": hours, "daily": daily,
            "tools": {"steps": steps, "answers": answers,
                      "per_answer": round(steps / answers, 1) if answers else None,
                      "used": sum(t["used"] for t in tools), "failed": sum(t["failed"] for t in tools), "top": tools[:12],
                      "known": any("tb" in r or "k" in r for r in rows)},
            "availability": {"watched_s": round(watched), "lost_s": round(lost_s),
                             "up": round(100 * (1 - lost_s / watched), 1) if watched > 0 else None,
                             "game_s": round(lost["game"]), "off_s": round(lost["off"])},
            "loads": {"n": len(loads), "median_s": round(statistics.median(load_s)) if load_s else None,
                      "total_s": round(sum(load_s)), "last": loads[-5:]},
            "gpu": gpu,
        }


# ── before any request: an estimate from the agent's files (11 Dec) ──

def estimate(persona_chars: int, rules_chars: int, servers: List[str], learned: Optional[Mapping] = None,
             memory_chars: Optional[int] = None) -> dict:
    """The fixed prompt of an agent that has not answered yet, from the size of its instructions and the tool servers it
    has; what other agents measured is used where there is one. Same shape as a measured sample, ``estimated``."""
    learned = learned or {}
    if memory_chars is None:
        from gateway.agent_runtime import MEMORY_CHAR_LIMIT
        memory_chars = MEMORY_CHAR_LIMIT + USER_PROFILE_CHARS            # an upper bound: the notes may be shorter
    cpt = float(learned.get("cpt") or CHARS_PER_TOKEN)
    known = learned.get("groups") or {}
    groups = {"built_in": int(learned.get("built_in") or known.get("built_in") or BUILT_IN_TOOLS_TOKENS)}
    for srv in servers:
        groups[srv] = int(known.get(srv) or SERVER_TOOLS_TOKENS)
    parts = {"persona": int(persona_chars / cpt), "rules": int(rules_chars / cpt), "memory": int(memory_chars / cpt),
             "skills": int(learned.get("skills") or SKILLS_TOKENS), "other": 0, "tools": sum(groups.values())}
    return {"fixed": sum(parts.values()), "parts": parts, "groups": groups, "big": [], "tools_n": None, "t": None, "estimated": True}


async def estimates(app: Any) -> dict:
    """{agent: estimate} for each household agent that has no measured sample, kept 10 minutes."""
    now = time.monotonic()
    cached = app.get("prompt_estimates")
    if cached and now - cached[0] < CACHE_TTL:
        return cached[1]
    stats: Optional[Stats] = app.get("model_stats")
    from gateway import agent_chat
    runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
    if stats is None or runtime is None:
        return {}

    def work() -> dict:
        import yaml
        from gateway import agent_settings, dashboard_api
        learned, out = stats.learned(), {}
        for name, definition in dashboard_api._local_definitions(runtime).items():
            if definition.get("role") == "test":
                continue
            try:
                agent = runtime.load(name)
                if stats.floor_of(name) or stats.floor_of(str(agent.get("display_name") or name)):
                    continue
                persona = agent_settings.own_soul(runtime.repo, runtime.env, agent)
                total = runtime.soul_text(agent)
                try:
                    servers = list((yaml.safe_load(runtime.config_text(name, agent)) or {}).get("mcp_servers") or {})
                except Exception:
                    servers = ["mail", "calendar", "noticeboard", "logos_web"]
                out[name] = estimate(len(persona), max(0, len(total) - len(persona)), servers, learned)
            except Exception:
                continue
        return out
    try:
        result = await asyncio.to_thread(work)
    except Exception:
        result = {}
    app["prompt_estimates"] = (now, result)
    return result


async def household_need(app: Any) -> Optional[dict]:
    """The window the household's agents need (model_fit.window_need of the largest fixed prompt, and whose it is), for
    the model PC and the agents' settings. None when nothing is known."""
    stats: Optional[Stats] = app.get("model_stats")
    if stats is None:
        return None
    est = await estimates(app)
    names = None
    from gateway import agent_chat
    runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
    if runtime is not None:
        from gateway import dashboard_api
        try:
            def agents() -> set:
                found = {n for n, d in dashboard_api._local_definitions(runtime).items() if d.get("role") != "test"}
                return found | {str(runtime.load(n).get("display_name") or n) for n in list(found)}
            names = await asyncio.to_thread(agents)
        except Exception:
            names = None
    return await asyncio.to_thread(stats.need, est, names)


# ── the dashboard ──

def take(app: Any, lines: List[str], snaps: List[Optional[Mapping[str, Any]]], guard_off: Optional[bool],
         tokens: Optional[Mapping[str, float]] = None) -> None:
    """Called by the Local vs cloud ledger's look (every 15 s) with what it has just read."""
    stats: Optional[Stats] = app.get("model_stats") if app is not None else None
    if stats is None:
        return
    game = False
    try:
        from gateway import model_ready
        pc = model_ready._state(app).get("pc")
        game = bool(pc and pc.get("linked") and pc.get("heard") and pc.get("game"))
    except Exception:
        game = False
    if lines:
        stats.feed(lines)
    stats.sample(snaps, guard_off, game)
    stats.add_tokens(tokens)
    stats.maybe_save()


async def handle_get(request: Any) -> Any:
    """GET /api/v2/models/stats — the week: first word, slow replies, failures, who used the model, how full each
    window got, busy hours, tools, time the model was not there, loads, and the GPU's day. For any signed-in person;
    the per-agent parts only name the agents they may see."""
    from aiohttp import web
    from gateway import agent_chat, dashboard_api
    from gateway.auth import rbac
    user = dashboard_api._user(request)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    only = None
    if not rbac.is_admin(user, "models"):
        only = set(await dashboard_api._visible_agents(request, user["username"]))
    windows: Dict[str, int] = {}
    if runtime is not None:
        def read() -> None:
            for name, definition in dashboard_api._local_definitions(runtime).items():
                try:
                    windows[name] = int(runtime.context_for(name, definition, ask=False) or 0)
                except Exception:
                    continue
        try:
            await asyncio.to_thread(read)
        except Exception:
            pass
    est = await estimates(request.app)
    summary = request.app["model_stats"].summary
    out = await asyncio.to_thread(lambda: summary(windows, only, estimates=est))
    out["keeps"] = await asyncio.to_thread(keeps, runtime, only) if runtime is not None else []
    return web.json_response(out)


def keeps(runtime: Any, only: Optional[set] = None) -> List[dict]:
    """What each agent here keeps (gateway/memory_layers.py): its built-in memory split into the page list, its own
    notes and the room left, and its brain's pages. Numbers only; agents with the page list off are left out (their
    memory is hermes's own small one). Blocks."""
    from gateway import dashboard_api, memory_layers
    from gateway.agent_runtime import MEMORY_CHAR_LIMIT
    rows: List[dict] = []
    try:
        definitions = dashboard_api._local_definitions(runtime)
    except Exception:
        return rows
    names = [name for name, definition in sorted(definitions.items())
             if (only is None or name in only) and definition.get("brain_index") is not False
             and definition.get("role") != "test"]
    if not names:
        return rows
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=min(4, len(names))) as pool:      # a helper container each: side by side
        for name, got in zip(names, pool.map(lambda n: memory_layers.read(runtime, n, MEMORY_CHAR_LIMIT), names)):
            if got:
                rows.append({"agent": name, **got})
    return rows


def register(app: Any, file: Optional[Path] = None) -> None:
    app["model_stats"] = Stats(file)
    app.router.add_get("/api/v2/models/stats", handle_get)

    async def _stop(_app: Any) -> None:
        try:
            _app["model_stats"].save()
        except OSError:
            pass
    app.on_cleanup.append(_stop)
