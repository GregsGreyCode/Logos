"""Run the household's own Matrix server and give agents accounts on it.

Matrix is the way to talk to agents: the server runs here, the phones
reach it only over Tailscale, it never federates with other servers, and hermes's Matrix
adapter speaks end-to-end encrypted. People chat in Logos (any Matrix app can also connect).

The server is Continuwuity (one container, embedded database) in the ``logos-matrix``
container and volume. It listens on localhost (for ``tailscale serve``, which gives it its
HTTPS address on the tailnet) and on the Docker bridge (for agent sandboxes). The LAN
cannot reach it.

Settings live in ``~/.config/logos/matrix.env`` (never in the repo)::

    MATRIX_SERVER_NAME=example.org          # permanent: part of every Matrix ID
    MATRIX_CLIENT_URL=https://<device>.<tailnet>.ts.net  # where Element reaches it (tailscale serve)
    MATRIX_REGISTRATION_TOKEN=...               # people sign up in Element with this
    MATRIX_ADMIN_PASSWORD=...                   # @logos-admin, the server's first account

The server name never has to resolve: with federation off, nothing looks it up. People type
the client URL into Element; the server's /.well-known answers with that same URL.

An agent with ``matrix: {enabled: true}`` gets its own account (``@<name>-agent``) on its
first ``up``. The login is kept in the agent's home volume.
"""

from __future__ import annotations

import hashlib
import json
import time
import os
import re
import secrets
import urllib.error
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

CONTAINER = "logos-matrix"
VOLUME = "logos-matrix"
#: Continuwuity v26.9.4, pinned by digest.
IMAGE = "ghcr.io/continuwuity/continuwuity@sha256:5f21a556290df5b6eda30c7d695288f5c4b06f9529a64e2cae040297287496c3"
PORT = 6167
ADMIN = "logos-admin"


def uses_matrix(agent: Mapping[str, Any]) -> bool:
    return bool((agent.get("matrix") or {}).get("enabled"))


def settings_file(env: Mapping[str, str]) -> Path:
    if env.get("LOGOS_MATRIX_ENV"):
        return Path(env["LOGOS_MATRIX_ENV"])
    base = env.get("XDG_CONFIG_HOME") or str(Path(env.get("HOME") or os.path.expanduser("~")) / ".config")
    return Path(base) / "logos" / "matrix.env"


def parse_env(text: str) -> Dict[str, str]:
    return dict(l.split("=", 1) for l in (text or "").splitlines() if "=" in l and not l.startswith("#"))


# continuwuity's default denylist with 172.16.0.0/12 split so that 172.17.0.0/16 (the Docker bridge,
# where the dashboard listens) is left out.
IP_DENYLIST = ["127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/16", "172.18.0.0/15", "172.20.0.0/14", "172.24.0.0/13",
               "192.168.0.0/16", "100.64.0.0/10", "192.0.0.0/24", "169.254.0.0/16", "192.88.99.0/24", "198.18.0.0/15",
               "192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "224.0.0.0/4", "::1/128", "fe80::/10", "fc00::/7",
               "2001:db8::/32", "ff00::/8", "fec0::/10"]


def server_env(settings: Mapping[str, str]) -> Dict[str, str]:
    """The container's environment: a private, invite-by-token server with no federation."""
    name = settings["MATRIX_SERVER_NAME"]
    return {
        "CONDUWUIT_SERVER_NAME": name,
        "CONDUWUIT_DATABASE_PATH": "/var/lib/conduwuit",
        "CONDUWUIT_ADDRESS": '["0.0.0.0"]',
        "CONDUWUIT_PORT": str(PORT),
        "CONDUWUIT_ALLOW_FEDERATION": "false",
        "CONDUWUIT_TRUSTED_SERVERS": "[]",
        "CONDUWUIT_ALLOW_REGISTRATION": "true",
        "CONDUWUIT_REGISTRATION_TOKEN": settings["MATRIX_REGISTRATION_TOKEN"],
        "CONDUWUIT_ALLOW_ENCRYPTION": "true",
        "CONDUWUIT_ALLOW_PUBLIC_ROOM_DIRECTORY_OVER_FEDERATION": "false",
        "CONDUWUIT_URL_PREVIEW_DOMAIN_CONTAINS_ALLOWLIST": "[]",     # no link previews: nothing fetched
        "CONDUWUIT_WELL_KNOWN__CLIENT": settings.get("MATRIX_CLIENT_URL") or f"https://{name}",
        "CONDUWUIT_NEW_USER_DISPLAYNAME_SUFFIX": "",                  # no emoji added to new accounts' names
        "CONDUWUIT_ALLOW_ANNOUNCEMENTS_CHECK": "false",               # no periodic call to continuwuity.org
        # Outgoing requests may not go to private addresses, as by default, except the Docker bridge:
        # the dashboard there is the push gateway for Logos's phone notifications (F37). With
        # federation off, push is the only thing the server sends anywhere.
        "CONDUWUIT_IP_RANGE_DENYLIST": json.dumps(IP_DENYLIST),
    }


def agent_display_name(agent: Mapping[str, Any]) -> str:
    """What the agent is called in Element: ``matrix.display_name``, else its name with a robot."""
    mx = agent.get("matrix") or {}
    if mx.get("display_name"):
        return str(mx["display_name"])
    return f"{agent.get('display_name') or agent.get('name')} \U0001F916"


def first_user_token(logs: str) -> str:
    """The one-time token a fresh server prints for creating its first (admin) account."""
    import re
    clean = re.sub(r"\x1b\[[0-9;]*m", "", logs or "")
    m = re.search(r"using the registration token\W+(\w+)", clean)
    return m.group(1) if m else ""


class MatrixError(Exception):
    pass


class AdminMissing(MatrixError):
    """The server runs, but @logos-admin (only needed for a password reset or removing someone) could not be made."""


#: How long a fresh server is given to print its first-user token (seconds, one read each).
FIRST_TOKEN_TRIES = 15


class MatrixHost:
    """``runtime`` is an :class:`~gateway.agent_runtime.AgentRuntime`."""

    def __init__(self, runtime: Any):
        self.rt = runtime
        self.admin = ""          # what the last up() found of @logos-admin: "made", "there" or ""

    # ── facts ────────────────────────────────────────────────────────────

    def bind_address(self) -> str:
        out = self.rt.run(["docker", "network", "inspect", "bridge", "-f",
                           "{{(index .IPAM.Config 0).Gateway}}"], check=False).strip()
        return out or "172.17.0.1"

    def url(self) -> str:
        """Where agents (and Logos) reach the server: the Docker bridge, plain HTTP."""
        return f"http://{self.bind_address()}:{PORT}"

    def settings(self) -> Dict[str, str]:
        path = settings_file(self.rt.env)
        if not path.exists():
            raise MatrixError(f"{path} is missing: chat is not set up yet (see docs/matrix.md)")
        found = parse_env(path.read_text())
        for key in ("MATRIX_SERVER_NAME", "MATRIX_REGISTRATION_TOKEN"):
            if not found.get(key):
                raise MatrixError(f"{key} is not set in {path} (see gateway/matrix_host.py)")
        return found

    def running(self) -> bool:
        out = self.rt.run(["docker", "ps", "--filter", f"name=^{CONTAINER}$", "--format", "{{.Names}}"],
                          check=False)
        return CONTAINER in out.split()

    def _label(self) -> str:
        return self.rt.run(["docker", "inspect", CONTAINER, "-f",
                            '{{index .Config.Labels "logos.matrix.stamp"}}'], check=False).strip()

    # ── lifecycle ────────────────────────────────────────────────────────

    def up(self) -> bool:
        """Start (or restart, when its settings changed) the server. True when (re)started. Either way @logos-admin
        is made when it does not exist yet (13 Dec: a first start that missed the first-user token left the server
        running without it, and every later ``up`` returned before looking); :class:`AdminMissing` when it cannot be."""
        env = server_env(self.settings())
        stamp = hashlib.sha256((json.dumps(env, sort_keys=True) + IMAGE).encode()).hexdigest()[:16]
        if self.running() and self._label() == stamp:
            self.admin = self.ensure_admin(tries=1)
            return False
        if self.rt.runner.run(["docker", "volume", "inspect", VOLUME]).returncode != 0:
            self.rt.run(["docker", "volume", "create", VOLUME])
        self.rt.run(["docker", "rm", "-f", CONTAINER], check=False)
        cmd = ["docker", "run", "-d", "--name", CONTAINER, "--restart", "unless-stopped",
               "--label", f"logos.matrix.stamp={stamp}",
               "-p", f"127.0.0.1:{PORT}:{PORT}", "-p", f"{self.bind_address()}:{PORT}:{PORT}",
               "-v", f"{VOLUME}:/var/lib/conduwuit"]
        for k, v in sorted(env.items()):
            cmd += ["-e", f"{k}={v}"]
        self.rt.run(cmd + [IMAGE])
        self.wait()
        self.admin = self.ensure_admin()
        return True

    def wait(self, tries: int = 30) -> None:
        for _ in range(tries):
            try:
                self.rt.runner.http(f"http://127.0.0.1:{PORT}/_matrix/client/versions", timeout=3)
                return
            except OSError:
                self.rt.runner.sleep(1)
        raise TimeoutError("the Matrix server did not answer")

    # ── accounts ─────────────────────────────────────────────────────────

    def _call(self, path: str, body: Optional[dict] = None, token: str = "", method: str = "") -> dict:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = json.dumps(body).encode() if body is not None else None
        try:
            extra = {"method": method} if method else {}
            raw = self.rt.runner.http(f"http://127.0.0.1:{PORT}{path}", data=data, headers=headers, timeout=15,
                                      **extra)
        except urllib.error.HTTPError as e:
            raw = e.read()
        return json.loads(raw or b"{}")

    def user_id(self, localpart: str) -> str:
        return f"@{localpart}:{self.settings()['MATRIX_SERVER_NAME']}"

    def register(self, localpart: str, password: str, token: str = "") -> dict:
        """Create an account with the registration token. Returns the login (access token,
        device id) or raises MatrixError."""
        token = token or self.settings()["MATRIX_REGISTRATION_TOKEN"]
        first = self._call("/_matrix/client/v3/register", {"username": localpart, "password": password})
        if "access_token" in first:
            return first
        done = self._call("/_matrix/client/v3/register", {
            "username": localpart, "password": password,
            "initial_device_display_name": "Logos agent",
            "auth": {"type": "m.login.registration_token", "token": token, "session": first.get("session")}})
        if "access_token" not in done:
            raise MatrixError(f"could not create @{localpart}: {done.get('error') or done}")
        return done

    def ensure_admin(self, tries: int = FIRST_TOKEN_TRIES) -> str:
        """Make @logos-admin the server's first account (its admin), when it does not exist. Returns "made", "there"
        (it signed in) or "" (no MATRIX_ADMIN_PASSWORD set), for ``scripts/logos-matrix up`` to say which.

        A new Continuwuity server prints a one-time token for that first sign-up in its log, a moment after it
        starts answering (13 Dec: read at once, the log did not have it yet): its log is read up to ``tries``
        times, a second apart."""
        password = self.settings().get("MATRIX_ADMIN_PASSWORD")
        if not password:
            return ""
        login = self._call("/_matrix/client/v3/login", {
            "type": "m.login.password", "identifier": {"type": "m.id.user", "user": ADMIN},
            "password": password})
        if "access_token" in login:
            self._call("/_matrix/client/v3/logout", {}, token=login["access_token"])
            return "there"
        first = ""
        for n in range(max(1, tries)):
            if n:
                self.rt.runner.sleep(1)
            p = self.rt.runner.run(["docker", "logs", CONTAINER])
            first = first_user_token((p.stdout or "") + (p.stderr or ""))
            if first:
                break
        if not first:
            raise AdminMissing(f"@{ADMIN} cannot sign in and the server offers no first-user token "
                               f"(docs/matrix.md, \"The admin account\")")
        try:
            self.register(ADMIN, password, token=first)
        except MatrixError as e:
            raise AdminMissing(str(e))
        return "made"

    def admin_command(self, command: str, sleep=time.sleep) -> str:
        """Run one of Continuwuity's own admin commands as @logos-admin in the server's admin room and return
        its answer. The command and the answer are redacted straight after, so nothing it carried (a new
        password) stays in that room's history."""
        st = self.settings()
        server = st["MATRIX_SERVER_NAME"]
        admin_pw = st.get("MATRIX_ADMIN_PASSWORD")
        if not admin_pw:
            raise MatrixError("MATRIX_ADMIN_PASSWORD is not set, so Logos cannot act as the server's admin")
        login = self._call("/_matrix/client/v3/login", {"type": "m.login.password",
                                                        "identifier": {"type": "m.id.user", "user": ADMIN}, "password": admin_pw})
        token = login.get("access_token")
        if not token:
            raise MatrixError(f"@{ADMIN} could not sign in: {login.get('error') or login}")
        answer = ""
        try:
            alias = urllib.parse.quote(f"#admins:{server}")
            room = self._call(f"/_matrix/client/v3/directory/room/{alias}", token=token).get("room_id")
            if not room:
                raise MatrixError("the server's admin room (#admins) was not found")
            rid = urllib.parse.quote(room)
            sent = self._call(f"/_matrix/client/v3/rooms/{rid}/send/m.room.message/logos-cmd-{secrets.token_hex(6)}",
                              {"msgtype": "m.text", "body": command}, token=token, method="PUT")
            answer_ids = []
            for _ in range(60):                                  # up to 30 s: a busy server answers late
                sleep(0.5)
                # Newest first: only what came after our command (before it in this list) is its answer;
                # an older message from the server (an earlier command, a notice) is never taken for it.
                for ev in self._call(f"/_matrix/client/v3/rooms/{rid}/messages?dir=b&limit=20", token=token).get("chunk", []):
                    if ev.get("event_id") == sent.get("event_id"):
                        break
                    if ev.get("sender") != login.get("user_id") and ev.get("type") == "m.room.message":
                        answer = (ev.get("content") or {}).get("body", "")
                        answer_ids.append(ev.get("event_id"))
                if answer_ids:
                    break
            for eid in [sent.get("event_id"), *answer_ids]:      # nothing it carried stays in the room
                if eid:
                    self._call(f"/_matrix/client/v3/rooms/{rid}/redact/{urllib.parse.quote(eid)}/logos-redact-{secrets.token_hex(6)}",
                               {"reason": "admin command"}, token=token, method="PUT")
        finally:
            self._call("/_matrix/client/v3/logout", {}, token=token)
        return answer

    def reset_password(self, localpart: str, sleep=time.sleep) -> str:
        """Give someone a new Matrix password (they forgot theirs) and return it. Their other sign-ins stay
        signed in (no --logout) and their encryption is untouched; the recovery key is separate.

        Done as @logos-admin with Continuwuity's own admin command (:meth:`admin_command`); the new
        password is proven by signing in with it once."""
        if not re.fullmatch(r"[a-z0-9._=-]{1,64}", localpart or ""):
            raise MatrixError("give the part before the colon, e.g. sam")
        if localpart == ADMIN:
            raise MatrixError(f"@{ADMIN}'s own password lives in the settings file, not here")
        password = secrets.token_urlsafe(15)
        answer = self.admin_command(f"!admin users reset-password {localpart} {password}", sleep=sleep)
        check = self._call("/_matrix/client/v3/login", {"type": "m.login.password",
                                                        "identifier": {"type": "m.id.user", "user": localpart}, "password": password,
                                                        "initial_device_display_name": "Logos password check"})
        if "access_token" not in check:
            raise MatrixError(f"the reset did not take: {answer.splitlines()[0] if answer else check.get('error') or check}")
        self._call("/_matrix/client/v3/logout", {}, token=check["access_token"])
        return password

    # ── people added from the dashboard (F38) ────────────────────────────

    def available(self, localpart: str) -> bool:
        """True when no account has this name yet."""
        out = self._call(f"/_matrix/client/v3/register/available?username={urllib.parse.quote(localpart)}")
        return out.get("available") is True

    def login(self, localpart: str, password: str, device: str = "Logos") -> dict:
        out = self._call("/_matrix/client/v3/login", {"type": "m.login.password",
                                                      "identifier": {"type": "m.id.user", "user": localpart},
                                                      "password": password, "initial_device_display_name": device})
        if "access_token" not in out:
            raise MatrixError(f"@{localpart} could not sign in: {out.get('error') or out.get('errcode') or 'refused'}")
        return out

    def relogin(self, user_id: str, password: str, device_id: str) -> str:
        """A new access token for an agent's existing device (E7 rotation, docs/secrets.md). Signing in
        with the same ``device_id`` keeps the device and its encryption keys, and the server ends
        that device's old token. Returns the new token or raises MatrixError."""
        if not (user_id and password and device_id):
            raise MatrixError("no stored Matrix password or device for this agent")
        out = self._call("/_matrix/client/v3/login", {"type": "m.login.password",
                                                      "identifier": {"type": "m.id.user", "user": user_id},
                                                      "password": password, "device_id": device_id})
        if "access_token" not in out:
            raise MatrixError(f"{user_id} could not sign in: {out.get('error') or out.get('errcode') or 'refused'}")
        if out.get("device_id") and out["device_id"] != device_id:
            raise MatrixError(f"{user_id}: the server gave a new device ({out['device_id']}), not {device_id}")
        return out["access_token"]

    def logout(self, token: str) -> None:
        self._call("/_matrix/client/v3/logout", {}, token=token)

    def register_person(self, localpart: str, password: str, display_name: str = "") -> str:
        """A person's own account, with the password they chose. Signs the new session out again (they sign
        in to the Logos chat themselves). Returns their Matrix ID; refuses a taken name."""
        if not re.fullmatch(r"[a-z][a-z0-9-]{1,30}", localpart or "") or localpart.endswith("-agent") or localpart == ADMIN:
            raise MatrixError(f"{localpart!r} cannot be a person's chat name")
        if not self.available(localpart):
            raise MatrixError(f"@{localpart} already exists on the chat server; it was left as it is")
        login = self.register(localpart, password)
        try:
            if display_name:
                self._call(f"/_matrix/client/v3/profile/{urllib.parse.quote(login['user_id'])}/displayname",
                           {"displayname": display_name}, token=login["access_token"], method="PUT")
        finally:
            self.logout(login["access_token"])
        return str(login["user_id"])

    def direct_room(self, token: str, creator: str, invitee: str) -> str:
        """An encrypted direct chat made by ``creator`` (an agent, with its own token) with ``invitee``
        invited, marked as direct for the creator. Returns the room id."""
        room = self._call("/_matrix/client/v3/createRoom", {
            "preset": "trusted_private_chat", "is_direct": True, "invite": [invitee],
            "initial_state": [{"type": "m.room.encryption", "state_key": "",
                               "content": {"algorithm": "m.megolm.v1.aes-sha2"}}]}, token=token)
        rid = room.get("room_id")
        if not rid:
            raise MatrixError(f"could not make the chat: {room.get('error') or room}")
        path = f"/_matrix/client/v3/user/{urllib.parse.quote(creator)}/account_data/m.direct"
        direct = self._call(path, token=token)
        direct = {k: v for k, v in direct.items() if isinstance(v, list)} if not direct.get("errcode") else {}
        direct[invitee] = sorted(set(direct.get(invitee, [])) | {rid})
        self._call(path, direct, token=token, method="PUT")
        return str(rid)

    #: A state event in a household's chat that says whose it is (the household's id): so a chat made but not yet
    #: written to its agent's definition is found again, never made twice.
    HOUSEHOLD_MARK = "org.logos.household_chat"

    #: What a person added to the household's chat later may read of it: only what was said from when they were invited
    #: (``m.room.history_visibility`` "invited"; "shared", the private_chat preset's, shows everything from the start).
    HISTORY = "invited"

    def household_room(self, token: str, name: str, invitees: List[str], household: str = "") -> str:
        """An encrypted group chat for a household (F50), made by its household agent (with its own token). Returns the
        room id. Made with nobody invited: ``invitees`` are invited by the reconcile that follows (apply_members), once the
        room's history setting is confirmed (:meth:`secure_history`), so nobody is let into a room where an earlier message
        could be read. ``household``: its id, kept in the room's state (:meth:`find_household_room`)."""
        initial = [{"type": "m.room.encryption", "state_key": "", "content": {"algorithm": "m.megolm.v1.aes-sha2"}},
                   {"type": "m.room.history_visibility", "state_key": "", "content": {"history_visibility": self.HISTORY}}]
        if household:
            initial.append({"type": self.HOUSEHOLD_MARK, "state_key": "",
                            "content": {"household": household, "history": self.HISTORY}})
        room = self._call("/_matrix/client/v3/createRoom", {
            "preset": "private_chat", "name": name, "invite": [], "initial_state": initial}, token=token)
        rid = room.get("room_id")
        if not rid:
            raise MatrixError(f"could not make the chat: {room.get('error') or room}")
        if not self.secure_history(token, str(rid)):   # not confirmed: the room is not used, found again by its marker
            raise MatrixError("the chat's history setting could not be confirmed")
        return str(rid)

    def secure_history(self, token: str, room: str, adopt: bool = False) -> bool:
        """For a household's chat made with history visible only from the invitation (its marker says ``history``): read
        the setting, put it right when the server kept another (the preset's "shared"), read it again, and only then note
        ``history_ok`` in the marker, so it is not looked at again. A room whose marker lacks ``history`` is never read for
        this nor changed, unless ``adopt``: the caller's own, never saved as the household's chat, which then gets the setting
        and the marker too. True when the setting was confirmed now, False when there was nothing to do. Raises MatrixError
        when it is not confirmed, and when the marker cannot be read (any answer but "not there")."""
        mark = self.room_state(token, room, self.HOUSEHOLD_MARK)
        if not isinstance(mark, dict):
            raise MatrixError("could not read the chat's marker")
        if mark.get("errcode"):
            if mark["errcode"] == "M_NOT_FOUND":
                return False
            raise MatrixError(f"could not read the chat's marker ({mark['errcode']})")
        if mark.get("history_ok") or not (mark.get("history") == self.HISTORY or adopt):
            return False
        mark = {**mark, "history": self.HISTORY}

        def read() -> str:
            now = self.room_state(token, room, "m.room.history_visibility")
            return str(now.get("history_visibility") or "") if isinstance(now, dict) and not now.get("errcode") else ""
        if read() != self.HISTORY:
            done = self.set_room_state(token, room, "m.room.history_visibility", {"history_visibility": self.HISTORY})
            if isinstance(done, dict) and done.get("errcode"):
                raise MatrixError(f"could not set who reads the household chat's history ({done['errcode']})")
            if read() != self.HISTORY:
                raise MatrixError("the chat server did not keep who reads the household chat's history")
        done = self.set_room_state(token, room, self.HOUSEHOLD_MARK, {**mark, "history_ok": True})
        if isinstance(done, dict) and done.get("errcode"):
            raise MatrixError(f"could not note the chat's history ({done['errcode']})")
        return True

    def find_household_room(self, token: str, household: str) -> str:
        """The room this login is in that was made as ``household``'s chat (its marker), or "". Raises MatrixError
        when the server's list cannot be read."""
        out = self._call("/_matrix/client/v3/joined_rooms", token=token)
        if out.get("errcode") or not isinstance(out.get("joined_rooms"), list):
            raise MatrixError(f"could not list the agent's rooms ({out.get('errcode') or 'no answer'})")
        for rid in out["joined_rooms"]:
            mark = self.room_state(token, str(rid), self.HOUSEHOLD_MARK)
            if isinstance(mark, dict) and not mark.get("errcode") and mark.get("household") == household:
                return str(rid)
        return ""

    def _state_path(self, room: str, event_type: str, state_key: str) -> str:
        q = lambda s: urllib.parse.quote(s, safe="")             # noqa: E731
        return f"/_matrix/client/v3/rooms/{q(room)}/state/{q(event_type)}/{q(state_key)}"

    def room_state(self, token: str, room: str, event_type: str, state_key: str = "") -> dict:
        """One state event's content in a room (never its messages), as this login sees it."""
        return self._call(self._state_path(room, event_type, state_key), token=token)

    def joined_members(self, token: str, room: str) -> List[str]:
        """The Matrix IDs now joined to a room, as this login sees it (it must be in the room itself). Raises MatrixError
        when the server refuses."""
        out = self._call(f"/_matrix/client/v3/rooms/{urllib.parse.quote(room, safe='')}/joined_members", token=token)
        if out.get("errcode") or not isinstance(out.get("joined"), dict):
            raise MatrixError(f"could not read the room's members ({out.get('errcode') or 'no answer'})")
        return sorted(out["joined"])

    def room_members(self, token: str, room: str) -> Dict[str, Dict[str, Any]]:
        """Everyone who has a membership in a room, as this login sees it (it must be in the room itself):
        ``{Matrix ID: {"membership": join | invite | leave | ban | knock, "sender": who made that change, "was": the
        membership before it ("" when the server does not say)}}``. Raises MatrixError when the server refuses."""
        out = self._call(f"/_matrix/client/v3/rooms/{urllib.parse.quote(room, safe='')}/members", token=token)
        if out.get("errcode") or not isinstance(out.get("chunk"), list):
            raise MatrixError(f"could not read the room's members ({out.get('errcode') or 'no answer'})")
        got: Dict[str, Dict[str, Any]] = {}
        for ev in out["chunk"]:
            if not isinstance(ev, dict) or not ev.get("state_key"):
                continue
            prev = (ev.get("unsigned") or {}).get("prev_content") or {}
            got[str(ev["state_key"])] = {"membership": str((ev.get("content") or {}).get("membership") or ""),
                                         "sender": str(ev.get("sender") or ""), "was": str(prev.get("membership") or "")}
        return got

    def invite(self, token: str, room: str, user_id: str) -> dict:
        """Invite someone to a room. The server's answer (``errcode`` set when it refused)."""
        return self._call(f"/_matrix/client/v3/rooms/{urllib.parse.quote(room, safe='')}/invite",
                          {"user_id": user_id}, token=token)

    def kick(self, token: str, room: str, user_id: str, reason: str = "") -> dict:
        """Take someone out of a room (a kick, never a ban: they can be invited again). The server's answer."""
        body = {"user_id": user_id}
        if reason:
            body["reason"] = reason
        return self._call(f"/_matrix/client/v3/rooms/{urllib.parse.quote(room, safe='')}/kick", body, token=token)

    def create_event(self, token: str, room: str) -> dict:
        """The room's m.room.create state event whole (its ``sender`` made the room; ``content`` its version)."""
        out = self._call(self._state_path(room, "m.room.create", "") + "?format=event", token=token)
        if out.get("errcode"):
            return {}
        return out if "content" in out else {"content": out}       # a server without format=event: content only

    def set_room_state(self, token: str, room: str, event_type: str, content: dict, state_key: str = "") -> dict:
        return self._call(self._state_path(room, event_type, state_key), content, token=token, method="PUT")

    def deactivate(self, localpart: str, sleep=time.sleep) -> str:
        """Close an account for good (the 30 days after someone was removed are over). Returns the answer."""
        if not re.fullmatch(r"[a-z0-9._=-]{1,64}", localpart or "") or localpart == ADMIN:
            raise MatrixError(f"{localpart!r} cannot be closed from here")
        return self.admin_command(f"!admin users deactivate {self.user_id(localpart)}", sleep=sleep)

    def set_display_name(self, user_id: str, token: str, name: str) -> bool:
        """Set an account's display name when it differs. True when it was changed."""
        path = f"/_matrix/client/v3/profile/{urllib.parse.quote(user_id)}/displayname"
        if self._call(path, token=token).get("displayname") == name:
            return False
        done = self._call(path, {"displayname": name}, token=token, method="PUT")
        if done.get("errcode"):
            raise MatrixError(f"could not rename {user_id}: {done.get('error') or done}")
        return True

    def agent_login(self, name: str, current: Mapping[str, str]) -> Dict[str, str]:
        """The MATRIX_* values for this agent's .env: the stored ones, or a new account."""
        if current.get("MATRIX_ACCESS_TOKEN") and current.get("MATRIX_USER_ID"):
            return {k: current[k] for k in ("MATRIX_ACCESS_TOKEN", "MATRIX_USER_ID", "MATRIX_DEVICE_ID",
                                            "MATRIX_PASSWORD") if k in current}
        localpart = f"{name}-agent"
        password = secrets.token_urlsafe(32)
        login = self.register(localpart, password)
        return {"MATRIX_ACCESS_TOKEN": login["access_token"], "MATRIX_USER_ID": login["user_id"],
                "MATRIX_DEVICE_ID": login.get("device_id", ""), "MATRIX_PASSWORD": password}


def agent_matrix_login(runtime: Any, name: str) -> tuple:
    """``(user id, access token)`` of an agent's own Matrix login, from its home volume's .env, or from the host
    where its secrets are kept there instead (its volume then holds an OpenShell placeholder,
    "openshell:resolve:env:…"). ("", "") when it has none. Blocks (reads the volume)."""
    env = parse_env(runtime.get(f"logos-home-{name}", ".env") or "")
    conf = runtime.env.get("XDG_CONFIG_HOME") or os.path.join(runtime.env.get("HOME") or os.path.expanduser("~"), ".config")
    try:
        host = parse_env((Path(conf) / "logos" / "agent-secrets" / f"{name}.env").read_text())
    except OSError:
        host = {}
    real = lambda v: v if v and not v.startswith("openshell:resolve:") else ""  # noqa: E731
    uid = env.get("MATRIX_USER_ID") or env.get("LOGOS_MATRIX_USER_ID") or ""
    token = (real(host.get("LOGOS_MATRIX_ACCESS_TOKEN")) or real(host.get("MATRIX_ACCESS_TOKEN"))
             or real(env.get("MATRIX_ACCESS_TOKEN")) or real(env.get("LOGOS_MATRIX_ACCESS_TOKEN")))
    return (uid, token) if uid and token else ("", "")
