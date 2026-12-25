"""``logos doctor``: checks of a running Logos, read-only (F17, S7.3, F16 and the services).

Each check returns ``(status, label, detail, fix)``; ``fix`` is a one-line hint, shown when the
status is not a pass. Nothing here changes anything, so it is safe on a busy production machine:

* every command goes through :class:`ReadOnlyRunner`, which runs only listing and reading commands
  (``openshell sandbox list``, ``openshell policy get``, ``docker ps``, ...) and a throwaway helper
  container with **no network** and every volume mounted **read-only**; anything else raises;
* every command and web request has a short timeout; nothing waits or retries;
* no secret value is printed, logged or compared outside the place it lives: the helper container
  reports only *whether* each variable holds a placeholder, a real value or nothing.

The sandboxes themselves are never entered (no ``openshell sandbox exec``): the agent's home volume
is read from beside it, the way the metrics read its job history (gateway/agent_stats.py).
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import shutil
import socket
import stat
import subprocess
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

OK, WARN, FAIL, SKIP = "ok", "warn", "fail", "skip"
Result = Tuple[str, str, str, str]          # (status, label, detail, fix)

CMD_TIMEOUT = 15.0                          # seconds, any one command
HTTP_TIMEOUT = 3.0                          # seconds, any one health check
DISK_WARN, DISK_FAIL = 0.15, 0.05           # free share of a disk
DISK_FAIL_BYTES = 2 * 1024 ** 3


# ── the only door out: read-only commands ─────────────────────────────────

class ReadOnlyError(RuntimeError):
    """A doctor check tried a command that could change something."""


#: Commands that only list or read. A prefix match on argv.
READ_ONLY = (
    ("openshell", "sandbox", "list"),
    ("openshell", "policy", "get"),
    ("openshell", "provider", "list"),
    ("openshell-prover", "check"),
    ("docker", "volume", "inspect"),
    ("docker", "ps"),
    ("docker", "network", "inspect"),
)
HELPER_PREFIX = ("docker", "run", "--rm", "--network", "none")


def read_only(argv: Sequence[str]) -> bool:
    """True when ``argv`` cannot change anything: a listing command, or a throwaway helper container
    with no network whose every volume is mounted read-only."""
    argv = [str(a) for a in argv]
    if any(tuple(argv[:len(p)]) == p for p in READ_ONLY):
        return True
    if tuple(argv[:len(HELPER_PREFIX)]) == HELPER_PREFIX:
        mounts = [argv[i + 1] for i, a in enumerate(argv[:-1]) if a in ("-v", "--volume")]
        risky = {"--privileged", "--mount", "--pid", "--ipc", "--cap-add", "--device"}
        return bool(mounts) and all(m.endswith(":ro") for m in mounts) and not risky & set(argv)
    return False


class ReadOnlyRunner:
    """An ``agent_runtime.Runner`` for the doctor: read-only commands only, each with a timeout."""

    def __init__(self, completed: Callable[..., Any], timeout: float = CMD_TIMEOUT,
                 http_timeout: float = HTTP_TIMEOUT):
        self.completed = completed          # agent_runtime.Completed
        self.timeout = timeout
        self.http_timeout = http_timeout

    def run(self, argv, *, input=None, text=True):
        if not read_only(argv):
            raise ReadOnlyError("logos doctor does not run: " + " ".join(str(a) for a in list(argv)[:4]))
        try:
            p = subprocess.run(list(argv), input=input, text=text, capture_output=True, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            return self.completed(124, "" if text else b"", f"timed out after {self.timeout:.0f}s")
        return self.completed(p.returncode, p.stdout, p.stderr)

    def run_env(self, argv, env):
        raise ReadOnlyError("logos doctor never passes secrets to a command")

    def call(self, argv):
        raise ReadOnlyError("logos doctor does not run interactive commands")

    def http(self, url, *, data=None, headers=None, timeout=10, method=None):
        if data is not None or (method or "GET") != "GET":
            raise ReadOnlyError("logos doctor only reads (GET)")
        req = urllib.request.Request(url, headers=dict(headers or {}))
        with urllib.request.urlopen(req, timeout=min(timeout, self.http_timeout)) as resp:
            return resp.read()

    def sleep(self, seconds):
        return None                         # the doctor never waits


def with_timeout(fn: Callable[[], Any], seconds: float, default: Any) -> Any:
    """``fn()``, or ``default`` when it takes longer (a hung NFS share must not hang the doctor)."""
    box: List[Any] = []
    t = threading.Thread(target=lambda: box.append(fn()), daemon=True)
    t.start()
    t.join(seconds)
    return box[0] if box else default


# ── what is read inside the helper container ──────────────────────────────

#: Runs in the agent's own image, its home volume mounted read-only at /opt/data, no network. argv:
#: the secret variable names (JSON) and the last fresh-start boundary (epoch seconds). Prints JSON
#: with no values: per variable "placeholder" | "real" | "none".
PROBE = r'''
import json, os, re, sqlite3, sys
keys, boundary = json.loads(sys.argv[1]), float(sys.argv[2])
PREFIX = "openshell:resolve:env:"
H = os.environ.get("LOGOS_DOCTOR_HOME", "/opt/data")    # the tests point it elsewhere
out = {"env": None, "config": None, "jobs": None, "runs": {}, "sessions": None}
def kind(v):
    v = (v or "").strip().strip("'\"")
    return "none" if not v else "placeholder" if v.startswith(PREFIX) else "real"
try:
    env = {}
    for line in open(os.path.join(H, ".env"), encoding="utf-8", errors="replace"):
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v
    out["env"] = {k: kind(env.get(k)) for k in keys}
except OSError:
    pass
try:
    text = open(os.path.join(H, "config.yaml"), encoding="utf-8", errors="replace").read()
    literal = 0
    for m in re.finditer(r"Bearer\s+(\S+)", text):
        v = m.group(1).strip("'\"")
        if v and not v.startswith("${") and not v.startswith(PREFIX):
            literal += 1
    mode = re.search(r"(?m)^session_reset:\s*\n(?:[ \t]+.*\n)*?[ \t]+mode:\s*['\"]?(\w+)", text)
    hour = re.search(r"(?m)^session_reset:\s*\n(?:[ \t]+.*\n)*?[ \t]+at_hour:\s*(\d+)", text)
    out["config"] = {"literal_bearer": literal, "reset_plugin": "hermes-session-reset-policy" in text or "logos-thread-memory" in text,
                     "reset_mode": mode.group(1) if mode else "", "reset_hour": int(hour.group(1)) if hour else None}
except OSError:
    pass
names = {}
try:
    data = json.load(open(os.path.join(H, "cron", "jobs.json")))
    jobs = data.get("jobs", data) if isinstance(data, dict) else data
    jobs = jobs.values() if isinstance(jobs, dict) else jobs
    out["jobs"] = {}
    for j in jobs:
        names[str(j.get("id"))] = str(j.get("name") or j.get("id"))
        out["jobs"][names[str(j.get("id"))]] = {"schedule": str(j.get("schedule_display") or j.get("schedule") or ""),
                                                "last_status": str(j.get("last_status") or ""),
                                                "last_run": str(j.get("last_run_at") or ""),
                                                "created": str(j.get("created_at") or ""),
                                                "next_run": str(j.get("next_run_at") or "")}
except Exception:
    pass
def db(rel):
    p = os.path.join(H, rel)
    return sqlite3.connect("file:" + p + "?immutable=1", uri=True) if os.path.exists(p) else None
try:
    e = db(os.path.join("cron", "executions.db"))
    if e:
        for jid, status, claimed, finished in e.execute(
                "select job_id, status, claimed_at, finished_at from executions order by claimed_at"):
            name = names.get(str(jid))
            if name and status in ("completed", "failed", "missed"):
                out["runs"][name] = {"status": str(status), "at": str(finished or claimed or "")}
except Exception:
    pass
try:
    c = db("state.db")
    if c:
        chat = "('matrix', 'telegram')"
        # Only what a person sent. hermes also writes "user" rows nobody sent into a room's conversation (its delivery
        # mirror: a scheduled message's delivery, a speaker exchange, a fast home action), which never pass the reset
        # plugin and so stay in the old conversation by design. A mirror carries no message id of the chat platform;
        # a person's message nearly always does. One without (the platform gave none) still counts when it was a turn
        # the agent answered: the next row of its conversation is the agent's, and it does not sit inside another turn
        # (after a tool row, a tool call, or a person's message still unanswered), where a mirror can land. A typed
        # row (display_kind: a notice hermes made itself) never counts. Metadata only: no content is read.
        cols = {r[1] for r in c.execute("pragma table_info(messages)")}
        sent = "1"
        if "platform_message_id" in cols:
            tc = "tool_calls is not null" if "tool_calls" in cols else "null"
            kind = "display_kind" if "display_kind" in cols else "null"
            sent = ("(pid is not null or (nrole = 'assistant' and coalesce(kind, '') = '' and"
                    " coalesce(prole, '') != 'tool' and not (coalesce(prole, '') = 'assistant' and coalesce(ptc, 0))"
                    " and not (coalesce(prole, '') = 'user' and ppid is not null)))")
            rows = ("(select session_id, role, timestamp, platform_message_id pid, " + kind + " kind, "
                    "lag(role) over w prole, lag(platform_message_id) over w ppid, lag(" + tc + ") over w ptc, "
                    "lead(role) over w nrole from messages "
                    "where session_id in (select session_id from messages where timestamp >= ?) "
                    "window w as (partition by session_id order by id))")
            args = (boundary, boundary, boundary)
        else:
            rows, args = "messages", (boundary, boundary)
        # 8 Dec: a thread keeps its conversation across days (logos-thread-memory): only the main chats are reset.
        threads = ("coalesce(s.thread_id, '') = ''" if "thread_id" in {r[1] for r in c.execute("pragma table_info(sessions)")}
                   else "1")
        after, stale = c.execute(
            "select count(*), coalesce(sum(s.started_at < ?), 0) from " + rows + " m join sessions s on s.id = m.session_id "
            "where m.role = 'user' and m.timestamp >= ? and s.source in " + chat + " and " + sent + " and " + threads,
            args).fetchone()
        last = c.execute("select max(started_at) from sessions where source in " + chat).fetchone()[0]
        out["sessions"] = {"messages_since": int(after or 0), "in_old_session": int(stale or 0),
                           "last_started": float(last or 0)}
except Exception:
    pass
print(json.dumps(out))
'''


# ── the context: everything the checks share, each read once ──────────────

class Context:
    """The runtime, the environment and the clock, with the shared reads cached."""

    def __init__(self, rt: Any, env: Mapping[str, str], now: Optional[float] = None):
        self.rt = rt
        self.env = env
        self.now = now if now is not None else _dt.datetime.now().timestamp()
        self._cache: Dict[str, Any] = {}

    def _once(self, key: str, fn: Callable[[], Any]) -> Any:
        if key not in self._cache:
            try:
                self._cache[key] = fn()
            except ReadOnlyError:
                raise
            except Exception as exc:        # a broken read is reported by the check that needs it
                self._cache[key] = exc
        return self._cache[key]

    def sibling(self, module: str):
        from gateway import agent_runtime
        return agent_runtime._sibling(module)

    def containers(self) -> set:
        def read():
            p = self.rt.runner.run(["docker", "ps", "-a", "--format", "{{.Names}}"])
            if p.returncode != 0:
                raise RuntimeError((p.stderr or p.stdout or "docker ps failed").strip()[-200:])
            return set(str(p.stdout).split())
        got = self._once("containers", read)
        return set() if isinstance(got, Exception) else got

    def phases(self) -> Any:
        def read():
            p = self.rt.runner.run(["openshell", "sandbox", "list"])
            if p.returncode != 0:
                raise RuntimeError((p.stderr or p.stdout or "openshell sandbox list failed").strip()[-200:])
            from gateway import agent_runtime
            return agent_runtime.parse_phases(str(p.stdout))
        return self._once("phases", read)

    def bind(self) -> str:
        return self._once("bind", lambda: self.sibling("model_gateway").ModelGateway(self.rt).bind_address())

    def agents(self) -> List[Tuple[str, Any, str]]:
        """``(name, definition or the error loading it, state)``; state is ``absent`` (never set up on
        this machine: no home volume), ``no-sandbox`` (``sandbox: false``: a noticeboard identity only, such
        as the evals' bench-peer), ``stopped`` (stopped on purpose), ``test-down`` (a test agent, ``role:
        test``, whose sandbox is gone: the model testing ground brings it up for a test and takes it down
        after, keeping its home volume) or ``running``."""
        def read():
            from gateway import agent_runtime
            stopped = agent_runtime.stopped_agents(self.env)
            phases = self.phases()
            out = []
            for name in self.rt.defined():
                try:
                    agent: Any = self.rt.load(name)
                except Exception as exc:
                    agent = exc
                spec = agent if isinstance(agent, Mapping) else {}
                home, _ = agent_runtime.volumes(name)
                if spec.get("sandbox") is False:
                    state = "no-sandbox"
                elif self.rt.runner.run(["docker", "volume", "inspect", home]).returncode != 0:
                    state = "absent"
                elif name in stopped:
                    state = "stopped"
                elif (spec.get("role") == "test" and isinstance(phases, Mapping)
                        and phases.get(name, agent_runtime.MISSING) == agent_runtime.MISSING):
                    state = "test-down"
                else:
                    state = "running"
                out.append((name, agent, state))
            return out
        got = self._once("agents", read)
        if isinstance(got, Exception):
            raise got
        return got

    def running(self) -> List[Tuple[str, Mapping[str, Any]]]:
        return [(n, a) for n, a, s in self.agents() if s == "running" and isinstance(a, Mapping)]

    def boundary_epoch(self, agent: Mapping[str, Any]) -> float:
        """The most recent daily fresh-start time (``session_reset.at_hour``, default 3) at or
        before now, in the agent's timezone."""
        from zoneinfo import ZoneInfo
        hour = int((agent.get("session_reset") or {}).get("at_hour", 3) or 0)
        try:
            tz = ZoneInfo(str(agent.get("timezone") or "UTC"))
        except Exception:
            tz = ZoneInfo("UTC")
        now = _dt.datetime.fromtimestamp(self.now, tz)
        at = now.replace(hour=hour, minute=0, second=0, microsecond=0)
        if at > now:
            at -= _dt.timedelta(days=1)
        return at.timestamp()

    def probe(self, name: str, agent: Mapping[str, Any]) -> Optional[dict]:
        """What the helper container read from the agent's home volume (no values), or None."""
        def read():
            from gateway import agent_runtime
            home, _ = agent_runtime.volumes(name)
            image = str(agent.get("image") or self.sibling("agent_stats").AGENT_IMAGE)
            keys = list(self.sibling("agent_secrets").SECRETS.values())
            p = self.rt.runner.run(["docker", "run", "--rm", "--network", "none", "-v", f"{home}:/opt/data:ro",
                                    "--entrypoint", "/usr/local/bin/python3", image, "-c", PROBE,
                                    json.dumps(keys), str(self.boundary_epoch(agent))])
            if p.returncode != 0:
                raise RuntimeError((p.stderr or "").strip()[-200:] or f"exit {p.returncode}")
            data = json.loads(str(p.stdout).strip().splitlines()[-1])
            return data if isinstance(data, dict) else None
        return self._once(f"probe:{name}", read)


def _when(ts: float) -> str:
    return _dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else "never"


def _iso_ts(text: str) -> float:
    try:
        t = _dt.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    return t.timestamp()


def _settings_file(ctx: "Context", name: str) -> str:
    """Where to change an agent's settings on this machine: ``agents/<name>.local.yaml`` for an agent defined in the
    repo; for a person's agent added from People (F38), its own definition outside the repo
    (``~/.logos/people/agents/<name>.yaml``, clean install 12 Dec: the fix pointed at a .local.yaml in the repo)."""
    try:
        if ctx.rt.is_private(name):
            path = str(ctx.rt.definition_path(name))
            home = str(ctx.env.get("HOME") or "")
            return "~" + path[len(home):] if home and path.startswith(home.rstrip("/") + "/") else path
    except Exception:
        pass
    return f"agents/{name}.local.yaml"


def _up_fix(name: str) -> str:
    return f"scripts/logos-agent up {name} --no-model-load (recreates the sandbox; check it is idle first)"


# ── 1. OpenShell (F17) ────────────────────────────────────────────────────

def check_sandboxes(ctx: Context) -> List[Result]:
    """Each agent set up here has a Ready sandbox, and its live policy proves within the boundary."""
    phases = ctx.phases()
    if isinstance(phases, Exception):
        return [(FAIL, "OpenShell sandboxes", f"cannot list them: {phases}",
                 "is the OpenShell gateway up? openshell status")]
    out: List[Result] = []
    for name, agent, state in ctx.agents():
        label = f"Sandbox {name}"
        if isinstance(agent, Exception):
            where = _settings_file(ctx, name)
            fix = f"fix agents/{name}.yaml or its .local.yaml" if where.startswith("agents/") else f"fix {where}"
            out.append((FAIL, label, f"definition does not load: {agent}", fix))
            continue
        if state == "absent":
            out.append((SKIP, label, "not set up on this machine (no home volume)", ""))
            continue
        if state == "stopped":
            out.append((SKIP, label, "stopped on purpose", ""))
            continue
        if state == "no-sandbox":
            out.append((SKIP, label, "has no sandbox by design (sandbox: false; a noticeboard identity only)", ""))
            continue
        if state == "test-down":
            out.append((SKIP, label, "test agent: up only during a model test (scripts/logos-testing-ground)", ""))
            continue
        phase = phases.get(name, "Missing")
        if phase != "Ready":
            out.append((FAIL, label, f"sandbox is {phase}", _up_fix(name)))
            continue
        out.append(_prove_live(ctx, name, agent))
    return out


def _prove_live(ctx: Context, name: str, agent: Mapping[str, Any]) -> Result:
    label = f"Sandbox {name}"
    from gateway import agent_runtime
    if not (ctx.rt.repo / agent_runtime.BOUNDARY).exists():
        return FAIL, label, f"Ready, but there is no {agent_runtime.BOUNDARY} to prove it against", "git checkout the boundary file"
    p = ctx.rt.runner.run(["openshell", "policy", "get", name, "--base", "-o", "json"])
    try:
        policy = json.loads(str(p.stdout))["policy"]
    except (ValueError, KeyError, TypeError):
        return FAIL, label, "Ready, but its live policy could not be read", f"openshell policy get {name}"
    try:
        boundary = ctx.rt.boundary_doc(name, agent)
        with tempfile.TemporaryDirectory(prefix="logos-doctor-") as folder:
            result, why = ctx.rt.prove_docs(name, policy, boundary, Path(folder))
    except FileNotFoundError:
        return FAIL, label, "Ready, but openshell-prover is not installed", "install OpenShell 0.1.8 (it brings openshell-prover)"
    except ReadOnlyError:
        raise
    except Exception as exc:
        return FAIL, label, f"Ready, but the proof did not run: {exc}", f"openshell policy get {name}; see infra/agent-image/README.md"
    if result == "within_boundary":
        return OK, label, "Ready; live policy proven within the boundary", ""
    return FAIL, label, f"Ready, but its live policy is not proven within the boundary ({result or 'no result'}: {why})"[:400], \
        f"compare with infra/agent-image/boundary.yaml, then {_up_fix(name)}"


def check_prover(ctx: Context) -> Result:
    path = shutil.which("openshell-prover")
    if not path:
        return FAIL, "openshell-prover", "not found on PATH: no policy can be proven (F13), and up refuses to create agents", \
            "install OpenShell 0.1.8, which brings openshell-prover (infra/openshell/README.md)"
    return OK, "openshell-prover", path, ""


def check_network_approvals(ctx: Context) -> Result:
    net = ctx.sibling("network_approvals")
    path = net.store_path(ctx.env)
    label = "Network approvals"
    if not path.exists():
        return OK, label, "no approvals file yet (none given)", ""
    try:
        data = json.loads(path.read_text())
    except OSError as exc:
        return FAIL, label, f"{path} cannot be read: {exc.strerror}", f"check the owner and mode of {path}"
    except ValueError:
        return FAIL, label, f"{path} is not valid JSON", f"restore it from the backup, or move it aside (approvals are given again)"
    if not isinstance(data, dict):
        return FAIL, label, f"{path} is not a JSON object", "restore it from the backup"
    mode = stat.S_IMODE(path.stat().st_mode)
    agents = len(data.get("agents") or {})
    if mode & 0o077:
        return WARN, label, f"readable, {agents} agent(s), but mode {mode:04o}", f"chmod 600 {path}"
    return OK, label, f"readable, {agents} agent(s)", ""


# ── 2. Secrets (S7.3) ─────────────────────────────────────────────────────

def check_agent_secrets(ctx: Context) -> List[Result]:
    """Every Logos-managed secret in each running agent's home is a placeholder (when its switch is
    on), and each placeholder has its provider and real value on the host. No value is shown."""
    sec = ctx.sibling("agent_secrets")
    out: List[Result] = []
    providers_text = None
    for name, agent in ctx.running():
        label = f"Secrets {name}"
        probe = ctx.probe(name, agent)
        if isinstance(probe, Exception) or not probe or probe.get("env") is None:
            why = probe if isinstance(probe, Exception) else "no .env in its home volume"
            out.append((WARN, label, f"could not read its home volume: {why}", f"docker volume inspect logos-home-{name}"))
            continue
        if providers_text is None:
            p = ctx.rt.runner.run(["openshell", "provider", "list"])
            providers_text = str(p.stdout) if p.returncode == 0 else ""
        prefix = sec.provider_name(name, "")
        providers = {l.split()[0] for l in providers_text.splitlines()[1:] if l.split() and l.split()[0].startswith(prefix)}
        host = sec.load(ctx.env, name)
        switches = sec.switches(agent)
        placeholders, on_but_real, off_real, broken = [], [], [], []
        for secret, key in sec.SECRETS.items():
            kind = probe["env"].get(key, "none")
            if kind == "placeholder":
                if sec.provider_name(name, secret) not in providers or not host.get(key):
                    broken.append(secret)
                else:
                    placeholders.append(secret)
            elif kind == "real":
                (on_but_real if switches.get(secret) else off_real).append(secret)
        literal = (probe.get("config") or {}).get("literal_bearer") or 0
        summary = f"{len(placeholders)} placeholder(s)" + (f": {', '.join(placeholders)}" if placeholders else "")
        if broken:
            out.append((FAIL, label, f"placeholder without its provider or host value: {', '.join(broken)}",
                        f"scripts/logos-rotate status {name}; then {_up_fix(name)}"))
        if on_but_real:
            out.append((FAIL, label, f"still real values in its home although switched to placeholders: "
                        f"{', '.join(on_but_real)}", f"{_up_fix(name)} (docs/secrets.md, Rollout 2)"))
        if off_real and not (broken or on_but_real):
            # Placeholders not switched on for these (the default for the ones not yet proven, docs/secrets.md): what
            # the agent was built with, not a fault, so a note (13 Dec: a fresh install was told to set
            # credential_placeholders). Their tokens are then written in config.yaml too.
            out.append((OK, label, f"{summary}; real by choice or default (placeholders off): {', '.join(off_real)}"
                        + (f"; {literal} token(s) in config.yaml" if literal else "") + " (docs/secrets.md)", ""))
        if not (broken or on_but_real or off_real):
            if literal:
                out.append((WARN, label, f"{summary}; but {literal} literal token(s) in config.yaml", _up_fix(name)))
            else:
                out.append((OK, label, summary + "; no real values in its home", ""))
    if not out:
        out.append((SKIP, "Agent secrets", "no running agents", ""))
    return out


#: Host-side secret files (docs/secrets.md, inventory), under ~/.config/logos or ~/.logos.
HOST_SECRET_FILES = (
    "alert-text.key", ".jwt_secret", "push-vapid.pem", "voice-converse.token", "stt.token", "matrix.env",
    "advisor-matrix.json", "homelab-alerts-ingest-token", "advisor-dashboard-token", "advisor.env",
    "home-assistant", "calendar-readers.json", "github-changes-token", "docmost", "searxng-secret",
    "widgets.json", "models.env", ".env",
)
HOST_SECRET_GLOBS = ("calendar-*-password", "agent-secrets/*.env", "mail/*/*.json")


def _secret_dirs(ctx: Context) -> List[Path]:
    sec = ctx.sibling("agent_secrets")
    from gateway.local_config import get_logos_home
    dirs = [sec.config_dir(ctx.env), Path(ctx.env.get("LOGOS_HOME") or get_logos_home())]
    return [d for i, d in enumerate(dirs) if d not in dirs[:i]]


def check_secret_files(ctx: Context) -> Result:
    """Every host secret file Logos knows is 0600 (no group or other bits) and owned by this user;
    the agent store's folder is 0700."""
    uid = os.getuid()
    found, bad = 0, []
    for d in _secret_dirs(ctx):
        if not d.is_dir():
            continue
        paths = [d / n for n in HOST_SECRET_FILES] + [p for g in HOST_SECRET_GLOBS for p in sorted(d.glob(g))]
        for path in paths:
            try:
                st = path.lstat()
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            found += 1
            mode = stat.S_IMODE(st.st_mode)
            if mode & 0o077:
                bad.append(f"{path} is {mode:04o}")
            if st.st_uid != uid:
                bad.append(f"{path} is owned by uid {st.st_uid}")
        store = d / ctx.sibling("agent_secrets").STORE_DIR
        if store.is_dir():
            mode = stat.S_IMODE(store.stat().st_mode)
            if mode & 0o077:
                bad.append(f"{store}/ is {mode:04o}")
    label = "Host secret files"
    if bad:
        more = f" (+{len(bad) - 3} more)" if len(bad) > 3 else ""
        return FAIL, label, "; ".join(bad[:3]) + more, "chmod 600 each file (700 for agent-secrets/); chown it to the Logos user"
    if not found:
        return SKIP, label, "none found", ""
    return OK, label, f"{found} file(s), all owner-only", ""


# ── 3. The daily fresh conversation (F16) ─────────────────────────────────

def check_fresh_start(ctx: Context) -> List[Result]:
    """Per running agent with ``session_reset``: hermes has the reset on, the first chat message after
    the boundary (03:00) started a new conversation, and the 02:30 brain tidy (consolidate) ran.
    Only messages a person sent count (the probe leaves out hermes's delivery mirrors, and counts a message
    without the chat platform's id only when it was a turn the agent answered)."""
    out: List[Result] = []
    for name, agent in ctx.running():
        label = f"Fresh start {name}"
        reset = agent.get("session_reset") or {}
        if str(reset.get("mode", "none")) == "none":
            out.append((SKIP, label, "no session_reset in its definition", ""))
            continue
        probe = ctx.probe(name, agent)
        if isinstance(probe, Exception) or not probe:
            out.append((WARN, label, f"could not read its home volume: {probe}", f"docker volume inspect logos-home-{name}"))
            continue
        cfg = probe.get("config") or {}
        hour = int(reset.get("at_hour", 3) or 0)
        if not cfg.get("reset_plugin") or cfg.get("reset_mode") != str(reset.get("mode")):
            out.append((FAIL, label, "the daily reset is not in its config.yaml", _up_fix(name)))
            continue
        boundary = ctx.boundary_epoch(agent)
        s = probe.get("sessions") or {}
        con = _consolidate(probe, agent, ctx.now)
        if s.get("in_old_session"):
            out.append((WARN, label, f"{s['in_old_session']} message(s) since {hour:02d}:00 went to a conversation "
                        f"started before it; {con}", f"check the hermes-session-reset-policy plugin loads: openshell logs {name}"))
            continue
        if s.get("messages_since"):
            detail = f"new conversation since {hour:02d}:00 (started {_when(s.get('last_started') or 0)}); {con}"
        else:
            detail = (f"no chat message since {hour:02d}:00 ({_when(boundary)}) yet; "
                      f"last conversation started {_when(s.get('last_started') or 0)}; {con}")
        if con.startswith(("brain tidy failed", "brain tidy job missing")):
            fix = (_up_fix(name) + " (puts the job back)" if "missing" in con
                   else f"openshell logs {name}; after a model outage it reruns by itself")
            out.append((WARN, label, detail, fix))
        else:
            out.append((OK, label, detail, ""))
    if not out:
        out.append((SKIP, "Fresh start", "no running agents", ""))
    return out


def _iso_epoch(text: str) -> Optional[float]:
    try:
        at = _dt.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (at if at.tzinfo else at.replace(tzinfo=_dt.timezone.utc)).timestamp()


def _consolidate(probe: Mapping[str, Any], agent: Mapping[str, Any], now: Optional[float] = None) -> str:
    """What is known of the nightly brain tidy. Every ``logos-agent up`` (so most deploys) removes the
    managed jobs and makes them again under new ids, with no last run; and hermes keeps only its
    newest executions (about 1000: a few hours of the minute jobs). So "no run on record" for a job
    made since its last due time says nothing about last night, and is not reported as never run."""
    if not (agent.get("consolidation") or {}).get("enabled", True):
        return "brain tidy off"
    jobs = probe.get("jobs")
    if jobs is None:
        return "brain tidy unknown (no cron/jobs.json)"
    if "consolidate" not in jobs:
        return "brain tidy job missing"
    job = jobs.get("consolidate") or {}
    run = (probe.get("runs") or {}).get("consolidate")
    if not run and job.get("last_run"):               # the job's own record outlives the executions list
        status = str(job.get("last_status") or "")
        run = {"status": "completed" if status == "ok" else status or "unknown", "at": job["last_run"]}
    if not run:
        made, due = _iso_epoch(job.get("created") or ""), _iso_epoch(job.get("next_run") or "")
        if now is not None and made and due and now - made < 86400 and due > now:
            return (f"brain tidy not due since the agent was last set up ({_when(made)}; next {_when(due)}), "
                    "so last night's is not on record")
        return "brain tidy not run yet"
    when = run.get("at", "")[:16].replace("T", " ")
    if run.get("status") == "completed":
        return f"brain tidy ok {when}"
    return f"brain tidy failed ({run.get('status')}) {when}"


# ── 4. Services, deploy, disk, backup ─────────────────────────────────────

def _get_json(ctx: Context, url: str) -> Tuple[bool, Any]:
    """(answered, body as JSON or None). An HTTP error status still means it answered."""
    try:
        body = ctx.rt.runner.http(url, timeout=HTTP_TIMEOUT)
    except urllib.error.HTTPError:
        return True, None
    except ReadOnlyError:
        raise
    except Exception:
        return False, None
    try:
        return True, json.loads(body)
    except (ValueError, TypeError):
        return True, None


def _tcp(address: Tuple[str, int], timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection(address, timeout=timeout):
            return True
    except OSError:
        return False


def check_model_guard(ctx: Context) -> Result:
    mg = ctx.sibling("model_gateway")
    label = "Model guard"
    if mg.GUARD_CONTAINER not in ctx.containers():
        return SKIP, label, "not set up on this machine", ""
    url = f"http://{ctx.bind()}:{mg.GUARD_PORT}/guard/health"
    up, body = _get_json(ctx, url)
    if not up:
        return FAIL, label, "does not answer", f"docker logs {mg.GUARD_CONTAINER}; scripts/logos-models up"
    if isinstance(body, dict) and body.get("model_server_off"):
        since = body.get("off_since")
        return WARN, label, "up, but the model server is off" + (f" since {_when(float(since))}" if since else ""), \
            "start the model server (llama-swap) on the model machine"
    queue = (body or {}).get("queue") if isinstance(body, dict) else None
    # The guard says how many wait as a number (13 Dec: a list was assumed, and doctor broke whenever one waited).
    w = queue.get("waiting") if isinstance(queue, dict) else 0
    waiting = len(w) if isinstance(w, list) else w if isinstance(w, int) else 0
    return OK, label, "up; model server answering" + (f"; {waiting} waiting" if waiting else ""), ""


def check_embedder(ctx: Context) -> Result:
    eh = ctx.sibling("embed_host")
    label = "Embedder (logos-embed)"
    if eh.CONTAINER not in ctx.containers():
        return SKIP, label, "not set up on this machine", ""
    up, _ = _get_json(ctx, f"http://{ctx.bind()}:{eh.PORT}/health")
    if not up:
        return FAIL, label, "does not answer", f"docker logs {eh.CONTAINER}; then up an agent with a vault"
    return OK, label, "up", ""


SEARCH_BROKEN_RUN = 3        # searches in a row that went wrong: web search counts as not working


def check_web_search(ctx: Context) -> Result:
    """How the agents' last web searches went, as the reader counted them: no search is made here."""
    wh = ctx.sibling("web_host")
    label = "Web search"
    if wh.READER not in ctx.containers():
        return SKIP, label, "not set up on this machine", ""
    up, body = _get_json(ctx, f"http://{ctx.bind()}:{wh.PORT}/health")
    if not up:
        return FAIL, label, "the web reader does not answer", f"docker logs {wh.READER}; then up an agent with the web"
    h = body.get("search") if isinstance(body, dict) else None
    if not isinstance(h, dict) or not h.get("searches"):
        return OK, label, "up; no search since it started", ""
    silent = [str(e) for e in h.get("not_answering") or []]
    quiet = f"; not answering: {', '.join(silent)}" if silent else ""
    run = int(h.get("run") or 0)
    # One search without a word of it in the results can be a corrected spelling; two that went wrong in a row is the engines.
    if h.get("last") == "silent" or (h.get("last") == "unrelated" and run >= 2):
        what = "came back with nothing about the search" if h["last"] == "unrelated" else "found nothing, with engines not answering"
        run = max(run, 1)
        # Three in a row is no accident: the agents cannot search (the row in Settings › Health turns red, with its alert).
        return FAIL if run >= SEARCH_BROKEN_RUN else WARN, label, f"the last {'search' if run == 1 else f'{run} searches'} {what}" \
            + (f" ({_when(float(h['at']))})" if h.get("at") else "") + quiet, \
            f"docker logs {wh.SEARXNG}; the engines refuse automated searches at times (docs/web-reader.md)"
    return OK, label, f"up; {h.get('ok', 0)} of {h['searches']} searches answered" + quiet, ""


def check_calendar_origin(ctx: Context) -> List[Result]:
    """The household agent reads its people's calendars in full only on an origin ticket the calendar service can
    check (docs/calendar.md): its key must be the gateway's, and a household agent must have people under ``read``."""
    import hashlib
    ch = ctx.sibling("calendar_host")
    label = "Calendar service: household agent"
    if ch.SERVICE not in ctx.containers():
        return [(SKIP, label, "not set up on this machine", "")]
    host = ch.CalendarHost(ctx.rt)
    up, data = _get_json(ctx, f"http://{host.bind_address()}:{ch.SERVICE_PORT}/health")
    if not up or not isinstance(data, dict):
        return [(FAIL, label, "the calendar service does not answer", f"docker logs {ch.SERVICE}")]
    homes = data.get("household_people") or {}
    if not homes:
        return [(SKIP, label, "no household agent here", "")]
    want = host.origin_key()
    want = hashlib.sha256(bytes.fromhex(want)).hexdigest()[:8] if want else ""
    out: List[Result] = []
    if not want or data.get("origin_key") != want:
        out.append((FAIL, label + ": key", "the service's ticket key is not the gateway's: it reads its people's calendars "
                    "as busy times only", "scripts/logos-calendar up (or scripts/logos-deploy)"))
    else:
        out.append((OK, label + ": key", "the service checks origin tickets with the gateway's key", ""))
    empty = sorted(n for n, k in homes.items() if not k)
    out.append((WARN, label + ": people", f"{', '.join(empty)} has no one's calendar under read", "check its calendar.free_busy and "
                "Settings › Permissions › People's own calendars") if empty else (OK, label + ": people", "reads its people's calendars", ""))
    return out


def check_voice_notes(ctx: Context) -> Result:
    """Voice notes in chats (logos-voice, gateway/voice_host.py): not the house speaker, which check_voice covers."""
    vh = ctx.sibling("voice_host")
    label = "Voice notes (logos-voice)"
    if vh.CONTAINER not in ctx.containers():
        return SKIP, label, "not set up on this machine", ""
    up, _ = _get_json(ctx, f"http://{ctx.bind()}:{vh.PORT}/health")
    if not up:
        return FAIL, label, "does not answer", f"docker logs {vh.CONTAINER}; then up an agent with voice: true"
    return OK, label, "up", ""


def check_voice(ctx: Context) -> List[Result]:
    """The house speaker's services, only where they are switched on (~/.config/logos/speaker)."""
    out: List[Result] = []
    for module, label in (("tts_host", "Speaker voices (logos-tts)"), ("stt_host", "Speech to text (logos-stt)"),
                          ("wake_host", "Wake words (logos-wake)")):
        mod = ctx.sibling(module)
        try:
            conf = mod.settings(ctx.env)
        except Exception as exc:
            out.append((FAIL, label, f"settings: {exc}", "fix ~/.config/logos/speaker (docs/speaker.md)"))
            continue
        if conf is None:
            # The house speaker only (12 Dec: "voice is off" read as voice notes, which logos-voice was running).
            out.append((SKIP, label, "no house speaker on this machine", ""))
            continue
        bind = str(conf["bind"])
        address = ("127.0.0.1" if bind in ("0.0.0.0", "::") else bind, int(conf["port"]))
        if mod.CONTAINER not in ctx.containers():
            out.append((FAIL, label, "switched on, but there is no container", "up the household agent (docs/speaker.md)"))
        elif _tcp(address):
            out.append((OK, label, f"answering on port {address[1]}", ""))
        else:
            out.append((FAIL, label, f"not answering on port {address[1]}", f"docker logs {mod.CONTAINER}"))
    return out


def _home(ctx: Context) -> Path:
    return Path(ctx.env.get("HOME") or os.path.expanduser("~"))


def check_deploy(ctx: Context) -> Result:
    path = _home(ctx) / ".logos" / "deploy-status.json"
    label = "Last deploy"
    try:
        st = json.loads(path.read_text())
    except OSError:
        # A new install has never updated (12 Dec: a clean install was told to deploy before it had anything to
        # deploy): it runs what it was installed from. Settings › Updates says whether anything newer is waiting.
        return OK, label, "none yet: running the version installed", ""
    except ValueError:
        return WARN, label, f"{path} is not valid JSON", "read ~/.logos/deploy-output.txt"
    state = str(st.get("state") or "")
    after = str(st.get("after") or st.get("before") or "")[:8]
    when = str(st.get("finished") or st.get("started") or "")
    detail = f"{state or 'unknown'} {when}" + (f" at {after}" if after else "")
    if state == "done":
        return OK, label, detail, ""
    if state == "running":
        return WARN, label, f"running since {st.get('started') or '?'}", "wait for it, or see ~/.logos/deploy-output.txt"
    if state == "problems":
        return WARN, label, detail + " (finished with problems)", "read ~/.logos/deploy-output.txt"
    if state == "failed":
        err = str(st.get("error") or "")[:160]
        return FAIL, label, detail + (f": {err}" if err else ""), "read ~/.logos/deploy-output.txt, then scripts/logos-deploy"
    return WARN, label, detail, "read ~/.logos/deploy-output.txt"


def check_disk(ctx: Context) -> List[Result]:
    from gateway.local_config import get_logos_home
    places = [("/", "Disk /"), (str(get_logos_home()), "Disk LOGOS_HOME")]
    docker_root = "/var/lib/docker"
    if os.path.isdir(docker_root):
        places.append((docker_root, "Disk docker"))
    out, seen = [], set()
    for path, label in places:
        try:
            dev = os.stat(path).st_dev
        except OSError:
            continue
        if dev in seen:
            continue
        seen.add(dev)
        try:
            u = shutil.disk_usage(path)
        except OSError:
            continue
        free = u.free / u.total if u.total else 0
        detail = f"{u.free / 1024 ** 3:.1f} GB free of {u.total / 1024 ** 3:.0f} GB ({free:.0%} free)"
        if free < DISK_FAIL or u.free < DISK_FAIL_BYTES:
            out.append((FAIL, label, detail, "docker image prune; clear old logs and backups"))
        elif free < DISK_WARN:
            out.append((WARN, label, detail, "docker image prune; check what grew (du -sh)"))
        else:
            out.append((OK, label, detail, ""))
    return out


def _backup_dir(ctx: Context) -> Path:
    from gateway import backups              # the folder set in Settings › Backups comes first, as for the export
    value = backups.read_settings(_home(ctx)).get("folder") or ctx.env.get("LOGOS_BACKUP_DIR", "")
    if not value:
        try:
            for line in (_home(ctx) / ".logos" / ".env").read_text().splitlines():
                if line.strip().startswith("LOGOS_BACKUP_DIR="):
                    value = line.split("=", 1)[1].strip().strip("'\"")
        except OSError:
            pass
    return Path(value).expanduser() if value else _home(ctx) / "backup-export"


def check_backup(ctx: Context) -> Result:
    base = _backup_dir(ctx)
    prom = base / "logos_backup_export.prom"
    label = "Backup export"

    def read():
        try:
            for line in prom.read_text().splitlines():
                if line.startswith("logos_backup_export_last_success_timestamp_seconds "):
                    return float(line.split()[1])
            return 0.0
        except (OSError, ValueError, IndexError):
            return None
    ts = with_timeout(read, 5.0, "timeout")
    if ts == "timeout":
        return FAIL, label, f"{base} did not answer in 5 s", "is the backup share mounted? (docs/backups.md)"
    if ts is None:
        return WARN, label, f"never succeeded here (no {prom.name} in {base})", \
            "install the timer: infra/systemd/logos-backup-export.{service,timer} (docs/backups.md)"
    hours = (ctx.now - ts) / 3600
    detail = f"last success {_when(ts)} ({hours:.0f} h ago)"
    from gateway import backups              # the one rule, as Settings › Backups and the Backups widget have it
    state = backups.rule(ts, ctx.now)
    if state in (backups.FAILED, backups.NEVER):
        return FAIL, label, detail, "systemctl --user status logos-backup-export; journalctl --user -u logos-backup-export"
    if state == backups.LATE:
        return WARN, label, detail, "systemctl --user status logos-backup-export"
    if backups.where(base, _home(ctx) / ".logos") == backups.SAME_DISK:
        return WARN, label, f"{detail}; the backup is on the same disk as Logos", \
            "set LOGOS_BACKUP_DIR in ~/.logos/.env to another disk or a NAS share (docs/backups.md)"
    return OK, label, detail, ""


#: (section, check). A check returns one result or a list.
SECTIONS: List[Tuple[str, Callable[[Context], Any]]] = [
    ("OpenShell (F17)", check_prover),
    ("OpenShell (F17)", check_sandboxes),
    ("OpenShell (F17)", check_network_approvals),
    ("Secrets (S7.3)", check_agent_secrets),
    ("Secrets (S7.3)", check_secret_files),
    ("Fresh start (F16)", check_fresh_start),
    ("Services", check_model_guard),
    ("Services", check_embedder),
    ("Services", check_web_search),
    ("Services", check_calendar_origin),
    ("Services", check_voice_notes),
    ("Services", check_voice),
    ("Deploy and backups", check_deploy),
    ("Deploy and backups", check_disk),
    ("Deploy and backups", check_backup),
]


def make_context(env: Optional[Mapping[str, str]] = None) -> Context:
    from gateway import agent_runtime
    return Context(agent_runtime.AgentRuntime(runner=ReadOnlyRunner(agent_runtime.Completed),
                                              env=os.environ if env is None else env),
                   os.environ if env is None else env)


def run_all(ctx: Context) -> List[Tuple[str, Result]]:
    """Every check, as ``(section, result)``. A check that breaks is a FAIL of its own, never a crash."""
    out: List[Tuple[str, Result]] = []
    for section, check in SECTIONS:
        try:
            got = check(ctx)
        except ReadOnlyError as exc:
            got = (FAIL, check.__name__, f"refused a command that could change something: {exc}", "report this as a bug")
        except Exception as exc:
            got = (FAIL, check.__name__.replace("check_", "").replace("_", " "), f"check broke: {exc}"[:300],
                   "run again; if it stays, report it")
        for r in (got if isinstance(got, list) else [got]):
            out.append((section, r))
    return out
