"""Settings › Spotify: connect your own Spotify, and choose the speaker music plays on (8 Dec; docs/music.md).

- ``GET    /api/v2/spotify``           what is set up, your account, your household's speaker, the speakers Spotify
                                       offers now, and who else here is connected (first names only)
- ``PUT    /api/v2/spotify/app``       {client_id}: the Logos app at Spotify, once, by anyone signed in; a
                                       different one later only by whoever manages Logos
- ``POST   /api/v2/spotify/connect``   -> {url}: where to send the browser to sign in at Spotify
- ``GET    /api/v2/spotify/callback``  Spotify sends the browser back here; the login is kept, then Settings opens
- ``PUT    /api/v2/spotify/player``    {name, id}: the Spotify Connect speaker this household's music plays on
- ``DELETE /api/v2/spotify``           disconnect your own account
- ``GET    /api/v2/spotify/now``       the Music widget's data: what an account of your household plays now
- ``POST   /api/v2/spotify/control``   {action: pause | resume | next | previous}: for that music

Always the signed-in person's own account; nothing of a login is ever sent to the browser but the account's name.
The speaker is the household's: anyone of it who has connected may choose it (they are the ones who see the list).
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time
import urllib.parse
from typing import Any, Mapping, Optional

from aiohttp import web

from gateway import spotify
from gateway.auth import rbac

logger = logging.getLogger(__name__)

CALLBACK = "/api/v2/spotify/callback"
BACK = "/#/settings/spotify"
_ORIGIN = re.compile(r"^(https://[A-Za-z0-9.-]+(?::\d{1,5})?|http://127\.0\.0\.1(?::\d{1,5})?)$")


def _runtime(request: web.Request):
    from gateway import agent_chat
    return agent_chat.runtime_of(request.app.get("sandbox_backend"))


def _env(request: web.Request) -> Mapping[str, str]:
    return getattr(_runtime(request), "env", None) or os.environ


def _me(request: web.Request) -> dict:
    from gateway import people_api
    me = people_api._me(request)
    if not me.get("username"):
        raise web.HTTPUnauthorized(text='{"error":"unauthorized"}', content_type="application/json")
    return me


def _home(request: web.Request, username: str) -> tuple:
    return home_of(_runtime(request), _env(request), username)


def home_of(rt: Any, env: Mapping[str, str], username: str) -> tuple:
    """Blocking: (the person's household id or None, its name, its other people). Also for a person's own agent
    asking for them (gateway/agent_setup.py)."""
    from gateway import households as hh, voice_id
    from gateway.households_api import agents_of
    try:
        agents = agents_of(rt)
        data = hh.current(env, agents)
        homes = hh.homes_of(data, agents)
    except Exception:
        data, homes = None, None
    if homes is None:
        import gateway.auth.db as auth_db
        try:
            others = sorted(str(u.get("username") or "") for u in auth_db.list_users(limit=1000)[0] if u.get("username"))
        except Exception:
            others = []
        return None, "", [(n, voice_id.display_name(n)) for n in others if n != username]
    hid = homes.get(username)
    if not hid:
        return "", "", []                               # in no household: nothing to choose a speaker for
    return hid, hh.household_name(data, hid), [(n, voice_id.display_name(n)) for n in hh.members(homes, hid)
                                               if n != username]


def _owners(env: Mapping[str, str]) -> list:
    """Blocking: the usernames of whoever adds people to the app at Spotify: who put its Client ID in, when that was
    kept and they are still here; else whoever manages Logos."""
    import gateway.auth.db as auth_db
    try:
        users = [u for u in auth_db.list_users(limit=1000)[0] if u.get("username")]
    except Exception:
        users = []
    by = spotify.app_by(env)
    if by and any(str(u["username"]).lower() == by for u in users):
        return [by]
    return [str(u["username"]).lower() for u in users if rbac.is_admin(u, "people")]


def _is_owner(env: Mapping[str, str], me: Mapping[str, Any]) -> bool:
    by = spotify.app_by(env)
    return by == str(me.get("username") or "").lower() if by else rbac.is_admin(me, "people")


def _refused(message: str, status: int = 400, error: str = "refused") -> web.Response:
    return web.json_response({"error": error, "message": message}, status=status)


async def _body(request: web.Request) -> dict:
    try:
        b = await request.json()
    except Exception:
        b = {}
    return b if isinstance(b, dict) else {}


async def handle_get(request: web.Request) -> web.Response:
    me, env = _me(request), _env(request)
    username = me["username"]
    hid, home, others = await asyncio.to_thread(_home, request, username)
    out: dict = {"configured": bool(spotify.app_id(env)), "can_configure": not spotify.app_id(env) or rbac.is_admin(me, "people"),
                 "callback": CALLBACK, "account": spotify.account(env, username),
                 "stale": spotify.stale(env, username), "household": home, "household_id": hid, "in_household": hid != "",
                 "player": spotify.player(env, hid) if hid != "" else {},
                 "others": [name for n, name in others if spotify.connected(env, n)], "devices": None}
    # 10 Dec: Spotify lets in only the accounts listed at the app. Someone it refused keeps seeing that, with who
    # to ask; whoever made the app sees who waits.
    if out["configured"]:
        from gateway import voice_id
        owners = await asyncio.to_thread(_owners, env)
        out["is_owner"] = username.lower() in owners or _is_owner(env, me)
        out["refused"] = spotify.refused(env, username)
        if out["refused"] and not out["is_owner"] and owners:
            out["owner"] = await asyncio.to_thread(voice_id.display_name, owners[0])
        if out["is_owner"]:
            out["waiting"] = [name for n, name in others if spotify.refused(env, n)]
    # ?brief=1 (the Settings list's one word): Spotify is not asked, so opening Settings never waits on it.
    if out["account"] and out["configured"] and not out["stale"] and not request.query.get("brief"):
        try:
            out["devices"] = await asyncio.to_thread(spotify.Account(env, username).devices)
            # What Spotify says this account plays now (8 Dec): the page shows it, so a "nothing is playing" at the
            # speaker can be checked against it (music started from another account is not this account's).
            now = await asyncio.to_thread(spotify.Account(env, username).now)
            out["now"] = {k: now.get(k) for k in ("playing", "device", "title", "by")} if now else {}
        except spotify.SpotifyError as e:
            out["devices_error"] = "sign_in_again" if e.status in (400, 401) else "not_reached"
            out["stale"] = spotify.stale(env, username)
        except Exception:
            out["devices_error"] = "not_reached"
    return web.json_response(out)


async def handle_app(request: web.Request) -> web.Response:
    me, env = _me(request), _env(request)
    # 10 Dec: the one-time set-up is for anyone here. A different app later ends everyone's connection, so that
    # stays with whoever manages Logos.
    if spotify.app_id(env) and not rbac.is_admin(me, "people"):
        return _refused("Spotify is already set up here. Only whoever manages Logos can put in a different app.",
                        403, "forbidden")
    try:
        await asyncio.to_thread(spotify.set_app_id, env, (await _body(request)).get("client_id"), me["username"])
    except spotify.Refused as e:
        return _refused(str(e))
    logger.info("spotify: the app's Client ID was set by %s", me["username"])
    return web.json_response({"configured": True})


async def handle_connect(request: web.Request) -> web.Response:
    me, env = _me(request), _env(request)
    cid = spotify.app_id(env)
    if not cid:
        return _refused("Spotify is not set up here yet: that is done once, on this page.")
    origin = str(request.headers.get("Origin") or "").rstrip("/")
    if not _ORIGIN.fullmatch(origin):
        return _refused("Spotify only sends people back to an https address: open Logos on its https address and "
                        "try again.")
    return web.json_response({"url": spotify.start(cid, me["username"], origin + CALLBACK)})


async def handle_callback(request: web.Request) -> web.Response:
    """Spotify sent the browser back. Answers with a redirect to Settings › Spotify either way."""
    def back(why: str = "") -> web.Response:
        return web.HTTPFound(BACK + ("?" + urllib.parse.urlencode({"spotify": why}) if why else "?spotify=connected"))
    try:
        me = _me(request)
    except web.HTTPException:
        return web.HTTPFound("/")
    env, q = _env(request), request.query
    if q.get("error") or not q.get("code"):
        return back("cancelled")
    try:
        got = await asyncio.to_thread(spotify.finish, env, spotify.app_id(env), q.get("state", ""), q["code"],
                                      me["username"])
    except spotify.Refused:
        return back("expired")
    except spotify.SpotifyError as e:
        logger.warning("spotify: sign-in not finished (answer %s)", e.status)
        # 403 once Spotify has given the login: the app at Spotify does not list this person (User Management).
        if e.status != 403:
            return back("failed")
        await _not_added(request, env, me)
        return back("not-added")
    logger.info("spotify: %s connected an account (%s)", me["username"], "Premium" if got.get("premium") else "plan not said" if got.get("premium") is None else "not Premium")
    return back()


async def _not_added(request: web.Request, env: Mapping[str, str], me: Mapping[str, Any]) -> None:
    """Spotify refused this person: kept for their page, and whoever made the app is told (a notification, and
    their phone). Never raises."""
    from gateway import account_notices
    try:
        tell = await asyncio.to_thread(spotify.set_refused, env, me["username"])
        if not tell:
            return
        name = str(me.get("display_name") or me["username"])
        for owner in await asyncio.to_thread(_owners, env):
            if owner != str(me["username"]).lower():
                await account_notices.say(request.app, owner, f"{name} needs adding to the Logos app at Spotify",
                                          "#/settings/spotify", env)
    except Exception as e:
        logger.warning("spotify: could not keep or tell a refusal: %s", type(e).__name__)


async def handle_player(request: web.Request) -> web.Response:
    me, env = _me(request), _env(request)
    username = me["username"]
    if not spotify.connected(env, username):
        return _refused("Connect your Spotify first: the speakers are read from it.")
    hid, _, _ = await asyncio.to_thread(_home, request, username)
    if hid == "":
        return _refused("You are not in a household here, so there is no speaker to choose.")
    b = await _body(request)
    name, device_id = str(b.get("name") or "").strip(), str(b.get("id") or "").strip()
    if name:
        try:
            devices = await asyncio.to_thread(spotify.Account(env, username).devices)
        except Exception:
            return _refused("Spotify did not answer. Try again in a moment.", 502, "not_reached")
        if not any(d["id"] == device_id and d["name"] == name for d in devices):
            return _refused("Spotify does not list that speaker now. Start any song on it once, then choose it.")
    return web.json_response({"player": await asyncio.to_thread(spotify.set_player, env, hid, name, device_id)})


async def handle_disconnect(request: web.Request) -> web.Response:
    me = _me(request)
    gone = await asyncio.to_thread(spotify.disconnect, _env(request), me["username"])
    if gone:
        logger.info("spotify: %s disconnected their account", me["username"])
    return web.json_response({"ok": True})


# ── the Music widget on Home (8 Dec; gateway/widgets.py kind "music", docs/music.md) ─────────────────────────────
# What the Spotify accounts connected in the viewer's household play now, with previous, play or pause and next: the
# same music, and the same people, as "pause" and "next" at the speaker. Nothing of a login is sent.

ACTIONS = {"pause": "music_pause", "resume": "music_resume", "next": "music_next", "previous": "music_previous"}
NOW_KEEP_S = 8                    # Home asks every 15 s, each person's browser: Spotify is asked once for them all
SETTLE_S = 0.4                    # Spotify says the new song a moment after "next"
_now_kept: dict = {}              # household -> (when, whose username, what plays)


def _listeners(request: web.Request, username: str) -> tuple:
    """Blocking: (the viewer's household, its people whose Spotify is connected and still accepted, the viewer
    first). In no household: nobody, so nothing to see or control."""
    from gateway import speaker_music, voice_id
    env = _env(request)
    hid, _, others = _home(request, username)
    if hid == "":
        return hid, []
    everyone = [(username, voice_id.display_name(username))] + list(others)
    return hid, [speaker_music.Person(n, name) for n, name in everyone
                 if spotify.connected(env, n) and not spotify.stale(env, n)]


async def music_now(request: web.Request, fresh: bool = False) -> dict:
    """The widget's data: ``{"state", "configured", "connected" (your own), "anyone" (someone of the household),
    "now": {"title", "by", "device", "playing", "whose"} or None, "summary", "at"}``. ``whose`` only when more than
    one account is connected."""
    from gateway import speaker_music
    me, env = _me(request), _env(request)
    username = me["username"]
    out: dict = {"state": "ok", "configured": bool(spotify.app_id(env)), "connected": False, "anyone": False,
                 "now": None, "summary": "", "at": time.time()}
    if not out["configured"]:
        return out
    hid, people = await asyncio.to_thread(_listeners, request, username)
    out["connected"] = any(p.username == username for p in people)
    out["anyone"] = bool(people)
    if not people:
        return out
    key = (hid, tuple(p.username for p in people))
    kept = _now_kept.get(key)
    if fresh or kept is None or time.monotonic() - kept[0] > NOW_KEEP_S:
        acc, now = await asyncio.to_thread(speaker_music._playing, env, people, spotify.player(env, hid), None, True)
        kept = (time.monotonic(), acc.username if acc is not None else "", now)
        _now_kept[key] = kept
    _, whose, now = kept
    if whose:
        name = next((p.name for p in people if p.username == whose), "")
        out["now"] = {"title": now.get("title") or "", "by": now.get("by") or "", "device": now.get("device") or "",
                      "playing": bool(now.get("playing")), "whose": name if len(people) > 1 else ""}
        out["summary"] = "" if now.get("playing") else "paused"
    return out


async def handle_now(request: web.Request) -> web.Response:
    return web.json_response(await music_now(request))


async def handle_control(request: web.Request) -> web.Response:
    """POST /api/v2/spotify/control {"action": pause | resume | next | previous}: for the music an account of your
    household plays, as "pause" at the speaker. Answers with what plays now."""
    from gateway import speaker_music
    me, env = _me(request), _env(request)
    kind = ACTIONS.get(str((await _body(request)).get("action") or ""))
    if kind is None:
        return _refused("That is not something the music can do here.")
    hid, people = await asyncio.to_thread(_listeners, request, me["username"])
    if not people:
        return _refused("Nobody here has connected Spotify: Settings › Spotify.", 409, "not_connected")
    got = await asyncio.to_thread(speaker_music.control, env, hid, people, kind, "en")
    _now_kept.clear()
    if not got.handled:
        return _refused("Nothing is playing.", 409, "nothing")
    if got.intent in ("music_failed", "music_premium", "music_sign_in"):
        return _refused(got.reply or "Spotify did not do that.", 502, got.intent)
    await asyncio.sleep(SETTLE_S)
    return web.json_response(await music_now(request, fresh=True))


def register(app: web.Application) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_get("/api/v2/spotify", handle_get)
    app.router.add_put("/api/v2/spotify/app", require_csrf(handle_app))
    app.router.add_post("/api/v2/spotify/connect", require_csrf(handle_connect))
    app.router.add_get(CALLBACK, handle_callback)
    app.router.add_put("/api/v2/spotify/player", require_csrf(handle_player))
    app.router.add_delete("/api/v2/spotify", require_csrf(handle_disconnect))
    app.router.add_get("/api/v2/spotify/now", handle_now)
    app.router.add_post("/api/v2/spotify/control", require_csrf(handle_control))
