"""One list of the work that waits for the AI computer (gateway/waiting_work.py; 8 Dec, step 1 of the one queue)."""
import asyncio
import datetime as dt
import json
import subprocess
import sys
import time

import pytest

from gateway import waiting_work as ww


def _noon_today() -> dt.datetime:
    return dt.datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)


def _raw(now: float) -> dict:
    failed = dt.datetime.fromtimestamp(now - 1800).astimezone().isoformat()
    return {"waiting": [["matrix", now - 600], ["telegram", now - 3000], ["whatever-else", now - 60]],
            "jobs": {"a1": {"name": "weekly-digest", "no_agent": False, "last_status": "error", "failed_at": failed, "failed_off": True},
                     "b2": {"name": "morning-briefing", "no_agent": False, "last_status": "error", "failed_at": failed, "failed_off": True},
                     "c3": {"name": "daily-question", "no_agent": False, "last_status": "error", "failed_at": failed, "failed_off": True}},
            "rerun": [f"c3 {failed}"]}


def test_an_agents_waiting_messages_and_jobs_become_rows_without_a_word_of_them():
    now = _noon_today().timestamp()
    rows = ww.ordered(ww.items("Gary's agent", _raw(now), now))
    assert [r["kind"] for r in rows] == ["message", "message", "message", "job"]          # messages first, as the queue serves them
    assert [r["what"] for r in rows] == ["a message in Telegram", "a message in Matrix", "a message", "weekly-digest"]   # oldest first; a place it does not know is only "a message"
    assert all(set(r) == {"agent", "kind", "what", "since", "next", "gives_up", "why"} and r["why"] == "off" for r in rows)
    m = rows[1]
    assert m["agent"] == "Gary's agent" and m["since"] == now - 600 and m["next"] == "when the AI computer is back"
    assert m["gives_up"] == m["since"] + 12 * 3600                                         # the 12-hour rule
    job = rows[-1]
    assert job["next"] == "when the AI computer is back, today" and job["since"] == pytest.approx(now - 1800)
    midnight = (_noon_today().replace(hour=0) + dt.timedelta(days=1)).timestamp()
    assert job["gives_up"] == midnight
    # not the morning briefing (never queued), nor a job that was run again already
    assert "morning-briefing" not in json.dumps(rows) and "daily-question" not in json.dumps(rows)


def test_a_message_past_twelve_hours_says_it_gets_a_note_and_the_tidy_only_before_nine():
    now = _noon_today().timestamp()
    old = ww.items("A", {"waiting": [["matrix", now - 13 * 3600]], "jobs": {}}, now)[0]
    assert old["next"].startswith("a note instead of an answer") and old["gives_up"] < now
    early = _noon_today().replace(hour=7)
    failed = (early - dt.timedelta(hours=4)).isoformat()
    raw = {"waiting": [], "jobs": {"t": {"name": "consolidate", "no_agent": False, "last_status": "error", "failed_at": failed, "failed_off": True}}, "rerun": []}
    tidy = ww.items("A", raw, early.timestamp())[0]
    assert tidy["next"].endswith("before 09:00") and tidy["gives_up"] == early.replace(hour=9).timestamp()
    assert ww.items("A", raw, _noon_today().timestamp()) == []                             # after 09:00 it no longer waits


def test_garbled_answers_and_rows_give_nothing_and_never_raise():
    for bad in (None, "", "not json", "[]", '{"waiting": 3, "jobs": {}}', '{"waiting": []}'):
        assert ww.parse(bad) is None
    now = time.time()
    raw = {"waiting": [["matrix"], "x", ["matrix", "soon"], ["matrix", 0]], "jobs": {"z": "nope", "y": {"name": "n", "failed_at": "not a time", "failed_off": True}}, "rerun": [3]}
    assert ww.items("A", raw, now) == []


def test_the_reader_lets_out_platforms_times_and_job_names_only(tmp_path):
    # The reader as it runs in the helper container, on a home like an agent's.
    home = tmp_path / "data"
    (home / "cron").mkdir(parents=True)
    (home / "waitlist.json").write_text(json.dumps({"20261208_SECRET_session_id": {"platform": "matrix", "since": 1234.5, "text": "SECRET words"}}))
    (home / "cron" / "jobs.json").write_text(json.dumps({"jobs": [
        {"id": "a1", "name": "weekly-digest", "prompt": "SECRET prompt", "last_status": "error",
         "last_failure": {"at": "2026-12-08T10:00:00+00:00", "detail": "503 model_server_off SECRET detail"}},
        {"id": "ok", "name": "fine", "last_status": "ok", "last_failure": None},
        {"id": "other", "name": "broke", "last_failure": {"at": "2026-12-08T10:00:00+00:00", "detail": "something else"}}]}))
    (home / ".rerun_after_outage").write_text("x1 2026-12-07T10:00:00+00:00\n")
    out = subprocess.run([sys.executable, "-c", ww.READER.replace('H = "/opt/data"', f"H = {str(home)!r}")], capture_output=True, text=True).stdout
    assert "SECRET" not in out and "session" not in out
    got = ww.parse(out)
    assert got["waiting"] == [["matrix", 1234.5, "off"]] and list(got["jobs"]) == ["a1"] and got["jobs"]["a1"]["name"] == "weekly-digest"
    assert got["jobs"]["a1"]["failed_off"] is True and got["jobs"]["a1"]["failed_why"] == "off"
    assert got["rerun"] == ["x1 2026-12-07T10:00:00+00:00"]
    # no files at all: an empty answer, not an error
    empty = subprocess.run([sys.executable, "-c", ww.READER.replace('H = "/opt/data"', f"H = {str(tmp_path / 'none')!r}")], capture_output=True, text=True).stdout
    assert ww.parse(empty) == {"waiting": [], "jobs": {}, "rerun": []}


class _Run:
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def run(self, argv, **k):
        self.calls.append(argv)
        class P: returncode = 0; stdout = ""
        p = P()
        if argv[:3] == ["docker", "volume", "inspect"]:
            p.returncode = 0 if argv[3].removeprefix("logos-home-") in self.answers else 1
            return p
        vol = next(a for a in argv if a.startswith("logos-home-")).split(":")[0].removeprefix("logos-home-")
        ans = self.answers[vol]
        if ans is None:
            p.returncode = 1
        else:
            p.stdout = ans
        return p


class _Runtime:
    def __init__(self, answers, names=None):
        self.runner, self._names = _Run(answers), names or {}

    def defined(self):
        return ["gary", "household", "ghost", "broken"]

    def load(self, name):
        return {"display_name": self._names.get(name, name)}


def test_every_agent_is_read_read_only_and_one_that_cannot_be_read_gives_nothing():
    now = _noon_today().timestamp()
    rt = _Runtime({"gary": json.dumps({"waiting": [["matrix", now - 100]], "jobs": {}, "rerun": []}),
                   "household": json.dumps({"waiting": [["matrix", now - 900]], "jobs": {}, "rerun": []}),
                   "broken": "garbage"}, {"gary": "Gary's agent", "household": "Household"})
    rows = ww.waiting(rt, now)
    assert [(r["agent"], r["since"]) for r in rows] == [("Household", now - 900), ("Gary's agent", now - 100)]
    runs = [c for c in rt.runner.calls if c[:2] == ["docker", "run"]]
    assert len(runs) == 3 and all("--network" in c and c[c.index("--network") + 1] == "none" and any(a.endswith(":/opt/data:ro") for a in c) for c in runs)


def test_who_may_not_see_names_gets_counts_only_and_at_most_fifty_rows_are_sent():
    rows = [{"agent": "Household", "kind": "message", "what": "a message in Matrix", "since": float(i), "next": "n", "gives_up": 1.0} for i in range(55)]
    rows.append({"agent": "Gary's agent", "kind": "job", "what": "weekly-digest", "since": 1.0, "next": "n", "gives_up": 2.0})
    full = ww.view(rows, True)
    assert full["parked_n"] == 56 and len(full["parked"]) == 50 and full["parked_more"] == 6 and full["parked_kinds"] == {"message": 55, "job": 1, "noticeboard": 0}
    plain = ww.view(rows, False)
    assert plain["parked"] == [] and plain["parked_n"] == 56 and plain["parked_kinds"] == {"message": 55, "job": 1, "noticeboard": 0}
    assert "Household" not in json.dumps(plain) and "weekly-digest" not in json.dumps(plain)
    assert ww.view([], True) == {"parked_n": 0, "parked_kinds": {"message": 0, "job": 0, "noticeboard": 0}, "parked": [], "parked_more": 0}


def test_the_old_read_is_kept_and_done_again_only_every_five_minutes():
    # Since 9 Dec the agents tell Logos themselves (tests/unit/test_parked_work.py); this read is only for an agent
    # that never reported, and rare.
    ww.forget()
    now = _noon_today().timestamp()
    assert ww.stale(now) and ww.cached() == []
    rt = _Runtime({"gary": json.dumps({"waiting": [["matrix", now]], "jobs": {}, "rerun": []})})
    assert len(ww.refresh(rt, now)) == 1 and "_name" not in ww.cached()[0]
    assert not ww.stale(now + 60) and not ww.stale(now + 60, off=True) and ww.stale(now + ww.FALLBACK_SECONDS)
    ww.forget()


def test_the_queues_answer_carries_the_list_for_admins_and_counts_for_others(monkeypatch):
    from gateway import dashboard_api as d, model_server, model_gateway
    ww.forget()
    now = time.time()
    rt = _Runtime({"gary": json.dumps({"waiting": [["matrix", now - 50]], "jobs": {}, "rerun": []})}, {"gary": "Gary's agent"})
    rt.runner.http = lambda *a, **k: b"{}"
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: rt)
    monkeypatch.setattr(model_gateway.ModelGateway, "bind_address", lambda self: "127.0.0.1")
    monkeypatch.setattr(model_server, "queue_now", lambda http, url, names=False, stop=False: {"off": True, "running": [], "waiting": [], "recent": [], "names": names, "can_stop": stop})

    class Req:
        app = {}

    async def go():
        first = await d.model_queue(Req, True)
        assert first["known"] and first["parked_n"] == 0                  # answered at once from what is kept; the read goes on behind
        await ww.reading["task"]
        admin = await d.model_queue(Req, True)
        plain = await d.model_queue(Req, False)
        return admin, plain
    admin, plain = asyncio.run(go())
    assert admin["parked_n"] == 1 and admin["parked"][0]["agent"] == "Gary's agent" and admin["parked"][0]["what"] == "a message in Matrix"
    assert plain["parked_n"] == 1 and plain["parked"] == [] and "Gary" not in json.dumps(plain)
    ww.forget()
