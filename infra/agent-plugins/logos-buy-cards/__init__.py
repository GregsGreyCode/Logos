"""logos-buy-cards: the options a product search found always reach the chat as cards (14 Dec).

The web reader's ``find_product`` (gateway/web_service.py) answers with up to three options, each carrying a
``markdown`` line ``[name](#/buy/of_<24 hex>)``; the chat turns exactly that link into a Buy card (gateway/ui/util.js
OFFER_LINK), whose contents come from Logos's own record of the offer, never from the model's words. The tool asks the
model to put each line in its answer as given. On 14 Dec a model searched nine times and kept none of the links: it
described the options in words, and no card was shown.

So the links a turn's searches returned are remembered (``post_tool_call``, from the real result), and when the turn's
answer has none of them (``transform_llm_output``) they are added under it, one per line, exactly as the reader gave
them. An answer that kept some is left alone: the model chose among them. Nothing is logged but counts; a link holds
only an offer id (no address, no price: the card asks Logos for those).
"""
from __future__ import annotations

import json
import re
import threading
import time

TOOL = "find_product"                       # the web reader's tool; as an MCP tool it may carry a prefix
LINE = re.compile(r"\[[^\[\]\n]{1,200}\]\(#/buy/of_[0-9a-f]{24}\)")
ID = re.compile(r"#/buy/(of_[0-9a-f]{24})")
KEEP_S = 15 * 60                            # a turn's searches are its own; older ones are forgotten
MAX_LINES = 9                               # three searches' worth

_lock = threading.Lock()
_found: dict = {}                           # session id -> (when, [markdown lines in the order found])


def _named(tool_name) -> bool:
    n = str(tool_name or "")
    return n == TOOL or n.endswith("_" + TOOL) or n.endswith("." + TOOL) or n.endswith("__" + TOOL)


def _text(result) -> str:
    if isinstance(result, str):
        return result
    try:
        return json.dumps(result, default=str, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(result)


def _lines(text: str) -> list:
    # The reader's JSON escapes nothing in these lines but quotes; a result given as JSON text may escape them once.
    plain = text.replace('\\"', '"')
    out = []
    for m in LINE.finditer(plain):
        if m.group(0) not in out:
            out.append(m.group(0))
    return out


def _seen(tool_name="", args=None, result=None, session_id="", **_):
    """post_tool_call: remember the Buy lines a search returned in this session."""
    if not session_id or not _named(tool_name):
        return None
    got = _lines(_text(result))
    if not got:
        return None
    now = time.time()
    with _lock:
        for k in [k for k, (t, _l) in _found.items() if now - t > KEEP_S]:
            _found.pop(k, None)
        _t, have = _found.get(session_id, (now, []))
        _found[session_id] = (now, (have + [g for g in got if g not in have])[-MAX_LINES:])
    return None


def _finish(response_text="", session_id="", **_):
    """transform_llm_output: an answer with none of its searches' links gets them under it."""
    if not session_id:
        return None
    with _lock:
        entry = _found.pop(session_id, None)
    if not entry or time.time() - entry[0] > KEEP_S:
        return None
    text = str(response_text or "")
    ids = {i for line in entry[1] for i in ID.findall(line)}
    if not ids or set(ID.findall(text)) & ids:
        return None
    return (text.rstrip() + "\n\n" if text.strip() else "") + "\n".join(entry[1])


def register(ctx):
    ctx.register_hook("post_tool_call", _seen)
    ctx.register_hook("transform_llm_output", _finish)
