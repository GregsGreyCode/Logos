"""One agent's own use of the model, for its Activity page (20 Dec): how long its requests waited for the model, how
long before the first word came, how fast the model wrote, the tokens read and written, and how full its window got.

The Activity page's "Waiting for the AI" counted every agent's requests. These are this agent's alone, from the request
rows gateway/model_stats.py already keeps for the Models page (a row per request to the local model: when, whose, the
seconds waited and taken, the tokens; never any text), for the range shown and the one before it. The model test's and
the test agents' requests are left out, as on the Models page.

Stdlib only.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional

from gateway.model_series import _failed, _first, _tps
from gateway.model_stats import pct


def _norm(name: Any) -> str:
    return " ".join(str(name or "").split()).lower()


def _r(v: Optional[float], nd: int = 1) -> Optional[float]:
    return None if v is None else round(v, nd)


def period(rows: List[Mapping[str, Any]], window: int = 0) -> Dict[str, Any]:
    """The figures of one stretch of time. ``requests`` counts every request, answered or not; the times, the speed and
    the fill come from the answered ones. A figure nothing was measured for is None."""
    ok = [r for r in rows if "st" not in r]
    waits = [float(r["q"]) for r in ok if "q" in r]
    firsts = [x for x in map(_first, ok) if x is not None]
    speeds = [x for x in map(_tps, ok) if x is not None]
    fills = [100.0 * r["p"] / window for r in ok if "p" in r] if window > 0 else []
    return {"requests": len(rows), "failed": sum(1 for r in rows if _failed(r)),
            "wait": _r(sum(waits) / len(waits)) if waits else None, "wait_max": _r(max(waits)) if waits else None,
            "first_p50": _r(pct(firsts, 50)), "first_p90": _r(pct(firsts, 90)),
            "tps": _r(pct(speeds, 50)),
            "tok_in": sum(int(r.get("p") or 0) for r in ok), "tok_out": sum(int(r.get("c") or 0) for r in ok),
            "fill_p50": _r(pct(fills, 50), 0), "fill_max": _r(min(max(fills), 999.0), 0) if fills else None}


def of(data: Mapping[str, Any], names: Iterable[str], since: float, begin: float, now: float, window: int = 0) -> Dict[str, Any]:
    """``now``: from ``since`` to now; ``before``: from ``begin`` to ``since``, None when the rows do not reach back to
    ``begin`` (a comparison with half a period would mislead). ``names``: what the rows may call this agent (its own
    name and the one people know it by). ``window``: the tokens its window holds, 0 when not known (no fill then)."""
    wanted = {_norm(n) for n in names if n}
    every = [r for r in data.get("rows") or [] if isinstance(r, dict) and isinstance(r.get("t"), (int, float))]
    first = min((r["t"] for r in every), default=None)
    mine = [r for r in every if r.get("w") != "test" and _norm(r.get("a")) in wanted]
    return {"now": period([r for r in mine if since <= r["t"] <= now], window),
            "before": period([r for r in mine if begin <= r["t"] < since], window) if first is not None and first <= begin else None,
            "window": int(window) if window > 0 else None}


async def read(app: Any, runtime: Any, name: str, display: str, since: float, begin: float, now: float) -> Optional[Dict[str, Any]]:
    """The figures for the timeline's answer, None when Logos keeps no request rows here. Never fails."""
    import asyncio
    import logging
    from gateway import dashboard_api, model_series
    stats = app.get("model_stats")
    if stats is None:
        return None

    def work() -> Dict[str, Any]:
        window = 0
        try:
            definition = dashboard_api._local_definitions(runtime).get(name)
            if definition is not None:
                window = int(runtime.context_for(name, definition, ask=False) or 0)
        except Exception:
            window = 0
        return of(model_series._snapshot(stats), (name, display), since, begin, now, window)
    try:
        return await asyncio.to_thread(work)
    except Exception:
        logging.getLogger(__name__).exception("agent use: could not be read for %s", name)
        return None
