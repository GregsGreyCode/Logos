"""logos-job-where: a scheduled job says where it speaks, and "origin" set in a conversation means there (5 Dec)."""
import importlib.util
import json
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[2] / "infra" / "agent-plugins" / "logos-job-where" / "__init__.py"
spec = importlib.util.spec_from_file_location("logos_job_where_test", PLUGIN)
jw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(jw)

ROOM, PERSON, THREAD = "!room:example.org", "@sam:example.org", "$thread1"


@pytest.fixture
def world(monkeypatch):
    """One agent with one person; jobs kept in a dict; targets resolved as hermes does for origin and matrix."""
    w = {"jobs": {}, "at": ("matrix", ROOM, None, PERSON), "saved": []}

    def targets(job):
        origin = job.get("origin")
        if job["deliver"] == "origin" and origin:
            return [{"platform": origin["platform"], "chat_id": origin["chat_id"], "thread_id": origin.get("thread_id")}]
        if job["deliver"] in ("origin", "matrix"):
            return [{"platform": "matrix", "chat_id": ROOM, "thread_id": None}]      # the home room
        return []

    def save_origin(job_id, origin):
        w["jobs"][job_id]["origin"] = origin
        w["saved"].append((job_id, origin))

    monkeypatch.setattr(jw, "session", lambda: w["at"])
    monkeypatch.setattr(jw, "stored_job", lambda job_id: w["jobs"].get(job_id))
    monkeypatch.setattr(jw, "save_origin", save_origin)
    monkeypatch.setattr(jw, "targets", targets)
    monkeypatch.setattr(jw, "home_room", lambda: ROOM)
    monkeypatch.setattr(jw, "people", lambda: [PERSON])
    monkeypatch.setattr(jw, "first_words", lambda chat, thread: "Daily questions" if thread == THREAD else "")
    return w


def job(w, job_id="j1", deliver="origin", origin=None):
    w["jobs"][job_id] = {"id": job_id, "name": "daily-question", "deliver": deliver, "origin": origin}
    return w["jobs"][job_id]


def shown(job_id="j1", deliver="origin"):
    return {"job_id": job_id, "name": "daily-question", "deliver": deliver}


def run(args, data):
    out = jw.transform(tool_name="cronjob_manage", args=args, result=json.dumps(data))
    return json.loads(out) if out is not None else None


def test_the_list_says_where_each_job_speaks(world):
    job(world, "j1", "origin")                                       # no origin: hermes falls back to the home room
    job(world, "j2", "local")
    job(world, "j3", "origin", {"platform": "matrix", "chat_id": ROOM, "thread_id": THREAD})
    out = run({"action": "list"}, {"success": True, "jobs": [shown("j1"), shown("j2", "local"), shown("j3")]})
    said = [j["delivers_to"] for j in out["jobs"]]
    assert said[0] == "the main chat with your person (this conversation)"
    assert said[1].startswith("nowhere")
    assert said[2] == 'another conversation in your person\'s chat, not this one and not the main chat; it began: "Daily questions"'
    assert world["saved"] == []                                      # looking changes nothing


def test_origin_set_from_a_conversation_makes_the_job_speak_there(world):
    """The case of 2 Dec: deliver changed to origin inside a conversation, and the question kept going to the main chat."""
    world["at"] = ("matrix", ROOM, THREAD, PERSON)
    job(world, "j1", "origin", {"platform": "matrix", "chat_id": ROOM, "thread_id": None, "chat_type": "dm"})
    out = run({"action": "update", "job_id": "j1", "deliver": "origin"}, {"success": True, "job": shown()})
    assert world["jobs"]["j1"]["origin"] == {"platform": "matrix", "chat_id": ROOM, "chat_name": ROOM, "thread_id": THREAD,
                                             "user_id": PERSON, "scope_id": None, "chat_type": "dm"}
    assert out["job"]["delivers_to"] == "this conversation (not the main chat)"


def test_origin_set_from_the_main_chat_brings_it_back(world):
    job(world, "j1", "origin", {"platform": "matrix", "chat_id": ROOM, "thread_id": THREAD, "chat_type": "dm"})
    out = run({"action": "update", "job_id": "j1", "deliver": "origin"}, {"success": True, "job": shown()})
    assert world["jobs"]["j1"]["origin"]["thread_id"] is None
    assert out["job"]["delivers_to"] == "the main chat with your person (this conversation)"


def test_other_updates_leave_the_origin_alone(world):
    world["at"] = ("matrix", ROOM, THREAD, PERSON)
    job(world, "j1", "origin", {"platform": "matrix", "chat_id": ROOM, "thread_id": None, "chat_type": "dm"})
    out = run({"action": "update", "job_id": "j1", "prompt": "new words"}, {"success": True, "job": shown()})
    assert world["saved"] == []
    assert out["job"]["delivers_to"] == "the main chat with your person"
    run({"action": "update", "job_id": "j1", "deliver": "matrix"}, {"success": True, "job": shown(deliver="matrix")})
    assert world["saved"] == []


def test_the_same_origin_is_not_written_again(world):
    job(world, "j1", "origin", {"platform": "matrix", "chat_id": ROOM, "thread_id": None, "chat_type": "dm"})
    run({"action": "update", "job_id": "j1", "deliver": "origin"}, {"success": True, "job": shown()})
    assert world["saved"] == []


def test_a_job_run_or_a_call_outside_a_chat_sets_no_origin(world):
    job(world, "j1", "origin")
    for at in (("", "", None, ""), ("local", "terminal-1", None, "someone")):      # a job's run; a terminal session
        world["at"] = at
        out = run({"action": "update", "job_id": "j1", "deliver": "origin"}, {"success": True, "job": shown()})
        assert world["saved"] == []
    assert out["job"]["delivers_to"] == "the main chat with your person"


def test_a_job_with_nowhere_to_send_says_so(world, monkeypatch):
    monkeypatch.setattr(jw, "targets", lambda job: [])
    job(world, "j1", "origin")
    out = run({"action": "list"}, {"success": True, "jobs": [shown()]})
    assert out["jobs"][0]["delivers_to"].startswith("not known")


def test_a_group_agent_says_the_group_chat(world, monkeypatch):
    monkeypatch.setattr(jw, "people", lambda: [PERSON, "@kim:example.org"])
    job(world, "j1", "matrix")
    out = run({"action": "list"}, {"success": True, "jobs": [shown(deliver="matrix")]})
    assert out["jobs"][0]["delivers_to"] == "the group chat (this conversation)"


def test_other_tools_failures_and_broken_results_pass_unchanged(world):
    job(world, "j1")
    assert jw.transform(tool_name="read_file", args={}, result=json.dumps({"success": True, "job": shown()})) is None
    assert jw.transform(tool_name="cronjob_manage", args={"action": "list"}, result="not json") is None
    assert run({"action": "update", "job_id": "j1", "deliver": "origin"}, {"success": False, "error": "no"}) is None
    assert world["saved"] == []
    assert run({"action": "list"}, {"success": True, "jobs": [shown("gone")]}) is None


def test_an_error_inside_never_breaks_the_tool(world, monkeypatch):
    def boom(job_id):
        raise RuntimeError("store unreadable")
    monkeypatch.setattr(jw, "stored_job", boom)
    assert jw.transform(tool_name="cronjob_manage", args={"action": "list"},
                        result=json.dumps({"success": True, "jobs": [shown()]})) is None


class Prepared:
    def __init__(self, thread_id, flat, job=None):
        self.thread_id, self.in_channel_surface, self.job = thread_id, flat, job or {"id": "j1"}


def test_a_job_set_to_a_conversation_is_not_flattened_into_the_main_chat():
    """hermes posts flat for Logos and dropped the thread of every origin, also one chosen on purpose."""
    t = jw.keep_conversation(Prepared(None, True), {"platform": "matrix", "chat_id": ROOM, "thread_id": THREAD})
    assert (t.thread_id, t.in_channel_surface) == (THREAD, False)


def test_a_job_with_no_conversation_stays_flat_and_an_unservable_target_stays_none():
    t = jw.keep_conversation(Prepared(None, True), {"platform": "matrix", "chat_id": ROOM, "thread_id": None})
    assert (t.thread_id, t.in_channel_surface) == (None, True)
    assert jw.keep_conversation(None, {"thread_id": THREAD}) is None
    kept = jw.keep_conversation(Prepared(THREAD, False), {"thread_id": THREAD})      # hermes kept it itself
    assert (kept.thread_id, kept.in_channel_surface) == (THREAD, False)


def test_how_a_conversation_began_is_one_short_line():
    assert jw.shorten("Daily\n questions") == "Daily questions"
    assert jw.shorten("[Cron delivery: daily-question]\nWhat is a place you would go back to?") == "What is a place you would go back to?"
    assert jw.shorten("x" * 200) == "x" * 60 + "…"


def test_a_list_says_that_nothing_was_changed_and_an_update_does_not(world):
    job(world, "j1", "origin")
    listed = run({"action": "list"}, {"success": True, "jobs": [shown("j1")]})
    assert listed["changed"].startswith("nothing") and list(listed)[0] == "changed"
    updated = run({"action": "update", "job_id": "j1", "deliver": "origin"}, {"success": True, "job": shown("j1")})
    assert "changed" not in updated


# ── a conversation of its own, and Logos's jobs keep speaking (9 Dec) ───────────────────────────────────────────

def test_the_plugin_knows_the_jobs_logos_makes():
    from gateway import agent_runtime
    assert set(jw.LOGOS_JOBS) == set(agent_runtime.MANAGED_JOBS)
    assert agent_runtime.LOGOS_JOB_MARK.startswith(jw.LOGOS_JOB_MARK)


def test_a_logos_job_that_speaks_cannot_be_sent_to_a_file(world):
    """The case: asked for "a different chat thread", the agent set mail-calendar's deliver to local."""
    world["jobs"]["m"] = {"id": "m", "name": "mail-calendar", "deliver": "matrix", "prompt": "[Logos job: …] Mail check."}
    no = jw.guard("cronjob_manage", {"action": "update", "job_id": "m", "deliver": "local"})
    assert no["action"] == "block" and "job_conversation" in no["message"]
    assert jw.guard("cronjob_manage", {"action": "update", "job_id": "m", "deliver": "telegram:123"})["action"] == "block"
    for fine in ({"action": "update", "job_id": "m", "deliver": "origin"}, {"action": "update", "job_id": "m", "deliver": "matrix"},
                 {"action": "update", "job_id": "m", "schedule": "0 8 * * *"}, {"action": "list"}):
        assert jw.guard("cronjob_manage", fine) is None
    # A job the agent made for its person is theirs to move, and a Logos job that says nothing stays as it is.
    world["jobs"]["d"] = {"id": "d", "name": "daily-question", "deliver": "origin", "prompt": "Daily question."}
    world["jobs"]["p"] = {"id": "p", "name": "plan-kinds", "deliver": "local", "prompt": ""}
    assert jw.guard("cronjob_manage", {"action": "update", "job_id": "d", "deliver": "local"}) is None
    assert jw.guard("cronjob_manage", {"action": "update", "job_id": "p", "deliver": "local"}) is None
    assert jw.guard("read_file", {"action": "update", "job_id": "m", "deliver": "local"}) is None


def test_job_conversation_makes_a_conversation_and_the_job_speaks_there(world, monkeypatch):
    world["jobs"]["m"] = {"id": "m", "name": "mail-calendar", "deliver": "matrix", "prompt": "[Logos job: …]", "origin": None}
    began, placed = [], []
    monkeypatch.setattr(jw, "begin_conversation", lambda room, title, first: began.append((room, title, first)) or "$new")
    monkeypatch.setattr(jw, "save_place", lambda job_id, origin: placed.append((job_id, origin)))
    out = json.loads(jw.make_conversation({"job_id": "m", "title": "  Email   notifications "}))
    assert out["done"] is True and '"Email notifications"' in out["tell"]
    assert began == [(ROOM, "Email notifications", 'Messages from the job "mail-calendar" arrive here from now on.')]
    assert placed == [("m", {"platform": "matrix", "chat_id": ROOM, "chat_name": ROOM, "thread_id": "$new", "user_id": PERSON,
                             "scope_id": None, "chat_type": "dm"})]


def test_job_conversation_changes_nothing_when_it_cannot(world, monkeypatch):
    world["jobs"]["m"] = {"id": "m", "name": "mail-calendar", "deliver": "matrix", "prompt": "", "origin": None}
    world["jobs"]["p"] = {"id": "p", "name": "plan-kinds", "deliver": "local", "prompt": ""}
    placed = []
    monkeypatch.setattr(jw, "save_place", lambda job_id, origin: placed.append(job_id))
    monkeypatch.setattr(jw, "begin_conversation", lambda *a: (_ for _ in ()).throw(RuntimeError("the chat is not connected")))
    for args in ({"job_id": "nope", "title": "Email"}, {"job_id": "m", "title": " "}, {"job_id": "p", "title": "Plans"},
                 {"job_id": "m", "title": "Email"}):
        out = json.loads(jw.make_conversation(args))
        assert out["done"] is False and out["tell"]
    world["at"] = ("", "", None, "")                                  # a job's own run, or a terminal: not a chat
    monkeypatch.setattr(jw, "begin_conversation", lambda *a: "$new")
    assert json.loads(jw.make_conversation({"job_id": "m", "title": "Email"}))["done"] is False
    assert placed == []
