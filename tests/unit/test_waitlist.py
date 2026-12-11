"""Story D2: the logos-waitlist plugin, the rerun-after-outage job and the household's model watch."""
import asyncio
import datetime
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load(path, name, monkeypatch=None, home=None):
    if monkeypatch is not None and home is not None:
        monkeypatch.setenv("HERMES_HOME", str(home))
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def wl(tmp_path, monkeypatch):
    (tmp_path / "logs").mkdir()
    return load(ROOT / "infra/agent-plugins/logos-waitlist/__init__.py", "logos_waitlist", monkeypatch, tmp_path)


OFF = "I can't answer right now: the AI computer is off ... model_server_off"


def test_model_off_is_final_for_the_turn_and_other_errors_are_left_alone(wl):
    got = wl._classify(status_code=503, error_code="model_server_off", error_message="x")
    assert got["retryable"] is False and got["reason"] == "overloaded"
    assert wl._classify(status_code=503, error_body={"error": {"code": "model_server_off"}})["retryable"] is False
    assert wl._classify(status_code=503, error_message="Service Unavailable") is None
    assert wl._classify(status_code=500, error_message="model_server_off") is None


def test_the_full_reply_until_the_group_was_told_then_one_short_line(wl, tmp_path):
    got = wl._classify(status_code=503, error_code="model_server_off")
    assert got["message"] == wl.OFF_REPLY and "AI computer is off" in got["message"]
    (tmp_path / ".model_watch").write_text('{"off_since": 1, "told": true}')     # model-watch posted it
    assert wl._classify(status_code=503, error_code="model_server_off")["message"] == wl.NOTED_REPLY
    (tmp_path / ".model_watch").write_text('{"off_since": null, "told": false}')
    assert wl._classify(status_code=503, error_code="model_server_off")["message"] == wl.OFF_REPLY
    (tmp_path / ".model_watch").write_text("not json")
    assert wl._classify(status_code=503, error_code="model_server_off")["message"] == wl.OFF_REPLY
    for text in (wl.OFF_REPLY, wl.NOTED_REPLY, wl.EXPIRED_NOTE):
        assert "LM Studio" not in text and "model" not in text.lower()


def test_noted_only_answers_a_message_that_reached_a_turn(wl, tmp_path):
    """The short "Noted" line comes only from a model call that failed. A group message that does not
    @mention the agent is dropped by hermes' Matrix gate (``_resolve_message_context`` returns None
    before ``handle_message``), so it never reaches a turn and gets no reply. The one hook that runs
    before a turn (pre_gateway_dispatch) only notes the gateway and never answers or skips a message."""
    hooks = {}

    class Ctx:
        def register_hook(self, name, fn):
            hooks[name] = fn

    wl.register(Ctx())
    assert set(hooks) == {"post_api_request", "pre_llm_call", "transform_api_error_classification",
                          "api_request_error", "pre_gateway_dispatch"}
    (tmp_path / ".model_watch").write_text('{"off_since": 1, "told": true}')
    assert asyncio.run(hooks["pre_gateway_dispatch"](event=object(), gateway=None)) is None
    assert wl.load() == {}                          # nothing waits without a failed model call


def test_only_chat_conversations_wait_and_only_once(wl):
    wl._on_error(session_id="s1", platform="matrix", status_code=503, error={"message": OFF})
    wl._on_error(session_id="s1", platform="matrix", status_code=503, error={"message": OFF})
    wl._on_error(session_id="s2", platform="cron", status_code=503, error={"message": OFF})
    wl._on_error(session_id="s3", platform="api_server", status_code=503, error={"message": OFF})
    wl._on_error(session_id="s4", platform="matrix", status_code=500, error={"message": "boom"})
    assert list(wl.load()) == ["s1"]


class Gateway:
    def __init__(self, origins):
        self.origins, self._running_agents = origins, {}

    def _gateway_session_origin_for_id(self, sid):
        return self.origins.get(sid)


def run(coro):
    return asyncio.run(coro)


def test_back_answers_oldest_first_one_at_a_time(wl):
    now = 1_000_000.0
    wl.save({"new": {"platform": "matrix", "since": now - 60},
             "old": {"platform": "matrix", "since": now - 600},
             "stale": {"platform": "matrix", "since": now - 13 * 3600},
             "gone": {"platform": "matrix", "since": now - 30}})
    gw = Gateway({"new": "room-new", "old": "room-old", "stale": "room-stale"})
    sent, notes, busy_checks = [], [], []

    async def retry(g, origin):
        sent.append(origin)
        g._running_agents = {"k": 1}          # the re-sent turn runs for a while

    async def note(g, origin, text):
        assert text == wl.EXPIRED_NOTE
        notes.append(origin)

    async def busy(g):
        busy_checks.append(len(sent))
        was, g._running_agents = bool(g._running_agents), {}
        return was

    async def no_sleep(_):
        return None

    done = run(wl.answer_waiting(gw, now, retry, note, busy, sleep=no_sleep))
    assert [sid for sid, _ in done] == ["stale", "old", "new", "gone"]
    assert dict(done) == {"stale": "too old", "old": "retried", "new": "retried", "gone": "gone"}
    assert sent == ["room-old", "room-new"] and notes == ["room-stale"]
    assert busy_checks[:2] == [1, 1]           # waited for the first answer before the second
    assert wl.load() == {}


def test_a_conversation_that_fails_again_during_its_answer_waits_again(wl):
    now = 2_000_000.0
    wl.save({"s1": {"platform": "matrix", "since": now - 60}})

    async def retry(g, origin):                # LM Studio closes again mid-answer
        wl._on_error(session_id="s1", platform="matrix", status_code=503, error={"message": OFF})

    async def nothing(*a):
        return False

    run(wl.answer_waiting(Gateway({"s1": "room"}), now, retry, nothing, nothing, sleep=nothing))
    assert list(wl.load()) == ["s1"]


def test_model_back_reads_the_guard(wl, monkeypatch):
    class R:
        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, *a):
            return self.body

    monkeypatch.setattr(wl.urllib.request, "urlopen", lambda url, timeout: R(b'{"model_server_off": false}'))
    assert wl.model_back("http://guard/guard/health") is True
    monkeypatch.setattr(wl.urllib.request, "urlopen", lambda url, timeout: R(b'{"model_server_off": true}'))
    assert wl.model_back("http://guard/guard/health") is False

    def down(url, timeout):
        raise OSError("no route")
    monkeypatch.setattr(wl.urllib.request, "urlopen", down)
    assert wl.model_back("http://guard/guard/health") is False


# ── rerun_after_outage.py ─────────────────────────────────────────────────────

def test_jobs_that_failed_for_the_outage_run_again_in_time():
    ra = load(ROOT / "infra/agent-jobs/rerun_after_outage.py", "rerun_after_outage")
    # In this machine's zone, as the job reads them (4 Dec: UTC here put the failure on another day in a zone far from UTC)
    at = datetime.datetime(2026, 11, 22, 3, 0, 5).astimezone().isoformat()
    failed = {"last_status": "error", "last_failure": {"at": at, "detail": "RuntimeError: ... model_server_off"}}
    jobs = [{"id": "c1", "name": "consolidate", **failed}, {"id": "d1", "name": "weekly-digest", **failed},
            {"id": "b1", "name": "morning-briefing", **failed},
            {"id": "c2", "name": "consolidate", "last_status": "error",
             "last_failure": {"at": at, "detail": "Context size has been exceeded"}},
            {"id": "c3", "name": "consolidate", "last_status": "ok", "last_failure": failed["last_failure"]}]
    morning = datetime.datetime(2026, 11, 22, 7, 30).astimezone()
    jobs += [{"id": "q1", "name": "daily-question", **failed},                       # any routine is queued (30 Nov)
             {"id": "n1", "name": "noticeboard-check", **failed},                     # retries by itself
             {"id": "s1", "name": "brain-commit", "no_agent": True, **failed}]        # never needs the model
    assert [i for i, _ in ra.due(jobs, morning, set())] == ["c1", "d1", "q1"]
    assert [i for i, _ in ra.due(jobs, morning.replace(hour=10), set())] == ["d1", "q1"]     # too late to tidy
    assert ra.due(jobs, morning + datetime.timedelta(days=1), set()) == []              # another day
    done = {k for _, k in ra.due(jobs, morning, set())}
    assert ra.due(jobs, morning, done) == []                                            # only once


# ── model_watch.py (household) ────────────────────────────────────────────────

def test_the_group_chat_hears_about_long_outages_only():
    mw = load(ROOT / "infra/agent-jobs/model_watch.py", "model_watch")
    state, said = {}, []
    for t, off in [(0, True), (60, True), (100, False), (200, True), (300, True), (330, True), (400, True),
                   (500, False), (560, False)]:
        message, state = mw.step(off, t, state)
        if message:
            said.append((t, message))
    assert [t for t, _ in said] == [330, 500]          # a 100-second blip said nothing
    assert said[0][1] == mw.OFFLINE and said[1][1] == mw.BACK


def test_a_turn_failed_because_the_model_is_off_shows_one_plain_line(wl, monkeypatch):
    import sys, types

    class GatewayTurnPersistenceMixin:
        def _hmwa_add_failed_turn_notice(self, response, notice):
            return f"{response}\n\n{notice}" if response else notice

    fake = types.ModuleType("gateway.run_turn_persistence")
    fake.GatewayTurnPersistenceMixin = GatewayTurnPersistenceMixin
    monkeypatch.setitem(sys.modules, "gateway.run_turn_persistence", fake)
    assert wl.patch_failed_turn_notice() is True and wl.patch_failed_turn_notice() is True
    hermes_copy = ("The provider is overloaded — it looks temporarily unavailable. Send /retry in a minute. "
                   "To avoid this in future, add a backup provider with `hermes fallback add`.\n\nProvider said: "
                   "HTTP 503: I can't answer right now: the AI computer is off. I'll reply here as soon as it's back on.")
    notice = "Your request was not processed. Send it again if you still want me to carry it out."
    runner = GatewayTurnPersistenceMixin()
    assert runner._hmwa_add_failed_turn_notice(hermes_copy, notice) == wl.OFF_REPLY
    other = "The provider refused the request (400).\n\nProvider said: bad request"
    assert runner._hmwa_add_failed_turn_notice(other, notice) == f"{other}\n\n{notice}"   # anything else unchanged
    assert wl.off_failure("Provider said: HTTP 503: model_server_off") and not wl.off_failure("timeout")


def test_a_job_stopped_by_the_outage_says_it_is_queued(wl, monkeypatch):
    # 30 Nov: not hermes's "overloaded ... add a backup provider ... hermes cron run" notice
    import sys, types
    fake = types.ModuleType("cron.scheduler")
    fake._summarize_cron_failure_for_delivery = lambda job, error: f"⚠️ Cron '{job['name']}' failed: overloaded"
    monkeypatch.setitem(sys.modules, "cron", types.ModuleType("cron"))
    monkeypatch.setitem(sys.modules, "cron.scheduler", fake)
    assert wl.patch_cron_failure_notice() is True and wl.patch_cron_failure_notice() is True
    off = "RuntimeError: HTTP 503: I can't answer right now: the AI computer is off. I'll reply here as soon as it's back on."
    say = fake._summarize_cron_failure_for_delivery
    line = say({"name": "daily-question"}, off)
    assert "queued" in line and "back on" in line and "hermes" not in line and "backup" not in line
    assert "next scheduled time" in say({"name": "morning-briefing"}, off)
    assert "09:00" in say({"name": "consolidate"}, off)
    assert say({"name": "daily-question"}, "RuntimeError: HTTP 400: bad request").startswith("⚠️")    # anything else unchanged
    assert say({"name": "x", "no_agent": True}, off).startswith("⚠️")
    ra = load(ROOT / "infra/agent-jobs/rerun_after_outage.py", "rerun_after_outage")
    assert ra.NOT_QUEUED == wl.NOT_QUEUED and set(ra.UNTIL) == {"consolidate"}       # the line follows what is rerun


def test_the_turn_after_a_failed_one_is_told_why(wl):
    wl.FAILED.clear()
    assert wl._note_for_next_turn(session_id="s1") is None                     # nothing failed
    wl._on_error(session_id="s1", platform="matrix", status_code=500,
                 error={"type": "APIError", "message": "Stream cut: the reasoning turned into a runaway repetition loop"})
    note = wl._note_for_next_turn(session_id="s1")["context"]
    assert "got stuck repeating itself" in note and "Your request was not processed" in note
    assert "without asking them to send it again" in note
    assert wl._note_for_next_turn(session_id="s1") is None                     # said once


def test_a_retry_that_worked_clears_the_failure(wl):
    wl.FAILED.clear()
    wl._on_error(session_id="s2", status_code=500, error={"message": "Request timed out"})
    wl._forget_failure(session_id="s2")                                         # the next attempt succeeded
    assert wl._note_for_next_turn(session_id="s2") is None


def test_why_in_plain_words(wl):
    assert wl.why(503, {"message": "HTTP 503: I can't answer right now: the AI computer is off."}) == "the AI computer was off"
    assert wl.why(500, {"message": "Context size has been exceeded."}).startswith("the conversation was too long")
    assert wl.why(None, {"message": "Interrupted provider wait counted as stale after 47s"}) == "the model took too long to answer"
    assert wl.why(None, {"message": "something else"}) == "the model did not answer"


def test_an_old_failure_is_not_brought_up(wl, monkeypatch):
    wl.FAILED.clear()
    wl._on_error(session_id="s3", status_code=500, error={"message": "x"})
    wl.FAILED["s3"]["at"] -= wl.NOTE_MAX_AGE + 1
    assert wl._note_for_next_turn(session_id="s3") is None


def _db(path, rows):
    import json, sqlite3
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT, "
                "display_kind TEXT, display_metadata TEXT)")
    for sid, role, kind, error in rows:
        con.execute("INSERT INTO messages (session_id, role, content, display_kind, display_metadata) "
                    "VALUES (?, ?, 'private text', ?, ?)",
                    (sid, role, kind, json.dumps({"error": error}) if error else None))
    con.commit(); con.close()


LOOP = "Model output entered a repetition loop and the stream was cut mid-loop; discarding the degenerate response."


def test_last_turn_failed_reads_only_the_last_rows_mark(wl, tmp_path):
    db = str(tmp_path / "state.db")
    _db(db, [("s1", "user", None, None), ("s1", "assistant", "failed_turn", LOOP),
             ("s2", "user", None, None), ("s2", "assistant", "failed_turn", LOOP), ("s2", "assistant", None, None),
             ("s3", "assistant", "failed_turn", "HTTP 503: ... model_server_off")])
    assert wl.last_turn_failed("s1", db) == "the model got stuck repeating itself and was stopped"
    assert wl.last_turn_failed("s2", db) == ""             # answered after the failure
    assert wl.last_turn_failed("s3", db) == "the AI computer was off"
    assert wl.last_turn_failed("nobody", db) == ""
    assert wl.last_turn_failed("s1", str(tmp_path / "missing.db")) == ""   # cannot tell: no re-send


def _one_waiting(wl, now):
    wl.save({"s1": {"platform": "matrix", "since": now - 60}})


async def _nothing(*a):
    return False


def test_a_resent_turn_that_loops_is_sent_once_more(wl):
    # 21 Nov: LM Studio back at 18:05, the re-sent turn looped for twelve minutes and was cut.
    now = 3_000_000.0
    _one_waiting(wl, now)
    sent, outcomes = [], iter(["the model got stuck repeating itself and was stopped", ""])

    async def retry(g, origin):
        sent.append(origin)

    done = run(wl.answer_waiting(Gateway({"s1": "room"}), now, retry, _nothing, _nothing, sleep=_nothing,
                                 failed=lambda sid: next(outcomes)))
    assert sent == ["room", "room"] and done == [("s1", "retried twice")]


def test_a_resent_turn_is_sent_at_most_twice(wl):
    now = 3_000_000.0
    _one_waiting(wl, now)
    sent = []

    async def retry(g, origin):
        sent.append(origin)

    done = run(wl.answer_waiting(Gateway({"s1": "room"}), now, retry, _nothing, _nothing, sleep=_nothing,
                                 failed=lambda sid: "the model took too long to answer"))
    assert len(sent) == wl.RESENDS == 2
    assert done == [("s1", "failed: the model took too long to answer")] and wl.load() == {}


def test_a_resent_turn_that_worked_is_sent_once(wl):
    now = 3_000_000.0
    _one_waiting(wl, now)
    sent = []

    async def retry(g, origin):
        sent.append(origin)

    done = run(wl.answer_waiting(Gateway({"s1": "room"}), now, retry, _nothing, _nothing, sleep=_nothing,
                                 failed=lambda sid: ""))
    assert sent == ["room"] and done == [("s1", "retried")]


def test_off_again_waits_again_instead_of_a_second_send(wl):
    now = 3_000_000.0
    _one_waiting(wl, now)
    sent = []

    async def retry(g, origin):
        sent.append(origin)
        wl._on_error(session_id="s1", platform="matrix", status_code=503, error={"message": OFF})

    done = run(wl.answer_waiting(Gateway({"s1": "room"}), now, retry, _nothing, _nothing, sleep=_nothing,
                                 failed=lambda sid: "the AI computer was off"))
    assert sent == ["room"] and done == [("s1", "off again")] and list(wl.load()) == ["s1"]
