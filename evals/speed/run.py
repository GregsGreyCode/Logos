"""Speed eval: how fast the model reads a prompt and writes its answer, in tokens/second.

Three fixed prompts: a short question, a ~4k-token context and a ~16k-token context (a made-up
household log, the same every time). Each is sent once per run, straight to the model server
(the bench agent's `model.base_url`, llama-swap since 28 Nov), streamed, with the prompt cache off.

Where the numbers come from, best first (each row says which, in `source`):

  metrics   llama-server's own counters (`/upstream/<model>/metrics` through llama-swap; needs
            `--metrics` in the model's cmd, docs/llama-swap.md), read before and after the request.
            Only used when the tokens written match the reply's own count: another request at the
            same time (a live agent) would mix into the counters.
  timings   the `timings` llama-server adds to its answer (prompt_per_second, predicted_per_second).
  clock     measured here: prompt tokens / time to the first token, then the rest / the time after it.

It calls a model, so it is NOT run by the unit tests (tests/unit/test_eval_review.py checks the
parsing with made-up answers). Run it when the AI computer is free:

  scripts/logos-eval --only speed [--model <id>]
  python evals/speed/run.py --base-url http://<host>:8080/v1 --model <id>
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lib"))
import review  # noqa: E402

#: name -> roughly how many prompt tokens (the reply's usage says exactly how many)
PROMPTS = {"short": 0, "4k": 4_000, "16k": 16_000}
MAX_TOKENS = 400
QUESTION = ("Summarise this household log in about 150 words: what happens every week, and anything "
            "unusual. Plain prose, no lists.")
_ROOMS = ["kitchen", "hall", "garden", "bathroom", "spare room", "garage", "landing", "loft"]
_JOBS = ["bins out", "boiler checked", "plants watered", "post collected", "filter changed", "shopping delivered",
         "window cleaner came", "parcel left with a neighbour", "smoke alarm tested", "gutter cleared"]


def filler(tokens: int) -> str:
    """A made-up household log of about ``tokens`` tokens (about 4 characters each), the same every call."""
    rnd = random.Random(42)
    lines, size, day = [], 0, 0
    while size < tokens * 4:
        day += 1
        line = (f"Day {day}: {rnd.choice(_JOBS)} at {rnd.randint(6, 21):02d}:{rnd.choice(['00', '15', '30', '45'])}; "
                f"{rnd.choice(_ROOMS)} {rnd.choice(['tidied', 'aired', 'checked', 'left as it was'])}; "
                f"meter reading {rnd.randint(10000, 99999)}.")
        lines.append(line)
        size += len(line) + 1
    return "\n".join(lines)


def prompt_text(name: str, nonce: str) -> str:
    """The prompt for ``name``. ``nonce`` goes first, so no earlier request's cache can be reused."""
    if not PROMPTS[name]:
        return f"[{nonce}] In two sentences: why do people keep a household log?"
    return f"[{nonce}] Household log:\n{filler(PROMPTS[name])}\n\n{QUESTION}"


def read_stream(events: Iterable[Tuple[float, Dict[str, Any]]], t0: float) -> Dict[str, Any]:
    """Figures from a streamed answer: ``events`` are (seconds on the clock, parsed SSE chunk).
    Returns usage, llama-server's timings (when sent), and the clock's own reading and writing speed."""
    first = last = None
    usage: Dict[str, Any] = {}
    timings: Dict[str, Any] = {}
    pieces = 0
    for t, chunk in events:
        if chunk.get("usage"):
            usage = chunk["usage"]
        if chunk.get("timings"):
            timings = chunk["timings"]
        for ch in chunk.get("choices") or []:
            d = ch.get("delta") or {}
            if d.get("content") or d.get("reasoning_content") or d.get("reasoning"):
                pieces += 1
                first = t if first is None else first
                last = t
    out: Dict[str, Any] = {"usage": usage, "timings": timings, "secs": round((last or t0) - t0, 2)}
    pt, ct = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or pieces)
    if first is not None and first > t0 and pt:
        out["clock_read_tps"] = round(pt / (first - t0), 1)
    if first is not None and last is not None and last > first and ct > 1:
        out["clock_write_tps"] = round((ct - 1) / (last - first), 1)
    return out


def pick(seen: Dict[str, Any], metrics: Optional[Dict[str, float]]) -> Dict[str, Any]:
    """One row's figures from what was seen: metrics, then timings, then the clock (see the docstring)."""
    usage, tm = seen.get("usage") or {}, seen.get("timings") or {}
    pt, ct = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
    row = {"prompt_tokens": pt or int(tm.get("prompt_n") or 0), "completion_tokens": ct or int(tm.get("predicted_n") or 0),
           "secs": seen.get("secs")}
    if metrics and (not ct or abs(metrics["completion_tokens"] - ct) <= 2):
        return {**row, "read_tps": metrics["read_tps"], "write_tps": metrics["write_tps"], "source": "metrics"}
    if tm.get("prompt_per_second") and tm.get("predicted_per_second"):
        return {**row, "read_tps": round(float(tm["prompt_per_second"]), 1),
                "write_tps": round(float(tm["predicted_per_second"]), 1), "source": "timings"}
    if seen.get("clock_write_tps"):
        return {**row, "read_tps": seen.get("clock_read_tps"), "write_tps": seen["clock_write_tps"], "source": "clock"}
    return {**row, "error": "no speed figures in the answer"}


# ── the network side ───────────────────────────────────────────────────────────────────────────

def _sse(resp) -> Iterable[Tuple[float, Dict[str, Any]]]:
    for raw in resp:
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        try:
            yield time.time(), json.loads(data)
        except ValueError:
            continue


def _get(url: str, timeout: float = 5) -> str:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def server_metrics(root: str, model: str) -> Optional[Dict[str, float]]:
    """llama-server's counters through llama-swap, or None (no llama-swap, or no --metrics)."""
    try:
        found = review.parse_metrics(_get(f"{root}/upstream/{model}/metrics"))
    except Exception:
        return None
    return found if review.PROMPT_TOKENS in found else None


def ask(base_url: str, model: str, text: str, max_tokens: int, api_key: str = "", timeout: int = 900) -> Dict[str, Any]:
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": text}], "max_tokens": max_tokens,
                       "temperature": 0, "stream": True, "stream_options": {"include_usage": True},
                       "cache_prompt": False}).encode()
    req = urllib.request.Request(base_url.rstrip("/") + "/chat/completions", data=body, headers={
        "Content-Type": "application/json", **({"Authorization": f"Bearer {api_key}"} if api_key else {})})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return read_stream(_sse(resp), t0)


def run(base_url: str, model: str, api_key: str = "", say: Callable[[str], None] = lambda s: None) -> List[Dict[str, Any]]:
    """One pass over the prompts. A warm-up first, so a model still loading is not timed."""
    root = base_url.rstrip("/").removesuffix("/v1")
    ask(base_url, model, "Say OK.", 4, api_key)
    rows = []
    for name in PROMPTS:
        nonce = f"{time.time():.6f}"
        try:
            before = server_metrics(root, model)
            seen = ask(base_url, model, prompt_text(name, nonce), MAX_TOKENS, api_key)
            after = server_metrics(root, model)
            row = pick(seen, review.metrics_speed(before, after) if before and after else None)
        except Exception as e:
            row = {"error": f"{type(e).__name__}: {e}"[:160]}
        rows.append({"prompt": name, **row})
        say(f"  {name}: " + (row.get("error") or f"{row['prompt_tokens']} tokens read at {row['read_tps']} t/s, "
                             f"{row['completion_tokens']} written at {row['write_tps']} t/s ({row['source']})"))
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", required=True, help="an OpenAI-compatible server, e.g. http://<host>:8080/v1")
    ap.add_argument("--model", required=True)
    ap.add_argument("--api-key", default="")
    ap.add_argument("--runs", type=int, default=1)
    args = ap.parse_args()
    runs = []
    for i in range(args.runs):
        print(f"run {i + 1}/{args.runs}", flush=True)
        runs.append(run(args.base_url, args.model, args.api_key, say=lambda s: print(s, flush=True)))
    for name, s in review.speed_summary(runs).items():
        print(f"{name}: read {s['read_tps']} t/s, write {s['write_tps']} t/s  ({s['prompt_tokens']} prompt tokens)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
