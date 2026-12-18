"""Why a turn is running, as the gateway can tell (docs/turn-origin.md): tickets issued and logged; no service refuses anything for one.

The agents' ``logos-origin`` plugin asks for a ticket at the start of each turn (``op: origin`` on the fast-home door,
gateway/fast_home_api.py) and puts it on each gated tool call (infra/agent-plugins/logos-origin). This file decides the
origin the ticket carries (:meth:`Origins.claim`) and signs it (gateway/origin_ticket.py). In order:

1. **A run the gateway started itself** (the house speaker, the old dashboard chat, a noticeboard Accept, a parked routine
   step, the voice probe): the gateway registers the session id just before it starts the run (:func:`register_run`); the
   session's registered origin is the turn's.
2. **A helper** (a sub-agent: ``parent_session_id``): its parent's origin, when the parent has one issued, else ``unknown``.
3. **A timed job** (platform ``cron``): ``job:<name>`` only when Logos's own record of that job for that agent
   (gateway/job_records.py, written when ``up`` installs it) has the name **and** the fingerprint of the instructions the
   plugin read from the job it is running, and the time fits the schedule (:func:`job_records.plausible`; a manual run
   passes, a schedule that cannot be evaluated is not checked). Anything else is ``job:other`` with one fixed word why:
   ``no_record``, ``changed`` (the name is Logos's, the instructions are not) or ``off_time``. Only ever a job: what it
   says of itself can name it, never raise it. The evidence comes from inside the agent; see docs/turn-origin.md.
4. **A chat message** (Matrix: the plugin saw the event id, room and sender when hermes admitted it) **or a reaction**
   (❓, ❔, 🔁 or 🔄 on a message: the event of the reaction itself): the plugin sends the candidate events of the conversation
   (:data:`MAX_CANDIDATES` at most, the one whose words match first) and the gateway picks. It fetches each as the agent
   (``GET /rooms/{room}/event/{id}``), and the first that counts as a person's wins: its sender is one of the agent's
   people (their chat ids; no guessing from the name), it is at most :data:`EVENT_MAX_AGE_S` old, and no other
   session has claimed that event id. The same session may claim it again for :data:`RECLAIM_S` (a long turn's new ticket;
   a message re-sent after the model server was off). Claimed ids are kept (hashed) in ``origin-claims.json``. With no
   candidate that verifies, nothing is guessed: the turn is ``agent`` when a candidate came from any agent's account (this agent's own included),
   else ``unknown`` for the first candidate's reason.
5. Anything else: ``unknown``.

Every claim adds one line to ``origin-observe.jsonl`` beside the request records (:func:`clean` keeps only these fields):
``at``, ``agent``, ``origin`` (the kind), ``platform``, ``turn``; ``why`` (a fixed word: why it was ``unknown``, or for a
job one of ``no_record``, ``changed``, ``off_time``); for a job, ``job`` (its name when it is one of Logos's own, ``other``
for any other: :func:`job_label`; a ``job:probe`` row keeps ``probe``), ``verified``, ``timed`` and ``named`` (the name of
Logos's own job that did not match); ``whom`` (who asked), ``session``, ``how`` (:data:`HOW`: how the plugin found the
event that settled a person's chat turn), ``background`` (how many messages of a group's background a chat turn was given, docs/matrix-chat.md "Agents follow this group";
``-1``: the history could not be read) and ``renewal``. Never a message or a chat id.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, NamedTuple, Optional, Tuple

from gateway import job_records
from gateway import origin_ticket as ot
from gateway import voice_timing

logger = logging.getLogger(__name__)

FILE = "origin-observe.jsonl"
CLAIMS_FILE = "origin-claims.json"
KEEP_S = 14 * 86400
MAX_ROWS = 4000
KEY = "turn_origin"

EVENT_MAX_AGE_S = 12 * 3600       # a message queued while the model server was off is re-sent for up to 12 hours (logos-waitlist)
RECLAIM_S = 12 * 3600             # the same session may claim an event again for this long (a long turn, an outage re-send)
CLAIMS_KEEP_S = 24 * 3600         # what is kept to refuse a replay: longer than the age a claim can still pass
REGISTER_S = 12 * 3600            # a registered session id (a speaker's lasts all day: follow-ups reuse it)
MATRIX_WAIT_S = 8.0               # the plugin waits only a little longer for its ticket
MAX_REGISTERED = 2000
ROOM_S = 30.0                     # a room's members, asked of the chat server at most this often
MAX_CANDIDATES = 5                # events the plugin offers for one turn, and so the most chat-server fetches for it

KINDS = ("person", "speaker", "accepted", "routine", "job", "agent", "unknown")
#: Why a turn was ``unknown``, in fixed words (the observe log keeps nothing else about it).
WHY = ("no_event", "bad_event", "not_found", "matrix_down", "no_login", "replayed", "too_old", "sender_not_person",
       "parent_unknown", "bad_job")
#: How the plugin found the event a person's chat turn was settled by: the session's last event again, a message whose words
#: the turn holds, a person's reaction, or another recent unclaimed message. Shown on the origins page.
HOW = ("again", "words", "reaction", "recent")
#: Why a timed job was ``job:other`` and not one of Logos's own.
JOB_WHY = ("no_record", "changed", "off_time")
_AGENT = re.compile(r"[a-z0-9_-]{1,64}")
_EVENT = re.compile(r"\$[A-Za-z0-9_+/=:.-]{1,200}")
_ROOM = re.compile(r"![^\s/]{1,200}")
_DEVICE = re.compile(r"[^A-Za-z0-9_.:-]")
_WORD = re.compile(r"[a-z_]{1,24}")
_ID = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
_SESSION = re.compile(r"[A-Za-z0-9_.:@=+-]{1,120}")
_HEX = re.compile(r"[0-9a-f]{64}")
_AGENT_ACCOUNT = re.compile(r"@[a-z0-9_-]{1,64}-agent:[A-Za-z0-9_.:-]{1,100}")      # matrix_host: the account Logos made for an agent


class Claim(NamedTuple):
    origin: str
    may: Tuple[str, ...] = ()
    why: str = ""
    event: str = ""                 # the candidate event that settled it (for the plugin to mark taken)
    job: str = ""                   # a job's claimed name, when it is one of Logos's own (the log; never in the origin unless verified)
    verified: bool = False          # a job whose name and fingerprint match Logos's record (and whose time fits, when checked)
    timed: bool = False             # ... and the time was checked against the schedule
    how: str = ""                   # a person's chat turn: how the plugin found the event that settled it (:data:`HOW`)
    mixed: bool = False             # a household agent's chat turn in a room with a member who is not of its household


class Candidate(NamedTuple):
    event: str
    room: str
    reaction: bool = False          # the event is a person's reaction (m.reaction), not a message
    how: str = ""                   # how the plugin found it (:data:`HOW`); "" when the plugin sent no tag


def job_label(name: Any) -> str:
    """A timed job's name for the observe log: only one of Logos's own jobs (the managed jobs, the voice probe), else
    the fixed word ``other``. A name made up by a person or an agent never gets in."""
    try:
        from gateway import agent_runtime
        own = set(agent_runtime.MANAGED_JOBS) | {"probe"}
    except Exception:
        own = {"probe"}
    return str(name) if str(name or "") in own else "other"


# ── runs the gateway starts itself ─────────────────────────────────────────────────────────────────────────────

class Registry:
    """``(agent, session id)`` -> the origin of runs the gateway starts in that session. Threads and the loop share it."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self._by: Dict[Tuple[str, str], Tuple[str, Tuple[str, ...], float]] = {}
        self._lock = threading.Lock()

    def register(self, agent: str, session_id: str, origin: str, may: Any = (), ttl: float = REGISTER_S) -> None:
        now = self.clock()
        with self._lock:
            if len(self._by) >= MAX_REGISTERED:
                for k in [k for k, v in self._by.items() if v[2] <= now] or sorted(self._by, key=lambda k: self._by[k][2])[:200]:
                    self._by.pop(k, None)
            self._by[(agent, session_id)] = (origin, tuple(sorted({f for f in may if f in ot.FAMILIES})), now + ttl)

    def get(self, agent: str, session_id: str) -> Optional[Tuple[str, Tuple[str, ...]]]:
        with self._lock:
            got = self._by.get((agent, session_id))
            if got is not None and got[2] <= self.clock():
                self._by.pop((agent, session_id), None)
                return None
            return (got[0], got[1]) if got is not None else None


TURNS = Registry()


def device_origin(device: str) -> str:
    """``speaker:<device>`` for the speaker's id as Home Assistant gives it (``assist_satellite.kitchen``)."""
    dev = _DEVICE.sub("-", str(device or ""))[:60]
    return f"speaker:{dev}" if dev else "unknown"


def register_run(agent: str, session_id: str, origin: str, may: Any = ()) -> None:
    """Call just before the gateway starts a run in ``session_id``. Never raises: a run that cannot be registered is
    ``unknown``, never a failure of the run."""
    try:
        if agent and session_id and ot.ORIGIN.fullmatch(str(origin or "")):
            TURNS.register(str(agent), str(session_id), str(origin), may)
    except Exception as e:
        logger.info("turn origin: a run was not registered (%s)", type(e).__name__)


# ── the observe log ──────────────────────────────────────────────────────────────────────────────────────────────

def clean(row: Mapping[str, Any]) -> Dict[str, Any]:
    """Only the known keys and words: no message and no chat id can get in."""
    at = row.get("at")
    agent, turn, platform = str(row.get("agent") or ""), str(row.get("turn") or ""), str(row.get("platform") or "")
    out: Dict[str, Any] = {
        "at": round(float(at), 1) if isinstance(at, (int, float)) and not isinstance(at, bool) else round(time.time(), 1),
        "agent": agent if _AGENT.fullmatch(agent) else "",
        "origin": row.get("origin") if row.get("origin") in KINDS else "unknown",
        "platform": platform if _WORD.fullmatch(platform) else "",
        "turn": turn[:16] if _ID.fullmatch(turn[:16]) else ""}
    if row.get("why") in (JOB_WHY if out["origin"] == "job" else WHY):
        out["why"] = row["why"]
    if out["origin"] == "job":
        out["job"] = job_label(row.get("job"))
        if row.get("verified") is True:
            out["verified"] = True
            if row.get("timed") is True:
                out["timed"] = True
        elif row.get("named") and job_label(row.get("named")) != "other":
            out["named"] = job_label(row.get("named"))        # the job of Logos's own that did not match: which one
    # Who asked and in which session (the household's own record of its agents' turns; never what was said): the
    # person's username, the speaker, the noticeboard request or the routine, as the ticket's origin names it.
    whom, session = str(row.get("whom") or ""), str(row.get("session") or "")[:120]
    if out["origin"] in ("person", "speaker", "accepted", "routine") and _ID.fullmatch(whom):
        out["whom"] = whom
    if _SESSION.fullmatch(session):
        out["session"] = session
    if out["origin"] == "person" and row.get("how") in HOW:
        out["how"] = row["how"]
    bg = row.get("background")
    if out["origin"] == "person" and isinstance(bg, int) and not isinstance(bg, bool) and -1 <= bg <= 1000:
        out["background"] = bg
    if row.get("renewal") is True:
        out["renewal"] = True
    if row.get("mixed") is True:
        out["mixed"] = True             # a household agent's chat room had someone outside its household
    return out


class Observed(voice_timing.Timings):
    keep_s = KEEP_S
    max_rows = MAX_ROWS
    clean = staticmethod(clean)
    what = "turn origins"


def counts(rows: Any, agents: Any, now: Optional[float] = None) -> Dict[str, Any]:
    """The observe log as numbers for the Origins page (``GET /api/v2/permissions/origins``): for each of ``agents``
    (``[(name, display name)]``), the turns of the last day and week by kind, and for the week why turns were
    ``unknown``, how the person turns' events were found (``how``), which of Logos's own jobs ran and how many of them ran with instructions that were not Logos's
    (``changed``: jobs, not turns). A turn counts once, as its last ticket said (a retry after an
    ``unknown`` start shows as what it became); a renewal is not a turn. Only counts: no turn id, no person."""
    now = time.time() if now is None else now
    last: Dict[Tuple[str, str], Mapping[str, Any]] = {}
    loose: List[Mapping[str, Any]] = []
    for r in rows:
        if r["at"] < now - 7 * 86400:
            continue
        if r.get("turn"):
            if (r["agent"], r["turn"]) not in last or last[(r["agent"], r["turn"])]["at"] <= r["at"]:
                last[(r["agent"], r["turn"])] = r
        elif not r.get("renewal"):
            loose.append(r)
    turns = list(last.values()) + loose
    out = []
    for name, display in agents:
        mine = [r for r in turns if r["agent"] == name]

        def tally(of: Callable[[Mapping[str, Any]], str], rs: Any) -> Dict[str, int]:
            got: Dict[str, int] = {}
            for r in rs:
                key = of(r)
                if key:
                    got[key] = got.get(key, 0) + 1
            return got
        out.append({"name": name, "display_name": display,
                    "day": tally(lambda r: r["origin"], [r for r in mine if r["at"] >= now - 86400]),
                    "week": tally(lambda r: r["origin"], mine),
                    "why": tally(lambda r: r.get("why", "") if r["origin"] == "unknown" else "", mine),
                    "jobs": tally(lambda r: r.get("job", "") if r["origin"] == "job" else "", mine),
                    "how": tally(lambda r: r.get("how", "") if r["origin"] == "person" else "", mine),
                    "changed": len({r["named"] for r in mine if r["origin"] == "job" and r.get("why") == "changed" and r.get("named")})})
    return {"kinds": list(KINDS), "agents": out}


# ── deciding ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _digest(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:32]


class Origins:
    """What decides, signs and logs. ``people(agent)`` -> ``{chat id: username}`` of the people the agent serves;
    ``fetch(agent, room, event)`` -> the Matrix event's JSON (``errcode`` when the server said no) or raises OSError
    when it cannot be reached. Blocking: call from a thread."""

    def __init__(self, env: Mapping[str, str], folder: Path, people: Callable[[str], Dict[str, str]],
                 fetch: Callable[[str, str, str], Dict[str, Any]], key: Optional[Callable[[], bytes]] = None,
                 registry: Optional[Registry] = None, clock: Callable[[], float] = time.time,
                 observed: Optional[Observed] = None, jobs: Optional[job_records.JobRecords] = None,
                 mixed: Optional[Callable[[str, str], bool]] = None) -> None:
        self.env, self.people, self.fetch, self.clock = env, people, fetch, clock
        self.mixed = mixed                  # (agent, room) -> whether a household agent's room has a member of no household of its own
        self._rooms: Dict[Tuple[str, str], Tuple[float, bool]] = {}
        self.registry = registry or TURNS
        self._key = key
        self._derived: Optional[bytes] = None
        self._seen: Optional[Tuple[int, int, int]] = None      # the alert key file's identity when the key was derived
        self.path = Path(folder) / CLAIMS_FILE
        self.observed = observed if observed is not None else Observed(Path(folder) / FILE)
        self._lock = threading.Lock()
        self.jobs = jobs if jobs is not None else job_records.JobRecords(folder, clock)
        self._issued: Dict[Tuple[str, str], Tuple[str, Tuple[str, ...], float, bool]] = {}     # (agent, session) -> its last turn's origin
        self._claims: Dict[str, Dict[str, Any]] = self._load()

    # the key
    def signing_key(self) -> bytes:
        """The ticket key, made again when the alert key's file is replaced (``logos-rotate alert-key``): checked by its
        inode and modification time, so a running gateway signs with the new key from then on."""
        if self._key is not None:
            return ot.key_for(self._key())
        from gateway import alert_text
        try:
            st = alert_text.key_path(self.env).stat()
            seen = (st.st_ino, st.st_mtime_ns, st.st_size)
        except OSError:
            seen = None
        if self._derived is None or seen != self._seen:
            self._derived = ot.key_for(alert_text.key(self.env))
            self._seen = seen
        return self._derived

    # the claimed event ids: hashed, so the file holds no chat id and no session id
    def _load(self) -> Dict[str, Dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}
        cut = self.clock() - CLAIMS_KEEP_S
        return {k: v for k, v in (data.items() if isinstance(data, dict) else ())
                if isinstance(v, dict) and isinstance(v.get("at"), (int, float)) and v["at"] >= cut
                and isinstance(v.get("s"), str) and isinstance(v.get("o"), str)}

    def _save(self) -> None:
        """Call with the lock held. A claim that cannot be written is still held in memory."""
        cut = self.clock() - CLAIMS_KEEP_S
        self._claims = {k: v for k, v in self._claims.items() if v["at"] >= cut}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._claims))
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except OSError as e:
            logger.info("turn origin: claims not kept (%s)", type(e).__name__)

    def claim(self, agent: str, session_id: str = "", turn: str = "", platform: str = "", parent: str = "",
              event_id: str = "", room: str = "", job: str = "", events: Any = (), evidence: Optional[Mapping[str, Any]] = None
              ) -> Claim:
        """The origin of one turn, from what the agent's plugin saw (see this file's words). ``events``: the candidate
        events (:class:`Candidate`); ``event_id`` and ``room`` alone are one candidate. ``evidence``: for a timed job, what
        the plugin read of the job it runs (``id``, ``fingerprint``, ``source``, ``scheduled``)."""
        agent, session_id, platform = str(agent), str(session_id or "")[:200], str(platform or "").lower()
        now = self.clock()
        got = self.registry.get(agent, session_id) if session_id else None
        if got is not None:
            return Claim(got[0], got[1])
        if parent:
            up = self._issued.get((agent, str(parent)[:200]))
            if up is not None and now - up[2] <= RECLAIM_S and up[0] != "unknown":
                return Claim(up[0], up[1], mixed=up[3])
            return Claim("unknown", (), "parent_unknown")
        if platform == "cron":                              # never more than a job, whatever it says of itself
            return self._job(agent, str(job or "")[:64], evidence or {}, now)
        cands = [c for c in events if isinstance(c, Candidate)] or ([Candidate(str(event_id), str(room))] if event_id or room else [])
        if cands:
            return self._matrix(agent, session_id, cands)
        return Claim("unknown", (), "no_event")

    def _job(self, agent: str, name: str, evidence: Mapping[str, Any], now: float) -> Claim:
        """A timed job: ``job:<name>`` only for one of Logos's own that matches its record (see this file's words)."""
        rec = self.jobs.own(agent, name) if _ID.fullmatch(name) else None
        if rec is None:
            return Claim("job:other", (), "no_record")
        fp = str(evidence.get("fingerprint") or "")
        if not _HEX.fullmatch(fp):                          # nothing to compare (the plugin sent no fingerprint): not a match, not a change
            return Claim("job:other", (), "no_record")
        if fp != rec.get("fingerprint"):
            return Claim("job:other", (), "changed", job=name)
        ok, checked = job_records.plausible(rec, str(evidence.get("source") or ""), evidence.get("scheduled"), now)
        if not ok:
            return Claim("job:other", (), "off_time", job=name)
        return Claim(f"job:{name}", job=name, verified=True, timed=checked)

    def _matrix(self, agent: str, session_id: str, cands: List[Candidate]) -> Claim:
        """The first candidate that is a person's, not claimed by another session; else (no guessing) what the first said."""
        seen: set = set()
        first: Optional[Claim] = None
        other: Optional[Claim] = None
        for c in cands:
            if (c.event, c.room) in seen:
                continue
            seen.add((c.event, c.room))
            if len(seen) > MAX_CANDIDATES:
                break
            got = self._verify(agent, session_id, c)
            if got.origin.startswith("person:"):
                return got._replace(event=c.event, how=c.how if c.how in HOW else "", mixed=self._mixed(agent, c.room))
            if got.origin == "agent" and other is None:
                other = got
            first = first or got
        return other or first or Claim("unknown", (), "no_event")

    def _verify(self, agent: str, session_id: str, cand: Candidate) -> Claim:
        event_id, room = cand.event, cand.room
        if not (_EVENT.fullmatch(event_id) and _ROOM.fullmatch(room) and session_id):
            return Claim("unknown", (), "bad_event")
        now, ek, sk = self.clock(), _digest(agent, event_id), _digest(agent, session_id)
        with self._lock:
            prior = self._claims.get(ek)
        verdict = self._prior(prior, sk, now)
        if verdict is not None:
            return verdict
        try:
            ev = self.fetch(agent, room, event_id)
        except RuntimeError:
            return Claim("unknown", (), "no_login")
        except Exception:
            return Claim("unknown", (), "matrix_down")
        if not isinstance(ev, dict) or ev.get("errcode") or not ev.get("sender"):
            return Claim("unknown", (), "not_found" if isinstance(ev, dict) and ev.get("errcode") in ("M_NOT_FOUND", "M_FORBIDDEN") else "matrix_down")
        ts = ev.get("origin_server_ts")
        if ev.get("room_id") != room or isinstance(ts, bool) or not isinstance(ts, (int, float)) or ts / 1000.0 > now + 300:
            return Claim("unknown", (), "bad_event")
        if (ev.get("type") == "m.reaction") != cand.reaction:      # a reaction is offered as one, a message is not one
            return Claim("unknown", (), "bad_event")
        if now - ts / 1000.0 > EVENT_MAX_AGE_S:
            return Claim("unknown", (), "too_old")
        sender = str(ev["sender"])
        try:
            who = self.people(agent).get(sender)
        except Exception:                                   # the agent's definition could not be read: nobody is vouched for
            who = None
        if not who:
            return Claim("agent") if _AGENT_ACCOUNT.fullmatch(sender) else Claim("unknown", (), "sender_not_person")
        origin = f"person:{who}"
        with self._lock:
            prior = self._claims.get(ek)                   # another turn may have claimed it while the event was fetched
            verdict = self._prior(prior, sk, now)
            if verdict is not None:
                return verdict
            self._claims[ek] = {"s": sk, "at": now, "o": origin}
            self._save()
        return Claim(origin)

    def _mixed(self, agent: str, room: str) -> bool:
        """Whether a household agent's room holds someone outside its household (kept for :data:`ROOM_S`). Anything that
        cannot be told is yes."""
        if self.mixed is None:
            return False
        now = self.clock()
        with self._lock:
            hit = self._rooms.get((agent, room))
        if hit and now - hit[0] < ROOM_S:
            return hit[1]
        try:
            got = bool(self.mixed(agent, room))
        except Exception:
            got = True
        with self._lock:
            self._rooms[(agent, room)] = (now, got)
        return got

    def _prior(self, prior: Optional[Mapping[str, Any]], session_key: str, now: float) -> Optional[Claim]:
        """What an earlier claim of the same event settles: None when there was none."""
        if prior is None:
            return None
        if prior["s"] != session_key:
            return Claim("unknown", (), "replayed")
        if now - prior["at"] > RECLAIM_S:
            return Claim("unknown", (), "too_old")
        return Claim(prior["o"])

    # the ticket
    def issue(self, agent: str, session_id: str = "", turn: str = "", platform: str = "", parent: str = "",
              event_id: str = "", room: str = "", renewal: bool = False, job: str = "", events: Any = (),
              evidence: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
        """``{"ticket", "exp", "kind"}`` (and ``event``: the candidate that settled it) for one turn, and one line in the
        observe log."""
        return self.ticket(agent, self.claim(agent, session_id, turn, platform, parent, event_id, room, job, events, evidence), session_id, turn,
                           platform, renewal)

    def ticket(self, agent: str, got: Claim, session_id: str = "", turn: str = "", platform: str = "",
               renewal: bool = False, background: Optional[int] = None) -> Dict[str, Any]:
        now = self.clock()
        if session_id:
            with self._lock:
                if len(self._issued) > 1000:
                    for k in sorted(self._issued, key=lambda k: self._issued[k][2])[:200]:
                        self._issued.pop(k, None)
                self._issued[(agent, str(session_id)[:200])] = (got.origin, got.may, now, got.mixed)
        ticket = ot.sign(self.signing_key(), agent, got.origin, turn, got.may, now=now, mixed=got.mixed)
        kind = ot.kind_of(got.origin)
        self.observed.add({"at": now, "agent": agent, "origin": kind, "platform": platform, "turn": turn,
                           "why": got.why, "renewal": renewal, "job": got.origin.partition(":")[2] if kind == "job" else "",
                           "verified": got.verified, "timed": got.timed, "named": got.job if got.why else "",
                           "whom": got.origin.partition(":")[2], "session": session_id, "how": got.how, "background": background,
                           "mixed": got.mixed})
        return {"ticket": ticket, "exp": int(now + ot.TTL_S), "kind": kind, **({"event": got.event} if got.event else {})}


# ── the gateway's own wiring ────────────────────────────────────────────────────────────────────────────────────────

def of(app: Any) -> Origins:
    """The app's :class:`Origins`, made when first asked (from the fast-home door's FastHome, which has the household's
    definitions and the runtime)."""
    got = app.get(KEY)
    if got is not None:
        return got
    from gateway import agent_chat, households as hh, request_record, speaker_private
    fast = app["fast_home"]
    records = app.get(request_record.KEY)
    folder = Path(records.path).parent if records is not None and getattr(records, "path", None) else voice_timing.home(fast.env)
    matrix: Dict[str, Any] = {}

    def client() -> Any:
        if "m" not in matrix:
            matrix["m"] = speaker_private.Matrix(fast.runtime_of())
        return matrix["m"]

    def people(agent: str) -> Dict[str, str]:
        """``{chat id: username}`` of the agent's people: the id their agent's definition says, else the one their username
        makes (a person set up by hand has no ``person:`` block)."""
        owners = agent_chat.owners_of(fast.definition(agent) or {})
        ids = hh.chat_ids(fast.env)
        users = list(hh.person_matrix_ids(fast.env)) if owners is None else list(owners)
        return {i: u for u in users for i in ids(u)}

    def fetch(agent: str, room: str, event_id: str) -> Dict[str, Any]:
        q = lambda s: urllib.parse.quote(s, safe="")                  # noqa: E731
        return client().call(agent, f"/_matrix/client/v3/rooms/{q(room)}/event/{q(event_id)}")

    def mixed(agent: str, room: str) -> bool:
        """A household agent's room has a member (joined, invited or knocking) who is not of its household: not one of its
        people, not the agent, not the own agent of a person of the household (an agent all of whose owners are household
        people: that person reads the room anyway). A bot, another household's person or agent, a person no longer an
        owner: outside. Not told (the chat server did not say): yes."""
        d = fast.definition(agent) or {}
        if d.get("role") != "household":
            return False
        got = client().members(agent, room)
        if got is None:
            return True
        uid = client().login(agent)[0]
        home = set(agent_chat.owners_of(d) or [])
        ok = set(people(agent)) | {uid}
        rt = fast.runtime_of()
        for name in (rt.defined() if rt is not None else []):
            mine = agent_chat.owners_of(fast.definition(name) or {})
            if mine and home and set(mine) <= home:
                ok.add(f"@{name}-agent:{uid.partition(':')[2]}")
        return any(u not in ok for u, state in got.items() if state in ("join", "invite", "knock"))

    app[KEY] = Origins(fast.env, folder, people, fetch, mixed=mixed)
    return app[KEY]


async def door(app: Any, agent: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """``op: origin`` (gateway/fast_home_api.py ``handle_agent``, which has checked the agent's token): the ticket for
    one turn. Blocking work (the chat server, the files) is done off the loop; a slow chat server gives ``unknown``."""
    s = lambda k, n=200: str(body.get(k) or "")[:n]                     # noqa: E731
    args = dict(session_id=s("session_id"), turn=s("turn", 64), platform=s("platform", 24), parent=s("parent_session_id"),
                event_id=s("event_id", 260), room=s("room", 260), renewal=body.get("renew") is True, job=s("job", 64),
                events=candidates(body.get("events")),
                evidence={"id": s("job_id", 64), "fingerprint": s("fingerprint", 64), "source": s("source", 24),
                          "scheduled": s("scheduled_instant", 40)})
    origins = of(app)
    deciding = asyncio.ensure_future(asyncio.to_thread(
        origins.claim, agent, args["session_id"], args["turn"], args["platform"], args["parent"], args["event_id"], args["room"], args["job"],
        args["events"], args["evidence"]))
    deciding.add_done_callback(lambda f: f.cancelled() or f.exception())      # finished late, it still records its claim
    try:
        got = await asyncio.wait_for(asyncio.shield(deciding), MATRIX_WAIT_S)
    except asyncio.TimeoutError:
        logger.info("turn origin: the chat server was slow; the turn's ticket is unknown")
        got = Claim("unknown", (), "matrix_down")
    background = body.get("background")
    background = background if isinstance(background, int) and not isinstance(background, bool) else None
    return await asyncio.to_thread(origins.ticket, agent, got, args["session_id"], args["turn"], args["platform"], args["renewal"], background)


def candidates(raw: Any) -> List[Candidate]:
    """The plugin's candidate events, as sent: ``[{"event", "room", "reaction"?}]``, at most :data:`MAX_CANDIDATES`."""
    out: List[Candidate] = []
    for item in (raw if isinstance(raw, list) else [])[:MAX_CANDIDATES]:
        if isinstance(item, Mapping):
            out.append(Candidate(str(item.get("event") or "")[:260], str(item.get("room") or "")[:260], item.get("reaction") is True,
                             str(item.get("how") or "")[:16]))
    return out
