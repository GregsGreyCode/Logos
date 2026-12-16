"""The house speaker learns from its mistakes (2 Dec, stage 1): opt-in clips, mistakes marked by themselves,
household words learned from corrections, and how it is doing.

**Kept clips (opt-in, per person, off by default).** Settings › Your voice › "Help the speaker learn my
voice". When it is on and a speaker command is *clearly* that person's (:func:`recognised`: voice_id says
``known``, their print is ACTIVE, the score is at least ``voiceprint.LEARN_MARGIN`` above their speaker
strictness and leads every other person by ``voiceprint.APART``), the command's speech is kept: 16 kHz mono
WAV, the speech only (as the speech-to-text container trimmed it), with what speech-to-text heard, when, the
agent, how the wake word fired (``name``: the spotter, ``recheck``: the second check, ``followup``: no wake
word, a follow-up), the outcome, and the signals below. A voice not recognised (or a print still learning,
or a borderline match) is never kept. The audio reaches here only while someone has opted in: the
container then holds each command's speech for two minutes at most (gateway/stt.py ``/learn``, ``/clip``).

Where: ``~/.local/state/logos/voice-learn/clips/<username>/`` (folders 0700, files 0600): ``<id>.wav`` and
``index.json``. At most :data:`MAX_CLIPS` clips and :data:`MAX_BYTES` per person; each is deleted after
:data:`RETAIN_DAYS` days (corrected ones are the last to go when over the cap). The person can play, correct,
delete one ("Not me" also tells their voice print: gateway/voice_id.py ``not_me``), or delete all; switching
it off offers to delete what is kept.

**Mistakes, marked by themselves** ("likely misheard"): the same person (or the same speaker) says nearly
the same again within :data:`REPEAT_S` s, or "no, I said …"; the agent's answer asks "did you mean …" or
says it did not catch it; a quick command was undone or put right ("undo", "no, the lounge"). The person can
write what they actually said: that is the gold label for retraining (docs/voice-prints.md, "The speaker learns": not built).

**Household words, learned.** A word the person's corrections show was misheard the same way at least
:data:`PROPOSE_AFTER` times is added to Settings › Household words (as what speech-to-text writes for it),
at most :data:`MAX_PROPOSALS`; each is listed here and can be removed (then never proposed again).

**Measured** (counts only): turns, likely misheard and clips kept per ISO week (``stats.json``), wake word
misses (gateway/wake_tune.py); ``/metrics`` and the "How the speaker is doing" line.

Never logged: words or audio. The log says a clip was kept for whom, or deleted.
"""
from __future__ import annotations

import asyncio
import difflib
import io
import json
import logging
import os
import re
import secrets
import time
import wave
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from gateway import voiceprint as vp
from gateway.auth import rbac

logger = logging.getLogger(__name__)

RATE = 16000
RETAIN_DAYS = 90
MAX_CLIPS = 300                     # per person
MAX_BYTES = 60 * 1024 * 1024        # per person: about 30 minutes of speech
MAX_CLIP_BYTES = 30 * RATE * 2      # one command: 30 s at most (what speech-to-text takes)
MAX_TEXT = 500
REPEAT_S = 20.0                     # said again this soon: the first was likely misheard
UNDO_S = 120.0                      # a quick command undone this soon (gateway/fast_home.py's window)
SIMILAR = 0.6                       # how alike two turns' words must be to be "the same again"
PROPOSE_AFTER = 2                   # corrections showing the same mishearing before it becomes a household word
MAX_PROPOSALS = 20
KEEP_WEEKS = 26
STT_TIMEOUT_S = 3.0

_ID = re.compile(r"^[a-f0-9]{16}$")
_USER = re.compile(r"^[A-Za-z0-9_.@-]{1,64}$")

#: "No, I said …": the person correcting what was heard.
SAID = re.compile(r"^\W*(no+[,.!]?\s+)?(i said|i meant|i asked( for)?|i didn'?t say|that'?s not what i said|"
                  r"not what i said|non,? j'ai dit|j'ai dit|je voulais dire)\b", re.I)
#: The agent did not understand, or checks what was meant.
ASKED_AGAIN = re.compile(r"\b(did you (mean|say)|do you mean|didn'?t (quite )?(catch|understand|get) (that|what you said|you)|"
                         r"couldn'?t (understand|catch|make out)|not sure what you (meant|said|mean)|"
                         r"(could|can) you (repeat|say) (that|it)( again)?|say (that|it) again|what did you say|"
                         r"tu veux dire|vous voulez dire|je n'ai pas (compris|saisi)|peux-tu répéter|pouvez-vous répéter)\b", re.I)


# ── where ────────────────────────────────────────────────────────────────────────────────────

def root(env: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if env is None else env
    base = env.get("XDG_STATE_HOME") or os.path.join(env.get("HOME") or os.path.expanduser("~"), ".local", "state")
    return Path(base) / "logos" / "voice-learn"


def _mkdir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def _read(path: Path, default: Any) -> Any:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, type(default)) else default
    except (OSError, ValueError):
        return default


def _write(path: Path, data: Any) -> None:
    _mkdir(path.parent)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _user_dir(username: str, env: Optional[Mapping[str, str]] = None) -> Path:
    if not _USER.match(username or "") or username in (".", ".."):
        raise ValueError("bad username")
    return root(env) / "clips" / username


# ── opt-in ───────────────────────────────────────────────────────────────────────────────────

def opted_in(username: str, env: Optional[Mapping[str, str]] = None) -> bool:
    return bool(((_read(root(env) / "optin.json", {}).get("users") or {}).get(username) or {}).get("on"))


def set_opt_in(username: str, on: bool, env: Optional[Mapping[str, str]] = None, now: Optional[float] = None) -> None:
    _user_dir(username, env)                       # checks the name
    path = root(env) / "optin.json"
    data = _read(path, {})
    users = data.get("users") if isinstance(data.get("users"), dict) else {}
    users[username] = {"on": bool(on), "since": round(time.time() if now is None else now, 1)}
    _write(path, {"users": users})


def anyone_opted_in(env: Optional[Mapping[str, str]] = None) -> bool:
    return any((v or {}).get("on") for v in (_read(root(env) / "optin.json", {}).get("users") or {}).values())


# ── whose voice: only a clear, ACTIVE match ──────────────────────────────────────────────────

def recognised(prints: Mapping[str, vp.Profile], who: Any) -> Optional[str]:
    """The person whose clip this may be, or None. Only when voice_id said ``known``, their print is ACTIVE,
    the score is at least LEARN_MARGIN above their speaker strictness and ahead of everyone else's by APART:
    one person's audio must never land in another's list (where they could play it)."""
    if who is None or not getattr(who, "known", False) or not who.heard or not who.heard.get("embedding"):
        return None
    mine = prints.get(who.username)
    if mine is None or mine.state != vp.ACTIVE:
        return None
    e = who.heard["embedding"]
    if float(who.heard.get("speech") or 0) < vp.SHORT_S:
        return None
    score = mine.score(e, vp.SPEAKER)
    if score < mine.threshold_for(vp.SPEAKER) + vp.LEARN_MARGIN:
        return None
    rival = max((p.score(e, vp.SPEAKER) for u, p in prints.items() if u != who.username), default=None)
    if rival is not None and score - rival < vp.APART:
        return None
    return who.username


# ── the clips ────────────────────────────────────────────────────────────────────────────────

def to_wav(pcm: bytes, rate: int = RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def _index(username: str, env: Optional[Mapping[str, str]] = None) -> List[dict]:
    try:
        rows = _read(_user_dir(username, env) / "index.json", {}).get("clips") or []
    except ValueError:
        return []
    return [r for r in rows if isinstance(r, dict) and _ID.match(str(r.get("id") or ""))]


def _save_index(username: str, rows: List[dict], env: Optional[Mapping[str, str]] = None) -> None:
    _write(_mkdir(_user_dir(username, env)) / "index.json", {"clips": rows})


def misheard(clip: Mapping[str, Any]) -> bool:
    said = clip.get("said")
    return bool(clip.get("signals")) or (said is not None and _norm(said) != _norm(clip.get("heard") or ""))


def prune(username: str, env: Optional[Mapping[str, str]] = None, now: Optional[float] = None) -> int:
    """Drop clips older than RETAIN_DAYS, then the oldest until under MAX_CLIPS and MAX_BYTES (corrected
    ones last). Files without an entry (a crash between the two writes) go too. Returns how many went."""
    now = time.time() if now is None else now
    folder = _user_dir(username, env)
    if not folder.is_dir():
        return 0
    rows = _index(username, env)
    keep = [r for r in rows if now - float(r.get("at") or 0) <= RETAIN_DAYS * 86400]
    order = sorted(keep, key=lambda r: (r.get("said") is not None, float(r.get("at") or 0)))
    total = sum(int(r.get("bytes") or 0) for r in keep)
    while order and (len(keep) > MAX_CLIPS or total > MAX_BYTES):
        gone = order.pop(0)
        keep.remove(gone)
        total -= int(gone.get("bytes") or 0)
    ids = {r["id"] for r in keep}
    dropped = len(rows) - len(keep)
    if dropped:
        _save_index(username, keep, env)
    for f in folder.glob("*.wav"):
        if f.stem not in ids:
            try:
                f.unlink()
            except OSError:
                pass
    return dropped


def add_clip(username: str, pcm: bytes, meta: Mapping[str, Any], env: Optional[Mapping[str, str]] = None,
             now: Optional[float] = None) -> Optional[dict]:
    """Keep a clip (only for someone opted in); returns its entry."""
    if not pcm or not opted_in(username, env):
        return None
    pcm = pcm[: MAX_CLIP_BYTES - MAX_CLIP_BYTES % 2]
    now = time.time() if now is None else now
    folder = _mkdir(_user_dir(username, env))
    _mkdir(folder.parent)
    cid = secrets.token_hex(8)
    data = to_wav(pcm)
    path = folder / f"{cid}.wav"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    clip = {"id": cid, "at": round(now, 1), "heard": str(meta.get("heard") or "")[:MAX_TEXT], "said": None,
            "agent": str(meta.get("agent") or ""), "wake": str(meta.get("wake") or ""),
            "outcome": str(meta.get("outcome") or ""), "signals": sorted(set(meta.get("signals") or [])),
            "seconds": round(len(pcm) / 2 / RATE, 2), "bytes": len(data), "hkey": str(meta.get("hkey") or ""),
            "score": meta.get("score")}
    _save_index(username, _index(username, env) + [clip], env)
    prune(username, env, now)
    return clip


def clips(username: str, env: Optional[Mapping[str, str]] = None) -> List[dict]:
    """Newest first, as Settings shows them (no file paths, no scores)."""
    out = []
    for r in sorted(_index(username, env), key=lambda r: -float(r.get("at") or 0)):
        out.append({k: r.get(k) for k in ("id", "at", "heard", "said", "agent", "wake", "outcome", "signals", "seconds")}
                   | {"misheard": misheard(r)})
    return out


def clip(username: str, cid: str, env: Optional[Mapping[str, str]] = None) -> Optional[dict]:
    if not _ID.match(cid or ""):
        return None
    return next((r for r in _index(username, env) if r["id"] == cid), None)


def audio(username: str, cid: str, env: Optional[Mapping[str, str]] = None) -> Optional[bytes]:
    if clip(username, cid, env) is None:
        return None
    try:
        return (_user_dir(username, env) / f"{cid}.wav").read_bytes()
    except OSError:
        return None


def delete(username: str, cid: str, env: Optional[Mapping[str, str]] = None) -> bool:
    rows = _index(username, env)
    left = [r for r in rows if r["id"] != cid]
    if len(left) == len(rows):
        return False
    _save_index(username, left, env)
    try:
        (_user_dir(username, env) / f"{cid}.wav").unlink()
    except OSError:
        pass
    return True


def delete_all(username: str, env: Optional[Mapping[str, str]] = None) -> int:
    rows = _index(username, env)
    folder = _user_dir(username, env)
    for f in folder.glob("*") if folder.is_dir() else []:
        try:
            f.unlink()
        except OSError:
            pass
    return len(rows)


def mark(username: str, cid: str, signal: str, env: Optional[Mapping[str, str]] = None) -> bool:
    rows = _index(username, env)
    for r in rows:
        if r["id"] == cid:
            if signal in r.get("signals", []):
                return False
            r["signals"] = sorted(set(r.get("signals") or []) | {signal})
            _save_index(username, rows, env)
            return True
    return False


def correct(username: str, cid: str, said: str, env: Optional[Mapping[str, str]] = None) -> Optional[dict]:
    """What was actually said (the gold label). Empty: back to what was heard."""
    said = " ".join(str(said or "").split())[:MAX_TEXT]
    rows = _index(username, env)
    for r in rows:
        if r["id"] == cid:
            r["said"] = said or None
            _save_index(username, rows, env)
            return r
    return None


# ── mistakes ─────────────────────────────────────────────────────────────────────────────────

def _norm(text: str) -> str:
    return " ".join(re.findall(r"\w+", re.sub(r"['’]", "", str(text or "").casefold())))


def said_again(before: str, now_text: str) -> bool:
    """The second turn repeats or rephrases the first ("no, I said …" or nearly the same words)."""
    if SAID.search(now_text or ""):
        return True
    a, b = _norm(before), _norm(now_text)
    if len(a) < 4 or len(b) < 4:
        return False
    from gateway import voice_converse as vc
    if vc.CLOSINGS.match(now_text or "") or vc.DISMISSALS.search(now_text or ""):
        return False
    return difflib.SequenceMatcher(None, a, b).ratio() >= SIMILAR


def asked_again(answer: str) -> bool:
    return bool(ASKED_AGAIN.search(str(answer or "")))


# ── counts per week ──────────────────────────────────────────────────────────────────────────

def week(t: Optional[float] = None) -> str:
    y, w, _ = datetime.fromtimestamp(time.time() if t is None else t).isocalendar()
    return f"{y}-W{w:02d}"


def count(what: str, env: Optional[Mapping[str, str]] = None, now: Optional[float] = None, n: int = 1) -> None:
    path = root(env) / "stats.json"
    weeks = _read(path, {}).get("weeks") or {}
    k = week(now)
    row = weeks.setdefault(k, {"turns": 0, "misheard": 0, "kept": 0})
    row[what] = int(row.get(what) or 0) + n
    _write(path, {"weeks": {w: weeks[w] for w in sorted(weeks)[-KEEP_WEEKS:]}})


def weeks(env: Optional[Mapping[str, str]] = None) -> Dict[str, dict]:
    return _read(root(env) / "stats.json", {}).get("weeks") or {}


def doing(env: Optional[Mapping[str, str]] = None, username: str = "", now: Optional[float] = None) -> dict:
    """This week's numbers, for the "How the speaker is doing" line."""
    now = time.time() if now is None else now
    row = weeks(env).get(week(now)) or {}
    turns, wrong = int(row.get("turns") or 0), int(row.get("misheard") or 0)
    try:
        from gateway import wake_tune
        misses = sum(wake_tune.misses_since(now - 7 * 86400, env).values())
    except Exception:
        misses = 0
    return {"week": week(now), "turns": turns, "misheard": wrong, "rate": round(wrong / turns, 3) if turns else None,
            "wake_misses": misses, "kept": len(_index(username, env)) if username else None}


# ── turns at the speaker (memory only, for REPEAT_S / UNDO_S) ───────────────────────────────

_recent: Dict[str, dict] = {}       # device -> the last turn: {at, text, user, clip, signals, misheard}
_TASKS: set = set()


def _flag(rec: dict, signal: str, env: Optional[Mapping[str, str]], now: float) -> None:
    rec.setdefault("signals", set()).add(signal)
    if not rec.get("misheard"):
        rec["misheard"] = True
        try:
            count("misheard", env, now)
        except OSError:
            pass
    if rec.get("clip"):
        try:
            mark(rec["user"], rec["clip"], signal, env)
        except (OSError, ValueError):
            pass


def note_turn(app: Any, *, device: str, text: str, agent: str, who: Any = None, wake: str = "",
              outcome: str = "", answer: str = "", intent: str = "", env: Optional[Mapping[str, str]] = None,
              now: Optional[float] = None) -> dict:
    """After a speaker turn (gateway/voice_converse.py): mark the turn before as likely misheard when this one
    says it again or undoes it; mark this one when the answer asked what was meant; count; and keep the clip
    (in the background) when its person opted in and was clearly recognised. Never raises."""
    now = time.time() if now is None else now
    rec = {"at": now, "text": text, "user": "", "clip": None, "signals": set(), "misheard": False}
    try:
        count("turns", env, now)
        prev = _recent.get(device)
        if prev and now - prev["at"] <= UNDO_S and intent == "undo":
            _flag(prev, "undo", env, now)
        elif prev and now - prev["at"] <= REPEAT_S and said_again(prev["text"], text):
            _flag(prev, "repeated", env, now)
        if outcome == "ok" and asked_again(answer):
            _flag(rec, "asked", env, now)
        _recent[device] = rec
        for d in [d for d, r in _recent.items() if now - r["at"] > UNDO_S * 2]:
            del _recent[d]
        if who is not None and getattr(who, "known", False) and who.heard:
            task = asyncio.ensure_future(_keep(app, rec, who, {"heard": text, "agent": agent, "wake": wake,
                                                               "outcome": outcome}, env))
            _TASKS.add(task)
            task.add_done_callback(_TASKS.discard)
    except Exception as e:
        logger.warning("voice learn: %s", type(e).__name__)
    return rec


async def fetch_clip(row_id: Any) -> Optional[bytes]:
    """The command's speech from the speech-to-text container (handed over once); None when not held."""
    import aiohttp
    from gateway import stt_host
    key = await asyncio.to_thread(stt_host.token)
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=STT_TIMEOUT_S)) as s:
        async with s.get(f"{stt_host.base_url()}/clip?id={int(row_id)}", headers={"Authorization": f"Bearer {key}"}) as r:
            if r.status == 404:
                return None
            r.raise_for_status()
            return await r.read()


async def _keep(app: Any, rec: dict, who: Any, meta: dict, env: Optional[Mapping[str, str]]) -> None:
    try:
        from gateway import voice_id
        prints = await asyncio.to_thread(voice_id.load_prints)
        user = recognised(prints, who)
        if not user or not await asyncio.to_thread(opted_in, user, env):
            return
        fetch = (app.get("voice_learn_fetch") if hasattr(app, "get") else None) or fetch_clip
        pcm = await fetch(who.heard.get("id"))
        if not pcm:
            return
        score = round(prints[user].score(who.heard["embedding"], vp.SPEAKER), 4)
        got = await asyncio.to_thread(add_clip, user, pcm, {**meta, "signals": sorted(rec.get("signals") or []),
                                                             "hkey": voice_id.hkey(who.heard), "score": score}, env)
        if got:
            rec["user"], rec["clip"] = user, got["id"]
            for s in set(rec.get("signals") or []) - set(got["signals"]):     # marked while it was being kept
                await asyncio.to_thread(mark, user, got["id"], s, env)
            await asyncio.to_thread(count, "kept", env)
            logger.info("voice learn: a clip was kept for %s", user)
    except Exception as e:                       # learning must never break the speaker
        logger.info("voice learn: no clip kept (%s)", type(e).__name__)


# ── wake words heard in the words ────────────────────────────────────────────────────────────

_phrases_cache: dict = {"at": -1e9, "rows": []}


def wake_phrases(runtime: Any, now: Optional[float] = None) -> List[dict]:
    """Every agent's wake phrases (wake_host.all_phrases), read again at most once a minute."""
    now = time.monotonic() if now is None else now
    if now - _phrases_cache["at"] > 60:
        from gateway import wake_host
        _phrases_cache["rows"] = wake_host.all_phrases(wake_host.definitions_of(runtime)) if runtime is not None else []
        _phrases_cache["at"] = now
    return _phrases_cache["rows"]


def wake_said(text: str, phrases: List[Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
    """The wake phrase the words begin with ("Hey Juno, what's on?"), longest first; None."""
    from gateway import wake
    words = wake.spell(text).split()
    for p in sorted(phrases, key=lambda p: -len(wake.spell(p["phrase"]).split())):
        n = len(wake.spell(p["phrase"]).split())
        if words and wake.says_name(" ".join(words[:n + 1]), p["phrase"]):
            return p
    return None


def wake_signals(text: str, phrases: List[Mapping[str, Any]], fresh: Optional[Mapping[str, Any]], followup: bool,
                 answered: str = "", env: Optional[Mapping[str, str]] = None) -> List[tuple]:
    """Misses and false wakes this turn shows (recorded in gateway/wake_tune.py): ``(kind, phrase id)``.

    - ``words``: the words begin with an agent's wake phrase, but the wake service did not fire on it: no fresh
      detection and not a follow-up (so Home Assistant's own wake word woke the speaker), or the detection was
      another phrase of another agent.
    - ``false``: a fresh detection, then nothing said, "[not for me]" from the agent, or "I'm not talking to you".
    """
    from gateway import voice_converse as vc, wake
    out = []
    said = wake_said(text, phrases) if text and text != "[nothing heard]" else None
    if said is not None:
        pid = wake.phrase_id(said["phrase"])
        if fresh is None and not followup:
            out.append(("words", pid))
        elif fresh is not None and fresh.get("agent") != said.get("agent"):
            out.append(("words", pid))
    if fresh is not None and fresh.get("id") and (text == "[nothing heard]" or vc.NOT_FOR_ME in (answered or "").lower()
                                                  or vc.DISMISSALS.search(text or "")):
        out.append(("false", str(fresh["id"])))
    try:
        from gateway import wake_tune
        for kind, pid in out:
            wake_tune.record(kind, pid, env)
    except Exception as e:
        logger.info("voice learn: wake signal not kept (%s)", type(e).__name__)
    return out


# ── household words from corrections ─────────────────────────────────────────────────────────

def mishearings(heard: str, said: str) -> List[tuple]:
    """(word as said, as heard) pairs where the correction changed a few words: "Call Zoey" -> "Call Zoé"
    gives ("Zoé", "Zoey")."""
    a = re.findall(r"[\w'’-]+", str(heard or ""))
    b = re.findall(r"[\w'’-]+", str(said or ""))
    m = difflib.SequenceMatcher(None, [w.casefold() for w in a], [w.casefold() for w in b])
    out = []
    for op, i1, i2, j1, j2 in m.get_opcodes():
        if op != "replace" or not (1 <= j2 - j1 <= 2 and 1 <= i2 - i1 <= 3):
            continue
        word, wrong = " ".join(b[j1:j2]), " ".join(a[i1:i2])
        if len(word) >= 3 and not word.isdigit() and word.casefold() != wrong.casefold():
            out.append((word, wrong))
    return out


def _proposals_path(env: Optional[Mapping[str, str]] = None) -> Path:
    return root(env) / "proposals.json"


def proposals(env: Optional[Mapping[str, str]] = None) -> List[dict]:
    rows = _read(_proposals_path(env), {}).get("pairs") or {}
    return [dict(v, key=k) for k, v in sorted(rows.items(), key=lambda kv: -float(kv[1].get("at") or 0))
            if isinstance(v, dict)]


def _pkey(word: str, heard: str) -> str:
    import hashlib
    return hashlib.sha256(f"{word.casefold()}\n{heard.casefold()}".encode()).hexdigest()[:16]


def learn_words(heard: str, said: str, env: Optional[Mapping[str, str]] = None, now: Optional[float] = None,
                household: Optional[str] = None) -> List[str]:
    """Count the mishearings a correction shows; add those seen PROPOSE_AFTER times to the household words
    (capped): the speaker's household's (``household``; the clips are the speaker's). Returns the words added now."""
    from gateway import household_words as hw
    now = time.time() if now is None else now
    path = _proposals_path(env)
    pairs = _read(path, {}).get("pairs") or {}
    added = []
    for word, wrong in mishearings(heard, said):
        k = _pkey(word, wrong)
        p = pairs.setdefault(k, {"word": word, "heard_as": wrong, "count": 0, "added": False, "removed": False, "at": now})
        p["count"] = int(p.get("count") or 0) + 1
        p["at"] = now
        live = sum(1 for v in pairs.values() if v.get("added") and not v.get("removed"))
        if p["count"] >= PROPOSE_AFTER and not p.get("added") and not p.get("removed") and live < MAX_PROPOSALS:
            file = hw.path(env, household)
            p["household"] = household or ""
            words = hw.load(file)
            hit = next((e for e in words if e["word"].casefold() == word.casefold()), None)
            if hit is None:
                words.append({"word": word, "heard_as": [wrong]})
                p["created"] = True
            elif wrong.casefold() not in {h.casefold() for h in hit["heard_as"]}:
                hit["heard_as"].append(wrong)
                p["appended"] = True
            else:
                continue            # 7 Dec review: in the list already (typed in Settings): nothing learned
            hw.save(file, words)
            p["added"] = True
            added.append(word)
    _write(path, {"pairs": pairs})
    return added


def remove_proposal(key: str, env: Optional[Mapping[str, str]] = None) -> bool:
    """Take a learned word back out of the household words; it is not proposed again."""
    from gateway import household_words as hw
    path = _proposals_path(env)
    pairs = _read(path, {}).get("pairs") or {}
    p = pairs.get(key)
    if not isinstance(p, dict):
        return False
    if p.get("added") and not p.get("removed") and (p.get("created") or p.get("appended")):
        file = hw.path(env, p.get("household") or None)          # the list it was added to
        words = hw.load(file)
        for e in words:
            if e["word"].casefold() == str(p["word"]).casefold():
                e["heard_as"] = [h for h in e["heard_as"] if h.casefold() != str(p["heard_as"]).casefold()]
        words = [e for e in words if not (p.get("created") and e["word"].casefold() == str(p["word"]).casefold()
                                          and not e["heard_as"] and not e.get("note"))]
        hw.save(file, words)
    p["removed"] = True
    _write(path, {"pairs": pairs})
    return True


# ── /metrics ─────────────────────────────────────────────────────────────────────────────────

def render(env: Optional[Mapping[str, str]] = None, now: Optional[float] = None) -> str:
    from gateway.metrics import esc
    now = time.time() if now is None else now
    out: List[str] = []
    w = weeks(env)
    if w:
        out += ["# HELP logos_voice_turns_week Speaker turns this ISO week and last.", "# TYPE logos_voice_turns_week gauge"]
        last = week(now - 7 * 86400)
        for k in (last, week(now)):
            row = w.get(k) or {}
            out.append(f'logos_voice_turns_week{{week="{k}"}} {int(row.get("turns") or 0)}')
        out += ["# HELP logos_voice_misheard_week Turns marked likely misheard (repeated, asked again, undone).",
                "# TYPE logos_voice_misheard_week gauge"]
        for k in (last, week(now)):
            out.append(f'logos_voice_misheard_week{{week="{k}"}} {int((w.get(k) or {}).get("misheard") or 0)}')
        out += ["# HELP logos_voice_misheard_ratio Likely misheard turns over turns, this ISO week.",
                "# TYPE logos_voice_misheard_ratio gauge"]
        row = w.get(week(now)) or {}
        t = int(row.get("turns") or 0)
        out.append(f"logos_voice_misheard_ratio {(int(row.get('misheard') or 0) / t) if t else 0:.4f}")
    try:
        from gateway import wake_tune
        misses = wake_tune.misses_since(now - 7 * 86400, env)
    except Exception:
        misses = {}
    if misses:
        out += ["# HELP logos_voice_wake_misses_7d Wake words missed in the last 7 days (retries, second-check wakes, "
                "names heard in the words).", "# TYPE logos_voice_wake_misses_7d gauge"]
        for pid, n in sorted(misses.items()):
            out.append(f'logos_voice_wake_misses_7d{{phrase="{esc(pid)}"}} {n}')
    folder = root(env) / "clips"
    n = sum(len(_index(d.name, env)) for d in folder.iterdir() if d.is_dir()) if folder.is_dir() else 0
    out += ["# HELP logos_voice_clips_kept Speaker clips kept for people who opted in.",
            "# TYPE logos_voice_clips_kept gauge", f"logos_voice_clips_kept {n}"]
    return "\n".join(out) + "\n"


# ── Settings › Your voice ────────────────────────────────────────────────────────────────────

def _err(status: int, error: str, message: str) -> Any:
    from aiohttp import web
    return web.json_response({"error": error, "message": message}, status=status)


def _me(request: Any) -> Dict[str, str]:
    from aiohttp import web
    from gateway import dashboard_api as d
    user = d._user(request)
    if not user.get("username") or not _USER.match(user["username"]):
        raise web.HTTPUnauthorized()
    return user


def _words_of(app: Any, user: Mapping[str, Any], household: str) -> bool:
    """Blocking: a learned word's household list (``household``, a proposal's) is the person's own household's, or
    one they manage, as in Settings › Household words (7 Dec review). With no households, the one list: everyone's."""
    from gateway import household_words as hw, household_words_api as hwa
    try:
        home = hwa.household_for(app, user, household or "")
    except hwa.NoHousehold:
        return False
    if home["id"] is None:
        return True
    env = hwa._env_of(app)
    try:
        return hw.path(env, home["id"]) == hw.path(env, household or None)
    except ValueError:
        return False


def _learned(app: Any, user: Mapping[str, Any]) -> List[dict]:
    """Blocking: the learned words shown to this person (their household's)."""
    seen: Dict[str, bool] = {}
    out = []
    for p in proposals():
        hid = str(p.get("household") or "")
        if not p.get("added") or p.get("removed"):
            continue
        if hid not in seen:
            seen[hid] = _words_of(app, user, hid)
        if seen[hid]:
            out.append(p)
    return out


def _available() -> bool:
    try:
        from gateway import stt_host
        return stt_host.settings() is not None
    except Exception:
        return False


async def handle_get(request: Any) -> Any:
    from aiohttp import web
    user = _me(request)
    me = user["username"]
    return web.json_response({
        "on": await asyncio.to_thread(opted_in, me), "available": await asyncio.to_thread(_available),
        "clips": await asyncio.to_thread(clips, me), "doing": await asyncio.to_thread(doing, None, me),
        "proposals": [{k: p.get(k) for k in ("key", "word", "heard_as", "count")}
                      for p in await asyncio.to_thread(_learned, request.app, user)],
        "admin": rbac.is_admin(user, "voice_tuning", household=await _speaker_household(request.app)),
        "rules": {"days": RETAIN_DAYS, "max_clips": MAX_CLIPS, "max_mb": MAX_BYTES // (1024 * 1024)}})


async def handle_put(request: Any) -> Any:
    from aiohttp import web
    user = _me(request)
    try:
        body = await request.json()
    except Exception:
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("on"), bool):
        return _err(400, "bad_request", "Send on: true or false.")
    await asyncio.to_thread(set_opt_in, user["username"], body["on"])
    deleted = 0
    if not body["on"] and body.get("delete") is True:
        deleted = await asyncio.to_thread(delete_all, user["username"])
    _audit(user, "voice_learn_on" if body["on"] else "voice_learn_off", deleted=deleted or None)
    asyncio.ensure_future(send_keep(request.app))
    logger.info("voice learn: %s switched it %s", user["username"], "on" if body["on"] else "off")
    return web.json_response({"on": body["on"], "deleted": deleted})


async def handle_audio(request: Any) -> Any:
    from aiohttp import web
    user = _me(request)
    data = await asyncio.to_thread(audio, user["username"], request.match_info["id"])
    if data is None:
        return _err(404, "gone", "That clip is not kept.")
    return web.Response(body=data, content_type="audio/wav", headers={"Cache-Control": "no-store"})


async def handle_patch(request: Any) -> Any:
    from aiohttp import web
    user = _me(request)
    try:
        body = await request.json()
    except Exception:
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("said"), str):
        return _err(400, "bad_request", "Send what was said.")
    me, cid = user["username"], request.match_info["id"]
    before = await asyncio.to_thread(clip, me, cid)
    if before is None:
        return _err(404, "gone", "That clip is not kept.")
    got = await asyncio.to_thread(correct, me, cid, body["said"])
    added: List[str] = []
    if got and got.get("said") and _norm(got["said"]) != _norm(got.get("heard") or ""):
        if not before.get("signals") and before.get("said") is None:
            await asyncio.to_thread(count, "misheard")
        added = await asyncio.to_thread(learn_words, got.get("heard") or "", got["said"], None, None,
                                        await _speaker_household(request.app))
        if added and "household_words_lock" in request.app:
            from gateway import household_words_api
            asyncio.ensure_future(household_words_api.sync_now(request.app))
    row = next((c for c in await asyncio.to_thread(clips, me) if c["id"] == cid), None)
    return web.json_response({"clip": row, "added_words": added})


async def handle_delete(request: Any) -> Any:
    from aiohttp import web
    user = _me(request)
    if not await asyncio.to_thread(delete, user["username"], request.match_info["id"]):
        return _err(404, "gone", "That clip is not kept.")
    logger.info("voice learn: %s deleted a clip", user["username"])
    return web.json_response({"ok": True})


async def handle_delete_all(request: Any) -> Any:
    from aiohttp import web
    user = _me(request)
    n = await asyncio.to_thread(delete_all, user["username"])
    _audit(user, "voice_learn_deleted_all", deleted=n)
    logger.info("voice learn: %s deleted all their clips", user["username"])
    return web.json_response({"ok": True, "deleted": n})


async def handle_not_me(request: Any) -> Any:
    """"Not me": the clip is deleted, and the voice print is told (gateway/voice_id.py not_me): what was added
    from that command comes out, and its score counts as another voice taken for mine."""
    from aiohttp import web
    from gateway import voice_id
    user = _me(request)
    me, cid = user["username"], request.match_info["id"]
    row = await asyncio.to_thread(clip, me, cid)
    if row is None:
        return _err(404, "gone", "That clip is not kept.")
    await asyncio.to_thread(delete, me, cid)
    got = await voice_id.not_me(request.app, me, str(row.get("hkey") or ""),
                                accepted_score=float(row["score"]) if row.get("score") is not None else None)
    _audit(user, "voice_learn_not_me")
    return web.json_response({"ok": True, "summary": (got or {}).get("summary")})


async def handle_remove_proposal(request: Any) -> Any:
    from aiohttp import web
    user = _me(request)
    key = request.match_info["key"]
    if not any(p["key"] == key for p in await asyncio.to_thread(_learned, request.app, user)):
        return _err(404, "gone", "That word is not there.")
    if not await asyncio.to_thread(remove_proposal, key):
        return _err(404, "gone", "That word is not there.")
    if "household_words_lock" in request.app:
        from gateway import household_words_api
        asyncio.ensure_future(household_words_api.sync_now(request.app))
    return web.json_response({"ok": True})


def _wake_phrases(app: Any) -> List[dict]:
    from gateway import agent_chat, wake_host
    runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
    if runtime is None:
        return []
    return wake_host.all_phrases(wake_host.definitions_of(runtime))


async def _speaker_household(app: Any) -> Optional[str]:
    """The household the house speaker (and so its wake words and their tuning) belongs to (speaker_button)."""
    from gateway import speaker_button
    try:
        return await asyncio.to_thread(speaker_button.speaker_household, app)
    except Exception:
        return None


async def handle_wake(request: Any) -> Any:
    """The wake words each agent answers to (Settings › Your voice › Wake words): for everyone, the phrase and its
    agent only. The tuning (each phrase's threshold and boost now, its bounds, and its recent misses, levels only) is
    the speaker's household's: its household admins and whoever manages Logos get it, with the household's name."""
    from aiohttp import web
    from gateway import households as hh, households_api, wake_tune
    user = _me(request)
    phrases = await asyncio.to_thread(_wake_phrases, request.app)
    hid = await _speaker_household(request.app)
    if not rbac.is_admin(user, "voice_tuning", household=hid):
        return web.json_response({"admin": False, "phrases": [{"phrase": p["phrase"], "agent": p["agent"]} for p in phrases]})
    name = hh.household_name(hh.read(households_api._env(request.app)), hid)
    return web.json_response({"admin": True, "household": hid, "household_name": name,
                              "phrases": await asyncio.to_thread(wake_tune.status, phrases)})


async def _wake_household(request: Any) -> Optional[str]:
    return await _speaker_household(request.app)


@rbac.require_admin("voice_tuning", body={"error": "admin_only", "message": "Only your household's admin can do this."},
                    who=lambda r: _me(r), household=_wake_household)
async def handle_wake_reset(request: Any) -> Any:
    from aiohttp import web
    from gateway import wake_tune
    user = _me(request)
    await asyncio.to_thread(wake_tune.reset)
    await _write_names(request.app)
    _audit(user, "wake_tuning_reset")
    return web.json_response({"ok": True})


def _audit(user: Mapping[str, Any], action: str, **meta: Any) -> None:
    try:
        import gateway.auth.db as auth_db
        auth_db.write_audit_log(user.get("id") or None, action, target_type="user", target_id=user.get("id") or None,
                                metadata={k: v for k, v in meta.items() if v is not None} or None)
    except Exception:
        pass


# ── in the background ────────────────────────────────────────────────────────────────────────

async def send_keep(app: Any) -> None:
    """Tell the speech-to-text container whether to hold commands' speech (someone opted in)."""
    if not await asyncio.to_thread(_available):
        return
    try:
        import aiohttp
        from gateway import stt_host
        key = await asyncio.to_thread(stt_host.token)
        keep = await asyncio.to_thread(anyone_opted_in)
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=STT_TIMEOUT_S)) as s:
            async with s.post(f"{stt_host.base_url()}/learn", json={"keep": keep},
                              headers={"Authorization": f"Bearer {key}"}) as r:
                r.raise_for_status()
    except Exception as e:
        logger.debug("voice learn: speech-to-text not told (%s)", type(e).__name__)


async def _write_names(app: Any) -> None:
    from gateway import agent_chat, wake_host
    runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
    if runtime is not None:
        await asyncio.to_thread(wake_host.write_names, runtime)


def prune_all(env: Optional[Mapping[str, str]] = None) -> int:
    folder = root(env) / "clips"
    return sum(prune(d.name, env) for d in folder.iterdir() if d.is_dir() and _USER.match(d.name)) if folder.is_dir() else 0


async def tick(app: Any, n: int) -> None:
    await send_keep(app)
    if n % 60 == 0:                                       # hourly: retention, and the wake words' tuning
        await asyncio.to_thread(prune_all)
        try:
            from gateway import wake_tune
            phrases = await asyncio.to_thread(_wake_phrases, app)
            steps = await asyncio.to_thread(wake_tune.tune, phrases) if phrases else []
            if steps:
                for s in steps:
                    logger.info("wake words: %s now threshold %s, boost %s (%s)", s["id"], s["threshold"], s["boost"], s["why"])
                await _write_names(app)
        except Exception as e:
            logger.warning("wake words: tuning failed: %s", type(e).__name__)


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    base = "/api/v2/voice-learn"
    app.router.add_get(base, handle_get)
    app.router.add_put(base, require_csrf(handle_put))
    app.router.add_delete(base + "/clips", require_csrf(handle_delete_all))
    app.router.add_get(base + "/clips/{id}/audio", handle_audio)
    app.router.add_patch(base + "/clips/{id}", require_csrf(handle_patch))
    app.router.add_delete(base + "/clips/{id}", require_csrf(handle_delete))
    app.router.add_post(base + "/clips/{id}/not-me", require_csrf(handle_not_me))
    app.router.add_delete(base + "/words/{key}", require_csrf(handle_remove_proposal))
    app.router.add_get(base + "/wake", handle_wake)
    app.router.add_post(base + "/wake/reset", require_csrf(handle_wake_reset))

    async def _start(_app: Any) -> None:
        async def loop() -> None:
            await asyncio.sleep(15)
            n = 0
            while True:
                try:
                    await tick(_app, n)
                except Exception as e:
                    logger.warning("voice learn: %s", type(e).__name__)
                n += 1
                await asyncio.sleep(60)
        _app["voice_learn_loop"] = asyncio.create_task(loop())

    async def _stop(_app: Any) -> None:
        task = _app.get("voice_learn_loop")
        if task:
            task.cancel()

    app.on_startup.append(_start)
    app.on_cleanup.append(_stop)
