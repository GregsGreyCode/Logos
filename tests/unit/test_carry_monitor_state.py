"""infra/agent-jobs/carry_monitor_state.py: monitor jobs keep what they saw when re-created."""
import importlib.util
import json
import sys
import types
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "infra" / "agent-jobs" / "carry_monitor_state.py"
STATE = {"last_output_hash": "abc", "last_changed_at": "2026-11-19T09:00:00+00:00"}


def load(home, monkeypatch, store):
    monkeypatch.setenv("HERMES_HOME", str(home))
    fake = types.ModuleType("cron.jobs")

    def update_job(job_id, updates):
        for job in store["jobs"]:
            if job["id"] == job_id:
                job.update(updates)
        (home / "cron" / "jobs.json").write_text(json.dumps(store))
    fake.update_job = update_job
    monkeypatch.setitem(sys.modules, "cron", types.ModuleType("cron"))
    monkeypatch.setitem(sys.modules, "cron.jobs", fake)
    spec = importlib.util.spec_from_file_location("carry", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_save_then_restore_gives_new_jobs_the_old_state(tmp_path, monkeypatch, capsys):
    (tmp_path / "cron" / "output" / "old1").mkdir(parents=True)
    (tmp_path / "cron" / "output" / "old1" / "monitor_last_output.txt").write_text("latest message 1")
    store = {"jobs": [{"id": "old1", "name": "noticeboard-check", "monitor_state": STATE},
                      {"id": "old2", "name": "weekly-digest", "monitor_state": None}]}
    (tmp_path / "cron" / "jobs.json").write_text(json.dumps(store))
    mod = load(tmp_path, monkeypatch, store)
    mod.save()
    assert "noticeboard-check" in capsys.readouterr().out

    # `up` removes the jobs and creates new ones, with no state
    store["jobs"] = [{"id": "new1", "name": "noticeboard-check", "monitor_state": None},
                     {"id": "new2", "name": "weekly-digest", "monitor_state": None}]
    (tmp_path / "cron" / "jobs.json").write_text(json.dumps(store))
    mod.restore()
    assert store["jobs"][0]["monitor_state"] == STATE and store["jobs"][1]["monitor_state"] is None
    assert (tmp_path / "cron" / "output" / "new1" / "monitor_last_output.txt").read_text() == "latest message 1"
    assert not (tmp_path / "cron" / ".monitor_carry.json").exists()
    mod.restore()                                   # nothing carried: nothing to do


ROOM, PERSON = "!room:home.example", "@alex:home.example"


def origins(tmp_path, monkeypatch, env, jobs):
    (tmp_path / "cron").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".env").write_text(env)
    store = {"jobs": jobs}
    (tmp_path / "cron" / "jobs.json").write_text(json.dumps(store))
    for key in ("MATRIX_HOME_ROOM", "MATRIX_ALLOWED_USERS"):
        monkeypatch.delenv(key, raising=False)
    load(tmp_path, monkeypatch, store).origin()
    return {j["name"]: j.get("origin") for j in json.loads((tmp_path / "cron" / "jobs.json").read_text())["jobs"]}


def test_jobs_that_speak_in_the_persons_chat_get_it_as_their_origin(tmp_path, monkeypatch, capsys):
    """4 Dec: what a Logos job sent reached the chat, but hermes could not tell whose conversation it joined (no
    origin), so the agent had no record of it. A direct chat's origin: the room, the one person, and "dm"."""
    got = origins(tmp_path, monkeypatch, f"MATRIX_HOME_ROOM={ROOM}\nMATRIX_ALLOWED_USERS={PERSON}\n", [
        {"id": "a", "name": "mail-calendar", "deliver": "matrix", "origin": None},
        {"id": "b", "name": "brain-commit", "deliver": "local", "origin": None},
        {"id": "c", "name": "daily-question", "deliver": "origin",
         "origin": {"platform": "matrix", "chat_id": ROOM, "thread_id": None, "user_id": PERSON}},
        {"id": "d", "name": "elsewhere", "deliver": "origin",
         "origin": {"platform": "matrix", "chat_id": "!other:home.example", "user_id": PERSON}},
        {"id": "e", "name": "in-a-thread", "deliver": "origin",
         "origin": {"platform": "matrix", "chat_id": ROOM, "thread_id": "$t", "user_id": PERSON}},
        {"id": "f", "name": "changed-to-origin", "deliver": "origin", "origin": None}])
    assert got["changed-to-origin"] == got["mail-calendar"]          # hermes sends it to the home room too (5 Dec)
    assert got["mail-calendar"] == {"platform": "matrix", "chat_id": ROOM, "chat_name": ROOM, "chat_type": "dm",
                                    "thread_id": None, "user_id": PERSON, "scope_id": None}
    assert got["brain-commit"] is None                                  # says nothing in the chat: left alone
    assert got["daily-question"]["chat_type"] == "dm" and got["daily-question"]["user_id"] == PERSON   # made in the chat
    assert "chat_type" not in got["elsewhere"] and "chat_type" not in got["in-a-thread"]              # not this chat
    assert "daily-question, mail-calendar" in capsys.readouterr().out


def test_a_room_with_several_people_or_no_home_room_is_left_alone(tmp_path, monkeypatch, capsys):
    job = [{"id": "a", "name": "changes-daily", "deliver": "matrix", "origin": None}]
    several = f"MATRIX_HOME_ROOM={ROOM}\nMATRIX_ALLOWED_USERS={PERSON},@sam:home.example\n"
    assert origins(tmp_path, monkeypatch, several, job)["changes-daily"] is None
    assert origins(tmp_path, monkeypatch, f"MATRIX_ALLOWED_USERS={PERSON}\n", job)["changes-daily"] is None
    assert "left as they are" in capsys.readouterr().out
