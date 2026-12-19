"""logos-origin: why a turn is running, as a signed ticket on the calls that change things (docs/turn-origin.md).

Three hooks, none of which raises. They wait for Logos's answer, up to :data:`TIMEOUT` for each ask:

- ``post_gateway_admission``: remembers each chat message hermes lets in (its Matrix event id, the room and who sent it), by
  conversation; for a turn a reaction started (logos-reactions), the reaction's own event stands for the message. It
  answers nothing, so a message goes on exactly as before.
- ``pre_llm_call``: at the start of a turn asks Logos for the turn's ticket (``op: origin`` on the one door the sandbox may
  reach, the same as logos-fast-home), sending the session and turn, the platform, the parent session of a helper, and for
  a chat turn the candidate events of the conversation (at most :data:`MAX_CANDIDATES`: the session's last one again when the turn
  re-sends it, then the ones whose words match the turn, then the others not taken). Logos checks each event itself, as the agent, picks the first that is one
  of the agent's people's, and decides the origin; the plugin guesses nothing and only reports what it saw. For a
  scheduled job (platform ``cron``) what it reports is the job's id and name, the fingerprint of the instructions it
  is running (:func:`fingerprint` of the job as hermes holds it, ``cron.jobs.get_job``: the stored prompt and script
  names, not the turn's message, which has more around it), where the run came from (``source``) and the occurrence it
  was started for (``scheduled_instant``). Logos compares them with its own record of the job.
- ``pre_tool_call``: on the calls that change things (:data:`MCP_GATED`, :data:`PLUGIN_GATED`; and the one read in
  :data:`MCP_TICKETED`, the calendar's ``list_events``) puts the ticket in the
  call's ``_origin`` argument, **replacing whatever the model wrote there**; with no ticket it sets ``_origin`` to "" so a
  model cannot supply one. A turn that outlasts its ticket asks for a new one (the same session and turn); a turn whose
  ticket was ``unknown``, or has none, asks again after :data:`RETRY_UNKNOWN_S`, at the next gated call.

The services take the argument off and ignore it. Nothing here logs a message.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.request

import sys as _sys
_HERE = __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))
if _HERE not in _sys.path:                     # logos_note.py sits beside the plugins (infra/agent-plugins)
    _sys.path.insert(0, _HERE)
from logos_note import peek_background, take_reaction, without_notes  # noqa: E402

logger = logging.getLogger("logos.origin")
HOME = os.environ.get("HERMES_HOME", "/opt/data")
TOKEN_ENV, URL_ENV, AGENT_ENV = "LOGOS_FAST_HOME_TOKEN", "LOGOS_FAST_HOME_URL", "LOGOS_AGENT_NAME"
TIMEOUT = 5.0            # a turn waits this long at most for Logos's answer; without it, the turn goes on with no ticket
RENEW_S = 120            # a ticket with less left than this is asked for again (Logos: TTL 600 s)
RETRY_UNKNOWN_S = 15     # an ``unknown`` ticket, or none, is asked for again after this long, at the next gated call
KEEP = 300               # tickets and events kept in memory
EVENT_KEEP_S = 12 * 3600 # an admitted message that no turn has claimed is forgotten after this
LATE_S = 1800            # an admitted message whose words do not match the turn is still a candidate when this recent
MAX_CANDIDATES = 5       # events offered to Logos for one turn (it checks each with the chat server)
ARG = "_origin"

#: The calls that change things: server -> tools, as hermes names them (``mcp__house__set_lights``).
MCP_GATED = {
    "house": ("set_lights", "activate_scene", "set_switches", "clean_rooms", "vacuum_control", "control_device", "add_items", "create_list",
              "change_item", "move_item", "tick_items", "remove_items", "move_list", "delete_list"),
    "calendar": ("add_event", "update_event", "cancel_event", "protect_rest", "accept_draft", "undo_draft"),
    "noticeboard": ("send_message",),          # an answer is send_message with kind "answer"; the services decide on the kind
}
#: Reads that carry the ticket too: the calendar service gives the household agent its people's calendars in full only on a
#: call whose ticket says a person (or the speaker) asked in a chat of the household's own people (docs/calendar.md).
MCP_TICKETED = {"calendar": ("list_events",)}
#: Logos's own tools in logos-fast-home: timers and routines, served by the gateway; the ticket goes to it in the body.
PLUGIN_GATED = ("set_timer", "cancel_timer", "create_routine", "change_routine", "delete_routine")

_lock = threading.Lock()
_admitted: dict = {}     # conversation key -> [{"event", "room", "sender", "key", "at", "used", "reaction"}], oldest first
_last: dict = {}         # session id -> the event its last turn took (a re-sent message is the same event)
_turns: dict = {}        # (session id, turn id) -> {"platform", "parent", "job", "cands", "hit", "event", "room", "reaction", "how", "ticket", "exp", "kind", "at", "asked"}
_conf: dict = {"at": 0.0, "got": {}}


def settings() -> dict:
    now = time.monotonic()
    if _conf["at"] and now - _conf["at"] < 60:
        return _conf["got"]
    got = {k: os.environ.get(k, "") for k in (TOKEN_ENV, URL_ENV, AGENT_ENV)}
    if not all(got.values()):
        try:
            with open(os.path.join(HOME, ".env"), encoding="utf-8") as f:
                for line in f:
                    k, _, v = line.strip().partition("=")
                    if k in got and not got[k]:
                        got[k] = v
        except OSError:
            pass
    _conf.update(at=now, got=got if all(got.values()) else {})
    return got


def _post(body: dict) -> dict:
    conf = settings()
    if not all(conf.get(k) for k in (TOKEN_ENV, URL_ENV, AGENT_ENV)):
        return {}
    req = urllib.request.Request(conf[URL_ENV], data=json.dumps({**body, "agent": conf[AGENT_ENV]}).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + conf[TOKEN_ENV]})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            out = json.loads(r.read() or b"{}")
        return out if isinstance(out, dict) else {}
    except (urllib.error.URLError, OSError, ValueError) as e:
        logger.info("origin: Logos did not answer (%s)", type(e).__name__)
        return {}


def _key(text) -> str:
    """A message's words, evened out, to tell which admitted message a turn answers (never kept or sent)."""
    return " ".join(without_notes(text if isinstance(text, str) else "").lower().split())[:2000]


def gated(tool_name) -> bool:
    """Whether this call carries a ticket (``mcp__house__set_lights``, ``set_timer``)."""
    name = str(tool_name or "")
    if name in PLUGIN_GATED:
        return True
    for server, tools in (*MCP_GATED.items(), *MCP_TICKETED.items()):
        prefix = f"mcp__{server}__"
        if name.startswith(prefix) and name[len(prefix):] in tools:
            return True
    return False


# ── the chat: what was admitted ──────────────────────────────────────────────────────────────────────────────────

def _runner():
    try:
        import gateway.run as gr
        return gr._gateway_runner_ref()
    except Exception:
        return None


def session_key(session_id: str) -> str:
    """hermes's key of the conversation this session is of ("" when it has none: a scheduled run, a request from Logos)."""
    store = getattr(_runner(), "session_store", None)
    try:
        for e in (store.list_sessions() if store is not None else []):
            if str(getattr(e, "session_id", "") or "") == session_id:
                return str(getattr(e, "session_key", "") or "")
    except Exception:
        pass
    return ""


async def admitted(session_key=None, platform=None, source=None, message_id=None, text=None, **_):
    """``post_gateway_admission``: remember the message (never consume it: always None)."""
    try:
        source = source if isinstance(source, dict) else {}
        event, room = str(message_id or ""), str(source.get("chat_id") or "")
        if str(platform or "") != "matrix" or not session_key or not event.startswith("$") or not room:
            return None
        now = time.time()
        reaction = take_reaction(room, event)          # a turn a person's reaction started: the reaction is the event to check
        with _lock:
            rows = [r for r in _admitted.get(str(session_key), []) if now - r["at"] < EVENT_KEEP_S and r["event"] != (reaction or event)]
            rows.append({"event": reaction or event, "room": room, "sender": str(source.get("user_id") or ""), "key": _key(text),
                         "at": now, "used": False, "reaction": bool(reaction)})
            _admitted[str(session_key)] = rows[-20:]
            if len(_admitted) > KEEP:
                for k in sorted(_admitted, key=lambda k: _admitted[k][-1]["at"])[:len(_admitted) - KEEP]:
                    _admitted.pop(k, None)
    except Exception:
        logger.info("origin: an admitted message was not noted", exc_info=True)
    return None


def _candidates(session_id: str, user_message) -> tuple:
    """The admitted messages this turn may answer, for Logos to check: ``([{"event", "room", "reaction", "how"}], [events whose
    words the turn holds])``; ``how`` is one fixed word for how it was found: ``again`` (the session's last one), ``reaction``
    (a person's reaction), ``words`` (its words match the turn) or ``recent`` (the rest). First the session's last one again when the turn re-sends it (an outage's retry), then the messages
    whose words the turn begins with or holds, newest first, then the others not taken and recent, oldest first; at most
    :data:`MAX_CANDIDATES`. Nothing is taken here: Logos says which one it was (:func:`_took`). Empty when there is none."""
    key, now = _key(user_message), time.time()
    conv = session_key(session_id)
    with _lock:
        rows = [r for r in _admitted.get(conv, []) if now - r["at"] < EVENT_KEEP_S] if conv else []
        pool = [r for r in rows if not r["used"]]
        hit = [r for r in reversed(pool) if r["key"] and r["key"] in key]
        rest = [r for r in pool if r not in hit and now - r["at"] < LATE_S]
        last = _last.get(session_id)
        again = [dict(last)] if last and key and last["key"] == key and now - last["at"] < EVENT_KEEP_S else []
        out, seen = [], set()
        for how, group in (("again", again), ("words", hit), ("recent", rest)):
            for r in group:
                if r["event"] not in seen and len(out) < MAX_CANDIDATES:
                    seen.add(r["event"])
                    tag = how if how == "again" else "reaction" if r.get("reaction") else how
                    out.append({"event": r["event"], "room": r["room"], "reaction": bool(r.get("reaction")), "how": tag})
        return out, [r["event"] for r in hit]


def _took(session_id: str, turn: dict, event: str) -> None:
    """Logos picked ``event`` of the candidates: it is taken (with the other messages the turn's words matched, as a batch
    of one request), and a re-send of the turn's words is the same event. Call with the lock held."""
    pick = next((c for c in turn["cands"] if c["event"] == event), None)
    if pick is None:
        return
    turn.update(event=pick["event"], room=pick["room"], reaction=pick["reaction"], how=pick.get("how", ""))
    now = time.time()
    taken = set(turn["hit"] if event in turn["hit"] else [event])
    for rows in _admitted.values():
        for r in rows:
            if r["event"] in taken:
                r["used"] = True
                if r["event"] == event:
                    _last[session_id] = dict(r)
    if len(_last) > KEEP:
        for k in sorted(_last, key=lambda k: _last[k]["at"])[:len(_last) - KEEP]:
            _last.pop(k, None)


# ── the ticket ───────────────────────────────────────────────────────────────────────────────────────────────────

def _ask(session_id: str, turn_id: str, renew: bool) -> None:
    """Ask Logos for this turn's ticket and keep the answer. Never raises. No lock is held while waiting."""
    with _lock:
        turn = _turns.get((session_id, turn_id))
        if turn is None:
            return
        turn["asked"] = time.monotonic()
        # The event Logos picked before is the only one asked about again; before one is picked, every candidate.
        events = [{"event": turn["event"], "room": turn["room"], "reaction": turn["reaction"], "how": turn["how"]}] if turn["event"] else list(turn["cands"])
        body = {"op": "origin", "session_id": session_id, "turn": turn_id, "platform": turn["platform"], **(turn.get("job") or {}),
                "parent_session_id": turn["parent"], "events": events, "renew": renew}
        if turn.get("background") is not None:           # logos-group-follow: how many messages of background the turn had (-1: unread)
            body["background"] = turn["background"]
    out = _post(body)
    ticket = out.get("ticket")
    if not isinstance(ticket, str) or not ticket:
        return
    with _lock:
        turn = _turns.get((session_id, turn_id))
        if turn is not None:
            turn.update(ticket=ticket, exp=float(out.get("exp") or 0), kind=str(out.get("kind") or ""), at=time.time())
            if isinstance(out.get("event"), str) and out["event"] and not turn["event"]:
                _took(session_id, turn, out["event"])


def fingerprint(prompt="", script="", monitor_script="") -> str:
    """sha256 of a job's instructions: its prompt (stripped, as hermes keeps it) and the names of its scripts. The same
    as gateway/job_records.py ``fingerprint`` (a test holds them together)."""
    parts = [str(prompt or "").strip(), str(script or "").strip(), str(monitor_script or "").strip()]
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()


def _word(value, n=64) -> str:
    return re.sub(r"[^A-Za-z0-9_.:+-]", "-", str(value or ""))[:n]


def _job() -> dict:
    """What hermes says of the scheduled run this turn is: ``{"job", "job_id", "fingerprint", "source", "scheduled_instant"}``
    ({} outside one). The name, id, source and instant are the runtime's own record of the run
    (``cron.execution_identity``); the fingerprint is of the job definition hermes holds for that id (``cron.jobs.get_job``),
    "" when it cannot be read. Never raises."""
    try:
        from cron.execution_identity import current_cron_execution
        now = current_cron_execution()
    except Exception:
        return {}
    if now is None:
        return {}
    job_id = str(getattr(now, "job_id", "") or "")
    got = ""
    try:
        from cron.jobs import get_job
        job = get_job(job_id) or {}
        if job:
            got = fingerprint(job.get("prompt"), job.get("script"), job.get("monitor_script"))
    except Exception:
        got = ""
    return {"job": _word(getattr(now, "job_name", "") or job_id), "job_id": _word(job_id), "fingerprint": got,
            "source": _word(getattr(now, "source", ""), 24), "scheduled_instant": str(getattr(now, "scheduled_instant", "") or "")[:40]}


def turn_starts(session_id=None, turn_id=None, user_message=None, platform=None, parent_session_id=None, **_):
    """``pre_llm_call``: note the turn and ask Logos for its ticket. Adds nothing to the turn."""
    try:
        if not session_id or not settings():
            return None
        sid, tid, platform = str(session_id), str(turn_id or ""), str(platform or "")
        parent = str(parent_session_id or "")
        cands, hit = _candidates(sid, user_message) if platform == "matrix" and not parent else ([], [])
        job = _job() if platform == "cron" else {}
        background = peek_background(session_key(sid)) if platform == "matrix" and not parent else None
        with _lock:
            _turns[(sid, tid)] = {"background": background, "platform": platform, "parent": parent, "job": job, "cands": cands, "hit": hit, "event": "",
                                  "room": "", "reaction": False, "how": "", "ticket": "", "exp": 0.0, "kind": "", "at": 0.0, "asked": 0.0}
            if len(_turns) > KEEP:
                for k in sorted(_turns, key=lambda k: _turns[k]["asked"])[:len(_turns) - KEEP]:
                    _turns.pop(k, None)
        _ask(sid, tid, False)
    except Exception:
        logger.info("origin: a turn's ticket was not asked for", exc_info=True)
    return None


def ticket_for(session_id: str, turn_id: str) -> str:
    """This turn's ticket, asked for again when it has little left (or was ``unknown``, or never came) and the last ask
    was a while ago; "" when there is none that is still good. Never raises."""
    key, now = (session_id, turn_id), time.time()
    with _lock:
        turn = _turns.get(key)
        if turn is None:                      # a turn whose start was not seen: Logos is told only what is known
            turn = _turns[key] = {"platform": "", "parent": "", "job": {}, "cands": [], "hit": [], "event": "", "room": "",
                                  "reaction": False, "how": "", "ticket": "", "exp": 0.0, "kind": "", "at": 0.0, "asked": 0.0}
        left = turn["exp"] - now
        waited = time.monotonic() - turn["asked"] > RETRY_UNKNOWN_S          # never one wait after another on every call
        again = waited and (not turn["ticket"] or left < RENEW_S or (turn["kind"] == "unknown" and now - turn["at"] > RETRY_UNKNOWN_S))
        renew = bool(turn["ticket"])
    if again:
        _ask(session_id, turn_id, renew)
    with _lock:
        turn = _turns.get(key) or {}
        return turn["ticket"] if turn.get("ticket") and turn["exp"] > time.time() else ""


def before_tool(tool_name=None, args=None, session_id=None, turn_id=None, **_):
    """``pre_tool_call``: on a gated call, ``_origin`` is the turn's ticket (or "" when there is none), whatever the model
    wrote. Never blocks."""
    if not gated(tool_name):
        return None
    ticket = ""
    try:
        if session_id:
            ticket = ticket_for(str(session_id), str(turn_id or ""))
    except Exception:
        logger.info("origin: no ticket for a call", exc_info=True)
    return {"action": "modify", "args": {ARG: ticket}}


def register(ctx):
    ctx.register_hook("post_gateway_admission", admitted)
    ctx.register_hook("pre_llm_call", turn_starts)
    ctx.register_hook("pre_tool_call", before_tool)
