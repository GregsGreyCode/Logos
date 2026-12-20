"""What each sandbox and service uses of this machine, from the kernel's files (20 Dec; gateway/container_stats.py)."""
import types

from gateway import agent_figures, agent_outages as ao
from gateway import container_stats as cs
from gateway import metrics

U = "0f9c1d2e-aaaa-bbbb-cccc-0123456789ab"
A, S, V = "a" * 64, "b" * 64, "c" * 64
PS = (f"{A} openshell-default--my-agent-{U}\n{S} openshell-default--my-agent-{U}-supervisor\n{V} logos-stt\n"
      f"{'d' * 64} someone-elses-database\nnot a line\n")


def runtime(out=PS, env=None):
    return types.SimpleNamespace(run=lambda cmd, check=True: out, env=env or {})


def group(root, cid, memory=500, cache=100, limit="2000", cpu=3_000_000, cpus="200000 100000", place="system.slice/docker-{}.scope"):
    d = root / place.format(cid)
    d.mkdir(parents=True, exist_ok=True)
    for name, text in (("memory.current", memory), ("memory.stat", f"anon 1\ninactive_file {cache}\n"), ("memory.max", limit),
                       ("cpu.stat", f"usage_usec {cpu}\nuser_usec 1\n"), ("cpu.max", cpus)):
        (d / name).write_text(f"{text}\n")


def test_a_container_is_an_agent_a_service_or_nothing_of_ours():
    assert cs.who(f"openshell-default--my-agent-{U}") == ("agent", "my-agent")
    assert cs.who(f"openshell-default--my-agent-{U}-supervisor") == ("service", "supervisor-my-agent")
    assert cs.who("logos-stt") == ("service", "stt") and cs.who("someone-elses-database") is None


def test_memory_leaves_out_the_cache_and_no_limit_is_none(tmp_path):
    group(tmp_path, A)
    group(tmp_path, V, limit="max", cpus="max 100000", place="docker/{}")
    rows = {r["name"]: r for r in cs.read(runtime(), tmp_path)}
    assert set(rows) == {"my-agent", "stt"}                     # the supervisor has no files here: left out, not zero
    assert rows["my-agent"] == {"kind": "agent", "name": "my-agent", "memory": 400, "limit": 2000, "cpu_seconds": 3.0, "cpus": 2.0}
    assert rows["stt"]["limit"] is None and rows["stt"]["cpus"] is None


def test_the_processor_now_is_the_difference_over_the_time_between_two_looks(tmp_path):
    group(tmp_path, A)
    now = [10.0]

    def sleep(s):
        now[0] += 2.0                                           # the wait took longer than asked
        group(tmp_path, A, memory=700, cpu=4_000_000)
    got = cs.agent_now(runtime(), "my-agent", tmp_path, sleep, lambda: now[0])
    assert got == {"memory": 600, "limit": 2000, "cpu": 0.5, "cpus": 2.0}


def test_nothing_readable_gives_nothing(tmp_path):
    assert cs.read(runtime(), tmp_path) == [] and cs.agent_now(runtime(), "my-agent", tmp_path, lambda s: None) is None
    assert cs.agent_now(runtime(), "unknown", tmp_path) is None

    def broken(cmd, check=True):
        raise OSError("no docker")
    assert cs.read(types.SimpleNamespace(run=broken)) == []


def test_restarts_count_this_agents_and_which_were_crashes(tmp_path):
    env = {"LOGOS_HOME": str(tmp_path)}
    for name, why in (("alpha", "update"), ("alpha", "crash"), ("beta", "crash")):
        ao.begin(env, name, why)
        ao.finish(env, name, True)
    seen = {}
    ao.observe(env, seen, "alpha", True, 5e9)                  # down and back with nobody having planned it
    ao.observe(env, seen, "alpha", False, 5e9 + 60)
    assert agent_figures.restarts(runtime(env=env), "alpha") == {"all": 1, "crashes": 1}        # the old ones were dropped (30 days)
    assert agent_figures.restarts(runtime(env=env), "nobody") == {"all": 0, "crashes": 0}


def test_metrics_carry_them_by_agent_and_service():
    used = [{"kind": "agent", "name": "alpha", "memory": 400, "limit": 2000, "cpu_seconds": 3.0, "cpus": 2.0},
            {"kind": "service", "name": "stt", "memory": 900, "limit": None, "cpu_seconds": 1.5, "cpus": None}]
    text = metrics.render([], None, {}, {}, extra={"containers": used, "restarts": {"alpha": {"all": 3, "crashes": 1}}})
    for line in ('logos_agent_memory_bytes{agent="alpha"} 400', 'logos_agent_memory_limit_bytes{agent="alpha"} 2000',
                 'logos_agent_cpu_seconds_total{agent="alpha"} 3.0', 'logos_service_memory_bytes{component="stt"} 900',
                 'logos_agent_restarts_30d{agent="alpha",why="crash"} 1', 'logos_agent_restarts_30d{agent="alpha",why="planned"} 2'):
        assert line in text.splitlines()
    assert "logos_service_memory_limit_bytes{" not in text
