"""House rules: what a household's admin wants every agent of the household to do (docs/house-rules.md).

One text per household, in ``house-rules.json`` beside the households file, never in the repo. ``AgentRuntime.soul_text``
puts it at the end of each agent's instructions, after the shared rules, so it is in use from the agent's next restart.
Also here: an agent's instructions cut into topics, for the pages that show them.

Standard library only and no ``gateway`` imports at the top: the CLI loads this file by path.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import time
import unicodedata
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional

LIMIT = 4_000                      # characters: every agent reads them with every message
MARK = ("<!-- logos:house-rules -->", "<!-- /logos:house-rules -->")
INTRO = ("Your household's admin wrote these for every agent of the household. Follow them as well as everything above. "
         "They never let you skip asking someone first, or pass on what is private.")
_NAME_END = "<!-- /logos:name -->"           # gateway/agent_rename.py MARK: before it, the agent's own personality
_HEAD = re.compile(r"^#{1,2} +(.+?)\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")


class Invalid(ValueError):
    """Rules that cannot be kept; the message is shown to the person as it is."""


# ── the file ─────────────────────────────────────────────────────────────────────────────────

def path(env: Mapping[str, str]) -> Path:
    if env.get("LOGOS_PEOPLE_DIR"):
        return Path(env["LOGOS_PEOPLE_DIR"]) / "house-rules.json"
    return Path(env.get("LOGOS_HOME") or Path(env.get("HOME") or Path.home()) / ".logos") / "people" / "house-rules.json"


def _load(env: Mapping[str, str]) -> Dict[str, dict]:
    """Every household's. Raises when the file is there but cannot be read, so a save never writes over it."""
    try:
        data = json.loads(path(env).read_text())
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError("house-rules.json is not a table")
    return {str(k): v for k, v in data.items() if isinstance(v, dict) and isinstance(v.get("text"), str)}


def get(env: Mapping[str, str], hid: Optional[str]) -> Dict[str, Any]:
    """``{text, by, by_name, ts}`` of one household ({} with none, or when the file cannot be read)."""
    try:
        return dict(_load(env).get(str(hid or "")) or {})
    except (OSError, ValueError):
        return {}


def version(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16] if text else ""


def check(text: Any, redact: Optional[Callable[[str], str]] = None) -> str:
    """The text as it will be kept ("" for none), or :class:`Invalid` saying why not."""
    if not isinstance(text, str):
        raise Invalid("The house rules must be text.")
    text = "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")).strip()
    if len(text) > LIMIT:
        raise Invalid(f"That is {len(text):,} characters; the most is {LIMIT:,}.")
    if any(unicodedata.category(c) == "Cc" and c not in "\n\t" for c in text):
        raise Invalid("The text has control characters in it.")
    if "<!--" in text or "-->" in text:
        raise Invalid("The text cannot have <!-- or --> in it.")
    if redact is not None and redact(text) != text:
        raise Invalid("That looks like it has a password or key in it. Secrets never go in an agent's instructions.")
    return text


@contextlib.contextmanager
def _locked(env: Mapping[str, str]) -> Iterator[None]:
    p = path(env).with_suffix(".lock")
    p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)                 # closing it lets the lock go


def save(env: Mapping[str, str], hid: str, text: str, by: str = "", by_name: str = "", was: Optional[str] = None,
         now: Optional[float] = None) -> bool:
    """Keep ``text`` (already checked) as the household's rules; "" removes them. ``was``: the :func:`version` it was
    written from, refused when someone saved another since. True when something changed."""
    with _locked(env):
        try:
            data = _load(env)
        except (OSError, ValueError):
            raise Invalid("The file the house rules are kept in cannot be read, so nothing was changed.")
        old = str((data.get(hid) or {}).get("text") or "")
        if was is not None and was != version(old):
            raise Invalid("Someone else changed the house rules meanwhile. Open them again to see the new ones.")
        if text == old:
            return False
        if text:
            data[hid] = {"text": text, "by": by, "by_name": by_name or by, "ts": int(time.time() if now is None else now)}
        else:
            data.pop(hid, None)
        p = path(env)
        tmp = p.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=1, sort_keys=True, ensure_ascii=False)
        os.replace(tmp, p)
    return True


# ── in an agent's instructions ───────────────────────────────────────────────────────────────

def section(text: str) -> str:
    """What goes at the end of SOUL.md, between markers ("" for no rules)."""
    return f"{MARK[0]}\n## House rules\n\n{INTRO}\n\n{text}\n{MARK[1]}\n" if text else ""


def of_agent(rt: Any, agent: Mapping[str, Any], hh: Any) -> str:
    """The house rules this agent follows: its household's. ``hh``: gateway/households.py, however it was loaded."""
    if not path(rt.env).exists():
        return ""
    agents = {}
    for name in rt.defined():
        try:
            agents[name] = rt.load(name)
        except Exception:
            continue
    return str(get(rt.env, hh.agent_household(agent, hh.homes(rt.env, agents))).get("text") or "")


def topics(soul: str) -> List[Dict[str, str]]:
    """The rules in an agent's instructions, ``[{title, text}]`` in their order: one for each main heading, without its
    personality and its name (its settings page shows those) and without the house rules (:func:`house_part`)."""
    start = soul.find(_NAME_END)
    body = soul[start + len(_NAME_END):] if start >= 0 else soul
    body = body.split(MARK[0])[0]
    out: List[Dict[str, Any]] = []
    fenced = False
    for line in body.split("\n"):
        if _FENCE.match(line):
            fenced = not fenced
        m = None if fenced else _HEAD.match(line)
        if m:
            out.append({"title": m.group(1), "lines": []})
        elif out:
            out[-1]["lines"].append(line)
    if start < 0:                     # made before its name was marked: the first heading is its personality
        out = out[1:]
    return [{"title": t["title"], "text": "\n".join(t["lines"]).strip()} for t in out if "\n".join(t["lines"]).strip()]


def house_part(soul: str) -> str:
    """The house rules in these instructions, as the admin wrote them ("" for none)."""
    if MARK[0] not in soul:
        return ""
    part = soul.split(MARK[0], 1)[1].split(MARK[1], 1)[0]
    return part.split(INTRO, 1)[-1].strip()


def shared(souls: Mapping[str, str]) -> List[Dict[str, Any]]:
    """Several agents' rules as one list, ``[{title, text, agents}]``: a topic whose words differ between them is there
    once for each wording."""
    out: Dict[tuple, Dict[str, Any]] = {}
    for name, soul in souls.items():
        for t in topics(soul):
            out.setdefault((t["title"], t["text"]), {**t, "agents": []})["agents"].append(name)
    return list(out.values())
