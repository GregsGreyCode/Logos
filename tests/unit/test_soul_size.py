"""Every agent's SOUL.md, assembled from the repo's souls, stays well under hermes's limit.

`up` refuses a SOUL.md longer than SOUL_MAX_CHARS (agent_runtime.SOUL_MAX_CHARS, hermes
context_file_max_chars): the agent then keeps its old sandbox, and a deploy ends "Updated with
problems". This catches the growth in CI, with room left for what each machine adds (its Docmost docs,
its robot vacuum's presets, its notes about the lights) and for a persona edited on the dashboard.
"""
import json
import os
import shutil
from pathlib import Path

import pytest

from gateway import household_agents, people
from gateway.agent_runtime import SOUL_MAX_CHARS, AgentRuntime

REPO = Path(__file__).resolve().parents[2]
WARN_AT = 72_000                      # a warning margin below the hard SOUL_MAX_CHARS (56,000 of 60,000 until 7 Dec)


@pytest.fixture
def runtime(tmp_path):
    """The repo's agents on a machine with every optional part set up, so each soul is at its longest."""
    cfg = tmp_path / "config" / "logos"
    cfg.mkdir(parents=True)
    (cfg / "docmost").write_text("DOCMOST_URL=https://docs.example\nDOCMOST_READ_ROOTS=r1\nDOCMOST_SPACES=Home\n")
    robot = cfg / "house-vacuum.json"
    robot.write_text(json.dumps({"entity": "vacuum.example_robot", "room_names": {"3": "Study"},
                                 "presets": {"After dinner": {"rooms": ["Kitchen", "Hall"], "mode": "hoover",
                                                              "description": "Crumbs after a meal."}}}))
    os.chmod(robot, 0o600)
    (cfg / "house-devices.json").write_text('{"devices": "all"}')
    os.chmod(cfg / "house-devices.json", 0o600)
    (cfg / "house-notes.md").write_text("The hall light is the one by the front door. " * 10)
    people_agents = tmp_path / ".logos" / "people" / "agents"     # a person's own agent, kept outside the repo
    people_agents.mkdir(parents=True)
    shutil.copy(REPO / "agents" / "examples" / "person.yaml", people_agents / "sam.yaml")
    return AgentRuntime(REPO, None, env={"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config")})


def agents(r):
    found = {n: r.load(n) for n in ("sam", "household", "dev")}
    found["sam as admin"] = {**found["sam"], "advisor": {**found["sam"]["advisor"], "admin": True}}
    found["new household"] = household_agents.template(r, "h2", "Second", ["alex", "sam"], ["alex", "sam"], {}, {})
    found["new person"] = people.template(r, "sam", "Sam", {"calendar": True, "email": True, "household": True},
                                          matrix_id="@sam:example.org", today="2026-01-01")
    return found


def test_every_agents_soul_is_well_under_the_limit(runtime):
    assert WARN_AT < SOUL_MAX_CHARS
    sizes = {name: len(runtime.soul_text(agent)) for name, agent in agents(runtime).items()}
    over = {n: s for n, s in sizes.items() if s > WARN_AT}
    assert not over, (f"SOUL.md over {WARN_AT:,} characters (the hard limit is {SOUL_MAX_CHARS:,}): {over}. "
                      "Tighten souls/_shared/*.md first: every rule added makes a small model follow the others a little less.")


def test_the_longest_souls_have_every_part(runtime):
    """The measurement is of the full soul: the docs, the robot vacuum and the home's notes are in it."""
    sam = runtime.soul_text(runtime.load("sam"))
    for part in ("## The homelab docs", "## The hoover", "### This home's robot vacuum presets", "## The home's other devices",
                 "### About this home's lights", "## Your person's email", "## The calendar"):
        assert part in sam, part
