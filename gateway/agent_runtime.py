"""Create, inspect and remove Logos v2 agents (OpenShell 0.1 sandboxes running hermes).

This is the logic behind ``scripts/logos-agent`` and
:class:`gateway.sandbox_backend.OpenShellBackend`. An agent is described by
``agents/<name>.yaml`` (plus an untracked ``agents/<name>.local.yaml``) and
has two labelled Docker volumes (docs/adr/0001):

  logos-home-<name>  -> /opt/data        hermes home (config, SOUL.md, memories, sessions)
  logos-brain-<name> -> /opt/data/brain   markdown vault

Every external effect (``docker``, ``openshell``, ``tar``, HTTP calls to
the model server, sleeping) goes through a :class:`Runner`, so tests drive
:class:`AgentRuntime` with a fake and never touch the real binaries.

This module deliberately imports nothing from the rest of ``gateway`` so the
CLI can load it by file path without importing the gateway package.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional, Protocol, Sequence, Union

import yaml

REPO = Path(__file__).resolve().parent.parent
SANDBOX_UID = "10000:10000"          # `hermes` in the logos-agent image
HELPER = "alpine:3"
GIT_HELPER = "alpine/git:latest"
LABELS = ["--label", "openshell.ai/sandbox-attachable=true",
          "--label", "openshell.ai/sandbox-attachable-workspace=default"]
# Plugins baked into the image (/opt/logos/plugins) are copied into the home on every start, so the
# running copy always matches the image. hermes loads plugins only from its home.
START = ("/opt/hermes/docker/stage2-hook.sh; "
         "if [ -d /opt/logos/plugins ]; then mkdir -p /opt/data/plugins && "
         "for p in /opt/logos/plugins/*/; do n=$(basename \"$p\"); rm -rf \"/opt/data/plugins/$n\"; "
         "cp -R \"$p\" \"/opt/data/plugins/$n\"; done; fi; "
         "exec hermes gateway run")
MEMORY_CHAR_LIMIT = 12000            # hermes default is 2,200; room for the brain index (at most INDEX_MAX of it,
                                     # infra/agent-jobs/brain_index.py) and the agent's own notes
# hermes ``compression.threshold``: the share of the context at which a chat is summarised. At hermes's default of 0.5
# (0.75 for a context under 512k, and never under 64,000 tokens) a personal agent with a ~50k fixed prompt had only
# 10-15k of conversation before every chat was summarised (11 Dec); the owner chose 0.8. gateway/model_fit.py COMPRESS_AT
# repeats the number (that module is stdlib-only); a test keeps them equal.
COMPRESS_AT = 0.8
# hermes refuses an agent whose context is under this ("below the minimum 64,000 required by Hermes Agent"), and every
# message then fails (13 Dec: plain llama.cpp at -c 65536 less the reply room gave 49,152). `up` stops before that.
HERMES_MIN_CONTEXT = 64_000
RESET_PLUGIN = "hermes-session-reset-policy"
# What a sub-agent may use (hermes ``delegation.*``): two at a time, three in one turn, each at most half the
# parent's model calls, stopped after ten minutes with no progress; one level only, no orchestrating children.
SUBAGENTS = {"max_concurrent_children": 2, "oneshot_max_children": 3, "max_iterations": 20, "child_timeout_seconds": 600,
             "max_spawn_depth": 1, "orchestrator_enabled": False}
# What marks a sub-agent's model requests for the model guard (gateway/model_guard.py SUB_MARK, a test checks they
# agree): hermes adds ``delegation.request_overrides`` to every request a child sends, and to no other.
SUB_MARK = "logos-sub"
# What says, in an agent's SOUL.md, that its plugins park a ``model_busy`` refusal (11 Dec; gateway/model_guard.py
# PARKS_MARK, a test checks they agree). Written by `up` together with the plugins that understand it, and by
# nothing else, so the model guard sends that refusal only to an agent that has them: one made before this has no
# mark and waits in the guard's line as it always did.
PARKS_MARK = "<!-- logos:parks -->"
# Logos' own hermes plugins (infra/agent-plugins/<name>/), copied into the home by `up`.
#: The mail tools let through the sandbox rule (gateway/mail_service.py TOOL_NAMES).
MAIL_TOOLS = ("mail_new", "mail_needs_reply", "mail_no_reply", "mail_search", "mail_read", "mail_thread", "mail_for_calendar",
              "mail_calendar_done", "mail_save_draft")   # mail_save_draft: E3 step 1, a draft saved, never sent
#: The advisor tools let through the sandbox rule (gateway/advisor_service.py TOOL_NAMES).
ADVISOR_TOOLS = ("ask_advisor", "advisor_answer", "advisor_budget", "request_more_budget")
SOUL_MAX_CHARS = 100_000           # hermes context_file_max_chars: about 25k tokens at most, a quarter of the 101k each agent has; `up` refuses a SOUL.md longer than this


def soul_max_chars(context_tokens: Any = 0) -> int:
    """The most characters an agent's SOUL.md may have: one for each token of the agent's context, and
    never under SOUL_MAX_CHARS. At about four characters a token that is a quarter of the context, so a model
    with a larger window allows more without anybody editing a number (7 Dec; a fixed 60,000 before)."""
    try:
        return max(SOUL_MAX_CHARS, int(context_tokens or 0))
    except (TypeError, ValueError):
        return SOUL_MAX_CHARS

MAX_TURNS = 40      # model calls in one task, any task (chat, voice, scheduled)
LOGOS_PLUGINS = ("logos-waitlist", "logos-voice", "logos-verified-only", "logos-matrix-flat", "logos-turn-time",
                 "logos-reactions", "logos-job-limits", "logos-media-batch", "logos-alert-text", "logos-vault", "logos-voice-tag",
                 "logos-speaker-chat", "logos-speaker-say", "logos-rename", "logos-household-words",
                 "logos-prefs", "logos-homelab", "logos-skills-library", "logos-fast-home", "logos-steer-guard",
                 "logos-reply-mention", "logos-job-where", "logos-thread-memory", "logos-web-confirm", "logos-panel",
                 "logos-buy-cards", "logos-origin", "logos-group-follow", "logos-data-fence")
#: In each agent's home: the chat accounts of every agent on this install (logos-group-follow: a message from one is
#: never passed to another agent). Written by `up` (:meth:`Runtime.agent_accounts`) and kept fresh by the household words sync.
AGENTS_FILE = "logos-agents.json"
# After reading the web, an action with outside effect waits for the person's yes (10 Dec;
# docs/web-confirm.md). One of LOGOS_PLUGINS, so its files are always in the agent's home; it is enabled only for an agent
# with the web tools whose definition or Settings page does not say ``web_confirm: false`` (:func:`web_confirm`).
WEB_CONFIRM_PLUGIN = "logos-web-confirm"
# 13 Dec: side panels (gateway/agent_panels.py, docs/panels.md): also always in the agent's home, enabled only for an agent in a
# sandbox with the web tools (where the offers it compares come from).
PANEL_PLUGIN = "logos-panel"
# The options a product search found reach the chat as cards even when the model left their links out (14 Dec;
# infra/agent-plugins/logos-buy-cards). Only for an agent with the web tools (find_product is one of them).
BUY_CARDS_PLUGIN = "logos-buy-cards"
PARKED_HELPER = "logos_parked.py"   # infra/agent-plugins/logos_parked.py: an agent tells Logos what it parked
NOTE_HELPER = "logos_note.py"       # infra/agent-plugins/logos_note.py, imported by the plugins above
MANAGED_JOBS = ("brain-commit", "brain-index", "vault-digest", "consolidate", "noticeboard-check", "noticeboard-urgent",
                "mail-calendar", "plan-kinds",
                "weekly-digest", "morning-briefing", "morning-briefing-weekend", "morning-briefing-check",
                "morning-briefing-weekend-check", "rerun-after-outage", "model-watch", "changes-daily",
                "changes-week", "changes-check", "lists-mirror", "thread-summaries",
                # Retired (one post now covers both): still listed so `up` removes them from sandboxes.
                "changes-homelab", "changes-logos", "changes-homelab-week", "changes-logos-week")
# Story DC2: the daily changes. One script under two names (it reads its own name): the day, and
# on Sundays the week. Each post covers both the agents (Logos) and the home servers (homelab).
CHANGES_SCRIPTS = ("changes_daily.py", "changes_week.py")
# What the household agent may call on the web reader: never search_web, read_page (W2, 30 Nov)
# or add_private_name.
HOUSEHOLD_READER_TOOLS = ["weather", "file_request", "recent_changes", "search_docs", "read_doc", "list_docs"]
HOME_TARGET = "/opt/data"
BRAIN_TARGET = "/opt/data/brain"
ANSI = re.compile(r"\x1b\[[0-9;]*m")
MISSING = "Missing"
ALL_LOCAL = "all.local.yaml"            # untracked overrides for every agent
# Sessions opened with `openshell sandbox exec` do not inherit the image ENV, so hermes CLI calls
# must be told where the agent's home is.
HERMES = "export HERMES_HOME=/opt/data; hermes"
CRON_CREATE = re.compile(re.escape(HERMES) + r" cron create --name (\S+)")
# hermes' own Python, for the one helper that uses its job store (carry_monitor_state.py: save, restore, origin).
HERMES_PY = "export HERMES_HOME=/opt/data; /opt/hermes/.venv/bin/python /opt/data/scripts/carry_monitor_state.py"
# _config_version marks the file as current for the pinned hermes (v0.23.1 = 53); without it
# hermes treats the file as pre-v12 and skips its config migrations. Bump with the image.
CONFIG_VERSION = 53

Data = Union[str, bytes]

# Each sandbox's ceiling (OpenShell --cpu / --memory). The VM has 4 cores and 8 GB; an agent
# normally uses well under 0.5 GB, so these only stop one runaway agent starving the others.
# Override per agent with `resources: {cpu: "1", memory: "1Gi"}` in its definition.
DEFAULT_LIMITS = {"cpu": "2", "memory": "2Gi"}


def delivery(agent: Mapping[str, Any]) -> str:
    """Where scheduled jobs send what they have to say: Matrix, else nowhere."""
    if (agent.get("matrix") or {}).get("enabled"):
        return "matrix"
    return "local"


def digest_schedule(agent: Mapping[str, Any], slot: int = 0) -> str:
    """When the weekly digest goes: the time chosen (Routines, the yaml), else Sunday 18:00 at the agent's slot."""
    return _sibling("agent_slots").job_schedule(agent, "weekly-digest", "0 18 * * 0", slot,
                                                (agent.get("digest") or {}).get("schedule"))


def briefing(agent: Mapping[str, Any]) -> Mapping[str, Any]:
    """The morning briefing settings, or {} when this agent sends none (story C4).

    On by default for a person's own agent (one with ``calendar.person``) that can reach its
    person on Matrix; never for the household agent."""
    cfg = agent.get("briefing") or {}
    person = ((agent.get("calendar") or {}).get("person"))
    if not cfg.get("enabled", bool(person)) or delivery(agent) == "local" or agent.get("role") == "household":
        return {}
    return {"weekdays": cfg.get("weekdays", "0 7 * * 1-5"), "weekends": cfg.get("weekends", "0 9 * * 0,6"),
            "speaker": bool(cfg.get("speaker")) and _sibling("speaker_say").speaks(agent)}


#: Voice V3.1: ``briefing: {speaker: true}`` also says a short version on the house speaker.
BRIEFING_SPOKEN = """

Also, after writing the briefing, call `say_on_speaker` once with a spoken version for the house speaker:
at most two short sentences, starting with your person's name: the weather and their first event
("Good morning Alex. Rain until noon; the dentist is at half past four."). Set `private: true` and
`person: {person}`. If it is not said, carry on: the written briefing above is what matters.
"""


def briefing_prompt(jobs_dir: Path, agent: Mapping[str, Any]) -> str:
    """The briefing's instructions, with the spoken version when ``briefing.speaker`` is on."""
    text = logos_job(Path(jobs_dir) / "morning_briefing.md")
    if briefing(agent).get("speaker"):
        person = str((agent.get("calendar") or {}).get("person") or "")
        text = text.rstrip() + "\n" + BRIEFING_SPOKEN.replace("{person}", person)
    return text


def context_problem(name: str, context: Any) -> str:
    """Why ``up`` must not start an agent with this context length (hermes would refuse every message), or ""."""
    try:
        ctx = int(context or 0)
    except (TypeError, ValueError):
        ctx = 0
    if ctx >= HERMES_MIN_CONTEXT:
        return ""
    return (f"{name}: its context is {ctx:,} tokens, under the {HERMES_MIN_CONTEXT:,} hermes needs, so every message "
            f"would fail. Give the model a window of at least 81,920 tokens (-c 81920 or more on llama.cpp), and set "
            f"model.context_length to 64,000 or more if Logos cannot read the window (docs/llama-swap.md)")


def changes_jobs(agent: Mapping[str, Any], slot: int = 0) -> list:
    """[(job, script, schedule)] for the daily changes, or [] (story DC2).

    Only for an agent with ``changes: {enabled: true}`` that can post to Matrix (the household
    agent, in the group chat). One post daily at 16:00 for both Logos and the homelab; the week's
    roll-up as one more post on Sundays at 16:10 (``weekly: false`` turns it off). ``changes-check``
    at 16:20 sends the plain list for any that did not go out. Those are the defaults: Routines can
    move the daily time, and the other two move with it. A time not chosen moves with the agent's slot
    (gateway/agent_slots.py), the fallback check with them, so it still comes after."""
    cfg = agent.get("changes") or {}
    if not cfg.get("enabled") or delivery(agent) == "local":
        return []
    slots = _sibling("agent_slots")
    at = lambda job, key, default: slots.job_schedule(agent, job, default, slot, cfg.get(key))
    jobs = [("changes-daily", "changes_daily.py", at("changes-daily", "daily", "0 16 * * *"))]
    if cfg.get("weekly", True):
        jobs += [("changes-week", "changes_week.py", at("changes-week", "week", "10 16 * * 0"))]
    check = cfg.get("check") or (agent.get("schedules") or {}).get("changes-check") or slots.shift("20 16 * * *", slot)
    return jobs + [("changes-check", "changes_check.py", check)]


def uses_lists(agent: Mapping[str, Any]) -> bool:
    """The agent works the shared lists in Home Assistant (house.domains includes todo)."""
    house = agent.get("house") or {}
    return bool(house.get("enabled")) and "todo" in (house.get("domains") or [])


def minutes_later(schedule: str, minutes: int = 15) -> Optional[str]:
    """``"0 7 * * 1-5"`` -> ``"15 7 * * 1-5"``; None unless minute and hour are plain numbers."""
    parts = schedule.split()
    if len(parts) != 5 or not (parts[0].isdigit() and parts[1].isdigit()):
        return None
    total = int(parts[1]) * 60 + int(parts[0]) + minutes
    if total >= 24 * 60:
        return None                      # would move to the next day: leave it without a check
    return " ".join([str(total % 60), str(total // 60)] + parts[2:])


def _sibling(module: str):
    """Load a module that sits next to this file, whether or not ``gateway`` is importable
    (the CLI loads this file by path)."""
    import importlib.util
    name = f"logos_{module}"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{module}.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop(name, None)      # not half-loaded: the next use shows the real error again
        raise
    return mod



# Logos's own model jobs carry this line. The logos-job-limits plugin refuses send_message in a job
# whose prompt has it (22 Nov: a person's weekly digest went to the household agent). Jobs a person set up in
# chat ("every Friday remind Sam's agent…") do not have it: that sending is the person's own ask.
LOGOS_JOB_MARK = "[Logos job: its reply goes to your person only; it sends nothing to anyone else.]"
# The one exception: the household agent's noticeboard check answers its own people's questions back to their agent
# (noticeboard_check_prompt). With this line too, followed by those people's agents, the plugin lets through a
# send_message of kind "answer" to an open question one of those agents asked it (as read_messages showed it in that
# same check), nothing else: not an answer to a reminder or a shared change, which wait on the people (1 Dec).
LOGOS_ANSWERS_MARK = "[Logos job may answer: kind \"answer\" on the noticeboard, to its own people's questions, from: "


def answers_mark(member_agents: Sequence[str]) -> str:
    """The mark line, naming the agents whose questions the check may answer."""
    return LOGOS_ANSWERS_MARK + ", ".join(member_agents) + ".]"


def logos_job(path: Path) -> str:
    return f"{LOGOS_JOB_MARK}\n\n{Path(path).read_text()}"


def digest_prompt(jobs_dir: Path, agent: Mapping[str, Any]) -> str:
    """The weekly digest's instructions. Only the household agent's is about the household (22 Nov:
    a line for it in everyone's instructions read, to a person's agent, like "send it to the household
    agent", and her week went there)."""
    text = logos_job(Path(jobs_dir) / "weekly_digest.md")
    if agent.get("role") == "household":
        # 22 Nov: the household's recap is about the household, never about one person.
        text += ('\nYou are the household agent and this goes to the household\'s chat: start with '
                 '"**The household\'s week, ...**" instead of "Your week". Include only what belongs to the '
                 'household: the house, the shared lists, shared plans and dates. Leave out anything about '
                 'one person alone (their memories, hobbies, health, work or plans), even if it reached you '
                 'from their agent.\n')
    return text

def mail_calendar(agent: Mapping[str, Any]) -> bool:
    """C6: dates in a person's new email become draft events, when switched on (mail: {calendar: true}) for an agent
    that reads its person's mail and has their calendar."""
    mail, cal = agent.get("mail") or {}, agent.get("calendar") or {}
    return bool(mail.get("enabled") and mail.get("person") and mail.get("calendar")
                and cal.get("enabled") and cal.get("person"))


def plan_kinds(agent: Mapping[str, Any]) -> bool:
    """Filling in what kind of plan (2 Dec): a person's agent for its person's own calendar, and the household
    agent for Household."""
    cal = agent.get("calendar") or {}
    return bool(cal.get("enabled") and (cal.get("person") or agent.get("role") == "household"))


def noticeboard_check_prompt(jobs_dir: Path, agent: Mapping[str, Any], member_agents: Sequence[str] = ()) -> str:
    """The noticeboard check's instructions. The household agent's report goes to the group chat, so a question
    one of its own people asked through their own agent is answered back to that agent instead, never posted in
    the group and never put to that person as a request to decide (a household request, 30 Nov: "it replied to me in the group
    chat, when there was no reason to"; and she was asked to answer her own question)."""
    text = logos_job(Path(jobs_dir) / "noticeboard_check.md")
    if agent.get("role") == "household" and member_agents:
        names = ", ".join(f"`{n}`" for n in member_agents)
        text += ("\n" + answers_mark(member_agents) + "\n"
                 "You are the household agent, and this report goes to the household's chat. One exception "
                 "to the rules above, for a **question** from " + names + " only: it is one of your own people "
                 "asking you, privately, through their own agent. Do not pass it on to the group and do not ask "
                 "anyone to decide it. Answer it yourself now. To find the answer you may read (read only) your "
                 "brain, the shared lists and the household calendar; for this question that is the one place "
                 "the \"no files, no brain pages, no searching\" rule above does not apply. Do not write, add, "
                 "change or file anything for it: no events, no list items, no brain pages. Then call "
                 "send_message once with kind \"answer\", reply_to its id, decision \"accepted\" and the answer "
                 "in plain words for that person. If you know nothing about it, say so in the answer. Their agent "
                 "passes it on to them privately. It does not appear in your report: if that was all that arrived, "
                 "reply with exactly [SILENT]. A reminder or a shared change from them still goes to the group as "
                 "above, and is not answered here (an answer to it would be refused).\n")
    return text


def mention_names(agent: Mapping[str, Any]) -> list:
    """The names that, typed after an @, ask this agent in a group: what Logos calls it, its wake name
    on the house speaker, and its Matrix name without the robot (logos-reply-mention plugin)."""
    mx = agent.get("matrix") or {}
    out: list = []
    for raw in (agent.get("display_name"), agent.get("speaker_name"), mx.get("display_name")):
        name = " ".join(re.sub(r"[^\w\s'.-]", " ", str(raw or "")).split()).replace(",", " ").strip()
        if len(name) > 1 and name.lower() not in (n.lower() for n in out):
            out.append(name)
    return out


class AgentRuntimeError(Exception):
    """A step failed; the message is what the CLI prints before exiting 1."""


@dataclass(frozen=True)
class Completed:
    """Result of one external command."""

    returncode: int = 0
    stdout: Data = ""
    stderr: Data = ""


class Runner(Protocol):
    """The only door to the outside world."""

    def run(self, argv: Sequence[str], *, input: Optional[Data] = None, text: bool = True) -> Completed:
        """Run ``argv`` capturing output (``str`` when ``text`` else ``bytes``)."""
        ...

    # Optional: ``run_env(argv, env)`` runs ``argv`` with extra environment variables (how a secret
    # reaches ``openshell provider create/update --credential KEY`` without ever being in argv).

    def call(self, argv: Sequence[str]) -> int:
        """Run ``argv`` attached to this process's stdio; return its exit code."""
        ...

    def http(self, url: str, *, data: Optional[bytes] = None,
             headers: Optional[Mapping[str, str]] = None, timeout: float = 10,
             method: Optional[str] = None) -> bytes:
        """GET ``url`` (POST when ``data`` is given, or ``method``) and return the body."""
        ...

    def sleep(self, seconds: float) -> None: ...


class SubprocessRunner:
    """Real :class:`Runner`: subprocess, urllib and time.sleep."""

    def run(self, argv, *, input=None, text=True):
        p = subprocess.run(list(argv), input=input, text=text, capture_output=True)
        return Completed(p.returncode, p.stdout, p.stderr)

    def run_env(self, argv, env):
        p = subprocess.run(list(argv), text=True, capture_output=True, env={**os.environ, **env})
        return Completed(p.returncode, p.stdout, p.stderr)

    def call(self, argv):
        return subprocess.call(list(argv))

    def http(self, url, *, data=None, headers=None, timeout=10, method=None):
        req = urllib.request.Request(url, data=data, headers=dict(headers or {}), method=method)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()

    def sleep(self, seconds):
        time.sleep(seconds)


# Routines (22 Nov): the built-in jobs people may change in the dashboard (Agents › Routines): the
# morning briefing, the weekly digest and the daily changes. Their choices are kept beside Logos's other
# state, outside git, and laid over each agent's definition whenever it is loaded, so a deploy keeps them.
ROUTINE_KEYS = ("briefing", "digest", "changes")
# One putting back of an agent's routine jobs at a time (7 Dec review: two quick changes ran side by side and could
# leave the digest twice, since each removed the old job and then made its own).
_ROUTINE_LOCKS: dict = {}
_ROUTINE_LOCKS_GUARD = threading.Lock()


def _routine_lock(name: str) -> threading.Lock:
    with _ROUTINE_LOCKS_GUARD:
        return _ROUTINE_LOCKS.setdefault(name, threading.Lock())


ROUTINE_JOBS = ("morning-briefing", "morning-briefing-check", "morning-briefing-weekend",
                "morning-briefing-weekend-check", "weekly-digest", "changes-daily", "changes-week", "changes-check")


def routines_file(env: Mapping[str, str]) -> Path:
    return Path(env.get("LOGOS_HOME") or Path(env.get("HOME") or Path.home()) / ".logos") / "routines.json"


def load_routines(env: Mapping[str, str]) -> dict:
    try:
        data = json.loads(routines_file(env).read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_routines(env: Mapping[str, str], name: str, choice: Mapping[str, Any]) -> dict:
    """Keep one agent's routine choices ({briefing: {...}, digest: {...}, changes: {...}})."""
    data = load_routines(env)
    mine = data.setdefault(name, {})
    for key, value in choice.items():
        if key in ROUTINE_KEYS and isinstance(value, dict):
            mine.setdefault(key, {}).update(value)
    path = routines_file(env)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True))
    os.replace(tmp, path)
    return mine


# F12 (30 Nov): an agent can be stopped without deleting it. OpenShell keeps the stopped sandbox,
# and Logos keeps a note that it was stopped on purpose (beside the routines, outside git), so revive at
# boot, a deploy or a model switch never brings it back: only `start` does.
def stopped_file(env: Mapping[str, str]) -> Path:
    return routines_file(env).with_name("stopped-agents.json")


def stopped_agents(env: Mapping[str, str]) -> dict:
    """``{name: {"by", "at"}}`` for the agents stopped on purpose."""
    try:
        data = json.loads(stopped_file(env).read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def set_stopped(env: Mapping[str, str], name: str, stopped: bool, by: str = "") -> None:
    data = stopped_agents(env)
    if stopped:
        data[name] = {"by": by, "at": int(time.time())}
    elif data.pop(name, None) is None:
        return
    path = stopped_file(env)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True))
    os.replace(tmp, path)


# F38: agents added from the dashboard (People › Add a person) are defined outside the repo, because
# their definitions name a person and the repo is public. The runtime reads them beside agents/.
def people_dir(env: Mapping[str, str]) -> Path:
    """Where the dashboard keeps the people it added: ``agents/`` (their definitions) and ``graveyard/``."""
    if env.get("LOGOS_PEOPLE_DIR"):
        return Path(env["LOGOS_PEOPLE_DIR"])
    return Path(env.get("LOGOS_HOME") or Path(env.get("HOME") or Path.home()) / ".logos") / "people"


def private_agents_dir(env: Mapping[str, str]) -> Path:
    return people_dir(env) / "agents"


def household_members(env: Mapping[str, str]) -> list:
    """The people added from the dashboard who joined the household agent, from their agents' definitions:
    ``[{"username", "display_name", "matrix_id", "calendar"}]``. Read straight from the files (never
    through ``load``), so loading the household agent cannot recurse."""
    out = []
    folder = private_agents_dir(env)
    for path in sorted(folder.glob("*.yaml")) if folder.is_dir() else []:
        if path.stem.endswith(".local"):
            continue
        try:
            agent = yaml.safe_load(path.read_text()) or {}
        except (OSError, yaml.YAMLError):
            continue
        person = agent.get("person") or {}
        if not isinstance(person, dict) or not person.get("household") or not person.get("username"):
            continue
        cal = agent.get("calendar") or {}
        out.append({"username": str(person["username"]).lower(),
                    "display_name": str(person.get("display_name") or person["username"]),
                    "matrix_id": str(person.get("matrix_id") or ""),
                    "calendar": bool(cal.get("enabled")) and cal.get("person") == person["username"]})
    return out


def join_household(agent: dict, members: Sequence[Mapping[str, Any]]) -> None:
    """Lay the dashboard-added members over the household agent's definition, as is done by hand for the
    first people: they become owners, may chat with it, and it reads their calendar."""
    for m in members:
        owners = agent.get("owners")
        if isinstance(owners, list) and m["username"] not in [str(o).lower() for o in owners]:
            agent["owners"] = [*owners, m["username"]]
        mx = agent.get("matrix")
        if isinstance(mx, dict) and m.get("matrix_id"):
            allowed = list(mx.get("allowed_users") or [])
            if m["matrix_id"] not in allowed:
                mx["allowed_users"] = [*allowed, m["matrix_id"]]
        cal = agent.get("calendar")
        if isinstance(cal, dict) and cal.get("enabled") and m.get("calendar"):
            busy = dict(cal.get("free_busy") or {})
            busy.setdefault(m["username"], m["display_name"])
            cal["free_busy"] = busy


def merge(base: dict, extra: Mapping[str, Any]) -> None:
    """Deep-merge ``extra`` into ``base``: nested mappings merge, anything else replaces."""
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            merge(base[k], v)
        else:
            base[k] = v


# An answer written into the chat as the model writes it (``streaming: true`` in an agent's definition; off unless
# set; docs/streaming.md). hermes sends the first words as a message, then edits that message (Matrix m.replace) as more
# arrive. Each edit is a whole new encrypted event carrying the answer so far, so they are kept few:
# - edit_interval: at most one edit every 1.5 s (hermes's own default is 0.8 s);
# - buffer_threshold: hermes also edits whenever the answer so far is at least this long, which for any answer past
#   a line means on every pass of its loop (20 a second); set out of reach, only the interval decides;
# - transport "edit": Matrix has no other; cursor none (hermes drops it for Matrix anyway).
STREAMING = {"enabled": True, "transport": "edit", "edit_interval": 1.5, "buffer_threshold": 1_000_000, "cursor": ""}


def streaming(agent: Mapping[str, Any]) -> bool:
    """Whether this agent's answers are written into the chat as they come (``streaming: true``; a switch, so a boolean)."""
    value = agent.get("streaming", False)
    if not isinstance(value, bool):
        raise AgentRuntimeError(f"{agent.get('name')}: streaming must be true or false, not {value!r}")
    return value


BUSY_INPUT_MODES = ("queue", "steer")        # not hermes's "interrupt": it loses the running request


def busy_input_mode(agent: Mapping[str, Any]) -> str:
    """What a message sent while the agent is still answering does: wait its turn, or steer the run."""
    mode = str(agent.get("busy_input_mode") or "queue")
    if mode not in BUSY_INPUT_MODES:
        raise AgentRuntimeError(f"{agent.get('name')}: busy_input_mode must be one of {', '.join(BUSY_INPUT_MODES)}, not {mode!r}")
    return mode


def panels(agent: Mapping[str, Any]) -> bool:
    """Whether the agent shows and reads side panels (infra/agent-plugins/logos-panel): a sandboxed agent with the web tools."""
    return _sibling("agent_panels").uses_panels(agent, bool(_sibling("web_host").uses_web(agent)))


def web_confirm(agent: Mapping[str, Any]) -> bool:
    """Whether this agent's actions with outside effect wait for a yes once a turn has read the web
    (infra/agent-plugins/logos-web-confirm): every agent with the web tools, unless ``web_confirm: false``."""
    return bool(_sibling("web_host").uses_web(agent)) and agent.get("web_confirm") is not False


def volumes(name: str) -> tuple[str, str]:
    """(home volume, brain volume) for agent ``name``."""
    return f"logos-home-{name}", f"logos-brain-{name}"


def parse_phases(listing: str) -> dict[str, str]:
    """Map sandbox name -> phase from ``openshell sandbox list`` output.

    The name is the first column and the phase the last; ANSI colour codes
    are stripped. The header row comes back too (``{"NAME": "PHASE"}``);
    callers look names up, so it is harmless.
    """
    phases: dict[str, str] = {}
    for line in ANSI.sub("", listing).splitlines():
        parts = line.split()
        if parts:
            phases.setdefault(parts[0], parts[-1])
    return phases


def mounts_config(name: str) -> dict:
    """The ``--driver-config-json`` payload mounting the agent's two volumes."""
    home, brain = volumes(name)
    return {"docker": {"mounts": [
        {"type": "volume", "source": home, "target": HOME_TARGET, "read_only": False},
        {"type": "volume", "source": brain, "target": BRAIN_TARGET, "read_only": False}]}}


# F13: the boundary every agent's policy is proven against before its sandbox is created.
BOUNDARY = "infra/agent-image/boundary.yaml"
PLACEHOLDER_HOST = "192.0.2.1"          # the Logos machine on the Docker bridge, in policy.yaml and boundary.yaml
BEYOND = "beyond_boundary"              # AgentRuntime.prove_docs: what the Logos-side checks found (not the prover's)


def _endpoints(rules: Mapping[str, Any]):
    for rule, body in rules.items():
        for e in (body or {}).get("endpoints") or []:
            yield rule, e


def _mcp_allowed(e: Mapping[str, Any]) -> tuple:
    """(methods, tools) an MCP endpoint lets through."""
    methods, tools = set(), set()
    for r in e.get("rules") or []:
        allow = (r or {}).get("allow") or {}
        methods.add(allow.get("method"))
        named = ((allow.get("tool") or {}).get("any")) or []
        if allow.get("method") == "tools/call" and not named:
            named = ["* (any tool)"]
        tools |= set(named)
    return methods, tools


#: How much each REST preset lets through, least first.
ACCESS_RANK = {"read-only": 0, "read-write": 1, "full": 2}


def unmodelled(e: Mapping[str, Any]) -> bool:
    """True for an endpoint openshell-prover 0.1.8 cannot reason about ("unsupported"): MCP, and REST
    with ``allow_encoded_slash`` (the Matrix rule)."""
    return e.get("protocol") == "mcp" or bool(e.get("allow_encoded_slash"))


def unmodelled_problems(policy: Mapping[str, Any], boundary: Mapping[str, Any]) -> list:
    """What in ``policy``'s rules goes beyond the rules of ``boundary`` the prover cannot model: a
    service the boundary has that way must be reached the same way and no further (MCP: only the
    methods, tools and versions listed; REST: no more than the boundary's preset). Empty when nothing
    does. Anything else to the same host and port counts too, since the prover sees those rules only
    as host:port."""
    known = {(e.get("host"), e.get("port")): e for _, e in _endpoints(boundary) if unmodelled(e)}
    problems = []
    for rule, e in _endpoints(policy):
        where = f"{e.get('host')}:{e.get('port')}"
        b = known.get((e.get("host"), e.get("port")))
        if b is None:
            if unmodelled(e):
                problems.append(f"{rule}: {where} as {e.get('protocol') or 'tcp'}, which the boundary does not have")
            continue
        if e.get("protocol") != b.get("protocol"):
            problems.append(f"{rule}: {where} may only be reached over {b.get('protocol')}")
        elif b.get("protocol") == "mcp":
            methods, tools = _mcp_allowed(e)
            b_methods, b_tools = _mcp_allowed(b)
            versions = set((e.get("mcp") or {}).get("versions") or []) - set((b.get("mcp") or {}).get("versions") or [])
            extra = sorted(str(x) for x in (methods - b_methods) | (tools - b_tools) | versions)
            if not e.get("rules"):
                extra.append("every method (no rules)")
            if extra:
                problems.append(f"{rule}: {', '.join(extra)} beyond the boundary")
        elif e.get("rules") or ACCESS_RANK.get(e.get("access"), 9) > ACCESS_RANK.get(b.get("access"), -1):
            problems.append(f"{rule}: {where} only with access {b.get('access')} and no further rules, as the boundary has it")
    return problems


def as_l4(policy: Mapping[str, Any]) -> dict:
    """A copy of ``policy`` with every endpoint the prover cannot model as plain host:port. That only
    widens the policy, so a proof that the copy is within a boundary holds for the policy too."""
    out = json.loads(json.dumps(policy))
    for _, e in _endpoints(out.get("network_policies") or {}):
        if unmodelled(e):
            for key in ("protocol", "mcp", "rules", "enforcement", "access", "allow_encoded_slash"):
                e.pop(key, None)
    return out


def step_label(cmd: Sequence[str]) -> str:
    """Words for a command that is taking a while (:class:`Progress`): image builds and pulls, the sandbox, the proof."""
    cmd = [str(c) for c in cmd]
    tag = next((cmd[i + 1] for i, c in enumerate(cmd[:-1]) if c == "-t"), "")
    if cmd[:2] == ["docker", "build"]:
        return f"building image {tag}".rstrip()
    if cmd[:2] == ["docker", "pull"] and len(cmd) > 2:
        return f"pulling image {cmd[2]}"
    if cmd[:2] == ["docker", "run"]:
        return f"starting {next((cmd[i + 1] for i, c in enumerate(cmd[:-1]) if c == '--name'), 'a container')}"
    if cmd[:3] == ["openshell", "sandbox", "create"]:
        return "creating the sandbox (the first time pulls its image)"
    if cmd[:1] == ["openshell-prover"]:
        return "proving the policy"
    return " ".join(cmd[:3])


class Progress:
    """12 Dec (fresh install): `scripts/logos-agent up` was silent for minutes while images were built and the sandbox
    started. When on (the CLI only; the gateway's restarts stay quiet), a command still running after ``first``
    seconds is named, again every ``every`` seconds, with the time since `up` began; and its end once named."""

    def __init__(self, on: bool = False, first: float = 5.0, every: float = 30.0, clock=time.monotonic):
        self.on, self.first, self.every, self.clock = on, first, every, clock
        self.t0 = clock()

    def begin(self) -> None:
        self.t0 = self.clock()

    def total(self) -> str:
        return _secs(self.clock() - self.t0)

    def say(self, line: str) -> None:
        if self.on:
            print(f"{line} [{self.total()}]", flush=True)

    def watch(self, label: str):
        """A context manager around one slow call."""
        return _Watch(self, label)


def _secs(s: float) -> str:
    s = int(s)
    return f"{s // 60}m{s % 60:02d}s" if s >= 60 else f"{s}s"


class _Watch:
    def __init__(self, progress: Progress, label: str):
        self.p, self.label, self.said = progress, label, False
        self.stop = threading.Event()
        self.thread: Optional[threading.Thread] = None

    def _run(self) -> None:
        wait = self.p.first
        while not self.stop.wait(wait):
            self.said = True
            self.p.say(f"  ... {self.label} ({_secs(self.p.clock() - self.start)} so far)")
            wait = self.p.every

    def __enter__(self):
        self.start = self.p.clock()
        if self.p.on:
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        if self.thread:
            self.thread.join()
        if self.said:
            self.p.say(f"  {self.label}: done in {_secs(self.p.clock() - self.start)}")
        return False


class AgentRuntime:
    """Operations on agents, with the repo root and all side effects injected."""

    progress = Progress()        # off; `scripts/logos-agent up` and `start` give theirs one that is on

    def __init__(self, repo: Union[str, Path, None] = None, runner: Optional[Runner] = None,
                 env: Optional[Mapping[str, str]] = None):
        self.repo = Path(repo) if repo is not None else REPO
        self.runner: Runner = runner or SubprocessRunner()
        self.env = os.environ if env is None else env
        self.jobs_dir = self.repo / "infra" / "agent-jobs"

    # ── plumbing ─────────────────────────────────────────────────────────

    def run(self, cmd, *, input=None, check=True) -> str:
        with self.progress.watch(step_label(cmd)):
            p = self.runner.run(cmd, input=input)
        if check and p.returncode != 0:
            raise AgentRuntimeError(
                f"command failed: {' '.join(cmd[:4])} ...\n{ANSI.sub('', p.stderr or p.stdout)[-800:]}")
        return ANSI.sub("", p.stdout)

    def secret(self, name: str, key: str) -> str:
        """The real value of one of agent ``name``'s secrets (E7): the host store, else its .env."""
        return _sibling("agent_secrets").lookup(self, name, key)

    # ── definitions ──────────────────────────────────────────────────────

    def definition_path(self, name: str) -> Path:
        """``agents/<name>.yaml`` in the repo, else the dashboard's own (F38: outside the repo)."""
        repo = self.repo / "agents" / f"{name}.yaml"
        if repo.exists():
            return repo
        private = private_agents_dir(self.env) / f"{name}.yaml"
        return private if private.exists() else repo

    def is_private(self, name: str) -> bool:
        """True when the agent was added from the dashboard (its definition is outside the repo)."""
        return self.definition_path(name).parent != self.repo / "agents"

    def defined(self) -> list[str]:
        """Names of every agent with a definition in ``agents/`` or added from the dashboard."""
        names = {p.stem for p in (self.repo / "agents").glob("*.yaml") if not p.stem.endswith(".local")}
        folder = private_agents_dir(self.env)
        if folder.is_dir():
            names |= {p.stem for p in folder.glob("*.yaml") if not p.stem.endswith(".local")}
        return sorted(names)

    def agent_accounts(self) -> list[str]:
        """The chat account (``@<name>-agent:server``) of every agent here that has chat on; ``[]`` when the chat server's
        name is not known. The one list that says which accounts are agents (not a pattern in a name)."""
        try:
            server = _sibling("matrix_host").MatrixHost(self).settings()["MATRIX_SERVER_NAME"]
        except Exception:
            return []
        out = []
        for name in self.defined():
            try:
                if ((yaml.safe_load(self.definition_path(name).read_text()) or {}).get("matrix") or {}).get("enabled"):
                    out.append(f"@{name}-agent:{server}")
            except Exception:
                continue
        return out

    def member_agents(self, name: str, agent: Mapping[str, Any]) -> list[str]:
        """For the household agent: the agents that belong to one of its people alone (each person's own)."""
        if agent.get("role") != "household":
            return []
        people = {str(o).lower() for o in agent.get("owners") or []}
        out = []
        for other in self.defined():
            if other == name:
                continue
            try:
                owners = [str(o).lower() for o in (self.load(other).get("owners") or [])]
            except Exception:
                continue
            if len(owners) == 1 and owners[0] in people:
                out.append(other)
        return out

    def _first_household_owners(self) -> list:
        """The first household agent's owners as written (its definition, its .local.yaml, the people who joined it
        from the dashboard), read without loading it, so loading any agent never loads another."""
        owners: list = []
        for path in (self.definition_path("household"), self.repo / "agents" / "household.local.yaml"):
            try:
                found = (yaml.safe_load(path.read_text()) or {}).get("owners") if path.exists() else None
            except (OSError, yaml.YAMLError):
                found = None
            if isinstance(found, list):
                owners = [str(o).lower() for o in found]
        return owners + [m["username"] for m in household_members(self.env)]

    def load(self, name: str, settings: bool = True) -> dict:
        path = self.definition_path(name)
        if not path.exists():
            raise AgentRuntimeError(f"no agent definition at {path}")
        agent = yaml.safe_load(path.read_text())
        # What its people chose in the dashboard (Agents › Settings, story E6), kept outside git
        # (gateway/agent_settings.py); under the .local.yaml files, so a hand edit there still wins.
        if settings:
            chosen = _sibling("agent_settings").overlay(self.env, name)
            fixed = (agent.get("matrix") or {}).get("display_name")
            was = agent.get("display_name")
            merge(agent, chosen)
            # A name its people chose is its name in the chats too (5 Dec: a renamed household agent's messages
            # still came from "Household"): it replaces a chat name fixed in the definition, robot kept.
            if fixed and chosen.get("display_name") and chosen["display_name"] != was:
                agent["matrix"]["display_name"] = f"{chosen['display_name']} \U0001F916"
        # Untracked overrides, so personal values (Matrix users and rooms) stay out of git:
        # agents/all.local.yaml applies to every agent (for example the model in use right now,
        # see `scripts/logos-models local use`), then agents/<name>.local.yaml to this one
        # (for an agent added from the dashboard, also <name>.local.yaml beside its definition).
        agents = self.repo / "agents"
        overlays = [agents / ALL_LOCAL, agents / f"{name}.local.yaml"]
        if path.parent != agents:
            overlays.append(path.with_suffix(".local.yaml"))
        for local in overlays:
            if local.exists():
                merge(agent, yaml.safe_load(local.read_text()) or {})
        # People added from the dashboard who joined the household (F38).
        # Only the first household's agent: another household's (F50) gets its people from Settings › Households.
        if agent.get("role") == "household":
            if str(agent.get("household_id") or "household") == "household":
                join_household(agent, household_members(self.env))
            _sibling("households").fit_owners(agent, self.env)
        # F50 phase 4: what its household's add-ons leave out (nothing without a households file).
        _sibling("households").apply_addons(agent, self.env, self._first_household_owners)
        # Last, what people chose for the routines in the dashboard (Agents › Routines).
        merge(agent, {k: v for k, v in (load_routines(self.env).get(name) or {}).items() if k in ROUTINE_KEYS})
        return agent

    # ── volumes ──────────────────────────────────────────────────────────

    def ensure_volume(self, vol: str) -> None:
        if self.runner.run(["docker", "volume", "inspect", vol]).returncode != 0:
            self.run(["docker", "volume", "create", *LABELS, vol])
            # A fresh volume is root-owned; the sandbox user must own it.
            self.run(["docker", "run", "--rm", "-v", f"{vol}:/v", HELPER, "chown", SANDBOX_UID, "/v"])

    def ensure_vault(self, vol: str) -> None:
        """Seed the brain volume from infra/brain-template (never overwriting) and make it a git repo."""
        t = self.runner.run(["tar", "-C", str(self.repo / "infra" / "brain-template"), "-c", "."], text=False)
        if t.returncode != 0:
            raise AgentRuntimeError("could not archive the brain template:\n" + _text(t.stderr)[-400:])
        # Unpack to a scratch dir, then copy without overwriting: files a person or the agent already
        # changed are never replaced, and files added to the template later still arrive.
        sh = ("mkdir -p /tmp/t && tar -x -C /tmp/t -f - && cd /tmp/t && find . -type f | while read f; do "
              '[ -e "/v/$f" ] || { mkdir -p "/v/$(dirname "$f")" && cp "$f" "/v/$f"; }; done; cd /v; '
              "git config --global --add safe.directory /v; "
              "[ -d .git ] || { git init -q -b main . && git add -A && "
              "git -c user.name=logos -c user.email=logos@localhost commit -q -m 'Start the brain'; }; "
              f"chown -R {SANDBOX_UID} /v")
        p = self.runner.run(["docker", "run", "--rm", "-i", "--entrypoint", "sh", "-v", f"{vol}:/v",
                             GIT_HELPER, "-c", sh], input=t.stdout, text=False)
        if p.returncode != 0:
            raise AgentRuntimeError("could not seed the brain volume:\n" + _text(p.stderr)[-400:])

    def put(self, vol: str, rel: str, content: str, mode: str = "0640") -> None:
        """Write a file into a volume through a helper container."""
        sh = (f'mkdir -p "$(dirname /v/{rel})" && cat > /v/{rel} && chown {SANDBOX_UID} /v/{rel} '
              f'&& chmod {mode} /v/{rel}')
        self.run(["docker", "run", "--rm", "-i", "-v", f"{vol}:/v", HELPER, "sh", "-c", sh], input=content)

    def get(self, vol: str, rel: str) -> str:
        # `docker run -v <name>` silently creates a missing volume (unlabelled and root-owned,
        # which OpenShell then refuses to mount), so never touch one that does not exist yet.
        if self.runner.run(["docker", "volume", "inspect", vol]).returncode != 0:
            return ""
        p = self.runner.run(["docker", "run", "--rm", "-v", f"{vol}:/v:ro", HELPER, "cat", f"/v/{rel}"])
        return p.stdout if p.returncode == 0 else ""

    # ── model, config, env ───────────────────────────────────────────────

    def ensure_model(self, model: Mapping[str, Any]) -> None:
        """LM Studio only: make sure the agent's model is loaded with the configured context length."""
        if model.get("provider") != "lmstudio":
            return
        lm = _sibling("local_models")
        try:
            pc = _sibling("model_pc")
            hold = "" if getattr(self, "load_anyway", False) else pc.load_hold(pc.config_path(self.env))
            if hold:
                print(f"model not loaded: {hold}")
                return
            window = lm.load_window(model)
            base = lm.server(model)
            if lm.ensure(self.runner.http, base, model["default"], window):
                where = "on llama-swap" if lm.kind(self.runner.http, base) == lm.LLAMA_SWAP else "in LM Studio"
                print(f"loaded {model['default']} {where} (context {window})")
        except urllib.error.HTTPError as e:
            # A server that answered "not found": plain llama.cpp has no list to load from (a note, not a warning);
            # llama-swap has no model by that id (docs/llama-swap.md: model.default is the id it serves).
            if e.code == 404 and lm.kind(self.runner.http, lm.server(model)) == lm.LLAMA_SWAP:
                print(f"warning: llama-swap serves no model called {model['default']!r}: set model.default to one of "
                      f"the ids in its /v1/models (docs/llama-swap.md)", file=sys.stderr)
            elif e.code == 404:
                print(f"model: the server at {lm.server(model)} is not LM Studio or llama-swap, so nothing is "
                      f"loaded from here; it serves the model it was started with")
            else:
                print(f"warning: could not check or load the model: {e}", file=sys.stderr)
        except Exception as e:
            print(f"warning: could not check or load the model in LM Studio: {e}", file=sys.stderr)

    def model_windows_file(self) -> Path:
        return Path(self.env.get("LOGOS_HOME") or Path(self.env.get("HOME") or Path.home()) / ".logos") / "model-windows.json"

    def context_for(self, name: str, agent: Mapping[str, Any], ask: bool = True) -> int:
        """The context length the agent runs with: set from the window the model server has loaded its model
        with, and its parallel slots (local_models.auto_context: one slot, the window less room for the reply;
        several, 3/4 of it), so hermes compresses against the real room, not a fixed guess.
        The last window and slots seen are remembered (~/.logos/model-windows.json) for a deploy while the
        model PC is off; with neither, the definition's ``context_length``. A size picked in Agents › Settings,
        or ``model.context_auto: false`` in the definition, keeps the definition's number. ``ask=False``
        (``--no-model-load``) uses only the remembered window and sends nothing to the model server.
        The number chosen is remembered too (``agent <name>``), for the Models page."""
        m = agent["model"]
        fixed = int(m["context_length"])
        lm = _sibling("local_models")
        base = lm.server(m)
        if not base:
            return fixed
        path, key = self.model_windows_file(), f"{base} {m['default']}"
        try:
            seen = json.loads(path.read_text())
            seen = seen if isinstance(seen, dict) else {}
        except (OSError, ValueError):
            seen = {}
        before = dict(seen)

        def keep(ctx: int) -> int:
            seen[f"agent {name}"] = ctx
            if seen != before:
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(json.dumps(seen, indent=1, sort_keys=True) + "\n")
                except OSError:
                    pass
            return ctx

        if m.get("context_auto") is False:
            return keep(fixed)
        if (_sibling("agent_settings").overlay(self.env, name).get("model") or {}).get("context_length"):
            return keep(fixed)
        fresh = lm.served_window(self.runner.http, base, str(m["default"])) if ask else 0
        if fresh:
            seen[key] = fresh
            # A slot count that cannot be read this time (an HTTP 500 mid-reload) keeps the last one seen.
            seen[f"{key} slots"] = lm.served_slots(self.runner.http, base, str(m["default"])) or seen.get(f"{key} slots", 0)
        window = fresh or int(seen.get(key) or 0)
        slots = int(seen.get(f"{key} slots") or 0)
        auto = lm.auto_context(window, slots)
        if not auto:
            return keep(fixed)
        rule = "less room for the reply, one slot" if slots == 1 else (
            f"3/4 of it, {slots} slots" if slots else "3/4 of it, slots not known")
        print(f"model: context {auto:,} for {name} ({window:,}-token window, {rule}"
              + ("" if fresh else ", the last seen") + ")")
        return keep(auto)

    def config_text(self, name: str, agent: Mapping[str, Any], noticeboard_token: str = "",
                    voice_token: str = "", calendar_token: str = "", web_token: str = "",
                    changes_token: str = "", house_token: str = "", mail_token: str = "",
                    advisor_token: str = "", alerts_token: str = "",
                    shape: Optional[Mapping[str, Any]] = None) -> str:
        """The hermes ``config.yaml`` written into the agent's home. ``noticeboard_token`` and
        ``voice_token`` are the agent's own tokens for those services (the file lives in its
        private home volume, next to ``.env``). ``shape``: what the household's permissions table takes out of the
        sandbox (gateway/permission_table.shape: tools no longer shown, plugins left out); None or
        empty, the file is exactly as without a table."""
        shape = shape or {}
        m = agent["model"]
        model = {"default": m["default"], "provider": m["provider"], "base_url": m["base_url"],
                 "context_length": int(m["context_length"])}
        mg = _sibling("model_gateway")
        if mg.uses_gateway(agent):
            # Through the model gateway: an OpenAI-compatible endpoint, the agent's own capped key.
            model = {"default": mg.gateway_model(agent), "provider": "custom",
                     "base_url": mg.ModelGateway(self).base_url(), "key_env": mg.KEY_ENV,
                     "context_length": int(m["context_length"])}
        # A photo sent in a chat goes to the model as an image (hermes image_routing: model.supports_vision
        # is read first), for a model that can see; hermes's catalog does not know LM Studio's models.
        if m.get("vision"):
            model["supports_vision"] = True
        cfg = {"_config_version": CONFIG_VERSION,
               "timezone": agent.get("timezone", "UTC"),
               "model": model}
        # When the model cannot be reached, say so after the normal three attempts (about
        # twenty seconds). hermes would otherwise keep trying in the background for some
        # eight more minutes, during which the person hears nothing.
        # hermes's own web and browser tools are off: an agent has no network of its own, so they can
        # only fail, and its built-in web_search would hide the web reader's tool. Searching goes
        # through the web reader (search_web), for the agents that have it.
        # A task ends after MAX_TURNS model calls (hermes's default is no limit): on 28 Nov a stuck scheduled
        # job read one empty note thousands of times and held the model for hours. A person's requests have
        # needed 14 at most, the jobs about 23.
        cfg["agent"] = {"auto_recovery_cycles": 0, "disabled_toolsets": ["web", "browser"], "max_turns": MAX_TURNS,
                        # No "⏳ Working — 3 min, iteration 1/40" message posted into the chat during a long turn
                        # (9 Dec: "maybe useful in a debug mode"): the chat's own "is thinking" line says how long
                        # and whether it waits its turn, and posts nothing.
                        "gateway_notify_interval": 0}
        # Sub-agents (hermes's delegate_task; 9 Dec): a child run with a fresh conversation, inside this same
        # sandbox, so it reaches nothing its parent cannot. Until 9 Dec the tool was on for every agent with hermes's
        # own limits: ten children at once, 250 model calls each (this agent's own cap is MAX_TURNS) and no time
        # limit, on a model that answers one request at a time. Now off unless the definition says
        # ``subagents: true``, and then held to SUBAGENTS: flat (a child never delegates), few, short, timed out.
        if agent.get("subagents") is True:
            # The queue knows a child's requests by this (they wait with scheduled work, behind people and the house
            # speaker) and whose they are: a child is given none of SOUL.md, so its requests carry no name otherwise.
            shown = " ".join(str(agent.get("display_name") or agent.get("name") or name).split())[:60]
            cfg["delegation"] = {**SUBAGENTS, "request_overrides": {"user": f"{SUB_MARK}:{shown}"}}
        else:
            cfg["agent"]["disabled_toolsets"].append("delegation")
        # Every tool in view: hermes otherwise hides MCP tools (calendar, noticeboard, web reader)
        # behind a tool_search step, which the local model often skips, so it never sees them.
        # Our agents have about a dozen MCP tools, so the extra context is small.
        cfg["tools"] = {"tool_search": {"enabled": "off"}}
        cfg["compression"] = {"threshold": COMPRESS_AT}
        # The whole SOUL.md, never cut: hermes caps context files at 20,000 characters for a 64k window
        # and drops the middle of a longer one (keeping 70% head, 20% tail), so rules vanished
        # silently once the shared rules passed it (20 Nov, 21.8k-23.8k). ~24k chars is ~6k tokens.
        cfg["context_file_max_chars"] = soul_max_chars((agent.get("model") or {}).get("context_length"))
        # Scheduled messages arrive as written: no "Cronjob Response: <name> (job_id: ...)" header and
        # "To stop or manage this job..." footer around them in the chat.
        # mirror_delivery: what a job sends to a chat is also written into that chat's session, so
        # the agent can see its own scheduled messages (a daily question, a reminder) when the
        # person answers them. hermes leaves this off by default.
        cfg["cron"] = {"wrap_response": False, "mirror_delivery": True}
        # Nothing in the sandbox may call home: no update checks, no model catalogue download.
        cfg["updates"] = {"check": False}
        cfg["model_catalog"] = {"enabled": False}
        # hermes's catalogue of AI models (names, context sizes, prices) comes from Logos's copy of
        # models.dev's (gateway/models_catalogue.py): its refresh every 4 h was refused and asked the
        # agent's people about models.dev (28 Nov). Same data; nothing leaves the sandbox.
        cfg["models_dev"] = {"url": self.models_catalogue_url()}
        # No "gateway shutting down / back online" messages to the person on every rebuild.
        if (agent.get("matrix") or {}).get("enabled"):
            # Scheduled messages (the daily question, the changes post, briefings) go straight into
            # the chat. hermes otherwise opens a "Hermes — <job>" thread for each once
            # cron.mirror_delivery is on (20 Nov, the changes post in the household's chat).
            cfg["platforms"] = {"matrix": {"gateway_restart_notification": False,
                                           "extra": {"cron_continuable_surface": "in_channel"}}}
            # One message per answer: which tools the agent is using goes to its log only, and
            # its "let me check..." text before a tool call is not sent as a message of its own.
            cfg["display"] = {"platforms": {"matrix": {
                "tool_progress": "log", "interim_assistant_messages": False}},
                # A message sent while the agent is still answering waits its turn ("queue"). hermes otherwise
                # interrupts the running answer for it, and that request is lost ("Add creme de
                # marron to the to-do list" on 20 Nov 13:25, cut off by the next item 30 s later).
                # An agent may choose "steer" (agents/<name>.yaml: busy_input_mode): the follow-up joins the run
                # in progress after its next step, without cancelling it (a correction reaches it; with no step
                # left, or a photo attached, it waits its turn as before). 23 Nov: "Quote*" waited 5 minutes.
                "busy_input_mode": busy_input_mode(agent),
                # No "⏩ Steered into current run (iteration 1/40)" or "Queued…" reply, nor hermes' one-time tip about
                # /busy commands (2 Dec: they made no sense in the chat): the dashboard already shows
                # "<agent> is thinking…", and the message still reaches the agent as before.
                "busy_ack_enabled": False}
            if streaming(agent):
                # The answer appears in the chat as it is written (docs/streaming.md). Only the answer's own words:
                # hermes sends the model's thinking down another path, shown only with show_reasoning, off here.
                # In the Matrix chat only: hermes's switch is for every platform, so its HTTP API (the house
                # speaker's path, gateway/voice_converse.py) is told no.
                cfg["streaming"] = dict(STREAMING)
                cfg["display"]["platforms"]["matrix"]["show_reasoning"] = False
                cfg["display"]["platforms"]["api_server"] = {"streaming": False}
        if agent.get("brain_index", True):
            cfg["memory"] = {"memory_char_limit": MEMORY_CHAR_LIMIT}
        cfg.setdefault("plugins", {"enabled": []})["enabled"].extend(
            p for p in LOGOS_PLUGINS if p not in (shape.get("plugins") or ())
            # only with the web tools, and not when switched off (web_confirm)
            and (p != WEB_CONFIRM_PLUGIN or (web_confirm(agent) and bool(web_token)))
            and (p != PANEL_PLUGIN or panels(agent))
            and (p != BUY_CARDS_PLUGIN or bool(_sibling("web_host").uses_web(agent))))
        reset = agent.get("session_reset")
        if reset and str(reset.get("mode", "none")) != "none":
            # hermes no longer resets conversations on a timer; the catalog plugin RESET_PLUGIN (baked into the
            # image) starts a fresh session on the first message after the daily boundary. 8 Dec: it is called by
            # logos-thread-memory (one of LOGOS_PLUGINS), which leaves threads out, so it is not enabled itself.
            cfg["session_reset"] = {k: reset[k] for k in ("mode", "at_hour", "idle_minutes") if k in reset}
        nb = _sibling("noticeboard_host")
        if nb.uses_noticeboard(agent) and noticeboard_token:
            # The only channel to other agents: two tools, send_message and read_messages.
            cfg.setdefault("mcp_servers", {})["noticeboard"] = {
                "url": nb.NoticeboardHost(self).url(),
                "headers": {"Authorization": f"Bearer {noticeboard_token}"}}
        ch = _sibling("calendar_host")
        if ch.uses_calendar(agent) and calendar_token:
            # The household's calendars, through the Logos calendar service (docs/calendar.md).
            cfg.setdefault("mcp_servers", {})["calendar"] = {
                "url": ch.CalendarHost(self).service_url(),
                "headers": {"Authorization": f"Bearer {calendar_token}"}}
        hh = _sibling("house_host")
        if hh.uses_house(agent) and house_token:
            # The lights, through the Logos house service (docs/house.md).
            cfg.setdefault("mcp_servers", {})["house"] = {
                "url": hh.HouseHost(self).url(),
                "headers": {"Authorization": f"Bearer {house_token}"}}
        alh = _sibling("alerts_host")
        if alh.uses_alerts(agent) and alerts_token:
            # The homelab's alerts and job notices, read only (docs/alerts.md).
            cfg.setdefault("mcp_servers", {})["homelab_alerts"] = {
                "url": alh.AlertsHost(self).url(),
                "headers": {"Authorization": f"Bearer {alerts_token}"}}
        ah = _sibling("advisor_host")
        if ah.uses_advisor(agent) and advisor_token:
            # Questions to Claude, each approved by the person first (docs/advisor.md).
            cfg.setdefault("mcp_servers", {})["advisor"] = {
                "url": ah.AdvisorHost(self).url(),
                "headers": {"Authorization": f"Bearer {advisor_token}"}}
        mh = _sibling("mail_host")
        if mh.uses_mail(agent) and mail_token:
            # The person's own email, through the Logos mail service (docs/mail.md).
            cfg.setdefault("mcp_servers", {})["mail"] = {
                "url": mh.MailHost(self).url(),
                "headers": {"Authorization": f"Bearer {mail_token}"}}
        wh = _sibling("web_host")
        if wh.uses_web(agent) and web_token:
            # Web search through the web reader, which filters what leaves the house (docs/web-reader.md).
            # Named logos_web: hermes groups an MCP server's tools under its name, and "web" is its own
            # (disabled) built-in web toolset.
            cfg.setdefault("mcp_servers", {})["logos_web"] = {
                "url": wh.WebHost(self).url(),
                "headers": {"Authorization": f"Bearer {web_token}"}}
        elif wh.uses_changes(agent) and changes_token:
            # Story FR1: the household agent reaches the reader only to file requests. Its changes
            # token gets file_request alone, from the reader and from the sandbox rule.
            cfg.setdefault("mcp_servers", {})["logos_web"] = {
                "url": wh.WebHost(self).url(),
                "headers": {"Authorization": f"Bearer {changes_token}"}}
        vh = _sibling("voice_host")
        if vh.uses_voice(agent) and voice_token:
            # Voice notes are turned into text by the shared voice service (docs/voice-notes.md).
            # hermes calls it as an OpenAI-style transcription endpoint.
            # echo_transcripts: post what was heard before the answer, so the person can check it was
            # understood. Off unless the agent's yaml or its Settings page ("Show what it heard") says `voice_echo: true`;
            # the agent's own `voice_transcripts` choice in /opt/data/voice-echo.json wins on each voice note.
            cfg["stt"] = {"enabled": True, "provider": "openai",
                          "echo_transcripts": bool(agent.get("voice_echo", False)),
                          "openai": {"api_key": voice_token, "base_url": vh.VoiceHost(self).base_url(),
                                     "model": "whisper-1"}}
        else:
            # Without the service a voice note cannot be understood; never fall back to
            # downloading a model inside the sandbox.
            cfg["stt"] = {"enabled": False}
        # Settings › Permissions (the restart flow): a server whose every tool a lowered cell takes away is left out,
        # and the others hide the tools that would only be refused (hermes: mcp_servers.<name>.tools.exclude).
        for server in shape.get("servers") or ():
            (cfg.get("mcp_servers") or {}).pop(server, None)
        for server, names in (shape.get("tools") or {}).items():
            if server in (cfg.get("mcp_servers") or {}) and names:
                cfg["mcp_servers"][server]["tools"] = {"exclude": list(names)}
        if "mcp_servers" in cfg and not cfg["mcp_servers"]:
            del cfg["mcp_servers"]
        return ("# Written by scripts/logos-agent; edit agents/%s.yaml instead.\n%s"
                % (name, yaml.safe_dump(cfg, sort_keys=False)))

    def soul_text(self, agent: Mapping[str, Any]) -> str:
        """The persona plus the shared rules every agent follows (brain filing, honesty)."""
        # The persona: the one its people wrote in the dashboard (E6), else the definition's soul: file.
        text = _sibling("agent_settings").own_soul(self.repo, self.env, agent).rstrip() + "\n\n"
        rn = _sibling("agent_rename")
        if (self.repo / "souls/_shared/name.md").exists():     # what it is called, and renaming itself
            text += rn.name_section(agent) + "\n"
            if rn.uses_rename(agent):
                text += (self.repo / "souls/_shared/name.md").read_text().rstrip() + "\n\n"
        if _sibling("agent_prefs").uses_prefs(agent) and (self.repo / "souls/_shared/morning.md").exists():
            text += (self.repo / "souls/_shared/morning.md").read_text().rstrip() + "\n\n"     # when its person's morning starts
        if _sibling("agent_prefs").uses_prefs(agent) and (self.repo / "souls/_shared/setup.md").exists():
            text += (self.repo / "souls/_shared/setup.md").read_text().rstrip() + "\n\n"       # set-up from the chat
        text += (self.repo / "souls/_shared/brain.md").read_text()
        if _sibling("skills_library").uses_library(agent) and (self.repo / "souls/_shared/skills.md").exists():
            text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/skills.md").read_text()   # look in the library first
        judgement = self.repo / "souls/_shared/judgement.md"   # checking facts, verifying, learning from mistakes
        if judgement.exists():
            text = text.rstrip() + "\n\n" + judgement.read_text()
        if _sibling("noticeboard_host").uses_noticeboard(agent):
            text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/noticeboard.md").read_text()
        if agent.get("vault", True) and (self.repo / "souls/_shared/vault.md").exists():
            text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/vault.md").read_text()       # files people send are kept (F47)
        if _sibling("network_approvals").enabled(agent) and (self.repo / "souls/_shared/network.md").exists():
            text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/network.md").read_text()   # E6: blocked sites ask
        if _sibling("voice_host").uses_voice(agent):
            text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/voice.md").read_text()
        if _sibling("speaker_say").speaks(agent) and (self.repo / "souls/_shared/speaker.md").exists():
            text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/speaker.md").read_text()   # V3.1
        if _sibling("calendar_host").uses_calendar(agent):
            text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/calendar.md").read_text()
        if _sibling("web_host").uses_web(agent):
            text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/web.md").read_text()
            if (self.repo / "souls/_shared/tables.md").exists():
                text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/tables.md").read_text()   # restaurant booking links
            if (self.repo / "souls/_shared/shopping.md").exists():
                text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/shopping.md").read_text()   # things to buy (Shopify)
            if panels(agent) and (self.repo / "souls/_shared/panels.md").exists():
                text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/panels.md").read_text()     # side panels (13 Dec)
        hh = _sibling("house_host")
        if hh.uses_house(agent):
            text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/house.md").read_text()
            if "switch" in ((agent.get("house") or {}).get("domains") or []) \
                    and (self.repo / "souls/_shared/switches.md").exists():
                text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/switches.md").read_text()
            if hh.has_vacuum(agent, self.env) and (self.repo / "souls/_shared/vacuum.md").exists():
                text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/vacuum.md").read_text()
                if hh.vacuum_notes(self.env):             # the presets this household named, never in git
                    text = text.rstrip() + "\n\n" + hh.vacuum_notes(self.env)
            if hh.has_devices(agent, self.env) and (self.repo / "souls/_shared/devices.md").exists():
                text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/devices.md").read_text()
            if uses_lists(agent) and (self.repo / "souls/_shared/lists.md").exists():
                text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/lists.md").read_text()
            notes = hh.config_dir(self.env) / hh.NOTES_FILE      # facts about this home, never in git
            if notes.exists() and notes.read_text().strip():
                text = text.rstrip() + "\n\n### About this home's lights\n\n" + notes.read_text().strip() + "\n"
        if _sibling("fast_home_api").uses_quick(agent) and (self.repo / "souls/_shared/routines.md").exists():
            text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/routines.md").read_text()   # 6 Dec
        if _sibling("alerts_host").uses_alerts(agent) and (self.repo / "souls/_shared/alerts.md").exists():
            text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/alerts.md").read_text()
        if _sibling("homelab_gate").uses_gate(agent) and (self.repo / "souls/_shared/homelab.md").exists():
            text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/homelab.md").read_text()   # F27: the gate only
        if self.connectors_of(agent) and (self.repo / "souls/_shared/connectors.md").exists():
            # Jellyseerr and Docmost spaces (docs/home-connectors.md): only where one is set up on this machine.
            text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/connectors.md").read_text()
        if _sibling("advisor_host").uses_advisor(agent) and (self.repo / "souls/_shared/advisor.md").exists():
            text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/advisor.md").read_text()
        if _sibling("mail_host").uses_mail(agent) and (self.repo / "souls/_shared/mail.md").exists():
            text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared/mail.md").read_text()
        wh = _sibling("web_host")
        docs = bool(wh.WebHost(self).docmost().get("DOCMOST_READ_ROOTS"))
        # The web reader: the weather anywhere; requests; what changed; the homelab docs.
        for part in ("weather.md", "requests.md", "changes.md", "docs.md"):
            if part == "docs.md" and not docs:
                continue
            if (wh.uses_web(agent) or wh.uses_changes(agent)) and (self.repo / "souls/_shared" / part).exists():
                text = text.rstrip() + "\n\n" + (self.repo / "souls/_shared" / part).read_text()
        hr = _sibling("house_rules")                 # what the household's admin wrote for all its agents
        house = hr.section(hr.of_agent(self, agent, _sibling("households")))
        if house:
            text = text.rstrip() + "\n\n" + house
        return text

    MATRIX_EXPORTED = ("MATRIX_HOMESERVER", "MATRIX_ACCESS_TOKEN", "MATRIX_USER_ID", "MATRIX_DEVICE_ID",
                       "MATRIX_ALLOWED_USERS", "MATRIX_E2EE_MODE", "MATRIX_HOME_ROOM",
                       "MATRIX_RECOVERY_KEY_OUTPUT_FILE", "MATRIX_RECOVERY_KEY", "MATRIX_REQUIRE_MENTION",
                       "MATRIX_SESSION_SCOPE", "LOGOS_MENTION_NAMES")
    MATRIX_RECOVERY_FILE = "matrix-recovery-key"      # in the home volume (/opt/data)

    def _matrix_env(self, agent: Mapping[str, Any], cur: dict, home: str = "") -> None:
        """The agent's Matrix account. Its login is kept under LOGOS_MATRIX_* so switching Matrix
        off (which removes what hermes reads) and on again reuses the same account and keys."""
        mx = agent.get("matrix") or {}
        for k in self.MATRIX_EXPORTED:
            cur.pop(k, None)
        if not mx.get("enabled"):
            return
        mh = _sibling("matrix_host")
        host = mh.MatrixHost(self)
        try:
            try:
                if host.up():
                    print("matrix: server started")
            except mh.AdminMissing as e:
                # The agents' own accounts need no admin (only a password reset or removing someone does): carry on.
                print(f"warning: matrix: {e}", file=sys.stderr)
            stored = {k[len("LOGOS_"):]: v for k, v in cur.items() if k.startswith("LOGOS_MATRIX_")}
            login = host.agent_login(agent["name"], stored)
        except (mh.MatrixError, TimeoutError, OSError) as e:
            raise AgentRuntimeError(f"matrix: {e}")
        for k, v in login.items():
            cur[f"LOGOS_{k}"] = v
        cur.update({k: v for k, v in login.items() if k != "MATRIX_PASSWORD"})
        cur["MATRIX_HOMESERVER"] = host.url()
        # Never an agent's account: an agent's message must not start a turn in another agent (logos-group-follow).
        accounts = {a.lower() for a in self.agent_accounts()}
        cur["MATRIX_ALLOWED_USERS"] = ",".join(str(u) for u in mx.get("allowed_users") or [] if str(u).lower() not in accounts)
        cur["MATRIX_E2EE_MODE"] = str(mx.get("e2ee", "required"))
        # In a room with more than two people, answer only when @mentioned (DMs always answer).
        cur["MATRIX_REQUIRE_MENTION"] = "true" if mx.get("require_mention", True) else "false"
        # A reply to the agent's own message, or its name typed as "@Home" without picking it from the list,
        # counts as an @mention too (logos-reply-mention plugin; the Matrix display name is read live there).
        cur["LOGOS_MENTION_NAMES"] = ",".join(mention_names(agent))
        # One conversation per room. hermes otherwise starts a thread, and a fresh session, for every
        # top-level message in a group room, so the household agent forgot the message before
        # ("Try again" -> "I don't have the context"). DMs are one session already.
        cur["MATRIX_SESSION_SCOPE"] = str(mx.get("session_scope", "room"))
        # M5: answer only messages from devices the person has verified (logos-verified-only plugin).
        cur["LOGOS_ONLY_VERIFIED_DEVICES"] = "1" if mx.get("verified_only") else "0"
        # Cross-signing recovery key, written once (0600) into the home volume, so a rebuilt
        # sandbox can prove it is the same device and still read encrypted history.
        cur["MATRIX_RECOVERY_KEY_OUTPUT_FILE"] = f"/opt/data/{self.MATRIX_RECOVERY_FILE}"
        # Once written, hand it back on every start so the agent re-proves its identity.
        recovery = self.get(home, self.MATRIX_RECOVERY_FILE).strip() if home else ""
        if recovery:
            cur["MATRIX_RECOVERY_KEY"] = recovery
        if mx.get("home_room"):
            cur["MATRIX_HOME_ROOM"] = str(mx["home_room"])
        try:
            if host.set_display_name(login["MATRIX_USER_ID"], login["MATRIX_ACCESS_TOKEN"],
                                     mh.agent_display_name(agent)):
                print(f"matrix: named {mh.agent_display_name(agent)}")
        except (mh.MatrixError, OSError) as e:          # a name is cosmetic: report, carry on
            print(f"matrix: could not set the display name: {e}")

    def alert_url(self) -> str:
        """Where an agent hands Logos its reply's words for the phone alert: the dashboard, on the
        Docker bridge (as the Matrix server reaches it for pushes)."""
        host = _sibling("matrix_host").MatrixHost(self).bind_address()
        return f"http://{host}:{os.environ.get('LOGOS_PORT') or '8091'}{_sibling('alert_text').PATH}"

    def rename_url(self) -> str:
        """Where an agent asks Logos for a new name (gateway/agent_rename.py): the dashboard, like the alerts."""
        return self.alert_url().replace(_sibling("alert_text").PATH, _sibling("agent_rename").PATH)

    def fast_home_url(self) -> str:
        """Where an agent's quick commands go first (gateway/fast_home_api.py): the dashboard, like the alerts."""
        return self.alert_url().replace(_sibling("alert_text").PATH, _sibling("fast_home_api").PATH)

    def parked_url(self) -> str:
        """Where every agent says what it has parked until the AI computer is back (gateway/parked_work.py)."""
        return self.alert_url().replace(_sibling("alert_text").PATH, _sibling("parked_work").PATH)

    def prefs_url(self) -> str:
        """Where a person's own agent reads and sets their morning (gateway/agent_prefs.py): the dashboard."""
        return self.alert_url().replace(_sibling("alert_text").PATH, _sibling("agent_prefs").PATH)

    def panels_url(self) -> str:
        """Where an agent shows and reads a side panel (gateway/agent_panels.py): the dashboard."""
        return self.alert_url().replace(_sibling("alert_text").PATH, _sibling("agent_panels").PATH)

    def connectors_of(self, agent: Mapping[str, Any]) -> list:
        """The connectors this agent gets tools for: those its household has set up, when it may use them
        (the household agent with the gate, a person's own agent). [] for anyone else, or when none is set up."""
        hg = _sibling("homelab_gate")
        return hg.connectors_set_up(hg.agent_env(self.env, agent)) if hg.uses_connectors(agent) else []

    def homelab_url(self) -> str:
        """Where the household agent reaches the homelab gate (gateway/homelab_gate.py): the dashboard, like the alerts."""
        return self.alert_url().replace(_sibling("alert_text").PATH, _sibling("homelab_gate").PATH)
    def skills_url(self) -> str:
        """Where an agent searches and takes the household's shared skills (gateway/skills_library.py): the dashboard."""
        return self.alert_url().replace(_sibling("alert_text").PATH, _sibling("skills_library").AGENT_PATH)

    def speaker_say_url(self) -> str:
        """Where an agent asks Logos to say something on the house speaker: the dashboard, like the alerts."""
        return self.alert_url().replace(_sibling("alert_text").PATH, _sibling("speaker_say").PATH)

    def models_catalogue_url(self) -> str:
        """Where hermes gets its catalogue of AI models: Logos's copy of models.dev's, on the dashboard."""
        return self.alert_url().replace(_sibling("alert_text").PATH, _sibling("models_catalogue").PATH)

    def env_file(self, agent: Mapping[str, Any], home: str) -> str:
        """Merge managed keys into the agent's .env, keeping secrets already stored there."""
        cur = dict(l.split("=", 1) for l in self.get(home, ".env").splitlines()
                   if "=" in l and not l.startswith("#"))
        # E7: what the sandbox's .env holds as a placeholder, and what only the host keeps (the Matrix
        # login), come back from the host store, so every value below is the real one.
        sec = _sibling("agent_secrets")
        host = sec.load(self.env, agent["name"])
        for k, v in list(cur.items()):
            if sec.is_placeholder(v):
                if host.get(k):
                    cur[k] = host[k]
                else:
                    del cur[k]
        # Also a secret with no line at all (moved to the host, the sandbox not started since), so a
        # placeholder secret keeps its value across `up`s instead of being made anew.
        for k in (*sec.HOST_ONLY, *sec.SECRETS.values()):
            if host.get(k) and not cur.get(k):
                cur[k] = host[k]
        # Telegram is no longer used: drop anything an older `up` stored, the bot token included.
        for key in [k for k in cur if k.startswith("TELEGRAM_")]:
            del cur[key]
        self._matrix_env(agent, cur, home)
        at = _sibling("alert_text")
        if (agent.get("matrix") or {}).get("enabled"):
            # Phone alerts for its replies say what it wrote (gateway/alert_text.py). The token is
            # worked out from its name, so it is the same on every `up`.
            cur[at.TOKEN_ENV] = at.token_for(agent["name"], self.env)
            cur[at.URL_ENV] = self.alert_url()
            cur["LOGOS_AGENT_NAME"] = agent["name"]
        else:
            for k in (at.TOKEN_ENV, at.URL_ENV, "LOGOS_AGENT_NAME"):
                cur.pop(k, None)
        ss = _sibling("speaker_say")
        if ss.speaks(agent):
            # Voice V3.1: it may speak up on the house speaker (gateway/speaker_say.py). Worked out from
            # its name, like the alert token, so it is the same on every `up`.
            cur[ss.TOKEN_ENV] = ss.token_for(agent["name"], key=at.key(self.env))
            cur[ss.URL_ENV] = self.speaker_say_url()
            cur["LOGOS_AGENT_NAME"] = agent["name"]
        else:
            cur.pop(ss.TOKEN_ENV, None)
            cur.pop(ss.URL_ENV, None)
        rn = _sibling("agent_rename")
        if rn.uses_rename(agent):
            # It may ask for a new name; its person confirms in Logos (gateway/agent_rename.py).
            cur[rn.TOKEN_ENV] = rn.token_for(agent["name"], key=at.key(self.env))
            cur[rn.URL_ENV] = self.rename_url()
            cur["LOGOS_AGENT_NAME"] = agent["name"]
        else:
            cur.pop(rn.TOKEN_ENV, None)
            cur.pop(rn.URL_ENV, None)
        fq = _sibling("fast_home_api")
        if fq.uses_door(agent):
            # Every agent in a sandbox reaches the door for its turn tickets (docs/turn-origin.md); the scope says
            # whether that is all (no lights, no timers).
            if fq.uses_quick(agent):
                cur.pop(fq.SCOPE_ENV, None)
            else:
                cur[fq.SCOPE_ENV] = "origin"
            # Quick commands (1 Dec): lights at once, with the agent's own house permissions (gateway/fast_home_api.py);
            # timers (2 Dec, gateway/timers_api.py) through the same door, for every agent.
            cur[fq.TOKEN_ENV] = fq.token_for(agent["name"], key=at.key(self.env))
            cur[fq.URL_ENV] = self.fast_home_url()
            cur["LOGOS_AGENT_NAME"] = agent["name"]
        else:
            cur.pop(fq.TOKEN_ENV, None)
            cur.pop(fq.URL_ENV, None)
            cur.pop(fq.SCOPE_ENV, None)
        pw = _sibling("parked_work")
        if pw.uses_parked(agent):
            # Every agent tells Logos what it parked until the AI computer is back (gateway/parked_work.py).
            cur[pw.TOKEN_ENV] = pw.token_for(agent["name"], key=at.key(self.env))
            cur[pw.URL_ENV] = self.parked_url()
            cur["LOGOS_AGENT_NAME"] = agent["name"]
        else:
            cur.pop(pw.TOKEN_ENV, None)
            cur.pop(pw.URL_ENV, None)
        ap = _sibling("agent_prefs")
        if ap.uses_prefs(agent):
            # One person's own agent reads and sets when their morning starts (gateway/agent_prefs.py).
            cur[ap.TOKEN_ENV] = ap.token_for(agent["name"], key=at.key(self.env))
            cur[ap.URL_ENV] = self.prefs_url()
            cur["LOGOS_AGENT_NAME"] = agent["name"]
        else:
            cur.pop(ap.TOKEN_ENV, None)
            cur.pop(ap.URL_ENV, None)
        ag = _sibling("agent_panels")
        if panels(agent):
            # Side panels (13 Dec): the agent shows a Compare beside the chat (gateway/agent_panels.py).
            cur[ag.TOKEN_ENV] = ag.token_for(agent["name"], key=at.key(self.env))
            cur[ag.URL_ENV] = self.panels_url()
            cur["LOGOS_AGENT_NAME"] = agent["name"]
        else:
            cur.pop(ag.TOKEN_ENV, None)
            cur.pop(ag.URL_ENV, None)
        hg = _sibling("homelab_gate")
        connectors = self.connectors_of(agent)
        if hg.uses_gate(agent) or connectors:
            # F27: its only way to the homelab, a fixed menu behind Logos's gate (gateway/homelab_gate.py).
            cur[hg.TOKEN_ENV] = hg.token_for(agent["name"], key=at.key(self.env))
            cur[hg.URL_ENV] = self.homelab_url()
            cur["LOGOS_AGENT_NAME"] = agent["name"]
            # The connectors with a config on this machine (docs/home-connectors.md): the plugin offers only their
            # tools, so a home without Jellyseerr spends no instructions on it. Names only, never where they are.
            cur[hg.CONNECTORS_ENV] = ",".join(connectors)
            if not cur[hg.CONNECTORS_ENV]:
                cur.pop(hg.CONNECTORS_ENV)
            # A person's own agent has the connectors and nothing of the menu: its plugin then offers no menu
            # tools. (The gate refuses the menu to it whatever its plugin offers: hg.ops_for.)
            cur[hg.CONNECTORS_ONLY_ENV] = "1"
            if hg.uses_gate(agent):
                cur.pop(hg.CONNECTORS_ONLY_ENV)
        else:
            cur.pop(hg.TOKEN_ENV, None)
            cur.pop(hg.URL_ENV, None)
            cur.pop(hg.CONNECTORS_ENV, None)
            cur.pop(hg.CONNECTORS_ONLY_ENV, None)
        sk = _sibling("skills_library")
        if sk.uses_library(agent):
            # The household's shared skills: search and take (gateway/skills_library.py).
            cur[sk.TOKEN_ENV] = sk.token_for(agent["name"], key=at.key(self.env))
            cur[sk.URL_ENV] = self.skills_url()
            cur["LOGOS_AGENT_NAME"] = agent["name"]
            # A skill store is set (gateway/skills_store.py): the plugin offers its two store tools. Never the address.
            if str(self.env.get(sk.STORE_ENV) or os.environ.get(sk.STORE_ENV) or "").strip():
                cur[sk.STORE_FLAG] = "1"
            else:
                cur.pop(sk.STORE_FLAG, None)
        else:
            cur.pop(sk.TOKEN_ENV, None)
            cur.pop(sk.URL_ENV, None)
            cur.pop(sk.STORE_FLAG, None)
        cur["TZ"] = cur["HERMES_TIMEZONE"] = agent.get("timezone", "UTC")
        cur.setdefault("API_SERVER_KEY", secrets.token_urlsafe(32))
        mg = _sibling("model_gateway")
        if mg.uses_gateway(agent):
            cur.setdefault(mg.KEY_ENV, "sk-bf-" + secrets.token_urlsafe(32))
            cur["LOGOS_MODEL_HEALTH_URL"] = mg.ModelGateway(self).health_url()   # D2: is the model server back?
        else:
            cur.pop("LOGOS_MODEL_HEALTH_URL", None)
        nb = _sibling("noticeboard_host")
        if nb.uses_noticeboard(agent):
            cur.setdefault(nb.TOKEN_ENV, secrets.token_urlsafe(32))
            cur["LOGOS_NOTICEBOARD_URL"] = nb.NoticeboardHost(self).url()
            cur["LOGOS_NOTICEBOARD_POLL_URL"] = nb.NoticeboardHost(self).poll_url()
        vh = _sibling("voice_host")
        if vh.uses_voice(agent):
            cur.setdefault(vh.TOKEN_ENV, secrets.token_urlsafe(32))
        else:
            cur.pop(vh.TOKEN_ENV, None)
        eh = _sibling("embed_host")
        if eh.uses_embed(agent):
            cur[eh.URL_ENV] = eh.EmbedHost(self).base_url()     # F47 phase 2: the vault searched by meaning
        else:
            cur.pop(eh.URL_ENV, None)
        ch = _sibling("calendar_host")
        if ch.uses_calendar(agent):
            cur.setdefault(ch.TOKEN_ENV, secrets.token_urlsafe(32))
            cur["LOGOS_CALENDAR_URL"] = ch.CalendarHost(self).service_url()     # for the briefing script
        else:
            cur.pop(ch.TOKEN_ENV, None)
            cur.pop("LOGOS_CALENDAR_URL", None)
        hh = _sibling("house_host")
        if hh.uses_house(agent):
            cur.setdefault(hh.TOKEN_ENV, secrets.token_urlsafe(32))
            cur["LOGOS_HOUSE_URL"] = hh.HouseHost(self).url()          # for the lists copy (lists_mirror.py)
        else:
            cur.pop(hh.TOKEN_ENV, None)
            cur.pop("LOGOS_HOUSE_URL", None)
        alh = _sibling("alerts_host")
        if alh.uses_alerts(agent):
            cur.setdefault(alh.TOKEN_ENV, secrets.token_urlsafe(32))
        else:
            cur.pop(alh.TOKEN_ENV, None)
        ah = _sibling("advisor_host")
        if ah.uses_advisor(agent):
            cur.setdefault(ah.TOKEN_ENV, secrets.token_urlsafe(32))
        else:
            cur.pop(ah.TOKEN_ENV, None)
        mh = _sibling("mail_host")
        if mh.uses_mail(agent):
            cur.setdefault(mh.TOKEN_ENV, secrets.token_urlsafe(32))
            cur[mh.URL_ENV] = mh.MailHost(self).url()                  # for the morning briefing's line
        else:
            cur.pop(mh.TOKEN_ENV, None)
            cur.pop(mh.URL_ENV, None)
        wh = _sibling("web_host")
        if wh.uses_web(agent):
            cur.setdefault(wh.TOKEN_ENV, secrets.token_urlsafe(32))
            cur[wh.WEATHER_ENV] = wh.WebHost(self).weather_url()
        else:
            cur.pop(wh.TOKEN_ENV, None)
            cur.pop(wh.WEATHER_ENV, None)
        if wh.uses_changes(agent):         # story DC1: a token that opens only /changes on the web reader
            cur.setdefault(wh.CHANGES_TOKEN_ENV, secrets.token_urlsafe(32))
            cur[wh.CHANGES_ENV] = wh.WebHost(self).changes_url()
        else:
            cur.pop(wh.CHANGES_TOKEN_ENV, None)
            cur.pop(wh.CHANGES_ENV, None)
        if wh.uses_web(agent) or wh.uses_changes(agent):   # pictures for file_request (logos-vault)
            cur[wh.ATTACH_ENV] = wh.WebHost(self).attach_url()
        else:
            cur.pop(wh.ATTACH_ENV, None)
        cur["GATEWAY_ALLOW_ALL_USERS"] = "false"
        return "".join(f"{k}={v}\n" for k, v in sorted(cur.items()))

    # ── inside the sandbox ───────────────────────────────────────────────

    def exec_argv(self, name: str, rest: Sequence[str]) -> list[str]:
        return ["openshell", "sandbox", "exec", "--name", name, "--no-tty", "--", *rest]

    def sbx(self, name: str, script: str, input: Optional[str] = None) -> str:
        # While ensure_jobs puts the managed jobs back, a job's old copies go just before its new one is made.
        replacing = (getattr(self, "_replacing", None) or {}).get(name)
        made = CRON_CREATE.match(script) if replacing is not None else None
        if made:
            for jid in replacing.pop(made.group(1), []):
                self.runner.run(self.exec_argv(name, ["sh", "-c", f"{HERMES} cron remove {jid}"]))
        p = self.runner.run(self.exec_argv(name, ["sh", "-c", script]), input=input)
        if p.returncode == 0 and "cron create" in script:
            self.record_job(name, script, input)
        return ANSI.sub("", p.stdout + p.stderr)

    def job_records(self):
        """Logos's record of each agent's jobs (gateway/job_records.py), beside the other origin files."""
        home = Path(self.env.get("LOGOS_HOME") or Path(self.env.get("HOME") or Path.home()) / ".logos")
        return _sibling("job_records").JobRecords(home)

    def record_job(self, name: str, script: str, input: Optional[str] = None) -> None:
        """The one place Logos makes a job (every ``hermes cron create`` goes through :meth:`sbx`): its record is written as
        installed, so it matches what runs. A job that cannot be read with certainty gets no record (and is then taken for
        another's: it is never taken for Logos's own by mistake). Never raises."""
        try:
            jr = _sibling("job_records")
            job = jr.parse_create(script, input)
            if job is not None and job["name"] in MANAGED_JOBS:
                self.job_records().set_own(name, job["name"], job["prompt"], job["schedule"], job["timezone"], job["script"],
                                           job["monitor_script"])
        except Exception as e:
            print(f"warning: a job record was not kept ({type(e).__name__})", file=sys.stderr)

    def logs(self, name: str, lines: int = 100, errors: bool = False) -> str:
        """The end of the agent's hermes log (``logs/agent.log`` in its home volume; ``errors``: ``logs/errors.log``),
        read from the volume, so it works whether or not the sandbox runs. What a failed chat reply points to."""
        home, _brain = volumes(name)
        if self.runner.run(["docker", "volume", "inspect", home]).returncode != 0:
            raise AgentRuntimeError(f"{name} has no home volume yet (scripts/logos-agent up {name} makes it)")
        rel = "logs/errors.log" if errors else "logs/agent.log"
        p = self.runner.run(["docker", "run", "--rm", "-v", f"{home}:/v:ro", HELPER,
                             "tail", "-n", str(max(1, int(lines))), f"/v/{rel}"])
        if p.returncode != 0:
            raise AgentRuntimeError(f"{name}: no {rel} yet (the agent has not run)")
        return p.stdout

    def exec(self, name: str, rest: Sequence[str]) -> int:
        """Run a command inside the sandbox on this process's stdio."""
        return self.runner.call(self.exec_argv(name, rest))

    def wait_api(self, name: str, tries: int = 60) -> bool:
        for _ in range(tries):
            if self.sbx(name, "curl -s -o /dev/null -w '%{http_code}' -m 3 "
                              "http://127.0.0.1:8642/health").strip().endswith("200"):
                return True
            self.runner.sleep(3)
        return False

    def created_at(self, name: str) -> float:
        """When agent ``name`` was created, for ordering slots: when its definition was added to git (agents/),
        else its file's time (one added from the dashboard)."""
        path = self.definition_path(name)
        if path.parent == self.repo / "agents":
            try:
                p = self.runner.run(["git", "-C", str(self.repo), "log", "--diff-filter=A", "--format=%at", "--",
                                     f"agents/{name}.yaml"])
                stamps = [int(x) for x in (p.stdout or "").split() if x.isdigit()] if p.returncode == 0 else []
                if stamps:
                    return float(min(stamps))
            except Exception:
                pass
        try:
            return path.stat().st_mtime
        except OSError:
            return float("inf")

    def slot(self, name: str, agent: Optional[Mapping[str, Any]] = None) -> int:
        """This agent's time slot for its routine work (gateway/agent_slots.py), given on first sight and kept.
        Agents first seen together (the first deploy with slots) are numbered household first, then by creation."""
        def candidates():
            role = lambda n: (agent if n == name and agent is not None else self.load(n)).get("role")
            try:
                names = {n for n in self.phases() if n in set(self.defined())} | {name}
            except Exception:
                names = {name}
            for n in sorted(names):
                try:
                    yield n, role(n) == "household", self.created_at(n)
                except Exception:
                    if n == name:
                        yield n, False, float("inf")
        return _sibling("agent_slots").assign(self.env, name, candidates)

    def briefing_times(self, name: str, agent: Mapping[str, Any]) -> dict:
        """``briefing(agent)`` with its times as they will run: each person's own, except that one which would go
        at the same minute as an earlier slot's agent's goes 3 minutes later."""
        brief = dict(briefing(agent))
        if not brief:
            return brief
        slots = _sibling("agent_slots")
        mine = self.slot(name, agent)
        earlier = sorted((s, n) for n, s in slots.load(self.env).items() if s < mine and n != name)
        taken: dict = {"weekdays": [], "weekends": []}
        for _s, other in earlier:
            try:
                theirs = self.briefing_times(other, self.load(other)) if other in self.defined() else {}
            except Exception:
                theirs = {}
            for key in taken:
                if theirs.get(key):
                    taken[key].append(theirs[key])
        for key in taken:
            brief[key] = slots.briefing_time(brief[key], taken[key])
        return brief

    def job_ids(self, name: str) -> dict[str, str]:
        """Map cron job name -> id from `hermes cron list`."""
        return dict(self.named_jobs(name))

    def named_jobs(self, name: str) -> list[tuple[str, str]]:
        """(cron job name, id) for every job `hermes cron list` shows, two of one name included."""
        out, last = [], None
        for line in self.sbx(name, f"{HERMES} cron list").splitlines():
            m = re.match(r"\s+([0-9a-f]{8,})\s+\[", line)
            if m:
                last = m.group(1)
            m = re.match(r"\s+Name:\s+(\S+)", line)
            if m and last:
                out.append((m.group(1), last))
                last = None
        return out

    def install_digest(self, name: str, agent: Mapping[str, Any], tz: str) -> None:
        """Sunday evening: what the brain learned this week, sent to the person (a routine)."""
        digest = agent.get("digest") or {}
        if digest.get("enabled", True) and delivery(agent) != "local":
            # Sunday evening: what the brain learned this week, sent to the person.
            self.sbx(name, f'{HERMES} cron create --name weekly-digest --workdir /opt/data/brain '
                           f'--timezone {tz} --deliver {delivery(agent)} --failure-deliver local '
                           f'"{digest_schedule(agent, self.slot(name, agent))}" "$(cat)"',
                     input=digest_prompt(self.jobs_dir, agent))

    def install_briefing(self, name: str, agent: Mapping[str, Any], tz: str) -> None:
        """The morning briefing and its fallback check (a routine)."""
        brief = self.briefing_times(name, agent)
        if brief:
            # Story C4: the day ahead, sent in the morning. The script puts today's weather and events
            # into the prompt; a morning missed while the machine was off is skipped, never sent late.
            prompt = briefing_prompt(self.jobs_dir, agent)
            for job, when in (("morning-briefing", brief["weekdays"]), ("morning-briefing-weekend", brief["weekends"])):
                self.sbx(name, f'{HERMES} cron create --name {job} --script briefing_today.py '
                               f'--workdir /opt/data/brain --timezone {tz} --catch-up off '
                               f'--deliver {delivery(agent)} --failure-deliver local "{when}" "$(cat)"',
                         input=prompt)
                # A quarter of an hour later, no model: if the briefing did not go out (the model
                # server busy or off), send the plain facts so a morning is never missed.
                check = minutes_later(when)
                if check:
                    self.sbx(name, f'{HERMES} cron create --name {job}-check --no-agent --script briefing_check.py '
                                   f'--timezone {tz} --catch-up off --deliver {delivery(agent)} '
                                   f'--failure-deliver local "{check}"')

    def install_changes(self, name: str, agent: Mapping[str, Any], tz: str) -> None:
        """What changed today and this week, in the group chat (a routine)."""
        for job, script, when in changes_jobs(agent, self.slot(name, agent)):
            # Story DC2: what changed in the homelab and in Logos, in the group chat. The script puts
            # the list into the prompt, or skips the model when nothing changed; changes-check sends
            # the plain list for any that did not go out. Missed while the machine was off: skipped.
            if job == "changes-check":
                self.sbx(name, f'{HERMES} cron create --name {job} --no-agent --script {script} '
                               f'--timezone {tz} --catch-up off --deliver {delivery(agent)} '
                               f'--failure-deliver local "{when}"')
            else:
                self.sbx(name, f'{HERMES} cron create --name {job} --script {script} --workdir /opt/data/brain '
                               f'--timezone {tz} --catch-up off --deliver {delivery(agent)} '
                               f'--failure-deliver local "{when}" "$(cat)"',
                         input=logos_job(self.jobs_dir / "changes_summary.md"))

    def refresh_routines(self, name: str) -> list:
        """Put the routine jobs back as the agent's definition and people's choices now say, without
        touching anything else (the dashboard calls this after a change). Returns the job names. One at a time per
        agent, reading the choices once it is its turn; every copy of a routine job goes (one left twice by an
        earlier fault included)."""
        with _routine_lock(name):
            agent = self.load(name)
            tz = agent.get("timezone", "UTC")
            self.sbx(name, f"{HERMES_PY} remember")     # their last runs, kept for the Routines page (7 Dec)
            for job, jid in self.named_jobs(name):
                if job in ROUTINE_JOBS:
                    self.sbx(name, f"{HERMES} cron remove {jid}")
            self.install_briefing(name, agent, tz)
            self.install_digest(name, agent, tz)
            self.install_changes(name, agent, tz)
            return sorted(j for j in self.job_ids(name) if j in ROUTINE_JOBS)

    def has_permission_job(self, agent: Mapping[str, Any], job: str) -> bool:
        """Whether this agent's definition gives it this routine at all (one of permission_table.JOB_CELLS' jobs)."""
        if job == "mail-calendar":
            return bool(mail_calendar(agent))
        if job == "plan-kinds":
            return bool(plan_kinds(agent))
        if job == "lists-mirror":
            return agent.get("role") == "household" and bool(uses_lists(agent))
        return False

    def install_permission_job(self, name: str, agent: Mapping[str, Any], job: str) -> bool:
        """Create one of the routines a permission can pause, when the agent's definition gives it. True when created."""
        if not self.has_permission_job(agent, job):
            return False
        tz = agent.get("timezone", "UTC")
        slots, slot = _sibling("agent_slots"), self.slot(name, agent)
        if job == "mail-calendar":
            # C6 (issue #93): every quarter of an hour a script asks the mail service whether new emails wait to be
            # looked at for dates; the model runs only when they do, proposes draft events, and tells the person.
            self.sbx(name, f'{HERMES} cron create --name mail-calendar '
                           f'--monitor-script mail_calendar_state.py --timezone {tz} '
                           f'--deliver {delivery(agent)} --failure-deliver local '
                           f'"{slots.job_schedule(agent, job, "*/15 * * * *", slot)}" "$(cat)"',
                     input=logos_job(self.jobs_dir / "mail_calendar.md"))
        elif job == "plan-kinds":
            # 2 Dec: an event saved without saying what kind of plan it is gets one from its title and
            # location. A script looks every quarter of an hour; the model runs only when a new one appears.
            self.sbx(name, f'{HERMES} cron create --name plan-kinds '
                           f'--monitor-script plan_kinds_state.py --timezone {tz} '
                           f'--deliver local --failure-deliver local '
                           f'"{slots.job_schedule(agent, job, "*/15 * * * *", slot)}" "$(cat)"',
                     input=logos_job(self.jobs_dir / "plan_kinds.md"))
        else:
            # The shared lists live in Home Assistant; a copy goes in the household brain. No model.
            self.sbx(name, f'{HERMES} cron create --name lists-mirror --no-agent --script lists_mirror.py '
                           f'--timezone {tz} --deliver local "{slots.job_schedule(agent, job, "*/15 * * * *", slot)}"')
        return True

    def sync_permission_jobs(self, name: str) -> dict:
        """The running agent's routines matched to the household's permissions table, at once and without setting the
        agent up again (4 Dec): a managed job a lowered cell leaves with nothing to do (permission_table.shape, its
        ``jobs``) is removed, and one whose cell was raised back is created again. ``{"paused": [...], "back": [...]}``:
        what this call changed. Raises AgentRuntimeError when the agent is not running (the routine then waits for its
        next restart, like a tool)."""
        agent = self.load(name)
        if self.is_stopped(name) or self.phase(name) != "Ready":
            raise AgentRuntimeError(f"{name} is not running")
        pt = _sibling("permission_table")
        off = set(pt.shape(pt.sandbox_levels(self.env, name),
                           "household" if agent.get("role") == "household" else "person")["jobs"])
        have = self.job_ids(name)
        out: dict = {"paused": [], "back": []}
        gone = [j for j in sorted(off) if j in have]
        back = [j for j in sorted(set(pt.JOB_NAMES) - off) if j not in have and self.has_permission_job(agent, j)]
        if gone or back:
            self.sbx(name, f"{HERMES_PY} save")          # what the monitor jobs last saw, kept for when one returns
        for job in gone:
            self.sbx(name, f"{HERMES} cron remove {have[job]}")
            out["paused"].append(job)
        for job in back:
            if self.install_permission_job(name, agent, job):
                out["back"].append(job)
        if back:
            self.sbx(name, f"{HERMES_PY} restore")
            self.sbx(name, f"{HERMES_PY} origin")
        left = self.job_ids(name) if gone or back else have
        if any(j in left for j in gone) or any(j not in left for j in out["back"]):
            raise AgentRuntimeError(f"{name}: its routines could not be changed")
        pt.note_routines(self.env, name)
        return out

    def ensure_jobs(self, name: str, agent: Mapping[str, Any], home: str, paused: Sequence[str] = ()) -> None:
        """Install the brain jobs: an hourly git commit (no model) and the nightly consolidation.
        ``paused``: the managed jobs the household's permissions table leaves out (gateway/permission_table.shape,
        its ``jobs``: a job whose subject the agent may no longer touch); they come back when the cell is raised."""
        for script in ("brain_commit.sh", "brain_inbox_state.sh", "brain_index.py", "memory_keep.py", "noticeboard_state.py", "noticeboard_peek.py",
                       "noticeboard_urgent.py", "briefing_today.py", "briefing_check.py",
                       "carry_monitor_state.py", "rerun_after_outage.py", "model_watch.py",
                       "changes_facts.py", "changes_check.py", "changelog_book.py", "lists_mirror.py", "vault_digest.py",
                       "mail_calendar_state.py", "plan_kinds_state.py", "thread_summaries.py"):
            self.put(home, f"scripts/{script}", (self.jobs_dir / script).read_text(), mode="0750")
        for script in CHANGES_SCRIPTS:
            self.put(home, f"scripts/{script}", (self.jobs_dir / "changes_facts.py").read_text(), mode="0750")
        if not self.wait_api(name):
            print("warning: hermes API did not come up; brain jobs not installed", file=sys.stderr)
            return
        # Keep what the monitor jobs last saw, or each re-created job wakes the model once for nothing.
        self.sbx(name, f"{HERMES_PY} save")
        # Each job is replaced one at a time, its old copies removed just before it is made again (13 Dec: all were
        # removed first, so for the minute the rest took the agent had only some of its jobs, and an `up` stopped
        # half-way, a gateway restart in the middle of People's restart of the household agent, left it so).
        old: dict = {}
        for job, jid in self.named_jobs(name):
            if job in MANAGED_JOBS:
                old.setdefault(job, []).append(jid)
        self._replacing = {**(getattr(self, "_replacing", None) or {}), name: old}
        try:
            self._make_jobs(name, agent, paused)
        finally:
            left = self._replacing.pop(name, {})
        for jid in [i for ids in left.values() for i in ids]:      # managed jobs this agent no longer has
            self.sbx(name, f"{HERMES} cron remove {jid}")
        self.sbx(name, f"{HERMES_PY} restore")
        # A job that speaks in the person's own chat gets that chat as its origin, so hermes writes what it sent into
        # that conversation and the agent knows what a reply is about (4 Dec; carry_monitor_state.py says why).
        self.sbx(name, f"{HERMES_PY} origin")
        have = self.job_ids(name)
        try:
            self.job_records().keep_own(name, set(have) | {j for j in (paused or ())})
        except Exception as e:
            print(f"warning: job records not tidied ({type(e).__name__})", file=sys.stderr)
        print("jobs: " + ", ".join(sorted(have)) if have else "warning: no cron jobs registered")
        if paused:
            print("jobs paused in Settings › Permissions: " + ", ".join(sorted(paused)))

    def _make_jobs(self, name: str, agent: Mapping[str, Any], paused: Sequence[str] = ()) -> None:
        """Every managed job of :meth:`ensure_jobs`, made (each replacing its old copies, see :meth:`sbx`)."""
        tz = agent.get("timezone", "UTC")
        con = agent.get("consolidation") or {}
        # Jobs that use the model run at this agent's own minutes (gateway/agent_slots.py), so the agents' routines
        # do not all queue for the one model at once; jobs that never call it keep their times.
        slots, slot = _sibling("agent_slots"), self.slot(name, agent)
        at = lambda job, default, explicit=None: slots.job_schedule(agent, job, default, slot, explicit)
        self.sbx(name, f'{HERMES} cron create --name brain-commit --no-agent --script brain_commit.sh '
                       f'--timezone {tz} --deliver local "0 * * * *"')
        if agent.get("brain_index", True):
            # Script only: refreshes the page list in built-in memory. New conversations pick it up.
            self.sbx(name, f'{HERMES} cron create --name brain-index --no-agent --script brain_index.py '
                           f'--timezone {tz} --deliver local "50 * * * *"')
            self.sbx(name, f"export HERMES_HOME=/opt/data LOGOS_MEMORY_CHAR_LIMIT={MEMORY_CHAR_LIMIT}; "
                           "python /opt/data/scripts/brain_index.py")
        if agent.get("vault", True):
            # Script only: a note in the brain for each file kept in the vault (F47 phase 1). Behind people's chats.
            self.sbx(name, f'{HERMES} cron create --name vault-digest --no-agent --script vault_digest.py '
                           f'--timezone {tz} --deliver local "{at("vault-digest", "*/10 * * * *")}"')
        if con.get("enabled", True):
            model = ""
            if con.get("model"):  # omitted: the job follows the agent's main model
                model = f'--model {con["model"]} --provider {con.get("provider", agent["model"]["provider"])} '
            self.sbx(name, f'{HERMES} cron create --name consolidate --monitor-script brain_inbox_state.sh '
                           f'--workdir /opt/data/brain --timezone {tz} --continuity --deliver local {model}'
                           f'"{at("consolidate", "0 3 * * *", con.get("schedule"))}" "$(cat)"',
                     input=logos_job(self.jobs_dir / "consolidate.md"))
        # 8 Dec: a summary of each thread quiet for an hour, for the agent when that thread's conversation starts
        # afresh (logos-thread-memory). Script only; it asks the model directly, once a thread.
        self.sbx(name, f'{HERMES} cron create --name thread-summaries --no-agent --script thread_summaries.py '
                       f'--timezone {tz} --deliver local "{at("thread-summaries", "*/15 * * * *")}"')
        self.install_digest(name, agent, tz)
        nbh = _sibling("noticeboard_host")
        if nbh.uses_noticeboard(agent):
            # Every ten minutes a script asks the noticeboard whether anything new is waiting. The
            # model runs only when it is, and what it reports goes to the person (or stays silent).
            # The schedules live in noticeboard_host, which also tells the noticeboard (when will it be read).
            # 7 Dec: noticeboard_peek.py puts what is new into the prompt before the model runs (a check's model
            # never called read_messages); it stays unread until the check has answered (logos-job-limits).
            deliver = delivery(agent)
            self.sbx(name, f'{HERMES} cron create --name noticeboard-check '
                           f'--monitor-script noticeboard_state.py --script noticeboard_peek.py --timezone {tz} '
                           f'--deliver {deliver} --failure-deliver local "{at("noticeboard-check", nbh.CHECK_SCHEDULE)}" "$(cat)"',
                     input=noticeboard_check_prompt(self.jobs_dir, agent, self.member_agents(name, agent)))
            # Every minute, no model: an urgent message is shown to the person at once.
            self.sbx(name, f'{HERMES} cron create --name noticeboard-urgent --no-agent '
                           f'--script noticeboard_urgent.py --timezone {tz} --deliver {deliver} '
                           f'--failure-deliver local "{nbh.URGENT_SCHEDULE}"')
        self.install_briefing(name, agent, tz)
        for job in ("mail-calendar", "plan-kinds"):
            if job not in paused:
                self.install_permission_job(name, agent, job)
        if _sibling("model_gateway").uses_gateway(agent):
            # Story D2: a digest or brain tidy that failed while the model server was off runs again when it is back.
            self.sbx(name, f'{HERMES} cron create --name rerun-after-outage --no-agent '
                           f'--script rerun_after_outage.py --timezone {tz} --deliver local "*/5 * * * *"')
            if agent.get("role") == "household" and delivery(agent) != "local":
                # The group chat hears when the model server is offline (over two minutes) and when it is back.
                self.sbx(name, f'{HERMES} cron create --name model-watch --no-agent --script model_watch.py '
                               f'--timezone {tz} --deliver {delivery(agent)} --failure-deliver local "* * * * *"')
        if "lists-mirror" not in paused:
            self.install_permission_job(name, agent, "lists-mirror")
        self.install_changes(name, agent, tz)

    # ── sandbox lifecycle ────────────────────────────────────────────────

    def phases(self) -> dict[str, str]:
        """Sandbox name -> phase for everything OpenShell knows about."""
        return parse_phases(self.run(["openshell", "sandbox", "list"], check=False))

    def phase(self, name: str) -> str:
        return self.phases().get(name, MISSING)

    def revive(self, wait_s: float = 600) -> list:
        """After this machine restarts, OpenShell leaves the sandboxes it had in Error, and they
        stayed down until someone ran `up` (the dev agent from 22 Nov's restart until 23 Nov).
        Waits for OpenShell to answer, then recreates each agent whose sandbox is in Error.
        An agent with no sandbox was taken down on purpose and stays down. Returns the names."""
        for _ in range(max(1, int(wait_s // 10))):
            out = self.run(["openshell", "sandbox", "list"], check=False)
            phases = parse_phases(out)
            if phases.get("NAME") == "PHASE" or "no sandboxes" in (out or "").lower():
                break                       # its list, not an error saying it is not up yet
            self.runner.sleep(10)
        else:
            print("revive: OpenShell did not answer; nothing done")
            return []
        revived = []
        for name in self.defined():
            if self.load(name).get("sandbox") is False or phases.get(name) != "Error":
                continue
            if self.is_stopped(name):       # F12: stopped on purpose, so it stays stopped
                print(f"revive: {name} was stopped on purpose; leaving it stopped", flush=True)
                continue
            print(f"revive: {name} was in Error after a restart; recreating it", flush=True)
            try:
                if self.up(name, reason="reboot") == 0:
                    revived.append(name)
            except AgentRuntimeError as e:
                print(f"revive: {name}: {e}", flush=True)
        return revived

    def is_stopped(self, name: str) -> bool:
        """True when agent ``name`` was stopped on purpose (F12) and not started since."""
        return name in stopped_agents(self.env)

    def wait_phase(self, name: str, phases: Sequence[str], tries: int = 60, every: float = 2) -> str:
        """Wait until the sandbox reaches one of ``phases`` (or the time runs out); its last phase."""
        ph = self.phase(name)
        for _ in range(tries):
            if ph in phases:
                break
            self.runner.sleep(every)
            ph = self.phase(name)
        return ph

    def tell_noticeboard(self, name: str) -> None:
        """After a stop or a start: the noticeboard learns who is stopped, so a message sent to a stopped
        agent says so rather than promising when it will be read. Best effort: never fails the stop."""
        try:
            nbh = _sibling("noticeboard_host")
            if nbh.uses_noticeboard(self.load(name)):
                nbh.NoticeboardHost(self).write_status()
        except Exception as e:                      # noqa: BLE001 - a stop must still stop
            print(f"noticeboard: could not note that {name} stopped or started ({e})", file=sys.stderr)

    def stop(self, name: str, by: str = "") -> str:
        """F12: stop the sandbox and keep it (``openshell sandbox stop``), unlike ``down``. The agent
        stays stopped, through restarts and deploys, until :meth:`start`. Returns its phase."""
        ph = self.phase(name)
        if ph == MISSING:
            raise AgentRuntimeError(f"{name} has no sandbox to stop (scripts/logos-agent up {name} creates one)")
        # The note first: a revive running meanwhile must already see that it was stopped on purpose.
        set_stopped(self.env, name, True, by)
        self.tell_noticeboard(name)
        if ph != "Stopped":
            self.run(["openshell", "sandbox", "stop", name])
            ph = self.wait_phase(name, ("Stopped", "Error", MISSING), tries=30)
        print(f"{name}: {ph}")
        return ph

    def start(self, name: str) -> int:
        """F12: start an agent again. A stopped sandbox is started as it was (``openshell sandbox
        start``); with no sandbox, or one that will not start, it is recreated with :meth:`up`.
        0 when it reaches Ready."""
        set_stopped(self.env, name, False)
        self.tell_noticeboard(name)
        ph = self.phase(name)
        if ph == "Ready":
            print(f"{name}: Ready (already running)")
            return 0
        if ph == "Stopped":
            p = self.runner.run(["openshell", "sandbox", "start", name])
            if p.returncode == 0:
                ph = self.wait_phase(name, ("Ready", "Error"))
                print(f"{name}: {ph}")
                if ph == "Ready":
                    return 0
            print(f"{name}: did not start as it was ({ph}); recreating it", flush=True)
        return self.up(name, reason="start")

    def policy_path(self, name: str, agent: Mapping[str, Any]) -> Path:
        """The policy file to create the sandbox with.

        The tracked policy carries documentation addresses. Several rules are filled in per agent
        (these and more below), in an untracked copy under ``.rendered/``, so real addresses never need committing:

        * ``lm_studio``: the agent's model endpoint. That is the model gateway when the agent
          uses it, otherwise ``model.base_url`` (usually set in the untracked ``.local.yaml``).
        * ``noticeboard``: the noticeboard's address, or removed when the agent is not on it.
        * ``voice``: the voice service's address, or removed when the agent has no voice.
        * ``embed``: the embedder's address (the vault searched by meaning), or removed without a vault.
        * ``calendar``: the calendar service's address, or removed when the agent has no calendar.
        * ``house``: the house service's address, or removed unless the agent has ``house`` on.
          Only the tools for its domains are let through.
        * ``models_catalogue``: the dashboard's copy of the models.dev catalogue, GET on that path only.
        * ``logos_net_*``: sites the agent's people always allowed (story E6, docs/network-approvals.md),
          from ``~/.config/logos/network-approvals.json``.
        """
        src = self.repo / agent["policy"]
        if not src.exists():
            return src
        policy = yaml.safe_load(src.read_text()) or {}
        rules = policy.get("network_policies") or {}
        before = json.dumps(rules, sort_keys=True)

        def point(rule: str, target: str, rest_rules: Optional[list] = None) -> None:
            url = urllib.parse.urlsplit(target)
            host, port = url.hostname, url.port or (443 if url.scheme == "https" else 80)
            for e in (rules.get(rule) or {}).get("endpoints") or []:
                e["host"], e["port"] = host, port
                if rest_rules is not None:      # exact methods and paths instead of a preset
                    e.pop("access", None)
                    e["rules"] = [{"allow": {"method": m, "path": p}} for m, p in rest_rules]
                try:
                    e["allowed_ips"] = [f"{ipaddress.ip_address(host)}/32"]
                except ValueError:
                    e.pop("allowed_ips", None)      # a hostname: nothing to pin

        model = agent.get("model") or {}
        mg = _sibling("model_gateway")
        if mg.uses_gateway(agent):
            # Behind the model gateway the agent talks only to the gateway, never to the model server itself.
            # Only the inference API: the gateway's admin and UI paths stay out of reach.
            point("lm_studio", mg.ModelGateway(self).base_url(),
                  rest_rules=[("GET", "/v1/**"), ("POST", "/v1/**")])
            point("model_health", mg.ModelGateway(self).health_url(), rest_rules=[("GET", "/guard/health")])
        elif model.get("provider") == "lmstudio":
            point("lm_studio", model["base_url"])
        if not mg.uses_gateway(agent):
            rules.pop("model_health", None)
        nb = _sibling("noticeboard_host")
        if nb.uses_noticeboard(agent):
            point("noticeboard", nb.NoticeboardHost(self).url())
            point("noticeboard_poll", nb.NoticeboardHost(self).poll_url())
        else:
            rules.pop("noticeboard", None)
            rules.pop("noticeboard_poll", None)
        mh = _sibling("matrix_host")
        if mh.uses_matrix(agent):
            point("matrix", mh.MatrixHost(self).url())
            if "alerts" in rules:          # the reply's words for the phone alert: that one path only
                point("alerts", self.alert_url(), rest_rules=[("POST", _sibling("alert_text").PATH)])
        else:
            rules.pop("matrix", None)
            rules.pop("alerts", None)
        ss = _sibling("speaker_say")
        if ss.speaks(agent) and "speaker_say" in rules:   # speaking up on the house speaker: that one path only
            point("speaker_say", self.speaker_say_url(), rest_rules=[("POST", ss.PATH)])
        else:
            rules.pop("speaker_say", None)
        rn = _sibling("agent_rename")
        if rn.uses_rename(agent) and "agent_rename" in rules:   # asking for a new name: that one path only
            point("agent_rename", self.rename_url(), rest_rules=[("POST", rn.PATH)])
        else:
            rules.pop("agent_rename", None)
        fq = _sibling("fast_home_api")
        if fq.uses_door(agent) and "fast_home" in rules:    # quick commands and turn tickets: that one path only
            point("fast_home", self.fast_home_url(), rest_rules=[("POST", fq.PATH)])
        else:
            rules.pop("fast_home", None)
        pw = _sibling("parked_work")
        if pw.uses_parked(agent) and "parked_work" in rules:     # what it parked until the AI computer is back: that one path only
            point("parked_work", self.parked_url(), rest_rules=[("POST", pw.PATH)])
        else:
            rules.pop("parked_work", None)
        ap = _sibling("agent_prefs")
        if ap.uses_prefs(agent) and "agent_prefs" in rules:      # its person's morning, event types and set-up: those three paths only
            point("agent_prefs", self.prefs_url(), rest_rules=[("POST", ap.PATH), ("POST", ap.CAL_PATH),
                                                               ("POST", _sibling("agent_setup").PATH)])
        else:
            rules.pop("agent_prefs", None)
        ag = _sibling("agent_panels")
        if panels(agent) and "agent_panels" in rules:            # showing and reading a side panel: that one path only
            point("agent_panels", self.panels_url(), rest_rules=[("POST", ag.PATH)])
        else:
            rules.pop("agent_panels", None)
        hg = _sibling("homelab_gate")
        # F27: the homelab gate, that one path only. A person's own agent has the rule too once a connector is
        # set up here: the same one path, where the gate lets it call the connectors and nothing else.
        if (hg.uses_gate(agent) or self.connectors_of(agent)) and "homelab_gate" in rules:
            point("homelab_gate", self.homelab_url(), rest_rules=[("POST", hg.PATH)])
        else:
            rules.pop("homelab_gate", None)
        sk = _sibling("skills_library")
        if sk.uses_library(agent) and "skills_library" in rules:   # the household's shared skills: that one path only
            point("skills_library", self.skills_url(), rest_rules=[("POST", sk.AGENT_PATH)])
        else:
            rules.pop("skills_library", None)
        if "models_catalogue" in rules:    # hermes's model catalogue, from Logos's copy: that one path only
            point("models_catalogue", self.models_catalogue_url(), rest_rules=[("GET", _sibling("models_catalogue").PATH)])
        vh = _sibling("voice_host")
        if vh.uses_voice(agent):
            point("voice", vh.VoiceHost(self).base_url(), rest_rules=[("POST", "/v1/audio/transcriptions")])
        else:
            rules.pop("voice", None)
        eh = _sibling("embed_host")
        if eh.uses_embed(agent) and "embed" in rules:
            point("embed", eh.EmbedHost(self).base_url(), rest_rules=[("POST", "/v1/embeddings")])
        else:
            rules.pop("embed", None)
        ch = _sibling("calendar_host")
        if ch.uses_calendar(agent):
            point("calendar", ch.CalendarHost(self).service_url())
        else:
            rules.pop("calendar", None)
        hh = _sibling("house_host")
        if hh.uses_house(agent) and "house" in rules:
            point("house", hh.HouseHost(self).url())
            domains = hh.agent_settings(agent)["domains"]
            tools = ([t for t in ("list_lights", "set_lights") if "light" in domains]
                     + [t for t in ("list_scenes", "activate_scene") if "scene" in domains]
                     + [t for t in ("list_switches", "set_switches") if "switch" in domains]
                     + [t for t in hh.VACUUM_TOOLS if hh.has_vacuum(agent, self.env)]     # only with a robot set up here
                     + [t for t in hh.DEVICE_TOOLS if hh.has_devices(agent, self.env)]    # only when turned on here
                     + [t for t in ("list_items", "add_items", "change_item", "move_item", "tick_items", "remove_items", "create_list") if "todo" in domains]
                     # a person's own agent also moves and deletes their personal lists (28 Nov)
                     + [t for t in ("move_list", "delete_list") if "todo" in domains and hh.list_owner(agent)])
            for e in rules["house"].get("endpoints") or []:
                e["rules"] = [{"allow": {"method": m}} for m in
                              ("initialize", "notifications/initialized", "ping", "tools/list")] + [
                    {"allow": {"method": "tools/call", "tool": {"any": tools}}}]
        else:
            rules.pop("house", None)
        alh = _sibling("alerts_host")
        if alh.uses_alerts(agent) and "homelab_alerts" in rules:
            point("homelab_alerts", alh.AlertsHost(self).url())
            for e in rules["homelab_alerts"].get("endpoints") or []:
                e["rules"] = [{"allow": {"method": m}} for m in
                              ("initialize", "notifications/initialized", "ping", "tools/list")] + [
                    {"allow": {"method": "tools/call", "tool": {"any": list(alh.TOOLS)}}}]
        else:
            rules.pop("homelab_alerts", None)
        ah = _sibling("advisor_host")
        if ah.uses_advisor(agent) and "advisor" in rules:
            point("advisor", ah.AdvisorHost(self).url())
            for e in rules["advisor"].get("endpoints") or []:
                e["rules"] = [{"allow": {"method": m}} for m in
                              ("initialize", "notifications/initialized", "ping", "tools/list")] + [
                    {"allow": {"method": "tools/call", "tool": {"any": list(ADVISOR_TOOLS)}}}]
        else:
            rules.pop("advisor", None)
        mh = _sibling("mail_host")
        if mh.uses_mail(agent) and "mail" in rules:
            point("mail", mh.MailHost(self).url())
            for e in rules["mail"].get("endpoints") or []:
                e["rules"] = [{"allow": {"method": m}} for m in
                              ("initialize", "notifications/initialized", "ping", "tools/list")] + [
                    {"allow": {"method": "tools/call", "tool": {"any": list(MAIL_TOOLS)}}}]
        else:
            rules.pop("mail", None)
        wh = _sibling("web_host")
        if wh.uses_web(agent):
            point("web", wh.WebHost(self).url())
            point("weather", wh.WebHost(self).weather_url(), rest_rules=[("GET", "/weather")])
        elif wh.uses_changes(agent) and "web" in rules:
            # Stories FR1, DC1, DM1: the household agent may file requests, read the changes and read the
            # homelab docs on the reader, nothing else.
            # The whole rule list is written here, so nothing else on the reader is ever open to it.
            point("web", wh.WebHost(self).url())
            for e in rules["web"].get("endpoints") or []:
                e.pop("access", None)
                e["rules"] = [{"allow": {"method": m}} for m in
                              ("initialize", "notifications/initialized", "ping", "tools/list")] + [
                    {"allow": {"method": "tools/call", "tool": {"any": HOUSEHOLD_READER_TOOLS}}}]
            rules.pop("weather", None)
        else:
            rules.pop("web", None)
            rules.pop("weather", None)
        if wh.uses_changes(agent):
            point("changes", wh.WebHost(self).changes_url(), rest_rules=[("GET", "/changes/**"), ("POST", "/changelog")])
        else:
            rules.pop("changes", None)
        if wh.uses_web(agent) or wh.uses_changes(agent):
            # Pictures for a request: the vault plugin hands the reader the screenshots file_request names.
            point("attachments", wh.WebHost(self).attach_url(), rest_rules=[("POST", "/attachment")])
        else:
            rules.pop("attachments", None)
        na = _sibling("network_approvals")
        if na.enabled(agent):
            # E6: the sites the agent's people chose "Always allow" for (~/.config/logos, never in git).
            for rule, body in na.rules_for(self.env, name).items():
                rules.setdefault(rule, body)
            policy["network_policies"] = rules
        if json.dumps(rules, sort_keys=True) == before:
            return src
        out = self.repo / ".rendered" / f"{name}.policy.yaml"
        out.parent.mkdir(exist_ok=True)
        out.write_text(f"# Rendered from {agent['policy']} for agent {name}. Do not edit or commit.\n"
                       + yaml.safe_dump(policy, sort_keys=False))
        return out

    # ── F13: prove the policy stays inside the boundary (infra/agent-image/boundary.yaml) ──

    def boundary_path(self, name: str, agent: Mapping[str, Any]) -> Path:
        """The boundary with its placeholder addresses filled in as :meth:`policy_path` fills the
        policy's: the Docker bridge for Logos's own services, and the model server from
        ``model.base_url`` (that rule is left out for an agent that does not talk to it directly)."""
        boundary = self.boundary_doc(name, agent)
        out = self.repo / ".rendered" / f"{name}.boundary.yaml"
        out.parent.mkdir(exist_ok=True)
        out.write_text(f"# Rendered from {BOUNDARY} for agent {name}. Do not edit or commit.\n"
                       + yaml.safe_dump(boundary, sort_keys=False))
        return out

    def boundary_doc(self, name: str, agent: Mapping[str, Any]) -> dict:
        """:meth:`boundary_path`'s boundary, without writing it anywhere (``logos doctor`` uses this)."""
        boundary = yaml.safe_load((self.repo / BOUNDARY).read_text()) or {}
        rules = boundary.get("network_policies") or {}
        bridge = _sibling("matrix_host").MatrixHost(self).bind_address()
        dashboard = int(urllib.parse.urlsplit(self.alert_url()).port or 8091)
        model = agent.get("model") or {}
        direct = model.get("provider") == "lmstudio" and not _sibling("model_gateway").uses_gateway(agent)
        if not direct:
            rules.pop("lm_studio", None)
        for rule, body in rules.items():
            for e in (body or {}).get("endpoints") or []:
                if rule == "lm_studio":
                    url = urllib.parse.urlsplit(model["base_url"])
                    e["host"], e["port"] = url.hostname, url.port or (443 if url.scheme == "https" else 80)
                elif e.get("host") == PLACEHOLDER_HOST:
                    e["host"] = bridge
                    if e.get("port") == 8091:
                        e["port"] = dashboard
                else:
                    continue
                try:
                    e["allowed_ips"] = [f"{ipaddress.ip_address(e['host'])}/32"]
                except ValueError:
                    e.pop("allowed_ips", None)
        return boundary

    def prove(self, name: str, agent: Mapping[str, Any]) -> str:
        """F13 (30 Nov): prove the agent's rendered policy stays inside the boundary, with
        ``openshell-prover``. Returns its result, ``within_boundary``; anything else raises, so
        ``up`` stops before the running sandbox is touched.

        openshell-prover 0.1.8 cannot model MCP rules or ``allow_encoded_slash`` ("unsupported"),
        nor "any public site". So the proof runs on copies where those endpoints are plain
        host:port, which only widens the policy (a proof of the wider one holds for the real one),
        and :func:`unmodelled_problems` checks what that leaves out: such a service is reached only
        as the boundary has it, with only the methods and tools it lists. The always-allowed sites
        (``logos_net_*``) were checked by name when they were read (network_approvals.rules_for)
        and are left out of the proof."""
        src = Path(self.policy_path(name, agent))
        if not src.exists():
            return "no policy"              # nothing to prove; `openshell sandbox create` refuses it anyway
        if not (self.repo / BOUNDARY).exists():
            raise AgentRuntimeError(f"{name}: no {BOUNDARY} to prove the sandbox policy against; nothing was changed")
        policy = yaml.safe_load(src.read_text()) or {}
        boundary = yaml.safe_load(self.boundary_path(name, agent).read_text()) or {}
        folder = self.repo / ".rendered"
        try:
            result, why = self.prove_docs(name, policy, boundary, folder)
        except FileNotFoundError:
            raise AgentRuntimeError(f"{name}: openshell-prover is not installed (it comes with OpenShell), so the "
                                    "sandbox policy cannot be checked against the boundary; nothing was changed")
        if result == BEYOND:
            raise AgentRuntimeError(f"{name}: the sandbox policy goes beyond {BOUNDARY}, so it was not created: {why}")
        if result != "within_boundary":
            raise AgentRuntimeError(f"{name}: the sandbox policy is not proven within {BOUNDARY} "
                                    f"({result or 'no result'}: {why}), so it was not created. "
                                    f"Policy: {folder / f'{name}.prover-policy.yaml'}, "
                                    f"boundary: {folder / f'{name}.prover-boundary.yaml'}")
        return result

    def prove_docs(self, name: str, policy: Mapping[str, Any], boundary: Mapping[str, Any],
                   folder: Path) -> tuple:
        """The proof itself, on a policy and a boundary already read: ``(result, why)``. ``result`` is
        the prover's (``within_boundary`` when the proof holds), or :data:`BEYOND` for what
        :func:`unmodelled_problems` found. The prover's input files go in ``folder``: ``logos doctor``
        passes a temporary one, to prove a running sandbox's policy without writing to the repo.
        Raises FileNotFoundError when ``openshell-prover`` is not installed."""
        policy = json.loads(json.dumps(policy))
        net = _sibling("network_approvals")
        rules = {k: v for k, v in (policy.get("network_policies") or {}).items() if not k.startswith(net.RULE_PREFIX)}
        policy["network_policies"] = rules
        problems = unmodelled_problems(rules, boundary.get("network_policies") or {})
        if problems:
            return BEYOND, "; ".join(problems)
        files = []
        for label, doc in (("policy", policy), ("boundary", boundary)):
            path = Path(folder) / f"{name}.prover-{label}.yaml"
            path.write_text(f"# For openshell-prover only (MCP as plain host:port). Do not use or commit.\n"
                            + yaml.safe_dump(as_l4(doc), sort_keys=False))
            files.append(path)
        with self.progress.watch("proving the policy"):
            p = self.runner.run(["openshell-prover", "check", "-o", "json", "--boundary", str(files[1]), str(files[0])])
        try:
            found = json.loads(_text(p.stdout))
        except ValueError:
            found = {}
        result = str(found.get("result") or "")
        why = ""
        if result != "within_boundary":
            why = found.get("reason") or (json.dumps(found["counterexample"]) if found.get("counterexample") else "") \
                or ANSI.sub("", _text(p.stderr) or _text(p.stdout))[-300:]
        return result, why

    def create_argv(self, name: str, agent: Mapping[str, Any], placeholders: Sequence[str] = ()) -> list[str]:
        """The full ``openshell sandbox create`` command for ``agent``. ``placeholders``: the secrets
        (gateway/agent_secrets.py) whose provider is attached, so the sandbox sees a placeholder."""
        sec = _sibling("agent_secrets")
        cmd = ["openshell", "sandbox", "create", "--name", name, "--no-tty", "--detach",
               "--restart-policy", "always", "--from", agent["image"],
               "--policy", str(self.policy_path(name, agent)),
               "--driver-config-json", json.dumps(mounts_config(name))]
        for p in agent.get("providers") or []:
            cmd += ["--provider", p]
        for s in placeholders:
            cmd += ["--provider", sec.provider_name(name, s)]
        limits = {**DEFAULT_LIMITS, **(agent.get("resources") or {})}
        cmd += ["--cpu", str(limits["cpu"]), "--memory", str(limits["memory"])]
        return cmd + ["--", "sh", "-c", sec.START_HOOK + START]

    # ── E7: secrets the sandbox only sees as placeholders (gateway/agent_secrets.py) ──

    #: Which sandbox rules each secret is sent to (the endpoints its provider is bound to).
    SECRET_RULES = {"matrix": ("matrix",), "model": ("lm_studio",), "noticeboard": ("noticeboard", "noticeboard_poll"),
                    "voice": ("voice",), "calendar": ("calendar",), "web": ("web", "weather", "attachments"),
                    "changes": ("changes", "attachments"), "house": ("house",), "mail": ("mail",), "advisor": ("advisor",),
                    "homelab_alerts": ("homelab_alerts",), "alert": ("alerts",), "speaker_say": ("speaker_say",)}

    def secret_endpoints(self, name: str, agent: Mapping[str, Any]) -> dict:
        """``{secret: (endpoints, binaries)}`` from the agent's rendered sandbox policy: where each of
        its secrets may be sent. A secret whose rules the policy does not have is left out."""
        path = Path(self.policy_path(name, agent))
        policy = (yaml.safe_load(path.read_text()) or {}) if path.exists() else {}
        rules = policy.get("network_policies") or {}
        wh = _sibling("web_host")
        out = {}
        for secret, names in self.SECRET_RULES.items():
            names = list(names)
            if secret == "changes" and not wh.uses_web(agent):
                names.append("web")          # FR1: the household agent files requests with its changes token
            if secret == "model" and not _sibling("model_gateway").uses_gateway(agent):
                continue                     # no gateway, no key
            eps, bins = [], []
            for n in names:
                rule = rules.get(n) or {}
                eps += [e for e in rule.get("endpoints") or [] if e.get("host")]
                bins += [b["path"] if isinstance(b, Mapping) else str(b) for b in rule.get("binaries") or []]
            if eps:
                out[secret] = (eps, sorted(set(bins)))
        return out

    def split_secrets(self, name: str, agent: Mapping[str, Any], env_text: str) -> tuple:
        """``(sandbox_env_text, host_values, placeholders)``: the agent's full .env split into what its
        home volume gets and what only the host keeps (``~/.config/logos/agent-secrets/<name>.env``).
        ``placeholders`` lists the secrets the sandbox gets as an OpenShell placeholder instead."""
        sec = _sibling("agent_secrets")
        full = sec.parse(env_text)
        host = {k: full.pop(k) for k in sec.HOST_ONLY if k in full}
        endpoints = self.secret_endpoints(name, agent)
        on = []
        for secret, key in sec.SECRETS.items():
            if full.get(key) and secret in endpoints and sec.enabled(agent, secret):
                host[key] = full.pop(key)
                on.append(secret)
        return sec.render(full), host, on

    def _openshell_secret(self, argv: Sequence[str], key: str, value: str):
        """Run an ``openshell provider`` command that reads ``key`` from its environment."""
        run_env = getattr(self.runner, "run_env", None)
        if run_env is None:
            raise AgentRuntimeError("this runner cannot pass a secret through the environment")
        p = run_env(list(argv), {key: value})
        if p.returncode != 0:
            # The CLI never prints credential values; show its message, never the value.
            raise AgentRuntimeError(f"command failed: {' '.join(argv[:4])} ...\n"
                                    + ANSI.sub("", _text(p.stderr) or _text(p.stdout))[-400:].replace(value, "<secret>"))
        return p

    def providers_for(self, name: str) -> list:
        """The names of the E7 providers OpenShell holds for agent ``name``."""
        prefix = _sibling("agent_secrets").provider_name(name, "")
        out = self.run(["openshell", "provider", "list"], check=False)
        names = [l.split()[0] for l in out.splitlines()[1:] if l.split()]
        return [n for n in names if n.startswith(prefix) and n[len(prefix):] in
                {s.replace("_", "-") for s in _sibling("agent_secrets").SECRETS}]

    def sync_providers(self, name: str, agent: Mapping[str, Any], host: Mapping[str, str],
                       placeholders: Sequence[str]) -> None:
        """Create or update the profile and provider of each placeholder secret (before the sandbox
        is created: OpenShell refuses an unknown provider)."""
        sec = _sibling("agent_secrets")
        endpoints = self.secret_endpoints(name, agent)
        existing = set(self.providers_for(name))
        folder = self.repo / ".rendered" / f"{name}.providers"
        folder.mkdir(parents=True, exist_ok=True)
        for secret in placeholders:
            eps, bins = endpoints[secret]
            prof = sec.profile(name, secret, eps, bins)
            pid, path = prof["id"], folder / f"{secret}.yaml"
            current = self.runner.run(["openshell", "profile", "export", pid])
            if current.returncode == 0:
                prof["resource_version"] = (yaml.safe_load(_text(current.stdout)) or {}).get("resource_version", 1)
            path.write_text(f"# Rendered for agent {name} (E7). No secrets; do not edit or commit.\n"
                            + yaml.safe_dump(prof, sort_keys=False))
            if current.returncode == 0:
                self.run(["openshell", "profile", "update", "-f", str(path), pid])
            else:
                self.run(["openshell", "profile", "import", "-f", str(path)])
            key = sec.SECRETS[secret]
            pname = sec.provider_name(name, secret)
            if pname in existing:
                self._openshell_secret(["openshell", "provider", "update", pname, "--credential", key], key, host[key])
            else:
                self._openshell_secret(["openshell", "provider", "create", "--name", pname, "--type", pid,
                                        "--credential", key], key, host[key])

    def drop_providers(self, name: str, keep: Sequence[str] = ()) -> list:
        """Delete the E7 providers (and their profiles) of agent ``name`` not in ``keep``. Call it
        with the sandbox gone: OpenShell will not delete a provider a sandbox still uses."""
        sec = _sibling("agent_secrets")
        keep_names = {sec.provider_name(name, s) for s in keep}
        dropped = []
        for pname in self.providers_for(name):
            if pname not in keep_names:
                self.run(["openshell", "provider", "delete", pname], check=False)
                self.run(["openshell", "profile", "delete", pname], check=False)
                dropped.append(pname)
        return dropped

    def down(self, name: str) -> None:
        """Delete the sandbox (volumes are kept) and wait for it to go. A note that the agent was
        stopped on purpose (F12) goes with it: an agent with no sandbox stays down anyway."""
        set_stopped(self.env, name, False)
        if self.phase(name) != MISSING:
            self.run(["openshell", "sandbox", "delete", name])
            for _ in range(30):
                if self.phase(name) == MISSING:
                    break
                self.runner.sleep(1)

    def _asks_house(self, name: str) -> bool:
        """Whether the agent's definition (with its .local.yaml files) asks for the house, before what this machine
        and its household leave out."""
        agent: dict = {}
        path = self.definition_path(name)
        for f in (path, self.repo / "agents" / f"{name}.local.yaml", path.with_suffix(".local.yaml")):
            try:
                if f.exists():
                    merge(agent, yaml.safe_load(f.read_text()) or {})
            except (OSError, yaml.YAMLError):
                continue
        return bool((agent.get("house") or {}).get("enabled"))

    def up(self, name: str, load_model: bool = True, as_built: bool = False, reason: str = "") -> int:
        """Recreate the sandbox (:meth:`_up`), with the marker "Logos is restarting this agent" set meanwhile and
        the outage kept in the history when it worked (gateway/agent_outages.py, 14 Dec). ``reason``: why (a key of
        ``agent_outages.REASONS``), else ``$LOGOS_RESTART_REASON``, else a plain restart."""
        if self.is_stopped(name):
            return self._up(name, load_model, as_built)           # refuses, below
        ao = _sibling("agent_outages")
        env = {**self.env, **({ao.ENV_REASON: reason} if reason else {})}
        ao.begin(env, name)
        ok = False
        try:
            code = self._up(name, load_model, as_built)
            ok = code == 0
            return code
        finally:
            ao.finish(env, name, ok)

    def _up(self, name: str, load_model: bool = True, as_built: bool = False) -> int:
        """Create or recreate the sandbox from its definition. 0 when it reaches Ready.
        ``load_model=False`` (``--no-model-load``) leaves the model server alone: the model guard loads the
        model (on LM Studio at its window) when the agent next asks for it. On llama-swap nothing is loaded either way.
        The sandbox is built with what Settings › Permissions has chosen for the agent, so any restart takes the
        changes that waited for one, and they are noted as built once it is Ready (the dashboard then tells the
        agent's people). ``as_built`` (``--permissions-as-built``, only after a restart from the Permissions page
        failed): the tools as the sandbox last had them, so the agent comes back as it was."""
        if self.is_stopped(name):
            # F12: deploys, model switches, settings and secret changes never restart a stopped agent.
            raise AgentRuntimeError(f"{name} was stopped on purpose; start it first "
                                    f"(scripts/logos-agent start {name}, or Start on its card)")
        self.progress.begin()
        agent = self.load(name)
        hh = _sibling("house_host")
        # Asked for by its definition: the loaded agent already has the house off when Home Assistant is not set up here
        # (households.addons_of), so that alone never warned (13 Dec, README step 8 promises the warning).
        if (hh.uses_house(agent) or self._asks_house(name)) and not hh.ha_configured(self.env):
            # Home Assistant is optional (README): an agent whose definition asks for the house starts without its
            # tools, rather than not at all. A settings file that is there but wrong still stops `up` below.
            print(f"warning: house: Home Assistant is not set up on this machine "
                  f"({hh.config_dir(self.env) / hh.SETTINGS_FILE}, docs/house.md); "
                  f"{name} starts without the lights and lists tools", file=sys.stderr)
            agent["house"] = {**(agent.get("house") or {}), "enabled": False}
        try:
            _sibling("model_gateway").require_local_only(name, agent)
            _sibling("mail_host").refuse_household(name, agent)
        except ValueError as e:
            raise AgentRuntimeError(str(e))
        if (agent.get("telegram") or {}).get("enabled"):
            raise AgentRuntimeError(f"{name}: Telegram is no longer supported; people talk to agents "
                                    "on Matrix. Remove the telegram section from the definition.")
        # Set or read from the model server, and checked before anything is changed (hermes refuses too small a one).
        agent["model"]["context_length"] = self.context_for(name, agent, ask=load_model)
        small = context_problem(name, agent["model"]["context_length"])
        if small:
            raise AgentRuntimeError(small)
        # F13: the policy must be proven inside the boundary before anything is changed.
        self.progress.say(f"{name}: checking the policy")
        print(f"policy: {self.prove(name, agent)} ({BOUNDARY})")
        # Its speaker conversations start afresh: a session keeps the instructions it began with (4 Dec).
        _sibling("voice_converse").note_up(name)
        home, brain = volumes(name)
        for v in (home, brain):
            self.ensure_volume(v)
        env_text = self.env_file(agent, home)
        # E7: the secrets switched to placeholders, and the Matrix password, stay on the host; the
        # sandbox's .env gets the rest (and, at start, the placeholders: agent_secrets.START_HOOK).
        sec = _sibling("agent_secrets")
        sandbox_env, host_secrets, placeholders = self.split_secrets(name, agent, env_text)
        sec.save(self.env, name, host_secrets)
        self.put(home, ".env", sandbox_env, mode="0600")
        full = sec.parse(env_text)

        def tok(key: str) -> str:
            """What config.yaml says for a token: a ${VAR} reference to the placeholder, or the value."""
            if any(sec.SECRETS[s] == key for s in placeholders):
                return sec.ref(key)
            return full.get(key, "")

        nb = _sibling("noticeboard_host")
        vh = _sibling("voice_host")
        ch = _sibling("calendar_host")
        wh = _sibling("web_host")
        hh = _sibling("house_host")
        mh = _sibling("mail_host")
        ah = _sibling("advisor_host")
        alh = _sibling("alerts_host")
        pt = _sibling("permission_table")
        role = "household" if agent.get("role") == "household" else "person"
        shape = pt.shape(pt.sandbox_levels(self.env, name, as_built), role)
        # The routines never wait: they are as chosen whatever the tools are built with.
        shape["jobs"] = pt.shape(pt.sandbox_levels(self.env, name), role)["jobs"]
        if any(shape.values()):
            print("permissions: built without " + "; ".join(
                f"{k} {', '.join(v) if isinstance(v, list) else ', '.join(f'{s} ({len(t)})' for s, t in v.items())}"
                for k, v in shape.items() if v))
        self.put(home, "config.yaml", self.config_text(
            name, agent, tok(nb.TOKEN_ENV), tok(vh.TOKEN_ENV), tok(ch.TOKEN_ENV), tok(wh.TOKEN_ENV),
            tok(wh.CHANGES_TOKEN_ENV), tok(hh.TOKEN_ENV), tok(mh.TOKEN_ENV), tok(ah.TOKEN_ENV),
            tok(alh.TOKEN_ENV), shape=shape), mode="0600")
        # Beside the plugins, not one itself (no plugin.yaml): what they add to a turn is marked as Logos's.
        self.put(home, f"plugins/{NOTE_HELPER}", (self.repo / "infra" / "agent-plugins" / NOTE_HELPER).read_text())
        self.put(home, AGENTS_FILE, json.dumps({"agents": self.agent_accounts()}), mode="0644")
        # 9 Dec: what the agent tells Logos it has parked (plugins and the rerun script both use it), and the outage
        # rules, which are Logos's (gateway/outage_rules.py), for the waiting list and the rerun script to read.
        self.put(home, f"plugins/{PARKED_HELPER}", (self.repo / "infra" / "agent-plugins" / PARKED_HELPER).read_text())
        orules = _sibling("outage_rules")
        self.put(home, orules.FILE, orules.text())
        for plugin in LOGOS_PLUGINS:
            for path in sorted((self.repo / "infra" / "agent-plugins" / plugin).iterdir()):
                if path.is_file():
                    self.put(home, f"plugins/{plugin}/{path.name}", path.read_text())
        self.ensure_vault(brain)
        if load_model:
            self.ensure_model(agent["model"])
        else:
            print("model: not checked or loaded (--no-model-load)")
        soul = self.soul_text(agent).rstrip() + "\n\n" + PARKS_MARK + "\n"     # with the plugins put just above
        most = soul_max_chars(agent["model"].get("context_length"))
        if len(soul) > most:
            raise AgentRuntimeError(f"SOUL.md is {len(soul)} characters, over {most}: hermes would cut the middle of it. "
                                    "Shorten the rules, or give the agent a larger context (the limit is one character "
                                    "for each token of it, and at least SOUL_MAX_CHARS).")
        self.put(home, "SOUL.md", soul)
        self.progress.say("services: building or starting what the agent uses (the first time builds images)")
        if nb.uses_noticeboard(agent):
            try:
                if nb.NoticeboardHost(self).up():
                    print("noticeboard: started with the current agents")
            except (ValueError, TimeoutError) as e:
                raise AgentRuntimeError(f"noticeboard: {e}")
        if vh.uses_voice(agent):
            try:
                if vh.VoiceHost(self).up():
                    print("voice: started with the current agents")
            except (ValueError, TimeoutError) as e:
                raise AgentRuntimeError(f"voice: {e}")
        eh = _sibling("embed_host")
        if eh.uses_embed(agent):
            # The vault searched by meaning (F47 phase 2). Without it the search is by words: a warning, not a stop.
            try:
                if eh.EmbedHost(self).up():
                    print("embedder: started")
            except (eh.EmbedError, AgentRuntimeError, TimeoutError) as e:
                print(f"warning: embedder: {e}; the vault is searched by words only until it runs", file=sys.stderr)
        th = _sibling("tts_host")
        if th.uses_speaker(agent):
            # The house speaker reads this agent's answers in its own voice (docs/speaker.md).
            try:
                started = th.TtsHost(self).up()
                if started is None:
                    print("speaker voices: off (no ~/.config/logos/speaker, see docs/speaker.md)")
                elif started:
                    print("speaker voices: started")
            except (th.TtsError, TimeoutError) as e:
                raise AgentRuntimeError(f"speaker voices: {e}")
            # And hears it: speech to text for Home Assistant, with who said it (VO.1; off without STT_PORT).
            sh = _sibling("stt_host")
            try:
                if sh.SttHost(self).up():
                    print("speech to text: started")
            except (sh.SttError, th.TtsError, TimeoutError) as e:
                raise AgentRuntimeError(f"speech to text: {e}")
        wk = _sibling("wake_host")
        if th.uses_speaker(agent) or wk.uses_wake(agent):
            # The house speaker wakes to the agents' names (docs/speaker.md); names.json follows the yaml.
            try:
                started = wk.WakeHost(self).up()
                if started:
                    print("wake words: started")
            except (wk.WakeError, TimeoutError) as e:
                raise AgentRuntimeError(f"wake words: {e}")
        if ch.uses_calendar(agent):
            try:
                if ch.CalendarHost(self).up():
                    print("calendar: started with the current agents")
            except (ch.CalendarError, ValueError, TimeoutError) as e:
                raise AgentRuntimeError(f"calendar: {e}")
        if hh.uses_house(agent):
            try:
                if hh.HouseHost(self).up():
                    print("house: started with the current agents")
            except (hh.HouseError, ValueError, TimeoutError) as e:
                raise AgentRuntimeError(f"house: {e}")
        if alh.uses_alerts(agent):
            try:
                if alh.AlertsHost(self).up():
                    print("homelab alerts: started with the current agents")
            except (alh.AlertsError, ValueError, TimeoutError) as e:
                raise AgentRuntimeError(f"homelab alerts: {e}")
        if ah.uses_advisor(agent):
            try:
                if ah.AdvisorHost(self).up():
                    print("advisor: started with the current agents")
            except (ah.AdvisorError, ValueError, TimeoutError) as e:
                raise AgentRuntimeError(f"advisor: {e}")
        if mh.uses_mail(agent):
            try:
                if mh.MailHost(self).up():
                    print("mail: started with the connected mailboxes")
            except (mh.MailError, ValueError, TimeoutError) as e:
                raise AgentRuntimeError(f"mail: {e}")
        if wh.uses_web(agent) or wh.uses_changes(agent):     # DC1: the household's /changes token too
            try:
                if wh.WebHost(self).up():
                    print("web reader: started with the current agents")
            except (wh.WebError, ValueError, TimeoutError) as e:
                raise AgentRuntimeError(f"web reader: {e}")
        mg = _sibling("model_gateway")
        if mg.uses_gateway(agent):
            try:
                if mg.ModelGateway(self).up():
                    print("model gateway: started with the current agents and budgets")
            except (ValueError, TimeoutError) as e:
                raise AgentRuntimeError(f"model gateway: {e}")
        if placeholders:
            self.sync_providers(name, agent, host_secrets, placeholders)
            print("secrets: placeholders for " + ", ".join(placeholders))
        self.down(name)
        self.drop_providers(name, keep=placeholders)
        self.progress.say(f"sandbox: creating {name}")
        self.run(self.create_argv(name, agent, placeholders))
        self.progress.say(f"sandbox: waiting for {name} to be Ready")
        seen, last = "", self.progress.clock()
        for _ in range(60):
            ph = self.phase(name)
            if ph in ("Ready", "Error"):
                break
            if ph != seen or self.progress.clock() - last >= self.progress.every:
                self.progress.say(f"  ... {name}: {ph or 'no phase yet'}")
                seen, last = ph, self.progress.clock()
            self.runner.sleep(2)
        print(f"{name}: {ph}")
        if ph == "Ready":
            self.progress.say("jobs: installing")
            self.ensure_jobs(name, agent, home, shape["jobs"])
            _sibling("agent_settings").note_applied(self.env, name)     # E6: "saved, not in use yet" ends
            hr = _sibling("house_rules")                                # those it was made with, not those saved since
            _sibling("agent_settings").note_house(self.env, name, hr.version(hr.house_part(soul)))
            moved = pt.note_built(self.env, name, role, as_built)
            if moved:
                print(f"permissions: {len(moved)} waiting change(s) are now in the sandbox")
        return 0 if ph == "Ready" else 1


def _text(data: Data) -> str:
    return data.decode(errors="replace") if isinstance(data, bytes) else (data or "")
