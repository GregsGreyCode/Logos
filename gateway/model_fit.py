"""Does a model fit this PC (11 Dec, the owner: "how would others with different setups choose correct models").

The PC's watcher says what the machine has (graphics cards and their memory, system memory, free disk, processor
threads: ``hardware`` below checks it); ``rate`` then says, for one model file, whether it fits. Nothing is measured
on the PC and no model is loaded to find out: it is sizes, and so an estimate (docs/model-pc-internals.md, "Does it fit").

    needed = model file + picture file + window + 1 GiB

    window = tokens of the window x what one token keeps (``kv``, numbers per token) x bits per number / 8
             bits: 16 for an f16 cache, 8.5 for q8_0, 4.5 for q4_0
             ``kv`` is layers x key/value heads x (key length + value length), read from the file's own header for
             the models on the shelf (gateway/model_pc.py CATALOGUE), and 65,536 for a file Logos has not read.
    1 GiB  = llama.cpp's working buffers, and what the screen itself keeps of the card.

    needed <= the largest card's memory                      "Fits the graphics card"
    needed <= that + the system memory that can be spared    "Fits, partly on the processor: slower"
      and the model is a mixture of experts (11 Dec)         "Fits the card, with experts in memory", and it
                                                             counts with what fits the card (``rate``)
    no card, needed <= the memory that can be spared         "Fits on the processor: slow"
    more                                                     "Too large"
    the PC has not said what it has                          "Not known yet" (or, when it runs models already,
                                                             how the file compares with the largest of them)

    memory that can be spared = system memory - the larger of 4 GiB and a fifth of it (11 Dec; a quarter before)

The first model of a newly linked PC (11 Dec, ``first_offer``): nothing is offered until the PC has said what it has;
then the entry of the shelf that fits it best; and when it has not said after FIRST_WAIT seconds, the smallest.

The window the household's agents need (11 Dec; ``window_need``, ``window_mark``): from the fixed prompt of their requests
(gateway/model_stats.py), the room a conversation needs, and when hermes summarises it.

Pure functions, no I/O: tests/unit/test_model_fit.py.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional

GIB = 2 ** 30
KV_BITS = {"f16": 16.0, "q8_0": 8.5, "q4_0": 4.5}
KV_PER_TOKEN = 65_536                  # numbers kept per token when the file's own figures are not known
OVERHEAD = GIB                         # working buffers, and the screen's share of the card

# What an agent's window must hold (11 Dec; docs/models-page.md "Fixed prompt size"). The fixed prompt (rules, memory,
# skills, tool descriptions) goes with every request; hermes summarises the conversation when a request passes its
# trigger. Constants from the agent image (hermes 0.23.1, agent/context_compressor.py): MINIMUM_CONTEXT_LENGTH and the
# small-window floor of 75%; ``COMPRESS_AT`` is the one Logos writes into every agent's config
# (gateway/agent_runtime.py COMPRESS_AT; a test pins them equal, this module being stdlib-only).
TURN_ROOM = 8_192           # one message, a tool result or two: the least a conversation needs before summarising
CONVERSATION_ROOM = 16_384  # several turns with tool results before older messages are summarised
REPLY_ROOM = 16_384         # = local_models.REPLY_RESERVE: the reply and its thinking (one slot)
SHARE = 0.75                # = local_models.AUTO_SHARE (several slots)
COMPRESS_AT = 0.8           # = agent_runtime.COMPRESS_AT: the share of the context at which an agent's chat is summarised
SUMMARY_FLOOR = 64_000      # hermes never summarises below this (MINIMUM_CONTEXT_LENGTH)
SMALL_WINDOW = 512_000      # hermes raises a threshold under 75% to 75% for a context below this
SMALL_PERCENT = 0.75
FLOOR_CAP = 0.85            # when the floor is what sets the trigger, hermes caps it at this share of the context


def _up(n: float) -> int:
    return -(-int(n) // 1024) * 1024


def summary_trigger(context: int, compress_at: float = COMPRESS_AT, least: int = SUMMARY_FLOOR) -> int:
    """The prompt size, in tokens, at which hermes summarises, for an agent whose context_length is ``context``
    (hermes ContextCompressor._compute_threshold_tokens, with no output reservation)."""
    context = int(context)
    pct = max(compress_at, SMALL_PERCENT) if 0 < context < SMALL_WINDOW else compress_at
    by_pct = int(context * pct)
    floored = max(by_pct, least)
    cap = int(context * FLOOR_CAP)
    if context > 0 and floored > by_pct and floored > cap:
        floored = max(by_pct, cap)
    if context > 0 and floored >= context:
        return max(1, min(cap, context - 1))
    return floored


def room_before_summary(context: int, fixed: int, compress_at: float = COMPRESS_AT, least: int = SUMMARY_FLOOR) -> int:
    """Tokens of conversation an agent can carry on top of its fixed prompt before hermes summarises it."""
    return max(0, summary_trigger(context, compress_at, least) - int(fixed))


def _context_for(fixed: int, room: int, compress_at: float, least: int) -> int:
    """The least context_length (whole 1,024s) that leaves ``room`` tokens of conversation before summarising."""
    need = int(fixed) + int(room)
    c = max(1024, _up(need))
    while room_before_summary(c, fixed, compress_at, least) < room and c < 4_194_304:
        c += 1024
    return c


def window_need(fixed: int, slots: int = 1, compress_at: float = COMPRESS_AT, least: int = SUMMARY_FLOOR) -> Dict[str, Any]:
    """What an agent whose fixed prompt is ``fixed`` tokens needs: {fixed, context_min, context_comfortable, window_min,
    window_comfortable, rules}. context_* is the agent's context_length (room for a turn, or several, before summarising);
    window_* the window the model is loaded with (the context and the reply's room, one slot; or its share, several)."""
    fixed = int(fixed or 0)
    if fixed <= 0:
        return {}
    cmin = max(_context_for(fixed, TURN_ROOM, compress_at, least), _up(least))     # hermes refuses a context under its minimum
    ccomf = max(cmin, _context_for(fixed, CONVERSATION_ROOM, compress_at, least))
    win = lambda c: _up(c + REPLY_ROOM if slots == 1 else c / SHARE)
    return {"fixed": fixed, "context_min": cmin, "context_comfortable": ccomf,
            "window_min": win(cmin), "window_comfortable": win(ccomf),
            "rules": {"turn": TURN_ROOM, "conversation": CONVERSATION_ROOM, "reply": REPLY_ROOM,
                      "compress_at": compress_at, "least": least}}


def window_mark(window: int, need: Optional[Mapping[str, Any]], key: str = "window") -> str:
    """"" when there is no figure; "small" below {key}_min; "tight" below {key}_comfortable; else "ok"."""
    lo, hi = (need or {}).get(f"{key}_min"), (need or {}).get(f"{key}_comfortable")
    if not lo or not isinstance(window, (int, float)) or not window:
        return ""
    return "small" if window < lo else "tight" if hi and window < hi else "ok"

DISK_RESERVE = 2 * GIB                 # what the watcher leaves free after a download
MAX_GPUS = 4

WORDS = {
    "gpu": "Fits the graphics card",
    "split": "Fits, partly on the processor: slower",
    "experts": "Fits the card, with experts in memory",
    "cpu": "Fits on the processor: slow",
    "large": "Too large",
    "unknown": "Not known yet",
    "like": "No larger than a model this PC runs now",
}
# How good a rating is, best first: what the shelf is sorted by.
ORDER = ("gpu", "split", "cpu", "like", "unknown", "larger", "large")

_NAME = re.compile(r"[^A-Za-z0-9 ._()+/@-]")


def _num(v: Any, low: int, high: int) -> Optional[int]:
    """A whole number within bounds, or None: what the PC says is shown, never trusted."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return None
    try:
        n = int(v)
    except (OverflowError, ValueError):
        return None
    return n if low <= n <= high else None


def hardware(raw: Any) -> Optional[Dict[str, Any]]:
    """What a watcher said the PC has, cut to bounded numbers (bytes) and short plain names. None when it said
    nothing of the kind. ``gpus``: at most 4, each {name, memory, free}; ``memory``: system memory; ``disk_free``:
    where the models are kept; ``threads``: of the processor. A figure out of bounds is None (not known)."""
    if not isinstance(raw, Mapping):
        return None
    gpus: List[Dict[str, Any]] = []
    for g in raw.get("gpus") if isinstance(raw.get("gpus"), list) else []:
        if not isinstance(g, Mapping):
            continue
        name = g.get("name") if isinstance(g.get("name"), str) else ""
        name = " ".join(_NAME.sub("", re.sub(r"\s", " ", name)).split())[:60]
        memory = _num(g.get("memory"), 64 * 2 ** 20, 2 ** 40)
        free = _num(g.get("free"), 0, 2 ** 40)
        if not name and memory is None:
            continue
        gpus.append({"name": name or "Graphics card", "memory": memory,
                     "free": free if memory is not None and free is not None and free <= memory else None})
        if len(gpus) >= MAX_GPUS:
            break
    return {"gpus": gpus, "memory": _num(raw.get("memory"), 256 * 2 ** 20, 2 ** 44),
            "disk_free": _num(raw.get("disk_free"), 0, 2 ** 50), "threads": _num(raw.get("threads"), 1, 4096)}


def card_memory(hw: Optional[Mapping[str, Any]]) -> Optional[int]:
    """The memory of the largest graphics card, 0 when the PC has none, None when that is not known."""
    if not hw:
        return None
    gpus = hw.get("gpus") or []
    known = [g["memory"] for g in gpus if isinstance(g.get("memory"), int)]
    if known:
        return max(known)
    return None if gpus else 0


def spare_memory(ram: Optional[int]) -> Optional[int]:
    """The system memory a model can have: all but the larger of 4 GiB and a fifth, for the system and programs
    (11 Dec, the owner: a model can use 75 to 80% of his PC's memory; it was a quarter kept back)."""
    if not ram:
        return None
    return max(0, ram - max(4 * GIB, ram // 5))


def window_bytes(window: int, kv_cache: str = "q8_0", kv: Optional[int] = None) -> int:
    return int(max(0, int(window or 0)) * int(kv or KV_PER_TOKEN) * KV_BITS.get(kv_cache, KV_BITS["q8_0"]) / 8)


def needed(size: int, picture: int = 0, window: int = 0, kv_cache: str = "q8_0", kv: Optional[int] = None) -> int:
    """The memory a model file takes once loaded with that window, estimated (the module's own words above)."""
    return int(size or 0) + int(picture or 0) + window_bytes(window, kv_cache, kv) + OVERHEAD


def rate(size: int, picture: int = 0, window: int = 0, hw: Optional[Mapping[str, Any]] = None, *, kv_cache: str = "q8_0",
         kv: Optional[int] = None, here: Iterable[int] = (), download: int = 0, experts: bool = False) -> Dict[str, Any]:
    """How a model file fits this PC: {code, words, needed} and ``no_room`` when ``download`` bytes do not fit on its
    disk. ``here``: the sizes of the model files the PC runs now, compared with when the PC has not said what it
    has (as before the PC reported its hardware).

    ``experts``: the model is a mixture of experts. One of those, with its experts kept in system memory and the
    rest on the card, runs close to its speed on the card alone (11 Dec, the owner's PC: a 35B of 21 GB on a 16 GB
    card and 64 GB of memory, 24 tokens a second), where a dense model split the same way crawls. So whenever it is
    rated "split" (the card and the memory that can be spared hold it between them) it is marked ``well``, said in
    words of its own (WORDS["experts"]) and sorted with what fits the card. Its ``code`` stays "split". Whether a
    file is a mixture of experts is known for the shelf and for the PC's own models (a setting for the experts,
    ``n_cpu_moe``); for a file found by searching it is not, and it is rated as a dense model."""
    need = needed(size, picture, window, kv_cache, kv)
    card, spare = card_memory(hw), spare_memory((hw or {}).get("memory"))
    code = "unknown"
    if card is not None and card > 0 and need <= card:
        code = "gpu"
    elif card is not None and spare is not None:
        code = ("split" if card else "cpu") if need <= card + spare else "large"
    out: Dict[str, Any] = {"code": code, "words": WORDS.get(code, ""), "needed": need}
    if experts and code == "split":
        out.update(well=True, words=WORDS["experts"])
    if code == "unknown":
        top = max([0, *[int(x or 0) for x in here]])
        if top and size <= top * 1.05:
            out.update(code="like", words=WORDS["like"])
        elif top:
            out.update(code="larger", words=f"{size / top:.1f}x the largest model this PC runs now: it may not fit")
    disk = (hw or {}).get("disk_free")
    if download and isinstance(disk, int) and disk < download + DISK_RESERVE:
        out["no_room"] = True
    return out


def rank(fit: Mapping[str, Any]) -> int:
    code = fit.get("code")
    return ORDER.index(code) if code in ORDER else len(ORDER)


def sort_key(fit: Mapping[str, Any], declared: int = 0) -> tuple:
    """What fits best first: on the card, and with it a mixture of experts that runs well with its experts in memory
    (``well``), the largest of them, so the most able, first; then partly on the processor (the least of it there
    first), then the rest in the order they were declared, and what is too large last."""
    code, need = fit.get("code"), int(fit.get("needed") or 0)
    if fit.get("well"):                # a mixture of experts that runs well split: with what fits the card, by size
        return (0, -need, declared)
    return (rank(fit), -need if code == "gpu" else need if code in ("split", "cpu", "large") else 0, declared)


# The first model of a newly linked PC (11 Dec, the owner: other households have smaller and better cards than his, so
# the first model offered is the one for the PC that was linked, never the first of the list).
FIRST_WAIT = 90                        # seconds after the PC's first call before Logos stops waiting for what it has
RATED = ("gpu", "split", "cpu", "large")    # ratings worked out from what the PC has, not guessed


def first_offer(shelf: Iterable[Mapping[str, Any]], reported: bool, waited: Optional[float]) -> Dict[str, Any]:
    """Which model of the shelf to offer a newly linked PC first: {state, id}. ``shelf``: its rows ({id, size, fit,
    have}), in the order kept; ``reported``: the PC has said what it has; ``waited``: seconds since its first call,
    None when it has not called.

    waiting    it has not said yet: nothing is offered (id None)
    ready      it has: the row that fits best, one whose window is big enough for the agents first (``small`` when none is) (on the card, or a mixture of experts with its experts in memory: the
               largest; else the least of it on the processor), among those its disk has room for
    none       it has, and no row fits it
    fallback   it has not said after FIRST_WAIT seconds, or not the figure the answer hangs on (a card whose memory
               is not known): the smallest row, never the first of the list"""
    rows = [r for r in shelf if not r.get("have")]
    code = lambda r: (r.get("fit") or {}).get("code")
    if any(code(r) in RATED for r in rows):
        order = {r["id"]: i for i, r in enumerate(rows)}
        fits = sorted((r for r in rows if code(r) in ("gpu", "split", "cpu") and not r["fit"].get("no_room")),
                      key=lambda r: (r.get("window_mark") == "small", sort_key(r["fit"], order[r["id"]])))
        if fits and fits[0].get("window_mark") == "small":      # only entries whose window is too small for the agents
            return {"state": "ready", "id": fits[0]["id"], "small": True}
        return {"state": "ready", "id": fits[0]["id"]} if fits else {"state": "none", "id": None}
    if not reported and (waited is None or waited < FIRST_WAIT):
        return {"state": "waiting", "id": None}
    smallest = min(rows, key=lambda r: int(r.get("size") or 0), default=None)
    return {"state": "fallback", "id": smallest["id"] if smallest else None}


_BITS = re.compile(r"Q(\d)", re.I)


def _bits(quant: str) -> int:
    m = _BITS.search(quant or "")
    return int(m.group(1)) if m else 0


def recommend(models: Iterable[Mapping[str, Any]], fit_of: Callable[[Mapping[str, Any]], Mapping[str, Any]]) -> List[str]:
    """The two or three files of a project worth offering first for this PC, largest first. Of the files in one
    piece compressed to between 3 and 8 bits: the largest that fits the card, the usual middle one (Q4_K_M) when it
    fits, and the next one down; when none fits the card, Q4_K_M and the smallest that run partly on the processor;
    when the PC has not said what it has, Q4_K_M alone."""
    usable = [m for m in models if not m.get("in_parts") and 3 <= _bits(str(m.get("quant") or "")) <= 8]
    usable.sort(key=lambda m: -int(m.get("size") or 0))
    fits = {m["file"]: fit_of(m).get("code") for m in usable}
    middle = next((m for m in usable if str(m.get("quant") or "").upper().endswith("Q4_K_M")), None)
    on_card = [m for m in usable if fits[m["file"]] in ("gpu", "like")]
    partly = [m for m in usable if fits[m["file"]] in ("split", "cpu")]
    if on_card:
        picks = [on_card[0]] + ([middle] if middle in on_card else []) + on_card[1:2]
    elif partly:
        picks = ([middle] if middle in partly else []) + partly[-2:]
    else:
        picks = [middle] if middle and fits[middle["file"]] != "large" else []
    seen: List[str] = []
    for m in sorted(picks, key=lambda m: -int(m.get("size") or 0)):
        if m["file"] not in seen:
            seen.append(m["file"])
    return seen[:3]
