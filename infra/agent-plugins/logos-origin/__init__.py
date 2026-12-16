"""logos-origin: why a turn is running, as a signed ticket on the calls that change things (docs/turn-origin.md).

Three hooks, none of which ever blocks or raises:

- ``post_gateway_admission``: remembers each chat message hermes lets in (its Matrix event id, the room and who sent it), by
  conversation. It answers nothing, so a message goes on exactly as before.
- ``pre_llm_call``: at the start of a turn asks Logos for the turn's ticket (``op: origin`` on the one door the sandbox may
  reach, the same as logos-fast-home), sending the session and turn, the platform, the parent session of a helper, and for
  a chat message the event id and room of the message the turn answers. Logos checks the event itself, as the agent, and
  decides the origin; the plugin only reports what it saw.
- ``pre_tool_call``: on the calls that change things (:data:`MCP_GATED`, :data:`PLUGIN_GATED`) puts the ticket in the
  call's ``_origin`` argument, **replacing whatever the model wrote there**; with no ticket it sets ``_origin`` to "" so a
  model cannot supply one. A turn that outlasts its ticket asks for a new one (the same session and turn); a turn whose
  ticket was ``unknown`` because Logos could not tell yet asks again now and then.

The services take the argument off and ignore it. Nothing here logs a message.
"""
from __future__ import annotations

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
from logos_note import without_notes  # noqa: E402

logger = logging.getLogger("logos.origin")
HOME = os.environ.get("HERMES_HOME", "/opt/data")
TOKEN_ENV, URL_ENV, AGENT_ENV = "LOGOS_FAST_HOME_TOKEN", "LOGOS_FAST_HOME_URL", "LOGOS_AGENT_NAME"
TIMEOUT = 5.0            # a turn waits this long at most for Logos's answer; without it, the turn goes on with no ticket
RENEW_S = 120            # a ticket with less left than this is asked for again (Logos: TTL 600 s)
RETRY_UNKNOWN_S = 15     # an ``unknown`` ticket, or none, is asked for again after this long, at the next gated call
KEEP = 300               # tickets and events kept in memory
EVENT_KEEP_S = 12 * 3600 # an admitted message that no turn has claimed is forgotten after this
LATE_S = 1800            # a turn whose words match no admitted message takes the oldest unclaimed one only if this recent
ARG = "_origin"

#: The calls that change things: server -> tools, as hermes names them (``mcp__house__set_lights``).
MCP_GATED = {
    "house": ("set_lights", "activate_scene", "set_switches", "clean_rooms", "vacuum_control", "add_items", "create_list",
              "change_item", "move_item", "tick_items", "remove_items", "move_list", "delete_list"),
    "calendar": ("add_event", "update_event", "cancel_event", "protect_rest", "accept_draft", "undo_draft"),
    "noticeboard": ("send_message",),          # an answer is send_message with kind "answer"; the services decide on the kind
}
#: Logos's own tools in logos-fast-home: timers and routines, served by the gateway; the ticket goes to it in the body.
PLUGIN_GATED = ("set_timer", "cancel_timer", "create_routine", "change_routine", "delete_routine")

_lock = threading.Lock()
_admitted: dict = {}     # conversation key -> [{"event", "room", "sender", "key", "at", "used"}], oldest first
_last: dict = {}         # session id -> the event its last turn claimed (a re-sent message is the same event)
_turns: dict = {}        # (session id, turn id) -> {"platform", "parent", "event", "room", "ticket", "exp", "kind", "at", "asked"}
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
    for server, tools in MCP_GATED.items():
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
        with _lock:
            rows = [r for r in _admitted.get(str(session_key), []) if now - r["at"] < EVENT_KEEP_S and r["event"] != event]
            rows.append({"event": event, "room": room, "sender": str(source.get("user_id") or ""), "key": _key(text),
                         "at": now, "used": False})
            _admitted[str(session_key)] = rows[-20:]
            if len(_admitted) > KEEP:
                for k in sorted(_admitted, key=lambda k: _admitted[k][-1]["at"])[:len(_admitted) - KEEP]:
                    _admitted.pop(k, None)
    except Exception:
        logger.info("origin: an admitted message was not noted", exc_info=True)
    return None


def _event_of(session_id: str, user_message) -> dict:
    """The admitted message this turn answers: the one whose words the turn begins with or holds, else (a photo, a
    batch) the oldest not yet taken and recent; a turn that re-sends the session's last message (an outage's retry) has
    that one again. {} when there is none."""
    key, now = _key(user_message), time.time()
    conv = session_key(session_id)
    with _lock:
        rows = [r for r in _admitted.get(conv, []) if now - r["at"] < EVENT_KEEP_S] if conv else []
        pool = [r for r in rows if not r["used"]]
        hit = [r for r in pool if r["key"] and r["key"] in key]
        pick = hit[-1] if hit else None
        if pick is None:
            last = _last.get(session_id)
            if last and key and last["key"] == key and now - last["at"] < EVENT_KEEP_S:
                return dict(last)
            pick = next((r for r in pool if now - r["at"] < LATE_S), None)
        if pick is None:
            return {}
        for r in (hit or [pick]):
            r["used"] = True
        _last[session_id] = dict(pick)
        if len(_last) > KEEP:
            for k in sorted(_last, key=lambda k: _last[k]["at"])[:len(_last) - KEEP]:
                _last.pop(k, None)
        return dict(pick)


# ── the ticket ───────────────────────────────────────────────────────────────────────────────────────────────────

def _ask(session_id: str, turn_id: str, renew: bool) -> None:
    """Ask Logos for this turn's ticket and keep the answer. Never raises. No lock is held while waiting."""
    with _lock:
        turn = _turns.get((session_id, turn_id))
        if turn is None:
            return
        turn["asked"] = time.monotonic()
        body = {"op": "origin", "session_id": session_id, "turn": turn_id, "platform": turn["platform"], "job": turn.get("job", ""),
                "parent_session_id": turn["parent"], "event_id": turn["event"], "room": turn["room"], "renew": renew}
    out = _post(body)
    ticket = out.get("ticket")
    if not isinstance(ticket, str) or not ticket:
        return
    with _lock:
        turn = _turns.get((session_id, turn_id))
        if turn is not None:
            turn.update(ticket=ticket, exp=float(out.get("exp") or 0), kind=str(out.get("kind") or ""), at=time.time())


def _job() -> str:
    """The name of the scheduled job this turn is a run of, as hermes knows it ("" outside one)."""
    try:
        from cron.execution_identity import current_cron_execution
        now = current_cron_execution()
        return re.sub(r"[^A-Za-z0-9_.:-]", "-", str(getattr(now, "job_name", "") or getattr(now, "job_id", "") or ""))[:64]
    except Exception:
        return ""


def turn_starts(session_id=None, turn_id=None, user_message=None, platform=None, parent_session_id=None, **_):
    """``pre_llm_call``: note the turn and ask Logos for its ticket. Adds nothing to the turn."""
    try:
        if not session_id or not settings():
            return None
        sid, tid, platform = str(session_id), str(turn_id or ""), str(platform or "")
        parent = str(parent_session_id or "")
        found = _event_of(sid, user_message) if platform == "matrix" and not parent else {}
        job = _job() if platform == "cron" else ""
        with _lock:
            _turns[(sid, tid)] = {"platform": platform, "parent": parent, "job": job, "event": found.get("event", ""),
                                  "room": found.get("room", ""), "ticket": "", "exp": 0.0, "kind": "", "at": 0.0, "asked": 0.0}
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
            turn = _turns[key] = {"platform": "", "parent": "", "event": "", "room": "", "ticket": "", "exp": 0.0,
                                  "kind": "", "at": 0.0, "asked": 0.0}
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
