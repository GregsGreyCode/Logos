"""House rules (docs/house-rules.md): the file, their place in an agent's instructions, and the restart they wait for."""
import types

import pytest

from gateway import agent_settings as S, agent_settings_api as asa, house_rules as R, households as hh
from gateway.lib.redact import redact_sensitive_text
from tests.unit.test_agent_runtime import repo, rt  # noqa: F401  (repo is a fixture)

SOUL = ("# Juno\n\nYou are Juno.\n\n<!-- logos:name -->\n## Your name\n\nJuno\n<!-- /logos:name -->\n\n"
        "## Facts\n\nCheck.\n\n### Dates\n\nToo.\n```\n## not a heading\n```\n\n# Voice notes\n\nShort.\n")


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config")}


def test_kept_per_household_and_removed(env):
    assert R.get(env, "household") == {} and R.save(env, "household", "Be brief.", "ann", "Ann", now=5)
    assert R.get(env, "household") == {"text": "Be brief.", "by": "ann", "by_name": "Ann", "ts": 5}
    assert R.get(env, "rivers") == {} and R.get(env, None) == {}
    assert not R.save(env, "household", "Be brief.")                      # nothing changed
    assert R.path(env).stat().st_mode & 0o777 == 0o600
    with pytest.raises(R.Invalid):
        R.save(env, "household", "Mine", was=R.version("older"))          # someone else saved meanwhile
    assert R.save(env, "household", "", was=R.version("Be brief.")) and R.get(env, "household") == {}


def test_a_file_that_cannot_be_read_is_never_written_over(env):
    R.save(env, "household", "Be brief.")
    R.path(env).write_text("{broken")
    assert R.get(env, "household") == {}
    with pytest.raises(R.Invalid):
        R.save(env, "household", "New")
    assert R.path(env).read_text() == "{broken"


def test_what_is_refused():
    assert R.check("  a \r\nb  ") == "a\nb" and R.check("") == ""
    for bad in (None, 3, "x" * (R.LIMIT + 1), "a\x07b", "<!-- /logos:house-rules -->"):
        with pytest.raises(R.Invalid):
            R.check(bad)
    with pytest.raises(R.Invalid):
        R.check("the key is sk-ant-REDACTED", redact_sensitive_text)


def test_topics_leave_out_the_personality_and_the_house_rules():
    soul = SOUL + "\n" + R.section("Be brief.\n\n## Pets\n\nFeed the cat.")
    assert [t["title"] for t in R.topics(soul)] == ["Facts", "Voice notes"]
    assert "### Dates" in R.topics(soul)[0]["text"] and "## not a heading" in R.topics(soul)[0]["text"]
    assert R.house_part(soul) == "Be brief.\n\n## Pets\n\nFeed the cat." and R.house_part(SOUL) == ""
    both = R.shared({"a": SOUL, "b": SOUL.replace("Short.", "Long.")})
    assert [(t["title"], t["agents"]) for t in both] == [("Facts", ["a", "b"]), ("Voice notes", ["a"]), ("Voice notes", ["b"])]


def test_only_the_agents_of_that_household_get_them(env):
    agents = {"household": {"name": "household", "role": "household", "owners": ["ann"]}, "ann": {"name": "ann", "owners": ["ann"]},
              "kim": {"name": "kim", "owners": ["kim"]}}
    fake = types.SimpleNamespace(env=env, defined=lambda: list(agents), load=lambda n: agents[n])
    assert R.of_agent(fake, agents["ann"], hh) == ""
    R.save(env, "household", "Be brief.")
    assert [R.of_agent(fake, agents[n], hh) for n in agents] == ["Be brief.", "Be brief.", ""]


def test_in_the_instructions_up_writes(repo):
    env = {"HOME": str(repo), "XDG_CONFIG_HOME": str(repo / ".test-config")}
    r = rt(repo, None, env=env)
    name = r.defined()[0]
    agent = {**r.load(name), "role": "household"}
    before = r.soul_text(agent)
    assert R.MARK[0] not in before
    R.save(env, "household", "Be brief.")
    assert r.soul_text(agent) == before.rstrip() + "\n\n" + R.section("Be brief.")


def test_a_change_waits_for_a_restart(env):
    agents = {"household": {"name": "household", "role": "household", "owners": ["ann"]}, "ann": {"name": "ann", "owners": ["ann"]},
              "kim": {"name": "kim", "owners": ["kim"]}}
    fake = types.SimpleNamespace(env=env, defined=lambda: list(agents), load=lambda n: agents[n])
    waits = lambda: [n for n in agents if asa.waits(fake, n, agents[n])]      # noqa: E731
    up = lambda n: S.note_house(env, n, R.version(R.house_part(SOUL + R.section(R.of_agent(fake, agents[n], hh)))))    # noqa: E731
    up("kim")
    assert waits() == [] and not S.agent_dir(env, "kim").exists()                 # none, and none ever: no folder made
    R.save(env, "household", "Be brief.")
    assert waits() == ["household", "ann"]
    up("ann")
    assert waits() == ["household"]
    R.save(env, "household", "")                                           # taken away: still in the running agent
    assert waits() == ["ann"]
    R.save(env, "household", "Be brief.")                                  # and put back as they were
    assert waits() == ["household"]
    up("household")
    agents["household"]["owners"] = ["ann", "kim"]                            # someone joins the household
    assert waits() == ["kim"]


def test_how_an_agent_is(env, monkeypatch):
    rt_ = types.SimpleNamespace(env=env, is_stopped=lambda n: n == "off")
    planned = set()
    monkeypatch.setattr(asa.agent_outages, "planned", lambda env, n: n in planned or None)
    up, down = types.SimpleNamespace(running=True), types.SimpleNamespace(running=False)
    assert [asa.state_of(rt_, *x) for x in (("a", up), ("off", down), ("a", None))] == ["running", "stopped", "down"]
    planned.add("a")
    assert asa.state_of(rt_, "a", down) == "restarting"
    assert asa.states_of({}, rt_, ["a"]) == {}                            # cannot be asked: nothing said
