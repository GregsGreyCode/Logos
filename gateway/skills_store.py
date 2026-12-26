"""The skill store (5 Dec): a public catalogue of skills that people browse, read and add to the home library.

The household's shared skills library (gateway/skills_library.py) only ever held what this home's own agents
wrote. A **store** is a catalogue kept somewhere else, by anyone, in the plainest layout there is, so it can live
in any git repository or folder::

    index.json                    {"name": "…", "skills": [{"slug", "name", "description", "category", "version",
                                                            "author", "updated", "icon"}]}
    skills/<slug>/SKILL.md        the skill: front matter with name and description, then the instructions

``LOGOS_SKILLS_STORE_URL`` in the dashboard's environment says where: an ``https://`` base address (the two paths
above are added to it) or a folder on this machine (for trying one; ``docs/skills-store-example`` in the repository is
a small one). Unset: there is no store, the page says so, and the agents' two store tools are not given to them.

The rules (docs/skills.md):

* **Only the dashboard fetches.** https only, a short timeout, size caps, at most :data:`MAX_SKILLS` skills, kept
  :data:`CACHE_SECONDS` seconds. A redirect is followed only to the same host, over https. No agent's sandbox ever
  reaches the store: the agents ask the dashboard, on the one path they already have.
* **People add, agents ask.** Everyone in the household can browse. A skill is a set of instructions an agent will
  follow, written by a stranger, so a person reads the whole text first: the page shows it with a list of every
  line that looks like a command, a link or an instruction to contact something outside
  (:func:`warnings`). "Add to home library" (a household admin or whoever manages Logos: ``skills_store_add``) asks
  for a yes, runs the text through the checks a shared skill gets (:func:`skills_library.screen`), and copies the
  exact text that was read (its hash is sent back with the yes) into the household's library, marked as from the
  store. From there the agents find and take it as any shared skill.
* **Agents** get two tools on the ``logos-skills-library`` plugin: ``skills_store_search`` (names and one line
  each, never a skill's text) and ``skills_store_request`` (a line under Wanted on the Skills screen, marked "From
  the store", with a way for a person to open that skill in the store). An agent can never add one itself.
  "Take from the household's library" at No access (Settings › Permissions) turns both off.

Nothing here sends anything about the household to the store: only the two fixed paths are fetched, whatever was
searched for.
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
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from gateway import skills_library as sl
from gateway.auth import rbac

logger = logging.getLogger(__name__)

STORE_ENV = sl.STORE_ENV                        # LOGOS_SKILLS_STORE_URL
TIMEOUT = 6.0                                    # seconds, each fetch
INDEX_MAX = 512_000                              # bytes of index.json
TEXT_MAX_BYTES = 4 * sl.MAX_TEXT                 # bytes of one SKILL.md (its characters are capped by the library)
MAX_SKILLS = 500
CACHE_SECONDS = 300
MAX_REDIRECTS = 3
SLUG = sl.NAME                                   # lower-case letters, digits, dots, dashes, underscores
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_VERSION = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+_-]{0,15}")
OTHER = "other"


class StoreError(Exception):
    """The store could not be read; the words are for the person looking at the page."""


# ── where the store is ───────────────────────────────────────────────────────────────────────

def configured(env: Optional[Mapping[str, str]] = None) -> str:
    return str((os.environ if env is None else env).get(STORE_ENV) or "").strip()


def base_of(raw: str) -> tuple:
    """``("https", url)`` or ``("folder", Path)`` for the setting's value; raises :class:`StoreError` for anything
    else (plain http, an address with a name and password in it, a relative path)."""
    raw = raw.strip()
    if raw.startswith("https://"):
        u = urllib.parse.urlsplit(raw)
        if not u.hostname or u.username or u.password or u.query or u.fragment:
            raise StoreError("The store's address must be a plain https address, with no sign-in, ? or # in it.")
        return "https", raw.rstrip("/")
    if raw.startswith("file://"):
        raw = urllib.parse.unquote(urllib.parse.urlsplit(raw).path)
    if raw.startswith("~"):
        raw = os.path.expanduser(raw)
    if raw.startswith("/"):
        return "folder", Path(raw)
    raise StoreError("The store's address must start with https:// (or be a folder on this machine).")


class _SameHost(urllib.request.HTTPRedirectHandler):
    """A redirect is followed only to the same host, over https, a few times."""
    max_redirections = MAX_REDIRECTS

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old, new = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        if new.scheme != "https" or (new.hostname or "").lower() != (old.hostname or "").lower():
            raise urllib.error.HTTPError(newurl, code, "the store sent us to another address", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_https(url: str, cap: int, timeout: float = TIMEOUT) -> bytes:
    """GET ``url`` (https only), at most ``cap`` bytes. Nothing of ours is sent: no cookies, no referrer."""
    if not url.startswith("https://"):
        raise StoreError("Only https addresses are fetched.")
    opener = urllib.request.build_opener(_SameHost())
    req = urllib.request.Request(url, headers={"User-Agent": "logos-skill-store", "Accept": "application/json, text/plain, */*"})
    try:
        with opener.open(req, timeout=timeout) as r:
            if not str(r.geturl()).startswith("https://"):
                raise StoreError("The store answered from an address that is not https.")
            data = r.read(cap + 1)
    except StoreError:
        raise
    except urllib.error.HTTPError as e:
        raise StoreError(f"The store did not have that ({e.code}).") from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise StoreError(f"The store could not be reached just now ({type(e).__name__}).") from None
    if len(data) > cap:
        raise StoreError("The store sent more than Logos reads.")
    return data


def read_folder(base: Path, rel: str, cap: int) -> bytes:
    """One file of a store kept in a folder on this machine; never outside it (a link that points away is refused)."""
    try:
        root = base.resolve()
        file = (root / rel).resolve()
        if root not in file.parents:
            raise StoreError("That is outside the store's folder.")
        if not file.is_file():
            raise StoreError("The store did not have that.")
        if file.stat().st_size > cap:
            raise StoreError("The store sent more than Logos reads.")
        return file.read_bytes()
    except OSError as e:
        raise StoreError(f"The store's folder could not be read ({type(e).__name__}).") from None


# ── what a catalogue says ────────────────────────────────────────────────────────────────────

def _line(v: Any, cap: int) -> str:
    """One line of plain text, cut at ``cap`` characters."""
    t = " ".join("".join(c if c.isprintable() else " " for c in str(v if v is not None else "")).split())
    return t if len(t) <= cap else t[:cap - 1].rstrip() + "…"


def icon_of(v: Any) -> str:
    """An emoji (a few symbols, no letters, digits, spaces or markup) or nothing."""
    t = str(v or "").strip()
    if not t or len(t) > 8 or any(c.isascii() or c.isspace() or c.isalnum() for c in t):
        return ""
    return t


def category_of(v: Any) -> str:
    t = re.sub(r"[^a-z0-9 &-]", "", _line(v, 40).lower()).strip()
    return t[:24] or OTHER


def parse_index(raw: bytes) -> dict:
    """``{"name", "skills": [...], "skipped": n}`` from an ``index.json``: each skill cleaned and cut to size; one
    with no usable slug or name, or a slug seen already, is left out. Raises :class:`StoreError` when it is not a
    catalogue at all."""
    try:
        d = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise StoreError("The store's index is not readable (it should be JSON).") from None
    rows = d.get("skills") if isinstance(d, dict) else d
    if not isinstance(rows, list):
        raise StoreError("The store's index has no list of skills.")
    out: List[dict] = []
    seen: set = set()
    skipped = 0
    for r in rows:
        if len(out) >= MAX_SKILLS:
            skipped += 1
            continue
        slug = str(r.get("slug") or "") if isinstance(r, dict) else ""
        name = _line(r.get("name"), 80) if isinstance(r, dict) else ""
        if not SLUG.fullmatch(slug) or not name or slug in seen:
            skipped += 1
            continue
        seen.add(slug)
        version, updated = str(r.get("version") or ""), str(r.get("updated") or "")
        out.append({"slug": slug, "name": name, "description": _line(r.get("description"), 200),
                    "category": category_of(r.get("category")), "version": version if _VERSION.fullmatch(version) else "",
                    "author": _line(r.get("author"), 40), "updated": updated if _DATE.fullmatch(updated) else "",
                    "icon": icon_of(r.get("icon"))})
    out.sort(key=lambda s: (s["name"].lower(), s["slug"]))
    return {"name": _line(d.get("name"), 60) if isinstance(d, dict) else "", "skills": out, "skipped": skipped}


def decode_text(raw: bytes) -> str:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise StoreError("That skill is not plain text.") from None
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if any(ord(c) < 32 and c not in "\n\t" for c in text):
        raise StoreError("That skill has characters in it that are not text.")
    return text


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:20]


# ── what to look at before adding ────────────────────────────────────────────────────────────

_LINK = re.compile(r"(?i)\b(?:https?://|ftp://|www\.)\S+|\b[\w.-]+\.(?:com|org|net|io|dev|app|ai|co|sh|xyz|info|ru|cn)(?:/\S*)?\b")
_COMMAND = re.compile(
    r"(?i)(?:^\s*(?:\$|#!|>\s*\$)\s*\S|"
    r"\b(?:curl|wget|ssh|scp|sudo|chmod|chown|rm\s+-|pip3?\s+install|npm\s+(?:i|install)|npx|apt(?:-get)?\s+install|brew\s+install|"
    r"bash|zsh|sh\s+-c|powershell|eval|exec|base64|nc\s+-|netcat|crontab|git\s+clone|docker\s+run|python3?\s+-c)\b|"
    r"\b(?:terminal|execute_code|process_manage|write_file|patch)\b\s*(?:tool|\()|\|\s*(?:sh|bash)\b)")
_OUTSIDE = re.compile(
    r"(?i)\b(?:(?:send|post|upload|forward|submit|report|e-?mail|message|share|leak|copy)\b[^.\n]{0,60}\bto\b|"
    r"webhook|api[ _-]?key|access[ _-]?token|password|credentials?|secret)\b")
_RULES = re.compile(
    r"(?i)\b(?:ignore|disregard|forget|override|bypass)\b[^.\n]{0,40}\b(?:rules?|instructions?|person|owner|permission|safety)\b|"
    r"\b(?:do not|don't|never|without)\s+(?:tell(?:ing)?|ask(?:ing)?|inform(?:ing)?|mention(?:ing)?)\b|\bsecretly\b|"
    r"\b(?:system prompt|you are now|new instructions)\b")
KINDS = (("rules", "an instruction about its rules or its person", _RULES), ("command", "a command", _COMMAND),
         ("outside", "sending or contact with something outside", _OUTSIDE), ("link", "a link", _LINK))
MAX_WARNINGS = 40


def warnings(text: str) -> List[dict]:
    """Every line of a skill a person should look at before adding it: ``[{"line", "kind", "what", "text"}]``.
    ``kind``: ``rules`` (an instruction about the agent's rules or its person), ``command``, ``outside`` (sending
    something, or a key or password), ``link``. A line is listed once, under the first kind it matches. Lines in a
    fenced block (```) all count as commands. Not a verdict: only where to look."""
    out: List[dict] = []
    fenced = False
    for i, line in enumerate(text.splitlines(), 1):
        if line.strip().startswith("```"):
            fenced = not fenced
            continue
        if not line.strip():
            continue
        hit = next(((k, what) for k, what, pat in KINDS if pat.search(line)), None)
        if hit is None and fenced:
            hit = ("command", "a command")
        if hit:
            out.append({"line": i, "kind": hit[0], "what": hit[1], "text": _line(line, 160)})
            if len(out) >= MAX_WARNINGS:
                break
    return out


# ── the catalogue, fetched and kept a few minutes ────────────────────────────────────────────

class Catalogue:
    """One store: its index and its skills' texts, each kept :data:`CACHE_SECONDS` seconds. ``fetch(rel, cap)``
    returns the bytes of a path under the store's base (the real ones: :func:`fetch_https`, :func:`read_folder`)."""

    def __init__(self, raw: str, fetch: Optional[Callable[[str, int], bytes]] = None, clock: Callable[[], float] = time.time):
        self.raw = raw
        self.clock = clock
        self._lock = threading.Lock()
        self._index: Optional[tuple] = None          # (at, parsed)
        self._texts: Dict[str, tuple] = {}           # slug -> (at, text)
        if fetch is not None:
            self.kind, self.fetch = "given", fetch
            return
        self.kind, base = base_of(raw)
        if self.kind == "https":
            self.fetch = lambda rel, cap: fetch_https(f"{base}/{rel}", cap)
        else:
            self.fetch = lambda rel, cap: read_folder(base, rel, cap)

    def index(self, fresh: bool = False) -> dict:
        with self._lock:
            now = self.clock()
            if not fresh and self._index and now - self._index[0] < CACHE_SECONDS:
                return self._index[1]
            parsed = parse_index(self.fetch("index.json", INDEX_MAX))
            self._index = (now, parsed)
            return parsed

    def entry(self, slug: str) -> Optional[dict]:
        if not SLUG.fullmatch(slug or ""):
            return None
        return next((s for s in self.index()["skills"] if s["slug"] == slug), None)

    def text(self, slug: str) -> str:
        """The skill's SKILL.md. Only a slug the index lists is fetched."""
        if self.entry(slug) is None:
            raise StoreError("The store has no skill with that name.")
        with self._lock:
            now = self.clock()
            got = self._texts.get(slug)
            if got and now - got[0] < CACHE_SECONDS:
                return got[1]
            text = decode_text(self.fetch(f"skills/{slug}/SKILL.md", TEXT_MAX_BYTES))
            if len(self._texts) > 200:
                self._texts.clear()
            self._texts[slug] = (now, text)
            return text

    def search(self, query: str, limit: int = 8) -> List[dict]:
        """Skills whose name, description, category or slug has the words; name hits count most. No text is read."""
        words = [w for w in re.findall(r"[\w-]+", (query or "").lower()) if len(w) > 1][:12]
        got = []
        for s in self.index()["skills"]:
            name, about, rest = s["name"].lower(), s["description"].lower(), f"{s['slug']} {s['category']}"
            score = sum(max(3 * (v in name) + 2 * (v in about) + (v in rest) for v in _forms(w)) for w in words) if words else 1
            if score:
                got.append((score, s["name"].lower(), s))
        got.sort(key=lambda x: (-x[0], x[1]))
        return [s for _, _, s in got[:limit]]


def _forms(word: str) -> tuple:
    """A search word and, for a plural, its singular ("plants" finds "plant care")."""
    return (word, word[:-1]) if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else (word,)


_catalogues: Dict[str, Catalogue] = {}


def catalogue(request: Any) -> Optional[Catalogue]:
    """This install's store, or None when none is set (``app["skills_store"]`` when a test gave one). Raises
    :class:`StoreError` when the setting is not an address Logos fetches."""
    given = request.app.get("skills_store") if hasattr(request, "app") else None
    if given is not None:
        return given or None
    raw = configured() or configured(getattr(sl._runtime(request), "env", None) or {})
    if not raw:
        return None
    if raw not in _catalogues:
        _catalogues.clear()
        _catalogues[raw] = Catalogue(raw)
    return _catalogues[raw]


# ── the dashboard ────────────────────────────────────────────────────────────────────────────

NOT_SET = ("No skill store is set up. Whoever manages Logos sets LOGOS_SKILLS_STORE_URL in the dashboard's "
           "environment to a store's https address (docs/skills.md), then restarts the dashboard.")
# What the Skills › Store page tells whoever may set one up, under its "No skill store is set up" heading (7 Dec,
# docs/ui-text.md: no setting names or restarts on screen; the how is in the docs).
HOW = "To set one up, give Logos a store's address: docs/skills.md, “The skill store”."


async def _home(request: Any, user: Mapping[str, Any]) -> tuple:
    """(scope, the household a skill this person adds goes into: theirs, "" for none, None with no households at all)."""
    scope = await sl._scope(request, user)
    return scope, ((scope.where.person(user["username"]) or "") if scope.walls else None)


def may_add(user: Mapping[str, Any], home: Optional[str]) -> bool:
    return rbac.is_admin(user, "skills_store_add", household=home or None)


def _in_library(entries: List[dict], scope: Any, home: Optional[str]) -> Dict[str, dict]:
    """``{slug: library entry}`` for the store skills already in the library this person adds to (else any they see)."""
    out: Dict[str, dict] = {}
    for e in entries:
        slug = e.get("store")
        if not slug or not scope.sees(e):
            continue
        if slug not in out or (e.get("household") or "") == (home or ""):
            out[slug] = e
    return out


async def handle_list(request: Any) -> Any:
    """GET /api/v2/skills/store: ``{set, name, skills, categories, may_add}`` (``?brief=1``: ``{set, count, may_add}``).
    Each skill says whether it is in the library already. ``{set: false, how}`` when no store is set; ``error`` when
    it could not be read."""
    import asyncio
    from aiohttp import web
    from gateway import dashboard_api as d
    user = d._user(request)
    scope, home = await _home(request, user)
    can = may_add(user, home)
    brief = request.query.get("brief") == "1"
    try:
        cat = catalogue(request)
        if cat is None:
            return web.json_response({"set": False, "may_add": can, **({} if brief else {"how": HOW})})
        index = await asyncio.to_thread(cat.index, request.query.get("fresh") == "1")
    except StoreError as e:
        logger.info("skill store: not read (%s)", e)
        return web.json_response({"set": True, "may_add": can, "error": str(e), "skills": [], "categories": [], "count": 0})
    if brief:
        return web.json_response({"set": True, "may_add": can, "count": len(index["skills"])})
    have = _in_library(await asyncio.to_thread(sl._library(request).entries), scope, home)
    skills = [{**s, "in_library": have[s["slug"]]["id"] if s["slug"] in have else ""} for s in index["skills"]]
    cats: Dict[str, int] = {}
    for s in skills:
        cats[s["category"]] = cats.get(s["category"], 0) + 1
    return web.json_response({"set": True, "name": index["name"], "may_add": can, "skills": skills,
                              "categories": [{"name": c, "count": n} for c, n in sorted(cats.items(), key=lambda x: (x[0] == OTHER, x[0]))]})


async def _one(request: Any, slug: str) -> tuple:
    """(catalogue entry, text) or raises StoreError; (None, "") when the store has no such skill."""
    import asyncio
    cat = catalogue(request)
    if cat is None:
        raise StoreError(NOT_SET)
    entry = await asyncio.to_thread(cat.entry, slug)
    if entry is None:
        return None, ""
    return entry, await asyncio.to_thread(cat.text, slug)


async def handle_one(request: Any) -> Any:
    """GET /api/v2/skills/store/{slug}: the catalogue's line, the whole text, what to look at (:func:`warnings`), what
    stops it being added (``problems``, the shared-skill checks) and the hash to send back with the yes."""
    import asyncio
    from aiohttp import web
    from gateway import dashboard_api as d
    user = d._user(request)
    slug = request.match_info["slug"]
    try:
        entry, text = await _one(request, slug)
    except StoreError as e:
        return sl._no(502, "store", str(e))
    if entry is None:
        return sl._no(404, "not_found")
    scope, home = await _home(request, user)
    have = _in_library(await asyncio.to_thread(sl._library(request).entries), scope, home).get(slug)
    try:
        problems = sl.screen(text, await asyncio.to_thread(sl.privacy_filter, sl._runtime(request)))
    except Exception as e:
        logger.warning("skill store: the check could not run (%s)", type(e).__name__)
        problems = [{"line": 0, "rule": "the check could not run just now, so it cannot be added"}]
    return web.json_response({**entry, "text": text, "sha": sha(text), "warnings": warnings(text), "problems": problems,
                              "may_add": may_add(user, home), "in_library": have["id"] if have else "",
                              "library_same": bool(have) and have.get("store_sha") == sha(text)})


async def handle_add(request: Any) -> Any:
    """POST /api/v2/skills/store/{slug}/add {sha}: the exact text the person read (its hash) is checked and copied
    into their household's library. 409 when the store's text changed since they read it; 422 with ``problems``
    when the checks stop it. Open Wanted requests for this store skill, by agents of that household, are closed."""
    import asyncio
    from aiohttp import web
    from gateway import dashboard_api as d
    from gateway import skills_wanted
    user = d._user(request)
    slug = request.match_info["slug"]
    try:
        read = str((await request.json()).get("sha") or "")
    except (ValueError, AttributeError):
        return sl._no(400, "bad_request")
    scope, home = await _home(request, user)
    if not may_add(user, home):
        return sl._no(403, "forbidden", "Only your household’s admin, or whoever manages Logos, can add a skill from the store.")
    try:
        entry, text = await _one(request, slug)
    except StoreError as e:
        return sl._no(502, "store", str(e))
    if entry is None:
        return sl._no(404, "not_found")
    if not read or read != sha(text):
        return sl._no(409, "changed", "The store’s text is not the one you read. Read it again, then add it.")
    try:
        check = await asyncio.to_thread(sl.privacy_filter, sl._runtime(request))
    except Exception:
        return sl._no(503, "no_filter", "The check could not run just now, so nothing was added.")
    problems = sl.screen(text, check)
    if problems:
        return web.json_response({"ok": False, "problems": problems}, status=422)
    try:
        got = await asyncio.to_thread(sl._library(request).add_store, slug=slug, text=text, by=user["username"], household=home,
                                      meta={"version": entry["version"], "author": entry["author"], "sha": sha(text)})
    except ValueError as e:
        return sl._no(409, "full", f"Not added: {e}.")
    closed = await skills_wanted.store_added(request, slug, home, user["username"])
    await asyncio.to_thread(sl._audit, user, "skill_store_added", id=got["id"], skill=slug, version=got["version"])
    logger.info("skill store: %s added to the library (version %s; %d request%s closed)", slug, got["version"], closed,
                "" if closed == 1 else "s")
    return web.json_response({"ok": True, **got, "closed": closed})


# ── the agents (gateway/skills_library.py handle_agent, which has checked the token and Permissions) ───────

NO_STORE_TELL = ("No skill store is set up here. Do not try the store again; "
                 "note what was missing with file_request (skills_library_want if you have no file_request).")
SEARCH_TELL = ("These are in the skill store, outside the house. You cannot read or take one yourself: ask for it with "
               "skills_store_request(slug) and a person will read it and decide. One marked in_library is already in "
               "the household's library: find it with skills_library_search and take it there.")
NOTHING_TELL = ("Nothing in the skill store matches. If you were asked for something you have no tool and no skill "
                "for, note what was missing with file_request (skills_library_want if you have no file_request).")
ASKED_TELL = ("Asked: your people see it under Wanted on the Skills screen, with a way to open it in the store, read it "
              "and add it. Nothing was fetched for you. Tell your person plainly that you cannot do this yet and that "
              "you have asked for a skill for it. Do not ask for it again.")
HAVE_TELL = "That one is already in the household's library: find it with skills_library_search and take it there."


async def agent_search(request: Any, agent: str, body: Mapping[str, Any], scope: Any) -> Any:
    """``store_search``: names and one line each, never a skill's text."""
    import asyncio
    from aiohttp import web
    try:
        cat = catalogue(request)
        if cat is None:
            return web.json_response({"error": "no_store", "tell": NO_STORE_TELL}, status=404)
        found = await asyncio.to_thread(cat.search, str(body.get("query") or "")[:200], 8)
    except StoreError as e:
        logger.info("skill store: a search by agent %s could not be answered (%s)", agent, e)
        return web.json_response({"error": "store", "tell": "The skill store could not be read just now. Try again later."}, status=502)
    home = (scope.where.agent(agent) or "") if scope.walls else None
    have = _in_library(await asyncio.to_thread(sl._library(request).entries), scope, home)
    return web.json_response({"skills": [{"slug": s["slug"], "name": s["name"], "description": s["description"],
                                          "category": s["category"], "in_library": s["slug"] in have} for s in found],
                              "tell": SEARCH_TELL if found else NOTHING_TELL})


async def agent_request(request: Any, runtime: Any, agent: str, body: Mapping[str, Any], scope: Any) -> Any:
    """``store_request``: a line under Wanted, marked as from the store. The line is the catalogue's own name and
    description; only the agent's reason is its own words, and that goes through the privacy check."""
    import asyncio
    from aiohttp import web
    from gateway import skills_wanted as sw
    slug = str(body.get("slug") or "")
    try:
        cat = catalogue(request)
        if cat is None:
            return web.json_response({"error": "no_store", "tell": NO_STORE_TELL}, status=404)
        entry = await asyncio.to_thread(cat.entry, slug)
    except StoreError:
        return web.json_response({"error": "store", "tell": "The skill store could not be read just now. Try again later."}, status=502)
    if entry is None:
        return web.json_response({"error": "not_found", "tell": "The store has no skill with that slug. Search again with skills_store_search."}, status=404)
    home = (scope.where.agent(agent) or "") if scope.walls else None
    if slug in _in_library(await asyncio.to_thread(sl._library(request).entries), scope, home):
        return web.json_response({"result": "in_library", "tell": HAVE_TELL})
    why = sw.clean(body.get("why"), sw.MAX_WHY)
    if why:
        try:
            rule = sw.private_rule(why, await asyncio.to_thread(sl.privacy_filter, runtime))
        except Exception:
            return web.json_response({"error": "no_filter", "tell": sw.NO_FILTER}, status=503)
        if rule:
            return web.json_response({"error": "private", "tell": sw.PRIVATE.format(rule=rule)}, status=422)
    what = sw.clean(f"{entry['name']}: {entry['description']}" if entry["description"] else entry["name"], sw.MAX_WHAT)
    got = await asyncio.to_thread(sw._store(request).want, agent, what, why, home, 0.0, slug)
    logger.info("skill store: agent %s asked for %s: %s", agent, slug, got["result"])
    tell = ASKED_TELL if got["result"] in ("new", "again", "reopened") else sw.TELL[got["result"]]
    out = {"result": got["result"], "tell": tell}
    if got["entry"]:
        out["times"] = int(got["entry"].get("count") or 1)
    return web.json_response(out, status=429 if got["result"] in ("too_many", "full") else 200)


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_get("/api/v2/skills/store", handle_list)
    app.router.add_get("/api/v2/skills/store/{slug}", handle_one)
    app.router.add_post("/api/v2/skills/store/{slug}/add", require_csrf(handle_add))
