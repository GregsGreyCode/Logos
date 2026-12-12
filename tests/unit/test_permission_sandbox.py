"""Settings › Permissions, the restart flow (4 Dec): the agent's sandbox is built from the household's table.

What a lowered cell takes out of the sandbox is said in one place (gateway/permission_table.py ``shape``): the tools the
agent is no longer shown (hermes: ``mcp_servers.<name>.tools.exclude``, a whole server or a Logos plugin left out) and
the routines that are not installed while their subject is lowered, back once it is raised. Any ``logos-agent up``
builds the sandbox with what was chosen and notes it as built once the sandbox is Ready (the people are then told);
the routines do not even wait for that (``sync_permission_jobs``). No table, or a table nobody restarted from: the config and the jobs exactly as before.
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
    assert cfg["mcp_servers"]["logos_web"]["tools"] == {"exclude": ["find_product", "find_table", "read_page", "search_web"]}
    assert cfg["mcp_servers"]["logos_web"]["headers"] == {"Authorization": "Bearer w"}
    assert cfg["mcp_servers"]["house"]["tools"] == {"exclude": ["activate_scene", "list_scenes", "set_lights"]}
    assert "tools" not in cfg["mcp_servers"]["calendar"]
    assert "logos-homelab" not in cfg["plugins"]["enabled"] and "logos-skills-library" in cfg["plugins"]["enabled"]
    assert cfg["agent"]["disabled_toolsets"] == ["web", "browser", "delegation"]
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


def test_any_restart_takes_what_waits_and_leaves_a_note_for_the_people(repo, capsys):
    env = {"HOME": str(repo), "XDG_CONFIG_HOME": str(repo / ".test-config"), "LOGOS_HOME": str(repo / ".logos")}
    runner = FakeRunner()
    assert rt(repo, runner, env).up("alpha") == 0
    before = _config_written(runner)
    assert pt.take_took(env) == []                      # nothing waited: nobody is told of that restart
    # A cell lowered on the page: the next restart, whatever it is for (a deploy, the agent's own settings), takes it.
    pt.save(env, "home", {"agents": {"alpha": {"network.homelab": "none", "skills.library": "none"}}, "log": []})
    assert len(pt.waiting(pt.load(env, "home"), "alpha")) == 2
    runner = FakeRunner()
    assert rt(repo, runner, env).up("alpha") == 0
    cfg = yaml.safe_load(_config_written(runner))
    assert "logos-homelab" not in cfg["plugins"]["enabled"] and "logos-skills-library" not in cfg["plugins"]["enabled"]
    assert pt.waiting(pt.load(env, "home"), "alpha") == []
    assert "2 waiting change(s) are now in the sandbox" in capsys.readouterr().out
    took = pt.take_took(env)
    assert [(t["household"], t["agent"], [c["cell"] for c in t["changes"]]) for t in took] == [
        ("home", "alpha", ["network.homelab", "skills.library"])]
    assert pt.take_took(env) == []                      # told once
    # And it stays built that way at the next restart, of which nobody is told again.
    runner = FakeRunner()
    assert rt(repo, runner, env).up("alpha") == 0
    assert yaml.safe_load(_config_written(runner)) == cfg and pt.take_took(env) == []
    assert "waiting change" not in capsys.readouterr().out
    # Put back as it was (only after a restart from the page failed): the tools as last built, the change still waits.
    pt.save(env, "home", {**pt.load(env, "home"), "agents": {}})
    runner = FakeRunner()
    assert rt(repo, runner, env).up("alpha", as_built=True) == 0
    assert yaml.safe_load(_config_written(runner)) == cfg
    assert len(pt.waiting(pt.load(env, "home"), "alpha")) == 2 and pt.take_took(env) == []
    runner = FakeRunner()
    assert rt(repo, runner, env).up("alpha") == 0
    assert _config_written(runner) == before and pt.waiting(pt.load(env, "home"), "alpha") == []


def test_a_sandbox_that_does_not_come_up_keeps_the_changes_waiting(repo):
    env = {"HOME": str(repo), "XDG_CONFIG_HOME": str(repo / ".test-config"), "LOGOS_HOME": str(repo / ".logos")}
    pt.save(env, "home", {"agents": {"alpha": {"network.homelab": "none"}}, "log": []})
    runner = FakeRunner()
    runner.after_create = "Error"
    assert rt(repo, runner, env).up("alpha") == 1
    assert len(pt.waiting(pt.load(env, "home"), "alpha")) == 1 and "sandbox" not in pt.load(env, "home")
    assert pt.take_took(env) == []


class Crons(FakeRunner):
    """A sandbox whose `hermes cron` remembers what was created and removed."""

    def __init__(self, jobs=(), **kw):
        super().__init__(**kw)
        self.jobs = {n: f"{i:08x}" for i, n in enumerate(jobs, 0xabc000)}

    def run(self, argv, *, input=None, text=True):
        from tests.unit.test_agent_runtime import Completed
        argv = list(argv)
        if argv[:3] == ["openshell", "sandbox", "exec"]:
            script = argv[-1]
            if "cron list" in script:
                self.calls.append(argv); self.inputs.append(input)
                return Completed(0, "".join(f"  {i} [active]\n    Name:      {n}\n" for n, i in self.jobs.items()), "")
            if "cron remove " in script:
                gone = script.split("cron remove ")[1].split()[0]
                self.jobs = {n: i for n, i in self.jobs.items() if i != gone}
            if "cron create --name " in script:
                n = script.split("--name ")[1].split(" ")[0]
                self.jobs[n] = f"{len(self.jobs) + 0xdef000:08x}"
        return super().run(argv, input=input, text=text)


def test_routines_stop_and_come_back_at_once_without_a_restart(repo, monkeypatch):
    env = {"HOME": str(repo), "XDG_CONFIG_HOME": str(repo / ".test-config"), "LOGOS_HOME": str(repo / ".logos")}
    runner = Crons(["brain-commit", "mail-calendar", "plan-kinds"], listing="alpha  openshell  now  Ready\n")
    r = rt(repo, runner, env)
    monkeypatch.setattr(r, "load", lambda name, settings=True, _l=r.load: {**_l(name), **MAILY})
    # Nothing lowered: nothing is touched, nothing is written.
    assert r.sync_permission_jobs("alpha") == {"paused": [], "back": []}
    assert not any("cron remove" in c[-1] or "cron create" in c[-1] for c in runner.calls) and pt.households(env) == []
    # Calendar events from email lowered: its routine is removed now; the tools still wait for a restart.
    pt.save(env, "home", {"agents": {"alpha": {"calendar.from_email": "none", "calendar.own_read": "none"}}, "log": []})
    assert {w["cell"]: w["kind"] for w in pt.waiting(pt.load(env, "home"), "alpha")} == {
        "calendar.from_email": "follows", "calendar.own_read": "routine"}
    assert r.sync_permission_jobs("alpha") == {"paused": ["mail-calendar", "plan-kinds"], "back": []}
    assert sorted(runner.jobs) == ["brain-commit"]
    assert not any(c[:3] == ["openshell", "sandbox", "create"] for c in runner.calls)      # no restart
    assert {w["cell"]: w["kind"] for w in pt.waiting(pt.load(env, "home"), "alpha")} == {"calendar.from_email": "follows"}
    assert r.sync_permission_jobs("alpha") == {"paused": [], "back": []}                   # again: nothing to do
    # Raised back: created again, with what the monitor last saw and the chat it speaks in.
    pt.save(env, "home", {**pt.load(env, "home"), "agents": {}})
    assert {w["cell"]: w["kind"] for w in pt.waiting(pt.load(env, "home"), "alpha")} == {
        "calendar.from_email": "routine", "calendar.own_read": "routine"}
    n = len(runner.calls)
    assert r.sync_permission_jobs("alpha") == {"paused": [], "back": ["mail-calendar", "plan-kinds"]}
    assert sorted(runner.jobs) == ["brain-commit", "mail-calendar", "plan-kinds"]
    said = " | ".join(c[-1] for c in runner.calls[n:])
    assert "carry_monitor_state.py restore" in said and "carry_monitor_state.py origin" in said
    assert pt.waiting(pt.load(env, "home"), "alpha") == [] and "routines" not in pt.load(env, "home")


def test_an_agent_that_is_not_running_keeps_its_routine_waiting_for_the_next_restart(repo, monkeypatch):
    import pytest
    from gateway.agent_runtime import AgentRuntimeError
    env = {"HOME": str(repo), "XDG_CONFIG_HOME": str(repo / ".test-config"), "LOGOS_HOME": str(repo / ".logos")}
    pt.save(env, "home", {"agents": {"alpha": {"calendar.own_read": "none"}}, "log": []})
    runner = Crons(["plan-kinds"])                     # no sandbox listed: it is down
    r = rt(repo, runner, env)
    with pytest.raises(AgentRuntimeError):
        r.sync_permission_jobs("alpha")
    assert runner.jobs == {"plan-kinds": "00abc000"}
    assert [w["kind"] for w in pt.waiting(pt.load(env, "home"), "alpha")] == ["routine"]
    # The next restart, whatever it is for, leaves the job out and nothing waits.
    runner = FakeRunner()
    r = rt(repo, runner, env)
    r.ensure_jobs("alpha", {**r.load("alpha"), **MAILY}, "logos-home-alpha", pt.shape(pt.sandbox_levels(env, "alpha"))["jobs"])
    assert "plan-kinds" not in _jobs(runner) and "mail-calendar" in _jobs(runner)
    assert [c["kind"] for c in pt.note_built(env, "alpha")] == ["routine"]          # what `up` does once it is Ready
    assert pt.waiting(pt.load(env, "home"), "alpha") == []


def test_sub_agents_are_off_unless_asked_for_and_then_held_small(repo):
    """9 Dec: hermes's delegate_task. Off for every agent; ``subagents: true`` turns it on with Logos's limits
    (few, flat, short, timed out), never hermes's own (ten at once, 250 model calls each, no time limit)."""
    r = rt(repo)
    off = yaml.safe_load(r.config_text("alpha", r.load("alpha")))
    assert "delegation" in off["agent"]["disabled_toolsets"] and "delegation" not in off
    on = yaml.safe_load(r.config_text("alpha", {**r.load("alpha"), "subagents": True}))
    assert "delegation" not in on["agent"]["disabled_toolsets"]
    d = on["delegation"]
    assert d["max_spawn_depth"] == 1 and d["orchestrator_enabled"] is False and d["max_concurrent_children"] <= 2
    assert d["max_iterations"] <= on["agent"]["max_turns"] and 0 < d["child_timeout_seconds"] <= 900 and d["oneshot_max_children"] <= 3
    for not_yes in ("true", 1, "yes"):
        assert "delegation" not in yaml.safe_load(r.config_text("alpha", {**r.load("alpha"), "subagents": not_yes}))
