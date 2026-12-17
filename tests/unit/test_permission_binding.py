"""Whose table binds an agent, one writer at a time, and a table that is lost (7 Dec, from the review).

- An agent is bound by the table of the household it is in now, and by no other (the owner: "when they're in the new
  household they are bound by the new table"). Before, every household's table was read together: someone who moved
  household kept what the old one's admin had lowered, shown on no page.
- ``moved`` takes what is left of an agent out of the old household's table.
- Every read-change-write of a table (and of the notices file) holds its lock, with a temporary file of its own.
- A table that cannot be read, with no copy that can, refuses every agent of that household everything; a table that
  is simply not there lowers nothing, as ever."""
import json
import logging
import multiprocessing
import threading
import types

import pytest
import yaml

from gateway import households as hh, permission_notices as pn, permission_table as pt, permissions as p

DEFS = {
    "household": {"name": "household", "display_name": "Household agent", "role": "household", "owners": ["alex", "sam"],
                  "model": {"provider": "lmstudio", "default": "m"}},
    "household-rivers": {"name": "household-rivers", "display_name": "Rivers agent", "role": "household",
                         "household_id": "rivers", "owners": [], "model": {"provider": "lmstudio", "default": "m"}},
    "alex": {"name": "alex", "display_name": "Alex's agent", "owners": ["alex"], "model": {"provider": "lmstudio", "default": "m"}},
    "sam": {"name": "sam", "display_name": "Sam's agent", "owners": ["sam"], "model": {"provider": "lmstudio", "default": "m"}},
    "pat": {"name": "pat", "display_name": "Pat's agent", "owners": ["pat"], "model": {"provider": "lmstudio", "default": "m"}},
    "both": {"name": "both", "display_name": "Shared", "owners": ["alex", "sam"], "model": {"provider": "lmstudio", "default": "m"}},
}
TWO = [{"id": "household", "name": "Household", "agent": "household", "addons": {}},
       {"id": "rivers", "name": "The Rivers", "agent": "household-rivers", "addons": {}}]


@pytest.fixture
def env(tmp_path):
    """Its own checkout (``LOGOS_REPO``) with six agents, and two households: Sam in the Rivers, Pat in none."""
    repo = tmp_path / "repo"
    (repo / "agents").mkdir(parents=True)
    for name, d in DEFS.items():
        (repo / "agents" / f"{name}.yaml").write_text(yaml.safe_dump(d))
    env = {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config"), "LOGOS_HOME": str(tmp_path / "logos"),
           "LOGOS_REPO": str(repo)}
    place(env, {"alex": "household", "sam": "rivers", "pat": ""})
    return env


def place(env, people):
    hh.write(env, {"households": TWO, "people": people})


def lower(env, hid, agents):
    pt.save(env, hid, {"agents": agents, "log": []})


# ── which household's table ─────────────────────────────────────────────────────────────────────────────────────────

def test_each_agent_has_one_household_the_same_as_the_page_says(env):
    where = pt.homes(env)
    assert where == {"household": "household", "household-rivers": "rivers", "alex": "household", "sam": "rivers",
                     "pat": "household", "both": "household"}       # of no household, or of several people: the first
    from gateway import agent_runtime as ar
    rt = ar.AgentRuntime(env["LOGOS_REPO"], env=env)
    assert {n: p.agent_household(env, rt.load(n)) for n in DEFS} == where
    assert pt.FIRST == hh.FIRST and set(pt.CELLS) == set(p.EDITABLE) and set(pt.CLOSED.values()) == {"none"}


def test_a_household_that_is_no_longer_there_is_none(env):
    place(env, {"sam": "gone"})
    assert pt.homes(env)["sam"] == "household"


def test_only_its_own_households_table_binds_an_agent(env):
    lower(env, "household", {"sam": {"email.read": "none", "timers.timers": "none"}, "alex": {"web.search": "none"}})
    lower(env, "rivers", {"sam": {"web.search": "none"}})
    assert pt.overrides(env) == {"sam": {"web.search": "none"}, "alex": {"web.search": "none"}}
    assert pt.level_of(env, "sam", "email.read") == "" and not pt.timers_off(env, "sam")
    assert pt.web_off(env) == ["alex", "sam"]
    assert pt.sandbox_levels(env, "sam") == {"web.search": "none"}
    # The page: the old household's table shows nothing of Sam, in either household.
    rt = types.SimpleNamespace(env=env, defined=lambda: list(DEFS), load=lambda n: DEFS[n])
    cells = {ab["id"]: ab["cells"] for a in p.gather(rt, ["sam"], household="household")["areas"] for ab in a["abilities"]}
    assert cells["web.search"]["sam"]["level"] == "none" and cells["timers.timers"]["sam"]["level"] != "none"


def test_a_move_changes_what_binds_at_once_and_back(env):
    lower(env, "household", {"sam": {"timers.timers": "none"}})
    assert not pt.timers_off(env, "sam")                            # in the Rivers: the first household's table is not his
    place(env, {"alex": "household", "sam": "household"})           # moved (the households file changed: found by itself)
    assert pt.timers_off(env, "sam")
    place(env, {"alex": "household", "sam": ""})                    # in no household: the first one's table keeps his cells
    assert pt.timers_off(env, "sam")
    place(env, {"alex": "household", "sam": "rivers"})
    assert not pt.timers_off(env, "sam")


def test_what_a_restart_took_is_written_in_its_own_table_only(env):
    lower(env, "household", {"sam": {"web.search": "none"}})
    lower(env, "rivers", {"sam": {"email.read": "none"}})
    was = pt.note_built(env, "sam", now=5)
    assert [w["cell"] for w in was] == ["email.read"]
    assert pt.load(env, "rivers")["sandbox"] == {"sam": {"email.read": "none"}} and "sandbox" not in pt.load(env, "household")
    assert [e["household"] for e in pt.take_took(env)] == ["rivers"]


def test_an_agent_nobody_defined_is_bound_by_every_table_that_names_it(env):
    lower(env, "household", {"ghost": {"web.search": "none"}})
    lower(env, "rivers", {"ghost": {"email.read": "none"}})
    assert pt.overrides(env)["ghost"] == {"web.search": "none", "email.read": "none"}


def test_with_a_households_file_that_cannot_be_read_every_table_binds(env):
    lower(env, "household", {"sam": {"timers.timers": "none"}})
    hh.path(env).write_text("{not json")
    assert pt.homes(env) is None and pt.timers_off(env, "sam")      # nobody's household is known: nothing is opened


# ── someone moved: what is left in the old table ────────────────────────────────────────────────────────────────────

def test_moved_takes_the_agent_out_of_the_old_table_with_a_line_in_its_log(env):
    pt.save(env, "household", {"agents": {"sam": {"email.read": "none"}, "alex": {"web.search": "none"}},
                               "sandbox": {"sam": {"email.read": "none"}}, "routines": {"sam": {}},
                               "took": [{"agent": "sam", "at": 1, "changes": []}, {"agent": "alex", "at": 2, "changes": []}],
                               "log": [{"at": 1, "by": "alex", "agent": "sam", "cell": "email.read", "from": "read", "to": "none"}]})
    assert pt.moved(env, "sam", "household", "rivers", by="alex", now=50) == {"email.read": "none"}
    left = pt.load(env, "household")
    assert left["agents"] == {"alex": {"web.search": "none"}} and "sandbox" not in left and "routines" not in left
    assert left["took"] == [{"agent": "alex", "at": 2, "changes": []}]
    assert left["log"][-1] == {"at": 50, "by": "alex", "agent": "sam", "cell": "", "from": "", "to": "", "left": "rivers",
                               "had": {"email.read": "none"}}
    assert pt.moved(env, "sam", "household", "rivers") == {} and len(pt.load(env, "household")["log"]) == 2    # once
    assert pt.load(env, "rivers") == {"agents": {}, "log": []}      # nothing is carried: the new admin starts afresh


def test_moved_out_of_no_household_or_to_where_it_was_changes_nothing(env):
    lower(env, "household", {"sam": {"email.read": "none"}})
    assert pt.moved(env, "sam", "household", "household") == {} == pt.moved(env, "sam", "", None) == pt.moved(env, "sam", None, "household")
    assert pt.moved(env, "../x", "household", "rivers") == {}
    assert pt.load(env, "household")["agents"] == {"sam": {"email.read": "none"}}
    assert pt.moved(env, "sam", None, "rivers") == {"email.read": "none"}      # of no household: kept in the first one's
    (pt.folder(env) / "rivers.json").write_text("{nope")
    with pytest.raises(pt.Unreadable):
        pt.moved(env, "sam", "rivers", "household")


def test_the_page_does_not_list_a_leaving_as_a_change(env):
    lower(env, "household", {"alex": {"web.search": "none"}})
    pt.moved(env, "alex", "household", "rivers", by="sam")
    rt = types.SimpleNamespace(env=env, defined=lambda: list(DEFS), load=lambda n: DEFS[n])
    out = p.view(rt, {n: d["owners"] for n, d in DEFS.items()}, {"username": "alex", "role": "admin"}, "household")
    assert out["changes"] == []


# ── one writer at a time ────────────────────────────────────────────────────────────────────────────────────────────

def _bump(env, n, key):
    for i in range(n):
        with pt.locked(env, "household"):
            data = pt.load(env, "household", strict=True)
            took = list(data.get("took") or []) + [{"agent": "alex", "at": i, "changes": [{"cell": key}]}]
            pt.save(env, "household", {**data, "took": took})


def test_writers_in_threads_and_in_other_processes_lose_nothing(env):
    lower(env, "household", {"alex": {"web.search": "none"}})
    threads = [threading.Thread(target=_bump, args=(env, 15, f"t{i}")) for i in range(4)]
    procs = [multiprocessing.get_context("fork").Process(target=_bump, args=(env, 15, f"p{i}")) for i in range(3)]
    for w in threads + procs:
        w.start()
    for w in threads + procs:
        w.join(60)
    assert all(pr.exitcode == 0 for pr in procs)
    data = pt.load(env, "household", strict=True)
    # (``took`` keeps the last 50: every one of them is whole, and the file was never half another writer's)
    assert len(data["took"]) == pt.LOG_KEEP and data["agents"] == {"alex": {"web.search": "none"}}
    assert not list(pt.folder(env).glob("*.tmp")) and json.loads((pt.folder(env) / "household.json.good").read_text()) == \
        json.loads((pt.folder(env) / "household.json").read_text())


def test_the_lock_can_be_taken_again_by_whoever_holds_it_and_each_writer_has_its_own_temporary_file(env):
    with pt.locked(env, "household"):
        with pt.locked(env, "household"):
            pt.save(env, "household", {"agents": {}, "log": []})
    path = pt.folder(env) / "household.json"
    seen = []
    t = threading.Thread(target=lambda: seen.append(pt.own_tmp(path)))
    t.start()
    t.join()
    assert seen[0] != pt.own_tmp(path) and pt.households(env) == ["household"]      # the lock file is no household


def test_a_writer_waits_for_the_one_before_it(env):
    order = []
    inside, go = threading.Event(), threading.Event()

    def first():
        with pt.locked(env, "household"):
            inside.set()
            go.wait(5)
            order.append("first")

    def second():
        inside.wait(5)
        with pt.locked(env, "household"):
            order.append("second")

    a, b = threading.Thread(target=first), threading.Thread(target=second)
    a.start(), b.start()
    inside.wait(5)
    b.join(0.2)
    assert b.is_alive() and order == []
    go.set()
    a.join(5), b.join(5)
    assert order == ["first", "second"]


def test_notices_recorded_at_the_same_moment_are_all_kept(env):
    def tell(i):
        for j in range(5):
            pn.record({f"p{i}": {"title": f"t{j}", "text": "x", "link": "#"}}, now=1000 + i + j / 10, env=env)

    threads = [threading.Thread(target=tell, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(len(pn.notifications_for(f"p{i}", now=1001, env=env)) for i in range(8)) == [5] * 8
    assert not list(pn._path(env).parent.glob("*.tmp"))


# ── a save the services did not all take ────────────────────────────────────────────────────────────────────────────

LISTED = {n: d["owners"] for n, d in DEFS.items()}
ADMIN = {"username": "alex", "role": "admin"}
ALEX_FULL = {**DEFS["alex"], "noticeboard": True, "calendar": {"enabled": True, "person": "alex"},
             "mail": {"enabled": True, "person": "alex", "calendar": True}}


@pytest.fixture
def site(env, monkeypatch):
    defs = {**DEFS, "alex": ALEX_FULL, "sam": {**ALEX_FULL, **DEFS["sam"], "calendar": {"enabled": True, "person": "sam"},
                                                "mail": {"enabled": True, "person": "sam", "calendar": True}}}
    rt = types.SimpleNamespace(env=env, defined=lambda: list(defs), load=lambda n: defs[n])
    calls = []
    fails = {}

    def service(name):
        def fn(runtime):
            calls.append(name)
            if fails.get(name):
                fails[name] -= 1
                raise OSError("docker")
            return "applied"
        return fn
    monkeypatch.setattr(p, "APPLY", {n: service(n) for n in p.APPLY})
    monkeypatch.setattr(p, "apply_speaker", lambda runtime: "applied")
    return types.SimpleNamespace(rt=rt, calls=calls, fails=fails, env=env)


BOTH = {"household": "household", "changes": [{"agent": "alex", "cell": "calendar.own_write", "level": "none"},
                                               {"agent": "alex", "cell": "email.draft", "level": "none"}]}


def test_a_service_that_took_it_is_rebuilt_when_a_later_one_does_not(site):
    site.fails["mail"] = 1                              # the calendar took it; the mail service did not start
    with pytest.raises(RuntimeError, match="the service could not take it: OSError") as e:
        p.change(site.rt, LISTED, ADMIN, BOTH)
    assert not isinstance(e.value, p.HalfApplied)
    assert pt.load(site.env, "household") == {"agents": {}, "log": []}
    assert site.calls == ["calendar", "mail", "calendar", "mail"]      # both again, from the table as it is again


def test_one_that_cannot_be_put_back_is_named_and_nothing_says_nothing_changed(site):
    site.fails["mail"] = 2
    with pytest.raises(p.HalfApplied) as e:
        p.change(site.rt, LISTED, ADMIN, BOTH)
    assert e.value.services == ["mail"] and "Nothing was changed" not in str(e.value)
    assert str(e.value) == ("It could not be applied (OSError). The table was put back as it was, but the mail service "
                            "may still have the new level; save again")
    assert pt.load(site.env, "household") == {"agents": {}, "log": []}


def test_putting_back_keeps_what_another_writer_wrote_meanwhile(site, monkeypatch):
    def mail(runtime):                                  # while the services are at it, `up` notes what it built
        data = pt.load(site.env, "household", strict=True)
        pt.save(site.env, "household", {**data, "took": [{"agent": "sam", "at": 9, "changes": [{"cell": "web.search"}]}]})
        raise OSError("docker")
    monkeypatch.setitem(p.APPLY, "mail", mail)
    lower(site.env, "household", {"alex": {"web.search": "none"}})
    with pytest.raises(RuntimeError):
        p.change(site.rt, LISTED, ADMIN, BOTH)
    data = pt.load(site.env, "household")
    assert data["agents"] == {"alex": {"web.search": "none"}} and data["log"] == []
    assert data["took"] == [{"agent": "sam", "at": 9, "changes": [{"cell": "web.search"}]}]


def test_a_change_is_saved_where_it_binds_or_not_at_all(site):
    with pytest.raises(p.Refusal, match="not in this household"):
        p.change(site.rt, LISTED, ADMIN, {"household": "rivers", "agent": "alex", "cell": "calendar.own_write", "level": "none"})
    out = p.change(site.rt, LISTED, ADMIN, {"household": "rivers", "agent": "sam", "cell": "calendar.own_write", "level": "none"})
    assert [e["cell"] for e in out["done"]] == ["calendar.own_write"]
    assert pt.calendar_levels(site.env) == {"sam": {"calendar.own_write": "none"}} and pt.load(site.env, "household")["agents"] == {}


# ── a table that cannot be read ─────────────────────────────────────────────────────────────────────────────────────

def lose(env, hid="household", copies=False):
    path = pt.folder(env) / f"{hid}.json"
    path.unlink(missing_ok=True)
    lower(env, hid, {"alex": {"web.search": "none"}})
    path.write_text('{"agents": {"alex"')
    if not copies:
        for suffix in (".json.good", ".json.bak"):
            path.with_suffix(suffix).unlink(missing_ok=True)
    return path


def test_no_table_at_all_lowers_nothing(env):
    assert pt.overrides(env) == {} and pt.state(env, "household") == "" and pt.sandbox_levels(env, "alex") == {}


def test_one_with_a_copy_is_enforced_from_the_copy(env):
    lose(env, copies=True)
    assert pt.state(env, "household") == "copy" and pt.overrides(env) == {"alex": {"web.search": "none"}}


def test_one_with_no_copy_refuses_every_agent_of_that_household_everything(env, caplog):
    lower(env, "rivers", {"sam": {"email.read": "none"}})
    with caplog.at_level(logging.ERROR):
        path = lose(env)
        got = pt.overrides(env)
    assert pt.state(env, "household") == "lost" and "refused everything" in caplog.text
    assert got == {"household": pt.CLOSED, "alex": pt.CLOSED, "pat": pt.CLOSED, "both": pt.CLOSED,
                   "sam": {"email.read": "none"}}                    # the Rivers go on as they were
    assert pt.timers_off(env, "alex") and pt.quick_off(env, "alex") and pt.speaker_off(env, "household", "answers")
    assert pt.level_of(env, "alex", "network.homelab") == "none" and not pt.timers_off(env, "sam")
    assert pt.calendar_levels(env)["alex"]["calendar.own_read"] == "none" and pt.house_levels(env)["alex"]["light"] == "none"
    assert pt.sandbox_levels(env, "alex") == pt._sandbox_part(pt.CLOSED) == pt.sandbox_levels(env, "alex", as_built=True)
    assert "mail" in pt.shape(pt.sandbox_levels(env, "alex"))["servers"]
    assert pt.note_built(env, "alex") == [] and path.read_text() == '{"agents": {"alex"'      # and it is never written
    path.write_text(json.dumps({"agents": {"alex": {"web.search": "none"}}, "log": []}))     # put right: as it says again
    assert pt.overrides(env) == {"alex": {"web.search": "none"}, "sam": {"email.read": "none"}}


def test_the_page_says_so_and_offers_no_change(env):
    rt = types.SimpleNamespace(env=env, defined=lambda: list(DEFS), load=lambda n: DEFS[n])
    out = p.view(rt, LISTED, ADMIN, "household")
    assert "table" not in out and out["editable"]
    lose(env, copies=True)
    out = p.view(rt, LISTED, ADMIN, "household")
    assert out["table"] == {"state": "copy", "message": p.UNREADABLE["copy"]} and not out["editable"]
    cells = {ab["id"]: ab["cells"] for a in out["areas"] for ab in a["abilities"]}
    assert cells["web.search"]["alex"]["level"] == "none" and cells["timers.timers"]["alex"]["level"] != "none"
    lose(env)
    out = p.view(rt, LISTED, ADMIN, "household")
    assert out["table"]["state"] == "lost" and "refused everything" in out["table"]["message"] and not out["editable"]
    cells = {ab["id"]: ab["cells"] for a in out["areas"] for ab in a["abilities"]}
    assert cells["timers.timers"]["alex"]["level"] == "none" and cells["timers.timers"]["household"]["level"] == "none"
    assert "table" not in p.view(rt, LISTED, ADMIN, "rivers")
    with pytest.raises(pt.Unreadable):
        p.change(rt, LISTED, ADMIN, {"household": "household", "agent": "alex", "cell": "web.search", "level": "none"})


# ── the household picker: only a real choice ──────────────────────────────────────────────────────────────────────

def _page(env, names, household=None, user=ADMIN):
    defs = {n: DEFS[n] for n in names}
    rt = types.SimpleNamespace(env=env, defined=lambda: list(defs), load=lambda n: defs[n])
    return p.view(rt, {n: defs[n]["owners"] for n in defs}, user, household)


def test_a_household_with_no_agent_is_not_offered(env):
    out = _page(env, ["household", "alex"])                          # the Rivers have no agent here
    assert [h["id"] for h in out["households"]] == ["household"] and out["household"] == "household"
    both = _page(env, ["household", "alex", "household-rivers", "sam"])
    assert [h["id"] for h in both["households"]] == ["household", "rivers"]


def test_a_link_to_an_empty_household_shows_the_default_and_no_error(env):
    out = _page(env, ["household", "alex"], "rivers")
    assert out["household"] == "household" and [a["name"] for a in out["agents"]] == ["alex", "household"]
    assert [h["id"] for h in out["households"]] == ["household"]
    out = _page(env, ["household-rivers", "sam"], "household")       # the first one is the empty one now
    assert out["household"] == "rivers" and sorted(a["name"] for a in out["agents"]) == ["household-rivers", "sam"]
    with pytest.raises(PermissionError):                              # who may see which household is unchanged
        _page(env, ["household", "alex"], "nowhere")


def test_a_household_admin_is_offered_only_households_with_agents_and_still_may_name_the_others(env, monkeypatch):
    monkeypatch.setattr(p.rbac, "admin_households", lambda user: ["household", "rivers"])
    monkeypatch.setattr(p.rbac, "is_admin", lambda user, cap=None, household=None: True)
    who = {"username": "alex", "role": "user"}
    out = _page(env, ["household", "alex"], None, who)
    assert [h["id"] for h in out["households"]] == ["household"]
    assert _page(env, ["household", "alex"], "rivers", who)["household"] == "household"
    both = _page(env, ["household", "alex", "household-rivers", "sam"], None, who)
    assert [h["id"] for h in both["households"]] == ["household", "rivers"]


def test_with_no_household_having_an_agent_the_one_asked_for_stays(env):
    out = _page(env, [], "rivers")
    assert out["agents"] == [] and out["household"] == "rivers"


# ── "Switches and plugs": nothing chosen ──────────────────────────────────────────────────────────────────────────

def _switch_cell(env, level=None):
    from gateway import house_host
    agent = {**DEFS["alex"], "house": {"enabled": True, "domains": ["light", "switch"]}}
    levels = {"alex": {"devices.switches": level}} if level else None
    out = p.derive({"alex": agent}, ["alex"], env, None, levels=levels)
    return {ab["id"]: ab["cells"] for a in out["areas"] for ab in a["abilities"]}["devices.switches"]["alex"], house_host


def test_the_switches_cell_says_when_no_switch_is_ticked_and_keeps_the_level(env):
    c, hhost = _switch_cell(env)
    assert c["level"] == "tell" and c["unchosen"] is True and c["note"] == "" and "none is chosen yet" in c["allows"]
    c, _ = _switch_cell(env, "read")
    assert c["level"] == "read" and c["unchosen"] is True
    hhost.save_switches(env, ["switch.example_plug"])
    c, _ = _switch_cell(env)
    assert c["level"] == "tell" and c["unchosen"] is False and c["note"] == "1 chosen"
    c, _ = _switch_cell(env, "read")
    assert c["level"] == "read" and c["unchosen"] is False
    c, _ = _switch_cell(env, "none")
    assert c["level"] == "none" and c["unchosen"] is False
