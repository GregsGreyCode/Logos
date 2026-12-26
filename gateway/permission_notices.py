"""Telling a person when whoever manages Logos (or their household's admin) changes what their agent may do (4 Dec: "absolutely. It should say
something about permissions").

A save on Settings › Permissions (gateway/permissions.py, the PUT) may lower several cells at once (what goes with a
cell goes in the same save). Each person the agent belongs to gets **one** notification for that save, not one a cell:
the agent's own people, and for the household agent every member of its household. Whoever made the change is not
told about their own change. An Undo is a save like any other and is told the same way, as "put back".

The same notifications tell an agent's people when someone else changes its settings (instructions, model, names) or
stops or starts it (agent_change, from gateway/agent_settings_api.py): who, which agent and what kind of change, never
the text itself.

The notification says who changed it, which agent, and what changed, in the page's own words for the levels (three
cells at most, then "and N more"), and that it is under Settings › Permissions; its link opens that page at the first
cell changed. Nothing else is in it: no message, no address, no key.

It is kept in ``<LOGOS_HOME>/permission-notices.json`` (0600) for the Notifications screen (kind ``permissions``,
gateway/notify_prefs.py: Alert or Quiet, never Off, since it is about what the person's own agent may do) and sent to
their phones at Alert (gateway/push.py). Standard library only, apart from the push.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple
from urllib.parse import quote

logger = logging.getLogger(__name__)

FILE = "permission-notices.json"
KEEP_S = 30 * 86400
KEEP = 200
SHOWN = 3                       # cells named in one notification; the rest are counted
GROUP = "permissions"           # notify_prefs.GROUPS
PAGE = "#/settings/permissions"
WHERE = "You can see it in Settings › Permissions."


# ── who is told ───────────────────────────────────────────────────────────────────────────────────────────────────

def people_of(agent: str, kind: str, listed: Mapping[str, Optional[Iterable[str]]],
              members: Iterable[str] = ()) -> List[str]:
    """The people an agent belongs to: its owners; for the household agent every member of its household too (an agent
    with no owners list, open to everyone, is told to the household's members)."""
    owners = listed.get(agent)
    out = {str(o).strip().lower() for o in (owners or []) if str(o).strip()}
    if kind == "household" or owners is None:
        out |= {str(m).strip().lower() for m in members if str(m).strip()}
    return sorted(out)


def recipients(done: Iterable[Mapping[str, Any]], kinds: Mapping[str, str],
               listed: Mapping[str, Optional[Iterable[str]]], members: Iterable[str], by: str) -> Dict[str, List[dict]]:
    """``{person: [the changes of this save that are about an agent of theirs]}``, without whoever made the change."""
    members = list(members)
    out: Dict[str, List[dict]] = {}
    for e in done:
        for person in people_of(str(e.get("agent") or ""), kinds.get(str(e.get("agent") or ""), ""), listed, members):
            if person != str(by or "").strip().lower():
                out.setdefault(person, []).append(dict(e))
    return out


# ── someone else changed your agent's settings, or stopped or started it (4 Dec) ─────────────────────────────────
# Settings of an agent (gateway/agent_settings_api.py): whoever manages Logos may change them for any agent, and every
# person an agent belongs to may change their own. The others it belongs to are told, here, in the same notifications:
# who, which agent, and what kind of thing changed (never the new instructions themselves). Kept beside the agent's
# settings too, with who and when (agent_settings.log_change).

SETTING_WORDS = {
    "soul": "instructions", "model": "model", "display_name": "name", "speaker_name": "name at the speaker",
    "voice_echo": "voice note text", "speaker_think": "thinking at the speaker", "mail": "calendar events from email",
    "subagents": "sub-agents", "web_confirm": "asking after reading the web",
    "house_rules": "house rules",
}


def setting_words(changed: Iterable[str]) -> List[str]:
    """``["instructions", "model"]``: the kinds of thing a save changed, in plain words, each once."""
    out: List[str] = []
    for k in changed:
        w = SETTING_WORDS.get(str(k), "settings")
        if w not in out:
            out.append(w)
    return out


def _and(words_: List[str]) -> str:
    return words_[0] if len(words_) == 1 else f"{', '.join(words_[:-1])} and {words_[-1]}"


def agent_change_words(by_name: str, agent_shown: str, changed: Iterable[str] = (), action: str = "") -> Tuple[str, str]:
    """``(title, text)``: "Sam changed your agent Juno's instructions" or "Sam stopped your agent Juno"."""
    who = by_name.strip() or "Someone"
    if action in ("stop", "start"):
        title = f"{who} {'stopped' if action == 'stop' else 'started'} your agent {agent_shown}"
        text = (f"{agent_shown} does not answer until someone starts it again." if action == "stop"
                else f"{agent_shown} is running again.")
        return title, f"{text} You can see it in {agent_shown}'s settings."
    what = setting_words(changed) or ["settings"]
    return (f"{who} changed your agent {agent_shown}'s {_and(what)}",
            f"What changed: {_and(what)}. You can see who changed what, and when, in {agent_shown}'s settings.")


def agent_change(agent: str, agent_shown: str, people: Iterable[str], user: Mapping[str, str],
                 changed: Iterable[str] = (), action: str = "") -> Dict[str, Dict[str, str]]:
    """``{person: {title, text, link}}`` for each of the agent's people but whoever made the change."""
    by = str(user.get("username") or "").strip().lower()
    title, text = agent_change_words(str(user.get("display_name") or user.get("username") or ""), agent_shown,
                                     changed, action)
    link = f"#/agents/{quote(agent, safe='')}/settings"
    return {p: {"title": title, "text": text, "link": link}
            for p in sorted({str(x).strip().lower() for x in people if str(x).strip()}) if p != by}


# ── the words ─────────────────────────────────────────────────────────────────────────────────────────────────────

def labels_of(grid: Mapping[str, Any]) -> Tuple[Dict[str, str], Dict[str, str], Dict[str, str]]:
    """From the page's own grid: ``({cell id: "Area › Ability"}, {level id: its name}, {agent: its display name})``."""
    cells = {str(ab["id"]): f"{ar['name']} › {ab['name']}" for ar in grid.get("areas") or [] for ab in ar.get("abilities") or []}
    levels = {str(lv["id"]): str(lv["name"]) for lv in grid.get("scale") or []}
    agents = {str(a["name"]): str(a.get("display_name") or a["name"]) for a in grid.get("agents") or []}
    return cells, levels, agents


def words(by_name: str, entries: List[Mapping[str, Any]], cells: Mapping[str, str], levels: Mapping[str, str],
          agents: Mapping[str, str], undo: bool = False) -> Tuple[str, str]:
    """``(title, text)`` for one person's notification of one save."""
    names = sorted({str(e["agent"]) for e in entries})
    whose = agents.get(names[0], names[0]) if len(names) == 1 else "your agents"
    who = by_name.strip() or "Whoever manages Logos"
    title = f"{who} put back what {whose} may do" if undo else f"{who} changed what {whose} may do"
    lines = []
    for e in entries[:SHOWN]:
        what = cells.get(str(e["cell"]), str(e["cell"]))
        if len(names) > 1:
            what = f"{agents.get(str(e['agent']), str(e['agent']))}: {what}"
        was, now = levels.get(str(e["from"]), str(e["from"])), levels.get(str(e["to"]), str(e["to"]))
        # A change that is not in force until the agent restarts (the restart flow) says so; one it was told of and
        # that was then discarded reads "back to".
        later = " once it restarts" if e.get("waits") == "level" and not undo else ""
        lines.append(f"{what}, back to {now}." if undo else f"{what}, from {was} to {now}{later}.")
        r = e.get("routine") or {}              # its routine for this stopped, or came back, with the change
        if r.get("state") in ("paused", "back"):
            lines.append(f"Its routine for {r.get('name') or 'this'} "
                         + ("stopped at once." if r["state"] == "paused" else "runs again."))
        if e.get("cancelled"):                  # the homelab menu lowered: what it had asked for is cancelled with it
            n = int(e["cancelled"])
            lines.append(("The change it had asked for on the homelab was" if n == 1
                          else f"The {n} changes it had asked for on the homelab were") + " cancelled.")
    more = len(entries) - SHOWN
    if more > 0:
        lines.append(f"And {more} more.")
    return title, " ".join(lines + [WHERE])


def link_for(entries: List[Mapping[str, Any]], household: Optional[str] = None) -> str:
    """The Permissions page at the first cell changed, for that agent (its area opens, the cell is brought into view)."""
    e = entries[0]
    q = f"cell={quote(str(e['cell']), safe='')}&agent={quote(str(e['agent']), safe='')}"
    return f"{PAGE}?{q}" + (f"&household={quote(str(household), safe='')}" if household else "")


# ── what is kept ──────────────────────────────────────────────────────────────────────────────────────────────────

def _path(env: Optional[Mapping[str, str]] = None) -> Path:
    env = env if env is not None else os.environ
    return Path(env.get("LOGOS_HOME") or Path(env.get("HOME") or Path.home()) / ".logos") / FILE


def _load(path: Path) -> List[dict]:
    try:
        data = json.loads(path.read_text())
        return [a for a in data if isinstance(a, dict)] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def record(notices: Mapping[str, Mapping[str, str]], now: Optional[float] = None,
           env: Optional[Mapping[str, str]] = None) -> List[dict]:
    """Keep one notification per person (``{person: {title, text, link}}``); returns what was kept for them."""
    from gateway import permission_table as pt
    now = time.time() if now is None else now
    path = _path(env)
    made = []
    for n, (person, m) in enumerate(sorted(notices.items())):
        made.append({"id": f"permissions:{int(now * 1000)}:{n}", "user": person, "ts": now, "title": str(m["title"]),
                     "text": str(m["text"]), "link": str(m["link"])})
    if not made:
        return []
    # One writer at a time, each with a temporary file of its own (7 Dec): two saves told at the same moment read the
    # same file and wrote it through one ``.tmp``, and one's notifications were gone.
    with pt.file_lock(path.with_suffix(".lock")):
        items = [a for a in _load(path) if now - float(a.get("ts") or 0) < KEEP_S]
        items = (items + made)[-KEEP:]
        tmp = pt.own_tmp(path)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(items, f)
        os.replace(tmp, path)
    return made


def notifications_for(username: str, now: Optional[float] = None, env: Optional[Mapping[str, str]] = None) -> List[dict]:
    """Items for GET /api/v2/notifications: what whoever manages Logos changed about your agents."""
    now = time.time() if now is None else now
    me = str(username or "").strip().lower()
    return [{"id": a["id"], "kind": "permissions", "type": "update", "ts": a["ts"], "title": a.get("title") or "",
             "text": a.get("text") or "", "link": a.get("link") or PAGE}
            for a in _load(_path(env)) if a.get("user") == me and now - float(a.get("ts") or 0) < KEEP_S]


# ── one save ──────────────────────────────────────────────────────────────────────────────────────────────────────

def build(out: Mapping[str, Any], listed: Mapping[str, Optional[Iterable[str]]], members: Iterable[str],
          user: Mapping[str, str], undo: bool = False) -> Dict[str, Dict[str, str]]:
    """``{person: {title, text, link}}`` for the answer of a saved change (permissions.change: the grid with ``done``)."""
    done = [e for e in out.get("done") or [] if isinstance(e, Mapping)]
    if not done:
        return {}
    cells, levels, agents = labels_of(out)
    kinds = {str(a["name"]): str(a.get("kind") or "") for a in out.get("agents") or []}
    by_name = str(user.get("display_name") or user.get("username") or "")
    hid = out.get("household") if len(out.get("households") or []) > 1 else None
    return {person: dict(zip(("title", "text"), words(by_name, entries, cells, levels, agents, undo)),
                         link=link_for(entries, hid))
            for person, entries in recipients(done, kinds, listed, members, str(user.get("username") or "")).items()}


def build_restart(grid: Mapping[str, Any], listed: Mapping[str, Optional[Iterable[str]]], members: Iterable[str],
                  user: Optional[Mapping[str, str]], waited: Mapping[str, Any]) -> Dict[str, Dict[str, str]]:
    """``{person: {title, text, link}}`` once an agent restarted with what waited (Restart now, or any other restart):
    its people are told that it is in force. ``waited``: the banner's entry for it (permissions.waiting_of:
    ``{agent, display_name, changes}``). ``user``: who pressed Restart now (not told); None for a restart that was
    not from the page (a deploy, a change of the agent's settings): then everyone of the agent's people is told."""
    user = user or {}
    changes = [c for c in waited.get("changes") or [] if isinstance(c, Mapping)]
    if not changes:
        return {}
    _cells, levels, _agents = labels_of(grid)
    agent, shown = str(waited["agent"]), str(waited.get("display_name") or waited["agent"])
    kind = next((str(a.get("kind") or "") for a in grid.get("agents") or [] if a.get("name") == agent), "")
    who = str(user.get("display_name") or user.get("username") or "").strip()
    lines = []
    for c in changes[:SHOWN]:
        now = levels.get(str(c.get("to")), str(c.get("to")))
        lines.append(f"{c['name']}: now {now}." if c.get("kind") == "level"
                     else f"{c['name']} ({now}): its routine now matches." if c.get("kind") == "routine"
                     else f"{c['name']} ({now}): its tools now match.")
    if len(changes) > SHOWN:
        lines.append(f"And {len(changes) - SHOWN} more.")
    text = " ".join([(f"{who} restarted {shown}" if who else f"{shown} restarted")
                     + ", so what was waiting is in force."] + lines + [WHERE])
    link = link_for([{"cell": changes[0]["cell"], "agent": agent}],
                    grid.get("household") if len(grid.get("households") or []) > 1 else None)
    by = str(user.get("username") or "").strip().lower()
    return {person: {"title": f"{shown} restarted with its new permissions", "text": text, "link": link}
            for person in people_of(agent, kind, listed, list(members)) if person != by}


def members_of(env: Mapping[str, str], agents: Mapping[str, Mapping[str, Any]], hid: Optional[str]) -> List[str]:
    """The members of a household; with no households at all, everyone who has an agent."""
    from gateway import households as hh
    homes = hh.homes(env, agents)
    if homes is None:
        return sorted({str(o).strip().lower() for a in agents.values() for o in (a.get("owners") or []) if str(o).strip()})
    return hh.members(homes, str(hid or ""))


async def tell(app: Any, notices: Mapping[str, Mapping[str, str]], env: Optional[Mapping[str, str]] = None) -> int:
    """Keep the notifications and alert the phones of those who have this kind at Alert. Never raises: a change that
    was saved stays saved whatever happens here. Returns how many people were told."""
    if not notices:
        return 0
    try:
        await asyncio.to_thread(record, notices, None, env)
    except OSError as e:
        logger.warning("permissions: could not keep the notification: %s", e)
        return 0
    try:
        from gateway import push
        if hasattr(app, "get"):
            for person, m in notices.items():
                await push.send_to(app, person, GROUP, {"title": m["title"], "body": m["text"], "link": m["link"],
                                                         "room": "permissions"})
    except Exception as e:
        logger.warning("permissions: phone alert failed: %s", type(e).__name__)
    return len(notices)
