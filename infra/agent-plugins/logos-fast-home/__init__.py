"""logos-fast-home: quick commands for the lights (Greg, 1 Dec: "turning lights on and off must be really fast").

Each short message that reaches the agent in its chat goes to Logos first (``post_gateway_admission``,
after hermes has checked who sent it, before any model call), on the one dashboard path this sandbox
may reach (``LOGOS_FAST_HOME_URL``, policy rule ``fast_home``), signed with the agent's own token. When
Logos recognises a light command ("kitchen lights off", "dim the lounge", "is the hall light on?") it
switches the lights through the house service **as this agent** (its permissions, nothing more) and the
reply is sent at once: "Done: kitchen lights off." The model never runs for it. The chat conversation is
told (a note in it, as for scheduled messages), so "did you turn the kitchen off?" has an answer.

- **Undo** ("undo", "no", "put it back", "no, the lounge"), as the next message within two minutes, is
  also Logos's: it puts back what that command changed. When the correction is something Logos cannot
  work out, it puts it back and the agent gets the message with a note saying what happened.
- **The tool** ``undo_quick_command`` (``instead``: what they meant) is for when the person tells the
  agent a quick command was wrong in other words.
- **Learning**: a home request the agent did itself with exactly one ``set_lights`` call that worked
  is sent to Logos (the person's words and that call), so the same words are instant next time.
- **The speaker**: a quick command said at the house speaker never reaches the agent; Logos hands the
  exchange here (a long poll) and it is posted in the agent's home room like any speaker exchange
  (the logos-speaker-chat plugin's post).

Anything Logos does not recognise, or any trouble reaching it, and the message goes on to the agent as
before. Nothing here logs the words.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request

logger = logging.getLogger("logos.fast_home")
HOME = os.environ.get("HERMES_HOME", "/opt/data")
TOKEN_ENV, URL_ENV, AGENT_ENV = "LOGOS_FAST_HOME_TOKEN", "LOGOS_FAST_HOME_URL", "LOGOS_AGENT_NAME"
MAX_TEXT = 300
TRY_TIMEOUT = 4.0
KEEP_S = 600.0
WAIT_TIMEOUT = 35.0

_SPEAKER = re.compile(r"^\[Speaker: [^\]\n]{1,60}\]\s*")
_GROUP = re.compile(r"^[^:\n]{1,40}:\s+(?=\S)")            # "Household agent: lights off" in a group
_lock = threading.Lock()
_turns: dict = {}           # turn id -> {"lights": [args], "other": n, "at": t}
_handover: dict = {}        # the words -> (note for the agent, when)
_poller = {"started": False}

SCHEMA = {
    "name": "undo_quick_command",
    "description": (
        "Put back the last quick command (a light switched by Logos at once, without you, in the last two "
        "minutes), when the person says it was wrong. With `instead` (what they meant, e.g. 'the lounge'), the "
        "same command is then done there. Use this rather than guessing what to switch back."),
    "parameters": {
        "type": "object",
        "properties": {"instead": {"type": "string", "description": "The light or room they meant, if they said."}},
        "additionalProperties": False,
    },
}


def settings() -> dict:
    got = {k: os.environ.get(k, "") for k in (TOKEN_ENV, URL_ENV, AGENT_ENV)}
    if all(got.values()):
        return got
    try:
        with open(os.path.join(HOME, ".env"), encoding="utf-8") as f:
            for line in f:
                k, _, v = line.strip().partition("=")
                if k in got and not got[k]:
                    got[k] = v
    except OSError:
        pass
    return got


def available() -> bool:
    return all(settings().values())


def _post(body: dict, timeout: float = TRY_TIMEOUT, conf: dict = None) -> dict:
    conf = conf or settings()
    if not all(conf.values()):
        return {}
    body = {**body, "agent": conf[AGENT_ENV]}
    req = urllib.request.Request(conf[URL_ENV], data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + conf[TOKEN_ENV]})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except (urllib.error.URLError, OSError, ValueError) as e:
        logger.info("fast home: Logos did not answer (%s)", type(e).__name__)
        return {}


def words_of(text) -> str:
    """The person's words: no speaker tag, no group address, no voice-message quotes."""
    t = _SPEAKER.sub("", str(text or "")).strip()
    t = _GROUP.sub("", t, count=1).strip()
    if len(t) > 1 and t[0] in "\"“" and t[-1] in "\"”":
        t = t[1:-1].strip()
    return t


def _key(text) -> str:
    return " ".join(words_of(text).lower().split())


# ── the chat: before the model ───────────────────────────────────────────────────────────────

def _runner():
    try:
        import gateway.run as gr
        return gr._gateway_runner_ref()
    except Exception:
        return None


def _session_id(session_key: str):
    store = getattr(_runner(), "session_store", None)
    try:
        for e in store.list_sessions() if store is not None else []:
            if str(getattr(e, "session_key", "") or "") == session_key and getattr(e, "session_id", None):
                return str(e.session_id)
    except Exception:
        return None
    return None


def _tell(session_key: str, source: dict, note: str) -> None:
    """The chat conversation is told what was done (role user, like a scheduled message's mirror)."""
    try:
        from gateway.mirror import mirror_to_session
        sid = _session_id(session_key)
        ok = bool(sid) and mirror_to_session(str(source.get("platform") or "matrix"), str(source.get("chat_id") or ""),
                                             note, source_label="logos-fast-home", thread_id=source.get("thread_id"),
                                             role="user", session_id=sid)
        logger.info("fast home: %s", "the chat conversation was told" if ok else "no chat conversation to tell yet")
    except Exception as e:
        logger.info("fast home: could not tell the chat conversation (%s)", type(e).__name__)


async def admitted(session_key=None, platform=None, source=None, message_id=None, text=None, **_):
    """``post_gateway_admission``: a quick command is answered here; anything else goes on (None)."""
    words = words_of(text)
    if not words or len(words) > MAX_TEXT or not available():
        return None
    source = source if isinstance(source, dict) else {}
    out = await asyncio.to_thread(_post, {"op": "try", "text": words, "chat_id": source.get("chat_id") or "",
                                          "user_id": source.get("user_id") or ""})
    if out.get("handled") and out.get("reply"):
        if out.get("note"):
            threading.Thread(target=_tell, args=(str(session_key or ""), source, out["note"]), daemon=True,
                             name="logos-fast-home-tell").start()
        return {"action": "handled", "reply": out["reply"]}
    if out.get("handover"):
        with _lock:
            _handover[_key(words)] = (out["handover"], time.monotonic())
    return None


def before_model(user_message=None, turn_id=None, **_):
    """``pre_llm_call``: a correction Logos could not do itself reaches the agent with what happened."""
    if turn_id is not None:
        with _lock:
            _turns[turn_id] = {"lights": [], "other": 0, "at": time.monotonic()}
    with _lock:
        now = time.monotonic()
        for k in [k for k, (_, t) in _handover.items() if now - t > KEEP_S]:
            del _handover[k]
        got = _handover.pop(_key(user_message), None) if isinstance(user_message, str) else None
    return {"context": got[0]} if got else None


# ── learning: one light call that worked ─────────────────────────────────────────────────────

def _house_tool(name: str) -> str:
    n = str(name or "")
    for tool in ("set_lights", "activate_scene", "list_lights", "list_scenes"):
        if n == tool or (n.endswith("_" + tool) and "house" in n):
            return tool
    return ""


def tool_done(tool_name=None, args=None, result=None, turn_id=None, status=None, **_):
    tool = _house_tool(tool_name)
    if turn_id is None:
        return None
    with _lock:
        turn = _turns.get(turn_id)
        if turn is None:
            return None
        if tool == "set_lights":
            ok = status in (None, "ok", "success") and not str(result or "").lstrip().startswith("Not done")
            turn["lights"].append(dict(args or {}) if ok else None)
        elif tool in ("activate_scene",) or str(tool_name or "") == "undo_quick_command":
            turn["other"] += 1
    return None


def turn_done(turn_id=None, user_message=None, **_):
    with _lock:
        turn = _turns.pop(turn_id, None)
        now = time.monotonic()
        for k in [k for k, t in _turns.items() if now - t["at"] > KEEP_S]:
            del _turns[k]
    if not turn or turn["other"] or len(turn["lights"]) != 1 or turn["lights"][0] is None:
        return None
    phrase = words_of(user_message)
    if not phrase or len(phrase) > 120:
        return None
    threading.Thread(target=_post, args=({"op": "learn", "phrase": phrase, "call": turn["lights"][0]},),
                     daemon=True, name="logos-fast-home-learn").start()
    return None


# ── the tool ─────────────────────────────────────────────────────────────────────────────────

def undo(args, **_kw) -> str:
    args = args or {}
    out = _post({"op": "undo", "instead": str(args.get("instead") or "")})
    if not out:
        return json.dumps({"done": False, "tell": "Logos did not answer, so nothing was put back. Say so."})
    if out.get("handover"):
        return json.dumps({"done": True, "said": out.get("reply"),
                           "tell": "It was put back. What they meant instead was not clear: ask, or do it with set_lights."})
    return json.dumps({"done": bool(out.get("done")), "said": out.get("reply") or "",
                       "tell": "Say this to them in a few words, nothing more." if out.get("done") else
                       "Tell them there was nothing to put back."})


# ── the speaker's quick commands, posted in the home room ───────────────────────────────────

def _speaker_chat():
    for name, mod in list(sys.modules.items()):
        if "speaker_chat" in name.replace("-", "_") and hasattr(mod, "content_for") and hasattr(mod, "post"):
            return mod
    path = os.path.join(HOME, "plugins", "logos-speaker-chat", "__init__.py")
    if not os.path.exists(path):
        return None
    spec = importlib.util.spec_from_file_location("logos_fast_home_speaker_chat", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _poll_forever(give_up: float = 900.0) -> None:
    # Only the process that runs the chat posts (a scheduled job's process must not take the posts away).
    end = time.monotonic() + give_up
    while _runner() is None:
        if time.monotonic() > end:
            return
        time.sleep(5)
    while True:
        out = _post({"op": "wait"}, timeout=WAIT_TIMEOUT)
        posts = out.get("posts") if isinstance(out, dict) else None
        if not isinstance(posts, list):
            time.sleep(10)
            continue
        for p in posts:
            try:
                chat = _speaker_chat()
                if chat is not None:
                    chat.post(str(p.get("heard") or ""), str(p.get("answer") or ""), False, who=str(p.get("who") or ""))
            except Exception as e:
                logger.info("fast home: the speaker exchange was not posted (%s)", type(e).__name__)


def register(ctx):
    ctx.register_hook("post_gateway_admission", admitted)
    ctx.register_hook("pre_llm_call", before_model)
    ctx.register_hook("post_tool_call", tool_done)
    ctx.register_hook("post_llm_call", turn_done)
    ctx.register_tool(name="undo_quick_command", toolset="logos_house", schema=SCHEMA, handler=undo,
                      check_fn=available, emoji="↩️")
    if available() and not _poller["started"]:
        _poller["started"] = True
        threading.Thread(target=_poll_forever, daemon=True, name="logos-fast-home-poll").start()
