"""Rotate the secrets Logos makes itself (story E7; the runbook is docs/secrets.md).

Behind ``scripts/logos-rotate``. Each rotation makes a new value, puts it on both sides, and restarts
only what has to restart:

* a secret the agent holds as an OpenShell placeholder (gateway/agent_secrets.py): the host store and
  the agent's provider get the new value (``openshell provider update --wait``: the running agent uses
  it from its next request, with no restart), then the one service that checks it is restarted;
* a secret in the agent's ``.env``: the new value goes there and the agent is recreated
  (``up --no-model-load``), which also restarts the services it uses.

Never prints a secret value.
"""

from __future__ import annotations

import os
import sys
import secrets as _secrets
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional

#: Per-agent secrets: name -> (env var, the host module and class whose ``up()`` restarts the checker).
SERVICE_SECRETS: Dict[str, tuple] = {
    "noticeboard": ("LOGOS_NOTICEBOARD_TOKEN", "noticeboard_host", "NoticeboardHost"),
    "voice": ("LOGOS_VOICE_TOKEN", "voice_host", "VoiceHost"),
    "calendar": ("LOGOS_CALENDAR_TOKEN", "calendar_host", "CalendarHost"),
    "web": ("LOGOS_WEB_TOKEN", "web_host", "WebHost"),
    "changes": ("LOGOS_CHANGES_TOKEN", "web_host", "WebHost"),
    "house": ("LOGOS_HOUSE_TOKEN", "house_host", "HouseHost"),
    "mail": ("LOGOS_MAIL_TOKEN", "mail_host", "MailHost"),
    "advisor": ("LOGOS_ADVISOR_TOKEN", "advisor_host", "AdvisorHost"),
    "homelab_alerts": ("LOGOS_HOMELAB_ALERTS_TOKEN", "alerts_host", "AlertsHost"),
    "model": ("LOGOS_MODEL_KEY", "model_gateway", "ModelGateway"),
}
#: Also per agent, but special: the agent's own API key, and its Matrix access token.
AGENT_SECRETS = tuple(SERVICE_SECRETS) + ("api", "matrix")
#: The agent's Matrix encryption: a new recovery key over the same identity (the usual one), or a new identity.
CRYPTO_ROTATIONS = ("recovery", "reset-identity")
RECOVERY_FILE = "matrix-recovery-key"          # in the home volume, as gateway/agent_runtime.py hands it back
PENDING_FILE = RECOVERY_FILE + ".new"         # a new key not yet in place (a rotation stopped half-way)


class RotateError(Exception):
    pass


def new_value(secret: str) -> str:
    token = _secrets.token_urlsafe(32)
    return "sk-bf-" + token if secret == "model" else token


class Rotator:
    def __init__(self, rt, say: Callable[[str], None] = print, busy: Optional[Callable[[str], Optional[bool]]] = None):
        self.rt = rt
        self.say = say
        self.sec = rt_sibling(rt, "agent_secrets")
        self._busy = busy

    # ── helpers ───────────────────────────────────────────────────────────

    def _env(self, name: str) -> Dict[str, str]:
        return self.sec.parse(self.rt.get(f"logos-home-{name}", ".env"))

    def _set_env(self, name: str, changes: Mapping[str, str]) -> None:
        cur = self._env(name)
        cur.update(changes)
        self.rt.put(f"logos-home-{name}", ".env", self.sec.render(cur), mode="0600")

    def _placeholder(self, name: str, key: str) -> bool:
        """True when ``key`` reaches agent ``name`` as a placeholder (its provider exists)."""
        secret = next((s for s, k in self.sec.SECRETS.items() if k == key), None)
        return bool(secret) and self.sec.provider_name(name, secret) in self.rt.providers_for(name) \
            and bool(self.sec.load(self.rt.env, name).get(key))

    def _push_provider(self, name: str, key: str, value: str) -> None:
        secret = next(s for s, k in self.sec.SECRETS.items() if k == key)
        pname = self.sec.provider_name(name, secret)
        self.rt._openshell_secret(["openshell", "provider", "update", pname, "--credential", key, "--wait"],
                                  key, value)
        self.say(f"{name}: {pname} updated; the running agent uses the new value from its next request")

    def _recreate(self, name: str) -> None:
        self.say(f"{name}: recreating the agent so it reads the new value")
        if self.rt.up(name, load_model=False) != 0:
            raise RotateError(f"{name}: the agent did not come back Ready; see scripts/logos-agent status {name}")

    def _restart_service(self, module: str, cls: str) -> None:
        mod = rt_sibling(self.rt, module)
        started = getattr(mod, cls)(self.rt).up()
        self.say(f"{module.replace('_', ' ')}: {'restarted with the new value' if started else 'already current'}")

    # ── rotations ─────────────────────────────────────────────────────────

    def rotate(self, name: str, secret: str) -> None:
        if name not in self.rt.defined():
            raise RotateError(f"no agent {name}")
        if secret == "api":
            return self.rotate_api(name)
        if secret == "matrix":
            return self.rotate_matrix(name)
        if secret == "recovery":
            return self.rotate_recovery(name)
        if secret == "reset-identity":
            return self.reset_identity(name)
        if secret not in SERVICE_SECRETS:
            raise RotateError(f"unknown secret {secret}; one of: {', '.join(AGENT_SECRETS + CRYPTO_ROTATIONS)}")
        key, module, cls = SERVICE_SECRETS[secret]
        if not self.rt.secret(name, key):
            raise RotateError(f"{name} has no {secret} secret (is the service on for it?)")
        value = new_value(secret)
        if self._placeholder(name, key):
            self.sec.update(self.rt.env, name, {key: value})
            self._push_provider(name, key, value)
            self._restart_service(module, cls)
        else:
            self._set_env(name, {key: value})
            self._recreate(name)
        self.say(f"{name}: {secret} rotated")

    def rotate_api(self, name: str) -> None:
        """The agent checks it itself, so it always restarts; the dashboard re-reads it with the new link."""
        self._set_env(name, {"API_SERVER_KEY": _secrets.token_urlsafe(32)})
        self._recreate(name)
        self.say(f"{name}: api rotated (if its chat in the dashboard says it is not allowed in, restart "
                 "the dashboard: systemctl --user restart logos-gateway)")

    def rotate_matrix(self, name: str, recreate: bool = True) -> None:
        """A new access token for the same device: its encryption keys and verified status stay. ``recreate=False``:
        the caller recreates the agent itself afterwards (reset-identity)."""
        host = self.sec.load(self.rt.env, name)
        env = self._env(name)
        user = env.get("LOGOS_MATRIX_USER_ID") or env.get("MATRIX_USER_ID", "")
        device = env.get("LOGOS_MATRIX_DEVICE_ID") or env.get("MATRIX_DEVICE_ID", "")
        password = host.get("LOGOS_MATRIX_PASSWORD") or env.get("LOGOS_MATRIX_PASSWORD", "")
        mh = rt_sibling(self.rt, "matrix_host")
        try:
            token = mh.MatrixHost(self.rt).relogin(user, password, device)
        except (mh.MatrixError, OSError) as e:
            raise RotateError(f"{name}: matrix: {e}")
        self.say(f"{name}: new Matrix access token for device {device}; the server ended the old one")
        if self._placeholder(name, "MATRIX_ACCESS_TOKEN"):
            self.sec.update(self.rt.env, name, {"MATRIX_ACCESS_TOKEN": token, "LOGOS_MATRIX_ACCESS_TOKEN": token})
            self._push_provider(name, "MATRIX_ACCESS_TOKEN", token)
        else:
            self.sec.update(self.rt.env, name, {"LOGOS_MATRIX_ACCESS_TOKEN": token})
            self._set_env(name, {"MATRIX_ACCESS_TOKEN": token})
            if recreate:
                self._recreate(name)
        self.say(f"{name}: matrix rotated")

    # ── the agent's Matrix encryption (docs/secrets.md "The Matrix recovery key") ──────────────

    def busy(self, name: str) -> Optional[bool]:
        """Is the agent in the middle of a reply? Its own conversations say (as the dashboard asks before a restart);
        when it cannot be asked, any reply the model guard is writing counts. None: nothing could tell."""
        if self._busy is not None:
            return self._busy(name)
        import asyncio
        import time
        from gateway import dashboard_api as d
        from gateway.agent_links import AgentLinks

        async def ask() -> bool:
            links = AgentLinks(self.rt)
            try:
                return await d.agent_is_working(await links.client(name), time.time())
            finally:
                await links.close()
        try:
            return bool(asyncio.run(asyncio.wait_for(ask(), 30)))
        except Exception:
            try:
                live = d.model_progress(self.rt).get("live")
            except Exception:
                return None
            return None if live is None else bool(live)

    def _matrix_account(self, name: str):
        """``(ssss.Account, user id, password, device id)`` for the agent's own Matrix login (from the host)."""
        ssss = rt_sibling(self.rt, "matrix_ssss")
        mh = rt_sibling(self.rt, "matrix_host")
        user, token = mh.agent_matrix_login(self.rt, name)
        if not user or not token:
            raise RotateError(f"{name} has no Matrix login (is Matrix on for it?)")
        env = self._env(name)
        host = self.sec.load(self.rt.env, name)
        device = env.get("LOGOS_MATRIX_DEVICE_ID") or env.get("MATRIX_DEVICE_ID", "")
        password = host.get("LOGOS_MATRIX_PASSWORD") or env.get("LOGOS_MATRIX_PASSWORD", "")
        server = mh.MatrixHost(self.rt)
        acct = ssss.Account(user, lambda method, path, body: server._call(path, body, token=token, method=method))
        try:
            if acct.whoami() != user:
                raise RotateError(f"{name}: its Matrix login is not {user}")
        except ssss.SSSSError as e:
            raise RotateError(f"{name}: {e}")
        return acct, user, password, device

    @staticmethod
    def _home(name: str) -> str:
        return f"logos-home-{name}"

    def _key_steps(self, name: str):
        """The two saves of a new recovery key: aside first (``.new``), then in place (file and .env)."""
        def pending(key: str) -> None:
            self.rt.put(self._home(name), PENDING_FILE, key + "\n", mode="0600")

        def commit(key: str) -> None:
            self.rt.put(self._home(name), RECOVERY_FILE, key + "\n", mode="0600")
            self._set_env(name, {"MATRIX_RECOVERY_KEY": key})
            # (here, not in agent_runtime: a change there recreates every agent at the next deploy)
            helper = getattr(sys.modules.get(type(self.rt).__module__), "HELPER", "alpine:3")
            self.rt.run(["docker", "run", "--rm", "-v", f"{self._home(name)}:/v", helper, "rm", "-f",
                         f"/v/{PENDING_FILE}"], check=False)
        return pending, commit

    def _crypto(self, name: str, fn):
        ssss = rt_sibling(self.rt, "matrix_ssss")
        try:
            return fn()
        except ssss.SSSSError as e:
            raise RotateError(f"{name}: {e}")

    def rotate_recovery(self, name: str, dry_run: bool = False) -> None:
        """A new recovery key, the same identity (R1). The agent's secret storage on the server is locked with a new
        key and its cross-signing and backup keys stored again under it; the old key then opens nothing. Nobody has
        to verify the agent again. The running agent needs no restart: it already holds its keys, and reads the new
        recovery key (file and .env) at its next start."""
        if name not in self.rt.defined():
            raise RotateError(f"no agent {name}")
        ssss = rt_sibling(self.rt, "matrix_ssss")
        current = (self.rt.get(self._home(name), RECOVERY_FILE) or "").strip()
        if not current:
            raise RotateError(f"{name} has no recovery key in its home volume yet (start it once with Matrix on)")
        acct, _user, _pw, _device = self._matrix_account(name)
        pending, commit = self._key_steps(name)
        names = self._crypto(name, lambda: ssss.rekey(acct, current, pending=pending, commit=commit, dry_run=dry_run,
                                                      say=lambda m: self.say(f"{name}: {m}")))
        if dry_run:
            self.say(f"{name}: dry run: would lock {', '.join(names)} under a new recovery key, save it in its home "
                     f"volume ({RECOVERY_FILE}, 0600) and .env, and stop the old one working. Nothing changed.")
            return
        self.say(f"{name}: recovery rotated: same identity, nobody needs to verify {name} again")

    def reset_identity(self, name: str, dry_run: bool = False, by: str = "") -> None:
        """A new identity (R2, when the agent's keys themselves may have leaked): new cross-signing keys, its device
        signed with them, a new recovery key, a new access token, and a record of it (gateway/agent_identity.py)
        that the Logos chat checks before accepting the change. Recreates the agent."""
        if name not in self.rt.defined():
            raise RotateError(f"no agent {name}")
        ssss = rt_sibling(self.rt, "matrix_ssss")
        ai = rt_sibling(self.rt, "agent_identity")
        current = (self.rt.get(self._home(name), RECOVERY_FILE) or "").strip()
        acct, user, password, device = self._matrix_account(name)
        if not password:
            raise RotateError(f"{name}: its Matrix password is not on this machine, and the server asks for it")
        if not device:
            raise RotateError(f"{name}: no Matrix device id in its .env")
        pending, commit = self._key_steps(name)
        say = lambda m: self.say(f"{name}: {m}")  # noqa: E731
        master = self._crypto(name, lambda: ssss.reset_identity(
            acct, password, device, current, pending=pending, commit=commit, dry_run=dry_run, say=say,
            record=lambda mk: ai.record(self.rt.env, name, user, mk, by=by),
            unrecord=lambda mk: ai.unrecord(self.rt.env, name, mk)))
        if dry_run:
            self.say(f"{name}: dry run: would also give it a new Matrix access token, record the reset for the "
                     "Logos chat, and recreate it. Nothing changed.")
            return
        self.say(f"{name}: new identity (master key {master[:8]}…) recorded for the Logos chat")
        self.rotate_matrix(name, recreate=False)
        self._recreate(name)
        self.say(f"{name}: identity reset; the Logos chat accepts the new identity, other Matrix apps ask to verify "
                 "it again")

    def rotate_alert_key(self, running: Optional[List[str]] = None) -> None:
        """A new alert key. Every token a running agent holds that is an HMAC of it changes: the phone-alert and
        speaker tokens, and those for quick commands and timers, its morning settings, its own name, the skills
        library and the homelab gate (gateway/agent_runtime.py env_file); so do the house and mail services' tokens
        for Logos's own screens. So every running agent is recreated, with or without Matrix, and the house and mail
        services are brought up to date. (Until 7 Dec only the alert and speaker tokens were given again, and only
        to Matrix agents: the rest answered 403 until each agent was restarted for some other reason.)"""
        at = rt_sibling(self.rt, "alert_text")
        ss = rt_sibling(self.rt, "speaker_say")
        path = Path(at.key_path(self.rt.env)) if hasattr(at, "key_path") else None
        if path is None:
            raise RotateError("this Logos has no alert key path")
        tmp = path.with_name(path.name + ".new")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(_secrets.token_urlsafe(32) + "\n")
        os.replace(tmp, path)
        self.say("alert key replaced; the dashboard checks with it from now on")
        phases = self.rt.phases()
        names = list(running) if running is not None else [n for n in self.rt.defined() if phases.get(n) == "Ready"]
        # First the two that can change in a running agent (placeholders), so phone alerts and the speaker lose
        # only seconds; then each agent is recreated for the tokens in its .env.
        for name in names:
            agent = self.rt.load(name)
            if not (agent.get("matrix") or {}).get("enabled"):
                continue
            changes = {}
            if self._placeholder(name, at.TOKEN_ENV):
                changes[at.TOKEN_ENV] = at.token_for(name, self.rt.env)
            if ss.speaks(agent) and self._placeholder(name, ss.TOKEN_ENV):
                changes[ss.TOKEN_ENV] = ss.token_for(name, key=at.key(self.rt.env))
            if changes:
                self.sec.update(self.rt.env, name, changes)
                for k, v in changes.items():
                    self._push_provider(name, k, v)
        recreated, failed = [], []
        for name in names:
            try:
                self._recreate(name)
                recreated.append(name)
            except Exception as e:          # the others still get their new tokens; this one is named at the end
                failed.append(name)
                self.say(f"{name}: not recreated ({str(e).splitlines()[0][:200] if str(e) else type(e).__name__})")
        services = []
        for module, cls, word in (("house_host", "HouseHost", "house"), ("mail_host", "MailHost", "mail"),
                                    ("calendar_host", "CalendarHost", "calendar")):
            try:
                self._restart_service(module, cls)
                services.append(word)
            except Exception as e:
                failed.append(f"the {word} service")
                self.say(f"{word} service: not brought up to date ({type(e).__name__})")
        self.say("recreated: " + (", ".join(recreated) or "no agent (none was running)")
                 + "; brought up to date: " + (", ".join(f"the {w} service" for w in services) or "no service"))
        if failed:
            raise RotateError("the alert key is new, but these still hold tokens of the old one: " + ", ".join(failed)
                              + ". Run scripts/logos-agent up <agent> for each agent named, then scripts/logos-deploy.")

    # ── what is where ─────────────────────────────────────────────────────

    def status(self, name: str) -> List[tuple]:
        """``(secret, where)`` for agent ``name``: "placeholder", ".env", "host" or "-". No values."""
        host = self.sec.load(self.rt.env, name)
        env = self._env(name)
        providers = set(self.rt.providers_for(name))
        rows = []
        for secret, key in self.sec.SECRETS.items():
            if self.sec.provider_name(name, secret) in providers and host.get(key):
                where = "placeholder (real value on the host only)"
            elif env.get(key) and not self.sec.is_placeholder(env[key]):
                where = ".env in the home volume"
            else:
                where = "-"
            rows.append((secret, where))
        rows.append(("api", ".env in the home volume" if env.get("API_SERVER_KEY") else "-"))
        rows.append(("matrix password", "host only" if host.get("LOGOS_MATRIX_PASSWORD")
                     else ".env in the home volume" if env.get("LOGOS_MATRIX_PASSWORD") else "-"))
        rows.append(("matrix recovery key", ".env + matrix-recovery-key in the home volume"
                     if env.get("MATRIX_RECOVERY_KEY") else "-"))
        return rows


def rt_sibling(rt, module: str):
    """A gateway module loaded the way agent_runtime loads its neighbours."""
    import sys
    mod = sys.modules.get(type(rt).__module__)
    loader = getattr(mod, "_sibling", None)
    if loader is None:
        import importlib
        return importlib.import_module(f"gateway.{module}")
    return loader(module)
