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


def test_each_jobs_last_run_is_kept_by_name_and_never_put_back_into_hermes(tmp_path, monkeypatch):
    (tmp_path / "cron").mkdir(parents=True)
    store = {"jobs": [{"id": "old1", "name": "weekly-digest", "last_run_at": "2026-12-06T18:40:05+00:00", "last_status": "ok"},
                      {"id": "old2", "name": "noticeboard-check", "last_run_at": None},
                      {"id": "old3", "name": "", "last_run_at": "2026-12-06T10:00:00+00:00"}]}
    (tmp_path / "cron" / "jobs.json").write_text(json.dumps(store))
    mod = load(tmp_path, monkeypatch, store)
    mod.save()
    kept = json.loads((tmp_path / "cron" / ".last_runs.json").read_text())
    assert kept == {"weekly-digest": {"last_run_at": "2026-12-06T18:40:05+00:00", "last_status": "ok"}}
    # created again: no last run of its own; the kept one stays, and an older one never replaces it
    store["jobs"] = [{"id": "new1", "name": "weekly-digest", "last_run_at": None, "last_status": None}]
    (tmp_path / "cron" / "jobs.json").write_text(json.dumps(store))
    mod.remember(); mod.restore()
    assert json.loads((tmp_path / "cron" / ".last_runs.json").read_text())["weekly-digest"]["last_run_at"].startswith("2026-12-06T18:40")
    assert store["jobs"][0]["last_run_at"] is None                    # hermes schedules from its own: untouched
    store["jobs"][0].update(last_run_at="2026-12-13T18:40:02+00:00", last_status="error")
    (tmp_path / "cron" / "jobs.json").write_text(json.dumps(store))
    mod.remember()
    assert json.loads((tmp_path / "cron" / ".last_runs.json").read_text())["weekly-digest"] == {
        "last_run_at": "2026-12-13T18:40:02+00:00", "last_status": "error"}


def test_the_routines_page_fills_a_new_jobs_last_run_from_the_kept_one():
    from gateway import routines_api as api
    listing = ("\n  e7ef1e78d76b [active]\n    Name:      weekly-digest\n    Schedule:  40 18 * * 0\n"
               "\n  5b621202444f [active]\n    Name:      daily-question\n    Schedule:  every day at 10am\n"
               "    Last run:  2026-12-07T10:06:09+00:00  ok\n")
    kept = '{"weekly-digest": {"last_run_at": "2026-12-06T18:40:05+00:00", "last_status": "ok"}, "daily-question": {"last_run_at": "2026-12-01T10:00:00+00:00", "last_status": "error"}}'
    runtime = types.SimpleNamespace(sbx=lambda name, script, input=None: kept if script.startswith("cat ") else listing)
    jobs = {j["name"]: j for j in api._jobs(runtime, "bere")}
    assert jobs["weekly-digest"]["last_run"] == "2026-12-06T18:40:05+00:00" and jobs["weekly-digest"]["last_ok"] is True
    assert jobs["daily-question"]["last_run"].startswith("2026-12-07T10:06") and jobs["daily-question"]["last_ok"] is True   # its own wins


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


def test_a_job_put_in_a_conversation_of_its_own_is_put_back_after_up(tmp_path, monkeypatch, capsys):
    """9 Dec: `up` makes Logos's jobs again, flat in the main chat. A job its person had speak in a conversation
    of its own is remembered by name at `save` and put back by `origin`; one moved back to the main chat is not."""
    env = f"MATRIX_HOME_ROOM={ROOM}\nMATRIX_ALLOWED_USERS={PERSON}\n"
    there = {"platform": "matrix", "chat_id": ROOM, "thread_id": "$email", "user_id": PERSON, "chat_type": "dm"}
    (tmp_path / "cron").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".env").write_text(env)
    (tmp_path / "cron" / "jobs.json").write_text(json.dumps({"jobs": [
        {"id": "a", "name": "mail-calendar", "deliver": "origin", "origin": there},
        {"id": "b", "name": "weekly-digest", "deliver": "matrix", "origin": {**there, "thread_id": None}}]}))
    for key in ("MATRIX_HOME_ROOM", "MATRIX_ALLOWED_USERS"):
        monkeypatch.delenv(key, raising=False)
    store = {}
    load(tmp_path, monkeypatch, store).save()
    assert json.loads((tmp_path / "cron" / ".job_places.json").read_text()) == {"mail-calendar": {"chat_id": ROOM, "thread_id": "$email"}}
    # `up`: both made again, with new ids, speaking in the main chat. The digest is paused (not made).
    got = origins(tmp_path, monkeypatch, env, [{"id": "a2", "name": "mail-calendar", "deliver": "matrix", "origin": None},
                                               {"id": "c", "name": "plan-kinds", "deliver": "local", "origin": None}])
    assert got["mail-calendar"]["thread_id"] == "$email" and got["mail-calendar"]["chat_type"] == "dm"
    assert json.loads((tmp_path / "cron" / "jobs.json").read_text())["jobs"][0]["deliver"] == "origin"
    assert got["plan-kinds"] is None
    assert "mail-calendar (its own conversation)" in capsys.readouterr().out
    # Moved back to the main chat by its person: forgotten at the next save.
    (tmp_path / "cron" / "jobs.json").write_text(json.dumps({"jobs": [
        {"id": "a2", "name": "mail-calendar", "deliver": "origin", "origin": {**there, "thread_id": None}}]}))
    load(tmp_path, monkeypatch, store).save()
    assert json.loads((tmp_path / "cron" / ".job_places.json").read_text()) == {}


def test_a_new_agents_monitors_start_as_if_nothing_waited_so_the_first_look_asks_no_model(tmp_path, monkeypatch, capsys):
    import hashlib
    (tmp_path / "cron").mkdir(parents=True)
    store = {"jobs": [{"id": "n1", "name": "plan-kinds", "monitor_script": "plan_kinds_state.py", "monitor_state": None},
                      {"id": "n2", "name": "mail-calendar", "monitor_script": "/opt/data/scripts/mail_calendar_state.py", "monitor_state": None},
                      {"id": "n3", "name": "noticeboard-check", "monitor_script": "noticeboard_state.py", "monitor_state": None},
                      {"id": "n4", "name": "weekly-digest", "monitor_state": None}]}
    (tmp_path / "cron" / "jobs.json").write_text(json.dumps(store))
    mod = load(tmp_path, monkeypatch, store)
    mod.restore()                                   # nothing was carried: a new agent
    quiet = hashlib.sha256(b"nothing waiting").hexdigest()        # what hermes hashes: the script's line, stripped
    assert [j["monitor_state"]["last_output_hash"] if j["monitor_state"] else None for j in store["jobs"]] == [quiet, quiet, None, None]
    assert (tmp_path / "cron" / "output" / "n1" / "monitor_last_output.txt").read_text() == "nothing waiting"
    assert "starting quiet: mail-calendar, plan-kinds" in capsys.readouterr().out
    before = json.dumps(store)
    mod.restore()                                   # and again: what a job has seen is never overwritten
    assert json.dumps(store) == before
