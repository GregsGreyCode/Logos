"""The local model server (llama-swap, or LM Studio) for the dashboard's "Local model" section.

Every model server an agent definition points at is shown on its own (a new PC or an
always-on box appears as soon as an agent uses it). Each server's GPU (a name and its memory) is
told to Logos on the page and kept in ``~/.config/logos/model-servers.json``; the checks and the
recommended app settings follow from it, so a new GPU needs no code change.

What is loaded and with which settings, next to what the agents ask for; plain warnings when
they disagree; how the model guard's queue is doing and how fast replies have been; and the two
changes the dashboard may make (reload the agents' model with Logos's window, unload a model
no agent uses). Stdlib only; ``http`` is ``Runner.http`` from :mod:`gateway.agent_runtime`.

On LM Studio (llama-swap takes its settings from its own config.yaml), the API cannot set or show everything: GPU offload, forcing MoE experts onto the CPU and
KV cache quantisation are set in the LM Studio app, and it reports no memory use. The page
says so and names the recommended values instead.
"""
from __future__ import annotations

import json
import os
import re
import statistics
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from gateway import local_models

JSON = {"Content-Type": "application/json"}
SETTINGS_FILE = "model-servers.json"    # in ~/.config/logos: {"host:port": {"gpu": "...", "vram_gb": 16}}


def config_dir(env: Mapping[str, str]) -> Path:
    base = env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME", str(Path.home())), ".config")
    return Path(base) / "logos"


def server_key(base: str) -> str:
    """'http://192.0.2.17:1234' -> '192.0.2.17:1234', how servers are named on the page."""
    return base.split("//", 1)[-1].rstrip("/")


def hardware(env: Mapping[str, str]) -> Dict[str, dict]:
    """What Logos has been told about each server's GPU: {"host:port": {"gpu", "vram_gb"}}."""
    try:
        data = json.loads((config_dir(env) / SETTINGS_FILE).read_text())
        return {str(k): v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def set_hardware(env: Mapping[str, str], server: str, gpu: str, vram_gb: float) -> dict:
    """Remember one server's GPU. ``vram_gb`` 0 forgets it."""
    gpu = " ".join(str(gpu or "").split())[:80]
    vram = float(vram_gb or 0)
    if not 0 <= vram <= 1024:
        raise ValueError("GPU memory is a number of GB, 0 to 1024")
    data = hardware(env)
    if vram:
        data[server] = {"gpu": gpu, "vram_gb": vram}
    else:
        data.pop(server, None)
    path = config_dir(env) / SETTINGS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    return data.get(server, {})


def advice(m: Optional[dict], vram: float) -> List[dict]:
    """The settings only the LM Studio app can change, for this model on this GPU."""
    fits = bool(vram and m and m["size_gb"] and m["size_gb"] * 1.15 <= vram)   # room for the window
    unknown = not vram or not m
    moe = bool(m and m["moe"])
    if unknown:
        offload = ("Max", "Tell Logos this PC's GPU memory for advice on this model.")
        experts = ("On for a mixture-of-experts model bigger than the GPU", "Keeps the experts in RAM and "
                   "the always-used layers on the GPU.")
    elif fits:
        offload = ("Max", f"The model ({m['size_gb']} GB) fits in the GPU's {vram:g} GB: all of it on the GPU.")
        experts = ("Off", "It fits on the GPU, so nothing needs to go to RAM.")
    else:
        offload = ("Max", f"The model ({m['size_gb']} GB) is bigger than the GPU's {vram:g} GB: as much as "
                          "fits goes on the GPU, the rest runs from RAM.")
        experts = (("On", "The experts sit in RAM and the always-used layers stay on the GPU: the fast way "
                          "to run a model this size on this GPU.") if moe else
                   ("(not a mixture-of-experts model)", "Part of the model runs from RAM, which is slow. "
                                                         "A smaller quantisation would fit."))
    rows = [{"setting": "GPU offload", "value": offload[0], "why": offload[1]}]
    if moe or unknown:
        rows.append({"setting": "Force model expert weights onto CPU", "value": experts[0], "why": experts[1]})
    rows += [
        {"setting": "K Cache / V Cache quantization", "value": "Q8_0",
         "why": "Halves the memory of the conversation window with no visible loss."},
        {"setting": "Flash attention", "value": "On", "why": "Less memory and faster."},
        {"setting": "Context length", "value": "Leave to Logos", "why": "Logos loads the window the agents need."},
        {"setting": "Keep model in memory", "value": "On", "why": "Stops the model being pushed out of memory."},
    ]
    return rows


def wanted(definitions: Mapping[str, Mapping[str, Any]]) -> Dict[str, Dict[str, dict]]:
    """``{server: {model: {"agents": [...], "uses": largest context_length, "load": load window}}}``."""
    out: Dict[str, Dict[str, dict]] = {}
    for name, d in sorted(definitions.items()):
        model = d.get("model") or {}
        base = local_models.server(model)
        if not base or not model.get("default"):
            continue
        w = out.setdefault(base, {}).setdefault(str(model["default"]), {"agents": [], "uses": 0, "load": 0})
        w["agents"].append(name)
        w["uses"] = max(w["uses"], int(model.get("context_length") or 0))
        w["load"] = max(w["load"], local_models.load_window(model))
    return out


def models(http: Callable[..., bytes], base: str) -> List[dict]:
    """LM Studio's own list (GET /api/v1/models): every downloaded model and its loaded instances
    (llama-swap's answers in the same shape, see local_models.listing_v1)."""
    return local_models.listing_v1(http, base)


def describe(m: dict) -> dict:
    q = m.get("quantization") or {}
    return {"key": str(m.get("key") or ""), "name": str(m.get("display_name") or m.get("key") or ""),
            "quantization": str(q.get("name") or ""), "size_gb": round((m.get("size_bytes") or 0) / 1e9, 1),
            "params": str(m.get("params_string") or ""), "max_context": int(m.get("max_context_length") or 0),
            # Mixture of experts: LM Studio reports experts for a loaded one; names say "35B-A3B".
            "moe": bool(re.search(r"\ba\d+(\.\d+)?b\b", str(m.get("key") or "").lower()))
                   or any((i.get("config") or {}).get("num_experts") for i in (m.get("loaded_instances") or [])),
            "server": str(m.get("server") or local_models.LM_STUDIO),
            "instances": [{"id": str(i.get("id") or ""), **{k: (i.get("config") or {}).get(k) for k in (
                "context_length", "parallel", "flash_attention", "offload_kv_cache_to_gpu", "num_experts",
                "eval_batch_size", "kv_cache_type", "n_cpu_moe")}} for i in (m.get("loaded_instances") or [])]}


def slots_warning(slots: int, swap: bool) -> str:
    """The model server still splits its window between several slots, though the guard runs one reply at a time."""
    if swap:
        return (f"The model PC still runs {slots} slots: set --parallel 1 in config.yaml and Restart the model, "
                "so the window isn't split. Logos runs one reply at a time either way.")
    return (f"LM Studio still runs {slots} parallel requests: set it to 1 in the model's load settings and "
            "reload, so the window isn't split. Logos runs one reply at a time either way.")


def contexts(definitions: Mapping[str, Mapping[str, Any]], model: str, window: int, slots: int,
             applied: Mapping[str, Any], fixed: Callable[[str], bool]) -> List[dict]:
    """The context each agent on ``model`` gets with this window and these slots
    (``local_models.auto_context``), next to the one it runs with now (``applied``: the
    ``agent <name>`` entries of ~/.logos/model-windows.json, written when it was last started).
    ``fixed(name)``: a size picked in Agents › Settings. ``restart``: it runs with a different number
    until it is started again (``scripts/logos-agent up <name>``)."""
    out = []
    for name, d in sorted(definitions.items()):
        m = d.get("model") or {}
        if str(m.get("default") or "") != model or not local_models.server(m):
            continue
        own = m.get("context_auto") is False or fixed(name)
        gets = int(m.get("context_length") or 0) if own else (local_models.auto_context(window, slots)
                                                              or int(m.get("context_length") or 0))
        runs = int(applied.get(f"agent {name}") or 0)
        out.append({"agent": name, "gets": gets, "runs": runs, "fixed": bool(own),
                    "restart": bool(runs and runs != gets and not own)})
    return out


def checks(want: Mapping[str, dict], listed: List[dict], vram: float = 0.0, swap: bool = False) -> List[dict]:
    """Plain warnings ("warn") and notes ("ok", "info") for what is loaded against what is wanted. ``swap``: the
    server is llama-swap, whose settings are in its config.yaml (4 Dec: the hint named LM Studio there too)."""
    out: List[dict] = []
    by_key = {m["key"]: m for m in listed}
    loaded = [m for m in listed if m["instances"]]
    for model, w in sorted(want.items()):
        who = ", ".join(w["agents"])
        m = by_key.get(model)
        if m is None:
            out.append({"level": "warn", "text": f"{model} (used by {who}) is not on the model server."})
            continue
        if not m["instances"]:
            out.append({"level": "info", "text": f"{model} is not loaded. The first message loads it with a "
                                                 f"{w['load']:,}-token window, which takes a minute."})
            continue
        if len(m["instances"]) > 1:
            out.append({"level": "warn", "text": f"{model} is loaded {len(m['instances'])} times: each copy uses "
                                                 "its own memory. Unload the extra ones."})
        inst = m["instances"][0]
        ctx, slots = int(inst.get("context_length") or 0), int(inst.get("parallel") or 1)
        if ctx < w["uses"]:
            out.append({"level": "warn", "text": f"{model} is loaded with a {ctx:,}-token window, smaller than the "
                                                 f"{w['uses']:,} the agents use. Long conversations will fail: "
                                                 "reload it with Logos's settings."})
        elif ctx < w["load"]:
            out.append({"level": "info", "text": f"Loaded with {ctx:,} tokens; Logos would load {w['load']:,}."})
        else:
            out.append({"level": "ok", "text": f"{model}: {ctx:,}-token window, enough for the agents' "
                                               f"{w['uses']:,} plus room for the reply."})
        if slots > 1 and ctx:
            out.append({"level": "warn", "text": slots_warning(slots, swap)})
        elif ctx:
            out.append({"level": "ok", "text": "One slot: one reply at a time, each with the whole window."})
        if inst.get("flash_attention") is False:
            out.append({"level": "warn", "text": "Flash attention is off. Turn it on: it saves memory and is faster."})
        if inst.get("offload_kv_cache_to_gpu") is False:
            out.append({"level": "warn", "text": "The KV cache is kept in RAM, which slows every reply. "
                                                 "Turn on \"Offload KV cache to GPU memory\"."})
        if vram and m["size_gb"] and m["size_gb"] * 1.15 <= vram:
            out.append({"level": "ok", "text": f"The model ({m['size_gb']} GB) fits in the GPU's {vram:g} GB with "
                                               "room for the window: all of it can run on the GPU."})
        elif vram and m["size_gb"] > vram:
            out.append({"level": "info", "text": (
                f"The model file ({m['size_gb']} GB) is larger than the GPU's {vram:g} GB, so part of it runs "
                "from RAM. " + ("Expected for this mixture-of-experts model: keep the experts on the CPU "
                                "and everything else on the GPU (" + ("in config.yaml on that PC" if swap else "LM Studio app settings below")
                                + ")." if m["moe"]
                                else "Replies will be slow; a smaller quantisation would fit."))})
    for m in loaded:
        if m["key"] not in want:
            out.append({"level": "warn", "text": f"{m['key']} is loaded but no agent uses it: it takes GPU "
                                                 "memory from the agents' model. Unload it."})
    return out


def queue(http: Callable[..., bytes], guard_url: str) -> Optional[dict]:
    """The model guard's queue (``/guard/health``), or None when it cannot be read."""
    try:
        return (json.loads(http(guard_url, timeout=3)) or {}).get("queue")
    except Exception:
        return None


QUEUE_RECENT = 12
_KINDS = ("speaker", "person", "scheduled", "sub", "test")   # sub: a sub-agent's request (docs/subagents.md); test: the model test's


def queue_now(http: Callable[..., bytes], guard_url: str, names: bool = False, stop: bool = False,
              tools: bool = False, debug: bool = False) -> Optional[dict]:
    """What has the model now, who waits for it and what held it lately (8 Dec, from the guard's ``/guard/health``),
    or None when the guard cannot be read. ``names``: with each agent's name (for whoever manages Logos; other
    people see the kind of work only). ``stop``: with each request's id, for :func:`queue_stop` (whoever manages
    the models). ``tools``: with ``{agent: tool name}``, the tool each agent's turn in progress last called (for
    one agent's own view only: gateway/dashboard_api.py ``queue_of_agent``). ``debug``: with what :func:`debug_of`
    cuts down to one agent (the chat's "Debug details", also that agent's own view only). Numbers and names, never
    what was said."""
    try:
        h = json.loads(http(guard_url, timeout=3)) or {}
    except Exception:
        return None
    q = h.get("queue") if isinstance(h.get("queue"), dict) else {}

    def row(r: Mapping[str, Any], keys: tuple) -> dict:
        out = {k: r.get(k) for k in keys if r.get(k) is not None}
        out["who"] = r.get("who") if r.get("who") in _KINDS else "person"
        if names and r.get("agent"):
            out["agent"] = str(r["agent"])[:60]
        if isinstance(r.get("id"), int):
            out["key"] = r["id"]                 # the same request from the line to done: the page moves it along
            if stop and "ended" not in r:
                out["id"] = r["id"]
        return out

    rows = lambda v: [r for r in (v or []) if isinstance(r, dict)]
    return {"off": bool(h.get("model_server_off")), "one_at_a_time": int(q.get("slots") or 0) == 1,
            # a guard from before 8 Dec says only what is streaming ("live"): shown as it is, with no phase
            "running": [row(r, ("seconds", "phase", "est_tokens", "waited_s"))
                        for r in rows(h.get("doing") if "doing" in h else h.get("live"))],
            "waiting": [row(r, ("seconds", "est_tokens")) for r in rows(q.get("line"))],
            # newest first: what each took, how long of that the model read the prompt, and how long it had waited
            "recent": [row(r, ("ended", "seconds", "first_s", "waited_s", "prompt_tokens", "completion_tokens", "status"))
                       for r in reversed(rows(h.get("recent")))][:QUEUE_RECENT],
            "names": bool(names), "can_stop": bool(stop),
            **({"tools": {str(a)[:60]: str(t)[:80] for a, t in h["tools"].items() if isinstance(t, str)}}
               if tools and isinstance(h.get("tools"), dict) else {}),
            **({"debug": {"window": int(q.get("window") or 0), "rows": rows(h.get("recent")),
                          "tools": h.get("tools") if isinstance(h.get("tools"), dict) else {},
                          "turns": h.get("turns") if isinstance(h.get("turns"), dict) else {}}} if debug else {})}


# ── the chat's "Debug details" (10 Dec) ─────────────────────────────────────────────────────
# What the guard already knows of one agent's requests, for the person looking at that agent's chat: no setting of
# the agent changes and the model is asked nothing more. Counts, sizes, times and tool names: never what was said.
DEBUG_TURNS = 20
_NUM = (int, float)


def turn_summaries(rows: list) -> list:
    """One agent's finished requests (the guard's ``recent`` rows, oldest first) as its finished turns, newest
    first: ``{"started", "ended", "seconds", "requests", "prompt_tokens", "completion_tokens", "tok_s", "tools"}``.
    Only a turn the guard holds whole: its requests numbered 1 to the last with none missing (the guard keeps a
    day and 40 requests among all agents), and its last reply asking for no further tool. Anything else is left
    out rather than guessed. ``seconds``: from the turn's first request reaching the guard to its last one ending
    (waiting, tools and all). The token counts are sums over its requests, present only when the model server
    reported them for every one. ``tok_s``: tokens written per second of writing (after each prompt was read)."""
    by_turn: dict = {}
    for r in rows:
        if isinstance(r, dict) and isinstance(r.get("turn"), _NUM) and isinstance(r.get("ended"), _NUM):
            by_turn.setdefault(r["turn"], []).append(r)
    out = []
    for started, got in by_turn.items():
        steps = sorted((r for r in got if isinstance(r.get("step"), int)), key=lambda r: r["step"])
        if [r["step"] for r in steps] != list(range(1, len(steps) + 1)) or not steps or steps[-1].get("calls"):
            continue
        ended = max(r["ended"] for r in got)
        t = {"started": started, "ended": ended, "seconds": round(max(0.0, ended - started), 1), "requests": len(got)}
        for key in ("prompt_tokens", "completion_tokens"):
            if all(isinstance(r.get(key), int) for r in got):
                t[key] = sum(r[key] for r in got)
        wrote = [(r["completion_tokens"], r["seconds"] - r["first_s"]) for r in got
                 if isinstance(r.get("completion_tokens"), int) and isinstance(r.get("seconds"), _NUM) and isinstance(r.get("first_s"), _NUM)]
        took = sum(s for _n, s in wrote)
        if took >= 1 and sum(n for n, _s in wrote):
            t["tok_s"] = round(sum(n for n, _s in wrote) / took, 1)
        tools: dict = {}
        for r in steps:
            for name in r.get("tools_back") or []:
                if isinstance(name, str):
                    tools[name[:80]] = tools.get(name[:80], 0) + 1
        t["tools"] = [{"name": n, "n": c} for n, c in tools.items()]
        if any(r.get("status") not in (200, None) for r in got):
            t["status"] = str(next(r["status"] for r in reversed(got) if r.get("status") not in (200, None)))[:40]
        out.append(t)
    return sorted(out, key=lambda t: -t["started"])[:DEBUG_TURNS]


def debug_of(debug: Mapping[str, Any], names: set, running: list, waiting: list, ahead: int = 0) -> dict:
    """The guard's record cut down to the agent called one of ``names`` (``running`` and ``waiting``: its own rows
    of :func:`queue_now`). ``now``: its turn in progress — the request's kind, what it is at, how long, its
    estimated size against the model's window, its number in the turn, the tool last called (its name) and how
    many are ahead of it in the line; None when it has no turn in progress. ``turns``: :func:`turn_summaries`."""
    mine = [r for r in debug.get("rows") or [] if r.get("agent") in names]
    turn = next((t for a, t in sorted((debug.get("turns") or {}).items()) if a in names and isinstance(t, dict)), None)
    tool = next((str(t)[:80] for a, t in sorted((debug.get("tools") or {}).items()) if a in names and isinstance(t, str)), "")
    req = (running or waiting or [None])[0]
    now = None
    if req or tool:
        now = {"window": int(debug.get("window") or 0), "tool": tool,
               "requests": int(turn.get("requests") or 0) if turn else 0}
        if req:
            now.update({"who": req.get("who"), "seconds": req.get("seconds"), "est_tokens": req.get("est_tokens"),
                        "state": req.get("phase") or "running" if running else "waiting"})
            if running and req.get("waited_s") is not None:
                now["waited_s"] = req["waited_s"]
            if not running:
                now["ahead"] = int(ahead)
        else:
            now["state"] = "tool"
    return {"now": now, "turns": turn_summaries(mine)}


def queue_stop(http: Callable[..., bytes], guard_url: str, request_id: Any) -> bool:
    """Stop the running or waiting request with that id (the guard's ``POST /guard/cancel``): the model stops
    writing and the agent's turn ends with "Stopped.". False: it had already ended, or the guard did not answer."""
    try:
        url = guard_url.rsplit("/", 1)[0] + "/cancel"
        got = json.loads(http(url, data=json.dumps({"id": int(request_id)}).encode(),
                              headers={"Content-Type": "application/json"}, timeout=5))
        return bool(got.get("stopped"))
    except Exception:
        return False


def speed(log_lines: List[str]) -> dict:
    """Replies over the guard's log: counts, median seconds and tokens per second, alone and shared."""
    rows = []
    for line in log_lines:
        line = line.strip()
        if not line.startswith("{") or '"event": "chat"' not in line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("status") == 200 and r.get("seconds"):
            rows.append(r)

    def summary(sel: List[dict]) -> dict:
        tps = [r["completion_tokens"] / r["seconds"] for r in sel if r.get("completion_tokens")]
        return {"replies": len(sel),
                "median_seconds": round(statistics.median([r["seconds"] for r in sel]), 1) if sel else None,
                "median_tokens_per_s": round(statistics.median(tps), 1) if tps else None}

    waited = [r.get("waited_s") or 0 for r in rows]
    return {"alone": summary([r for r in rows if not r.get("alongside")]),
            "shared": summary([r for r in rows if r.get("alongside")]),
            "queued": sum(1 for w in waited if w >= 1), "longest_wait_s": max(waited) if waited else 0,
            "since": rows[0]["at"] if rows else None}


def reload(http: Callable[..., bytes], base: str, model: str, window: int) -> dict:
    """Unload every copy of ``model`` and load it once with ``window`` tokens. Returns LM Studio's config.
    On llama-swap the settings are its config file's: the model is restarted with them."""
    if local_models.kind(http, base) == local_models.LLAMA_SWAP:
        local_models.unload(http, base, model)
        local_models.ensure(http, base, model, 0)
        return {"server": local_models.LLAMA_SWAP, "note": "restarted with the settings in llama-swap's config.yaml"}
    for m in models(http, base):
        if m.get("key") == model:
            for inst in m.get("loaded_instances") or []:
                http(base + "/api/v1/models/unload", data=json.dumps({"instance_id": inst["id"]}).encode(),
                     headers=JSON, timeout=120)
    body = json.dumps({"model": model, "context_length": int(window), "flash_attention": True,
                       "offload_kv_cache_to_gpu": True, "echo_load_config": True}).encode()
    return json.loads(http(base + "/api/v1/models/load", data=body, headers=JSON, timeout=600) or b"{}")


def unload(http: Callable[..., bytes], base: str, instance_id: str, keep: List[str]) -> None:
    """Unload one instance, never one of the agents' models (``keep``)."""
    if instance_id in keep or instance_id.split(":", 1)[0] in keep:
        raise ValueError("that model is in use by the agents")
    if local_models.kind(http, base) == local_models.LLAMA_SWAP:
        local_models.unload(http, base, instance_id)
        return
    http(base + "/api/v1/models/unload", data=json.dumps({"instance_id": instance_id}).encode(),
         headers=JSON, timeout=120)
