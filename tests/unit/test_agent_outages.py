"""An agent that is down: a restart Logos made is labelled (no alarm), an outage leaves a history line (14 Dec)."""
import types

from gateway import agent_outages as ao
from gateway import dashboard_api as d

T0 = 1_800_000_000.0           # a fixed day; times in UTC below


def agents():
    return {"gary": {"definition": {"display_name": "Gary's agent", "timezone": "UTC"}},
            "bela": {"definition": {"display_name": "Béla's agent", "timezone": "UTC", "role": "test"}}}


def st(running):
    return types.SimpleNamespace(running=running)


def look(app, env, running, now, stopped=(), who=None):
    runtime = types.SimpleNamespace(env=env)
    return d._agent_down_items(app, runtime, who or agents(), {"gary": st(running), "bela": st(False)}, set(stopped),
                               now, now - 7 * 86400)


def test_a_restart_by_logos_is_labelled_not_a_problem(tmp_path):
    env, app = {"LOGOS_HOME": str(tmp_path)}, {}
    ao.begin(env, "gary", "settings", now=T0)
    items = look(app, env, False, T0 + 30)
    assert [(i["kind"], i["type"], i["title"]) for i in items] == [
        ("agent_restarting", "update", "Gary's agent is restarting for a settings change")]
    assert items[0]["id"] == "restarting:gary"


def test_the_labels_name_the_reason(tmp_path):
    env = {"LOGOS_HOME": str(tmp_path)}
    for key, words in (("settings", "a settings change"), ("permissions", "a permissions change"), ("model", "a model change")):
        ao.begin(env, "gary", key, now=T0)
        assert look({}, env, False, T0 + 5)[0]["title"] == f"Gary's agent is restarting for {words}"
    ao.begin(env, "gary", "nonsense", now=T0)                               # an unknown reason is a plain restart
    assert look({}, env, False, T0 + 5)[0]["title"].endswith("for a restart")


def test_the_environment_says_why_when_no_reason_is_given(tmp_path):
    env = {"LOGOS_HOME": str(tmp_path), ao.ENV_REASON: "update"}
    ao.begin(env, "gary", now=T0)
    assert ao.planned(env, "gary", T0 + 1)["reason"] == "update"


def test_an_expired_marker_is_a_problem_again(tmp_path):
    env = {"LOGOS_HOME": str(tmp_path)}
    ao.begin(env, "gary", "settings", now=T0)
    (item,) = look({}, env, False, T0 + ao.EXPIRE_S + 1)
    assert (item["kind"], item["type"], item["id"]) == ("agent_down", "problem", "down:gary")


def test_a_planned_outage_leaves_a_history_line_with_its_reason(tmp_path):
    env, app = {"LOGOS_HOME": str(tmp_path)}, {}
    ao.begin(env, "gary", "settings", now=T0)
    look(app, env, False, T0 + 30)
    ao.finish(env, "gary", True, now=T0 + 75)
    (item,) = look(app, env, True, T0 + 120)
    assert item["kind"] == "agent_outage" and item["type"] == "update" and item["link"] == "#/agents/gary/settings"
    assert item["title"] == "Gary's agent was not running 08:00–08:01 (settings change)"  # T0 is 08:00:00 UTC
    assert len(ao.history(env, T0 + 200)) == 1                                    # the look added no second line
    assert [i["id"] for i in look(app, env, True, T0 + 240)] == [item["id"]]      # stable id


def test_an_unexpected_outage_is_recorded_as_such(tmp_path):
    env, app = {"LOGOS_HOME": str(tmp_path)}, {}
    (down,) = look(app, env, False, T0)
    assert down["type"] == "problem"
    (item,) = look(app, env, True, T0 + 240)
    assert item["title"] == "Gary's agent was not running 08:00–08:04 (stopped unexpectedly)"
    assert item["type"] == "update"
    again = {}                                                                    # kept through a gateway restart
    (kept,) = look(again, env, True, T0 + 300)
    assert kept["id"] == item["id"]


def test_stopped_on_purpose_and_test_agents_leave_nothing(tmp_path):
    env, app = {"LOGOS_HOME": str(tmp_path)}, {}
    assert look(app, env, False, T0, stopped=("gary",)) == []
    assert look(app, env, True, T0 + 240, stopped=("gary",)) == []
    assert ao.history(env, T0 + 300) == []                                        # and "bela" (a test agent) none either


def test_a_failed_restart_leaves_no_history_and_no_marker(tmp_path):
    env = {"LOGOS_HOME": str(tmp_path)}
    ao.begin(env, "gary", "settings", now=T0)
    ao.finish(env, "gary", False, now=T0 + 60)
    assert ao.planned(env, "gary", T0 + 61) is None and ao.history(env, T0 + 61) == []
    assert look({}, env, False, T0 + 61)[0]["type"] == "problem"


def test_history_is_modest(tmp_path):
    env = {"LOGOS_HOME": str(tmp_path)}
    for i in range(ao.KEEP_MAX + 20):
        ao.begin(env, "gary", "update", now=T0 + i * 100)
        ao.finish(env, "gary", True, now=T0 + i * 100 + 50)
    last = T0 + (ao.KEEP_MAX + 19) * 100 + 50
    assert len(ao.history(env, last)) == ao.KEEP_MAX
    assert ao.history(env, last + (ao.KEEP_DAYS + 1) * 86400) == []


def test_only_a_problem_alerts_the_phone():
    from gateway import notify_prefs, notify_watch as nw
    for kind, type_, alerts in (("agent_down", "problem", True), ("agent_restarting", "update", False),
                                ("agent_outage", "update", False)):
        item = {"id": "x", "kind": kind, "type": type_}
        assert notify_prefs.FEED_KIND[kind] == "agent_problems"
        assert (nw.watched(item) is not None) == alerts


def test_up_sets_the_marker_while_it_runs_and_keeps_the_outage(tmp_path, monkeypatch):
    from gateway.agent_runtime import AgentRuntime
    env = {"HOME": str(tmp_path), "LOGOS_HOME": str(tmp_path)}
    rt = AgentRuntime(tmp_path, env=env)
    during = {}

    def fake_up(name, load_model=True, as_built=False):
        during["mark"] = ao.planned(env, name)
        return 0
    monkeypatch.setattr(rt, "_up", fake_up)
    monkeypatch.setattr(rt, "is_stopped", lambda n: False)
    assert rt.up("gary", reason="settings") == 0
    assert during["mark"]["reason"] == "settings"
    assert ao.planned(env, "gary") is None
    (line,) = ao.history(env)
    assert line["agent"] == "gary" and line["reason"] == "settings"
    monkeypatch.setattr(rt, "_up", lambda *a, **k: 1)
    rt.up("gary")
    assert len(ao.history(env)) == 1 and ao.planned(env, "gary") is None          # a failed one: no line, no marker


# ── 16 Dec: a deploy's restart says nothing unless the agent is not back within the grace ────────────────────────

def stamp(ts):
    import datetime as dt
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def deployed(tmp_path, start, end=None):
    """What scripts/logos-deploy writes: a finished deploy in its history, or one running in its status."""
    import json
    if end is None:
        (tmp_path / "deploy-status.json").write_text(json.dumps({"state": "running", "started": stamp(start)}))
        return
    with (tmp_path / "deploy-history.jsonl").open("a") as f:
        f.write(json.dumps({"state": "done", "started": stamp(start), "finished": stamp(end)}) + "\n")
    (tmp_path / "deploy-status.json").write_text(json.dumps({"state": "done", "started": stamp(start), "finished": stamp(end)}))


def test_an_update_that_comes_back_in_time_says_nothing(tmp_path):
    env, app = {"LOGOS_HOME": str(tmp_path)}, {}
    deployed(tmp_path, T0)                                                        # a deploy running
    ao.begin(env, "gary", "update", now=T0 + 20)
    assert look(app, env, False, T0 + 60) == []                                   # restarting: nothing
    ao.finish(env, "gary", True, now=T0 + 110)
    deployed(tmp_path, T0, T0 + 150)
    assert look(app, env, True, T0 + 200) == []                                   # back: no history line either
    assert look(app, env, True, T0 + 3 * 86400) == []                             # nor later
    assert len(ao.history(env, T0 + 200)) == 1                                    # still kept, with its reason
    assert ao.history(env, T0 + 200)[0]["reason"] == "update"


def test_an_update_that_does_not_come_back_is_a_problem_after_the_grace(tmp_path):
    env, app = {"LOGOS_HOME": str(tmp_path)}, {}
    deployed(tmp_path, T0)
    ao.begin(env, "gary", "update", now=T0 + 20)
    ao.finish(env, "gary", False, now=T0 + 100)                                   # the recreate failed
    deployed(tmp_path, T0, T0 + 150)
    assert look(app, env, False, T0 + 150 + ao.GRACE_S - 1) == []                 # within the grace of the deploy's end
    (item,) = look(app, env, False, T0 + 150 + ao.GRACE_S + 1)
    assert (item["kind"], item["type"], item["id"]) == ("agent_down", "problem", "down:gary")
    assert "update" in item["text"]
    (line,) = look(app, env, True, T0 + 1200)                                     # back at last: its history line shows
    assert line["kind"] == "agent_outage" and line["title"].endswith("(update)")


def test_the_grace_counts_from_the_end_of_a_long_deploy(tmp_path):
    env, app = {"LOGOS_HOME": str(tmp_path)}, {}
    deployed(tmp_path, T0)
    ao.begin(env, "gary", "update", now=T0 + 10)
    assert look(app, env, False, T0 + 1000) == []                                 # the deploy still running
    assert ao.quiet_until(env, T0 + 10, T0 + 1000) == T0 + 1000 + ao.GRACE_S
    deployed(tmp_path, T0, T0 + 1200)
    ao.finish(env, "gary", True, now=T0 + 1300)                                   # slow, but within 5 min of the end
    assert look(app, env, True, T0 + 1400) == []


def test_an_update_back_too_late_leaves_its_line(tmp_path):
    env = {"LOGOS_HOME": str(tmp_path)}
    deployed(tmp_path, T0, T0 + 100)
    ao._save(env, {"restarting": {}, "history": [
        {"agent": "gary", "start": T0 + 20, "end": T0 + 100 + ao.GRACE_S + 60, "reason": "update"},
        {"agent": "gary", "start": T0 + 20000, "end": T0 + 20060, "reason": "unexpected"}]})
    titles = [i["title"] for i in look({}, env, True, T0 + 30000)]
    assert len(titles) == 2 and titles[0].endswith("(update)") and titles[1].endswith("(stopped unexpectedly)")


def test_an_update_with_no_deploy_known_has_the_grace_from_its_start(tmp_path):
    env = {"LOGOS_HOME": str(tmp_path)}                                           # `logos-agent up` by hand
    ao.begin(env, "gary", "update", now=T0)
    assert look({}, env, False, T0 + ao.GRACE_S - 1) == []
    assert look({}, env, False, T0 + ao.GRACE_S + 1)[0]["type"] == "problem"


def test_a_crash_outside_a_deploy_is_a_problem_at_once(tmp_path):
    env, app = {"LOGOS_HOME": str(tmp_path)}, {}
    deployed(tmp_path, T0, T0 + 100)
    (item,) = look(app, env, False, T0 + 3600)
    assert item["type"] == "problem" and "update" not in item["text"]


def test_down_during_a_deploy_without_a_marker_counts_as_the_update(tmp_path):
    env, app = {"LOGOS_HOME": str(tmp_path)}, {}                                   # the dashboard restarted meanwhile
    deployed(tmp_path, T0)
    assert look(app, env, False, T0 + 30) == []
    deployed(tmp_path, T0, T0 + 60)
    assert look(app, env, True, T0 + 90) == []
    assert ao.history(env, T0 + 90)[0]["reason"] == "update"


def test_the_deploy_records_may_be_missing_or_broken(tmp_path):
    env = {"LOGOS_HOME": str(tmp_path)}
    assert ao.deploys(env, T0) == []
    (tmp_path / "deploy-history.jsonl").write_text('not json\n{"started": "yesterday"}\n[]\n')
    (tmp_path / "deploy-status.json").write_text("{")
    assert ao.deploys(env, T0) == []
    (tmp_path / "deploy-status.json").write_text('{"state": "running", "started": "%s"}' % stamp(T0))
    assert ao.deploys(env, T0 + 99999) == [{"start": T0, "end": T0 + ao.DEPLOY_MAX_S}]   # one that never ended
