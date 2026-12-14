"""Settings › Permissions, the restart flow (4 Dec): the banner's facts, Restart now and Discard.

Restart now is the admin's press, for one agent: only when it is idle (in the middle of a reply the answer is
``agent_busy`` and nothing restarts; ``when_idle`` waits for it), the same ``up`` as everywhere with
the changes that wait, and then either what waited is in force and the agent's people are told, or the agent is set
up again as it was, the changes stay waiting and the answer says why. Discard puts each waiting cell back. What waits
is in the table file: a dashboard that restarts still shows it."""
import asyncio
import types

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import agent_settings_api as A
from gateway import dashboard_api as d
from gateway import permission_notices as pn, permission_restart as pr, permission_table as pt, permissions as p
from tests.unit.test_permission_waiting import AGENTS

ADMIN = {"id": "u", "username": "robin", "display_name": "Robin", "role": "admin"}


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config"), "LOGOS_HOME": str(tmp_path / "logos")}


class Site:
    """The dashboard with a stand-in for `logos-agent up` and for "is it in the middle of a reply"."""

    def __init__(self, env, monkeypatch):
        self.env, self.ups, self.busy, self.rc, self.stopped, self.user = env, [], [], {}, set(), dict(ADMIN)
        self.runtime = types.SimpleNamespace(defined=lambda: list(AGENTS), load=lambda n: AGENTS[n], env=env,
                                             is_stopped=lambda n: n in self.stopped)
        monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: self.runtime)
        monkeypatch.setattr(d.agent_chat, "sync_definitions", lambda rt, db: {n: a["owners"] for n, a in AGENTS.items()})
        monkeypatch.setattr(d.auth_db, "write_audit_log", lambda *a, **k: None)
        monkeypatch.setattr(d, "_user", lambda request: self.user)
        monkeypatch.setattr(A, "POLL_S", 0.01)
        self.app = None

    async def up(self, runtime, name, job, extra=(), reason=""):
        self.ups.append((name, tuple(extra)))
        rc = self.rc.get(tuple(extra), 0)
        job["lines"].append(f"{name}: Ready" if rc == 0 else f"{name}: the sandbox did not get ready")
        if rc == 0 and "--permissions-as-built" not in extra:
            pt.note_built(self.env, name)                      # as the real `up` does once the sandbox is Ready
        return rc

    async def is_busy(self, app, runtime, name):
        return self.busy.pop(0) if self.busy else False

    def run(self, steps):
        async def go():
            app = self.app = web.Application()
            app["permissions_apply"] = lambda rt: "applied"
            app["permissions_up"] = self.up
            app["permissions_busy"] = self.is_busy
            p.register(app)
            async with TestClient(TestServer(app)) as c:
                c.session.cookie_jar.update_cookies({"csrf_token": "x"})

                async def call(method, path, body=None):
                    r = await c.request(method, path, json=body, headers={"X-CSRF-Token": "x"})
                    return r.status, await r.json()

                async def over(name="alex"):
                    for _ in range(400):
                        _s, j = await call("GET", f"/api/v2/permissions/restart?agent={name}")
                        if j["state"] not in A.RUNNING:
                            return j
                        await asyncio.sleep(0.01)
                    raise AssertionError("the restart never ended")
                return await steps(call, over)
        return asyncio.run(go())


@pytest.fixture
def site(env, monkeypatch):
    return Site(env, monkeypatch)


LOWER = {"agent": "alex", "cell": "email.read", "level": "none"}


def notices(env, person):
    return pn.notifications_for(person, env=env)


def test_restart_now_takes_what_waits_and_tells_the_agents_people(site, env):
    async def steps(call, over):
        assert (await call("POST", "/api/v2/permissions/restart", {"agent": "alex"}))[0] == 409      # nothing waits
        assert (await call("PUT", "/api/v2/permissions", LOWER))[0] == 200
        code, job = await call("POST", "/api/v2/permissions/restart", {"agent": "alex"})
        assert code == 202 and job["state"] in A.RUNNING
        job = await over()
        _c, grid = await call("GET", "/api/v2/permissions")
        return job, grid
    job, grid = site.run(steps)
    assert site.ups == [("alex", ())]
    assert job["state"] == "done" and job["message"] == "Alex's agent is back. 3 changes are now in force."
    assert grid["waiting"] == [] and grid["restart"]["alex"]["state"] == "done"
    hid = pt.households(env)[0]
    assert pt.load(env, hid)["sandbox"]["alex"]["email.read"] == "none"
    told = [n for n in notices(env, "alex") if "restarted" in n["title"]]
    assert len(told) == 1 and told[0]["title"] == "Alex's agent restarted with its new permissions"
    assert told[0]["text"].startswith("Robin restarted Alex's agent, so what was waiting is in force.")
    assert "Email › Read (No access): its tools now match." in told[0]["text"]
    assert "cell=email.read" in told[0]["link"] or "cell=calendar.from_email" in told[0]["link"]
    assert not notices(env, "robin")                                # whoever pressed it is not told of their own press


def test_in_the_middle_of_a_reply_nothing_restarts_until_asked_to_wait(site, env):
    async def steps(call, over):
        await call("PUT", "/api/v2/permissions", LOWER)
        site.busy = [True]
        first = await call("POST", "/api/v2/permissions/restart", {"agent": "alex"})
        ups_then = list(site.ups)
        site.busy = [True, True, True]
        second = await call("POST", "/api/v2/permissions/restart", {"agent": "alex", "when_idle": True})
        return first, ups_then, second, await over()
    (code, body), ups_then, (code2, job), done = site.run(steps)
    assert code == 409 and body["error"] == "agent_busy"
    assert body["message"].startswith("Alex's agent is in the middle of a reply, so it was not restarted.")
    assert ups_then == []                                           # nothing restarted, the changes still wait
    assert code2 == 202
    assert done["state"] == "done" and site.ups == [("alex", ())]


def test_it_became_busy_after_the_press_and_is_left_alone(site, env):
    async def steps(call, over):
        await call("PUT", "/api/v2/permissions", LOWER)
        site.busy = [False, True]                                   # idle when pressed, a message arrived just after
        await call("POST", "/api/v2/permissions/restart", {"agent": "alex"})
        return await over(), (await call("GET", "/api/v2/permissions"))[1]
    job, grid = site.run(steps)
    assert job["state"] == "failed" and job["reason"] == "agent_busy" and "still waiting" in job["message"]
    assert site.ups == [] and len(grid["waiting"]) == 1


def test_a_restart_that_fails_puts_the_agent_back_and_keeps_the_changes_waiting(site, env):
    site.rc = {(): 1}

    async def steps(call, over):
        await call("PUT", "/api/v2/permissions", LOWER)
        await call("POST", "/api/v2/permissions/restart", {"agent": "alex"})
        return await over(), (await call("GET", "/api/v2/permissions"))[1]
    job, grid = site.run(steps)
    assert site.ups == [("alex", ()), ("alex", ("--permissions-as-built",))]      # again, as it was
    assert job["state"] == "failed"
    assert job["message"] == ("Alex's agent did not come back with the changes, so Logos set it up again as it was. The "
                              "changes are still waiting. Why: alex: the sandbox did not get ready")
    assert len(grid["waiting"]) == 1 and len(grid["waiting"][0]["changes"]) == 3
    assert grid["restart"]["alex"]["state"] == "failed"
    assert "sandbox" not in pt.load(env, pt.households(env)[0])
    assert not [n for n in notices(env, "alex") if "restarted" in n["title"]]     # nothing took effect: nobody is told so


def test_it_could_not_be_put_back_either_says_so(site, env):
    site.rc = {(): 1, ("--permissions-as-built",): 1}

    async def steps(call, over):
        await call("PUT", "/api/v2/permissions", LOWER)
        await call("POST", "/api/v2/permissions/restart", {"agent": "alex"})
        return await over()
    job = site.run(steps)
    assert job["state"] == "failed" and "with the changes or as it was" in job["message"] and "still waiting" in job["message"]


def test_only_the_admin_and_never_a_stopped_agent_or_two_at_once(site, env):
    async def steps(call, over):
        await call("PUT", "/api/v2/permissions", LOWER)
        site.user = {"id": "v", "username": "alex", "display_name": "Alex", "role": "user"}
        other = [await call("POST", "/api/v2/permissions/restart", {"agent": "alex"}),
                 await call("POST", "/api/v2/permissions/discard", {"agent": "alex"}),
                 await call("GET", "/api/v2/permissions/restart?agent=alex")]
        site.user = dict(ADMIN)
        site.stopped = {"alex"}
        stopped = await call("POST", "/api/v2/permissions/restart", {"agent": "alex"})
        site.stopped = set()
        site.app["agent_settings_jobs"] = {"household": {"state": "restarting", "started": 0}}
        two = await call("POST", "/api/v2/permissions/restart", {"agent": "alex"})
        bad = await call("POST", "/api/v2/permissions/restart", {})
        return other, stopped, two, bad
    other, stopped, two, bad = site.run(steps)
    assert [c for c, _b in other] == [403, 403, 403]
    assert stopped[0] == 409 and stopped[1]["error"] == "stopped" and "stay waiting" in stopped[1]["message"]
    assert two[0] == 409 and two[1]["error"] == "busy" and two[1]["agent"] == "household"
    assert bad[0] == 400 and site.ups == []


def test_two_presses_at_once_start_one_restart(site, env):
    # 7 Dec: the look for "is one restarting" came before two waits, so both presses found the place free.
    async def steps(call, over):
        await call("PUT", "/api/v2/permissions", LOWER)
        both = await asyncio.gather(call("POST", "/api/v2/permissions/restart", {"agent": "alex"}),
                                    call("POST", "/api/v2/permissions/restart", {"agent": "alex"}))
        return both, await over()
    both, job = site.run(steps)
    assert sorted(c for c, _b in both) == [202, 409] and job["state"] == "done" and site.ups == [("alex", ())]


def test_waiting_for_idle_holds_nothing_and_can_be_cancelled(site, env):
    # 7 Dec: it held the one place for up to half an hour, so no agent could be stopped, started or restarted.
    async def steps(call, over):
        await call("PUT", "/api/v2/permissions", LOWER)
        site.busy = [True] * 2000
        asked = await call("POST", "/api/v2/permissions/restart", {"agent": "alex", "when_idle": True})
        await asyncio.sleep(0.05)
        held = pr._taken(site.app)
        inside = site.app["agent_settings_jobs"]["alex"]["state"]
        shown = (await call("GET", "/api/v2/permissions/restart?agent=alex"))[1]
        site.user = {"id": "v", "username": "alex", "display_name": "Alex", "role": "user"}
        other = await call("POST", "/api/v2/permissions/restart/cancel", {"agent": "alex"})
        site.user = dict(ADMIN)
        waited = site.app["agent_settings_jobs"]["alex"]
        stop = await call("POST", "/api/v2/permissions/restart/cancel", {"agent": "alex"})
        again = await call("POST", "/api/v2/permissions/restart/cancel", {"agent": "alex"})
        await asyncio.sleep(0.05)
        return (asked, held, inside, shown, other, stop, again, await over(), (await call("GET", "/api/v2/permissions"))[1],
                waited, dict(site.app["agent_settings_jobs"]))
    asked, held, inside, shown, other, stop, again, job, grid, waited, kept = site.run(steps)
    assert asked[0] == 202 and held is None and inside == "queued" and inside not in A.RUNNING
    assert shown["state"] == "waiting" and shown["can_cancel"] is True and "to be idle" in shown["message"]
    assert other[0] == 403 and stop[0] == 200 and again[0] == 409
    # Stopping the wait is not a failure (7 Dec: it was kept as one, a red banner on the page opened later): nothing
    # of it is kept, and the page is back to what waits.
    assert stop[1]["state"] == "idle" and stop[1]["cancelled"] is True and "still waiting" in stop[1]["message"]
    assert job == {"state": "idle"} and kept == {} and grid["restart"] == {}
    assert waited["state"] == "cancelled" and waited["finished"]            # its task ended
    assert site.ups == [] and len(grid["waiting"]) == 1


def test_waiting_for_idle_ends_when_the_agent_is_stopped_and_waits_its_turn(site, env):
    async def steps(call, over):
        await call("PUT", "/api/v2/permissions", LOWER)
        site.busy = [True] * 5
        await call("POST", "/api/v2/permissions/restart", {"agent": "alex", "when_idle": True})
        site.stopped = {"alex"}                                     # Stop was not refused, and the wait ends by itself
        stopped = await over()
        site.stopped = set()
        other = {"state": "restarting", "started": 0}               # another agent is restarting when this one is idle
        site.app["agent_settings_jobs"]["household"] = other
        asked = await call("POST", "/api/v2/permissions/restart", {"agent": "alex", "when_idle": True})
        await asyncio.sleep(0.05)
        meanwhile = (await call("GET", "/api/v2/permissions/restart?agent=alex"))[1], list(site.ups)
        other["state"] = "done"
        return stopped, asked, meanwhile, await over()
    stopped, asked, (shown, ups_then), job = site.run(steps)
    assert stopped["state"] == "failed" and stopped["reason"] == "stopped" and "was stopped" in stopped["message"]
    assert asked[0] == 202 and shown["state"] == "waiting" and "another agent" in shown["message"] and ups_then == []
    assert job["state"] == "done" and site.ups == [("alex", ())]


def test_restart_now_or_discard_takes_the_place_of_a_wait_for_idle(site, env):
    async def steps(call, over):
        await call("PUT", "/api/v2/permissions", LOWER)
        site.busy = [True] * 2000
        await call("POST", "/api/v2/permissions/restart", {"agent": "alex", "when_idle": True})
        gone = await call("POST", "/api/v2/permissions/discard", {"agent": "alex"})
        await asyncio.sleep(0.05)
        after, ups_then = (await call("GET", "/api/v2/permissions/restart?agent=alex"))[1], list(site.ups)
        await call("PUT", "/api/v2/permissions", LOWER)
        await call("POST", "/api/v2/permissions/restart", {"agent": "alex", "when_idle": True})
        first = site.app["agent_settings_jobs"]["alex"]
        site.busy = []
        now = await call("POST", "/api/v2/permissions/restart", {"agent": "alex"})
        return gone, after, ups_then, first, now, await over()
    gone, after, ups_then, first, now, done = site.run(steps)
    assert gone[0] == 200 and gone[1]["waiting"] == [] and after["state"] == "idle" and ups_then == []
    # Restart now takes the waiting one's place. On a slow machine the waiting one can see the agent idle first and
    # start by itself (CI, 11 Dec): then Restart now is told one is already going, and that one restarts it.
    assert (now[0] == 202 and first["state"] == "cancelled" and first["reason"] == "cancelled") or \
        (now[0] == 409 and first["state"] in ("running", "done"))
    assert done["state"] == "done" and site.ups == [("alex", ())]


def test_a_wait_for_idle_that_was_overtaken_restarts_nothing(site, env):
    # 7 Dec: a deploy or a change of its settings had restarted the agent with what waited; once idle, the wait
    # restarted it a second time for nothing.
    async def steps(call, over):
        await call("PUT", "/api/v2/permissions", LOWER)
        site.busy = [True] * 5
        asked = await call("POST", "/api/v2/permissions/restart", {"agent": "alex", "when_idle": True})
        pt.note_built(env, "alex")                                  # another `up` took what waited meanwhile
        return asked, await over(), (await call("GET", "/api/v2/permissions"))[1]
    asked, job, grid = site.run(steps)
    assert asked[0] == 202 and site.ups == [] and grid["waiting"] == []
    assert job["state"] == "done" and job["reason"] == "already"
    assert job["message"] == "Alex's agent was restarted meanwhile, so the changes are in force already."


def test_a_wait_for_idle_still_restarts_when_what_waits_cannot_be_looked_at(site, env, monkeypatch):
    async def steps(call, over):
        await call("PUT", "/api/v2/permissions", LOWER)
        site.busy = [True] * 3
        await call("POST", "/api/v2/permissions/restart", {"agent": "alex", "when_idle": True})
        real = p.view

        def broken(*a, **k):
            raise OSError("no")
        monkeypatch.setattr(p, "view", broken)
        await asyncio.sleep(0.2)
        monkeypatch.setattr(p, "view", real)
        return await over()
    job = site.run(steps)
    assert job["state"] == "done" and site.ups == [("alex", ())]


def test_the_agents_own_settings_page_is_shown_a_wait_for_idle(site, env):
    # 7 Dec: "queued" was no state its page knew, so it showed no restart at all.
    async def steps(call, over):
        await call("PUT", "/api/v2/permissions", LOWER)
        site.busy = [True] * 2000
        await call("POST", "/api/v2/permissions/restart", {"agent": "alex", "when_idle": True})
        await asyncio.sleep(0.03)
        seen = A.apply_view(site.app["agent_settings_jobs"]["alex"])
        await call("POST", "/api/v2/permissions/restart/cancel", {"agent": "alex", "household": seen["household"]})
        return seen, A.apply_view(site.app["agent_settings_jobs"].get("alex"))
    seen, after = site.run(steps)
    assert seen["state"] == "queued" and seen["permissions"] is True and seen["household"] == pt.households(env)[0]
    assert after == {"state": "idle"}
    assert A.apply_view({"state": "restarting", "started": 0}).get("permissions") is None      # its own restart: as before


def test_a_household_admin_of_another_household_restarts_and_discards_nothing(site, env, monkeypatch):
    from gateway.auth import rbac

    async def steps(call, over):
        await call("PUT", "/api/v2/permissions", LOWER)
        site.user = {"id": "w", "username": "sam", "display_name": "Sam", "role": "user"}
        monkeypatch.setattr(rbac, "household_admin_of", lambda user: [] if rbac.is_logos_admin(user) else ["elsewhere"])
        out = [await call("POST", "/api/v2/permissions/restart", {"agent": "alex"}),
               await call("POST", "/api/v2/permissions/restart", {"agent": "alex", "household": "elsewhere"}),
               await call("POST", "/api/v2/permissions/discard", {"agent": "alex"})]
        site.app["agent_settings_jobs"] = {"alex": {"state": "restarting", "started": 0, "permissions": True,
                                                    "household": pt.households(env)[0], "message": "…"}}
        return out, await call("GET", "/api/v2/permissions/restart?agent=alex")
    out, (code, seen) = site.run(steps)
    assert [c for c, _b in out] == [403, 403, 403] and site.ups == []
    assert code == 200 and seen == {"state": "idle"}                # another household's restart is not theirs to watch
    assert len(pt.waiting(pt.load(env, pt.households(env)[0]), "alex")) == 3


def test_discard_puts_each_waiting_cell_back_and_tells_its_people(site, env):
    async def steps(call, over):
        await call("PUT", "/api/v2/permissions", LOWER)
        return await call("POST", "/api/v2/permissions/discard", {"agent": "alex"})
    code, out = site.run(steps)
    assert code == 200 and out["waiting"] == []
    assert {e["cell"]: e["to"] for e in out["done"]}["email.read"] == "read" and len(out["done"]) == 3
    assert pt.load(env, pt.households(env)[0])["agents"] == {}
    assert site.ups == []                                           # nothing restarts
    titles = [n["title"] for n in notices(env, "alex")]
    assert any("put back" in t for t in titles)


def test_what_waits_is_still_there_after_the_dashboard_restarts(site, env, monkeypatch):
    async def lower(call, over):
        return (await call("PUT", "/api/v2/permissions", LOWER))[1]["waiting"]
    first = site.run(lower)
    again = Site(env, monkeypatch)                                  # a new process: nothing in memory

    async def look(call, over):
        return (await call("GET", "/api/v2/permissions"))[1]
    grid = again.run(look)
    assert grid["waiting"] == first and len(first[0]["changes"]) == 3 and grid["restart"] == {}


def test_a_restart_from_elsewhere_takes_what_waits_and_the_people_are_told_once(site, env):
    """A deploy, a change of the agent's settings, `logos-agent up`: `up` notes what it took, the dashboard tells."""
    async def steps(call, over):
        await call("PUT", "/api/v2/permissions", LOWER)
        pt.note_built(env, "alex")                                  # what any `up` does once the sandbox is Ready
        first = await pr.tell_took(site.app, site.runtime)
        return first, await pr.tell_took(site.app, site.runtime), (await call("GET", "/api/v2/permissions"))[1]
    first, second, grid = site.run(steps)
    assert (first, second) == (1, 0) and grid["waiting"] == []
    told = [n for n in notices(env, "alex") if "restarted" in n["title"]]
    assert len(told) == 1 and told[0]["text"].startswith("Alex's agent restarted, so what was waiting is in force.")
    assert "Email › Read (No access): its tools now match." in told[0]["text"]


def test_a_restart_from_the_page_under_way_is_left_to_tell_by_itself(site, env):
    async def steps(call, over):
        await call("PUT", "/api/v2/permissions", LOWER)
        pt.note_built(env, "alex")
        pr.jobs_of(site.app)["alex"] = {"state": "restarting", "permissions": True}
        left = await pr.tell_took(site.app, site.runtime)
        return left, await pr.tell_took(site.app, site.runtime, {"alex": ADMIN})
    assert site.run(steps) == (0, 1)
    assert not notices(env, "robin")


def test_the_notification_names_at_most_three_changes(env):
    grid = {"scale": p.LEVELS, "agents": [{"name": "alex", "display_name": "Alex's agent", "kind": "person"}], "areas": [],
            "household": "home", "households": [{"id": "home"}]}
    waited = {"agent": "alex", "display_name": "Alex's agent",
              "changes": [{"cell": f"a.b{i}", "name": f"Area › Thing {i}", "to": "none", "from": "read", "kind": "follows"}
                          for i in range(5)]}
    out = pn.build_restart(grid, {"alex": ["alex"]}, [], ADMIN, waited)
    assert set(out) == {"alex"} and "And 2 more." in out["alex"]["text"] and out["alex"]["text"].endswith(pn.WHERE)
    assert pn.build_restart(grid, {"alex": ["robin"]}, [], ADMIN, waited) == {}     # only whoever pressed it: no one to tell
    assert pr.view_of(None) == {"state": "idle"}
    # Not from the page (no one pressed it): everyone of the agent's people is told, and it says what kind followed.
    waited["changes"] = [{"cell": "calendar.own_read", "name": "Calendar › Own", "to": "none", "from": "", "kind": "routine"}]
    out = pn.build_restart(grid, {"alex": ["robin"]}, [], None, waited)
    assert out["robin"]["text"].startswith("Alex's agent restarted, so what was waiting is in force. Calendar › Own "
                                           "(No access): its routine now matches.")
