"""Set up a household's own household agent (F50 phase 2, docs/households.md).

The first household's agent is ``agents/household.yaml``, set up by hand. Another household gets one from
Settings › Households › "Set up this household's agent", made like that one and like the people's agents
from People › Add a person (gateway/people.py): a definition outside the repo (it names people), a chat
account and a group chat with the household's people, then ``up`` (which also gives it the noticeboard,
the calendar service and the voice service, as for any agent). Never the model: nothing is loaded.

What a new household agent leaves out until the household has the add-on (phase 4): the lights and the
lists through Home Assistant, the house speaker. Never: the web (no household agent searches the web),
the homelab's alerts and the daily changes post (those are the first household's, about this machine).
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Mapping, Optional

from gateway import households as hh

logger = logging.getLogger(__name__)

HEADER = ("# Written by Logos (Household) for the household {name}. It names people, so it lives\n"
          "# here, outside the repo. Change it here; `scripts/logos-agent up {agent}` applies it.\n")

STEPS = ("definition", "room", "agent", "calendar")
LABELS = {"definition": "Its definition", "room": "The household's chat", "agent": "The household agent",
          "calendar": "Its calendars"}


def display_name(household_name: str) -> str:
    return f"{household_name} agent" if "household" in household_name.lower() else f"{household_name} household agent"


def template(runtime: Any, hid: str, household_name: str, members: List[str],
             calendar_people: List[str], matrix_ids: Mapping[str, str], addons: Mapping[str, bool]) -> Dict[str, Any]:
    """A new household's agent, like agents/household.yaml: the household soul, local model only, the
    noticeboard, voice notes, the nightly tidy-up and the weekly digest, chat with its people only."""
    from gateway import people as pp
    base = pp.base_agent(runtime)
    model = {k: base["model"][k] for k in ("provider", "base_url", "default", "context_length",
                                           "load_context_length", "gateway", "vision") if k in base["model"]}
    name = hh.agent_name(hid)
    agent: Dict[str, Any] = {
        "name": name,
        "display_name": display_name(household_name),
        "role": "household",
        "household_id": hid,
        "owners": sorted(members),
        "image": base["image"],
        "soul": "souls/household/soul.md",
        "policy": base.get("policy") or "infra/agent-image/policy.yaml",
        "providers": [],
        "timezone": base.get("timezone") or "UTC",
        "noticeboard": True,
        "voice": True,
        "model": model,
        "budget": {"monthly_usd": float((base.get("budget") or {}).get("monthly_usd", 10))},
        "matrix": {"enabled": True, "e2ee": "required", "verified_only": True, "require_mention": True,
                   "allowed_users": sorted(matrix_ids[m] for m in members if m in matrix_ids),
                   "display_name": f"{household_name} \U0001F916"},
        "consolidation": {"enabled": True, "schedule": "45 1 * * *"},
        "digest": {"enabled": True, "schedule": "0 18 * * 0"},
        "session_reset": {"mode": "daily", "at_hour": 3},
    }
    if calendar_people is not None:
        agent["calendar"] = {"enabled": True, "free_busy": {p: p.capitalize() for p in sorted(members) if p in calendar_people}}
    return agent


def write_definition(runtime: Any, agent: Mapping[str, Any], household_name: str) -> None:
    from gateway import people as pp
    path = pp.write_definition(runtime, agent)
    text = path.read_text()
    first_two = pp.HEADER.format(name=agent["name"], agent=agent["name"])
    if text.startswith(first_two):                      # its own header, not People's
        path.write_text(HEADER.format(name=household_name, agent=agent["name"]) + text[len(first_two):])


def _step(steps: List[dict], sid: str, state: str, detail: str = "") -> None:
    for s in steps:
        if s["id"] == sid:
            s.update(state=state, detail=detail)
            return
    steps.append({"id": sid, "label": LABELS.get(sid, sid), "state": state, "detail": detail})


def _plain(e: Exception) -> str:
    text = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
    return text[:300]


def set_up(runtime: Any, env: Mapping[str, str], hid: str, db: Any, matrix: Optional[Any] = None,
           calendar: Optional[Any] = None, save=lambda steps: None) -> List[dict]:
    """Blocking. Make (or finish making) the household's agent; safe to run again: what is done is kept."""
    from gateway import people as pp
    from gateway.agent_runtime import private_agents_dir
    steps: List[dict] = []
    mgr = pp.People(runtime, db, matrix=(lambda r: matrix) if matrix else None,
                    calendar=(lambda r: calendar) if calendar else None)
    agents = {n: runtime.load(n) for n in runtime.defined()}
    data = hh.materialise(env, agents)
    h = hh.find(data, hid)
    if hid == hh.FIRST:
        raise hh.HouseholdError("The first household's agent is agents/household.yaml, set up by hand.")
    name = hh.agent_name(hid)
    if name in runtime.defined() and not runtime.is_private(name):
        raise hh.HouseholdError(f"There is an agent called {name} in the repo already.")
    members = hh.members(hh.homes_of(data, agents), hid)
    path = private_agents_dir(env) / f"{name}.yaml"

    # 1. the definition
    try:
        if path.exists():
            agent = pp.read_definition(path)
            _step(steps, "definition", "ok", "Kept from before")
        else:
            try:
                cal_on = bool(mgr.calendar().running())
            except Exception:
                cal_on = False
            cal_people = sorted({(a.get("calendar") or {}).get("person") for a in agents.values()} - {None}) if cal_on else None
            mx_ids = hh.person_matrix_ids(env)
            try:
                mx = mgr.matrix()
                for m in members:                        # people set up by hand: their chat name is their username
                    if m not in mx_ids and not mx.available(m):
                        mx_ids[m] = mx.user_id(m)
            except Exception:
                pass
            agent = template(runtime, hid, h.get("name") or hid, members, cal_people, mx_ids, hh.addons_of(data, hid))
            write_definition(runtime, agent, h.get("name") or hid)
            _step(steps, "definition", "ok", "Written")
    except Exception as e:
        _step(steps, "definition", "failed", _plain(e))
        for sid in STEPS[1:]:
            _step(steps, sid, "skipped", "Needs the definition")
        save(steps)
        return steps
    # Its household learns its agent. Read again and only that written, one writer at a time (7 Dec): the steps above
    # ask the chat and the calendar server, and what was read before them put a move or a rename made meanwhile back.
    with hh.locked(env):
        data = hh.materialise(env, agents)
        h = hh.find(data, hid)
        if h.get("agent") != name:
            h["agent"] = name
            hh.write(env, data)
    save(steps)

    # 2. its chat account and the household's group chat
    made = False
    if (agent.get("matrix") or {}).get("home_room"):
        _step(steps, "room", "ok", "Made before")
    else:
        _step(steps, "room", "running")
        save(steps)
        try:
            login = mgr.agent_login(name)
            from gateway import household_room_power as hrp
            room = hrp.make_room(mgr.matrix(), login["LOGOS_MATRIX_ACCESS_TOKEN"], hid, h.get("name") or hid,
                                 list((agent.get("matrix") or {}).get("allowed_users") or []))
            agent.setdefault("matrix", {})["home_room"] = room
            write_definition(runtime, agent, h.get("name") or hid)
            made = True                 # its step is finished below, by what the reconcile that invites its people reports
        except Exception as e:
            _step(steps, "room", "failed", _plain(e))
    save(steps)
    # Its household admins may remove people from it (gateway/household_room_power.py); also at every gateway start.
    if (agent.get("matrix") or {}).get("home_room"):
        from gateway import household_room_power as hrp
        entry: dict = {"state": "failed"}
        try:
            login = mgr.agent_login(name)
            report = hrp.reconcile(runtime, env, matrix=mgr.matrix(), only=hid, audit=hrp.audit_log,
                                   login=lambda _n: (login.get("LOGOS_MATRIX_USER_ID", ""), login.get("LOGOS_MATRIX_ACCESS_TOKEN", "")))
            entry = next((r for r in report if r.get("household") == hid), entry)
        except Exception as e:
            logger.warning("households: the group's levels for %s were not set: %s", hid, _plain(e))
        if made:
            got = entry.get("members") or {}
            if entry.get("state") == "failed" or got.get("failed"):
                _step(steps, "room", "failed", "People not invited yet")
            else:
                _step(steps, "room", "ok", "People invited" if got.get("invited") else "Made")
        save(steps)

    # 3. start it (the noticeboard, voice and calendar service learn its key as it starts)
    _step(steps, "agent", "running", "Starting (a minute or two)")
    save(steps)
    try:
        code = runtime.up(name, load_model=False)
        _step(steps, "agent", "ok" if code == 0 else "failed", "Running" if code == 0 else f"Did not start ({runtime.phase(name)})")
    except Exception as e:
        _step(steps, "agent", "failed", _plain(e))
    save(steps)

    # 4. the calendars: its people's walls and the household's own shared calendars
    try:
        cal = mgr.calendar()
        if cal.running():
            cal.up()
            _step(steps, "calendar", "ok", "Its shared calendars are ready")
        else:
            _step(steps, "calendar", "skipped", "No calendar server here")
    except Exception as e:
        _step(steps, "calendar", "failed", _plain(e))
    save(steps)
    return steps
