"""F40: connecting your own mailbox from Settings › Email, instead of scripts/logos-mail on the server.

Each signed-in person connects only their own mailboxes (their username is the mail ``person`` of their
agent), as many as they like, Gmail and Outlook mixed (F43). Each login goes where the script puts it,
~/.config/logos/mail/<person>/<id>.json (0600), and the mail service is restarted with it; nothing is
ever sent back to the browser but the address. Connecting a mailbox that is already there again
(same kind and address) renews its login and keeps its private senders.

* Gmail: an app password, checked with a real (read-only) sign-in before it is kept.
* Outlook.com / Hotmail: Microsoft's device sign-in with ONE Logos app registration for the whole
  install (its Application ID is set once by whoever manages Logos, in outlook-app.json). The page shows
  the code; this server waits for the sign-in in the background. What Microsoft granted is kept with the
  login (``scope``): a sign-in from before 4 Dec 2026 was read only, and saving drafts needs it renewed.

E3 step 1: each mailbox has a switch, "Let <agent> save drafts here" (``drafts`` in its login file, off until the
person turns it on: PUT /api/v2/mail/drafts). Turning it on for an Outlook mailbox connected read-only answers
``needs_reconnect``, and the page starts Microsoft's sign-in again; the switch stays on through it.
"""
from __future__ import annotations

import asyncio
import imaplib
import json
import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from aiohttp import web

from gateway import mail_host
from gateway.auth import rbac

logger = logging.getLogger(__name__)

LOGIN = "https://login.microsoftonline.com/consumers/oauth2/v2.0"
# Reading, and (E3 step 1, 4 Dec) saving reply drafts: Mail.ReadWrite creates and changes messages but cannot send
# (that is Mail.Send, asked for only as below). Mail.Read stays in the list: the service refreshes its reading token with it.
SCOPES = "offline_access User.Read Mail.Read Mail.ReadWrite"
# E3 step 2: asked for only when a person reconnects a mailbox "to allow sending" (or renews one that already had
# it). The mail service uses it only after that person pressed Send on their own screen; no agent can reach it.
SEND_SCOPE = "Mail.Send"
APP_FILE = "outlook-app.json"
GUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
ADDRESS = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,}$")
SENDER = re.compile(r"^([^@\s]{1,64}@)?[a-z0-9.-]{1,190}\.[a-z]{2,}$")


class Refused(Exception):
    """Something the person can fix; the message is shown as it is."""


# ── the files (shared with scripts/logos-mail) ─────────────────────────────────────────────────

def folder(env: Mapping[str, str]) -> Path:
    return mail_host.config_dir(env)


def boxes(env: Mapping[str, str], person: str) -> List[dict]:
    """A person's mailboxes, oldest first (the file from before F43 is moved on the way)."""
    return mail_host.boxes_of(env, person)


def save_box(env: Mapping[str, str], person: str, box: dict) -> dict:
    return mail_host.save_box(env, person, box)


def remove_box(env: Mapping[str, str], person: str, box_id: str) -> bool:
    return mail_host.remove_box(env, person, box_id)


def outlook_app(env: Mapping[str, str]) -> str:
    try:
        cid = json.loads((folder(env) / APP_FILE).read_text()).get("client_id", "")
    except (OSError, ValueError):
        return ""
    return cid if GUID.match(cid or "") else ""


def set_outlook_app(env: Mapping[str, str], client_id: str) -> None:
    if not GUID.match(client_id or ""):
        raise Refused("That is not an Application (client) ID: it looks like 1a2b3c4d-… with 36 characters.")
    d = folder(env)
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    (d / APP_FILE).write_text(json.dumps({"client_id": client_id.lower()}))


# ── checking a login ─────────────────────────────────────────────────────────────────────────

def gmail_check(address: str, password: str, imap_cls=imaplib.IMAP4_SSL) -> int:
    """Sign in to Gmail read-only; the number of emails in the Inbox. Refused with a plain reason."""
    if not ADDRESS.match(address or ""):
        raise Refused("That does not look like an email address.")
    password = (password or "").replace(" ", "")
    if len(password) != 16 or not password.isalpha():
        raise Refused("A Gmail app password is 16 letters (Google shows it in groups of four).")
    try:
        imap = imap_cls("imap.gmail.com", 993, timeout=30)
        imap.login(address, password)
        _status, data = imap.select("INBOX", readonly=True)
        imap.logout()
    except imaplib.IMAP4.error:
        raise Refused("Gmail did not accept it. Check the address, that 2-Step Verification is on, "
                      "and make a new app password.") from None
    except OSError:
        raise Refused("Gmail could not be reached just now. Try again in a minute.") from None
    try:
        return int(data[0])
    except (TypeError, ValueError, IndexError):
        return 0


def _post(url: str, fields: dict) -> dict:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode(),
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read() or b"{}")
        except ValueError:
            return {"error": f"HTTP {e.code}"}


# What Microsoft's codes mean for whoever set up the app (23 Nov: a tenant ID pasted by mistake
# only showed AADSTS700016).
MS_ERRORS = {
    "AADSTS700016": "Microsoft has no app with that ID that personal accounts can use. Check that you copied the "
                    "Application (client) ID, not the Directory (tenant) ID just under it, and that the app's "
                    "account type is \"Personal Microsoft accounts only\".",
    "AADSTS7000218": "The app does not allow sign-in with a code yet: in Entra, Authentication, set \"Allow public "
                     "client flows\" to Yes and Save.",
    "AADSTS90002": "Microsoft could not find that account type. Make the app \"Personal Microsoft accounts only\".",
    "AADSTS65001": "The app is missing a permission: add Microsoft Graph, Delegated, Mail.Read, Mail.ReadWrite and "
                   "offline_access (and Mail.Send if people are to send their drafts from Logos).",
}


def ms_reason(answer: dict) -> str:
    text = str(answer.get("error_description") or answer.get("error") or "no reason given")
    for code, plain in MS_ERRORS.items():
        if code in text:
            return plain
    return "Microsoft said: " + text.split("\r")[0].split(" Trace ID")[0]


def outlook_start(client_id: str, post=_post, send: bool = False) -> dict:
    start = post(LOGIN + "/devicecode", {"client_id": client_id, "scope": SCOPES + (" " + SEND_SCOPE if send else "")})
    if "device_code" not in start:
        raise Refused(ms_reason(start))
    return start


def outlook_wait(client_id: str, start: dict, post=_post, sleep=time.sleep, now=time.time) -> dict:
    """Wait for the person to sign in on Microsoft's page; the token answer, or Refused."""
    interval, deadline = int(start.get("interval", 5)), now() + int(start.get("expires_in", 900))
    while now() < deadline:
        sleep(interval)
        tok = post(LOGIN + "/token", {"client_id": client_id, "device_code": start["device_code"],
                                      "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
        if "refresh_token" in tok:
            return tok
        if tok.get("error") == "authorization_pending":
            continue
        if tok.get("error") == "slow_down":
            interval += 5
            continue
        if tok.get("error") == "authorization_declined":
            raise Refused("The sign-in was cancelled on Microsoft's page.")
        raise Refused("Not connected. " + ms_reason(tok))
    raise Refused("The code expired before the sign-in finished. Start again.")


def outlook_address(access_token: str) -> str:
    req = urllib.request.Request("https://graph.microsoft.com/v1.0/me?$select=mail,userPrincipalName",
                                 headers={"Authorization": "Bearer " + access_token})
    with urllib.request.urlopen(req, timeout=30) as r:
        me = json.load(r)
    return str(me.get("mail") or me.get("userPrincipalName") or "")


# ── the handlers ─────────────────────────────────────────────────────────────────────────────

def _runtime(request: web.Request):
    from gateway import agent_chat
    return agent_chat.runtime_of(request.app.get("sandbox_backend"))


def _env(request: web.Request) -> Mapping[str, str]:
    rt = _runtime(request)
    return getattr(rt, "env", None) or os.environ


def _agent_for(rt, person: str) -> Optional[str]:
    """The agent that reads this person's mail (mail.enabled, mail.person == them), if any."""
    if rt is None:
        return None
    for name in rt.defined():
        a = rt.load(name)
        if mail_host.uses_mail(a) and mail_host.person_of(a) == person:
            return name
    return None


async def _restart(request: web.Request, box_id: Optional[str], fresh_login: bool) -> None:
    rt = _runtime(request)
    if rt is None:
        return
    host = mail_host.MailHost(rt)
    if fresh_login and box_id:
        await asyncio.to_thread(host.forget_token, box_id)
    await asyncio.to_thread(host.up)


def _health(rt) -> Dict[str, dict]:
    """How each mailbox is doing, by id, from the service (empty when it does not answer)."""
    try:
        host = mail_host.MailHost(rt)
        with urllib.request.urlopen(f"http://{host.bind_address()}:{mail_host.PORT}/health", timeout=3) as r:
            return json.load(r).get("mailboxes") or {}
    except Exception:
        return {}


def _sends_from_logos() -> bool:
    from gateway import mail_service
    return bool(mail_service.SEND_FROM_LOGOS)


def _agent_name(rt, agent: Optional[str]) -> str:
    """What the person calls their agent ("Let Quill save drafts here")."""
    if not agent or rt is None:
        return ""
    try:
        a = rt.load(agent)
        return str(a.get("speaker_name") or a.get("display_name") or agent)
    except Exception:
        return agent


def _user(request):
    from gateway.dashboard_api import _user as u
    return u(request)


async def handle_get(request: web.Request) -> web.Response:
    """GET /api/v2/mail: your mailboxes (id, kind, address, private senders and how each is doing),
    and what Logos can connect."""
    user = _user(request)
    person, env, rt = user["username"], _env(request), _runtime(request)
    have = await asyncio.to_thread(boxes, env, person)
    agent = await asyncio.to_thread(_agent_for, rt, person)
    flow = (request.app.get("mail_flows") or {}).get(person)
    health = await asyncio.to_thread(_health, rt) if have and rt is not None else {}
    out: Dict[str, Any] = {
        "agent": agent, "outlook_ready": bool(outlook_app(env)), "is_admin": rbac.is_admin(user, "outlook_app"),
        "agent_name": _agent_name(rt, agent),
        # Whether a draft can be sent from Logos at all (mail_service.SEND_FROM_LOGOS): off, the page never asks anyone
        # to reconnect a mailbox "to allow sending".
        "sends_from_logos": _sends_from_logos(),
        "mailboxes": [{"id": b["id"], "kind": b.get("kind"), "address": b.get("address"),
                       "exclude": b.get("exclude") or [], "health": health.get(b["id"]),
                       # E3 step 1: the switch, and whether the login may save drafts (else: reconnect)
                       "drafts": mail_host.drafts_on(b), "can_draft": mail_host.may_write(b),
                       "drafts_state": mail_host.drafts_state(b),
                       # E3 step 2: whether you can send a draft from Logos with this login (else: reconnect)
                       "can_send": mail_host.may_send(b)} for b in have],
        "signin": {k: flow[k] for k in ("state", "code", "url", "expires", "error", "send") if k in flow} if flow else None,
        "calendar": None,
        # Saving drafts lowered for the agent in Settings › Permissions: the switches show off and greyed.
        "drafts_lowered": False,
    }
    if agent:
        from gateway import agent_settings_api
        out["drafts_lowered"] = await asyncio.to_thread(agent_settings_api.mail_drafts_lowered, env, agent)
    if agent and have and rt is not None:
        # C6: "Calendar events from email", when the agent has this person's calendar too. Changed with
        # the agent's own settings (PUT /api/v2/agents/{agent}/settings {mail_calendar}), then applied by its restart.
        from gateway import agent_settings_api as asa
        try:
            view = await asyncio.to_thread(asa.mail_calendar_view, rt, agent)
        except Exception as e:                  # a broken definition: no switch, the rest of the page still works
            logger.info("mail: the calendar switch could not be read (%s)", type(e).__name__)
            view = None
        if view is not None:
            job = (request.app.get("agent_settings_jobs") or {}).get(agent)
            out["calendar"] = {**view, "apply": asa.job_view(job)}
    return web.json_response(out)


async def _body(request: web.Request) -> dict:
    try:
        b = await request.json()
    except Exception:
        b = None
    return b if isinstance(b, dict) else {}


def _refused(e: Exception, status: int = 400) -> web.Response:
    return web.json_response({"error": "refused", "message": str(e)}, status=status)


def _lock(request: web.Request, person: str) -> asyncio.Lock:
    return request.app.setdefault("mail_locks", {}).setdefault(person, asyncio.Lock())


async def handle_gmail(request: web.Request) -> web.Response:
    """POST /api/v2/mail/gmail {address, app_password}: check it with a real sign-in, keep it, start reading."""
    person = _user(request)["username"]
    b = await _body(request)
    address, password = str(b.get("address") or "").strip(), str(b.get("app_password") or "")
    lock = _lock(request, person)
    if lock.locked():
        return _refused(Refused("Already checking. Wait a moment."), 409)
    async with lock:
        try:
            count = await asyncio.to_thread(gmail_check, address, password)
        except Refused as e:
            return _refused(e)
        box = await asyncio.to_thread(save_box, _env(request), person,
                                      {"kind": "gmail", "address": address, "app_password": password.replace(" ", "")})
        await _restart(request, box["id"], False)
    logger.info("mail: %s connected a Gmail mailbox", person)
    return web.json_response({"connected": True, "inbox": count, "id": box["id"]})


async def _outlook_flow(app: web.Application, request: web.Request, person: str, client_id: str, start: dict) -> None:
    flow = app["mail_flows"][person]
    try:
        tok = await asyncio.to_thread(outlook_wait, client_id, start)
        try:
            address = await asyncio.to_thread(outlook_address, tok["access_token"])
        except Exception:
            address = ""
        login = {"kind": "outlook", "address": address or flow.get("address") or "",
                 "client_id": client_id, "refresh_token": tok["refresh_token"], "scope": str(tok.get("scope") or "")}
        # Reconnecting one mailbox (to allow drafts): its login is renewed in place, unless another account signed in.
        again = flow.get("box") and await asyncio.to_thread(_pick, _env(request), person, flow["box"])
        if again and again.get("kind") == "outlook" and (not address or address.lower() == str(again.get("address") or "").lower()):
            login.update(id=again["id"], address=address or again.get("address") or "")
        box = await asyncio.to_thread(save_box, _env(request), person, login)
        await _restart(request, box["id"], True)
        flow.update(state="connected", address=address, id=box["id"])
        logger.info("mail: %s connected an Outlook mailbox", person)
    except Refused as e:
        flow.update(state="failed", error=str(e))
    except Exception as e:                                # pragma: no cover - shown, then logged
        logger.warning("mail: Outlook sign-in for %s failed", person, exc_info=True)
        flow.update(state="failed", error=f"Something went wrong: {type(e).__name__}.")


async def handle_outlook(request: web.Request) -> web.Response:
    """POST /api/v2/mail/outlook [{box}]: start Microsoft's sign-in; the page shows the code and asks how it goes.
    With ``box``: reconnecting that mailbox (its login renewed, its switch and private senders kept)."""
    person = _user(request)["username"]
    env = _env(request)
    client_id = outlook_app(env)
    if not client_id:
        return _refused(Refused("Outlook is not set up on this Logos yet: whoever manages it adds the Logos app first."), 409)
    flows = request.app.setdefault("mail_flows", {})
    old = flows.get(person)
    if old and old.get("state") == "waiting" and old.get("task") and not old["task"].done():
        old["task"].cancel()
    asked = await _body(request)
    again = str(asked.get("box") or "")                           # reconnecting this mailbox (E3 step 1)
    if not mail_host.BOX_ID.match(again):
        again = ""
    # E3 step 2: "Reconnect to allow sending" asks Microsoft for Mail.Send too, for this mailbox only; a mailbox
    # that already had it keeps it when it is reconnected for anything else.
    had = again and await asyncio.to_thread(_pick, env, person, again)
    send = bool(again) and (asked.get("send") is True or bool(had and mail_host.may_send(had)))
    try:
        start = await asyncio.to_thread(lambda: outlook_start(client_id, send=True) if send else outlook_start(client_id))
    except Refused as e:
        return _refused(e, 502)
    flows[person] = {"state": "waiting", "code": start["user_code"], "url": start["verification_uri"],
                     "expires": time.time() + int(start.get("expires_in", 900))}
    if again:
        flows[person]["box"] = again
    if send:
        flows[person]["send"] = True
    flows[person]["task"] = asyncio.ensure_future(_outlook_flow(request.app, request, person, client_id, start))
    return web.json_response({k: v for k, v in flows[person].items() if k != "task"})


def _pick(env: Mapping[str, str], person: str, box_id: str) -> Optional[dict]:
    """The mailbox the page means: by id, or the only one there is (a page from before F43 sends none)."""
    have = boxes(env, person)
    if box_id:
        return next((b for b in have if b["id"] == box_id), None)
    return have[0] if len(have) == 1 else None


async def handle_disconnect(request: web.Request) -> web.Response:
    """DELETE /api/v2/mail?box=<id>: forget one of your mailboxes; your agent stops reading it and
    its copy of that mail is removed."""
    person = _user(request)["username"]
    env = _env(request)
    box = await asyncio.to_thread(_pick, env, person, request.query.get("box", ""))
    removed = bool(box) and await asyncio.to_thread(remove_box, env, person, box["id"])
    if removed:
        await _restart(request, box["id"], True)
        logger.info("mail: %s disconnected a mailbox", person)
    (request.app.get("mail_flows") or {}).pop(person, None)
    return web.json_response({"disconnected": removed})


async def handle_exclude(request: web.Request) -> web.Response:
    """POST /api/v2/mail/exclude {box, sender, remove?}: never copy mail from (or sent to) a domain or address into
    that mailbox's copy (or again do). Each mailbox has its own list."""
    person = _user(request)["username"]
    env = _env(request)
    b = await _body(request)
    sender = str(b.get("sender") or "").strip().lower()
    if not SENDER.match(sender):
        return _refused(Refused("A domain (mybank.example) or an address (someone@mybank.example)."))
    box = await asyncio.to_thread(_pick, env, person, str(b.get("box") or ""))
    if not box:
        return _refused(Refused("Connect a mailbox first." if not boxes(env, person) else "Which mailbox? Reload the page."), 409)
    have = set(box.get("exclude") or [])
    box["exclude"] = sorted(have - {sender} if b.get("remove") else have | {sender})
    await asyncio.to_thread(save_box, env, person, box)
    await _restart(request, box["id"], False)
    return web.json_response({"exclude": box["exclude"], "id": box["id"]})


async def handle_drafts(request: web.Request) -> web.Response:
    """PUT /api/v2/mail/drafts {box, on}: let your agent save reply drafts in that mailbox's Drafts (E3 step 1), or
    no longer. The mail service restarts with it (a few seconds; the agents keep running). ``needs_reconnect``: an
    Outlook mailbox connected read-only, which must be signed in again before drafts can be saved."""
    person = _user(request)["username"]
    env = _env(request)
    b = await _body(request)
    if not isinstance(b.get("on"), bool):
        return _refused(Refused("Say on or off."))
    box = await asyncio.to_thread(_pick, env, person, str(b.get("box") or ""))
    if not box:
        return _refused(Refused("Connect a mailbox first." if not boxes(env, person) else "Which mailbox? Reload the page."), 409)
    box["drafts"] = b["on"]
    await asyncio.to_thread(save_box, env, person, box)
    await _restart(request, box["id"], False)
    logger.info("mail: %s turned reply drafts %s for a mailbox", person, "on" if b["on"] else "off")
    return web.json_response({"id": box["id"], "drafts": mail_host.drafts_on(box), "can_draft": mail_host.may_write(box),
                              "drafts_state": mail_host.drafts_state(box),
                              "needs_reconnect": bool(b["on"]) and not mail_host.may_write(box)})


# ── E3 step 2: your drafts, to check and send yourself ──────────────────────────────────────────────

def _service_drafts(rt, env: Mapping[str, str], person: str, body: dict) -> tuple:
    """One call to the mail service's ``/drafts`` as this person (their own token, made from Logos's key)."""
    token = mail_host.person_token(env, person)
    if not token or rt is None:
        return 503, {"error": "refused", "message": "Logos cannot reach the mail service just now."}
    host = mail_host.MailHost(rt)
    req = urllib.request.Request(f"http://{host.bind_address()}:{mail_host.PORT}/drafts", method="POST",
                                 data=json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.load(e)
        except ValueError:
            return e.code, {"error": "refused", "message": "The mail service did not answer properly."}
    except (OSError, ValueError):
        return 503, {"error": "refused", "message": "The mail service is not answering. Try again in a moment."}


DRAFTS_CACHE_SECONDS = 60
DRAFT_WAITS = ("saved", "failed", "waiting")     # still yours: to send, to try again, or to undo; "sent" is done
# How long a Send waits before it leaves (Settings › Email › Wait before sending; each person's own, the pref
# "mail_send_wait", seconds as a word; the mail service bounds it again). Undo, or Send now, during the wait.
SEND_WAITS = ("0", "10", "30", "60", "300", "600", "1800")
SEND_WAIT_DEFAULT = "300"


def send_wait(prefs: Any) -> int:
    v = str((prefs or {}).get("mail_send_wait") or SEND_WAIT_DEFAULT) if isinstance(prefs, Mapping) else SEND_WAIT_DEFAULT
    return int(v if v in SEND_WAITS else SEND_WAIT_DEFAULT)


def draft_items(drafts: Any, now: float) -> list:
    """Notifications items for the drafts that wait for their person: one each, naming only who the reply is to (the
    sender's name as their email showed it; never an address, the subject or a word of the text). Each opens that
    draft's own sheet in Settings › Email, the one place it can be sent from."""
    from datetime import datetime
    items = []
    for d in drafts if isinstance(drafts, list) else []:
        if not isinstance(d, dict) or d.get("state") not in DRAFT_WAITS or not d.get("key"):
            continue
        if d.get("answered") and d.get("state") in ("saved", "failed"):
            continue                       # 14 Dec: they replied in that conversation since (from their mail app, say)
        try:
            ts = datetime.fromisoformat(str(d.get("saved") or "").replace("Z", "+00:00")).timestamp()
        except ValueError:
            ts = now
        name = " ".join(str(d.get("reply_from") or "").split())[:80]
        to = f" to {name}" if name else ""
        state = d.get("state")
        if state == "failed":              # its own kind: an alert unless the person says otherwise, as a failure is
            items.append({"id": f"maildraft:{d['key']}:failed", "kind": "mail_not_sent", "type": "problem", "ts": now,
                          "agent": str(d.get("agent") or ""), "title": f"Your reply{to} was not sent",
                          "text": (" ".join(str(d.get("why") or "").split())[:200] or "It is still in your Drafts.")
                                  + " Open it to send it or discard it.",
                          "link": "#/settings/email/draft-" + urllib.parse.quote(str(d["key"]), safe="")})
            continue
        waiting = state == "waiting"
        items.append({"id": f"maildraft:{d['key']}", "kind": "mail_draft", "type": "needs", "ts": ts,
                      "agent": str(d.get("agent") or ""),
                      "title": (f"A reply{to} is waiting to be sent" if waiting else f"A reply{to} is ready to send"),
                      "text": ("It leaves shortly. Open it to undo, or to send it now." if waiting else
                               "Read it, change it, then send it or discard it. Only you can send it."),
                      "link": "#/settings/email/draft-" + urllib.parse.quote(str(d["key"]), safe="")})
    return items


async def drafts_notifications(app: Any, runtime: Any, username: str, now: float) -> list:
    """For the Notifications feed (gateway/dashboard_api.py notification_items): this person's waiting drafts, asked
    of the mail service as them, kept a minute. [] when there is no mail service or it does not answer."""
    env = getattr(runtime, "env", None)
    if runtime is None or env is None:
        return []
    cache = app.setdefault("mail_drafts_cache", {})
    hit = cache.get(username)
    if hit and now - hit[0] < DRAFTS_CACHE_SECONDS:
        return [dict(i) for i in hit[1]]
    try:
        if not await asyncio.to_thread(boxes, env, username):       # no mailbox connected: nothing to ask
            status, out = 200, {"drafts": []}
        else:
            status, out = await asyncio.to_thread(_service_drafts, runtime, env, username, {"op": "list"})
    except Exception:
        status, out = 503, {}
    answered = status == 200 and isinstance(out, dict)
    items = draft_items(out.get("drafts"), now) if answered else []
    # 14 Dec: whether these items are the mail service's answer (the phone-alert watch withdraws a draft's alert only then)
    app.setdefault("mail_drafts_answered", {})[username] = answered
    since = app.setdefault("mail_not_sent_since", {}).setdefault(username, {})      # a failure is news from when it is first seen
    for i in items:
        if i["kind"] == "mail_not_sent":
            i["ts"] = since.setdefault(i["id"], now)
    for gone in set(since) - {i["id"] for i in items}:
        since.pop(gone, None)
    cache[username] = (now, items)             # an unanswered service is not asked again for a minute either
    return [dict(i) for i in items]


async def _drafts_call(request: web.Request, op: str, **more: Any) -> web.Response:
    """Always as the signed-in person themselves: there is no way to name anyone else."""
    person = _user(request)["username"]
    status, out = await asyncio.to_thread(_service_drafts, _runtime(request), _env(request), person, {"op": op, **more})
    # A list is fresh news too; a change makes the Notifications' copy stale, and so may opening a draft (14 Dec: one
    # found gone is marked so then).
    if op not in ("inbox", "read", "search", "html", "files", "pictures_always"):
        request.app.setdefault("mail_drafts_cache", {}).pop(person, None)
    if op in ("send", "send_now", "discard", "undo", "edit", "write", "send_retry"):
        logger.info("mail: %s %s a draft (%s)", person, op, status)
    return web.json_response(out, status=status if status in (200, 400, 409, 503) else 502)


async def handle_outbox(request: web.Request) -> web.Response:
    """GET /api/v2/mail/outbox: the drafts your agent saved that wait for you (who to, subject, when)."""
    return await _drafts_call(request, "list")


async def handle_inbox(request: web.Request) -> web.Response:
    """GET /api/v2/mail/inbox: your recent conversations (who, subject, how it starts), whether each may need an
    answer, and the draft that answers it when one waits. The Email page (9 Dec). Yours only: read as you."""
    return await _drafts_call(request, "inbox")


async def handle_message_html(request: web.Request) -> web.Response:
    """GET /api/v2/mail/inbox/{id}/html: one of your own emails as it was designed (its HTML, read from your mailbox
    now and not kept), for the Email page to show in a frame that runs nothing and loads nothing by itself."""
    return await _drafts_call(request, "html", id=request.match_info["id"])


async def handle_pictures_always(request: web.Request) -> web.Response:
    """POST /api/v2/mail/inbox/{id}/pictures {on: bool}: always show the pictures of emails from this email's sender,
    or stop. Kept in Logos only, for you only."""
    b = await _body(request)
    return await _drafts_call(request, "pictures_always", id=request.match_info["id"], on=b.get("on"))


async def handle_message_files(request: web.Request) -> web.Response:
    """GET /api/v2/mail/inbox/{id}/files: the files sent with one of your own emails (name, kind, size)."""
    return await _drafts_call(request, "files", id=request.match_info["id"])


async def handle_message_file(request: web.Request) -> web.Response:
    """GET /api/v2/mail/inbox/{id}/files/{n}: one of them, read from your mailbox now and not kept. Always handed
    over as a download of unnamed kind, so the browser never opens a sender's file as a page of Logos."""
    import base64
    from urllib.parse import quote
    person = _user(request)["username"]
    try:
        n = int(request.match_info["n"])
    except ValueError:
        return web.json_response({"error": "No such file."}, status=400)
    status, out = await asyncio.to_thread(_service_drafts, _runtime(request), _env(request), person,
                                          {"op": "files", "id": request.match_info["id"], "n": n})
    if status != 200 or not isinstance(out, dict) or "data" not in out:
        return web.json_response(out if isinstance(out, dict) else {}, status=status if status in (400, 409, 503) else 502)
    name = str(out.get("name") or "attachment").replace("\r", " ").replace("\n", " ")
    plain = "".join(c if c.isascii() and (c.isalnum() or c in " ._-()") else "_" for c in name) or "attachment"
    return web.Response(body=base64.b64decode(out["data"]), headers={
        "Content-Type": "application/octet-stream", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "sandbox; default-src 'none'", "Cache-Control": "no-store",
        "Content-Disposition": f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(name)}"})


async def handle_needs(request: web.Request) -> web.Response:
    """POST /api/v2/mail/inbox/{id}/needs {needs: bool}: say an email needs no reply (false), or take that back
    (true). Kept in Logos only: nothing in the mailbox changes."""
    b = await _body(request)
    return await _drafts_call(request, "needs", id=request.match_info["id"], needs=b.get("needs"))


async def handle_mark_read(request: web.Request) -> web.Response:
    """POST /api/v2/mail/inbox/{id}/read: mark that conversation read, in your mailbox too (11 Dec). Yours only."""
    return await _drafts_call(request, "mark_read", id=request.match_info["id"])


async def handle_refresh(request: web.Request) -> web.Response:
    """POST /api/v2/mail/refresh: copy your own mailboxes again now (the Email page's Refresh, 11 Dec)."""
    return await _drafts_call(request, "refresh")


async def handle_conversation(request: web.Request) -> web.Response:
    """GET /api/v2/mail/inbox/{id}: one of your conversations, every email of it, and the draft that answers it."""
    return await _drafts_call(request, "read", id=request.match_info["id"])


async def handle_outbox_one(request: web.Request) -> web.Response:
    """GET /api/v2/mail/outbox/{key}: that draft as it is in your Drafts now, with its ``version``."""
    return await _drafts_call(request, "view", key=request.match_info["key"])


async def handle_outbox_edit(request: web.Request) -> web.Response:
    """PUT /api/v2/mail/outbox/{key} {version, subject, text}: change its subject and text."""
    b = await _body(request)
    more = {"to": b.get("to"), "cc": b.get("cc")} if "to" in b else {}       # who it goes to, when the person changed it
    return await _drafts_call(request, "edit", key=request.match_info["key"], version=b.get("version"),
                              subject=b.get("subject"), text=b.get("text"), **more)


async def handle_search(request: web.Request) -> web.Response:
    """GET /api/v2/mail/search?q=: your own search of your mailboxes' copy (received and sent)."""
    return await _drafts_call(request, "search", q=str(request.query.get("q") or "")[:200])


async def handle_write(request: web.Request) -> web.Response:
    """POST /api/v2/mail/outbox {id?, text, subject?, to?, cc?, inbox?, reply_all?}: a draft you write yourself: a
    reply to email ``id``, or a new email. Saved in your Drafts; sending is the same Send as for any draft."""
    b = await _body(request)
    return await _drafts_call(request, "write", **{k: b.get(k) for k in ("id", "text", "subject", "to", "cc", "inbox", "reply_all")})


async def handle_outbox_discard(request: web.Request) -> web.Response:
    """DELETE /api/v2/mail/outbox/{key}: delete it from your Drafts."""
    return await _drafts_call(request, "discard", key=request.match_info["key"])


async def handle_outbox_send(request: web.Request) -> web.Response:
    """POST /api/v2/mail/outbox/{key}/send {version, confirm_outside?}: you pressed Send on the draft you were shown.
    The mail service checks it is still that draft, waits (your own "Wait before sending", read here from your
    login, never from the page; Undo or Send now meanwhile), checks again, then sends it from your mailbox."""
    b = await _body(request)
    try:
        from gateway.dashboard_api import prefs_of
        wait = send_wait(await asyncio.to_thread(prefs_of, str(_user(request).get("id") or "")))
    except Exception:
        wait = int(SEND_WAIT_DEFAULT)
    return await _drafts_call(request, "send", key=request.match_info["key"], version=b.get("version"),
                              confirm_outside=b.get("confirm_outside") is True, wait=wait)


async def handle_send_again(request: web.Request) -> web.Response:
    """POST /api/v2/mail/send-again {inbox}: after the mail provider refused an email sent from Logos, your own say
    that sending from Logos is tried again for that mailbox of yours."""
    b = await _body(request)
    return await _drafts_call(request, "send_retry", inbox=str((b or {}).get("inbox") or ""))


async def handle_outbox_now(request: web.Request) -> web.Response:
    """POST /api/v2/mail/outbox/{key}/now: while it waits: send it now, without the rest of the wait."""
    return await _drafts_call(request, "send_now", key=request.match_info["key"])


async def handle_outbox_check(request: web.Request) -> web.Response:
    """POST /api/v2/mail/outbox/{key}/check: you came back to Logos after opening your mail app at this draft (14 Dec):
    is it still in your Drafts? The mail service looks now; one sent or deleted there stops being a notification here,
    and its phone alert is taken back. ``pending``: still a draft waiting for you."""
    person = _user(request)["username"]
    key = request.match_info["key"]
    status, out = await asyncio.to_thread(_service_drafts, _runtime(request), _env(request), person, {"op": "check", "key": key})
    request.app.setdefault("mail_drafts_cache", {}).pop(person, None)
    if status == 200 and isinstance(out, dict) and not out.get("pending", True):
        from gateway import notify_watch
        try:
            await notify_watch.withdraw(request.app, person, [f"maildraft:{key}", f"maildraft:{key}:failed"])
        except Exception as e:
            logger.info("mail: a draft's phone alert was not taken back (%s)", type(e).__name__)
    return web.json_response(out, status=status if status in (200, 400, 409, 503) else 502)


async def handle_outbox_undo(request: web.Request) -> web.Response:
    """POST /api/v2/mail/outbox/{key}/undo: within the few seconds after Send: do not send it after all."""
    return await _drafts_call(request, "undo", key=request.match_info["key"])


async def handle_open(request: web.Request) -> web.Response:
    """GET /mail/open?box=<id>: the link an agent gives after saving a draft (13 Dec). Sends the signed-in person on to
    that mailbox's mail app for their device (gateway/mail_host.py app_link): the Gmail or Outlook app on a phone, the
    web page elsewhere. Only their own mailboxes: any other id is "not found", the same as one that does not exist."""
    person = _user(request)["username"]
    bid = str(request.query.get("box") or "")
    box = await asyncio.to_thread(mail_host.box_of, _env(request), person, bid) if mail_host.BOX_ID.match(bid) else None
    headers = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
    if not box:
        return web.Response(status=404, text="This mailbox is not one of yours, or it is no longer connected.",
                            headers=headers)
    target = mail_host.app_link(str(box.get("kind") or ""), str(box.get("address") or ""),
                                request.headers.get("User-Agent", ""))
    return web.Response(status=302, headers={**headers, "Location": target})


@rbac.require_admin("outlook_app", who=lambda r: _user(r))
async def handle_outlook_app(request: web.Request) -> web.Response:
    """PUT /api/v2/mail/outlook-app {client_id}: the Logos app registration, once, by whoever manages Logos."""
    b = await _body(request)
    client_id = str(b.get("client_id") or "").strip()
    try:
        if not GUID.match(client_id):
            raise Refused("That is not an Application (client) ID: it looks like 1a2b3c4d-… with 36 characters.")
        await asyncio.to_thread(outlook_start, client_id)      # Microsoft must know it before it is kept
        await asyncio.to_thread(set_outlook_app, _env(request), client_id)
    except Refused as e:
        return _refused(e)
    return web.json_response({"outlook_ready": True})


def register(app: web.Application) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_get("/api/v2/mail", handle_get)
    app.router.add_get("/mail/open", handle_open)
    app.router.add_post("/api/v2/mail/gmail", require_csrf(handle_gmail))
    app.router.add_post("/api/v2/mail/outlook", require_csrf(handle_outlook))
    app.router.add_post("/api/v2/mail/exclude", require_csrf(handle_exclude))
    app.router.add_put("/api/v2/mail/drafts", require_csrf(handle_drafts))
    app.router.add_get("/api/v2/mail/outbox", handle_outbox)
    app.router.add_get("/api/v2/mail/inbox", handle_inbox)
    app.router.add_get("/api/v2/mail/search", handle_search)
    app.router.add_post("/api/v2/mail/outbox", handle_write)
    app.router.add_get("/api/v2/mail/inbox/{id}", handle_conversation)
    app.router.add_get("/api/v2/mail/inbox/{id}/html", handle_message_html)
    app.router.add_get("/api/v2/mail/inbox/{id}/files", handle_message_files)
    app.router.add_get("/api/v2/mail/inbox/{id}/files/{n}", handle_message_file)
    app.router.add_post("/api/v2/mail/inbox/{id}/pictures", require_csrf(handle_pictures_always))
    app.router.add_post("/api/v2/mail/inbox/{id}/needs", require_csrf(handle_needs))
    app.router.add_post("/api/v2/mail/inbox/{id}/read", require_csrf(handle_mark_read))
    app.router.add_post("/api/v2/mail/refresh", require_csrf(handle_refresh))
    app.router.add_get("/api/v2/mail/outbox/{key}", handle_outbox_one)
    app.router.add_put("/api/v2/mail/outbox/{key}", require_csrf(handle_outbox_edit))
    app.router.add_delete("/api/v2/mail/outbox/{key}", require_csrf(handle_outbox_discard))
    app.router.add_post("/api/v2/mail/outbox/{key}/send", require_csrf(handle_outbox_send))
    app.router.add_post("/api/v2/mail/outbox/{key}/undo", require_csrf(handle_outbox_undo))
    app.router.add_post("/api/v2/mail/outbox/{key}/check", require_csrf(handle_outbox_check))
    app.router.add_post("/api/v2/mail/outbox/{key}/now", require_csrf(handle_outbox_now))
    app.router.add_post("/api/v2/mail/send-again", require_csrf(handle_send_again))
    app.router.add_put("/api/v2/mail/outlook-app", require_csrf(handle_outlook_app))
    app.router.add_delete("/api/v2/mail", require_csrf(handle_disconnect))
