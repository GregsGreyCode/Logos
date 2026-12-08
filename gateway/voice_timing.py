"""How long each turn at the house speaker took, end to end (3 Dec): numbers only, never words.

One record per spoken turn, kept seven days in ``~/.logos/voice-timings.jsonl`` (``LOGOS_HOME``), so the
Metrics page can show the typical and slow times of the last week, and ``/metrics`` can export them::

    {"at": 1764780000.0, "path": "model", "agent": "household", "thinking": false, "stream": false,
     "outcome": "ok", "filler": false,
     "wake_s": 4.1,        wake word heard (Logos's own wake service) -> Logos got the words
     "stt_s": 0.3,         Logos's speech to text finished -> Logos got the words (Home Assistant's hop)
     "speech_s": 2.2,      seconds of speech in the command (Logos's speech to text)
     "first_s": 1.8,       Logos got the words -> the first words went back (a filler, a first sentence, the answer)
     "answer_s": 5.1}      Logos got the words -> the whole answer went back

``path``: ``model`` (the agent's model answered), ``quick`` (a quick command), ``timer``, ``basic`` (the time,
the date, the volume, a stop), ``refused`` (a voice not allowed), ``down`` / ``off`` (the agent could not be
reached). ``thinking``: whether the model was let think first (the agent's "Think before answering at the
speaker" setting, or the person asked it to).

What is not known here: when the person stopped speaking and how long Home Assistant's own speech to text took
(Home Assistant does not pass its pipeline's timings to the conversation agent), and when the speaker finished
saying the answer (text to speech and playback happen after Logos's reply). ``wake_s`` covers the rest of the
wake word, the question itself, the end-of-speech wait, speech to text and the hop to Logos; ``stt_s`` the hop
alone, when Logos's own speech to text heard it.
"""
from __future__ import annotations

import json
import math
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from gateway.auth import rbac

logger = logging.getLogger(__name__)

FILE = "voice-timings.jsonl"
KEEP_S = 7 * 86400
MAX_ROWS = 5000                   # far more than a week of talking to a speaker
PATHS = ("model", "quick", "timer", "basic", "refused", "down", "off")
STAGES = ("wake_s", "stt_s", "speech_s", "first_s", "answer_s")
BUCKETS = (0.5, 1, 2, 3, 4, 6, 8, 10, 15, 20, 30, 45, 60)
_NUM = (int, float)


def home(env: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if env is None else env
    return Path(env.get("LOGOS_HOME") or str(Path(env.get("HOME") or Path.home()) / ".logos"))


def clean(row: Mapping[str, Any]) -> Dict[str, Any]:
    """Only the known keys, numbers rounded; nothing else can get in (never words)."""
    out: Dict[str, Any] = {"at": round(float(row.get("at") or time.time()), 1),
                           "path": str(row.get("path")) if row.get("path") in PATHS else "model",
                           "agent": str(row.get("agent") or "")[:32],
                           "thinking": bool(row.get("thinking")), "stream": bool(row.get("stream")),
                           "filler": bool(row.get("filler")),
                           "outcome": str(row.get("outcome") or "ok")[:16]}
    if row.get("retried"):
        out["retried"] = True          # asked once more, with thinking (gateway/claim_guard.py retry_for)
    if row.get("short"):
        out["short"] = True            # the short prompt and the speaker's tools only (voice_converse.short_mode)
    if row.get("handed_over"):
        out["handed_over"] = True      # short at first, then again with every tool (voice_converse.NEED_MORE)
    v = row.get("second_s")
    if isinstance(v, _NUM) and not isinstance(v, bool) and 0 <= v < 3600:
        out["second_s"] = round(float(v), 2)   # 7 Dec: the firm second try's seconds (gateway/misheard.py)
    for k in STAGES:
        v = row.get(k)
        if isinstance(v, _NUM) and not isinstance(v, bool) and 0 <= v < 3600:
            out[k] = round(float(v), 2)
    return out


def pct(values: List[float], p: float) -> Optional[float]:
    """The p-th percentile (0-100), nearest rank; None for no values."""
    if not values:
        return None
    s = sorted(values)
    k = max(0, min(len(s) - 1, math.ceil(p / 100 * len(s)) - 1))
    return round(s[k], 2)


class Timings:
    """The last week's turn times: in memory, and appended to a file so a restart keeps them.

    The keeping itself (rows with an ``at``, cleaned on the way in, cut back by age and count, an owner-only
    file) is shared with what happened to each request (gateway/request_record.py, 7 Dec), which sets its own
    ``keep_s``, ``max_rows``, ``clean`` and ``what``."""

    keep_s = KEEP_S
    max_rows = MAX_ROWS
    clean = staticmethod(clean)
    what = "voice timings"

    def __init__(self, path: Optional[Path] = None, clock=time.time) -> None:
        self.path = path
        self.clock = clock
        self.rows: List[Dict[str, Any]] = []
        self._lock = threading.Lock()
        self._writes = 0
        if path is not None:
            self._load()

    def _load(self) -> None:
        try:
            lines = self.path.read_text().splitlines()
        except OSError:
            return
        cut = self.clock() - self.keep_s
        for line in lines[-self.max_rows:]:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and float(row.get("at") or 0) >= cut:
                self.rows.append(self.clean(row))

    def add(self, row: Mapping[str, Any]) -> Dict[str, Any]:
        rec = self.clean({"at": self.clock(), **dict(row)})
        with self._lock:
            cut = self.clock() - self.keep_s
            self.rows = [r for r in self.rows if r["at"] >= cut][-(self.max_rows - 1):] + [rec]
            self._writes += 1
            if self.path is not None:
                try:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    if self._writes % 200 == 0:          # now and then, the file is cut back to the week
                        tmp = self.path.with_suffix(".tmp")
                        tmp.write_text("".join(json.dumps(r) + "\n" for r in self.rows))
                        os.replace(tmp, self.path)
                    else:
                        with open(self.path, "a") as f:
                            f.write(json.dumps(rec) + "\n")
                    os.chmod(self.path, 0o600)
                except OSError as e:
                    logger.info("%s: not kept (%s)", self.what, type(e).__name__)
        return rec

    def recent(self, days: float = 7) -> List[Dict[str, Any]]:
        cut = self.clock() - days * 86400
        with self._lock:
            return [r for r in self.rows if r["at"] >= cut]

    def summary(self, days: float = 7) -> Dict[str, Any]:
        """Per path (and the model's split by thinking): turns, p50/p90 of each stage; and per day the model's
        median time to the first words and to the answer, for a small chart."""
        rows = self.recent(days)
        groups: Dict[str, List[dict]] = {}
        for r in rows:
            groups.setdefault(r["path"], []).append(r)
            if r["path"] == "model":
                groups.setdefault("model_thinking" if r["thinking"] else "model_quick", []).append(r)
        out: Dict[str, Any] = {"days": days, "turns": len(rows), "paths": {}}
        for key, rs in groups.items():
            stats: Dict[str, Any] = {"turns": len(rs), "fillers": sum(1 for r in rs if r["filler"])}
            for k in STAGES:
                vals = [r[k] for r in rs if k in r]
                if vals:
                    stats[k] = {"p50": pct(vals, 50), "p90": pct(vals, 90), "n": len(vals)}
            out["paths"][key] = stats
        by_day: Dict[str, List[dict]] = {}
        for r in rows:
            if r["path"] == "model":
                by_day.setdefault(time.strftime("%Y-%m-%d", time.localtime(r["at"])), []).append(r)
        out["daily"] = [{"day": d, "turns": len(rs),
                         "first_p50": pct([r["first_s"] for r in rs if "first_s" in r], 50),
                         "answer_p50": pct([r["answer_s"] for r in rs if "answer_s" in r], 50)}
                        for d, rs in sorted(by_day.items())]
        return out

    def render(self) -> str:
        """``logos_voice_e2e_seconds`` (histogram of the last week, by path, stage and thinking)."""
        from gateway.metrics import esc
        rows = self.recent()
        if not rows:
            return ""
        series: Dict[tuple, List[float]] = {}
        for r in rows:
            for k in STAGES:
                if k in r:
                    series.setdefault((r["path"], k[:-2], "yes" if r["thinking"] else "no"), []).append(r[k])
        out = ["# HELP logos_voice_e2e_seconds House speaker turns over the last 7 days, by stage: wake (wake word to "
               "Logos), stt (speech to text done to Logos), speech (length of the question), first (Logos to its "
               "first words back), answer (Logos to the whole answer).",
               "# TYPE logos_voice_e2e_seconds histogram"]
        for (path, stage, think), vals in sorted(series.items()):
            lab = f'path="{esc(path)}",stage="{stage}",thinking="{think}"'
            for b in BUCKETS:
                out.append(f'logos_voice_e2e_seconds_bucket{{{lab},le="{b}"}} {sum(1 for v in vals if v <= b)}')
            out.append(f'logos_voice_e2e_seconds_bucket{{{lab},le="+Inf"}} {len(vals)}')
            out.append(f"logos_voice_e2e_seconds_sum{{{lab}}} {sum(vals):.3f}")
            out.append(f"logos_voice_e2e_seconds_count{{{lab}}} {len(vals)}")
        return "\n".join(out) + "\n"


def log_line(rec: Mapping[str, Any]) -> str:
    """The turn's times for the log: numbers only."""
    parts = [f"{rec['path']}", "thinking" if rec.get("thinking") else "no thinking"]
    if rec.get("retried"):
        parts.append("asked once more")
    if rec.get("short"):
        parts.append("short prompt")
    if rec.get("handed_over"):
        parts.append("handed to the full prompt")
    if rec.get("second_s") is not None:
        parts.append(f"firm second try {rec['second_s']:.1f}s")
    for k, word in (("wake_s", "wake→Logos"), ("stt_s", "stt→Logos"), ("first_s", "first words"),
                    ("answer_s", "answer")):
        if k in rec:
            parts.append(f"{word} {rec[k]:.1f}s")
    if rec.get("filler"):
        parts.append("filler said")
    return ", ".join(parts)


@rbac.require_admin("voice_timings", body=None)
async def handle_timings(request: Any) -> Any:
    """GET /api/v2/voice/timings?days=7 — the summary, for whoever manages Logos (numbers only)."""
    from aiohttp import web
    try:
        days = max(1.0, min(7.0, float(request.query.get("days") or 7)))
    except ValueError:
        days = 7.0
    t: Optional[Timings] = request.app.get("voice_timings")
    return web.json_response(t.summary(days) if t is not None else {"days": days, "turns": 0, "paths": {}, "daily": []})


def register(app: Any, path: Optional[Path] = None) -> None:
    app["voice_timings"] = Timings(path if path is not None else home() / FILE)
    app.router.add_get("/api/v2/voice/timings", handle_timings)


def stages(received_at: float, first_at: Optional[float], done_at: float, wake_at: Optional[float] = None,
           heard: Optional[Mapping[str, Any]] = None) -> Dict[str, float]:
    """The stage durations from wall-clock times (seconds since the epoch). ``heard``: Logos's speech to text row
    for these words (its ``at`` and ``speech``), when it heard them."""
    out: Dict[str, float] = {"answer_s": max(0.0, done_at - received_at),
                             "first_s": max(0.0, (first_at if first_at is not None else done_at) - received_at)}
    if wake_at and 0 <= received_at - wake_at < 120:
        out["wake_s"] = received_at - wake_at
    if heard:
        at, sp = heard.get("at"), heard.get("speech")
        if isinstance(at, _NUM) and 0 <= received_at - at < 60:
            out["stt_s"] = received_at - float(at)
        if isinstance(sp, _NUM) and 0 < sp < 120:
            out["speech_s"] = float(sp)
    return out

