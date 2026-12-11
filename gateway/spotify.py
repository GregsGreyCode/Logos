"""Spotify, for music asked for at the house speaker (8 Dec; docs/music.md).

Each person connects their own Spotify account once (Settings › Spotify; gateway/spotify_api.py). Logos then asks
Spotify to play on a Spotify Connect speaker (an Echo, a hi-fi, a TV): the speaker need not hear anything, so an
Echo's microphone can stay off. gateway/speaker_music.py is the words; this is Spotify.

- **One app for the install.** Spotify wants every caller registered: whoever manages Logos makes an app at
  developer.spotify.com once and gives Logos its Client ID (``app.json``). Sign-in is the authorization-code flow
  with PKCE, so there is no client secret to keep.
- **A login per person**, ``~/.config/logos/spotify/<username>.json`` (0600): the refresh token, the last access
  token, the account's name. Never sent to a browser, an agent or a log; not part of an agent's export.
- **Where it plays**, per household (``players.json``): the Connect device chosen in Settings, by name and id
  (and, by hand, an optional ``wake_entity``: the Home Assistant player that wakes it, gateway/echo_wake.py).

Only fixed calls: who the account is, its devices, a search, its playlists and liked songs, play, pause, next,
previous, the volume, and what is playing. Premium is needed to control playback (Spotify refuses otherwise).
Never logged: what was asked for or played.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

logger = logging.getLogger(__name__)

ACCOUNTS = "https://accounts.spotify.com"
API = "https://api.spotify.com/v1"
SCOPES = ("user-read-private user-read-playback-state user-modify-playback-state user-read-currently-playing "
          "playlist-read-private playlist-read-collaborative user-library-read")
TIMEOUT_S = 6.0
CLIENT_ID = re.compile(r"^[0-9a-f]{32}$")
USERNAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
APP_FILE = "app.json"
PLAYERS_FILE = "players.json"
STATE_KEEP_S = 600            # a sign-in started is finished within ten minutes, or started again


class Refused(Exception):
    """Something the person can fix; the message is shown as it is."""


class SpotifyError(Exception):
    """Spotify said no, or could not be reached. ``status``: its HTTP answer (0: not reached); ``reason``: its word."""

    def __init__(self, status: int, reason: str = "") -> None:
        super().__init__(f"Spotify answered {status}" if status else "Spotify could not be reached")
        self.status, self.reason = status, reason


Http = Callable[[str, str, Optional[bytes], Dict[str, str]], Tuple[int, bytes]]


def _http(method: str, url: str, data: Optional[bytes], headers: Dict[str, str]) -> Tuple[int, bytes]:
    req = urllib.request.Request(url, method=method, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:    # noqa: S310 - Spotify's two fixed addresses
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        raise SpotifyError(0, type(e).__name__) from None


# ── the files ────────────────────────────────────────────────────────────────────────────────

def folder(env: Mapping[str, str]) -> Path:
    from gateway import tts_host
    return tts_host.config_dir(env) / "spotify"


def _read(path: Path) -> dict:
    try:
        got = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _write(path: Path, data: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def app_id(env: Mapping[str, str]) -> str:
    cid = str(_read(folder(env) / APP_FILE).get("client_id") or "")
    return cid if CLIENT_ID.fullmatch(cid) else ""


def set_app_id(env: Mapping[str, str], client_id: Any, by: str = "") -> None:
    """``by``: who put it in (10 Dec). The app at Spotify is theirs, so they are who adds the other people to it."""
    cid = str(client_id or "").strip().lower()
    if not CLIENT_ID.fullmatch(cid):
        raise Refused("That is not a Spotify Client ID: it is 32 letters and digits, on your app's page at "
                      "developer.spotify.com.")
    _write(folder(env) / APP_FILE, {"client_id": cid, "by": str(by or "").strip().lower()})


def app_by(env: Mapping[str, str]) -> str:
    """The username of whoever put the app in; "" when that was not kept (an app added before 10 Dec)."""
    return str(_read(folder(env) / APP_FILE).get("by") or "")


# Spotify let the person sign in, then refused them: the app there does not list their account (User Management).
# Kept in their own file, with no login in it, until they connect; so their page keeps saying it, and whoever made
# the app sees who waits.
TELL_AGAIN_S = 86400


def set_refused(env: Mapping[str, str], username: str, now: Optional[float] = None) -> bool:
    """Keeps that Spotify refused this person. True when whoever made the app should be told: the first time, or a
    day after the last."""
    now = time.time() if now is None else now
    path = _login_file(env, username)
    got = _read(path)
    if got.get("refresh_token"):
        return False                                    # connected already: a second account refused changes nothing
    last = float(got.get("told") or 0)
    tell = now - last > TELL_AGAIN_S
    _write(path, {"refused": now, "told": now if tell else last})
    return tell


def refused(env: Mapping[str, str], username: str) -> bool:
    got = login(env, username)
    return bool(got.get("refused")) and not got.get("refresh_token")


def _login_file(env: Mapping[str, str], username: str) -> Path:
    u = str(username or "").lower()
    if not USERNAME.fullmatch(u) or u in (APP_FILE[:-5], PLAYERS_FILE[:-5]):
        raise Refused("No such person.")
    return folder(env) / f"{u}.json"


def login(env: Mapping[str, str], username: str) -> dict:
    try:
        return _read(_login_file(env, username))
    except Refused:
        return {}


def connected(env: Mapping[str, str], username: str) -> bool:
    return bool(login(env, username).get("refresh_token"))


def account(env: Mapping[str, str], username: str) -> Optional[dict]:
    """What may be shown of a login: the account's name and whether it is Premium. None: not connected."""
    got = login(env, username)
    if not got.get("refresh_token"):
        return None
    # 10 Dec: Spotify stopped saying which plan an account is on (the answer came without it and every account
    # read as "not Premium"). So: True, False only when Spotify named another plan, else None (not known; playing
    # itself says so if Spotify refuses).
    plan = str(got.get("product") or "")
    premium = True if got.get("premium") or plan == "premium" else False if plan else None
    return {"name": str(got.get("name") or ""), "premium": premium, "since": got.get("since")}


def disconnect(env: Mapping[str, str], username: str) -> bool:
    try:
        _login_file(env, username).unlink()
        return True
    except (OSError, Refused):
        return False


def player(env: Mapping[str, str], hid: Optional[str]) -> dict:
    """``{"name", "id"}`` of the Connect device this household's music plays on; {} when none is chosen."""
    got = _read(folder(env) / PLAYERS_FILE).get(str(hid or "-"))
    return got if isinstance(got, dict) and got.get("name") else {}


def set_player(env: Mapping[str, str], hid: Optional[str], name: Any, device_id: Any) -> dict:
    name, device_id = " ".join(str(name or "").split())[:80], str(device_id or "")[:120]
    all_ = _read(folder(env) / PLAYERS_FILE)
    if name:
        kept = all_.get(str(hid or "-")) or {}
        all_[str(hid or "-")] = {"name": name, "id": device_id}
        if kept.get("wake_entity") and _plain(kept.get("name")) == _plain(name):
            all_[str(hid or "-")]["wake_entity"] = kept["wake_entity"]      # file-only override (docs/music.md)
    else:
        all_.pop(str(hid or "-"), None)
    _write(folder(env) / PLAYERS_FILE, all_)
    return player(env, hid)


# ── signing in (authorization code with PKCE) ────────────────────────────────────────────────

_starts: Dict[str, dict] = {}        # state -> {"username", "verifier", "redirect", "at"}: in memory only


def start(client_id: str, username: str, redirect: str, now: Optional[float] = None) -> str:
    """The address at Spotify to send the person's browser to."""
    now = time.time() if now is None else now
    for k in [k for k, v in _starts.items() if now - v["at"] > STATE_KEEP_S]:
        _starts.pop(k, None)
    verifier, state = secrets.token_urlsafe(64), secrets.token_urlsafe(24)
    _starts[state] = {"username": username, "verifier": verifier, "redirect": redirect, "at": now}
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return f"{ACCOUNTS}/authorize?" + urllib.parse.urlencode({
        "client_id": client_id, "response_type": "code", "redirect_uri": redirect, "scope": SCOPES, "state": state,
        "code_challenge_method": "S256", "code_challenge": challenge})


def _token(fields: Mapping[str, str], http: Http) -> dict:
    status, body = http("POST", f"{ACCOUNTS}/api/token", urllib.parse.urlencode(fields).encode(),
                        {"Content-Type": "application/x-www-form-urlencoded"})
    try:
        got = json.loads(body or b"{}")
    except ValueError:
        got = {}
    if status != 200 or not got.get("access_token"):
        raise SpotifyError(status, str(got.get("error") or ""))
    return got


def finish(env: Mapping[str, str], client_id: str, state: str, code: str, username: str,
           http: Http = _http, now: Optional[float] = None) -> dict:
    """The person came back from Spotify: keep their login. Only for the person who started it."""
    now = time.time() if now is None else now
    began = _starts.pop(str(state or ""), None)
    if not began or began["username"] != username or now - began["at"] > STATE_KEEP_S:
        raise Refused("That sign-in was not started here, or took too long. Start it again from Settings › Spotify.")
    got = _token({"grant_type": "authorization_code", "code": code, "redirect_uri": began["redirect"],
                  "client_id": client_id, "code_verifier": began["verifier"]}, http)
    if not got.get("refresh_token"):
        raise SpotifyError(200, "no_refresh_token")
    me = _api_with(got["access_token"], "GET", "/me", http=http) or {}
    _write(_login_file(env, username), {
        "refresh_token": got["refresh_token"], "access_token": got["access_token"],
        "expires": now + int(got.get("expires_in") or 3600) - 60, "name": str(me.get("display_name") or me.get("id") or ""),
        "user_id": str(me.get("id") or ""), "premium": me.get("product") == "premium", "product": str(me.get("product") or ""),
        "since": int(now)})
    return account(env, username) or {}


def _access(env: Mapping[str, str], username: str, http: Http, now: Optional[float] = None) -> str:
    now = time.time() if now is None else now
    got = login(env, username)
    if not got.get("refresh_token"):
        raise SpotifyError(401, "not_connected")
    if got.get("access_token") and float(got.get("expires") or 0) > now:
        return str(got["access_token"])
    cid = app_id(env)
    try:
        new = _token({"grant_type": "refresh_token", "refresh_token": got["refresh_token"], "client_id": cid}, http)
    except SpotifyError as e:
        if e.reason == "invalid_grant":             # the person removed Logos at Spotify, or the login is too old
            got["stale"] = True
            _write(_login_file(env, username), got)
        raise
    got.update(access_token=new["access_token"], expires=now + int(new.get("expires_in") or 3600) - 60)
    got.pop("stale", None)
    if new.get("refresh_token"):
        got["refresh_token"] = new["refresh_token"]
    _write(_login_file(env, username), got)
    return str(got["access_token"])


def stale(env: Mapping[str, str], username: str) -> bool:
    return bool(login(env, username).get("stale"))


# ── Spotify's own calls ──────────────────────────────────────────────────────────────────────

def _api_with(token: str, method: str, path: str, query: Optional[Mapping[str, Any]] = None,
              body: Optional[dict] = None, http: Http = _http) -> Any:
    url = f"{API}{path}" + ("?" + urllib.parse.urlencode(query) if query else "")
    headers = {"Authorization": f"Bearer {token}"}
    data = None
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    elif method in ("PUT", "POST"):
        data, headers["Content-Length"] = b"", "0"
    status, raw = http(method, url, data, headers)
    try:
        got = json.loads(raw) if raw else None
    except ValueError:
        got = None
    if status >= 300:
        err = (got or {}).get("error") if isinstance(got, dict) else None
        raise SpotifyError(status, str((err or {}).get("reason") or (err or {}).get("message") or "")
                           if isinstance(err, dict) else "")
    return got


class Account:
    """One person's Spotify, for the fixed calls below. Blocking: call from a thread."""

    def __init__(self, env: Mapping[str, str], username: str, http: Http = _http) -> None:
        self.env, self.username, self.http = env, username, http

    def call(self, method: str, path: str, query: Optional[Mapping[str, Any]] = None, body: Optional[dict] = None) -> Any:
        return _api_with(_access(self.env, self.username, self.http), method, path, query, body, self.http)

    def devices(self) -> List[dict]:
        got = self.call("GET", "/me/player/devices") or {}
        return [{"id": str(d.get("id") or ""), "name": str(d.get("name") or ""), "type": str(d.get("type") or ""),
                 "active": bool(d.get("is_active")), "volume": d.get("volume_percent")}
                for d in got.get("devices") or [] if d.get("id") and not d.get("is_restricted")]

    def now(self) -> dict:
        """``{"playing", "device", "device_id", "title", "by", "volume"}``; {} when this account plays nowhere."""
        got = self.call("GET", "/me/player") or {}
        if not isinstance(got, dict) or not got.get("device"):
            return {}
        item, dev = got.get("item") or {}, got.get("device") or {}
        return {"playing": bool(got.get("is_playing")), "device": str(dev.get("name") or ""),
                "device_id": str(dev.get("id") or ""), "volume": dev.get("volume_percent"),
                "title": str(item.get("name") or ""),
                "by": ", ".join(str(a.get("name") or "") for a in (item.get("artists") or [])[:2] if a.get("name"))}

    def search(self, q: str, kinds: str = "track,artist,album,playlist", limit: int = 5) -> dict:
        got = self.call("GET", "/search", {"q": q[:200], "type": kinds, "limit": limit}) or {}
        return {k: [i for i in ((got.get(k + "s") or {}).get("items") or []) if isinstance(i, dict)]
                for k in kinds.split(",")}

    def playlists(self) -> List[dict]:
        got = self.call("GET", "/me/playlists", {"limit": 50}) or {}
        return [i for i in got.get("items") or [] if isinstance(i, dict)]

    def liked(self) -> List[str]:
        got = self.call("GET", "/me/tracks", {"limit": 50}) or {}
        return [str((i.get("track") or {}).get("uri")) for i in got.get("items") or [] if (i.get("track") or {}).get("uri")]

    def play(self, device_id: str, context: str = "", uris: Optional[List[str]] = None) -> None:
        body: Optional[dict] = {"context_uri": context} if context else ({"uris": uris} if uris else None)
        self.call("PUT", "/me/player/play", {"device_id": device_id} if device_id else None, body)

    def pause(self) -> None:
        self.call("PUT", "/me/player/pause")

    def skip(self, back: bool = False) -> None:
        self.call("POST", "/me/player/previous" if back else "/me/player/next")

    def volume(self, percent: int, device_id: str = "") -> None:
        q: Dict[str, Any] = {"volume_percent": max(0, min(100, int(percent)))}
        if device_id:
            q["device_id"] = device_id
        self.call("PUT", "/me/player/volume", q)


# ── what to play ─────────────────────────────────────────────────────────────────────────────

def _plain(s: Any) -> str:
    from gateway import timers as tm
    return re.sub(r"^the ", "", tm.normalise(s))


def _artists(item: Mapping[str, Any]) -> str:
    return ", ".join(str(a.get("name") or "") for a in (item.get("artists") or [])[:2] if a.get("name"))


def find(acc: Account, what: str, kind: str = "", by: str = "") -> Optional[dict]:
    """What Spotify has for the words: ``{"context" or "uris", "title", "by", "kind"}``; None when nothing fits.

    ``kind``: "" (whatever fits best), "track", "album", "artist", "playlist", "mine" (one of the account's own
    playlists, by name) or "liked". ``by``: the artist, when one was named ("… by Miles Davis")."""
    if kind == "liked":
        uris = acc.liked()
        return {"uris": uris, "title": "", "by": "", "kind": "liked"} if uris else None
    want = _plain(what)
    if kind in ("mine", "playlist", ""):
        own = [p for p in (acc.playlists() if kind != "" or want else [])]
        for p in own:                                    # the account's own playlist of that name wins over a search
            if _plain(p.get("name")) == want and p.get("uri"):
                return {"context": str(p["uri"]), "title": str(p.get("name") or ""), "by": "", "kind": "playlist"}
        if kind == "mine":
            for p in own:
                if want and want in _plain(p.get("name")) and p.get("uri"):
                    return {"context": str(p["uri"]), "title": str(p.get("name") or ""), "by": "", "kind": "playlist"}
            return None
    if by:
        got = acc.search(f"{what} artist:{by}", "track,album" if kind in ("", "track", "album") else kind)
    else:
        got = acc.search(what, kind or "track,artist,album,playlist")

    def as_track(t: Mapping[str, Any]) -> dict:
        return {"uris": [str(t["uri"])], "title": str(t.get("name") or ""), "by": _artists(t), "kind": "track"}

    def as_context(i: Mapping[str, Any], k: str) -> dict:
        return {"context": str(i["uri"]), "title": str(i.get("name") or ""), "by": _artists(i) if k == "album" else "",
                "kind": k}

    tracks, albums = [t for t in got.get("track", []) if t.get("uri")], [a for a in got.get("album", []) if a.get("uri")]
    artists, lists = [a for a in got.get("artist", []) if a.get("uri")], [p for p in got.get("playlist", []) if p.get("uri")]
    if kind == "track" or (by and kind == ""):
        exact = [t for t in tracks if _plain(t.get("name")) == want]
        if exact or tracks:
            return as_track((exact or tracks)[0])
        return as_context(albums[0], "album") if albums and kind == "" else None
    if kind == "album":
        return as_context(albums[0], "album") if albums else None
    if kind == "artist":
        return as_context(artists[0], "artist") if artists else None
    if kind == "playlist":
        return as_context(lists[0], "playlist") if lists else None
    for a in artists:                                    # nothing said of what it is: a name that is exactly one wins
        if _plain(a.get("name")) == want:
            return as_context(a, "artist")
    for a in albums:
        if _plain(a.get("name")) == want:
            return as_context(a, "album")
    for t in tracks:
        if _plain(t.get("name")) == want:
            return as_track(t)
    if lists:                                            # "jazz", "something relaxing": a playlist of it
        return as_context(lists[0], "playlist")
    if artists:
        return as_context(artists[0], "artist")
    return as_track(tracks[0]) if tracks else None


def device_for(acc: Account, chosen: Mapping[str, Any]) -> Tuple[str, bool]:
    """(the id to play on, whether Spotify lists it now). By the chosen name first (an id can change), then the kept
    id: Spotify sometimes still wakes a speaker it no longer lists."""
    name, kept = _plain(chosen.get("name")), str(chosen.get("id") or "")
    for d in acc.devices():
        if _plain(d["name"]) == name or (kept and d["id"] == kept):
            return d["id"], True
    return kept, False
