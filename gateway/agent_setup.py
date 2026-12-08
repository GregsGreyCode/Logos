"""Set-up from the chat (8 Dec: "can these set up processes be executed by agents in peoples chats?"; "yes build the
in-chat set-up for spotify and all the other set up features as long as its safe").

A person's own agent says what is set up for its person and what the next step is, each with a link to the right
Settings page, and makes the few choices of Spotify's set-up that carry no secret. The plugin ``logos-prefs`` gives
it two tools, ``setup_status()`` and ``spotify_setup(action, speaker?, client_id?)``, posting to a third path beside
the morning and event-type ones (gateway/agent_prefs.py), with the same token and the same sandbox rule
(``agent_prefs``)::

    POST /api/v2/agent-prefs/setup  {agent, token, action, speaker?, client_id?}
        action: status | spotify_status | spotify_speakers | spotify_choose_speaker | spotify_set_app
        ->  {"items": [{"id", "name", "state", "next", "link"}], "tell"}       (status)
            {"state", "account", "speaker", "playing", "next", "link", "tell"}  (spotify_status)
            {"speakers": [{"name", "type", "chosen"}], "tell"}                  (spotify_speakers)
            {"speaker", "changed", "tell"}                                      (spotify_choose_speaker)
            {"added", "tell"}                                                   (spotify_set_app)
            or {"error", "tell"}

The safety rules, all enforced here (the agent's arguments are never trusted):

* **Only for the agent's own person** (``agent_prefs.person_of``): a shared agent (the household's) is refused.
  Everything is done as that person, with the rules Settings applies to them, through the functions Settings itself
  uses (gateway/spotify.py, gateway/spotify_api.py ``home_of``, gateway/auth/rbac.py).
* **The agent never receives or handles a secret**: no password, app password, token, refresh token, sign-in code,
  or anything of a login. Answers carry names and states only (as GET /api/v2/spotify does: the account's display
  name, never its login). Device ids, Client IDs and mailbox logins are never in an answer, the log or the audit log.
* **Signing in always happens in the person's own browser**: the answer hands back a link to the Settings page
  (``#/settings/<page>``, which the chat shows as a link: gateway/ui/util.js ``SETTINGS_LINK``). Nothing here starts
  a provider's sign-in: the page's own Connect button stays the step the person presses.
* **Changes are non-secret choices only**, each in the audit log, and only when the person asks in the chat (the
  tools' descriptions and souls/_shared/setup.md say so; that part is only told). There are two: which Spotify
  Connect speaker the household's music plays on (the rule of PUT /api/v2/spotify/player: connected, in a household,
  Spotify lists it now), and the Logos app's Client ID at Spotify, only for whoever manages Logos
  (``rbac.is_admin(user, "people")``, as PUT /api/v2/spotify/app) and only while none is set: changing one that is
  there would end everyone's connection, so that stays in Settings.
* **Nothing that removes access or deletes**: no disconnecting, no unlinking, no removing a mailbox, no turning the
  music off. Those stay in Settings.
* At most ``CHANGES_PER_DAY`` changes a day per agent; the household's permissions table may turn the changes off
  (``setup.chat``, Settings › Permissions): the two readings still answer.

Standard library only at the top: scripts/logos-agent loads this file by path (agent_runtime._sibling).
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any, Dict, List, Mapping, Optional

logger = logging.getLogger(__name__)

PATH = "/api/v2/agent-prefs/setup"
CELL = "setup.chat"              # its row in Settings › Permissions (gateway/permissions.py)
CHANGES_PER_DAY = 10
ACTIONS = ("status", "spotify_status", "spotify_speakers", "spotify_choose_speaker", "spotify_set_app")
CHANGES = ("spotify_choose_speaker", "spotify_set_app")

#: The Settings pages a link may open: page id -> its name there (gateway/ui/settings.js SECTIONS; the chat shows
#: only these as links, gateway/ui/util.js SETTINGS_LINK; a test holds the three together).
PAGES = {"spotify": "Spotify", "email": "Email", "calendar": "Calendar", "notifications": "Notifications",
         "voice": "Your voice", "signin": "Sign-in"}

CONNECT = ("Open Settings › Spotify and press Connect Spotify; you approve it at Spotify, I never see your password.")
OFF_TELL = ("Changing set-up from the chat is turned off for you in Settings › Permissions. Your person can do it "
            "themselves: ")
_HEX32 = re.compile(r"[0-9a-fA-F]{32}")
_SECRET_WORDS = re.compile(r"secret|token|password|passcode", re.I)
_changes: Dict[str, List[float]] = {}      # agent -> when it changed something (in memory: a restart forgets)


def link(page: str) -> str:
    """The link the agent passes on as it is: ``[Settings › Spotify](#/settings/spotify)``."""
    return f"[Settings › {PAGES[page]}](#/settings/{page})"


def changes_today(agent: str, now: float) -> int:
    seen = [t for t in _changes.get(agent, []) if 0 <= now - t < 86400]
    _changes[agent] = seen
    return len(seen)


def _refused(tell: str, error: str = "refused") -> dict:
    return {"error": error, "tell": tell}


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


# ── Spotify ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _spotify_facts(runtime: Any, env: Mapping[str, str], user: Mapping[str, Any]) -> dict:
    """What Settings › Spotify knows without asking Spotify (GET /api/v2/spotify?brief=1), names and states only."""
    from gateway import spotify, spotify_api
    from gateway.auth import rbac
    username = str(user["username"])
    hid, home, _others = spotify_api.home_of(runtime, env, username)
    acc = spotify.account(env, username)
    return {"configured": bool(spotify.app_id(env)), "manages": rbac.is_admin(user, "people"),
            "account": str(acc.get("name") or "") if acc else None, "premium": bool(acc and acc.get("premium")),
            "stale": spotify.stale(env, username), "hid": hid, "household": home,
            "speaker": str((spotify.player(env, hid) if hid != "" else {}).get("name") or "")}


def _spotify_item(f: Mapping[str, Any]) -> dict:
    """One line of what is set up, and the next step, from :func:`_spotify_facts`."""
    out = {"id": "spotify", "name": "Spotify", "link": link("spotify")}
    if not f["configured"]:
        nxt = ("You manage Logos: Settings › Spotify shows the steps to make the Logos app at Spotify (free, once). "
               "Then put its Client ID on that page, or tell me the Client ID and I add it (never the Client Secret)."
               if f["manages"] else "Whoever manages Logos adds Spotify once, in Settings › Spotify. Then you connect.")
        return {**out, "state": "not added to this Logos yet", "next": nxt}
    if f["account"] is None:
        return {**out, "state": "not connected", "next": CONNECT}
    name = f["account"] or "your account"
    if f["stale"]:
        return {**out, "state": f"needs connecting again ({name})",
                "next": "Open Settings › Spotify and press Connect again; you approve it at Spotify, I never see "
                        "your password."}
    if f["hid"] == "":
        return {**out, "state": f"connected as {name}; you are in no household here, so there is no speaker to choose",
                "next": ""}
    if not f["speaker"]:
        return {**out, "state": f"connected as {name}; no speaker chosen",
                "next": "Choose the speaker music plays on: ask me which speakers Spotify lists, or choose it in "
                        "Settings › Spotify. A speaker shows once any song was started on it."}
    return {**out, "state": f"connected as {name}; music plays on {f['speaker']}", "next": ""}


def _devices(env: Mapping[str, str], username: str) -> Any:
    """The speakers Spotify lists now for this person, or a refusal (a dict with ``error``)."""
    from gateway import spotify
    try:
        return spotify.Account(env, username).devices()
    except spotify.SpotifyError as e:
        if e.status in (400, 401):
            return _refused("Spotify asks your person to connect again: " + link("spotify") + ".", "sign_in_again")
        return _refused("Spotify did not answer. Try again in a moment.", "not_reached")
    except Exception:
        return _refused("Spotify did not answer. Try again in a moment.", "not_reached")


def _ready(f: Mapping[str, Any]) -> Optional[dict]:
    """Why the speakers cannot be read or chosen yet (the rule of PUT /api/v2/spotify/player), else None."""
    if not f["configured"] or f["account"] is None:
        item = _spotify_item(f)
        return _refused(f"Spotify is {item['state']}. {item['next']} {link('spotify')}")
    if f["hid"] == "":
        return _refused("Your person is not in a household here, so there is no speaker to choose.")
    return None


def spotify_status(runtime: Any, env: Mapping[str, str], user: Mapping[str, Any]) -> dict:
    from gateway import spotify
    f = _spotify_facts(runtime, env, user)
    item = _spotify_item(f)
    out = {"state": item["state"], "account": f["account"], "speaker": f["speaker"] or None, "playing": None,
           "next": item["next"], "link": item["link"]}
    if f["configured"] and f["account"] is not None and not f["stale"]:
        try:
            now = spotify.Account(env, str(user["username"])).now()
            out["playing"] = ({"playing": bool(now.get("playing")), "on": str(now.get("device") or ""),
                               "title": str(now.get("title") or ""), "by": str(now.get("by") or "")} if now else {})
        except spotify.SpotifyError as e:
            if e.status in (400, 401) and spotify.stale(env, str(user["username"])):
                item = _spotify_item({**f, "stale": True})
                out.update(state=item["state"], next=item["next"])
        except Exception:
            pass
    tell = f"Spotify: {out['state']}."
    if out["playing"]:
        p = out["playing"]
        tell += (f" {'Playing' if p['playing'] else 'Paused'} now: {p['title']}" + (f" by {p['by']}" if p["by"] else "")
                 + (f", on {p['on']}." if p["on"] else "."))
    elif out["playing"] == {}:
        tell += " This account plays nothing now."
    if out["next"]:
        tell += f" Next: {out['next']} {out['link']}"
    return {**out, "tell": tell}


def spotify_speakers(runtime: Any, env: Mapping[str, str], user: Mapping[str, Any]) -> dict:
    f = _spotify_facts(runtime, env, user)
    no = _ready(f)
    if no:
        return no
    devices = _devices(env, str(user["username"]))
    if isinstance(devices, dict):
        return devices
    names = [{"name": d["name"], "type": d["type"], "chosen": d["name"] == f["speaker"]} for d in devices]
    if not names:
        tell = ("Spotify lists no speaker now. Start any song on the speaker once (from the Spotify app), then ask "
                "again.")
    else:
        tell = ("Spotify lists: " + ", ".join(n["name"] + (" (chosen)" if n["chosen"] else "") for n in names) + "."
                + ("" if f["speaker"] else " None is chosen yet."))
    if f["speaker"] and not any(n["chosen"] for n in names):
        tell += f" The chosen one, {f['speaker']}, is not listed now: it shows once a song is started on it."
    return {"speakers": names, "chosen": f["speaker"] or None, "tell": tell, "link": link("spotify")}


def spotify_choose_speaker(runtime: Any, env: Mapping[str, str], user: Mapping[str, Any], wanted: Any) -> dict:
    """The household's speaker, by the name Spotify lists it under: exact, else the one name that matches without
    regard to capitals. Never clears it (turning music off stays in Settings)."""
    from gateway import spotify
    f = _spotify_facts(runtime, env, user)
    no = _ready(f)
    if no:
        return no
    wanted = " ".join(str(wanted or "").split())
    if not wanted:
        return _refused("Give the speaker's name as Spotify lists it (spotify_setup speakers shows them). Turning "
                        "music off is done in Settings › Spotify.")
    devices = _devices(env, str(user["username"]))
    if isinstance(devices, dict):
        return devices
    exact = [d for d in devices if d["name"] == wanted]
    found = exact or [d for d in devices if d["name"].lower() == wanted.lower()]
    listed = ", ".join(d["name"] for d in devices) or "none now"
    if not found:
        return _refused(f"Spotify does not list a speaker called that now (it lists: {listed}). Your person starts "
                        "any song on it once, then it can be chosen.")
    if len(found) > 1:
        return _refused(f"More than one speaker is called that (Spotify lists: {listed}). Your person chooses it in "
                        f"{link('spotify')}.")
    before = f["speaker"]
    got = spotify.set_player(env, f["hid"], found[0]["name"], found[0]["id"])
    name = str(got.get("name") or "")
    return {"speaker": name, "changed": name != before,
            "tell": f"Music asked for at the speaker now plays on {name}"
                    + (f" for {f['household']}." if f["household"] else ".")}


def spotify_set_app(env: Mapping[str, str], user: Mapping[str, Any], client_id: Any) -> dict:
    """The Logos app's Client ID at Spotify (not a secret: it is in every sign-in address). Only whoever manages
    Logos, only while none is set, and only 32 letters and digits: anything else is refused unread."""
    from gateway import spotify
    from gateway.auth import rbac
    if not rbac.is_admin(user, "people"):
        return _refused("Only whoever manages Logos can add Spotify to it. They do it once, in " + link("spotify") + ".",
                        "not_admin")
    if spotify.app_id(env):
        return _refused("Spotify is already added to this Logos. Changing its app would end everyone's connection, "
                        "so that is done only in " + link("spotify") + ".")
    text = str(client_id or "").strip()
    if not _HEX32.fullmatch(text):
        if len(text) > 32 or _SECRET_WORDS.search(text):
            return _refused("That is not only a Client ID, and it may carry a secret: do not use or repeat it. Ask "
                            "your person to put only the Client ID (32 letters and digits, never the Client Secret) "
                            "in " + link("spotify") + ".", "secret")
        return _refused("That is not a Spotify Client ID: it is 32 letters and digits, on the app's page at "
                        "developer.spotify.com. Never the Client Secret.")
    try:
        spotify.set_app_id(env, text)
    except spotify.Refused as e:
        return _refused(str(e))
    return {"added": True, "tell": "Spotify is added to this Logos. Next, each person connects their own account: "
                                   + CONNECT + " " + link("spotify")}


# ── everything that is set up ────────────────────────────────────────────────────────────────────────────────────

def _email_item(env: Mapping[str, str], person: str) -> dict:
    from gateway import mail_host
    out = {"id": "email", "name": "Email", "link": link("email")}
    kinds = {"gmail": "Gmail", "outlook": "Outlook"}
    boxes = mail_host.boxes_of(env, person)
    good = [b for b in boxes if mail_host.usable(b)]
    if not good:
        return {**out, "state": "no mailbox connected",
                "next": "Open Settings › Email and connect a mailbox there; the sign-in is yours, I never see it."}
    names = ", ".join(f"{kinds.get(str(b.get('kind')), 'Mailbox')} {b.get('address') or ''}".strip() for b in good)
    return {**out, "state": f"{_plural(len(good), 'mailbox', 'mailboxes')} connected: {names}", "next": ""}


def _calendar_item(definition: Mapping[str, Any], person: str) -> dict:
    out = {"id": "calendar", "name": "Calendar", "link": link("calendar")}
    cal = definition.get("calendar") or {}
    if cal.get("enabled") and cal.get("person") == person:
        return {**out, "state": "your own calendar is there, and I can use it", "next": ""}
    return {**out, "state": "I have no calendar of yours", "next": "Whoever manages Logos turns it on for your agent."}


def _alerts_item(store: Any, person: str) -> dict:
    out = {"id": "phone_alerts", "name": "Phone alerts", "link": link("notifications")}
    n = len(store.devices(person)) if store is not None else 0
    if not n:
        return {**out, "state": "off on every device",
                "next": "On the phone itself, open Settings › Notifications and turn on Phone notifications."}
    return {**out, "state": f"on, on {_plural(n, 'device', 'devices')}", "next": ""}


def _voice_item(person: str) -> dict:
    from gateway import voice_id
    out = {"id": "voice", "name": "Your voice at the speaker", "link": link("voice")}
    if person in voice_id.load_prints():
        return {**out, "state": "the speaker has a recording of your voice", "next": ""}
    return {**out, "state": "the speaker does not know your voice yet",
            "next": "Open Settings › Your voice and record the short text there."}


def _passkey_item(auth_db: Any, user: Mapping[str, Any]) -> dict:
    out = {"id": "passkey", "name": "Fingerprint or face sign-in", "link": link("signin")}
    n = int(auth_db.count_passkeys(str(user["id"])))
    if not n:
        return {**out, "state": "none set up", "next": "Open Settings › Sign-in on the device itself and add one."}
    return {**out, "state": f"{_plural(n, 'passkey', 'passkeys')}", "next": ""}


def status(runtime: Any, env: Mapping[str, str], definition: Mapping[str, Any], user: Mapping[str, Any],
           store: Any = None, auth_db: Any = None) -> dict:
    """What is set up for the person, one item each; an item that cannot be read is left out, never guessed."""
    person = str(user["username"])
    makers = (lambda: _spotify_item(_spotify_facts(runtime, env, user)), lambda: _email_item(env, person),
              lambda: _calendar_item(definition, person), lambda: _alerts_item(store, person),
              lambda: _voice_item(person), lambda: _passkey_item(auth_db, user))
    items = []
    for make in makers:
        try:
            items.append(make())
        except Exception as e:
            logger.info("set-up from chat: one item could not be read (%s)", type(e).__name__)
    todo = [i["name"] for i in items if i["next"]]
    done = [i["name"] for i in items if not i["next"]]
    tell = ((f"Set up: {', '.join(done)}. " if done else "") + (f"Has a next step: {', '.join(todo)}. " if todo else "")
            + "Give your person the link of the one they ask about; every sign-in is their own tap on that page.")
    return {"items": items, "tell": tell}


def act(runtime: Any, agent: str, definition: Mapping[str, Any], user: Mapping[str, Any], body: Mapping[str, Any],
        levels: Optional[Mapping[str, str]] = None, store: Any = None, auth_db: Any = None,
        now: Optional[float] = None) -> dict:
    """Blocking: one action by ``agent`` for its own person, ``user`` (their row in the database, looked up by the
    caller from the agent's definition: never from what the agent sent)."""
    import os
    from gateway import agent_prefs as ap
    a = definition or {}
    person = ap.person_of(a)
    if a.get("role") == "household" or not person or person != str((user or {}).get("username") or "").lower():
        return _refused("Only a person's own agent can do this, for its own person.", "forbidden")
    env = getattr(runtime, "env", None) or os.environ
    action = str(body.get("action") or "status")
    if action not in ACTIONS:
        return _refused("action is one of: " + ", ".join(ACTIONS) + ".")
    if action == "status":
        return status(runtime, env, a, user, store, auth_db)
    if action == "spotify_status":
        return spotify_status(runtime, env, user)
    if action == "spotify_speakers":
        return spotify_speakers(runtime, env, user)
    if (levels or {}).get(CELL) == "none":
        return _refused(OFF_TELL + link("spotify") + ".")
    now = time.time() if now is None else now
    if changes_today(agent, now) >= CHANGES_PER_DAY:
        return _refused(f"You have changed set-up {CHANGES_PER_DAY} times today, the most in a day. Your person can "
                        "do it in " + link("spotify") + ".")
    if action == "spotify_choose_speaker":
        out = spotify_choose_speaker(runtime, env, user, body.get("speaker"))
    else:
        out = spotify_set_app(env, user, body.get("client_id"))
    if not out.get("error"):
        _changes.setdefault(agent, []).append(now)
        logger.info("agent %s: %s for its person", agent, action)
    return out


async def handle(request: Any) -> Any:
    import asyncio
    from aiohttp import web
    from gateway import agent_chat, agent_prefs as ap, permission_table
    from gateway import dashboard_api as d
    try:
        body = await request.json()
        agent, token = str(body["agent"]), str(body["token"])
    except (ValueError, KeyError, TypeError, AttributeError):
        return web.json_response({"error": "bad_request"}, status=400)
    if not ap._AGENT.fullmatch(agent) or not ap.valid(agent, token):
        return web.json_response({"error": "forbidden"}, status=403)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None or agent not in await asyncio.to_thread(runtime.defined):
        return web.json_response({"error": "forbidden"}, status=403)
    definition = await asyncio.to_thread(runtime.load, agent)
    person = ap.person_of(definition)
    user = await asyncio.to_thread(d.auth_db.get_user_by_username, person) if person else None
    if not user or (definition or {}).get("role") == "household":
        return web.json_response({"error": "forbidden", "tell": "Only a person's own agent can do this."}, status=403)
    user = {"id": str(user["id"]), "username": str(user["username"]), "role": str(user.get("role") or "user")}
    levels: Mapping[str, str] = {}
    if getattr(runtime, "env", None) is not None:
        levels = (await asyncio.to_thread(permission_table.overrides, runtime.env)).get(agent) or {}
    async with request.app.setdefault("agent_setup_lock", asyncio.Lock()):       # one change at a time
        out = await asyncio.to_thread(act, runtime, agent, definition, user, body, levels,
                                      request.app.get("push_store"), d.auth_db)
    if out.get("error") == "forbidden":
        return web.json_response(out, status=403)
    action = str(body.get("action") or "")
    if action in CHANGES and not out.get("error"):
        try:                                      # the speaker by name; the Client ID itself is never written here
            meta = {"agent": agent, **({"speaker": out["speaker"]} if action == "spotify_choose_speaker" else {})}
            await asyncio.to_thread(d.auth_db.write_audit_log, None, f"{action}_by_agent", target_type="user",
                                    target_id=person, metadata=meta)
        except Exception:
            pass
    return web.json_response(out)


def register(app: Any) -> None:
    app.router.add_post(PATH, handle)
