"""Run the Logos mail service (story E1): each person's agent reads its own person's email.

A person may connect several mailboxes (F43, 27 Nov 2026), Gmail and Outlook mixed. Settings › Email
or ``scripts/logos-mail connect <person>`` writes one login per mailbox to
``~/.config/logos/mail/<person>/<id>.json`` (folder 0700, files 0600, never in git or a sandbox):

    Outlook.com: {"kind": "outlook", "address": ..., "client_id": ..., "refresh_token": ...}
    Gmail:       {"kind": "gmail", "address": ..., "app_password": ...}

each with its ``id`` (8 hex characters), when it was ``added``, and an optional
"exclude": ["mybank.example", "someone@example.com"] (never copied). Before F43 there was one file
per person, ``<person>.json``; it is moved into the folder the first time it is read, marked
``carried_over`` so the service keeps the mail it had already copied (no reconnecting).

The service (``gateway/mail_service.py``, container ``logos-mail``) gets those files as one
read-only config, keeps its copy of the mail and Microsoft's rotating token in the
``logos-mail-state`` volume, and answers the agents on the Docker bridge (MCP, one token per agent).
A login may also carry ``drafts: true`` (E3 step 1: the person's "Let <agent> save drafts here" switch) and,
for Outlook, the ``scope`` Microsoft granted (Mail.ReadWrite: drafts can be saved; :func:`may_write`).
An agent definition opts in with ``mail: {enabled: true, person: alex}``. The household agent never reads
email: ``uses_mail`` is false for it whatever its definition says, the service is given no token for it (and
refuses one marked household), and ``scripts/logos-agent up`` stops with an error if a ``mail:`` is added to it.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

CONTAINER = "logos-mail"
VOLUME = "logos-mail"                 # config.json, read only in the container
STATE = "logos-mail-state"            # the mail copy and Microsoft's token
NETWORK = "logos-mail"                # its own bridge: it needs the internet (Microsoft, Google)
IMAGE = "python@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89"  # 3.12-alpine
SERVICE_FILE = Path(__file__).with_name("mail_service.py")
PORT = 8099
TOKEN_ENV = "LOGOS_MAIL_TOKEN"
URL_ENV = "LOGOS_MAIL_URL"


class MailError(Exception):
    pass


def is_household(agent: Mapping[str, Any]) -> bool:
    """The household's agent (Home): shared by everyone in the household, so it never reads anyone's email."""
    return agent.get("role") == "household"


def uses_mail(agent: Mapping[str, Any]) -> bool:
    mail = agent.get("mail") or {}
    return bool(mail.get("enabled")) and bool(mail.get("person")) and not is_household(agent)


def refuse_household(name: str, agent: Mapping[str, Any]) -> None:
    """ValueError when the household agent's definition (or its settings) switches email on."""
    if is_household(agent) and (agent.get("mail") or {}).get("enabled"):
        raise ValueError(f"{name}: the household agent never reads email (it is shared by everyone in the "
                         "household). Remove the mail section from its definition; a person's email goes to "
                         "that person's own agent (docs/mail.md).")


def person_of(agent: Mapping[str, Any]) -> str:
    return str((agent.get("mail") or {}).get("person") or "")


def config_dir(env: Mapping[str, str]) -> Path:
    base = env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME", str(Path.home())), ".config")
    return Path(base) / "logos" / "mail"


BOX_ID = re.compile(r"^[0-9a-f]{8}$")
PERSON = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")


def _person_dir(env: Mapping[str, str], person: str) -> Path:
    if not PERSON.match(person or ""):
        raise MailError("bad person name")
    return config_dir(env) / person


def _write(path: Path, box: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(box, indent=1))
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _stamp(t: float) -> str:
    """When a mailbox was added: they are listed in that order (to the microsecond, so two added in the
    same second keep their order)."""
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + f".{int(t * 1e6) % 1000000:06d}Z"


def _new_id(env: Mapping[str, str]) -> str:
    taken = {p.stem for p in config_dir(env).glob("*/*.json")} if config_dir(env).exists() else set()
    while True:
        bid = secrets.token_hex(4)
        if bid not in taken:
            return bid


def migrate(env: Mapping[str, str], person: str) -> Optional[str]:
    """F43: the one mailbox file a person had before (``<person>.json``) moves into their folder as it
    is, marked ``carried_over``: the service then keeps the mail it already copied and Microsoft's
    rotated token. The id it was given, or None when there was nothing to move."""
    old = config_dir(env) / f"{person}.json"
    try:
        box = json.loads(old.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(box, dict):
        return None
    bid = _new_id(env)
    box.update(id=bid, carried_over=True)
    box.setdefault("added", _stamp(old.stat().st_mtime))
    _write(_person_dir(env, person) / f"{bid}.json", box)
    old.unlink()
    return bid


def boxes_of(env: Mapping[str, str], person: str) -> List[dict]:
    """A person's mailboxes, oldest first, each with its ``id`` (an old single file is moved first)."""
    if not PERSON.match(person or ""):
        return []
    migrate(env, person)
    out = []
    d = config_dir(env) / person
    for path in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            box = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(box, dict) and BOX_ID.match(path.stem):
            box["id"] = path.stem
            out.append(box)
    return sorted(out, key=lambda b: (str(b.get("added") or ""), b["id"]))


def box_of(env: Mapping[str, str], person: str, box_id: str) -> Optional[dict]:
    return next((b for b in boxes_of(env, person) if b["id"] == box_id), None)


# ── the mail app (13 Dec) ─────────────────────────────────────────────────────────────────────

# Where a person's draft is, in their own mail app: the same rules as gateway/ui/mail-outbox.js mailAppHref. On an
# Android phone an intent for the app (Chrome opens the web page when the app is not installed: browser_fallback_url),
# on an iPhone the app's own scheme, anywhere else the web page. On Android Gmail's app opens at Drafts, in the account it
# is on; elsewhere an app opens at its inbox. None can be told which account. The agent's chat link is GET /mail/open?box=<id> (gateway/mail_connect.py), which
# answers with this, so the address never appears in a chat.
def _web(kind: str, address: str) -> str:
    from urllib.parse import quote
    if kind == "outlook":
        return "https://outlook.live.com/mail/0/drafts"
    return "https://mail.google.com/mail/?authuser=" + quote(address or "", safe="") + "#drafts"


_ANDROID = {"outlook": "intent://emails#Intent;scheme=ms-outlook;package=com.microsoft.office.outlook;"
                       "S.browser_fallback_url={web};end",
            # Gmail's app takes no mail.google.com link from a browser (that one fell back to the web page, which
            # then offered the app: two taps). It takes its own label link from one: gmail://label/^r is Drafts,
            # in the account the app is on (a form with the account in it opens the inbox).
            "gmail": "intent://label/%5Er#Intent;scheme=gmail;package=com.google.android.gm;"
                     "S.browser_fallback_url={web};end"}
_IOS = {"outlook": "ms-outlook://emails", "gmail": "googlegmail://"}
APP_NAME = {"outlook": "Outlook", "gmail": "Gmail"}


def app_link(kind: str, address: str, user_agent: str) -> str:
    """The address that opens ``kind``'s mail app (or its web page) on the device that sent ``user_agent``."""
    from urllib.parse import quote
    kind = kind if kind in _IOS else "gmail"
    web = _web(kind, address)
    ua = user_agent or ""
    if "Android" in ua:
        return _ANDROID[kind].format(web=quote(web, safe=""))
    if re.search(r"iPhone|iPad|iPod", ua):
        return _IOS[kind]
    return web


def same_mailbox(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    return (a.get("kind") == b.get("kind") and bool(a.get("address"))
            and str(a.get("address")).lower() == str(b.get("address") or "").lower())


def save_box(env: Mapping[str, str], person: str, box: dict) -> dict:
    """Keep a login. With an ``id``, that mailbox is rewritten; without one, connecting a mailbox that
    is already there (same kind and address) replaces its login and keeps its id, private senders
    and copied mail; anything else is a new mailbox. The saved box, with its id."""
    box = dict(box)
    have = boxes_of(env, person)
    old = next((b for b in have if b["id"] == box.get("id")), None) if box.get("id") else \
        next((b for b in have if same_mailbox(b, box)), None)
    if box.get("id") and not old:
        raise MailError("no such mailbox")
    if old:
        for keep in ("exclude", "added", "carried_over", "drafts"):
            if keep in old and keep not in box:
                box[keep] = old[keep]
        box["id"] = old["id"]
    else:
        box["id"] = _new_id(env)
        box.setdefault("added", _stamp(time.time()))
    _write(_person_dir(env, person) / f"{box['id']}.json", box)
    return box


def remove_box(env: Mapping[str, str], person: str, box_id: str) -> bool:
    if not BOX_ID.match(box_id or ""):
        return False
    migrate(env, person)
    try:
        (_person_dir(env, person) / f"{box_id}.json").unlink()
        return True
    except FileNotFoundError:
        return False


def usable(box: Mapping[str, Any]) -> bool:
    if box.get("kind") == "outlook":
        return bool(box.get("client_id") and box.get("refresh_token"))
    if box.get("kind") == "gmail":
        return bool(box.get("address") and box.get("app_password"))
    return False


def may_write(box: Mapping[str, Any]) -> bool:
    """Whether a mailbox's login can save a draft (E3 step 1): Gmail's app password always can (IMAP APPEND); an
    Outlook sign-in only when Microsoft granted Mail.ReadWrite (``scope``, kept by sign-ins made from 4 Dec 2026).
    The same rule as gateway/mail_service.py ``may_write``, which is what enforces it."""
    if box.get("kind") == "gmail":
        return True
    return box.get("kind") == "outlook" and "mail.readwrite" in str(box.get("scope") or "").lower()


def may_send(box: Mapping[str, Any]) -> bool:
    """Whether a mailbox's login can send what its person sends from Logos (E3 step 2): Gmail's app password can
    (SMTP); an Outlook sign-in only when Microsoft granted Mail.Send ("Reconnect to allow sending"). The same rule
    as gateway/mail_service.py ``may_send``, which is what enforces it. Never an agent: only the person's Send."""
    if box.get("kind") == "gmail":
        return True
    return box.get("kind") == "outlook" and "mail.send" in str(box.get("scope") or "").lower()


def person_token(env: Mapping[str, str], person: str) -> str:
    """The token Logos's own screens use at the mail service for one signed-in person's drafts (E3 step 2: open,
    change, discard, Send). Made from Logos's own key, which never enters a sandbox, so no agent can work it out,
    and the service refuses every agent token there. "" when there is no key (then nothing can be sent)."""
    import hmac
    try:
        from gateway import alert_text
        return hmac.new(alert_text.key(env), f"mail-person:{person}".encode(), hashlib.sha256).hexdigest()
    except (RuntimeError, OSError):
        return ""


def people_tokens(env: Mapping[str, str], boxes: Mapping[str, dict]) -> Dict[str, str]:
    """``people`` of the service's config: each person with a connected mailbox -> their :func:`person_token`."""
    out = {}
    for person in sorted({str(b.get("person") or "") for b in boxes.values()}):
        token = person_token(env, person) if person else ""
        if token:
            out[person] = token
    return out


def drafts_on(box: Mapping[str, Any]) -> bool:
    """The person's switch "Let <agent> save drafts here". On unless they turned it off (13 Dec: every email an agent
    writes is saved in Drafts straight away). Only ``PUT /api/v2/mail/drafts`` writes ``drafts``, so a login file
    without it is one whose person never touched the switch: on; ``false`` is their own off, and stays off."""
    return box.get("drafts") is not False


def drafts_state(box: Mapping[str, Any]) -> str:
    """``on`` (the person's switch is on and the login may), ``reconnect`` (on, but connected read-only) or ``off``."""
    if not drafts_on(box):
        return "off"
    return "on" if may_write(box) else "reconnect"


def mailboxes(env: Mapping[str, str], people) -> Dict[str, dict]:
    """The connected mailboxes of these people, by mailbox id, each with its ``person``."""
    out = {}
    for person in sorted(set(people)):
        for box in boxes_of(env, person):
            if usable(box):
                out[box["id"]] = {**box, "person": person}
    return out


def service_config(agents: Mapping[str, Mapping[str, Any]], tokens: Mapping[str, str],
                   boxes: Mapping[str, dict], levels: Optional[Mapping[str, Mapping[str, str]]] = None) -> dict:
    """``levels``: the household permissions tables' overrides (gateway/permission_table.py); an agent whose
    ``email.draft`` is lowered there gets it as ``drafts`` (``suggest`` or ``none``), and the service refuses its drafts.
    One whose ``email.read`` is at No access gets ``read: none`` (every tool refused; its drafts and calendar events from email
    go with it), and one whose ``calendar.from_email`` is at No access gets ``calendar: none`` (``mail_for_calendar``
    gives it nothing). With nothing lowered the config is byte for byte what it was (pinned by a unit test)."""
    out = {"agents": {}, "mailboxes": dict(sorted(boxes.items()))}
    for n, a in sorted(agents.items()):
        if not uses_mail(a):                                                        # never the household agent
            continue
        out["agents"][n] = {"token": tokens[n], "person": person_of(a), "role": a.get("role") or "person"}
        cells = (levels or {}).get(n) or {}
        lowered = cells.get("email.draft")
        if lowered in ("none", "suggest"):
            out["agents"][n]["drafts"] = lowered
        if cells.get("email.read") == "none":             # nothing read: nothing drafted, no dates taken from it
            out["agents"][n].update(read="none", drafts="none", calendar="none")
        elif cells.get("calendar.from_email") == "none":
            out["agents"][n]["calendar"] = "none"
    return out


def draft_levels(env: Mapping[str, str]) -> Dict[str, Dict[str, str]]:
    """The permissions tables' overrides, for the mail service (none when they cannot be read)."""
    try:
        from gateway import permission_table
        return permission_table.overrides(env)
    except Exception:
        return {}


class MailHost:
    """``runtime`` is an :class:`~gateway.agent_runtime.AgentRuntime`."""

    def __init__(self, runtime: Any):
        self.rt = runtime

    def bind_address(self) -> str:
        out = self.rt.run(["docker", "network", "inspect", "bridge", "-f",
                           "{{(index .IPAM.Config 0).Gateway}}"], check=False).strip()
        return out or "172.17.0.1"

    def url(self) -> str:
        return f"http://{self.bind_address()}:{PORT}/mcp"

    def agents(self) -> Dict[str, dict]:
        return {n: a for n in self.rt.defined() for a in [self.rt.load(n)] if uses_mail(a)}

    def token_for(self, name: str) -> str:
        if hasattr(self.rt, "secret"):           # E7: the host store first (gateway/agent_secrets.py)
            return self.rt.secret(name, TOKEN_ENV)
        for line in self.rt.get(f"logos-home-{name}", ".env").splitlines():
            if line.startswith(TOKEN_ENV + "="):
                return line.split("=", 1)[1].strip()
        return ""

    def _label(self) -> str:
        return self.rt.run(["docker", "inspect", CONTAINER, "-f", '{{index .Config.Labels "logos.mail.stamp"}}'],
                           check=False).strip()

    def running(self) -> bool:
        return CONTAINER in self.rt.run(["docker", "ps", "--filter", f"name=^{CONTAINER}$", "--format", "{{.Names}}"],
                                        check=False).split()

    def up(self) -> bool:
        """Start or update the service. True when it was (re)started; False when nothing is connected."""
        agents = self.agents()
        tokens = {n: self.token_for(n) for n in agents}
        agents = {n: a for n, a in agents.items() if tokens[n]}       # joins on its first `up`
        boxes = mailboxes(self.rt.env, [person_of(a) for a in agents.values()])
        if not agents or not boxes:
            # Nothing (left) to read: the last mailbox was disconnected (F40), so stop the service too.
            if self.running():
                self.down()
            return False
        settings = service_config(agents, tokens, boxes, draft_levels(self.rt.env))
        people = people_tokens(self.rt.env, boxes)           # E3 step 2: Logos's own screens, one token a person
        if people:
            settings["people"] = people
        config = json.dumps(settings, indent=1, sort_keys=True, ensure_ascii=False)
        stamp = hashlib.sha256((config + SERVICE_FILE.read_text() + IMAGE).encode()).hexdigest()[:16]
        if self.running() and self._label() == stamp:
            return False
        for vol in (VOLUME, STATE):
            if self.rt.runner.run(["docker", "volume", "inspect", vol]).returncode != 0:
                self.rt.run(["docker", "volume", "create", vol])
        self.rt.run(["docker", "run", "--rm", "-i", "--network", "none", "-v", f"{VOLUME}:/v", "-v", f"{STATE}:/s",
                     "alpine:3", "sh", "-c",
                     "cat > /v/config.json && chown -R 1000:1000 /v /s && chmod 0600 /v/config.json && chmod 0700 /s"],
                     input=config)
        if NETWORK not in self.rt.run(["docker", "network", "ls", "--format", "{{.Name}}"], check=False).split():
            self.rt.run(["docker", "network", "create", NETWORK])
        self.rt.run(["docker", "rm", "-f", CONTAINER], check=False)
        self.rt.run(["docker", "run", "-d", "--name", CONTAINER, "--restart", "unless-stopped",
                     "--label", f"logos.mail.stamp={stamp}", "--network", NETWORK, "--user", "1000:1000",
                     "--memory", "256m", "--read-only", "--tmpfs", "/tmp", "--cap-drop", "ALL",
                     "-p", f"{self.bind_address()}:{PORT}:{PORT}",
                     "-v", f"{VOLUME}:/data:ro", "-v", f"{STATE}:/state",
                     "-v", f"{SERVICE_FILE}:/app/mail_service.py:ro",
                     "-e", "MAIL_CONFIG=/data/config.json", "-e", "MAIL_STATE=/state", "-e", f"MAIL_PORT={PORT}",
                     "--entrypoint", "python3", IMAGE, "/app/mail_service.py"])
        for _ in range(30):
            try:
                self.rt.runner.http(f"http://{self.bind_address()}:{PORT}/health", timeout=3)
                return True
            except Exception:
                self.rt.runner.sleep(1)
        raise TimeoutError("the mail service did not start; see: docker logs " + CONTAINER)

    def forget_token(self, box_id: str) -> None:
        """After a fresh sign-in: drop the rotated token so the new one from the config is used."""
        if not BOX_ID.match(box_id or ""):
            raise MailError("bad mailbox id")
        self.rt.run(["docker", "run", "--rm", "--network", "none", "-v", f"{STATE}:/s", "alpine:3", "sh", "-c",
                     f"rm -f /s/outlook-{box_id}.token"], check=False)

    def down(self) -> None:
        self.rt.run(["docker", "rm", "-f", CONTAINER], check=False)
