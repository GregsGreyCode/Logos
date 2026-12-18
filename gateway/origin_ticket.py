"""The origin ticket: why a turn is running, signed by the gateway (docs/turn-origin.md).

Standard library only: like ``gateway/noticeboard.py`` it is mounted into the service containers, so a service could read
a gated tool call's ticket with :func:`read` and :func:`allows`. No service does: they take the ticket off and drop it. The
routines door reads it (``routines_api.asked_by_person``) to record whether a person asked. The gateway issues and logs
tickets (gateway/turn_origin.py).

A ticket is ``urlsafe base64(compact JSON {agent, origin, turn, may, exp}) + "." + hex HMAC-SHA256`` of that first part.

- ``agent``: whose turn (a ticket for one agent is no good for another).
- ``origin``: ``person:<username>``, ``speaker:<device>``, ``accepted:<noticeboard id>``, ``routine:<id>``,
  ``job:<id>``, ``agent`` or ``unknown``.
- ``turn``: hermes's turn id, so a log line and a ticket can be matched.
- ``may``: for a routine, the families of action it may do (:data:`FAMILIES`); empty for the rest.
- ``mixed`` (only when true): the room has a member who is not of the agent's household (household agents only).
  The calendar service gives the household agent its people's calendars in full only on a ticket without it.
- ``exp``: seconds since the epoch. :data:`TTL_S` after issue; a turn that outlasts it asks for a new one.

The key is derived from the alert key as ``gateway/fast_home_api.token_for`` derives its token (:func:`key_for`), so
a service holds only that derived key, never the alert key or another agent's token.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
from typing import Any, Dict, Iterable, Mapping, Optional

DOMAIN = b"origin-ticket"
TTL_S = 600                 # 10 minutes: a ticket seen in the agent's tool call is no good much longer than a turn is
RENEW_S = 120               # the agent's plugin asks again when this little is left (a slow local model: turns run long)

#: Families of action a routine ticket's ``may`` can hold, and the families :func:`allows` takes.
FAMILIES = ("lights", "scenes", "switches", "vacuum", "lists", "calendar", "timers", "routines", "noticeboard")

#: Every origin that is some person asking, or accepting, for every family (docs/turn-origin.md).
ALWAYS_OK = ("person", "speaker", "accepted")
ORIGIN = re.compile(r"(person|speaker|accepted|routine|job)\:[A-Za-z0-9_.:@=+-]{1,80}|agent|unknown")


def key_for(alert_key: bytes) -> bytes:
    """The ticket key, domain-separated from the agents' tokens (``fast-home:<agent>``)."""
    return hmac.new(alert_key, DOMAIN, hashlib.sha256).digest()


def _mac(key: bytes, body: str) -> str:
    return hmac.new(key, body.encode("ascii"), hashlib.sha256).hexdigest()


def sign(key: bytes, agent: str, origin: str, turn: str = "", may: Iterable[str] = (), now: Optional[float] = None,
         ttl: float = TTL_S, mixed: bool = False) -> str:
    """A ticket for ``agent``'s ``turn``. ``origin`` that is not one of the known shapes is ``unknown``. ``mixed``: the
    chat room the turn came from has a member (joined or invited) who is not of the agent's household."""
    now = time.time() if now is None else now
    origin = origin if ORIGIN.fullmatch(str(origin or "")) else "unknown"
    payload = {"agent": str(agent), "origin": origin, "turn": str(turn or "")[:64],
               "may": sorted({f for f in may if f in FAMILIES}), "exp": int(now + ttl)}
    if mixed:
        payload["mixed"] = True
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()).decode().rstrip("=")
    return f"{body}.{_mac(key, body)}"


def read(key: bytes, ticket: Any, agent: str, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """The ticket's payload, or None: no ticket, malformed, a signature that is not ours, another agent's, or expired."""
    now = time.time() if now is None else now
    try:
        body, mac = str(ticket).split(".")
        if not body or not hmac.compare_digest(_mac(key, body), mac):
            return None
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except (ValueError, TypeError, UnicodeError):
        return None
    if not isinstance(payload, dict) or payload.get("agent") != agent or not agent:
        return None
    exp, origin, may = payload.get("exp"), payload.get("origin"), payload.get("may")
    if isinstance(exp, bool) or not isinstance(exp, (int, float)) or exp <= now:
        return None
    if not isinstance(origin, str) or not ORIGIN.fullmatch(origin) or not isinstance(may, list):
        return None
    if not isinstance(payload.get("turn"), str):
        return None
    return payload


def kind_of(origin: str) -> str:
    """``person`` for ``person:gary``; ``agent`` and ``unknown`` as they are."""
    return str(origin or "unknown").split(":", 1)[0]


def by_person(payload: Optional[Mapping[str, Any]]) -> bool:
    """Whether the ticket is a person's own ask: a person, the speaker or an accepted noticeboard request (None: no valid
    ticket). Records a fact (a routine an agent made in such a turn); it refuses nothing."""
    origin = str((payload or {}).get("origin") or "")
    return kind_of(origin) in ALWAYS_OK and origin != kind_of(origin)


def allows(payload: Optional[Mapping[str, Any]], family: str) -> str:
    """``"ok"`` or ``"refuse"`` for a call in ``family`` under this ticket (None: no valid ticket).

    A person, the speaker (anyone in the room counts as the person, for everything) and an accepted noticeboard
    request are ok for every family. A routine only for the families in its ``may``. A timed job, an agent, an
    unknown start and no ticket are refused."""
    if not payload:
        return "refuse"
    origin = str(payload.get("origin") or "")
    kind = kind_of(origin)
    if kind in ALWAYS_OK and origin != kind:
        return "ok"
    if kind == "routine" and origin != kind and family in (payload.get("may") or ()):
        return "ok"
    return "refuse"
