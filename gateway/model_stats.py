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

Kept in ``~/.logos/model-stats.json`` (owner-only): a row per request for :data:`KEEP_DAYS` days (at most
:data:`ROWS_MAX`), seconds the model was not there per hour and why, each load, and the GPU as five-minute averages
for :data:`GPU_HOURS` hours. Stdlib only.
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
KEEP_DAYS = 8                # a week shown, and the day it began
ROWS_MAX = 40000
GPU_HOURS = 48
GPU_STEP = 300               # seconds a GPU point covers
MAX_GAP = 90.0               # two looks further apart than this: the time between is not counted
SAVE_EVERY = 60.0
NEAR = 0.85                  # a prompt this share of the window is "near the limit"
WHO = ("person", "speaker", "scheduled", "sub")
FAILS = ("model_off", "model_busy", "dropped", "loop_cut", "error", "cut")     # model_busy: refused to be parked (11 Dec)


def path(env: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if env is None else env
    return Path(env.get("LOGOS_HOME") or str(Path(env.get("HOME") or Path.home()) / ".logos")) / FILE


def pct(values: List[float], q: float) -> Optional[float]:
    """The q-th percentile (nearest rank), None for no values."""
    if not values:
        return None
    v = sorted(values)
    return v[min(len(v) - 1, max(0, int(round(q / 100 * len(v) + 0.5)) - 1))]


def _num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 else None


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
                for k, empty in (("off", {}), ("seen", {}), ("loads", []), ("gpu", [])):
                    if not isinstance(d.get(k), type(empty)):
                        d[k] = empty
                return d
        except (OSError, ValueError):
            pass
        return {"since": self.clock(), "last": [0, 0], "rows": [], "off": {}, "seen": {}, "loads": [], "gpu": []}

    def save(self, force: bool = False) -> None:
        with self.lock:
            if not self.dirty and not force:
                return
            self._prune()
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
        d = self.data
        d["rows"] = [r for r in d["rows"] if r.get("t", 0) >= old][-ROWS_MAX:]
        d["loads"] = [r for r in d["loads"] if r.get("t", 0) >= old][-500:]
        d["gpu"] = [g for g in d["gpu"] if g[0] >= now - GPU_HOURS * 3600]
        keep = datetime.fromtimestamp(old).strftime("%Y-%m-%dT%H")
        for k in ("off", "seen"):
            d[k] = {h: v for h, v in d[k].items() if h >= keep}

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
                who = r.get("who") if r.get("who") in WHO else "person"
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
                    for src, dst in (("tools_back", "tb"), ("tools_failed", "tf")):
                        names = [str(x)[:80] for x in r.get(src) or [] if isinstance(x, str)][:12] if isinstance(r.get(src), list) else []
                        if names:
                            row[dst] = names
                self.data["rows"].append(row)
                n += 1
        return n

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
                self.dirty = True

    # ── what the page shows ──

    def summary(self, windows: Optional[Mapping[str, int]] = None, only: Optional[set] = None,
                now: Optional[float] = None, days: int = 7) -> dict:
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


# ── the dashboard ──

def take(app: Any, lines: List[str], snaps: List[Optional[Mapping[str, Any]]], guard_off: Optional[bool]) -> None:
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
    return web.json_response(await asyncio.to_thread(request.app["model_stats"].summary, windows, only))


def register(app: Any, file: Optional[Path] = None) -> None:
    app["model_stats"] = Stats(file)
    app.router.add_get("/api/v2/models/stats", handle_get)

    async def _stop(_app: Any) -> None:
        try:
            _app["model_stats"].save()
        except OSError:
            pass
    app.on_cleanup.append(_stop)
