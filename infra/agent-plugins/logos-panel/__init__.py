"""logos-panel: the agent shows a side panel beside the chat (13 Dec, docs/panels.md, phase 2).

Two tools. ``panel_show(kind, title, data)`` (``compare`` only for now: ``{offers: [{id, note?}], pick?}``) makes a
panel in the conversation the call was made in; ``panel_read(id)`` reads one of this conversation's panels back. Both post
to Logos over the one dashboard path this sandbox may reach (``LOGOS_PANELS_URL``, policy rule ``agent_panels``), signed
with the agent's own token (``LOGOS_PANELS_TOKEN``); Logos (gateway/agent_panels.py) checks the room and every offer.
The room and thread are hermes's session (as logos-job-where reads them), never anything the model wrote.

``post_tool_call`` on ``panel_show``: the chip. A message from the agent's own account, a notice in the same
conversation, with ``org.logos.panel: {id, kind, v}``: a model writes a message's words, never its fields, so the chat
(gateway/ui/chat-mx.js) trusts the field only from an agent. It is posted at once, before the answer, so the panel is
open (on a wide screen) while the agent is still writing. Sent as the web-confirm plugin sends its questions
(``adapter._send_room_message``, threaded the same way).

Fail soft: Logos not answering, or Matrix not connected, is a plain sentence back to the model, never an error in the turn.
Logs hold the panel id and kind, never its content.
"""
from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request

logger = logging.getLogger("logos.panel")
HOME = os.environ.get("HERMES_HOME", "/opt/data")
TOKEN_ENV, URL_ENV, AGENT_ENV = "LOGOS_PANELS_TOKEN", "LOGOS_PANELS_URL", "LOGOS_AGENT_NAME"
KEY = "org.logos.panel"                              # the custom field (gateway/ui/chat-mx.js PANEL_KEY)
LABEL = {"compare": "Comparison"}
SHOW, READ = "panel_show", "panel_read"
LAST = "Logos did not answer. Nothing was shown; say so in your answer."

SHOW_SCHEMA = {
    "name": SHOW,
    "description": ("Show a panel beside the chat for something your person will look at or change. kind compare: 2 to 6 "
                    "of your own shop offers side by side, by offer id (never a link or a price), a short note on each, "
                    "an optional pick. Use it when they ask to compare. Answers {id, v, tell}."),
    "parameters": {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": ["compare"]},
            "title": {"type": "string", "description": "Up to 80 characters, e.g. Kettles."},
            "data": {"type": "object", "description": ("{offers: [{id: of_..., note?: <=120 chars}], pick?: one offer id}"),
                     "properties": {"offers": {"type": "array", "items": {"type": "object"}}, "pick": {"type": "string"}}},
        },
        "required": ["kind", "title", "data"],
        "additionalProperties": False,
    },
}
READ_SCHEMA = {
    "name": READ,
    "description": "Read one of this chat's panels: {kind, title, v, data}.",
    "parameters": {"type": "object", "properties": {"id": {"type": "string", "description": "pn_... from panel_show"}},
                   "required": ["id"], "additionalProperties": False},
}

_pending: dict = {}          # panel id -> what the chip needs; set by panel_show, taken by post_tool_call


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


def session():
    """Where this tool call was made: (chat id, thread id or ""), as logos-job-where reads it; blanks outside a chat."""
    from gateway.session_context import get_session_env
    g = lambda k: (get_session_env(k, "") or "").strip()      # noqa: E731
    if g("HERMES_CRON_SESSION").lower() in ("1", "true", "yes", "on"):
        return "", ""
    if g("HERMES_SESSION_PLATFORM").lower() not in ("", "matrix"):
        return "", ""
    return g("HERMES_SESSION_CHAT_ID"), g("HERMES_SESSION_THREAD_ID")


def ask(body: dict) -> dict:
    """Logos's answer to one request: a dict, always. Never raises."""
    conf = settings()
    if not all(conf.values()):
        return {"error": "off", "tell": "Panels are not set up for you."}
    req = urllib.request.Request(conf[URL_ENV], data=json.dumps({**body, "agent": conf[AGENT_ENV], "token": conf[TOKEN_ENV]}).encode(),
                                 method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            got = json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        logger.info("panel: Logos refused (%s)", e.code)
        try:
            got = json.loads(e.read() or b"{}")
        except (OSError, ValueError):
            got = {}
        if not isinstance(got, dict) or not got.get("tell"):
            got = {"error": "refused", "tell": "Logos refused. Nothing was shown."}
        return got
    except (urllib.error.URLError, OSError, ValueError) as e:
        logger.info("panel: Logos did not answer (%s)", type(e).__name__)
        return {"error": "unavailable", "tell": LAST}
    return got if isinstance(got, dict) else {"error": "unavailable", "tell": LAST}


def _text(v, most: int) -> str:
    return " ".join(str(v or "").split())[:most]


def handle_show(args, **_kw) -> str:
    try:
        args = args or {}
        chat, thread = session()
        if not chat:
            return json.dumps({"error": "no_chat", "tell": "A panel can only be shown in a chat."})
        got = ask({"action": "show", "room": chat, "thread": thread or "", "kind": args.get("kind"),
                   "title": args.get("title"), "data": args.get("data")})
        pid = got.get("id")
        if isinstance(pid, str) and pid:
            _pending[pid] = {"chat": chat, "thread": thread or "", "kind": str(args.get("kind") or ""),
                             "title": _text(args.get("title"), 80), "v": int(got.get("v") or 1)}
            while len(_pending) > 50:
                _pending.pop(next(iter(_pending)))
        return json.dumps(got)
    except Exception as e:                                  # never an error in the turn
        logger.info("panel: show failed (%s)", type(e).__name__)
        return json.dumps({"error": "unavailable", "tell": LAST})


def handle_read(args, **_kw) -> str:
    try:
        chat, thread = session()
        if not chat:
            return json.dumps({"error": "no_chat", "tell": "A panel can only be read in a chat."})
        return json.dumps(ask({"action": "read", "room": chat, "thread": thread or "", "id": (args or {}).get("id")}))
    except Exception as e:
        logger.info("panel: read failed (%s)", type(e).__name__)
        return json.dumps({"error": "unavailable", "tell": LAST})


# ── the chip in the chat ─────────────────────────────────────────────────────────────────────────────────────────

def _runner():
    try:
        import gateway.run as gr                      # the module global is replaced when the gateway starts
        return gr._gateway_runner_ref()
    except Exception:
        return None


def _matrix_adapter(runner):
    for adapter in list((getattr(runner, "adapters", None) or {}).values()):
        if type(adapter).__name__ == "MatrixAdapter" or str(getattr(getattr(adapter, "platform", None), "value", "")) == "matrix":
            return adapter
    return None


def _threaded(content: dict, thread: str) -> dict:
    if thread:
        content["m.relates_to"] = {"rel_type": "m.thread", "event_id": thread, "is_falling_back": True,
                                   "m.in_reply_to": {"event_id": thread}}
    return content


def send(chat: str, content: dict) -> bool:
    """Hand one message to the gateway's loop, as the agent (never waits for it). False when Matrix is not connected.
    Replaced in the tests."""
    import asyncio
    runner = _runner()
    adapter = _matrix_adapter(runner) if runner is not None else None
    loop = getattr(runner, "_gateway_loop", None)
    if adapter is None or loop is None or not loop.is_running() or not chat:
        return False
    fut = asyncio.run_coroutine_threadsafe(adapter._send_room_message(chat, content), loop)

    def done(f):
        e = f.exception()
        if e is not None:
            logger.warning("panel: the chip was not posted (%s)", type(e).__name__)
    fut.add_done_callback(done)
    return True


def chip(entry: dict, pid: str) -> dict:
    return _threaded({"msgtype": "m.notice", "body": f"{LABEL.get(entry['kind'], 'Panel')}: {entry['title']}",
                      KEY: {"id": pid, "kind": entry["kind"], "v": entry["v"]}}, entry["thread"])


def shown(tool_name="", result=None, **_):
    """``post_tool_call``: panel_show made a panel: its chip goes into the chat now. Changes nothing."""
    try:
        if str(tool_name or "").rsplit("__", 1)[-1] != SHOW:
            return None
        pid = ""
        try:
            got = json.loads(result) if isinstance(result, (str, bytes)) else result
            pid = str((got or {}).get("id") or "")
        except (ValueError, AttributeError):
            pass
        ids = [pid] if pid in _pending else ([] if pid else list(_pending))     # no result handed over: those made since
        for one in ids:
            entry = _pending.pop(one, None)
            if entry and not send(entry["chat"], chip(entry, one)):
                logger.info("panel: no chip for %s (Matrix not connected)", one)
    except Exception as e:
        logger.info("panel: chip failed (%s)", type(e).__name__)
    return None


def register(ctx):
    ctx.register_tool(name=SHOW, toolset="logos_panel", schema=SHOW_SCHEMA, handler=handle_show, check_fn=available, emoji="🪟")
    ctx.register_tool(name=READ, toolset="logos_panel", schema=READ_SCHEMA, handler=handle_read, check_fn=available, emoji="🪟")
    ctx.register_hook("post_tool_call", shown)
