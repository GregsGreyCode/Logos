"""Settings › Permissions, the restart flow (4 Dec): the agent's sandbox is built from the household's table.

What a lowered cell takes out of the sandbox is said in one place (gateway/permission_table.py ``shape``): the tools the
agent is no longer shown (hermes: ``mcp_servers.<name>.tools.exclude``, a whole server or a Logos plugin left out) and
the routines that are not installed while their subject is lowered, back once it is raised. ``logos-agent up`` builds
the sandbox as it last was; only ``--permissions-waiting`` (Restart now on the page) takes what waits, and notes it as
built once the sandbox is Ready. No table, or a table nobody restarted from: the config and the jobs exactly as before.
Each service still refuses a lowered agent at every call: that is the guarantee, this only follows it."""
import yaml

from gateway import permission_table as pt
from tests.unit.test_agent_runtime import FakeRunner, repo, rt  # noqa: F401  (the runtime's fixtures)

MAILY = {"matrix": {"enabled": True}, "noticeboard": True, "calendar": {"enabled": True, "person": "sam"},
         "mail": {"enabled": True, "person": "sam", "calendar": True}, "web": {"enabled": True},
         "house": {"enabled": True, "domains": ["light", "scene", "todo"]}}
TOKENS = dict(noticeboard_token="n", calendar_token="c", web_token="w", house_token="h", mail_token="m",
              advisor_token="a", alerts_token="l")


def test_no_table_the_config_is_byte_for_byte_as_before(repo):
    r = rt(repo)
    agent = {**r.load("alpha"), **MAILY}
    plain = r.config_text("alpha", agent, **TOKENS)
    assert r.config_text("alpha", agent, **TOKENS, shape=None) == plain
    assert r.config_text("alpha", agent, **TOKENS, shape=pt.shape({})) == plain
    assert r.config_text("alpha", agent, **TOKENS, shape=pt.shape({"calendar.own_write": "suggest"})) == plain
    assert "tools:\n    exclude" not in plain and "logos-homelab" in plain


def test_the_config_leaves_out_the_tools_of_lowered_cells(repo):
    r = rt(repo)
    agent = {**r.load("alpha"), **MAILY}
    cfg = yaml.safe_load(r.config_text("alpha", agent, **TOKENS, shape=pt.shape(
        {"email.read": "none", "web.search": "none", "lights.lights": "read", "network.homelab": "none"})))
    assert "mail" not in cfg["mcp_servers"] and "calendar" in cfg["mcp_servers"]
    assert cfg["mcp_servers"]["logos_web"]["tools"] == {"exclude": ["read_page", "search_web"]}
    assert cfg["mcp_servers"]["logos_web"]["headers"] == {"Authorization": "Bearer w"}
    assert cfg["mcp_servers"]["house"]["tools"] == {"exclude": ["activate_scene", "list_scenes", "set_lights"]}
    assert "tools" not in cfg["mcp_servers"]["calendar"]
    assert "logos-homelab" not in cfg["plugins"]["enabled"] and "logos-skills-library" in cfg["plugins"]["enabled"]
    assert cfg["agent"]["disabled_toolsets"] == ["web", "browser"]
    # A server the agent does not have is not invented for the sake of a rule.
    bare = yaml.safe_load(r.config_text("alpha", r.load("alpha"), shape=pt.shape({"web.search": "none"})))
    assert "mcp_servers" not in bare


def _jobs(runner):
    return sorted(c[-1].split("--name ")[1].split(" ")[0] for c in runner.matching("openshell", "sandbox", "exec")
                  if "cron create" in c[-1])


def test_jobs_pause_with_a_lowered_subject_and_come_back(repo):
    agent = None
    seen = {}
    for label, paused in (("as before", ()), ("lowered", pt.shape({"email.read": "none", "calendar.own_write": "none"})["jobs"]),
                          ("raised", pt.shape({})["jobs"])):
        runner = FakeRunner()
        r = rt(repo, runner)
        agent = {**r.load("alpha"), **MAILY}
        r.ensure_jobs("alpha", agent, "logos-home-alpha", paused) if label != "as before" else r.ensure_jobs(
            "alpha", agent, "logos-home-alpha")
        seen[label] = _jobs(runner)
    assert {"mail-calendar", "plan-kinds"} <= set(seen["as before"])
    assert set(seen["as before"]) - set(seen["lowered"]) == {"mail-calendar", "plan-kinds"}
    assert seen["raised"] == seen["as before"]
    runner = FakeRunner()
    r = rt(repo, runner)
    house = {**r.load("alpha"), "role": "household", "house": {"enabled": True, "domains": ["todo"]}}
    r.ensure_jobs("alpha", house, "logos-home-alpha")
    assert "lists-mirror" in _jobs(runner)
    runner = FakeRunner()
    rt(repo, runner).ensure_jobs("alpha", house, "logos-home-alpha", pt.shape({"lists.household": "none"}, "household")["jobs"])
    assert "lists-mirror" not in _jobs(runner)


def _config_written(runner):
    return next(i for c, i in zip(runner.calls, runner.inputs) if c[:2] == ["docker", "run"] and "cat > /v/config.yaml" in c[-1])


def test_up_builds_the_sandbox_as_it_was_and_only_the_flag_takes_what_waits(repo, capsys):
    env = {"HOME": str(repo), "XDG_CONFIG_HOME": str(repo / ".test-config"), "LOGOS_HOME": str(repo / ".logos")}
    runner = FakeRunner()
    assert rt(repo, runner, env).up("alpha") == 0
    before = _config_written(runner)
    jobs_before = _jobs(runner)
    # A cell lowered on the page: any other restart (a deploy, the agent's own settings) changes nothing in the sandbox.
    pt.save(env, "home", {"agents": {"alpha": {"network.homelab": "none", "skills.library": "none"}}, "log": []})
    runner = FakeRunner()
    assert rt(repo, runner, env).up("alpha") == 0
    assert _config_written(runner) == before and _jobs(runner) == jobs_before
    assert len(pt.waiting(pt.load(env, "home"), "alpha")) == 2 and "sandbox" not in pt.load(env, "home")
    # Restart now: built with them, and noted as built.
    runner = FakeRunner()
    assert rt(repo, runner, env).up("alpha", take_waiting=True) == 0
    cfg = yaml.safe_load(_config_written(runner))
    assert "logos-homelab" not in cfg["plugins"]["enabled"] and "logos-skills-library" not in cfg["plugins"]["enabled"]
    assert pt.waiting(pt.load(env, "home"), "alpha") == []
    assert "2 waiting change(s) are now in the sandbox" in capsys.readouterr().out
    # And it stays built that way at the next plain restart.
    runner = FakeRunner()
    assert rt(repo, runner, env).up("alpha") == 0
    assert yaml.safe_load(_config_written(runner)) == cfg


def test_a_sandbox_that_does_not_come_up_keeps_the_changes_waiting(repo):
    env = {"HOME": str(repo), "XDG_CONFIG_HOME": str(repo / ".test-config"), "LOGOS_HOME": str(repo / ".logos")}
    pt.save(env, "home", {"agents": {"alpha": {"network.homelab": "none"}}, "log": []})
    runner = FakeRunner()
    runner.after_create = "Error"
    assert rt(repo, runner, env).up("alpha", take_waiting=True) == 1
    assert len(pt.waiting(pt.load(env, "home"), "alpha")) == 1 and "sandbox" not in pt.load(env, "home")
