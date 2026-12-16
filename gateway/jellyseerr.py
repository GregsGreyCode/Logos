"""The Jellyseerr connector's client: search for a film or series, request one, list the recent requests.

Used only by the homelab gate (gateway/home_connectors.py): an agent never reaches Jellyseerr itself and never
supplies an address or a path. Where Jellyseerr is and its key are written on the machine by whoever manages Logos:

    ~/.config/logos/jellyseerr      (0600, never in git)

    JELLYSEERR_URL=http://192.0.2.30:5055
    JELLYSEERR_API_KEY=made-up-key

Three fixed calls of Jellyseerr's API (the same as Overseerr's), each with the header ``X-Api-Key``:

    GET  /api/v1/search?query=…          -> candidates
    POST /api/v1/request                 {mediaType, mediaId, seasons?}
    GET  /api/v1/request?take=…          -> recent requests (and GET /api/v1/movie|tv/<id> for a title it lacks)

What Jellyseerr answers is read in one place, the "reading what Jellyseerr answers" part below, and read
defensively: a field that is missing or of another shape gives an empty value, never an error. The field names
were written from the API's documentation, not checked against a running Jellyseerr (docs/home-connectors.md
says which), so that part is where a correction goes.

Standard library only.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

CONFIG_FILE = "jellyseerr"                 # in ~/.config/logos, 0600
TIMEOUT_S = 10
MAX_READ = 512 * 1024                      # bytes of an answer read at all (a search page is some tens of KB)
MAX_CANDIDATES = 8
MAX_LISTED = 10
MAX_TITLE = 100
MAX_SEASONS = 50                           # season numbers in one request
KINDS = {"movie": "film", "tv": "series"}  # Jellyseerr's mediaType -> the word people use


class NotSetUp(Exception):
    """No usable config on this machine. ``str()`` says what is missing, without an address or a key."""


class Failed(Exception):
    """Jellyseerr did not do it. ``status`` is the HTTP status (0: no answer); ``str()`` is plain words."""

    def __init__(self, status: int, why: str):
        super().__init__(why)
        self.status = status


# ── the config, written by whoever manages Logos ─────────────────────────────────────────────

def config_path(env: Mapping[str, str]) -> Path:
    if env.get("LOGOS_CONNECTOR_HOME"):                # one household's own set-up (gateway/homelab_gate.py household_env)
        return Path(env["LOGOS_CONNECTOR_HOME"]) / CONFIG_FILE
    base = env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME") or os.path.expanduser("~"), ".config")
    return Path(base) / "logos" / CONFIG_FILE


def config(env: Mapping[str, str]) -> Dict[str, str]:
    """{"url", "key"}. Raises NotSetUp when the file is missing, readable by others, or incomplete."""
    path = config_path(env)
    try:
        if path.stat().st_mode & 0o077:
            raise NotSetUp(f"the file {CONFIG_FILE} must be readable only by its owner (chmod 600)")
        text = path.read_text()
    except FileNotFoundError:
        raise NotSetUp(f"there is no {CONFIG_FILE} file yet") from None
    except OSError as e:
        raise NotSetUp(f"the file {CONFIG_FILE} could not be read ({type(e).__name__})") from None
    got = dict(l.strip().split("=", 1) for l in text.splitlines() if "=" in l and not l.strip().startswith("#"))
    url, key = got.get("JELLYSEERR_URL", "").strip().rstrip("/"), got.get("JELLYSEERR_API_KEY", "").strip()
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise NotSetUp("JELLYSEERR_URL must be http:// or https:// with a host and no login")
    if not key:
        raise NotSetUp("JELLYSEERR_API_KEY is missing")
    return {"url": url, "key": key}


def status(env: Mapping[str, str]) -> Dict[str, Any]:
    """For Settings: whether it is set up, and if not, why. Calls nothing."""
    try:
        config(env)
        return {"set_up": True, "problem": ""}
    except NotSetUp as e:
        return {"set_up": False, "problem": "" if "no jellyseerr file" in str(e) else str(e)}


# ── the calls ────────────────────────────────────────────────────────────────────────────────

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):          # a redirect could send the key anywhere: never followed
        return None


def _call(conf: Mapping[str, str], method: str, path: str, query: Optional[Mapping[str, Any]] = None,
          body: Optional[Mapping[str, Any]] = None) -> Tuple[int, Any]:
    """One request. (status, parsed JSON) for a 2xx; raises Failed for anything else. The path is always one of
    this file's own; only ``query`` values and ``body`` carry what was asked, percent-encoded or as JSON."""
    url = conf["url"] + path
    if query:
        # quote, not quote_plus: Jellyseerr refuses a query with a raw reserved character, and reads %20 as a space.
        url += "?" + urllib.parse.urlencode(query, quote_via=urllib.parse.quote)
    headers = {"X-Api-Key": conf["key"], "Accept": "application/json", "User-Agent": "logos-homelab-gate"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    opener = urllib.request.build_opener(_NoRedirect, urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=TIMEOUT_S) as r:
            code, raw = r.status, r.read(MAX_READ)
    except urllib.error.HTTPError as e:
        raw = e.read(MAX_READ) if e.fp else b""
        raise Failed(e.code, _why(e.code, raw, conf["key"])) from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise Failed(0, f"Jellyseerr did not answer ({type(getattr(e, 'reason', None) or e).__name__})") from None
    try:
        return code, json.loads(raw or b"null")
    except ValueError:
        raise Failed(code, "Jellyseerr's answer could not be read") from None


def _why(code: int, raw: bytes, key: str) -> str:
    """Plain words for a refusal: Jellyseerr's own ``message`` when it gave one (never the key)."""
    if code in (401, 403):
        fixed = "Jellyseerr refused the key, or the key's user may not do this"
    elif 300 <= code < 400:
        fixed = "Jellyseerr answered with a redirect, which is not followed"
    else:
        fixed = f"Jellyseerr answered {code}"
    try:
        said = _text(json.loads(raw).get("message"), 160)
    except (ValueError, AttributeError):
        said = ""
    said = said.replace(key, "[key]") if key else said
    return f"{fixed}: {said}" if said else fixed


# ── reading what Jellyseerr answers (the one place its field names are known) ────────────────

# Media.status: where the title stands in the library. 6 and 7 are Jellyseerr's own additions.
MEDIA_STATUS = {1: "not requested", 2: "requested, waiting for approval in Jellyseerr", 3: "requested, being fetched",
                4: "partly available", 5: "available", 6: "blocked in Jellyseerr", 7: "not requested"}
# MediaRequest.status: what became of one request.
REQUEST_STATUS = {1: "waiting for approval in Jellyseerr", 2: "approved, being fetched", 3: "declined",
                  4: "failed", 5: "done"}
ALREADY = (2, 3, 5)                        # a film in one of these needs no new request


def _text(value: Any, n: int) -> str:
    return " ".join(str(value if value is not None else "").split())[:n]


def _int(value: Any) -> Optional[int]:
    try:
        return int(value) if not isinstance(value, bool) else None
    except (TypeError, ValueError):
        return None


def _year(value: Any) -> str:
    y = _text(value, 4)
    return y if len(y) == 4 and y.isdigit() else ""


def media_status(media: Any) -> Tuple[int, str]:
    """(code, words) from a ``mediaInfo``/``media`` object; nothing known is "not requested"."""
    code = _int(media.get("status")) if isinstance(media, dict) else None
    return (code or 1), MEDIA_STATUS.get(code or 1, "not requested")


def candidates(answer: Any) -> List[Dict[str, Any]]:
    """The films and series of a search answer (people are left out), at most MAX_CANDIDATES."""
    out: List[Dict[str, Any]] = []
    for r in (answer.get("results") if isinstance(answer, dict) else None) or []:
        if not isinstance(r, dict) or r.get("mediaType") not in KINDS:
            continue
        tmdb = _int(r.get("id"))
        title = _text(r.get("title") or r.get("name") or r.get("originalTitle") or r.get("originalName"), MAX_TITLE)
        if tmdb is None or tmdb <= 0 or not title:
            continue
        code, words = media_status(r.get("mediaInfo"))
        out.append({"id": f"{r['mediaType']}:{tmdb}", "media_type": r["mediaType"], "tmdb": tmdb, "title": title,
                    "year": _year(r.get("releaseDate") or r.get("firstAirDate")), "type": KINDS[r["mediaType"]],
                    "status_code": code, "status": words})
        if len(out) >= MAX_CANDIDATES:
            break
    return out


def request_row(r: Any) -> Optional[Dict[str, Any]]:
    """One row of the request list: what kind, its TMDB id (to find the title), who asked, when, where it stands."""
    if not isinstance(r, dict):
        return None
    media = r.get("media") if isinstance(r.get("media"), dict) else {}
    kind = r.get("type") or media.get("mediaType")
    tmdb = _int(media.get("tmdbId"))
    if kind not in KINDS or tmdb is None:
        return None
    req_code = _int(r.get("status")) or 0
    m_code, m_words = media_status(media)
    # Once it is in the library that is what matters; before that, what became of the request.
    words = m_words if m_code in (4, 5) or req_code not in REQUEST_STATUS else REQUEST_STATUS[req_code]
    by = r.get("requestedBy") if isinstance(r.get("requestedBy"), dict) else {}
    seasons = sorted(n for n in (_int(s.get("seasonNumber")) for s in r.get("seasons") or [] if isinstance(s, dict))
                     if n is not None)
    return {"media_type": kind, "tmdb": tmdb, "type": KINDS[kind], "status": words,
            "requested_by": _text(by.get("displayName") or by.get("username"), 40),
            "when": _text(r.get("createdAt"), 10), **({"seasons": seasons} if seasons else {})}


def title_of(answer: Any) -> Tuple[str, str]:
    """(title, year) from a film's or a series's details."""
    a = answer if isinstance(answer, dict) else {}
    return (_text(a.get("title") or a.get("name"), MAX_TITLE), _year(a.get("releaseDate") or a.get("firstAirDate")))


# ── the three things the gate asks for ───────────────────────────────────────────────────────

def search(conf: Mapping[str, str], title: str) -> List[Dict[str, Any]]:
    _, answer = _call(conf, "GET", "/api/v1/search", {"query": title, "page": 1})
    return candidates(answer)


def request(conf: Mapping[str, str], media_type: str, tmdb: int, seasons: Any = None) -> Dict[str, Any]:
    """Ask Jellyseerr for it. {"status", "new"}: ``new`` is False when Jellyseerr says there was nothing left to
    request (202, a series whose seasons are all asked for already). Raises Failed otherwise."""
    if media_type not in KINDS or not isinstance(tmdb, int) or tmdb <= 0:
        raise Failed(0, "not a film or series from a search")
    body: Dict[str, Any] = {"mediaType": media_type, "mediaId": tmdb}
    if media_type == "tv":
        body["seasons"] = seasons if isinstance(seasons, list) and seasons else "all"
    code, _ = _call(conf, "POST", "/api/v1/request", None, body)
    return {"status": code, "new": code != 202}


def requests(conf: Mapping[str, str], known: Optional[Mapping[str, str]] = None) -> List[Dict[str, Any]]:
    """The latest requests, newest first, each with its title. The list itself carries no titles, so one that is
    not in ``known`` ({"movie:123": "Title (2020)"}) is looked up, one small call each."""
    _, answer = _call(conf, "GET", "/api/v1/request", {"take": MAX_LISTED, "skip": 0, "sort": "added", "filter": "all"})
    rows = [row for row in map(request_row, (answer.get("results") if isinstance(answer, dict) else None) or []) if row]
    out = []
    for row in rows[:MAX_LISTED]:
        key = f"{row['media_type']}:{row['tmdb']}"
        title = (known or {}).get(key, "")
        if not title:
            try:
                _, details = _call(conf, "GET", f"/api/v1/{row['media_type']}/{row['tmdb']}")
                name, year = title_of(details)
                title = f"{name} ({year})" if name and year else name
            except Failed:
                title = ""
        out.append({"title": title or "(title not known)", **{k: v for k, v in row.items() if k not in ("media_type", "tmdb")}})
    return out
