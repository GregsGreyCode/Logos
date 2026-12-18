"""F27 Homelab safety: the gate every agent action on the homelab goes through.

No agent can reach the home network: its sandbox lets it reach Logos's own services only
(infra/agent-image/policy.yaml). The one way an agent can do anything on the homelab is this gate,
and only with a fixed menu that whoever manages Logos writes on the machine:

    ~/.config/logos/homelab-actions.json      (0600, never in git: it holds real addresses)

    {"live": false,
     "approvers": ["alex"],
     "actions": {
       "jellyfin_health": {"label": "Is Jellyfin up?", "kind": "read",
                           "method": "GET", "url": "http://192.0.2.30:8096/health"},
       "restart_jellyfin": {"label": "Restart Jellyfin", "kind": "change",
                            "method": "POST", "url": "http://192.0.2.40:9000/hooks/restart-jellyfin",
                            "secret": "hooks-token", "about": "Restarts the Jellyfin container"}}}

The rules are kept here, in code, never by the model:

* **A fixed menu.** The agent names an action by its id. It cannot pass an address, a command,
  a parameter or a body: the request sent is exactly the one in the file.
* **Reads** (``kind: read``, ``GET`` only) run at once, at most ``READS_PER_HOUR`` an hour.
* **Changes** (``kind: change``) never run on the agent's word. The agent's call makes a question
  for the approvers (``approvers``, Logos admins; all admins when left out) under **Needs you**
  in Notifications, with a phone alert. Only an approver's **Approve** runs it. At most
  ``ASKS_PER_DAY`` questions an agent a day, ``MAX_OPEN`` open at once, one per action; an
  unanswered one is dropped after a day.
* **An agent may only read** unless its definition says ``changes: true``.
* **Practice mode.** Until the file says ``"live": true`` nothing is called at all: reads and
  approved changes are written down as "would have run", so the menu can be tried safely.
* **Secrets** (``secret``: a file name in ``~/.config/logos/homelab-secrets/``, 0600) are sent as
  ``Authorization: Bearer`` and never shown, logged or given to the agent; a reply that echoes one
  has it blanked. No redirects are followed.
* **Everything is written down**: every read, question, answer, run and refusal, with the agent,
  the action, who answered and when (``log`` in ``~/.config/logos/homelab-gate.json``, 30 days,
  and the audit log). Never a reply's text or a secret.

The agent reaches it on one dashboard path (policy rule ``homelab_gate``), signed with its own
token (worked out from its name under the alert key, like gateway/agent_rename.py)::

    POST /api/v2/homelab/gate  {agent, token, op: "menu"}               -> what it may do, its questions
    POST /api/v2/homelab/gate  {agent, token, op: "run", action: "<id>"} -> a read's answer, or "asked"
    POST /api/v2/homelab/{rid}/{approve|deny}                            an approver, from Notifications

Which agents: the household agent, when its definition says so (``homelab: {enabled: true}``).
A person's own agent never gets it. See docs/homelab-safety.md.

Two connectors sit on the same gate (7 Dec; gateway/home_connectors.py, docs/home-connectors.md): Jellyseerr
(search, request, list) and Docmost spaces (read a space once an approver said yes). They are fixed menus too, but
with typed arguments checked here: ``op: "jellyseerr" | "docmost"``, ``action``, ``args``. A request for a film
goes straight through, counted and written down; access to a space is a question like a change is, and the yes
is kept in ``grants`` of the same store.

A person's own agent has the connectors too (7 Dec), and nothing else of the gate: what an agent may call here is
an allow-list worked out from its definition on this side (``ops_for``): the menu and its actions for an agent
with the gate, the connectors' two ops for a person's agent. ``menu_for`` and ``act`` refuse an agent without the
gate again themselves, so the menu cannot be reached through another branch of the door.

Standard library only at the top: scripts/logos-agent loads this file by path (agent_runtime._sibling).
"""
from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from gateway.auth import rbac

logger = logging.getLogger(__name__)

PATH = "/api/v2/homelab/gate"
TOKEN_ENV = "LOGOS_HOMELAB_TOKEN"
URL_ENV = "LOGOS_HOMELAB_URL"
MENU_FILE = "homelab-actions.json"         # in ~/.config/logos, 0600, written by whoever manages Logos
SECRETS_DIR = "homelab-secrets"            # in ~/.config/logos, one 0600 file per secret
STORE_FILE = "homelab-gate.json"           # in ~/.config/logos, 0600: the questions and the log
ASK_KEEP_S = 86400                         # an unanswered question is dropped after a day
LOG_KEEP_S = 30 * 86400
READS_PER_HOUR = 20
ASKS_PER_DAY = 5
MAX_OPEN = 5
MAX_ACTIONS = 50
RUN_TIMEOUT_S = 10
MAX_OUT = 1500                             # characters of a reply kept and shown
MAX_READ = 64 * 1024                       # bytes of a reply read at all
ID_RE = re.compile(r"[a-z][a-z0-9_]{0,39}")
SECRET_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
METHODS = {"read": ("GET",), "change": ("POST", "PUT")}
_LOCK = threading.Lock()

Runner = Callable[[Mapping[str, Any], Mapping[str, str]], Dict[str, Any]]


class MenuError(Exception):
    pass


# ── who may, and the token ───────────────────────────────────────────────────────────────────

def settings(agent: Mapping[str, Any]) -> Dict[str, Any]:
    s = (agent or {}).get("homelab")
    return s if isinstance(s, dict) else {}


def uses_gate(agent: Mapping[str, Any]) -> bool:
    """The household agent, when its definition asks for it. Never a person's own agent."""
    a = agent or {}
    return a.get("role") == "household" and a.get("sandbox") is not False and settings(a).get("enabled") is True


def may_change(agent: Mapping[str, Any]) -> bool:
    """Read only unless the definition says ``changes: true`` (and even then each change is asked)."""
    return uses_gate(agent) and settings(agent).get("changes") is True


def person_of(agent: Mapping[str, Any]) -> str:
    """The one person a person's own agent belongs to; "" for the household agent, a test agent, an agent with
    several owners or none, and one that runs outside a sandbox."""
    a = agent or {}
    owners = a.get("owners")
    owners = [owners] if isinstance(owners, str) else owners if isinstance(owners, list) else []
    owners = [str(o).strip().lower() for o in owners if str(o).strip()]
    if a.get("role") in ("household", "test") or a.get("sandbox") is False or len(owners) != 1:
        return ""
    return owners[0]


def uses_connectors(agent: Mapping[str, Any]) -> bool:
    """Who may use the connectors (Jellyseerr, Docmost spaces; gateway/home_connectors.py): an agent with the gate,
    and a person's own agent unless its definition says ``connectors: false`` (as ``skills_library: false`` opts out
    of the skills library). Whether a connector is set up at all is the machine's own files."""
    a = agent or {}
    return uses_gate(a) or (bool(person_of(a)) and a.get("connectors", True) is not False)


def may_ask(agent: Mapping[str, Any]) -> bool:
    """Whether it may request a film or ask for a Docmost space, not only look: the household agent with
    ``changes: true``, as for a change from the menu; a person's own agent that has the connectors."""
    return may_change(agent) if uses_gate(agent) else uses_connectors(agent)


def ops_for(agent: Mapping[str, Any]) -> Tuple[str, ...]:
    """The ops of the door this agent may call at all. Anything not listed is refused before it is looked at."""
    if uses_gate(agent):
        return ("menu", "run") + CONNECTOR_OPS
    return CONNECTOR_OPS if uses_connectors(agent) else ()


def token_for(agent: str, env: Optional[Mapping[str, str]] = None, key: Optional[bytes] = None) -> str:
    if key is None:
        from gateway import alert_text
        key = alert_text.key(env)
    return hmac.new(key, f"homelab-gate:{agent}".encode(), hashlib.sha256).hexdigest()


def valid(agent: str, token: str, env: Optional[Mapping[str, str]] = None) -> bool:
    return bool(agent) and bool(token) and hmac.compare_digest(token_for(agent, env), token)


# ── the menu, written by whoever manages Logos ─────────────────────────────────────────────

def config_dir(env: Mapping[str, str]) -> Path:
    base = env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME") or os.path.expanduser("~"), ".config")
    return Path(base) / "logos"


CONNECTOR_HOME = "LOGOS_CONNECTOR_HOME"    # set by household_env: the folder with one household's connector files


def connector_dir(env: Mapping[str, str]) -> Path:
    """Where a household's connector files are (jellyseerr, docmost): the config folder itself for the first
    household, ``households/<id>`` in it for another. Which household is said by :func:`household_env`."""
    return Path(env[CONNECTOR_HOME]) if env.get(CONNECTOR_HOME) else config_dir(env)


def household_env(env: Mapping[str, str], hid: Any) -> Mapping[str, str]:
    """``env`` for one household's connectors: each household has its own set-up, so one household's agents never
    reach another's services. The first household (and an install without households) keeps the config folder."""
    from gateway import households as hh
    hid = str(hid or "")
    if not hid or hid == hh.FIRST or not hh.ID_RE.match(hid):
        return env
    return {**env, CONNECTOR_HOME: str(config_dir(env) / "households" / hid)}


def agent_env(env: Mapping[str, str], agent_def: Mapping[str, Any]) -> Mapping[str, str]:
    """``env`` for the connectors of the household this agent belongs to."""
    from gateway import permissions
    return household_env(env, permissions.agent_household(env, agent_def))


def _plain(value: Any, n: int) -> str:
    return " ".join(str(value or "").split())[:n]


def check_action(aid: str, a: Any) -> Dict[str, Any]:
    """One action of the menu, checked. Raises MenuError with what is wrong, in plain words."""
    if not isinstance(aid, str) or not ID_RE.fullmatch(aid):
        raise MenuError(f"{aid!r}: an id is lower-case letters, digits and _ (up to 40), starting with a letter")
    if not isinstance(a, dict):
        raise MenuError(f"{aid}: not an object")
    unknown = set(a) - {"label", "kind", "method", "url", "secret", "about", "body"}
    if unknown:
        raise MenuError(f"{aid}: unknown keys {sorted(unknown)}")
    label = _plain(a.get("label"), 80)
    if not label:
        raise MenuError(f"{aid}: needs a label")
    kind = a.get("kind")
    if kind not in METHODS:
        raise MenuError(f"{aid}: kind must be read or change")
    method = str(a.get("method") or ("GET" if kind == "read" else "POST")).upper()
    if method not in METHODS[kind]:
        raise MenuError(f"{aid}: a {kind} uses {' or '.join(METHODS[kind])}, not {method}")
    url = str(a.get("url") or "")
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise MenuError(f"{aid}: url must be http:// or https:// with a host")
    if parts.username or parts.password:
        raise MenuError(f"{aid}: no login in the url; put it in a secret file")
    secret = a.get("secret")
    if secret is not None and (not isinstance(secret, str) or not SECRET_RE.fullmatch(secret)):
        raise MenuError(f"{aid}: secret is the name of a file in {SECRETS_DIR}/")
    body = a.get("body")
    if body is not None and (kind != "change" or not isinstance(body, dict)):
        raise MenuError(f"{aid}: body is a JSON object, for a change only")
    return {"id": aid, "label": label, "kind": kind, "method": method, "url": url,
            "secret": secret or "", "about": _plain(a.get("about"), 200), "body": body}


def load_menu(env: Mapping[str, str]) -> Dict[str, Any]:
    """{"live", "approvers", "actions": {id: action}, "problems": [...]}. A missing file is an empty
    menu; a file others can read is refused whole (it may hold addresses the agents must not learn)."""
    out: Dict[str, Any] = {"live": False, "approvers": [], "actions": {}, "problems": []}
    path = config_dir(env) / MENU_FILE
    try:
        if path.stat().st_mode & 0o077:
            out["problems"].append(f"{path} must be readable only by you (chmod 600); no actions until it is")
            return out
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return out
    except (OSError, ValueError) as e:
        out["problems"].append(f"{path} could not be read: {type(e).__name__}")
        return out
    if not isinstance(data, dict):
        out["problems"].append(f"{path} is not a JSON object")
        return out
    out["live"] = data.get("live") is True
    appr = data.get("approvers") or []
    out["approvers"] = [str(u).strip().lower() for u in (appr if isinstance(appr, list) else [appr]) if str(u).strip()]
    actions = data.get("actions") if isinstance(data.get("actions"), dict) else {}
    for aid, a in list(actions.items())[:MAX_ACTIONS]:
        try:
            out["actions"][aid] = check_action(aid, a)
        except MenuError as e:
            out["problems"].append(str(e))
    for p in out["problems"]:
        logger.warning("homelab: menu: %s", p)
    return out


# ── running one action ───────────────────────────────────────────────────────────────────────

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):          # a redirect could point anywhere: never followed
        return None


def read_secret(env: Mapping[str, str], name: str) -> str:
    path = config_dir(env) / SECRETS_DIR / name
    if path.stat().st_mode & 0o077:
        raise MenuError(f"the secret file {name} must be readable only by you (chmod 600)")
    return path.read_text().strip()


def _blank(text: str, secret: str) -> str:
    return text.replace(secret, "[secret]") if secret else text


def run_action(action: Mapping[str, Any], env: Mapping[str, str]) -> Dict[str, Any]:
    """Make the one request the menu describes. {"ok", "status", "text"}; never raises."""
    secret = ""
    try:
        headers = {"User-Agent": "logos-homelab-gate", "Accept": "application/json, text/plain"}
        if action.get("secret"):
            secret = read_secret(env, action["secret"])
            headers["Authorization"] = f"Bearer {secret}"
        data = None
        if action.get("body") is not None:
            data = json.dumps(action["body"]).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(action["url"], data=data, method=action["method"], headers=headers)
        opener = urllib.request.build_opener(_NoRedirect, urllib.request.ProxyHandler({}))
        try:
            with opener.open(req, timeout=RUN_TIMEOUT_S) as r:
                status, raw = r.status, r.read(MAX_READ)
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read(MAX_READ) if e.fp else b""
        text = _blank(raw.decode("utf-8", "replace"), secret)
        text = "".join(c for c in text if c.isprintable() or c in "\n\t").strip()
        if len(text) > MAX_OUT:
            text = text[: MAX_OUT - 1] + "…"
        return {"ok": 200 <= status < 300, "status": status, "text": text}
    except MenuError as e:
        return {"ok": False, "status": 0, "text": str(e)}
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:
        # HTTPException too (7 Dec): an answer that is not HTTP, or cut off in its body, is neither of the others.
        why = type(getattr(e, "reason", None) or e).__name__
        return {"ok": False, "status": 0, "text": f"It did not answer ({why})."}


# ── the questions and the log, kept on this machine ──────────────────────────────────────────

def store_path(env: Mapping[str, str]) -> Path:
    return config_dir(env) / STORE_FILE


def _empty() -> Dict[str, Any]:
    # grants: {agent: {Docmost space id: {"name", "by", "ts"}}}, the spaces an approver let that agent read.
    return {"requests": {}, "log": [], "grants": {}}


def load(env: Mapping[str, str]) -> Dict[str, Any]:
    try:
        data = json.loads(store_path(env).read_text())
    except (OSError, ValueError):
        return _empty()
    out = _empty()
    for k in out:
        if isinstance(data, dict) and isinstance(data.get(k), type(out[k])):
            out[k] = data[k]
    return out


def save(env: Mapping[str, str], data: Mapping[str, Any]) -> None:
    path = store_path(env)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=1, sort_keys=True, ensure_ascii=False)
    os.replace(tmp, path)


def _log(data: Dict[str, Any], now: float, agent: str, event: str, action: Mapping[str, Any] | str,
         by: str = "", status: Optional[int] = None, rid: str = "", asked_by: str = "", known: bool = False) -> Dict[str, Any]:
    """One line of the log: who, when, what. Never a reply's text or a secret. ``asked_by``: who a connector's
    request was for, kept apart from ``by`` (who answered). ``known``: it is the one person of a person's own agent,
    taken from its definition; otherwise it is only what the household agent said, which the gate cannot check."""
    a = action if isinstance(action, Mapping) else {"id": str(action)}
    line = {"ts": now, "agent": agent, "event": event, "action": a.get("id", ""), "label": a.get("label", ""),
            "kind": a.get("kind", ""), "by": by}
    if status is not None:
        line["status"] = status
    if rid:
        line["rid"] = rid
    if asked_by:
        line["for"] = asked_by
        if known:
            line["for_known"] = True
    data["log"].append(line)
    return line


def _tidy(data: Dict[str, Any], now: float) -> None:
    for rid, r in list(data["requests"].items()):
        if now - float(r.get("ts") or 0) >= ASK_KEEP_S:
            data["requests"].pop(rid)
            _log(data, now, r["agent"], "expired", r, rid=rid)
    data["log"] = [l for l in data["log"] if now - float(l.get("ts") or 0) < LOG_KEEP_S]


def cancel_open(env: Mapping[str, str], agent: str, by: str = "", now: Optional[float] = None,
                kinds: Optional[Tuple[str, ...]] = None) -> List[Dict[str, Any]]:
    """Drop every change this agent asked for that still waits for an answer, each with a line in the log
    (``cancelled``). Settings › Permissions calls it when the agent's "Homelab menu" is lowered to Read or No access:
    it may no longer ask for a change, so one it asked for before must not run on a later Approve. Nothing is called
    on the homelab. Returns the log lines (none: nothing was open). Blocking. ``kinds``: only questions of these
    kinds ("space": lowering "Jellyseerr and Docmost" cancels its questions about spaces, not its menu changes)."""
    now = time.time() if now is None else now
    with _LOCK:
        data = load(env)
        _tidy(data, now)
        lines = [_log(data, now, agent, "cancelled", data["requests"].pop(rid), by=by, rid=rid)
                 for rid, r in list(data["requests"].items())
                 if r.get("agent") == agent and (kinds is None or r.get("kind") in kinds)]
        if lines:
            save(env, data)
    for line in lines:
        logger.info("homelab: %s's request %s was cancelled (its menu was lowered by %s)", agent, line.get("label"), by)
    return lines


def pending(env: Mapping[str, str], now: Optional[float] = None) -> List[Dict[str, Any]]:
    now = time.time() if now is None else now
    with _LOCK:
        rows = load(env)["requests"].values()
    return sorted((r for r in rows if now - float(r.get("ts") or 0) < ASK_KEEP_S), key=lambda r: -float(r["ts"]))


def recent(env: Mapping[str, str], since: float) -> List[Dict[str, Any]]:
    with _LOCK:
        return [l for l in load(env)["log"] if float(l.get("ts") or 0) >= since]


def _audit(user_id: Optional[str], line: Mapping[str, Any]) -> None:
    try:
        import gateway.auth.db as auth_db
        auth_db.write_audit_log(user_id, "homelab_" + line["event"], target_type="homelab_action",
                                target_id=line.get("action") or None,
                                metadata={k: line[k] for k in ("agent", "label", "kind", "by", "status", "rid", "for") if line.get(k) not in (None, "")})
    except Exception as e:
        logger.warning("homelab: audit log failed: %s", type(e).__name__)


# ── the agent's side ─────────────────────────────────────────────────────────────────────────

NOT_SET_UP = ("No homelab actions are set up, so you can do nothing on the homelab. The Household Admin looks after it; "
              "say so plainly.")
PRACTICE = " Logos is in practice mode: nothing on the homelab was called."
NO_MENU_TELL = ("Refused: you have no homelab menu. Only the household agent has one. Say so plainly, and do not try "
                "another way round.")
UNKNOWN_TELL = "There is no homelab action called {aid}. You can only use the ones homelab_actions lists: {ids}."
READ_ONLY_TELL = ("Refused: you may only read the homelab, never change it. {label} is a change. Tell your person "
                  "that the Household Admin can do it, and do not try another way round.")
READ_LIMIT_TELL = "Refused: you read the homelab {n} times in the last hour, the most allowed. Try again later."
ASK_LIMIT_TELL = ("Refused: you asked for {n} homelab changes today, the most allowed. Tell your person the "
                  "Household Admin can do it; do not ask again today.")
OPEN_LIMIT_TELL = "Refused: {n} homelab changes are already waiting for an answer. Wait for those first."
WAITING_TELL = "Already asked: {label} is waiting for {who} to approve it. Nothing has changed yet."
ASKED_TELL = ("Asked. {label} is a change, so it does not happen on your word: Logos has asked {who} to approve "
              "it (Notifications, with a phone alert). Nothing changes until they tap Approve. Tell your person "
              "so in one line; homelab_actions shows the answer later.")


def _who(approvers: List[str]) -> str:
    try:
        from gateway import voice_id
        names = [voice_id.display_name(p) for p in approvers]
    except Exception:
        names = list(approvers)
    return " or ".join(names) or "the Household Admin"


def approvers_of(menu: Mapping[str, Any], admins: List[str]) -> List[str]:
    """Who answers: the menu's approvers that are Logos admins; every admin when none is named."""
    admins = [a.lower() for a in admins]
    named = [u for u in menu.get("approvers") or [] if u in admins]
    return named or admins


def menu_for(env: Mapping[str, str], agent: str, agent_def: Mapping[str, Any], now: Optional[float] = None) -> Dict[str, Any]:
    """What the agent may do and what became of its questions (last day). Never secrets or addresses."""
    now = time.time() if now is None else now
    if not uses_gate(agent_def):          # a person's agent has the connectors only: nothing of the menu, ever
        return {"actions": [], "live": False, "may_change": False, "your_requests": [], "tell": NO_MENU_TELL}
    menu = load_menu(env)
    changes = may_change(agent_def)
    actions = [{"id": a["id"], "label": a["label"], "kind": a["kind"],
                **({"about": a["about"]} if a["about"] else {}),
                **({"note": "you may not ask for this: read only"} if a["kind"] == "change" and not changes else {})}
               for a in menu["actions"].values()]
    with _LOCK:
        data = load(env)
    asked = [{"id": r["id"], "action": r["action"], "label": r["label"], "state": "waiting"}
             for r in data["requests"].values() if r["agent"] == agent and now - float(r["ts"]) < ASK_KEEP_S]
    for l in data["log"]:
        if l.get("agent") == agent and l.get("rid") and now - float(l["ts"]) < ASK_KEEP_S and l["event"] in (
                "done", "failed", "denied", "expired", "approved_practice", "granted"):
            asked.append({"id": l["rid"], "action": l["action"], "label": l["label"],
                          "state": {"approved_practice": "approved (practice: nothing was called)"}.get(l["event"], l["event"]),
                          **({"status": l["status"]} if "status" in l else {})})
    out: Dict[str, Any] = {"actions": actions, "live": menu["live"], "may_change": changes, "your_requests": asked}
    if not actions:
        out["tell"] = NOT_SET_UP
    elif not menu["live"]:
        out["tell"] = "Practice mode: actions are written down, nothing on the homelab is called yet."
    return out


def _ask(env: Mapping[str, str], data: Dict[str, Any], now: float, agent: str, action: Mapping[str, Any],
         approvers: List[str], live: bool, kind: str = "change",
         extra: Optional[Mapping[str, Any]] = None) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], Dict[str, Any]]:
    """Make one question for the approvers, within the limits (one per action, ASKS_PER_DAY, MAX_OPEN). Called with
    the lock held and the store loaded; saves it. A change from the menu and a connector's question (access to a
    Docmost space: ``kind`` "space", with ``extra`` kept on the question) share it, so they share the limits."""
    aid = action["id"]
    mine = [r for r in data["requests"].values() if r["agent"] == agent]
    same = next((r for r in mine if r["action"] == aid), None)
    if same is not None:
        save(env, data)
        return {"done": False, "asked": True, "reason": "waiting",
                "tell": WAITING_TELL.format(label=action["label"], who=_who(same["approvers"]))}, None, {}
    today = sum(1 for l in data["log"] if l["agent"] == agent and l["event"] == "asked" and now - float(l["ts"]) < 86400)
    if today >= ASKS_PER_DAY:
        line = _log(data, now, agent, "refused_limit", action)
        save(env, data)
        return {"done": False, "reason": "rate_limited", "tell": ASK_LIMIT_TELL.format(n=today)}, None, line
    if len(mine) >= MAX_OPEN:
        line = _log(data, now, agent, "refused_limit", action)
        save(env, data)
        return {"done": False, "reason": "rate_limited", "tell": OPEN_LIMIT_TELL.format(n=len(mine))}, None, line
    if not approvers:
        line = _log(data, now, agent, "refused_no_approver", action)
        save(env, data)
        return {"done": False, "reason": "no_approver",
                "tell": "Refused: Logos has no admin to approve homelab changes. Nothing changed."}, None, line
    rid = hashlib.sha256(f"{agent}|{aid}|{now}|{os.urandom(4).hex()}".encode()).hexdigest()[:12]
    req = {"id": rid, "agent": agent, "action": aid, "label": action["label"], "about": action.get("about", ""),
           "kind": kind, "ts": now, "approvers": approvers, "live": live, **(extra or {})}
    data["requests"][rid] = req
    line = _log(data, now, agent, "asked", action, rid=rid)
    save(env, data)
    logger.info("homelab: %s asked for %s; asking %s", agent, aid, ", ".join(approvers))
    return {"done": False, "asked": True, "tell": ASKED_TELL.format(label=action["label"], who=_who(approvers))}, dict(req), line


def act(env: Mapping[str, str], agent: str, agent_def: Mapping[str, Any], action_id: Any, admins: List[str],
        now: Optional[float] = None, runner: Runner = run_action) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], Dict[str, Any]]:
    """The agent's call: (its answer, the new question or None, the log line). Blocking; never raises."""
    now = time.time() if now is None else now
    if not uses_gate(agent_def):          # checked here too, not only at the door: the menu is the gate's agents' alone
        with _LOCK:
            data = load(env)
            line = _log(data, now, agent, "refused_not_allowed", str(action_id or "")[:60])
            save(env, data)
        return {"done": False, "reason": "not_allowed", "tell": NO_MENU_TELL}, None, line
    menu = load_menu(env)
    aid = str(action_id or "")[:60]
    action = menu["actions"].get(aid)
    with _LOCK:
        data = load(env)
        _tidy(data, now)
        if action is None:
            line = _log(data, now, agent, "refused_unknown", aid)
            save(env, data)
            ids = ", ".join(menu["actions"]) or "none"
            return {"done": False, "reason": "unknown", "tell": UNKNOWN_TELL.format(aid=aid or "(none)", ids=ids)
                    if menu["actions"] else NOT_SET_UP}, None, line
        if action["kind"] == "read":
            n = sum(1 for l in data["log"] if l["agent"] == agent and l["event"] in ("read", "read_practice")
                    and now - float(l["ts"]) < 3600)
            if n >= READS_PER_HOUR:
                line = _log(data, now, agent, "refused_limit", action)
                save(env, data)
                return {"done": False, "reason": "rate_limited", "tell": READ_LIMIT_TELL.format(n=n)}, None, line
            if not menu["live"]:
                line = _log(data, now, agent, "read_practice", action)
                save(env, data)
                return {"done": False, "reason": "practice", "tell": f"{action['label']}: not read." + PRACTICE}, None, line
            save(env, data)
        else:
            if not may_change(agent_def):
                line = _log(data, now, agent, "refused_read_only", action)
                save(env, data)
                return {"done": False, "reason": "read_only", "tell": READ_ONLY_TELL.format(label=action["label"])}, None, line
            return _ask(env, data, now, agent, action, approvers_of(menu, admins), menu["live"])
    # A read, live: run it outside the lock.
    result = runner(action, env)
    with _LOCK:
        data = load(env)
        line = _log(data, time.time(), agent, "read", action, status=result["status"])
        save(env, data)
    logger.info("homelab: %s read %s (%s)", agent, aid, result["status"])
    tell = (f"{action['label']}: answered {result['status']}." if result["ok"]
            else f"{action['label']}: it did not work ({result['status'] or 'no answer'}). Say so plainly; do not retry in a loop.")
    return {"done": result["ok"], "status": result["status"], "result": result["text"], "tell": tell}, None, line


# ── the approver's side ──────────────────────────────────────────────────────────────────────

def decide(env: Mapping[str, str], rid: str, decision: str, user: Mapping[str, Any], now: Optional[float] = None,
           runner: Runner = run_action, where: Any = None) -> Tuple[int, Dict[str, Any], Optional[Dict[str, Any]]]:
    """``approve`` runs the change (live) or writes it down (practice); ``deny`` does not. Only an
    approver who has homelab_approve: whoever manages Logos (4 Dec: a Logos capability, as the approvers are Logos
    admins; ``where`` is no longer used). (status, body, log line). Blocking."""
    now = time.time() if now is None else now
    if decision not in ("approve", "deny"):
        return 404, {"error": "not_found"}, None
    me = str(user.get("username") or "").lower()
    with _LOCK:
        data = load(env)
        _tidy(data, now)
        req = data["requests"].get(rid)
        if req is None:
            save(env, data)
            return 404, {"error": "not_found", "message": "That has already been answered, or it ran out of time."}, None
        # A Docmost space for a person's own agent: its person may answer too (``person`` is written on the
        # question from the agent's definition when it is asked, never from what the agent sent). Nothing else.
        own = req.get("kind") == "space" and bool(me) and me == req.get("person")
        if not own and (not rbac.is_admin(user, "homelab_approve") or me not in (req.get("approvers") or [])):
            line = _log(data, now, req["agent"], "refused_not_approver", req, by=me, rid=rid)
            save(env, data)
            return 403, {"error": "forbidden", "message": "Only whoever manages Logos can answer this."}, line
        menu = load_menu(env)
        action = menu["actions"].get(req["action"])
        data["requests"].pop(rid)
        if decision == "deny":
            line = _log(data, now, req["agent"], "denied", req, by=me, rid=rid)
            save(env, data)
            return 200, {"ok": True, "decision": "deny", "message": f"Denied. {req['label']} was not done."}, line
        if req.get("kind") == "space":
            # A connector's question: the yes is kept (the agent may read that Docmost space from now on); nothing
            # is called. Refused when the space was taken off DOCMOST_SPACES meanwhile: the config is the outer limit.
            from gateway import home_connectors
            if not home_connectors.still_offered(env, req):
                line = _log(data, now, req["agent"], "failed", req, by=me, rid=rid, status=0)
                save(env, data)
                return 409, {"error": "gone", "message": f"{req.get('space_name')} is no longer among the Docmost spaces "
                                                         "on offer, so nothing was done."}, line
            data["grants"].setdefault(req["agent"], {})[req["space"]] = {"name": req.get("space_name", ""), "by": me, "ts": now}
            line = _log(data, now, req["agent"], "granted", req, by=me, rid=rid)
            save(env, data)
            logger.info("homelab: %s let %s read a Docmost space", me, req["agent"])
            return 200, {"ok": True, "decision": "approve",
                         "message": f"Approved. It can now read the Docmost space {req.get('space_name')}. "
                                    "Take it away again in Household › Home connectors."}, line
        if req.get("kind") == "mcp":
            # A tool of a home service that can change things (gateway/mcp_connectors.py): the yes makes the call
            # that was asked, with the arguments the approver was shown.
            from gateway import mcp_connectors
            action = {"id": req["action"], "label": req["label"], "kind": "mcp"}
            runner = lambda _a, e: mcp_connectors.run_approved(e, req)        # noqa: E731
        elif action is None or action["kind"] != "change":
            line = _log(data, now, req["agent"], "failed", req, by=me, rid=rid, status=0)
            save(env, data)
            return 409, {"error": "gone", "message": f"{req['label']} is no longer on the menu, so nothing was done."}, line
        # Asked in practice mode, and shown to the approver as "approving only writes it down": that is all the
        # approval does, even if the menu went live meanwhile (7 Dec: it ran for real).
        elif not menu["live"] or req.get("live") is False:
            line = _log(data, now, req["agent"], "approved_practice", action, by=me, rid=rid)
            save(env, data)
            return 200, {"ok": True, "decision": "approve",
                         "message": f"Approved. Practice mode: {req['label']} was written down, nothing was called."
                                    + (" It was asked before the menu went live: ask again to do it." if menu["live"] else "")}, line
        save(env, data)
    try:
        result = runner(action, env)
    except Exception as e:              # the question is answered and gone by now: what happened is always written down
        logger.exception("homelab: running %s failed", req["action"])
        result = {"ok": False, "status": 0, "text": f"It could not be run ({type(e).__name__})."}
    with _LOCK:
        data = load(env)
        line = _log(data, time.time(), req["agent"], "done" if result["ok"] else "failed", action, by=me,
                    rid=rid, status=result["status"])
        save(env, data)
    logger.info("homelab: %s approved %s for %s (%s)", me, req["action"], req["agent"], result["status"])
    if result["ok"]:
        return 200, {"ok": True, "decision": "approve", "message": f"Done: {req['label']} (answered {result['status']}).",
                     "result": result["text"]}, line
    return 200, {"ok": False, "decision": "approve",
                 "message": f"Approved, but it did not work: {result['text'] or result['status']}", "result": result["text"]}, line


# ── what the approvers see ───────────────────────────────────────────────────────────────────

EVENT_WORDS = {"done": "Done", "failed": "Did not work", "denied": "Denied", "expired": "Not answered in a day",
               "cancelled": "Cancelled: its homelab menu was lowered in Settings › Permissions",
               "approved_practice": "Approved (practice: nothing was called)",
               "refused_read_only": "Refused: the agent may only read",
               "refused_limit": "Refused: too many tries", "refused_unknown": "Refused: not on the menu",
               "refused_not_approver": "Refused: someone who is not an approver tried to answer",
               "refused_not_allowed": "Refused: an agent without the homelab menu tried to use it",
               # The connectors (gateway/home_connectors.py).
               "jelly_requested": "Requested in Jellyseerr. No approval is needed for these",
               "jelly_failed": "Jellyseerr did not take the request",
               "granted": "Approved: it can read this Docmost space", "revoked": "Access taken away",
               "refused_no_access": "Refused: that Docmost space is not approved for it"}


def notification_items(env: Mapping[str, str], user: Mapping[str, Any], visible: Mapping[str, str], now: float,
                       since: float, where: Any = None) -> List[Dict[str, Any]]:
    """For GET /api/v2/notifications: the questions (approvers only) and the week's answers and
    refusals (homelab_approve: whoever manages Logos; ``where`` is no longer used). Never a reply's text."""
    me = str(user.get("username") or "").lower()
    admin = rbac.is_admin(user, "homelab_approve")

    def mine(agent: Any) -> bool:
        return True
    items: List[Dict[str, Any]] = []
    for r in pending(env, now):
        # Someone who does not manage Logos sees one thing only: their own agent's question about a Docmost space.
        if not (r.get("kind") == "space" and me and me == r.get("person")) and (
                not admin or me not in (r.get("approvers") or []) or not mine(r["agent"])):
            continue
        who = visible.get(r["agent"]) or r["agent"]
        text = (r.get("about") + ". " if r.get("about") else "") + (
            "Asked in its chat. Nothing happens until you approve." if r.get("live")
            else "Practice mode: approving only writes it down.")
        items.append({"id": f"homelab:{r['id']}", "kind": "homelab", "type": "needs", "ts": float(r["ts"]),
                      "agent": r["agent"], "who": who, "rid": r["id"],
                      "title": f"{who} wants to: {r['label']}", "text": text})
    for l in recent(env, since) if admin else []:
        if l.get("event") not in EVENT_WORDS or not mine(l.get("agent")):
            continue
        who = visible.get(l["agent"]) or l["agent"]
        by = "You" if l.get("by") == me else str(l.get("by") or "").capitalize()
        text = EVENT_WORDS[l["event"]] + (f" · {by}" if by and l["event"] in ("done", "failed", "denied", "approved_practice", "granted", "revoked") else "")
        items.append({"id": f"homelablog:{l['agent']}:{l.get('action')}:{int(float(l['ts']))}", "kind": "homelab_done",
                      "type": "update", "ts": float(l["ts"]),
                      "agent": l["agent"], "who": who, "title": f"Homelab: {l.get('label') or l.get('action')}",
                      "text": text + (f" · for {l['for']}" if l.get("for_known") else
                                      f" · {who} says {l['for']} asked" if l.get("for") else "")})
    return items


def push_message(req: Mapping[str, Any], private: bool) -> Dict[str, Any]:
    if private:
        return {"title": "Logos", "body": "Something needs you", "link": "#/noticeboard", "room": f"homelab-{req['id']}"}
    return {"title": f"An agent wants to: {req['label']}", "body": "Approve or Deny, in Logos Notifications.",
            "link": "#/noticeboard", "room": f"homelab-{req['id']}"}


async def alert(app: Any, req: Mapping[str, Any]) -> int:
    """A phone alert to each approver. Returns how many were sent; never raises."""
    sent = 0
    try:
        from gateway import push
        for username in req.get("approvers") or []:
            sent += await push.send_to(app, username, "requests", push_message(req, push.alerts_private(username)))
    except Exception as e:
        logger.warning("homelab: phone alert failed: %s", type(e).__name__)
    return sent


# ── HTTP ─────────────────────────────────────────────────────────────────────────────────────

def _runtime(app: Any) -> Any:
    from gateway import agent_chat
    return agent_chat.runtime_of(app.get("sandbox_backend"))


def admins() -> List[str]:
    """The usernames of active Logos admins. Blocking; [] on any trouble (then nobody can approve)."""
    try:
        import gateway.auth.db as auth_db
        rows, _ = auth_db.list_users(page=1, limit=100, role="admin", status="active")
        return [str(r["username"]).lower() for r in rows if r.get("username")]
    except Exception as e:
        logger.warning("homelab: admins could not be read: %s", type(e).__name__)
        return []


CONNECTOR_OPS = ("jellyseerr", "docmost", "mcp")      # mcp: the servers added on the page (gateway/mcp_connectors.py)
CONNECTORS_ENV = "LOGOS_HOMELAB_CONNECTORS"
CONNECTORS_ONLY_ENV = "LOGOS_HOMELAB_CONNECTORS_ONLY"      # set for a person's agent: its plugin offers no menu tools
CONNECTORS_CELL = "network.connectors"                     # Settings › Permissions: "Jellyseerr and Docmost"
CONNECTORS_OFF_TELL = ("Refused: Jellyseerr and Docmost are turned off for you in Settings › Permissions (Home network). "
                       "Whoever manages Logos, or the household's admin, can turn them back on there. Say so if asked, "
                       "and do not try another way round.")
ASKS_OFF_TELL = " (Requesting and asking are turned off for you in Settings › Permissions: Home network, Jellyseerr and Docmost.)"


def connectors_set_up(env: Mapping[str, str]) -> List[str]:
    """Which connectors have a config for this household (``env`` from :func:`household_env` or :func:`agent_env`): ``up`` writes them into the sandbox (CONNECTORS_ENV) so the
    plugin offers only those tools. Looks at the files only; whether a config is good is said at each call."""
    out = []
    if (connector_dir(env) / "jellyseerr").exists():
        out.append("jellyseerr")
    try:
        text = (connector_dir(env) / "docmost").read_text()
    except OSError:
        text = ""
    if any(l.strip().startswith("DOCMOST_SPACES=") and l.strip().split("=", 1)[1].strip() for l in text.splitlines()):
        out.append("docmost")
    from gateway import mcp_connectors
    if mcp_connectors.any_set_up(env):
        out.append("mcp")
    return out


TURNED_OFF_TELL = ("Refused: the homelab is turned off for you in Settings › Permissions (Home network, Homelab menu). "
                   "Whoever manages Logos, or the household's admin, can turn it back on there. Say so if asked, and do not try another way round.")
CHANGES_OFF_TELL = " (Asking for changes is turned off for you in Settings › Permissions: Home network, Homelab menu.)"


async def handle_gate(request: "Any") -> "Any":
    """POST /api/v2/homelab/gate {agent, token, op, action?} — from the agent's plugin."""
    import asyncio
    from aiohttp import web
    try:
        body = await request.json()
        agent, token, op = str(body["agent"]), str(body["token"]), str(body.get("op") or "menu")
    except (ValueError, KeyError, TypeError, AttributeError):
        return web.json_response({"error": "bad_request"}, status=400)
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", agent) or not valid(agent, token):
        return web.json_response({"error": "forbidden"}, status=403)
    runtime = _runtime(request.app)
    if runtime is None or agent not in runtime.defined():
        return web.json_response({"error": "forbidden"}, status=403)
    agent_def = await asyncio.to_thread(runtime.load, agent)
    allowed = ops_for(agent_def)
    if not allowed:
        return web.json_response({"error": "forbidden", "tell": "You have no homelab access."}, status=403)
    env = runtime.env
    if op not in allowed:
        # A person's agent asking for the menu or one of its actions (its plugin never does; something else did),
        # or an op that does not exist. Refused here, before anything of the menu is read, and written down.
        if op in ("menu", "run"):
            logger.warning("homelab gate: %s by agent %s refused: it has the connectors only", op, agent)
            out, _req, line = await asyncio.to_thread(act, env, agent, agent_def, body.get("action"), [])
            _audit(None, line)
            return web.json_response({**out, "error": "forbidden"}, status=403)
        return web.json_response({"error": "bad_request", "tell": "op is menu or run."}, status=400)
    # Settings › Permissions (4 Dec): "Homelab menu" lowered for it. Asked at each call. No access: nothing of the
    # menu; Read: as if its definition had no ``changes`` (a change is refused before anyone is asked).
    from gateway import permission_table
    lowered = await asyncio.to_thread(permission_table.level_of, env, agent, "network.homelab")
    if lowered == "none":
        logger.info("homelab gate: %s by agent %s refused: turned off in Permissions", op[:10], agent)
        return web.json_response({"error": "turned_off", "done": False, "reason": "turned_off", "tell": TURNED_OFF_TELL},
                                 status=403)
    if lowered == "read" and may_change(agent_def):
        agent_def = {**agent_def, "homelab": {**settings(agent_def), "changes": False}}
    else:
        lowered = ""
    if op == "menu":
        return web.json_response(await asyncio.to_thread(menu_for, env, agent, agent_def))
    who = await asyncio.to_thread(admins)
    asks_off = False
    if op == "run":
        out, req, line = await asyncio.to_thread(act, env, agent, agent_def, body.get("action"), who)
    else:
        # A connector: its own fixed actions with typed arguments, checked there. The same limits on asking and the
        # same log. Its own cell in Settings › Permissions ("Jellyseerr and Docmost"), asked at each call: No access
        # refuses everything, Read leaves looking (no request for a film, no question about a space). For the
        # household agent "Homelab menu" lowered to Read does the same, as it may then ask for nothing.
        from gateway import home_connectors
        level = await asyncio.to_thread(permission_table.level_of, env, agent, CONNECTORS_CELL)
        if level == "none":
            logger.info("homelab gate: %s by agent %s refused: connectors turned off in Permissions", op, agent)
            return web.json_response({"error": "turned_off", "done": False, "reason": "turned_off",
                                      "tell": CONNECTORS_OFF_TELL}, status=403)
        asks_off = level == "read" and may_ask(agent_def)
        if op == "mcp":
            from gateway import mcp_connectors
            out, req, line = await asyncio.to_thread(mcp_connectors.handle, agent_env(env, agent_def), agent,
                                                     body.get("action"), body.get("args"), who,
                                                     may_ask(agent_def) and not asks_off)
        else:
            out, req, line = await asyncio.to_thread(home_connectors.handle, agent_env(env, agent_def), agent, agent_def, op,
                                                 body.get("action"), body.get("args"), who,
                                                 None, may_ask(agent_def) and not asks_off)
    if out.get("reason") == "read_only" and (lowered or asks_off):
        out = {**out, "tell": out["tell"] + (ASKS_OFF_TELL if asks_off else CHANGES_OFF_TELL)}
    if line:
        _audit(None, line)
    if req is not None:
        await alert(request.app, req)
    return web.json_response(out)


async def handle_decide(request: "Any") -> "Any":
    import asyncio
    from aiohttp import web
    from gateway.dashboard_api import _user
    user = _user(request)
    try:            # the role as it is now, not as the login token remembers it
        import gateway.auth.db as auth_db
        row = await asyncio.to_thread(auth_db.get_user_by_id, user.get("id")) if user.get("id") else None
        user = {**user, "role": str((row or {}).get("role") or "")}
    except Exception:
        user = {**user, "role": ""}
    runtime = _runtime(request.app)
    if runtime is None:
        return web.json_response({"error": "no_backend"}, status=503)
    from gateway import households_api
    where = await asyncio.to_thread(households_api.where_sync, runtime, user)
    status, body, line = await asyncio.to_thread(decide, runtime.env, request.match_info["rid"],
                                                 request.match_info["decision"], user, where=where)
    if line:
        _audit(user.get("id") or None, line)
    if status == 200:                       # answered: its alert leaves every approver's phone
        from gateway import push
        await push.take_back(request.app, None, [f"homelab-{request.match_info['rid']}"[:120]])
    return web.json_response(body, status=status)


def notifications_for(app: Any, user: Mapping[str, Any], visible: Mapping[str, str], now: float, since: float) -> List[Dict[str, Any]]:
    """For dashboard_api.handle_notifications. Blocking; [] on any trouble (the feed still shows)."""
    try:
        runtime = _runtime(app)
        env = runtime.env if runtime is not None else os.environ
        from gateway import households_api
        return notification_items(env, user, visible, now, since, where=households_api.where_sync(runtime, user))
    except Exception as e:
        logger.warning("homelab: notifications could not be read: %s", e)
        return []


def register(app: "Any") -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_post(PATH, handle_gate)
    app.router.add_post("/api/v2/homelab/{rid}/{decision}", require_csrf(handle_decide))
    from gateway import home_connectors
    home_connectors.register(app)
