"""Settings › Permissions (5 Dec): a routine whose subject an agent may no longer touch is paused, and says so.

The job itself is taken out of the running agent at once (agent_runtime.sync_permission_jobs, tested in
test_permission_sandbox.py), so it cannot fire and find nothing. Nothing is deleted: the Routines page lists it as
"Paused: <agent> can't read email now", and once the cell is raised the job comes back by itself."""
import types

import pytest

from gateway import dashboard_api as d
from gateway import permission_table as pt


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config"), "LOGOS_HOME": str(tmp_path / "logos")}


# ── the map: which routine needs which access ───────────────────────────────────────────────────────────────────────

def test_every_routine_cell_has_plain_words_and_every_routine_a_name():
    assert {cell for _j, cell, _a, _w in pt.JOB_CELLS} == set(pt.JOB_REASONS)
    assert {j for j, *_ in pt.JOB_CELLS} == set(pt.JOB_NAMES)
    for why in pt.JOB_REASONS.values():
        assert why.startswith("can't ") and why.endswith(" now")


def test_the_map_of_routines_to_cells():
    assert pt.why_paused({"email.read": "none"}, "mail-calendar") == "email.read"
    assert pt.why_paused({"calendar.from_email": "none"}, "mail-calendar") == "calendar.from_email"
    # Both lowered: the first in the map is the one named (no mail at all says more than no dates from it).
    assert pt.why_paused({"email.read": "none", "calendar.from_email": "none"}, "mail-calendar") == "email.read"
    assert pt.why_paused({"calendar.own_write": "none"}, "plan-kinds") == "calendar.own_write"
    assert pt.why_paused({"calendar.own_write": "none"}, "plan-kinds", "household") == ""
    assert pt.why_paused({"calendar.household_read": "none"}, "plan-kinds", "household") == "calendar.household_read"
    assert pt.why_paused({"lists.household": "none"}, "lists-mirror", "household") == "lists.household"
    assert pt.why_paused({"lists.household": "none"}, "lists-mirror") == ""           # a person's agent has no such job
    assert pt.why_paused({"email.read": "read"}, "mail-calendar") == ""               # only No access pauses it
    assert pt.why_paused({}, "mail-calendar") == ""


# ── paused and back ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_lowered_cell_pauses_its_routine_and_raising_it_brings_it_back(env):
    assert pt.paused_routines(env, "alex") == []                                       # no table at all
    pt.save(env, "home", {"agents": {"alex": {"email.read": "none"}}, "log": []})
    pt.note_routines(env, "alex")                                                      # the running agent matched at once
    assert pt.paused_routines(env, "alex") == [{"job": "mail-calendar", "name": "calendar events from email",
                                                 "cell": "email.read", "why": "can't read email now", "waits": False}]
    pt.save(env, "home", {**pt.load(env, "home"), "agents": {}})
    assert pt.paused_routines(env, "alex") == []


def test_one_the_running_agent_still_has_waits_for_its_next_start(env):
    pt.save(env, "home", {"agents": {"alex": {"calendar.own_write": "none"}}, "log": []})   # not matched: agent was down
    assert [(p["job"], p["why"], p["waits"]) for p in pt.paused_routines(env, "alex")] == [
        ("plan-kinds", "can't change the calendar now", True)]


def test_a_routine_the_agent_never_had_is_not_shown_as_paused(env):
    pt.save(env, "home", {"agents": {"alex": {"email.read": "none", "calendar.own_read": "none"}}, "log": []})
    assert [p["job"] for p in pt.paused_routines(env, "alex")] == ["mail-calendar", "plan-kinds"]
    assert [p["job"] for p in pt.paused_routines(env, "alex", has=lambda j: j == "plan-kinds")] == ["plan-kinds"]
    assert pt.paused_routines({"LOGOS_HOME": "/nonexistent/nowhere"}, "alex") == []


def test_the_household_agent_by_its_own_cells(env):
    pt.save(env, "home", {"agents": {"household": {"lists.household": "none", "calendar.own_read": "none"}}, "log": []})
    assert [(p["job"], p["why"]) for p in pt.paused_routines(env, "household", "household")] == [
        ("lists-mirror", "can't use the shared lists now")]


def test_the_routines_page_is_given_what_is_paused(env):
    pt.save(env, "home", {"agents": {"household": {"lists.household": "none"}}, "log": []})
    runtime = types.SimpleNamespace(env=env, load=lambda n: {"name": n, "role": "household"},
                                    has_permission_job=lambda agent, job: job == "lists-mirror")
    assert [p["job"] for p in d.routines_paused(runtime, "household")] == ["lists-mirror"]
    runtime.has_permission_job = lambda agent, job: False
    assert d.routines_paused(runtime, "household") == []
    runtime.load = lambda n: (_ for _ in ()).throw(KeyError(n))
    assert d.routines_paused(runtime, "nobody") == []
