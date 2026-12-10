""""Posts in" on the Routines page (10 Dec): where a scheduled job speaks, read and set without the model.

The routes (gateway/dashboard_api.py handle_job_places, handle_job_place) run infra/agent-jobs/job_place.py inside the
agent. Here the agent is a folder: the route's sandbox call runs the real script on it, and a new conversation is
asked of the real logos-job-where plugin, whose one step that needs a chat (posting the title) is a stand-in."""
from __future__ import annotations

import asyncio
import base64
import importlib.util
import json
import os
import sqlite3
import sys
import threading
import time
import types
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import gateway.dashboard_api as dash
from gateway.auth.middleware import require_csrf

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "infra" / "agent-jobs" / "job_place.py"
CARRY = ROOT / "infra" / "agent-jobs" / "carry_monitor_state.py"
PLUGIN = ROOT / "infra" / "agent-plugins" / "logos-job-where" / "__init__.py"
ROOM, OTHER_ROOM, PERSON = "!room:example.org", "!other:example.org", "@sam:example.org"
MAIN = {"platform": "matrix", "chat_id": ROOM, "chat_name": ROOM, "chat_type": "dm", "thread_id": None,
        "user_id": PERSON, "scope_id": None}
JOBS = [
    {"id": "aaaaaaaa0001", "name": "mail-calendar", "deliver": "matrix", "origin": dict(MAIN), "prompt": "[Logos job: …]"},
    {"id": "aaaaaaaa0002", "name": "daily-question", "deliver": "origin", "origin": {**MAIN, "thread_id": "$study"}},
    {"id": "aaaaaaaa0003", "name": "plan-kinds", "deliver": "local", "origin": None},
    {"id": "aaaaaaaa0004", "name": "bins", "deliver": "origin", "origin": None},
    {"id": "aaaaaaaa0005", "name": "far", "deliver": "origin", "origin": {"platform": "matrix", "chat_id": OTHER_ROOM, "thread_id": None}},
]


def module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def stored(home):
    return {j["name"]: j for j in json.loads((home / "cron" / "jobs.json").read_text())["jobs"]}


@pytest.fixture
def agent(tmp_path, monkeypatch):
    """An agent's home with one person's chat, five jobs and a record of three conversations (one in another room)."""
    home = tmp_path / "home"
    (home / "cron").mkdir(parents=True)
    (home / ".env").write_text(f"MATRIX_HOME_ROOM={ROOM}\nMATRIX_ALLOWED_USERS={PERSON}\n")
    (home / "cron" / "jobs.json").write_text(json.dumps({"jobs": JOBS}))
    db = sqlite3.connect(home / "state.db")
    db.execute("create table sessions (id text, chat_id text, thread_id text, started_at real)")
    db.execute("create table messages (session_id text, role text, content text, timestamp real)")
    db.executemany("insert into sessions values (?,?,?,?)", [
        ("s0", ROOM, None, 1), ("s1", ROOM, "$study", 2), ("s2", ROOM, "$trip", 3), ("s3", OTHER_ROOM, "$theirs", 4)])
    db.executemany("insert into messages values (?,?,?,?)", [
        ("s1", "user", "Unit 4 revision: quiz me every day", 1), ("s1", "assistant", "Yes.", 2),
        ("s2", "user", "The trip in May", 1), ("s3", "user", "Not this chat", 1)])
    db.commit()
    db.close()
    for key in ("MATRIX_HOME_ROOM", "MATRIX_ALLOWED_USERS"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("HERMES_HOME", str(home))
    updates = []
    fake = types.ModuleType("cron.jobs")

    def update_job(job_id, changes):                 # as hermes': the job changed, or None
        data = json.loads((home / "cron" / "jobs.json").read_text())
        for job in data["jobs"]:
            if job["id"] == job_id:
                job.update(changes)
                (home / "cron" / "jobs.json").write_text(json.dumps(data))
                updates.append((job_id, changes))
                return job
        return None
    fake.update_job = update_job
    monkeypatch.setitem(sys.modules, "cron", types.ModuleType("cron"))
    monkeypatch.setitem(sys.modules, "cron.jobs", fake)
    jp = module(SCRIPT, "job_place_test")
    jp.WAIT_S = 3.0
    return types.SimpleNamespace(home=home, jp=jp, updates=updates)


class Runtime:
    """The sandbox call, answered by the real script run on the agent's folder."""
    jobs_dir = ROOT / "infra" / "agent-jobs"

    def __init__(self, jp):
        self.jp, self.asked = jp, []

    def sbx(self, name, script, input=None):
        assert script.startswith(dash.HERMES_PYTHON + " ") and input == SCRIPT.read_text()
        arg = script[len(dash.HERMES_PYTHON) + 1:]
        assert arg.replace("+", "").replace("/", "").replace("=", "").isalnum()      # nothing a shell reads
        self.asked.append(json.loads(base64.b64decode(arg)))
        return "a line hermes printed\n" + json.dumps(self.jp.main(["-", arg])) + "\n"


def serve(agent, monkeypatch, calls, role="person"):
    """Run ``calls(client, headers)`` against the two routes, signed in as Sam, whose agent "sam" is."""
    runtime = Runtime(agent.jp)
    audit = []
    monkeypatch.setattr(dash, "_user", lambda r: {"id": "u1", "username": "sam", "role": "user"})

    async def visible(request, username):
        return {"sam": {"owners": ["sam"], "definition": {"role": role}}}
    monkeypatch.setattr(dash, "_visible_agents", visible)
    monkeypatch.setattr(dash.agent_chat, "runtime_of", lambda backend: runtime)
    monkeypatch.setattr(dash.auth_db, "write_audit_log", lambda uid, what, **kw: audit.append((what, kw.get("target_id"))))

    async def run():
        app = web.Application()
        app.router.add_get("/api/v2/agents/{name}/job-places", dash.handle_job_places)
        app.router.add_post("/api/v2/agents/{name}/jobs/{job}/place", require_csrf(dash.handle_job_place))
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            return await calls(c, {"X-CSRF-Token": "t"})
    return asyncio.run(run()), runtime, audit


PLACES = "/api/v2/agents/sam/job-places"
place = lambda job: f"/api/v2/agents/sam/jobs/{job}/place"


async def answer(r):
    return r.status, await r.json()


def test_the_page_reads_where_each_job_speaks_and_the_chats_conversations(agent, monkeypatch):
    async def calls(c, hd):
        return await answer(await c.get(PLACES)), (await c.get("/api/v2/agents/someone-elses/job-places")).status
    ((status, out), other), runtime, _ = serve(agent, monkeypatch, calls)
    assert status == 200 and out["can"] is True and out["editable"] is True
    assert out["jobs"] == {
        "aaaaaaaa0001": {"place": "main", "thread": None, "title": ""},
        "aaaaaaaa0002": {"place": "conversation", "thread": "$study", "title": "Unit 4 revision: quiz me every day"},
        "aaaaaaaa0003": {"place": "silent", "thread": None, "title": ""},
        "aaaaaaaa0004": {"place": "main", "thread": None, "title": ""},       # "origin" with none: the home room
        "aaaaaaaa0005": {"place": "elsewhere", "thread": None, "title": ""}}
    # This chat's only, the newest first; never the other room's.
    assert out["conversations"] == [{"thread": "$trip", "title": "The trip in May"},
                                    {"thread": "$study", "title": "Unit 4 revision: quiz me every day"}]
    assert other == 404 and runtime.asked == [{"do": "read"}]


def test_a_conversation_that_exists_is_chosen_and_up_keeps_it(agent, monkeypatch, capsys):
    async def calls(c, hd):
        return await answer(await c.post(place("aaaaaaaa0001"), json={"where": "conversation", "thread": "$trip"}, headers=hd))
    (status, out), _, audit = serve(agent, monkeypatch, calls)
    assert status == 200 and out == {"ok": True, "place": "conversation", "thread": "$trip", "title": "The trip in May"}
    # One of Logos's own jobs, moved without the model: it speaks in that conversation of its person's chat.
    assert agent.updates == [("aaaaaaaa0001", {"deliver": "origin", "origin": {**MAIN, "thread_id": "$trip"}})]
    assert json.loads((agent.home / "cron" / ".job_places.json").read_text()) == {
        "mail-calendar": {"chat_id": ROOM, "thread_id": "$trip"}}
    assert audit == [("agent_job_place", "sam:mail-calendar")]
    # `logos-agent up`: save, the job made again flat in the main chat with a new id, then origin puts it back.
    carry = module(CARRY, "carry_for_place")
    carry.save()
    assert carry.places()["mail-calendar"] == {"chat_id": ROOM, "thread_id": "$trip"}
    made_again = [{"id": "bbbbbbbb0001", "name": "mail-calendar", "deliver": "matrix", "origin": None}]
    (agent.home / "cron" / "jobs.json").write_text(json.dumps({"jobs": made_again}))
    carry.origin()
    again = stored(agent.home)["mail-calendar"]
    assert again["deliver"] == "origin" and again["origin"]["thread_id"] == "$trip" and again["origin"]["chat_id"] == ROOM


def test_the_place_is_kept_by_name_even_for_a_job_out_of_the_agent_at_the_next_up(agent, monkeypatch):
    """What the route writes is what `up` reads, without waiting for its save: a job paused out of the agent (Settings ›
    Permissions) between the choice and the next start still comes back in its conversation."""
    async def calls(c, hd):
        return (await c.post(place("aaaaaaaa0001"), json={"where": "conversation", "thread": "$study"}, headers=hd)).status
    assert serve(agent, monkeypatch, calls)[0] == 200
    (agent.home / "cron" / "jobs.json").write_text(json.dumps({"jobs": []}))
    carry = module(CARRY, "carry_for_place")
    carry.save()
    (agent.home / "cron" / "jobs.json").write_text(json.dumps({"jobs": [
        {"id": "bbbbbbbb0001", "name": "mail-calendar", "deliver": "matrix", "origin": None}]}))
    carry.origin()
    assert stored(agent.home)["mail-calendar"]["origin"]["thread_id"] == "$study"


@pytest.mark.parametrize("thread", ["$theirs", "$made-up", "!room:example.org", "$a b", "", None, 7, "$" + "x" * 300])
def test_only_a_conversation_of_this_chat_can_be_named(agent, monkeypatch, thread):
    """Another room's thread, one nobody knows, a room id, anything that is not a message id: refused, nothing written."""
    async def calls(c, hd):
        return await answer(await c.post(place("aaaaaaaa0001"), json={"where": "conversation", "thread": thread}, headers=hd))
    (status, out), _, audit = serve(agent, monkeypatch, calls)
    assert status == 400 and out["error"] == "unknown_conversation" and out["message"]
    assert agent.updates == [] and audit == [] and not (agent.home / "cron" / ".job_places.json").exists()
    assert stored(agent.home)["mail-calendar"]["deliver"] == "matrix"


def plugin_for(agent, monkeypatch, began, connected=True, people=(PERSON,)):
    """The real plugin on the agent's folder; only the post into the (encrypted) chat is a stand-in."""
    jw = module(PLUGIN, "job_where_for_place")
    monkeypatch.setattr(jw, "ASKS", str(agent.home / "cron" / ".conversation_asks"))
    monkeypatch.setattr(jw, "TITLES", str(agent.home / "cron" / ".conversation_titles.json"))
    monkeypatch.setattr(jw, "home_room", lambda: ROOM)
    monkeypatch.setattr(jw, "people", lambda: list(people))
    monkeypatch.setattr(jw, "connected", lambda: connected)
    monkeypatch.setattr(jw, "begin_conversation", lambda room, title, first: began.append((room, title, first)) or "$new1")
    return jw


def answering(jw):
    """The plugin's thread, as inside the running agent: looks for requests until stopped."""
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            jw.answer_asks()
            time.sleep(0.02)
    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return lambda: (stop.set(), t.join(2))


def test_a_new_conversation_is_made_by_the_agent_and_the_job_speaks_there(agent, monkeypatch):
    began = []
    stop = answering(plugin_for(agent, monkeypatch, began))
    try:
        async def calls(c, hd):
            made = await answer(await c.post(place("aaaaaaaa0001"), json={"where": "new", "title": "  Email   notices "}, headers=hd))
            return made, await (await c.get(PLACES)).json()
        ((status, out), after), _, audit = serve(agent, monkeypatch, calls)
    finally:
        stop()
    assert status == 200 and out == {"ok": True, "place": "conversation", "thread": "$new1", "title": "Email notices"}
    # Posted once, in the person's chat, by the agent: the title, and the plugin's own first line under it.
    assert began == [(ROOM, "Email notices", 'Messages from the job "mail-calendar" arrive here from now on.')]
    assert agent.updates == [("aaaaaaaa0001", {"deliver": "origin", "origin": {**MAIN, "thread_id": "$new1"}})]
    assert json.loads((agent.home / "cron" / ".job_places.json").read_text()) == {"mail-calendar": {"chat_id": ROOM, "thread_id": "$new1"}}
    assert os.listdir(agent.home / "cron" / ".conversation_asks") == []          # nothing left to answer twice
    # It is named by its title from then on, first in the list, and another job can join it.
    assert after["jobs"]["aaaaaaaa0001"] == {"place": "conversation", "thread": "$new1", "title": "Email notices"}
    assert after["conversations"][0] == {"thread": "$new1", "title": "Email notices"}
    assert audit == [("agent_job_place", "sam:mail-calendar")]


def test_when_the_agent_does_not_make_it_nothing_changes(agent, monkeypatch):
    """Nobody answers (an agent from before this, or its chat is not connected): said so, the job stays where it was,
    and the request is taken away so no conversation appears later."""
    agent.jp.WAIT_S = 0.3
    began = []
    jw = plugin_for(agent, monkeypatch, began, connected=False)

    async def calls(c, hd):
        return await answer(await c.post(place("aaaaaaaa0001"), json={"where": "new", "title": "Email"}, headers=hd))
    (status, out), _, audit = serve(agent, monkeypatch, calls)
    assert status == 503 and out["error"] == "not_made" and "Nothing was changed" in out["message"]
    assert agent.updates == [] and audit == [] and began == []
    assert os.listdir(agent.home / "cron" / ".conversation_asks") == []
    assert jw.answer_asks() == 0 and began == []


def test_the_plugin_answers_only_its_own_chats_requests_and_never_an_old_one(agent, monkeypatch):
    began = []
    jw = plugin_for(agent, monkeypatch, began)
    asks = agent.home / "cron" / ".conversation_asks"
    asks.mkdir()
    (asks / "r1.ask").write_text(json.dumps({"room": OTHER_ROOM, "title": "Email", "job": "x"}))
    (asks / "r2.ask").write_text(json.dumps({"room": ROOM, "title": "  ", "job": "x"}))
    (asks / "r3.ask").write_text("not json")
    (asks / "r4.ask").write_text(json.dumps({"room": ROOM, "title": "Late", "job": "x"}))
    os.utime(asks / "r4.ask", (time.time() - 300, time.time() - 300))
    assert jw.answer_asks() == 2 and began == []
    assert json.loads((asks / "r1.answer").read_text()) == {"error": "refused"}
    assert json.loads((asks / "r2.answer").read_text()) == {"error": "refused"}
    assert not (asks / "r4.ask").exists() and not (asks / "r4.answer").exists()
    # A chat with several people is not one person's: refused, as the tool refuses.
    jw = plugin_for(agent, monkeypatch, began, people=(PERSON, "@kim:example.org"))
    (asks / "r5.ask").write_text(json.dumps({"room": ROOM, "title": "Email", "job": "x"}))
    assert jw.answer_asks() == 1 and began == [] and json.loads((asks / "r5.answer").read_text()) == {"error": "refused"}
    # Not the running agent (a `hermes cron` command loads the plugin too): left for it.
    jw = plugin_for(agent, monkeypatch, began, connected=False)
    (asks / "r6.ask").write_text(json.dumps({"room": ROOM, "title": "Email", "job": "x"}))
    assert jw.answer_asks() == 0 and (asks / "r6.ask").exists() and began == []


def test_a_conversation_the_agent_was_asked_for_in_chat_is_named_on_the_page_too(agent, monkeypatch):
    began = []
    jw = plugin_for(agent, monkeypatch, began)
    monkeypatch.setattr(jw, "session", lambda: ("matrix", ROOM, None, PERSON))
    monkeypatch.setattr(jw, "stored_job", lambda job_id: stored(agent.home)["mail-calendar"])
    monkeypatch.setattr(jw, "save_place", lambda job_id, origin: sys.modules["cron.jobs"].update_job(job_id, {"deliver": "origin", "origin": origin}))
    assert json.loads(jw.make_conversation({"job_id": "aaaaaaaa0001", "title": "Email"}))["done"] is True
    out = agent.jp.read()
    assert out["conversations"][0] == {"thread": "$new1", "title": "Email"}
    assert next(j for j in out["jobs"] if j["name"] == "mail-calendar")["title"] == "Email"


def test_back_to_the_main_chat(agent, monkeypatch):
    (agent.home / "cron" / ".job_places.json").write_text(json.dumps({"daily-question": {"chat_id": ROOM, "thread_id": "$study"}}))

    async def calls(c, hd):
        return await answer(await c.post(place("aaaaaaaa0002"), json={"where": "main"}, headers=hd))
    (status, out), _, _ = serve(agent, monkeypatch, calls)
    assert status == 200 and out == {"ok": True, "place": "main", "thread": None, "title": ""}
    assert agent.updates == [("aaaaaaaa0002", {"deliver": "origin", "origin": MAIN})]
    assert json.loads((agent.home / "cron" / ".job_places.json").read_text()) == {}      # `up` leaves it in the main chat


def test_what_is_refused(agent, monkeypatch):
    async def calls(c, hd):
        post = lambda job, body, headers=hd: c.post(place(job), json=body, headers=headers)
        return {
            "no csrf": (await post("aaaaaaaa0001", {"where": "main"}, {})).status,
            "silent job": await answer(await post("aaaaaaaa0003", {"where": "main"})),
            "elsewhere": await answer(await post("aaaaaaaa0005", {"where": "main"})),
            "gone": await answer(await post("aaaaaaaa0099", {"where": "main"})),
            "not an id": (await post("mail-calendar", {"where": "main"})).status,
            # No way to silence a job, or send it anywhere but this chat.
            "nowhere": [(await post("aaaaaaaa0001", {"where": w})).status for w in ("local", "silent", "none", "matrix", "", None)],
            "no body": (await c.post(place("aaaaaaaa0001"), data="x", headers=hd)).status,
            "titles": [(await post("aaaaaaaa0001", {"where": "new", "title": t})).status
                       for t in ("", "   ", "x" * 61, "two\x00lines", 7, None)],
            "someone else's agent": (await c.post("/api/v2/agents/kim/jobs/aaaaaaaa0001/place", json={"where": "main"}, headers=hd)).status,
        }
    out, runtime, audit = serve(agent, monkeypatch, calls)
    assert out["no csrf"] == 403
    assert out["silent job"][0] == 400 and out["silent job"][1]["error"] == "silent"
    assert out["elsewhere"][0] == 400 and out["elsewhere"][1]["error"] == "elsewhere"
    assert out["gone"][0] == 404 and out["not an id"] == 400
    assert out["nowhere"] == [400] * 6 and out["no body"] == 400 and out["titles"] == [400] * 6
    assert out["someone else's agent"] == 404
    assert agent.updates == [] and audit == []
    assert [a["id"] for a in runtime.asked] == ["aaaaaaaa0003", "aaaaaaaa0005", "aaaaaaaa0099"]   # the rest never reach the agent


def test_the_household_agents_jobs_are_changed_only_by_whoever_may_change_its_routines(agent, monkeypatch):
    allowed = {"is": False}

    async def may(request, name, info, user):
        assert info["definition"]["role"] == "household"
        return allowed["is"]
    monkeypatch.setattr(dash, "may_change_routines", may)

    async def calls(c, hd):
        seen = await (await c.get(PLACES)).json()
        refused = await answer(await c.post(place("aaaaaaaa0002"), json={"where": "main"}, headers=hd))
        allowed["is"] = True
        return seen, refused, (await c.post(place("aaaaaaaa0002"), json={"where": "main"}, headers=hd)).status
    (seen, refused, admin), _, _ = serve(agent, monkeypatch, calls, role="household")
    assert seen["editable"] is False and seen["jobs"]["aaaaaaaa0002"]["place"] == "conversation"     # its people see it
    assert refused[0] == 403 and refused[1]["error"] == "household_admin_only"
    assert admin == 200 and len(agent.updates) == 1


def test_an_agent_with_a_group_chat_has_no_choice_to_make(agent, monkeypatch):
    (agent.home / ".env").write_text(f"MATRIX_HOME_ROOM={ROOM}\nMATRIX_ALLOWED_USERS={PERSON},@kim:example.org\n")

    async def calls(c, hd):
        return await (await c.get(PLACES)).json(), await answer(await c.post(place("aaaaaaaa0002"), json={"where": "main"}, headers=hd))
    (seen, (status, out)), _, _ = serve(agent, monkeypatch, calls)
    assert seen["can"] is False and seen["conversations"] == []
    assert status == 400 and out["error"] == "no_chat" and agent.updates == []


def test_an_agent_that_does_not_answer_is_said_so(agent, monkeypatch):
    async def calls(c, hd):
        return (await c.get(PLACES)).status, (await c.post(place("aaaaaaaa0001"), json={"where": "main"}, headers=hd)).status
    monkeypatch.setattr(Runtime, "sbx", lambda self, name, script, input=None: "error: sandbox not found")
    assert serve(agent, monkeypatch, calls)[0] == (503, 503)


def test_the_route_is_reached_before_the_one_that_takes_any_action():
    """aiohttp answers with the first route that matches: …/jobs/<id>/place must come before …/jobs/<id>/{action}."""
    src = (ROOT / "gateway" / "dashboard_api.py").read_text()
    assert 0 < src.index('"/api/v2/agents/{name}/jobs/{job}/place", require_csrf(handle_job_place)') \
        < src.index('"/api/v2/agents/{name}/jobs/{job}/{action}"')
    assert '"/api/v2/agents/{name}/job-places", handle_job_places' in src
