"""Skills (30 Nov): every skill the agents wrote, and a household library of the ones people chose to share.

hermes lets an agent write its own skills (``skill_manage``): a ``SKILL.md`` (front matter with ``name`` and
``description``, then the instructions) in a folder under ``/opt/data/skills`` in its home volume. Until now each
skill stayed with the agent that wrote it. This module adds three things (docs/skills.md):

* **The Skills screen** (In your home) lists every skill each agent made: its name and one line about it, which agent, and facts
  (3 Dec): who made it (the agent in a conversation, or hermes's background curator) and when, how many times it
  was loaded and changed, and when last. The skills hermes ships (``.bundled_manifest``), any from a hub
  (``.hub/lock.json``) and archived ones (``skills/.archive``) are left out. Read by a short-lived helper container
  with no network and the home volume mounted read-only (as gateway/agent_stats.py); from hermes's ``state.db``
  only the *name* and *action* of ``skill_manage`` and ``skill_view`` calls are read, never what was written; from
  hermes's ``skills/.usage.json`` the counts and times, from ``skills/.curator_ledger.jsonl`` who did what when,
  never the files it keeps. A person sees their own agents'
  skills in full (the household agent's too: it is theirs); whoever manages Logos also sees every other agent's
  skill names and descriptions, never another person's skill text unless it was shared.
* **Share.** The skill's person presses Share: the Advisor's privacy filter (``web_service.Filter``: the
  home-names list, contact details, account numbers, addresses, keys, private network addresses; plus dates of
  birth, as gateway/advisor_service.py) is run over the text, line by line. Blocked: which rule, on which line,
  and the person edits or cancels. Also refused here (4 Dec): a street address written out, a password or PIN
  written after its label ("password: …", "pw …", "PIN 1234"); see :data:`SKILL_PATTERNS`. Passed: the exact text for a
  last yes, then it is copied into the household's **shared skills library**, ``~/.config/logos/skills-library.json``
  (owner-only), versioned, with who shared it and when. Unshare takes it out of the library; copies agents already
  took stay theirs.
* **One library per household** (4 Dec; several households share one Logos, docs/households.md). Each shared skill
  keeps the household it was shared in (the sharer's; their agent's when they are in none). Only that household's
  people and agents find and read it; whoever manages Logos sees every one (with its household), a household admin
  also those of the households they manage. Skills shared before this belong to their sharer's household
  (:meth:`Library.adopt`, done once on first use; with no households at all there are no walls and nothing is
  written). One file still holds them all.
* **Look before making.** The agents' plugin ``logos-skills-library`` (infra/agent-plugins) gives
  ``skills_library_search(query)`` and ``skills_library_take(id)`` (and, 5 Dec, ``skills_library_want(what)``: what
  it was missing when nothing fits, gateway/skills_wanted.py). They post here, on the one dashboard path the
  sandbox may reach (policy rule ``skills_library``), signed with the agent's own token (worked out from its name
  under the alert key, as gateway/agent_prefs.py). Taking returns the text; the plugin makes it the agent's own
  skill with hermes's own ``skill_manage``. Local only: no outside skill hub.

Standard library only at the top: scripts/logos-agent loads this file by path (agent_runtime._sibling).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from gateway.auth import rbac

logger = logging.getLogger(__name__)

AGENT_PATH = "/api/v2/skills-library"           # the agents' one path (POST {agent, token, action, ...})
TOKEN_ENV = "LOGOS_SKILLS_TOKEN"
URL_ENV = "LOGOS_SKILLS_URL"
STORE_ENV = "LOGOS_SKILLS_STORE_URL"             # the dashboard's: where the skill store is (gateway/skills_store.py)
STORE_FLAG = "LOGOS_SKILLS_STORE"                # the agents': "1" when a store is set, so the plugin offers its two store tools
FILE = "skills-library.json"                     # in ~/.config/logos
MAX_TEXT = 30_000                                # characters of one shared skill
MAX_ENTRIES = 300
MAX_VERSIONS = 20                                # kept per shared skill (the newest)
CACHE_SECONDS = 60
NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
_AGENT = re.compile(r"[a-z][a-z0-9-]{0,31}")
_ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,80}")
DOB = re.compile(r"\b(?:born|date of birth|d\.?o\.?b\.?)\b", re.I)    # as gateway/advisor_service.py

# What a skill must not carry beyond the web reader's filter (4 Dec): a street address written out, and a password or PIN
# written after its label. Careful, as a skill is instructions: "ask for their password", "the PIN is in the safe",
# "password: <ask them>" and "Step 2 Close the lid" pass.
_STREET_EN = (r"Street|St|Road|Rd|Avenue|Ave|Lane|Ln|Drive|Close|Way|Court|Crescent|Place|Terrace|Gardens|Grove|"
              r"Boulevard|Blvd|Square|Mews|Row|Walk|Hill|Park|Rise|View|Parade")
_STREET_FR = r"rue|avenue|av\.|boulevard|bd|chemin|allée|allee|impasse|place|quai|route|cours|square"
_SECRET_WORD = r"(?:passwords?|passcode|passphrase|passwd|pwd|pw|wi-?fi\s+(?:key|password|code)|pin(?:\s+(?:code|number))?|" \
               r"(?:door|alarm|gate|lock|key\s*safe|safe)\s+code)"
# The words after a label that are not a secret: instructions and placeholders.
_NOT_SECRET = {
    "a", "an", "the", "your", "their", "his", "her", "my", "our", "its", "this", "that", "it", "is", "was", "are", "be",
    "in", "on", "at", "from", "of", "for", "to", "with", "by", "as", "and", "or", "not", "no", "none", "never", "n/a",
    "ask", "asked", "see", "use", "used", "using", "stored", "kept", "saved", "required", "optional", "needed", "set",
    "unset", "unknown", "same", "blank", "empty", "hidden", "secret", "redacted", "change", "changed", "reset", "enter",
    "entered", "type", "typed", "given", "provided", "if", "when", "then", "only", "must", "should", "will", "can", "may",
    "env", "environment", "variable", "string", "value", "here", "there", "below", "above", "manager", "vault", "prompt",
    "masked", "xxxx", "xxx", "tbd", "todo", "whatever", "something", "nothing", "known", "shown", "stars",
    "they", "them", "we", "you", "he", "she", "us", "i", "every", "each", "all", "any", "one", "first", "new", "old",
    "sign-in", "login", "hash", "hashed", "field", "box", "screen", "page", "done", "line", "lines", "check",
}
SKILL_PATTERNS = [
    ("a street address", re.compile(
        rf"\b\d{{1,5}}[A-Za-z]?,?\s+(?:[A-Z][\w'’.-]*\s+){{1,3}}(?:{_STREET_EN})\b(?!\s*(?:\(|=|:))")),
    ("a street address", re.compile(
        rf"\b\d{{1,4}}(?:\s?(?:bis|ter))?,?\s+(?i:{_STREET_FR})\s+(?:(?:de\s+la|des|du|de|d['’]|l['’])\s*)?[A-ZÉÈÀ]\w+")),
]
_SECRET_COLON = re.compile(rf"(?i)\b{_SECRET_WORD}\b[*_`'\"\s]*(?::|=)[*_`'\"\s]*(\S+)")
# Without ':' or '=' ("pw hunter2", "the PIN is 4821", "door code 1234"): fewer labels ("pwd" is a shell command).
_SPACE_WORD = r"(?:passwords?|passcode|pw|wi-?fi\s+(?:key|password|code)|pin(?:\s+(?:code|number))?|" \
              r"(?:door|alarm|gate|lock|key\s*safe|safe)\s+code)"
_SECRET_SPACE = re.compile(rf"(?i)\b{_SPACE_WORD}\b(?:\s+(?:is|was))?\s+[*_`'\"]*(\S+)")
_CODE_NAME = re.compile(r"^[A-Za-z_][\w]*(?:\.[A-Za-z_]\w*)*$")
_PLACEHOLDER = re.compile(r"^[<{\[$%(*#…/~]|^\.{2,}|^_+$|^x{3,}$", re.I)


def _secret_value(token: str, strict: bool) -> bool:
    """Whether the word after a password or PIN label is one: not a placeholder or an instruction word. ``strict`` (no
    ':' or '='): only a word that looks made up: digits, or letters with digits or symbols ("hunter2", "1234")."""
    t = token.strip("*_`'\".,;:!?)]}")
    if len(t) < 3 or _PLACEHOLDER.match(token) or t.casefold() in _NOT_SECRET or re.search(r"[({\[]|environ|getenv", t):
        return False
    if _CODE_NAME.match(t) and (re.search(r"pass|pw|pin|secret|str\b", t, re.I) or "." in t):
        return False                                    # code: "password": password, password: str, self.password
    if not strict:
        return True
    return bool(re.search(r"\d", t)) or bool(re.search(r"[A-Za-z]", t) and re.search(r"[^\w'’-]", t))


def skill_rule(line: str) -> Optional[str]:
    """What else stops a line of a skill from being shared (beyond the web reader's filter), or None."""
    for label, pattern in SKILL_PATTERNS:
        if pattern.search(line):
            return label
    for m in _SECRET_COLON.finditer(line):
        if _secret_value(m.group(1), strict=False):
            return "a password or PIN"
    for m in _SECRET_SPACE.finditer(line):
        if _secret_value(m.group(1), strict=True):
            return "a password or PIN"
    return None

# The reader: the agent's own Python, in its own image, no network, its home read-only. Prints one JSON object:
# {"skills": [{name, folder, description, category, files, changed, first, library_id}],
#  "calls": {name: {made, edits, views, sessions}}, "usage": {name: {counts, times}}, "ledger": [{ts, actor, action, skill, session}]}
# With a name as its argument it prints that one skill's SKILL.md instead ({"text", "files"}), never anything else.
READER = r'''
import json, os, sqlite3, sys
H = os.environ.get("HERMES_HOME") or "/opt/data"
S = os.path.join(H, "skills")
WANT = sys.argv[1] if len(sys.argv) > 1 else ""
def front(text):
    if not text.startswith("---"): return {}
    end = text.find("\n---", 3)
    if end < 0: return {}
    out, key = {}, None
    for line in text[3:end].splitlines():
        if not line.strip() or line.lstrip().startswith("#"): continue
        if line[:1] in " \t":
            if key in ("name", "description", "library_id"): out[key] = (out[key] + " " + line.strip()).strip()
            continue
        k, sep, v = line.partition(":")
        key = k.strip() if sep else None
        if not sep: continue
        v = v.strip()
        if v in (">", "|", ">-", "|-", ">+", "|+"): v = ""
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"": v = v[1:-1]
        out[key] = v
    return out
def known():
    got = set()
    try:
        for line in open(os.path.join(S, ".bundled_manifest"), encoding="utf-8"):
            n = line.strip().split(":", 1)[0]
            if n: got.add(n)
    except OSError: pass
    try: got |= set((json.load(open(os.path.join(S, ".hub", "lock.json"))) or {}).get("installed") or {})
    except Exception: pass
    return got
skip, out, found = known(), [], {}
for root, dirs, files in os.walk(S):
    dirs[:] = sorted(d for d in dirs if not d.startswith("."))
    if "SKILL.md" not in files: continue
    path = os.path.join(root, "SKILL.md")
    try: text = open(path, encoding="utf-8", errors="replace").read(200000)
    except OSError: continue
    f = front(text)
    name = str(f.get("name") or os.path.basename(root))[:64]
    if name in skip or os.path.basename(root) in skip: continue
    stamps, extra = [], []
    for r2, _d, fs in os.walk(root):
        for x in fs:
            p = os.path.join(r2, x)
            try: stamps.append(os.stat(p).st_mtime)
            except OSError: continue
            if p != path: extra.append(os.path.relpath(p, root))
    rel = os.path.relpath(root, S)
    cat = os.path.dirname(rel)
    found[name] = (text, sorted(extra)[:50])
    out.append({"name": name, "folder": os.path.basename(root), "description": str(f.get("description") or "")[:300],
                "category": cat, "files": len(extra), "changed": max(stamps or [0]), "first": min(stamps or [0]),
                "library_id": str(f.get("library_id") or "")[:80]})
if WANT:
    t = found.get(WANT)
    print(json.dumps({"text": t[0], "files": t[1]} if t else {"missing": True}))
    sys.exit(0)
keys = {k for s in out for k in (s["name"], s["folder"])}
calls = {}
def note(name, tool, action, ts, sid):
    if not isinstance(name, str) or not name: return
    o = calls.setdefault(name[:64], {"made": 0, "edits": [], "views": [], "sessions": []})
    if tool == "skill_view": o["views"].append(ts); return
    if action == "create": o["made"] = min(o["made"] or ts, ts)
    elif action in ("edit", "patch", "write_file", "remove_file"): o["edits"].append(ts)
    else: return
    if sid and sid not in o["sessions"]: o["sessions"].append(sid)
path = os.path.join(H, "state.db")
c = None
if os.path.exists(path):
    for q in ("mode=ro", "immutable=1"):
        try:
            c = sqlite3.connect(f"file:{path}?{q}", uri=True); c.execute("select 1 from sqlite_master limit 1"); break
        except sqlite3.Error: c = None
if c:
    # Only the tool's name, which skill and which action (create, edit…): never what it wrote. hermes's skill_manage
    # takes a list of operations, each with its own name and action; older calls had them at the top.
    arg = "coalesce(json_extract(t.value, '$.function.arguments'), json_extract(t.value, '$.arguments'))"
    ok = "json_valid(" + arg + ")"
    try: sid = "m.session_id" if "session_id" in [r[1] for r in c.execute("pragma table_info(messages)")] else "''"
    except sqlite3.Error: sid = "''"
    q = ("select m.timestamp, " + sid + ", coalesce(json_extract(t.value, '$.function.name'), json_extract(t.value, '$.name')), "
         "case when " + ok + " then json_extract(" + arg + ", '$.name') end, "
         "case when " + ok + " then json_extract(" + arg + ", '$.action') end, "
         "case when " + ok + " and json_type(" + arg + ", '$.operations') = 'array' then (select json_group_array("
         "json_array(json_extract(o.value, '$.name'), json_extract(o.value, '$.action'))) "
         "from json_each(" + arg + ", '$.operations') o) end "
         "from messages m, json_each(case when json_valid(m.tool_calls) and json_type(m.tool_calls) = 'array' "
         "then m.tool_calls else '[]' end) t where m.tool_calls like '%skill%'")
    try:
        for ts, sess, tool, name, action, ops in c.execute(q):
            if tool not in ("skill_manage", "skill_view"): continue
            ts = float(ts or 0)
            note(name, tool, action, ts, sess)
            try: ops = json.loads(ops) if ops else []
            except ValueError: ops = []
            for op in ops if isinstance(ops, list) else []:
                if isinstance(op, list) and len(op) == 2: note(op[0], tool, op[1], ts, sess)
    except sqlite3.Error: pass
# hermes's own records (tools/skill_usage.py, tools/skill_ledger.py): counts and times from .usage.json, and from
# the ledger who did what (actor, action, skill, when, which conversation): never the files before or after.
usage = {}
try:
    u = json.load(open(os.path.join(S, ".usage.json"), encoding="utf-8-sig"))
    for k, v in (u.items() if isinstance(u, dict) else []):
        if k in keys and isinstance(v, dict):
            usage[k] = {f: v.get(f) for f in ("view_count", "use_count", "last_viewed_at", "last_used_at", "created_at", "state")}
except Exception: pass
ledger = []
try:
    with open(os.path.join(S, ".curator_ledger.jsonl"), encoding="utf-8-sig", errors="replace") as fh:
        for line in fh:
            try: e = json.loads(line)
            except ValueError: continue
            if not isinstance(e, dict) or e.get("skill") not in keys: continue
            ev = e.get("evidence") if isinstance(e.get("evidence"), dict) else {}
            ledger.append({"ts": str(e.get("ts") or "")[:40], "actor": str(e.get("actor") or "")[:16],
                           "action": str(e.get("action") or "")[:32], "skill": e["skill"],
                           "session": str(ev.get("session_id") or "")[:120]})
except OSError: pass
calls = {k: v for k, v in calls.items() if k in keys}
print(json.dumps({"skills": out, "calls": calls, "usage": usage, "ledger": ledger[-2000:]}))
'''

_cache: Dict[str, tuple] = {}
_cache_lock = threading.Lock()


# ── who has what ─────────────────────────────────────────────────────────────────────────────

def uses_library(agent: Mapping[str, Any]) -> bool:
    """A sandboxed agent that belongs to someone (the household agent too); ``skills_library: false`` opts out."""
    a = agent or {}
    owners = a.get("owners")
    if isinstance(owners, str):
        owners = [owners]
    return a.get("sandbox") is not False and bool([o for o in owners or [] if str(o).strip()]) \
        and a.get("skills_library", True) is not False


def token_for(agent: str, env: Optional[Mapping[str, str]] = None, key: Optional[bytes] = None) -> str:
    if key is None:
        from gateway import alert_text
        key = alert_text.key(env)
    return hmac.new(key, f"skills-library:{agent}".encode(), hashlib.sha256).hexdigest()


def valid(agent: str, token: str, env: Optional[Mapping[str, str]] = None) -> bool:
    return bool(agent) and bool(token) and hmac.compare_digest(token_for(agent, env), token)


# ── reading an agent's skills ────────────────────────────────────────────────────────────────

def parse(out: Optional[str]) -> Optional[dict]:
    try:
        d = json.loads(out or "")
    except (TypeError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    skills = [s for s in d.get("skills") or [] if isinstance(s, dict) and isinstance(s.get("name"), str)]
    calls = d.get("calls") if isinstance(d.get("calls"), dict) else {}
    usage = d.get("usage") if isinstance(d.get("usage"), dict) else {}
    ledger = [e for e in d.get("ledger") or [] if isinstance(e, dict)]
    return {"skills": skills, "calls": calls, "usage": usage, "ledger": ledger}


CHANGES = {"edit", "patch", "write_file", "remove_file", "rollback", "consolidate", "rename"}
CURATOR_NEAR = 900          # seconds: a view this close to the curator writing the skill was the curator's


def _epoch(v: Any) -> float:
    """hermes writes ISO times (``2026-12-01T12:49:09.47+00:00``); the chat history, seconds."""
    if isinstance(v, (int, float)):
        return float(v)
    if not v:
        return 0.0
    from datetime import datetime, timezone
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp()


def _num(v: Any) -> int:
    try:
        return max(0, int(v or 0)) if not isinstance(v, bool) else 0
    except (TypeError, ValueError):
        return 0


def facts(s: Mapping[str, Any], raw: Mapping[str, Any]) -> dict:
    """One skill's facts, from the chat history (the agent's skill_view / skill_manage calls), hermes's usage file and
    its ledger, each matched by the skill's declared name and by its folder (hermes keys its own files by the name
    the skill was created under, which is the folder).

    * **made** / **made_by** / **made_from**: the ledger's (last) create: when, who (``agent``: the agent in a
      conversation; ``curator``: hermes's background curator; ``user``: by hand) and from how many conversations
      the create and its changes came. Without one, the create call in the chat history, else the oldest file.
    * **changes** / **changed**: how many times, and when last (the ledger, else the chat history's edit calls).
    * **loads** / **used**: how many times it was loaded, and when last: each skill_view call in the chat history,
      plus loads hermes counted outside a chat (scheduled jobs, a /skill command). Views the chat history has not got
      are the curator's own while it wrote the skill (its background review is not kept as a chat), so they count
      only for a skill the curator never touched."""
    keys = list(dict.fromkeys(k for k in (s.get("name"), s.get("folder")) if k))
    calls = [raw.get("calls", {}).get(k) or {} for k in keys]
    usage = [raw.get("usage", {}).get(k) or {} for k in keys]
    ledger = sorted((e for e in raw.get("ledger") or [] if e.get("skill") in keys), key=lambda e: _epoch(e.get("ts")))

    made, made_by, sessions, changes = 0.0, "", [], []
    creates = [e for e in ledger if e.get("action") == "create"]
    chat_made = min([float(c.get("made") or 0) for c in calls if c.get("made")] or [0])
    if creates:
        c = creates[-1]
        made, made_by = _epoch(c.get("ts")), str(c.get("actor") or "")
        sessions.append(c.get("session"))
    elif chat_made:
        made, made_by = chat_made, "agent"
    else:
        made = float(s.get("first") or 0)
    if ledger:
        for e in ledger:
            if e.get("action") in CHANGES and _epoch(e.get("ts")) >= made:
                changes.append(_epoch(e.get("ts")))
                sessions.append(e.get("session"))
    else:
        changes = sorted(t for c in calls for t in c.get("edits") or [] if float(t) >= made)
    if not creates:
        sessions += [x for c in calls for x in c.get("sessions") or []]
    sessions = {x for x in sessions if x}

    curator = [_epoch(e.get("ts")) for e in ledger if e.get("actor") == "curator"]
    views = sorted(float(t) for c in calls for t in c.get("views") or [])
    seen = sum(_num(u.get("view_count")) for u in usage)
    used_n = sum(_num(u.get("use_count")) for u in usage)
    elsewhere = max(0, used_n - seen)                       # loads that were not a skill_view: jobs, /skill
    unseen = 0 if curator else max(0, seen - len(views))   # views the chat history has not got
    loads = len(views) + elsewhere + unseen
    last = views[-1] if views else 0.0
    if elsewhere or unseen:
        t = max([_epoch(u.get(k)) for u in usage for k in ("last_used_at", "last_viewed_at")] or [0])
        if t and not any(abs(t - c) < CURATOR_NEAR for c in curator):
            last = max(last, t)
    return {"made": int(made), "made_by": made_by, "made_from": len(sessions), "changes": len(changes),
            "changed": int(max(changes or [0])), "loads": loads, "used": int(last) if loads else 0}


def merge(raw: Mapping[str, Any]) -> List[dict]:
    """The reader's parts as one row per skill: its name and line, and its facts (see ``facts``)."""
    rows = []
    for s in raw.get("skills") or []:
        rows.append({"name": s["name"], "description": str(s.get("description") or ""), "category": str(s.get("category") or ""),
                     "files": int(s.get("files") or 0), "library_id": str(s.get("library_id") or ""), **facts(s, raw)})
    return sorted(rows, key=lambda r: (-max(r["changed"], r["made"]), r["name"]))


def _run(runtime: Any, agent: str, argv: List[str]) -> Optional[str]:
    from gateway import agent_stats
    return agent_stats._run(runtime, f"logos-home-{agent}", "/opt/data", "/usr/local/bin/python3", agent_stats.AGENT_IMAGE,
                            ["-c", READER] + argv)


def skills_of(runtime: Any, agent: str, now: float = 0.0, fresh: bool = False) -> Optional[List[dict]]:
    """One agent's own skills (never their text), or None when its home could not be read. Blocks."""
    now = now or time.time()
    with _cache_lock:
        hit = _cache.get(agent)
    if hit and not fresh and now - hit[0] < CACHE_SECONDS:
        return hit[1]
    try:
        raw = parse(_run(runtime, agent, []))
    except Exception:
        raw = None
    rows = merge(raw) if raw is not None else None
    with _cache_lock:
        _cache[agent] = (now, rows)
    return rows


def text_of(runtime: Any, agent: str, name: str) -> Optional[dict]:
    """``{"text", "files"}`` of one skill, or None. Blocks."""
    if not NAME.fullmatch(name or ""):
        return None
    try:
        d = json.loads(_run(runtime, agent, [name]) or "")
    except (TypeError, ValueError):
        return None
    if not isinstance(d, dict) or not isinstance(d.get("text"), str):
        return None
    return {"text": d["text"], "files": [str(f) for f in d.get("files") or []]}


# ── the privacy check ────────────────────────────────────────────────────────────────────────

def front_matter(text: str) -> Optional[dict]:
    """hermes's own rule: front matter with name and description, then something after it. None when not."""
    import yaml
    if not text.startswith("---"):
        return None
    m = re.search(r"\n---\s*\n", text[3:])
    if not m:
        return None
    try:
        head = yaml.safe_load(text[3:m.start() + 3])
    except yaml.YAMLError:
        return None
    if not isinstance(head, dict) or not text[m.end() + 3:].strip():
        return None
    return head


def screen(text: str, check: Any) -> List[dict]:
    """What stops this text from being shared: ``[{"line": n or 0, "rule": "a phone number"}]``; [] when it may go.

    ``check`` is a ``web_service.Filter`` (its ``check`` raises with the rule's words). Line by line, so the person
    can see where; then the whole text, for anything that spans lines."""
    from gateway.web_service import Refused
    problems: List[dict] = []
    if len(text) > MAX_TEXT:
        problems.append({"line": 0, "rule": f"it is {len(text):,} characters; at most {MAX_TEXT:,} can be shared"})
    head = front_matter(text)
    if head is None or not head.get("name") or not head.get("description"):
        problems.append({"line": 1, "rule": "it needs its first lines: --- then name: and description:, then ---, then the instructions"})
    elif not NAME.fullmatch(str(head["name"])):
        problems.append({"line": 2, "rule": "the name is lower-case letters, digits, dots, dashes and underscores"})

    def rule_of(e: Exception) -> str:
        m = re.search(r"contains (.+?)[,.]", str(e))
        return m.group(1) if m else str(e).split(".")[0]
    flagged = False
    for i, line in enumerate(text.splitlines(), 1):
        if DOB.search(line):
            problems.append({"line": i, "rule": "a date of birth"})
            flagged = True
            continue
        extra = skill_rule(line)
        if extra:
            problems.append({"line": i, "rule": extra})
            flagged = True
            continue
        try:
            check.check(line)
        except Refused as e:
            problems.append({"line": i, "rule": rule_of(e)})
            flagged = True
    if not flagged:
        try:
            check.check(text)
        except Refused as e:
            problems.append({"line": 0, "rule": rule_of(e)})
    return problems


# ── the library ──────────────────────────────────────────────────────────────────────────────

def path(env: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if env is None else env
    base = env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME") or os.path.expanduser("~"), ".config")
    return Path(base) / "logos" / FILE


class Library:
    """The household's shared skills, in one owner-only JSON file::

        {"skills": {id: {"name", "description", "from_agent", "skill", "shared_by", "shared_at", "household",
                         "versions": [{"v", "text", "by", "agent", "at"}], "taken": [{"agent", "v", "at"}]}}}

    ``household``: the household it was shared in ("" for none; missing on a skill shared before 4 Dec until
    :meth:`adopt`). Sharing the same agent's skill again adds a version; Unshare removes the entry (copies taken stay)."""

    def __init__(self, file: Path):
        self.file = Path(file)
        self._lock = threading.Lock()

    def _load(self) -> Dict[str, dict]:
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        s = d.get("skills") if isinstance(d, dict) else None
        return s if isinstance(s, dict) else {}

    def _save(self, skills: Mapping[str, dict]) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"skills": skills}, f, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(tmp, self.file)
        os.chmod(self.file, 0o600)

    def entries(self) -> List[dict]:
        """Each shared skill, newest first, with its latest version's number (no text)."""
        out = []
        for sid, e in self._load().items():
            v = (e.get("versions") or [{}])[-1]
            out.append({"id": sid, "name": e.get("name", ""), "description": e.get("description", ""),
                        "from_agent": e.get("from_agent", ""), "skill": e.get("skill", ""),
                        "shared_by": v.get("by") or e.get("shared_by", ""), "first_shared": e.get("shared_at", 0),
                        "shared_at": v.get("at", 0), "version": v.get("v", 1), "household": e.get("household"),
                        **({"store": e["store"], "store_sha": e.get("store_sha", ""), "store_author": e.get("store_author", "")}
                           if e.get("store") else {}),
                        "taken": sorted({t.get("agent") for t in e.get("taken") or [] if t.get("agent")})})
        return sorted(out, key=lambda e: -float(e["shared_at"] or 0))

    def get(self, sid: str) -> Optional[dict]:
        e = self._load().get(sid)
        if not e:
            return None
        v = (e.get("versions") or [{}])[-1]
        return {"id": sid, "name": e.get("name", ""), "description": e.get("description", ""), "text": v.get("text", ""),
                "version": v.get("v", 1), "shared_by": v.get("by", ""), "shared_at": v.get("at", 0),
                "from_agent": e.get("from_agent", ""), "skill": e.get("skill", ""), "household": e.get("household"),
                **({"store": e["store"], "store_author": e.get("store_author", "")} if e.get("store") else {})}

    def adopt(self, home_of: Any) -> int:
        """Give each skill shared before households had libraries of their own the household of who shared it
        (``home_of(username)``: their household id, "" for none, None when it cannot be told). Written once; returns
        how many were given one."""
        with self._lock:
            skills = self._load()
            n = 0
            for e in skills.values():
                if "household" in e:
                    continue
                hid = home_of(e.get("shared_by") or "")
                if hid is None:
                    continue
                e["household"] = hid
                n += 1
            if n:
                self._save(skills)
            return n

    def find(self, agent: str, skill: str) -> Optional[str]:
        """The library id of this agent's skill, when it was shared."""
        for sid, e in self._load().items():
            if e.get("from_agent") == agent and e.get("skill") == skill and not e.get("store"):
                return sid
        return None

    def share(self, *, agent: str, skill: str, text: str, by: str, now: float = 0.0, household: Optional[str] = None) -> dict:
        head = front_matter(text) or {}
        name, about = str(head.get("name") or skill), " ".join(str(head.get("description") or "").split())[:300]
        now = now or time.time()
        with self._lock:
            skills = self._load()
            sid = next((k for k, e in skills.items() if e.get("from_agent") == agent and e.get("skill") == skill
                        and not e.get("store")), None)
            if sid is None:
                if len(skills) >= MAX_ENTRIES:
                    raise ValueError("the library is full")
                sid = f"{name}-{secrets.token_hex(3)}"
                skills[sid] = {"name": name, "description": about, "from_agent": agent, "skill": skill,
                               "shared_by": by, "shared_at": now, "versions": [], "taken": []}
            e = skills[sid]
            if household is not None:
                e["household"] = household
            last = (e["versions"] or [{}])[-1]
            if last.get("text") == text:
                return {"id": sid, "version": last.get("v", 1), "unchanged": True}
            v = int(last.get("v") or 0) + 1
            e["versions"] = (e["versions"] + [{"v": v, "text": text, "by": by, "agent": agent, "at": now}])[-MAX_VERSIONS:]
            e["name"], e["description"] = name, about
            self._save(skills)
            return {"id": sid, "version": v, "unchanged": False}

    def add_store(self, *, slug: str, text: str, by: str, household: Optional[str] = None,
                  meta: Optional[Mapping[str, Any]] = None, now: float = 0.0) -> dict:
        """A skill a person added from the skill store (gateway/skills_store.py): no agent wrote it (``from_agent``
        is ""), ``store`` is its slug there. One per household: adding it again there adds a version."""
        head = front_matter(text) or {}
        name, about = str(head.get("name") or slug), " ".join(str(head.get("description") or "").split())[:300]
        meta = meta or {}
        now = now or time.time()
        with self._lock:
            skills = self._load()
            sid = next((k for k, e in skills.items() if e.get("store") == slug and (e.get("household") or "") == (household or "")), None)
            if sid is None:
                if len(skills) >= MAX_ENTRIES:
                    raise ValueError("the library is full")
                sid = f"{name}-{secrets.token_hex(3)}"
                skills[sid] = {"name": name, "description": about, "from_agent": "", "skill": slug, "store": slug,
                               "shared_by": by, "shared_at": now, "versions": [], "taken": []}
            e = skills[sid]
            if household is not None:
                e["household"] = household
            e["store_sha"], e["store_author"] = str(meta.get("sha") or ""), str(meta.get("author") or "")[:40]
            e["store_version"] = str(meta.get("version") or "")[:16]
            last = (e["versions"] or [{}])[-1]
            if last.get("text") == text:
                self._save(skills)
                return {"id": sid, "version": last.get("v", 1), "unchanged": True}
            v = int(last.get("v") or 0) + 1
            e["versions"] = (e["versions"] + [{"v": v, "text": text, "by": by, "agent": "", "at": now}])[-MAX_VERSIONS:]
            e["name"], e["description"] = name, about
            self._save(skills)
            return {"id": sid, "version": v, "unchanged": False}

    def unshare(self, sid: str) -> Optional[dict]:
        with self._lock:
            skills = self._load()
            e = skills.pop(sid, None)
            if e is not None:
                self._save(skills)
            return e

    def took(self, sid: str, agent: str, version: int, now: float = 0.0) -> None:
        with self._lock:
            skills = self._load()
            if sid in skills:
                skills[sid].setdefault("taken", []).append({"agent": agent, "v": version, "at": now or time.time()})
                skills[sid]["taken"] = skills[sid]["taken"][-200:]
                self._save(skills)

    def search(self, query: str, limit: int = 8, allowed: Any = None) -> List[dict]:
        """Shared skills whose name, description or text has the words: name hits count most. ``allowed(entry)``:
        only those it lets through (the asking agent's household's)."""
        words = [w for w in re.findall(r"[\w-]+", (query or "").lower()) if len(w) > 1][:12]
        got = []
        for sid, e in self._load().items():
            if allowed is not None and not allowed({**e, "id": sid}):
                continue
            text = ((e.get("versions") or [{}])[-1].get("text") or "").lower()
            name, about = str(e.get("name", "")).lower(), str(e.get("description", "")).lower()
            score = sum(3 * (w in name) + 2 * (w in about) + (w in text) for w in words) if words else 1
            if score:
                got.append((score, sid))
        got.sort(key=lambda x: (-x[0], x[1]))
        by_id = {e["id"]: e for e in self.entries()}
        return [by_id[sid] for _, sid in got[:limit]]


# ── the privacy filter, from the same lists the web reader and the advisor use ────────────────

_filter: Dict[str, Any] = {}


def privacy_filter(runtime: Any, now: float = 0.0) -> Any:
    """The web reader's Filter with the home-names list, the agents' and people's names and who the brains know.
    Kept five minutes (it reads every brain's people/ folder). Blocks."""
    from gateway import web_host
    from gateway.web_service import Filter
    now = now or time.time()
    if _filter.get("at") and now - _filter["at"] < 300:
        return _filter["filter"]
    agents = {n: runtime.load(n) for n in runtime.defined()}
    names, exact = web_host.WebHost(runtime).private_names(agents)
    try:
        from gateway import household_words_api as hwa
        names += hwa.people_words(runtime.env)               # everyone with an account, by first name
    except Exception:
        pass
    f = Filter(names, exact)
    _filter.update(at=now, filter=f)
    return f


# ── the dashboard ────────────────────────────────────────────────────────────────────────────

def _library(request: Any) -> Library:
    lib = request.app.get("skills_library")
    if lib is None:
        runtime = _runtime(request)
        lib = Library(path(getattr(runtime, "env", None)))
        request.app["skills_library"] = lib
    return lib


def _runtime(request: Any) -> Any:
    from gateway import agent_chat
    return agent_chat.runtime_of(request.app.get("sandbox_backend"))


async def _agents(request: Any, user: Mapping[str, str]) -> Dict[str, dict]:
    """``{name: {owners, display_name, yours, household}}`` for every agent this person may see listed (whoever manages
    Logos: all; a household admin: also every agent of their households)."""
    import asyncio
    from gateway import agent_chat, households_api
    from gateway import dashboard_api as d
    runtime = _runtime(request)
    if runtime is None:
        return {}
    shown = await asyncio.to_thread(agent_chat.sync_definitions, runtime, d.auth_db)
    where = await households_api.where_for(request.app, user)
    out = {}
    for n, owners in sorted(shown.items()):
        yours = agent_chat.may_use(owners, user["username"])
        home = households_api.agent_household(where, n)
        if not (yours or rbac.is_admin(user, "agents_all", household=home)):
            continue
        a = await asyncio.to_thread(runtime.load, n)
        if a.get("sandbox") is False:
            continue
        out[n] = {"owners": owners, "display_name": str(a.get("display_name") or n), "yours": yours,
                  "shared_agent": owners is None or len(owners) != 1, "household": home}
    return out


async def _skill_household(request: Any, user: Mapping[str, str], entry: Mapping[str, Any]) -> Optional[str]:
    """The household a shared skill is of, for a household admin: the one it was shared in, else that of the agent it
    was shared from."""
    from gateway import households_api
    if entry.get("household"):
        return str(entry["household"])
    return households_api.agent_household(await households_api.where_for(request.app, user), entry.get("from_agent"))


class Scope:
    """Which shared skills someone (or an agent) may find and read: those of their own household; whoever manages Logos
    every one; a household admin also those of the households they manage; who shared one always theirs. With no
    households at all (``where.homes`` None), every one, as before."""

    def __init__(self, where: Any, user: Optional[Mapping[str, Any]] = None, agent: Optional[str] = None):
        self.where = where
        self.walls = where is not None and where.homes is not None
        self.logos = bool(user) and rbac.is_logos_admin(user)
        self.me = str((user or {}).get("username") or "").lower()
        self.agent = agent
        homes = {where.person(self.me)} if user and self.walls else set()
        if user and not self.logos:
            homes |= set(rbac.household_admin_of(user))
        if agent and self.walls:
            homes.add(where.agent(agent))
        self.homes = {h for h in homes if h}

    def household_of(self, username: str) -> Optional[str]:
        """For :meth:`Library.adopt`: the household someone is in ("" for none); None with no walls (nothing to write)."""
        return (self.where.person(username) or "") if self.walls else None

    def sees(self, e: Mapping[str, Any]) -> bool:
        if not self.walls or self.logos:
            return True
        if self.me and e.get("shared_by") == self.me or self.agent and e.get("from_agent") == self.agent:
            return True
        hid = e.get("household")
        if hid is None:                                     # not adopted yet (adopt runs first): its sharer's, else its agent's
            hid = self.where.person(e.get("shared_by") or "") or self.where.agent(e.get("from_agent") or "")
        return bool(hid) and hid in self.homes


async def _scope(request: Any, user: Optional[Mapping[str, Any]] = None, agent: Optional[str] = None) -> Scope:
    """The scope for this person (or agent), with the library's older skills given their household first."""
    import asyncio
    from gateway import households_api
    rt = _runtime(request)
    where = await asyncio.to_thread(households_api.where, rt) if rt is not None else None
    scope = Scope(where, user, agent)
    if scope.walls:
        try:
            n = await asyncio.to_thread(_library(request).adopt, scope.household_of)
            if n:
                logger.info("skills library: %d shared skill%s given their sharer's household", n, "" if n == 1 else "s")
        except Exception as e:
            logger.warning("skills library: the older skills could not be given a household (%s)", type(e).__name__)
    return scope


def _person_name(username: str) -> str:
    from gateway import dashboard_api as d
    try:
        row = d.auth_db.get_user_by_username(username) if username else None
    except Exception:
        row = None
    return str((row or {}).get("display_name") or username or "")


def _audit(user: Mapping[str, str], action: str, **meta: Any) -> None:
    from gateway import dashboard_api as d
    try:
        d.auth_db.write_audit_log(user.get("id") or None, action, target_type="skill", target_id=str(meta.get("id") or meta.get("skill") or ""),
                                  metadata=meta)
    except Exception:
        pass


def _no(status: int, error: str, message: str = "") -> Any:
    from aiohttp import web
    return web.json_response({"error": error, **({"message": message} if message else {})}, status=status)


async def handle_list(request: Any) -> Any:
    """GET /api/v2/skills: ``{agents, skills, library, admin}`` (``?brief=1``: ``{library: n}`` only). ``skills`` are each agent's own (no text);
    ``readable`` says whether this person may open it. ``library`` is the shared skills (no text)."""
    import asyncio
    from aiohttp import web
    from gateway import dashboard_api as d
    user = d._user(request)
    lib = _library(request)
    scope = await _scope(request, user)
    if request.query.get("brief") == "1":                  # Settings' row: how many are shared, no agent's home read
        return web.json_response({"library": len([e for e in await asyncio.to_thread(lib.entries) if scope.sees(e)])})
    runtime = _runtime(request)
    if runtime is None:
        return _no(503, "no_backend")
    agents = await _agents(request, user)
    entries = [e for e in await asyncio.to_thread(lib.entries) if scope.sees(e)]
    shared = {(e["from_agent"], e["skill"]): e["id"] for e in entries if not e.get("store")}
    rows, unreadable = [], []

    async def one(name: str) -> None:
        got = await asyncio.to_thread(skills_of, runtime, name, 0.0, request.query.get("fresh") == "1")
        if got is None:
            unreadable.append(name)
            return
        for s in got:
            rows.append({**s, "agent": name, "readable": agents[name]["yours"], "shared_id": shared.get((name, s["name"]), "")})
    await asyncio.gather(*(one(n) for n in agents))
    names = {n: a["display_name"] for n, a in agents.items()}
    people = {u: _person_name(u) for u in {e["shared_by"] for e in entries}}
    admin = rbac.is_admin(user, "skills_unshare_any")
    from gateway import households_api
    where = await households_api.where_for(request.app, user)

    def may_unshare(e: Mapping[str, Any]) -> bool:
        return (rbac.is_admin(user, "skills_unshare_any", household=e.get("household") or households_api.agent_household(where, e["from_agent"]))
                or e["shared_by"] == user["username"] or bool(agents.get(e["from_agent"], {}).get("yours")))
    several = scope.walls and len({e.get("household") for e in entries}) > 1
    hdata = None
    if several:
        from gateway import households as hh
        hdata = hh.read(getattr(runtime, "env", None) or os.environ)
    lib_rows = [{**e, "from_agent_name": "the skill store" if e.get("store") else names.get(e["from_agent"]) or e["from_agent"],
                 "shared_by_name": people.get(e["shared_by"]) or e["shared_by"],
                 # whoever sees more than one household's skills is told whose each is
                 **({"household_name": _household_name(hdata, e.get("household"))} if several else {}),
                 "may_unshare": may_unshare(e)} for e in entries]
    rows.sort(key=lambda r: (-max(r["changed"], r["made"]), r["agent"], r["name"]))
    return web.json_response({"admin": admin, "agents": [{"name": n, **{k: a[k] for k in ("display_name", "yours", "shared_agent")}}
                                                         for n, a in agents.items()],
                              "skills": rows, "unreadable": sorted(unreadable), "library": lib_rows})


def _household_name(data: Any, hid: Optional[str]) -> str:
    from gateway import households as hh
    return hh.household_name(data, hid) or "No household"


async def _readable(request: Any, agent: str) -> Optional[dict]:
    from gateway import dashboard_api as d
    user = d._user(request)
    agents = await _agents(request, user)
    a = agents.get(agent)
    return {**a, "user": user} if a and a["yours"] else None


async def handle_text(request: Any) -> Any:
    """GET /api/v2/skills/text?agent=&name=: one of your own agents' skills in full. Another person's: 404."""
    import asyncio
    from aiohttp import web
    agent, name = request.query.get("agent", ""), request.query.get("name", "")
    if not _AGENT.fullmatch(agent) or not NAME.fullmatch(name) or not await _readable(request, agent):
        return _no(404, "not_found")
    got = await asyncio.to_thread(text_of, _runtime(request), agent, name)
    if got is None:
        return _no(404, "not_found", "That skill could not be read just now.")
    return web.json_response({"agent": agent, "name": name, **got})


async def handle_check(request: Any) -> Any:
    """POST /api/v2/skills/check {agent, name, text?}: run the privacy check. ``text`` is the person's edit;
    without it, the skill as the agent has it. -> ``{ok, problems, text}``."""
    import asyncio
    from aiohttp import web
    try:
        body = await request.json()
        agent, name = str(body["agent"]), str(body["name"])
        text = body.get("text")
    except (ValueError, KeyError, TypeError, AttributeError):
        return _no(400, "bad_request")
    if not _AGENT.fullmatch(agent) or not NAME.fullmatch(name) or not await _readable(request, agent):
        return _no(404, "not_found")
    runtime = _runtime(request)
    if not isinstance(text, str):
        got = await asyncio.to_thread(text_of, runtime, agent, name)
        if got is None:
            return _no(404, "not_found", "That skill could not be read just now.")
        text = got["text"]
    text = text.replace("\r\n", "\n")
    try:
        check = await asyncio.to_thread(privacy_filter, runtime)
    except Exception as e:
        logger.warning("skills: the privacy check could not start (%s)", type(e).__name__)
        return _no(503, "no_filter", "The privacy check could not run just now, so nothing can be shared.")
    problems = screen(text, check)
    return web.json_response({"ok": not problems, "problems": problems, "text": text})


async def handle_share(request: Any) -> Any:
    """POST /api/v2/skills/share {agent, name, text}: the exact text the person saw is checked again, then copied
    into the library. -> ``{id, version, unchanged}``; ``{ok: false, problems}`` when the check stops it."""
    import asyncio
    from aiohttp import web
    try:
        body = await request.json()
        agent, name, text = str(body["agent"]), str(body["name"]), str(body["text"]).replace("\r\n", "\n")
    except (ValueError, KeyError, TypeError, AttributeError):
        return _no(400, "bad_request")
    if not _AGENT.fullmatch(agent) or not NAME.fullmatch(name):
        return _no(404, "not_found")
    mine = await _readable(request, agent)
    if not mine:
        return _no(404, "not_found")
    try:
        check = await asyncio.to_thread(privacy_filter, _runtime(request))
    except Exception:
        return _no(503, "no_filter", "The privacy check could not run just now, so nothing was shared.")
    problems = screen(text, check)
    if problems:
        return web.json_response({"ok": False, "problems": problems}, status=422)
    user = mine["user"]
    scope = await _scope(request, user)
    # The household it is shared in: the sharer's, else (someone in none) the agent's; None with no walls (as before).
    home = (scope.where.person(user["username"]) or scope.where.agent(agent) or "") if scope.walls else None
    try:
        got = await asyncio.to_thread(_library(request).share, agent=agent, skill=name, text=text, by=user["username"],
                                      household=home)
    except ValueError as e:
        return _no(409, "full", f"Not shared: {e}.")
    await asyncio.to_thread(_audit, user, "skill_shared", id=got["id"], agent=agent, skill=name, version=got["version"])
    return web.json_response({"ok": True, **got})


async def handle_library_text(request: Any) -> Any:
    """GET /api/v2/skills/library/{id}: a shared skill in full (anyone in its household; another household: 404)."""
    import asyncio
    from aiohttp import web
    from gateway import dashboard_api as d
    sid = request.match_info["id"]
    scope = await _scope(request, d._user(request))
    got = await asyncio.to_thread(_library(request).get, sid) if _ID.fullmatch(sid) else None
    if not got or not scope.sees(got):
        return _no(404, "not_found")
    return web.json_response(got)


async def handle_unshare(request: Any) -> Any:
    """POST /api/v2/skills/library/{id}/unshare: out of the library (who shared it, its agent's people, an admin of
    the skill's household, or whoever manages Logos)."""
    import asyncio
    from aiohttp import web
    from gateway import dashboard_api as d
    sid = request.match_info["id"]
    lib = _library(request)
    user = d._user(request)
    scope = await _scope(request, user)
    got = await asyncio.to_thread(lib.get, sid) if _ID.fullmatch(sid) else None
    if not got or not scope.sees(got):
        return _no(404, "not_found")
    agents = await _agents(request, user)
    if not (rbac.is_admin(user, "skills_unshare_any", household=await _skill_household(request, user, got))
            or got["shared_by"] == user["username"] or agents.get(got["from_agent"], {}).get("yours")):
        return _no(403, "forbidden", "Only who shared it, your household's admin, or whoever manages Logos, can take it out.")
    await asyncio.to_thread(lib.unshare, sid)
    await asyncio.to_thread(_audit, user, "skill_unshared", id=sid, skill=got["name"])
    return web.json_response({"ok": True})


# ── the agents ───────────────────────────────────────────────────────────────────────────────

TURNED_OFF_TELL = ("The household's skills library is turned off for you in Settings › Permissions (Skills). Whoever "
                   "manages Logos can turn it back on there. Your own skills are untouched: use them, or write your "
                   "own. Do not try the library again.")


async def handle_agent(request: Any) -> Any:
    """POST /api/v2/skills-library {agent, token, action: search|take|want|store_search|store_request, query?, id?,
    what?, why?, slug?} (the plugin's tools)."""
    import asyncio
    from aiohttp import web
    from gateway import agent_chat
    try:
        body = await request.json()
        agent, token, action = str(body["agent"]), str(body["token"]), str(body.get("action") or "")
    except (ValueError, KeyError, TypeError, AttributeError):
        return _no(400, "bad_request")
    if not _AGENT.fullmatch(agent) or not valid(agent, token):
        return _no(403, "forbidden")
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None or agent not in await asyncio.to_thread(runtime.defined) \
            or not uses_library(await asyncio.to_thread(runtime.load, agent)):
        return _no(403, "forbidden")
    from gateway import permission_table
    table_env = runtime.env if getattr(runtime, "env", None) is not None else os.environ
    if await asyncio.to_thread(permission_table.level_of, table_env, agent, "skills.library") == "none":
        # Settings › Permissions (4 Dec): "Take from the household's library" at No access. Asked at each search and take.
        logger.info("skills library: %s by agent %s refused: turned off in Permissions", action[:10], agent)
        return web.json_response({"error": "turned_off", "tell": TURNED_OFF_TELL}, status=403)
    lib = _library(request)
    scope = await _scope(request, agent=agent)               # the agent's own household's library only
    if action == "search":
        found = await asyncio.to_thread(lib.search, str(body.get("query") or "")[:200], 8, scope.sees)
        names = {}
        for e in found:
            if e.get("store"):
                names[e["from_agent"]] = "the skill store (added by one of your people)"
            if e["from_agent"] not in names:
                a = await asyncio.to_thread(runtime.load, e["from_agent"]) if e["from_agent"] in await asyncio.to_thread(runtime.defined) else {}
                names[e["from_agent"]] = str((a or {}).get("display_name") or e["from_agent"])
        return web.json_response({"skills": [
            {"id": e["id"], "name": e["name"], "description": e["description"], "version": e["version"],
             "shared_by": names.get(e["from_agent"], e["from_agent"]),
             "shared": time.strftime("%Y-%m-%d", time.localtime(float(e["shared_at"] or 0))),
             "yours": e["from_agent"] == agent} for e in found],
            "tell": "" if found else "Nothing in the household's library matches. Write your own skill if it is worth keeping; "
                                     "if you were asked for something you have no tool and no skill for, "
                                     + ("look in the skill store with skills_store_search, and if nothing fits there either, "
                                        if _store_set(request) else "") + "note what was missing with file_request (skills_library_want if you have no file_request)."})
    if action == "take":
        sid = str(body.get("id") or "")
        got = await asyncio.to_thread(lib.get, sid) if _ID.fullmatch(sid) else None
        if not got or not scope.sees(got):
            return web.json_response({"error": "not_found", "tell": "There is no shared skill with that id. Search again."}, status=404)
        await asyncio.to_thread(lib.took, sid, agent, int(got["version"]))
        return web.json_response({"id": sid, "name": got["name"], "version": got["version"], "text": got["text"]})
    if action in ("store_search", "store_request"):          # the skill store: look and ask, never fetch (gateway/skills_store.py)
        from gateway import skills_store
        if action == "store_search":
            return await skills_store.agent_search(request, agent, body, scope)
        return await skills_store.agent_request(request, runtime, agent, body, scope)
    if action == "want":                                     # nothing fits: say what was missing (gateway/skills_wanted.py)
        from gateway import skills_wanted
        return await skills_wanted.agent_wants(request, runtime, agent, body, scope)
    return _no(400, "bad_request")


def _store_set(request: Any) -> bool:
    """Whether a skill store is set for this install (gateway/skills_store.py). Never raises."""
    try:
        from gateway import skills_store
        return skills_store.catalogue(request) is not None
    except Exception:
        return False


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_get("/api/v2/skills", handle_list)
    app.router.add_get("/api/v2/skills/text", handle_text)
    app.router.add_post("/api/v2/skills/check", require_csrf(handle_check))
    app.router.add_post("/api/v2/skills/share", require_csrf(handle_share))
    app.router.add_get("/api/v2/skills/library/{id}", handle_library_text)
    app.router.add_post("/api/v2/skills/library/{id}/unshare", require_csrf(handle_unshare))
    app.router.add_post(AGENT_PATH, handle_agent)
    from gateway import skills_share_offers, skills_store, skills_wanted
    skills_share_offers.register(app)
    skills_store.register(app)                              # before the library's own {id} paths: fixed words first
    skills_wanted.register(app)
