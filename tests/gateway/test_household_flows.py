"""End to end, without a model: the Home flows that were built but never tried for real (30 Nov).

1. The household agent answers a member's own question back to their agent, privately (f2110ca7).
2. The household agent accepts (or a person declines) a shared change proposed by a person's agent.
3. C6, dates in new email become draft events, for a second person.

The noticeboard is the real server (gateway/noticeboard.py) on two local ports, the dashboard is the real API
(gateway/dashboard_api.py) talking to it through the real NoticeboardClient, and the job-limits plugin is the real
plugin. Only the models are stand-ins: each agent's tool calls are made here, as its model would make them, and go
through the plugin first. Where the outcome is the model's own choice, the test checks the plumbing and that the
instructions it is given say the right thing.

People: Alex and Sam, each with their own agent, and the household agent they share.
"""
from __future__ import annotations

import asyncio
import json
import importlib.util
import threading
import types
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api
import gateway.auth.db as auth_db
from gateway import noticeboard as nbs
from gateway.agent_runtime import AgentRuntime, LOGOS_JOB_MARK, noticeboard_check_prompt
from gateway.noticeboard_client import NoticeboardClient

REPO = Path(__file__).resolve().parents[2]
JOBS = REPO / "infra" / "agent-jobs"
PLUGIN = REPO / "infra" / "agent-plugins" / "logos-job-limits" / "__init__.py"

USERS = {"u-alex": {"username": "alex", "display_name": "Alex"}, "u-sam": {"username": "sam", "display_name": "Sam"}}
DEFS = {
    "alex": {"name": "alex", "display_name": "Alex's agent", "owners": ["alex"], "noticeboard": True,
             "model": {"default": "m"}, "calendar": {"enabled": True, "person": "alex"}},
    "sam": {"name": "sam", "display_name": "Sam's agent", "owners": ["sam"], "noticeboard": True,
            "model": {"default": "m"}, "calendar": {"enabled": True, "person": "sam"}},
    "household": {"name": "household", "display_name": "Household agent", "role": "household",
                  "owners": ["alex", "sam"], "noticeboard": True, "model": {"default": "m"},
                  "calendar": {"enabled": True, "free_busy": {"alex": "Alex", "sam": "Sam"}}},
}
TOKENS = {"alex": "tok-alex", "sam": "tok-sam", "household": "tok-house"}


# ── the pieces ────────────────────────────────────────────────────────────────────────────────────────────

class Clock:
    def __init__(self):
        self.t = 1_796_000_000.0

    def __call__(self):
        return self.t


class Host:
    """What NoticeboardClient asks the host for: where the noticeboard is and each agent's token."""

    def __init__(self, mcp, poll):
        self._mcp, self._poll = mcp, poll

    def url(self):
        return self._mcp

    def poll_url(self):
        return self._poll

    def token_for(self, name):
        return TOKENS.get(name, "")


class Runtime:
    def defined(self):
        return sorted(DEFS)

    def load(self, name, settings=True):
        return DEFS[name]


class Backend:
    runtime = Runtime()

    def list(self):
        return []


class Db:
    """auth_db for the dashboard: people and settings stood in for; the record of an accepted request being done
    (noticeboard_runs) is the real table, in a database of its own."""

    def __init__(self):
        self.prefs = {}

    def claim_noticeboard_run(self, *a):
        return auth_db.claim_noticeboard_run(*a)

    def release_noticeboard_run(self, ids):
        return auth_db.release_noticeboard_run(ids)

    def noticeboard_runs(self, ids):
        return auth_db.noticeboard_runs(ids)

    def get_user_by_id(self, uid):
        return USERS.get(uid)

    def get_agent_by_name(self, name):
        return {"id": f"agent_{name}", "name": name, "model": "m", "description": DEFS[name]["display_name"]}

    def create_agent(self, *a, **k):
        pass

    def update_agent(self, *a, **k):
        pass

    def write_audit_log(self, *a, **k):
        pass

    def get_user_settings(self, uid):
        return {"ui_prefs": json.dumps(self.prefs.get(uid, {}))}


class Runs:
    """The agents' chat API: what the dashboard starts when a person accepts a shared change or a reminder."""

    def __init__(self):
        self.runs = []

    async def client(self, name):
        runs = self.runs

        class C:
            async def start_run(self, prompt, session_id=None):
                runs.append({"agent": name, "prompt": prompt, "session": session_id})
                return "run_1"
        return C()


class Agent:
    """One agent's model, stood in for: its tool calls go through the job-limits plugin, then to the noticeboard as
    MCP over HTTP with the agent's own token, exactly as hermes would send them."""

    def __init__(self, name, mcp, plugin):
        self.name, self.mcp, self.plugin, self.n = name, mcp, plugin, 0

    def session(self, sid, platform, prompt):
        self.plugin._remember(session_id=sid, platform=platform, user_message=prompt)
        return Session(self, sid)

    def rpc(self, tool, args):
        self.n += 1
        body = json.dumps({"jsonrpc": "2.0", "id": self.n, "method": "tools/call",
                           "params": {"name": tool, "arguments": args}}).encode()
        req = urllib.request.Request(self.mcp, data=body, headers={
            "Authorization": f"Bearer {TOKENS[self.name]}", "Content-Type": "application/json"})
        result = json.load(urllib.request.urlopen(req, timeout=5))["result"]
        text = result["content"][0]["text"]
        return {"refused": text} if result["isError"] else json.loads(text)


class Session:
    def __init__(self, agent, sid):
        self.agent, self.sid = agent, sid

    def call(self, tool, **args):
        verdict = self.agent.plugin._check(tool_name=f"mcp_noticeboard_{tool}", args=dict(args), session_id=self.sid)
        if verdict and verdict.get("action") == "block":
            return {"blocked": verdict["message"]}
        out = self.agent.rpc(tool, args)
        if "refused" not in out:
            # hermes's post_tool_call: the plugin sees what the noticeboard returned, wrapped as hermes wraps it.
            self.agent.plugin._seen(tool_name=f"mcp_noticeboard_{tool}", args=dict(args), session_id=self.sid,
                                    result=json.dumps({"result": json.dumps(out)}))
        return out


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A running noticeboard, the dashboard over it, the three agents, and a way to act as Alex or Sam."""
    (tmp_path / "logs").mkdir()
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    spec = importlib.util.spec_from_file_location("logos_job_limits_flows", PLUGIN)
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)

    clock = Clock()
    config = {n: {"token": TOKENS[n], "display_name": DEFS[n]["display_name"], "role": DEFS[n].get("role", "person"),
                  "checks": True, "check_minutes": 10, "urgent_minutes": 1} for n in DEFS}
    board = nbs.Board(str(tmp_path / "nb.db"), config, clock=clock, status_path=str(tmp_path / "status.json"))
    servers = [ThreadingHTTPServer(("127.0.0.1", 0), nbs.make_handler(board, mcp=True, poll=False)),
               ThreadingHTTPServer(("127.0.0.1", 0), nbs.make_handler(board, mcp=False, poll=True))]
    for s in servers:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    mcp = f"http://127.0.0.1:{servers[0].server_address[1]}/mcp"
    poll = f"http://127.0.0.1:{servers[1].server_address[1]}"

    client = NoticeboardClient(Runtime())
    client._host = Host(mcp, poll)
    monkeypatch.setattr(auth_db, "_DB_PATH", None)
    auth_db.init_db(tmp_path)
    db, runs = Db(), Runs()
    monkeypatch.setattr(dashboard_api, "auth_db", db)
    monkeypatch.setattr(dashboard_api.agent_chat, "sync_definitions",
                        lambda rt, d: {n: dashboard_api.agent_chat.owners_of(x) for n, x in DEFS.items()})

    def go(user_id, method, path, body=None):
        @web.middleware
        async def as_user(request, handler):
            request["current_user"] = {"sub": user_id, "role": "user"}
            return await handler(request)

        async def flow():
            app = web.Application(middlewares=[as_user])
            app["sandbox_backend"] = Backend()
            app["agent_links"] = runs
            app["noticeboard_client"] = client
            dashboard_api.register(app)
            async with TestClient(TestServer(app)) as c:
                c.session.cookie_jar.update_cookies({"csrf_token": "t"})
                r = await c.request(method, path, json=body, headers={"X-CSRF-Token": "t"})
                return r.status, await r.json()
        return asyncio.run(flow())

    def poll_as(name, path):
        req = urllib.request.Request(poll + path, headers={"Authorization": f"Bearer {TOKENS[name]}"})
        return json.load(urllib.request.urlopen(req, timeout=5))

    members = AgentRuntime.member_agents(types.SimpleNamespace(defined=Runtime().defined, load=Runtime().load),
                                         "household", DEFS["household"])
    h = types.SimpleNamespace(
        board=board, clock=clock, go=go, poll=poll_as, poll_url=poll, runs=runs, db=db, plugin=plugin, members=members,
        agents={n: Agent(n, mcp, plugin) for n in DEFS},
        check_prompt={n: noticeboard_check_prompt(JOBS, DEFS[n], members if n == "household" else [])
                      for n in DEFS})
    yield h
    for s in servers:
        s.shutdown()
        s.server_close()


def chat(h, name, sid="chat"):
    """The agent in a chat with its person (Matrix): the person asked, so it may send."""
    return h.agents[name].session(f"{name}-{sid}", "matrix", "Ask the household agent when the bins go out.")


def check(h, name, sid="check"):
    """The agent's noticeboard check: a scheduled Logos job, its prompt as ensure_jobs installs it."""
    return h.agents[name].session(f"{name}-{sid}", "cron", "[cron notice]\n\n" + h.check_prompt[name])


def ids(items):
    return [m["id"] for m in items]


# ── 1. the household agent answers a member's own question ────────────────────────────────────────────────

def test_the_household_agents_members_are_alex_and_sam(home):
    assert home.members == ["alex", "sam"]
    house = home.check_prompt["household"]
    assert house.startswith(LOGOS_JOB_MARK) and "`alex`, `sam`" in house and "[SILENT]" in house
    assert home.check_prompt["alex"] == home.check_prompt["sam"]          # a person's check has no exception
    assert "`alex`" not in home.check_prompt["alex"]


def test_a_members_question_is_answered_privately_back_to_their_agent(home):
    h = home
    sent = chat(h, "sam").call("send_message", to="household", kind="question",
                               text="Sam would like to know when the bins go out this week.")
    assert sent["status"] == "sent" and "Household agent checks for messages every 10 minutes" in sent["when_read"]
    qid = sent["id"]

    # The household agent's sandbox sees something new (its check wakes the model); Alex's and Sam's do not.
    assert h.poll("household", "/pending")["unread"] == 1
    assert h.poll("alex", "/pending")["unread"] == 0 and h.poll("sam", "/pending")["unread"] == 0

    # Dashboard: Sam sees her own question waiting on the household agent, never on herself. Alex sees nothing of it.
    sam = h.go("u-sam", "GET", "/api/v2/noticeboard")[1]
    mine = next(m for m in sam["log"] if m["id"] == qid)
    assert qid not in ids(sam["waiting"]) and mine["from_own"] and mine["status"] == "open"
    assert "Household agent checks for messages" in mine["wait"]["text"]
    alex = h.go("u-alex", "GET", "/api/v2/noticeboard")[1]
    assert qid not in ids(alex["waiting"]) + ids(alex["log"])
    assert h.go("u-alex", "POST", f"/api/v2/noticeboard/{qid}/answer", {"decision": "accepted", "text": "Tue"})[0] == 404
    assert h.go("u-sam", "POST", f"/api/v2/noticeboard/{qid}/answer", {"decision": "declined"})[0] == 404

    # The household agent's check reads it and answers it itself, on the noticeboard (the job limits let it).
    hc = check(h, "household")
    got = hc.call("read_messages")
    (m,) = got["messages"]
    assert m["id"] == qid and m["from"] == "sam" and m["kind"] == "question"
    assert hc.call("send_message", to="sam", kind="fyi", text="Bins: Tuesday.")["blocked"]   # nothing else goes
    ans = hc.call("send_message", to="sam", kind="answer", reply_to=qid, decision="accepted",
                  text="The bins go out on Tuesday evening; recycling too this week.")
    assert ans["status"] == "sent" and "Sam's agent checks for messages" in ans["when_read"]
    # A second answer: the plugin stops it in the check, and the noticeboard would refuse it anyway.
    assert "only a question" in hc.call("send_message", to="sam", kind="answer", reply_to=qid, decision="accepted",
                                        text="again")["blocked"]
    assert h.agents["household"].rpc("send_message", {"to": "sam", "kind": "answer", "reply_to": qid,
                                                      "decision": "accepted", "text": "again"}
                                     )["refused"].startswith("Not sent (already_answered)")
    assert hc.call("read_messages")["waiting_for_your_answer"] == []

    # Only Sam's agent hears the answer (its own check wakes; Alex's does not), framed as the household's reply.
    assert h.poll("sam", "/pending")["unread"] == 1 and h.poll("alex", "/pending")["unread"] == 0
    (a,) = check(h, "sam").call("read_messages")["messages"]
    assert a["kind"] == "answer" and a["reply_to"] == qid and a["decision"] == "accepted"
    assert a["framed"].startswith("Household agent accepted your request: The bins go out on Tuesday")
    assert check(h, "alex").call("read_messages")["messages"] == []
    assert h.poll("sam", "/urgent")["lines"] == [] and h.poll("alex", "/urgent")["lines"] == []

    # Afterwards: answered on Sam's dashboard with the answer, still nothing on Alex's.
    done = next(m for m in h.go("u-sam", "GET", "/api/v2/noticeboard")[1]["log"] if m["id"] == qid)
    assert done["status"] == "accepted" and done["answer"].startswith("The bins go out")
    alex = h.go("u-alex", "GET", "/api/v2/noticeboard")[1]
    assert qid not in ids(alex["log"]) and alex["waiting"] == []


def test_a_persons_own_check_still_may_not_answer_and_a_question_between_people_waits_on_the_person(home):
    h = home
    qid = chat(h, "alex").call("send_message", to="sam", kind="question", text="Alex asks: free Saturday?")["id"]
    sc = check(h, "sam")
    assert [m["id"] for m in sc.call("read_messages")["messages"]] == [qid]
    blocked = sc.call("send_message", to="alex", kind="answer", reply_to=qid, decision="accepted", text="yes")
    assert "scheduled job" in blocked["blocked"]                         # her check passes it to her; she decides
    assert ids(h.go("u-sam", "GET", "/api/v2/noticeboard")[1]["waiting"]) == [qid]
    assert h.go("u-alex", "GET", "/api/v2/noticeboard")[1]["waiting"] == []
    out = h.go("u-sam", "POST", f"/api/v2/noticeboard/{qid}/answer", {"decision": "accepted", "text": "Yes, after 2"})[1]
    assert out["ok"] and not out["delegated"] and "Alex's agent checks" in out["when_read"]
    (a,) = check(h, "alex", "check2").call("read_messages")["messages"]
    assert a["text"] == "Yes, after 2" and a["decision"] == "accepted"


def test_a_reminder_from_a_member_still_goes_to_the_others(home):
    # The exception is for questions only: a reminder (or a shared change) from Sam's agent waits on Alex.
    h = home
    rid = chat(h, "sam").call("send_message", to="household", kind="reminder",
                              text="Please remind everyone the boiler service is Friday 9:00.")["id"]
    assert ids(h.go("u-alex", "GET", "/api/v2/noticeboard")[1]["waiting"]) == [rid]
    assert h.go("u-sam", "GET", "/api/v2/noticeboard")[1]["waiting"] == []
    hc = check(h, "household")
    assert ids(hc.call("read_messages")["messages"]) == [rid]
    # Its instructions say a reminder goes to the group, and (1 Dec) the plugin refuses an answer to it in the check.
    assert "A reminder or a shared change from them still goes to the group" in h.check_prompt["household"]
    out = hc.call("send_message", to="sam", kind="answer", reply_to=rid, decision="accepted", text="Will do.")
    assert "only a question" in out["blocked"]
    assert ids(h.go("u-alex", "GET", "/api/v2/noticeboard")[1]["waiting"]) == [rid]       # still Alex's to decide


# ── 2. a shared change ────────────────────────────────────────────────────────────────────────────────────

def test_only_the_household_agent_can_be_asked_for_a_shared_change(home):
    out = chat(home, "alex").call("send_message", to="sam", kind="shared_change", text="Add milk to the list")
    assert out["refused"].startswith("Not sent (not_household)")


def test_a_shared_change_waits_on_the_other_person_and_a_decline_goes_back(home):
    h = home
    cid = chat(h, "alex").call("send_message", to="household", kind="shared_change",
                               text="Alex proposes: add 'Dinner with the neighbours' on Saturday 5 December 19:00 "
                                    "to the household calendar.")["id"]
    alex = h.go("u-alex", "GET", "/api/v2/noticeboard")[1]
    sam = h.go("u-sam", "GET", "/api/v2/noticeboard")[1]
    assert alex["waiting"] == [] and next(m for m in alex["log"] if m["id"] == cid)["from_own"]
    assert ids(sam["waiting"]) == [cid] and sam["waiting"][0]["kind"] == "shared_change"

    # Sam has switched shared changes off in Notifications: a request waiting on her still shows.
    h.db.prefs["u-sam"] = {"conversations_off": ["shared_change"]}
    sam = h.go("u-sam", "GET", "/api/v2/noticeboard")[1]
    assert ids(sam["waiting"]) == [cid] and cid in ids(sam["log"])

    out = h.go("u-sam", "POST", f"/api/v2/noticeboard/{cid}/answer", {"decision": "declined"})[1]
    assert out["ok"] and not out["delegated"] and h.runs.runs == []
    (a,) = check(h, "alex").call("read_messages")["messages"]
    assert a["decision"] == "declined" and a["text"] == "Sam declined." and a["reply_to"] == cid
    assert h.go("u-sam", "GET", "/api/v2/noticeboard")[1]["waiting"] == []
    assert next(m for m in h.go("u-alex", "GET", "/api/v2/noticeboard")[1]["log"] if m["id"] == cid)["status"] == "declined"
    # one answer only: the household agent cannot accept it afterwards
    late = chat(h, "household").call("send_message", to="alex", kind="answer", reply_to=cid, decision="accepted", text="x")
    assert late["refused"].startswith("Not sent (already_answered)")


@pytest.fixture
def calendar(home):
    """The real calendar service over an in-memory CalDAV, configured as calendar_host configures it."""
    pytest.importorskip("vobject")
    from gateway import calendar_host
    from tests.unit.test_calendar_service import FakeDAV, NOW, cs
    config = calendar_host.service_config(DEFS, {n: f"cal-{n}" for n in DEFS}, ["alex", "sam"], "pw",
                                          editors={"alex": "ed-alex", "sam": "ed-sam"})
    dav = FakeDAV()
    dav.cals = {p["path"]: {} for a in config["agents"].values() for p in a["full"].values()}
    return cs, cs.Service(dav, config["agents"], log=lambda m: None, clock=lambda: NOW)


def test_an_accepted_shared_change_is_made_by_the_household_agent_and_answered(home, calendar):
    h = home
    cs, svc = calendar
    cid = chat(h, "alex").call("send_message", to="household", kind="shared_change",
                               text="Alex proposes: add 'Dinner with the neighbours' on Saturday 5 December 19:00 "
                                    "to the household calendar.")["id"]
    # Alex's own agent cannot put it in Sam's calendar, and may not answer its own proposal.
    with pytest.raises(cs.Refused):
        svc.add_event("alex", "sam", "Dinner", "2026-12-05 19:00")
    assert chat(h, "alex").call("send_message", to="household", kind="answer", reply_to=cid, decision="accepted",
                                text="x")["refused"].startswith("Not sent (not_yours)")

    # The household agent's check only reads it and tells the group (its report); it does not make the change, and
    # may not accept it by itself (1 Dec: its answers exception is for its people's questions only).
    hc = check(h, "household")
    assert [m["id"] for m in hc.call("read_messages")["messages"]] == [cid]
    assert "only a question" in hc.call("send_message", to="alex", kind="answer", reply_to=cid, decision="accepted",
                                        text="Added.")["blocked"]
    soul = (REPO / "souls" / "household" / "soul.md").read_text()
    assert "make it only after" in soul and "post it in the group" in soul

    # Sam accepts on the dashboard: the household agent is asked to do it, in a chat run (not a Logos job).
    out = h.go("u-sam", "POST", f"/api/v2/noticeboard/{cid}/answer", {"decision": "accepted"})[1]
    assert out == {"ok": True, "delegated": True}
    (run,) = h.runs.runs
    assert run["agent"] == "household" and run["session"].startswith("web-u-sam-") and run["session"].endswith(f"-{cid}")
    assert f"request {cid}" in run["prompt"] and "Dinner with the neighbours" in run["prompt"]
    assert "household calendar" in run["prompt"] and f"reply_to {cid}" in run["prompt"]
    assert LOGOS_JOB_MARK not in run["prompt"]
    # Until the household agent answers, it is still open, and after a reload Sam's card says it is being done.
    assert next(m for m in h.go("u-alex", "GET", "/api/v2/noticeboard")[1]["log"] if m["id"] == cid)["status"] == "open"
    (card,) = h.go("u-sam", "GET", "/api/v2/noticeboard")[1]["waiting"]
    assert card["id"] == cid and card["being_done"]["words"] == "started just now"
    # 1 Dec: Accept again (after a reload) must not start a second run, which could add the event twice.
    status, again = h.go("u-sam", "POST", f"/api/v2/noticeboard/{cid}/answer", {"decision": "accepted"})
    assert status == 409 and again["message"].startswith("Already being done — started just now.")
    assert h.go("u-sam", "POST", f"/api/v2/noticeboard/{cid}/answer", {"decision": "declined"})[0] == 409
    assert len(h.runs.runs) == 1 and set(auth_db.noticeboard_runs([cid])) == {cid}

    # The household agent, in that run, makes the change and answers.
    done = svc.add_event("household", "household", "Dinner with the neighbours", "2026-12-05 19:00")["added"]
    run_session = h.agents["household"].session(run["session"], "api_server", run["prompt"])
    ans = run_session.call("send_message", to="alex", kind="answer", reply_to=cid, decision="accepted",
                           text="Added 'Dinner with the neighbours' to the household calendar, Saturday 5 December 19:00.")
    assert ans["status"] == "sent"

    # Applied: both people's agents see it in the household calendar.
    for who in ("alex", "sam"):
        titles = [e["title"] for e in svc.list_events(who, "2026-12-05")["events"] if e["calendar"] == "household"]
        assert titles == ["Dinner with the neighbours"]
    assert done["calendar"] == "household"
    # Alex's agent hears it; both dashboards show it accepted with what was done; nothing waits on anyone.
    (a,) = check(h, "alex").call("read_messages")["messages"]
    assert a["decision"] == "accepted" and "household calendar" in a["text"]
    for uid in ("u-alex", "u-sam"):
        page = h.go(uid, "GET", "/api/v2/noticeboard")[1]
        item = next(m for m in page["log"] if m["id"] == cid)
        assert item["status"] == "accepted" and item["answer"].startswith("Added") and page["waiting"] == []
        assert item["answered_at"] >= item["ts"]          # when it was made: its time in Notifications (notify.js sharedChange)
    assert auth_db.noticeboard_runs([cid]) == {}                       # answered: the record of the run is gone


def test_a_stuck_run_can_be_accepted_again_after_half_an_hour(home):
    h = home
    cid = chat(h, "alex").call("send_message", to="household", kind="shared_change",
                               text="Alex proposes: add 'Window cleaner' on Monday 7 December 9:00 to the household calendar.")["id"]
    assert h.go("u-sam", "POST", f"/api/v2/noticeboard/{cid}/answer", {"decision": "accepted"})[1]["delegated"]
    started = auth_db.noticeboard_runs([cid])[cid]["started_at"]
    # Nothing answered for 29 minutes: still being done. At 31, taken as stuck: Accept starts it again.
    now = dashboard_api._now
    try:
        dashboard_api._now = lambda: started + 29 * 60
        status, body = h.go("u-sam", "POST", f"/api/v2/noticeboard/{cid}/answer", {"decision": "accepted"})
        assert status == 409 and "started 29 minutes ago" in body["message"]
        dashboard_api._now = lambda: started + 31 * 60
        assert "being_done" not in h.go("u-sam", "GET", "/api/v2/noticeboard")[1]["waiting"][0]
        assert h.go("u-sam", "POST", f"/api/v2/noticeboard/{cid}/answer", {"decision": "accepted"})[1]["delegated"]
    finally:
        dashboard_api._now = now
    assert len(h.runs.runs) == 2
    # Two Accepts at the very same moment: the database lets only one claim it.
    assert auth_db.claim_noticeboard_run(cid, "household", "u-alex", started + 31 * 60, 1800)["user_id"] == "u-sam"


def test_the_household_check_may_read_to_answer_but_writes_nothing():
    """1 Dec: the base check said "no files, no brain pages" while the household's exception said to answer "from
    your brain, the shared lists, the calendar". The household's now says what it may read, read only."""
    base = (JOBS / "noticeboard_check.md").read_text()
    assert "no files, no brain pages, no searching" in base
    person = noticeboard_check_prompt(JOBS, DEFS["alex"], [])
    house = noticeboard_check_prompt(JOBS, DEFS["household"], ["alex", "sam"])
    assert "read only" not in person and "brain, the shared lists" not in person
    extra = house[len(person):]
    assert "you may read (read only) your brain, the shared lists and the household calendar" in extra
    assert '"no files, no brain pages, no searching" rule above does not apply' in extra
    assert "Do not write, add, change or file anything for it" in extra


def test_the_rules_for_shared_changes_are_in_every_agents_instructions():
    shared = (REPO / "souls" / "_shared" / "noticeboard.md").read_text()
    assert "`shared_change` only to the household agent" in shared
    assert "you do not decide these. Your person does." in shared
    job = (JOBS / "noticeboard_check.md").read_text()
    assert "question, shared_change, reminder: DO NOT answer it now" in job
    cal = (REPO / "souls" / "_shared" / "calendar.md").read_text()
    assert "When anyone else proposes it (another agent, through the noticeboard" in cal


def test_a_check_is_given_its_messages_and_a_failed_one_leaves_them_unread(home, monkeypatch):
    """7 Dec: a person's check never called read_messages, went round in circles and its muddled last words reached
    the chat. Now the check's script fetches what is new (the real /peek) into its prompt; a check that is stopped
    leaves it unread, so the next one shows it again; a check that answers marks exactly that read (the real /seen)."""
    import importlib.util
    h = home
    spec = importlib.util.spec_from_file_location("logos_noticeboard_peek_flows", JOBS / "noticeboard_peek.py")
    peek = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(peek)
    monkeypatch.setenv("LOGOS_NOTICEBOARD_POLL_URL", h.poll_url)
    monkeypatch.setenv("LOGOS_NOTICEBOARD_TOKEN", TOKENS["alex"])

    q = chat(h, "sam").call("send_message", to="alex", kind="question", text="Is Alex free on Saturday afternoon?")

    def run(sid, answer, loops=False):
        out = peek.text(h.poll("alex", "/peek"))
        prompt = f"[cron notice]\n\n## Script Output\n\n```\n{out}\n```\n\n" + h.check_prompt["alex"]
        h.agents["alex"].session(sid, "cron", prompt)
        if loops:                                    # the same missing page, again and again
            for _ in range(6):
                h.plugin._check(tool_name="read_file", args={"path": "inbox/x.md"}, session_id=sid)
        final = h.plugin._finish(response_text=answer, session_id=sid, platform="cron") or answer
        h.plugin._after(session_id=sid, platform="cron", assistant_response=final)
        return out, final

    out, final = run("alex-check-1", "I was stuck in a loop...", loops=True)
    assert f'"id": {q["id"]}' in out and final.startswith("[CRON_FAILURE]")
    assert h.poll("alex", "/pending")["unread"] == 1                         # still there for the next check
    out, final = run("alex-check-2", "Sam's agent is asking: is Alex free on Saturday afternoon?")
    assert f'"id": {q["id"]}' in out and not final.startswith("[CRON_FAILURE]")
    assert h.poll("alex", "/pending")["unread"] == 0 and peek.text(h.poll("alex", "/peek")) == ""
    # Still waiting for Alex's answer, as read_messages would say.
    assert [m["id"] for m in h.poll("alex", "/peek")["waiting_for_your_answer"]] == [q["id"]]


# ── 3. C6: dates in email become drafts, for a second person ──────────────────────────────────────────────

def test_mail_to_calendar_is_one_switch_per_person_and_nothing_in_it_is_one_persons():
    from gateway.agent_runtime import mail_calendar
    sam = {**DEFS["sam"], "mail": {"enabled": True, "person": "sam"}}
    assert not mail_calendar(sam)
    assert mail_calendar({**sam, "mail": {**sam["mail"], "calendar": True}})
    assert not mail_calendar({**DEFS["household"], "mail": {"enabled": True, "person": "", "calendar": True}})
    # The job, its monitor script and the tools name no one: the person comes from the agent's own token.
    import re
    for f in ("mail_calendar.md", "mail_calendar_state.py"):
        assert not re.search(r"(?i)\b(gary|bela|béla|alex|sam)\b", (JOBS / f).read_text()), f


def test_a_second_persons_new_email_becomes_their_draft_and_only_theirs(tmp_path, calendar):
    from tests.unit.test_mail_service import FakeBox, ms, row
    cs, cal = calendar
    store = ms.Store(str(tmp_path / "mail.db"))
    boxes = {"a1": {"client": FakeBox(), "person": "alex", "kind": "outlook", "address": "alex@mail.example", "exclude": []},
             "s1": {"client": FakeBox(), "person": "sam", "kind": "gmail", "address": "sam@mail.example", "exclude": []}}
    from gateway import mail_host
    agents = {n: {**DEFS[n], "mail": {"enabled": True, "person": n, "calendar": True}} for n in ("alex", "sam")}
    config = mail_host.service_config(agents, {"alex": "m-alex", "sam": "m-sam"}, {})
    mail = ms.Service(store, config["agents"], boxes, log=lambda m: None)

    # Switching on: the first look (the monitor script's peek) starts the clock; nothing from before is read.
    assert mail.mail_for_calendar("sam", peek=True) == {"waiting": 0, "newest": ""}
    store.put([{**row("g:1", frm="Desk@Dentist.example", subject="Your appointment",
                      body="Sam, see you Wednesday 9 December at 10:30.", hours=-1, to="sam@mail.example"),
                "person": "sam", "box": "s1"},
               {**row("o:1", frm="club@x.example", subject="Training", body="Thursday 18:00", hours=-1,
                      to="alex@mail.example"), "person": "alex", "box": "a1"}])
    assert mail.mail_for_calendar("sam", peek=True)["waiting"] == 1        # Sam's own email only
    (e,) = mail.mail_for_calendar("sam")["emails"]
    assert e["subject"] == "Your appointment" and e["sender"] == "desk@dentist.example"
    assert mail.mail_for_calendar("alex", peek=True)["waiting"] == 0        # Alex's was switched on later: nothing

    # Sam's agent proposes the draft (as its model would), records the email as read.
    d = cal.propose_event("sam", "personal", "Dentist", "2026-12-09 10:30", source="email from the dentist",
                          sender=e["sender"])["draft"]
    assert mail.mail_calendar_done("sam", [e["id"]])["done"] == 1
    assert mail.mail_for_calendar("sam", peek=True)["waiting"] == 0

    # The draft is Sam's: her agent and her own Calendar screen key see it; Alex's do not.
    assert ids(cal.list_drafts("sam")["drafts"]) == [d["id"]]
    assert ids(cal.list_drafts("edit:sam")["drafts"]) == [d["id"]]
    assert cal.list_drafts("alex")["drafts"] == [] and cal.list_drafts("edit:alex")["drafts"] == []
    with pytest.raises(Exception):
        cal.accept_draft("edit:alex", d["id"])
    with pytest.raises(cs.Refused):
        cal.list_drafts("household")
    # Sam taps Add: in her own calendar, and counted towards trusting that sender for her only.
    added = cal.accept_draft("edit:sam", d["id"])["added"]
    assert added["calendar"] == "personal"
    assert [x["title"] for x in cal.list_events("sam", "2026-12-09")["events"] if x["calendar"] == "personal"] == ["Dentist"]
    assert cal.list_drafts("sam")["counting"] == {"desk@dentist.example": 1}
    assert cal.list_drafts("alex")["counting"] == {}
    # (The job installed for Sam is checked in tests/unit/test_agent_runtime.py, ..._for_a_second_person_...)
