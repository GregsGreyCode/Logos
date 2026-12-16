"""What failed and why (gateway/failure_digest.py): the grouping by fixed reason, the count against the period
before, who sees which agent's failures, and what it says when nothing failed. Arithmetic only, and no words."""
import asyncio
import json
import time

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import activity_history as ah, failure_digest as fd, request_record as rr, routines as ro
from tests.unit import test_run_timeline as T
from tests.unit.test_run_timeline import NOW, SECRET, api, home  # noqa: F401  (the fixtures)

DAY = 86400
MID = fd.midnight(NOW)                      # NOW is 15:00 on 30 Nov 2026
AGENTS = {"household": "Home", "gary": "Gary's agent"}


def spoken(agent, at, **kw):
    """A speaker request's record, as voice_converse keeps it."""
    return rr.clean(rr.speaker_record(agent=agent, device="pe1", at=at, seconds=0.4, **kw))


def game(agent, at, sounded=False):
    return spoken(agent, at, tried=["timer", "quick_command"], sounded=sounded, end="off", reason="model_off_game")


def by_key(d, part="lines"):
    return {r["key"]: r for r in d[part]}


# ── the periods ───────────────────────────────────────────────────────────────────────────────

def test_the_periods_and_the_one_before_each():
    assert fd.window("yesterday", NOW) == (MID - 2 * DAY, MID - DAY, MID)
    assert fd.window("today", NOW) == (MID - DAY, MID, NOW)
    assert fd.window("week", NOW) == (MID - 13 * DAY, MID - 6 * DAY, NOW)
    # The week and the week before it both fit in what a request's record is kept for.
    assert NOW - fd.window("week", NOW)[0] <= rr.KEEP_S
    assert fd.first_day("yesterday", NOW) == "2026-11-28" and fd.first_day("week", NOW) == "2026-11-17"


# ── grouping ────────────────────────────────────────────────────────────────────────────────

def test_requests_are_grouped_by_reason_with_where_and_which_layer():
    y = MID - DAY + 3600
    records = [game("household", y + i, sounded=i < 2) for i in range(6)]
    records += [spoken("household", y + 100 + i, tried=["timer"], end="off") for i in range(2)]              # the AI computer off
    records += [spoken("household", y + 200, tried=["quick_command"], sounded=True, end="ok", handed=True, model="on")]
    records += [spoken("household", y + 300, tried=["timer"], end="slow", handed=True),
                spoken("household", y + 400, tried=["timer"], end="down"),
                spoken("household", y + 500, tried=["timer"], handler="timer", end="logos"),               # done: not a line
                spoken("household", y + 600, tried=["timer"], end="ok", handed=True, model="on")]           # answered: not a line
    d = fd.digest(period="yesterday", now=NOW, agents=AGENTS, items=fd.from_records(records), seen={"speaker": len(records)})
    lines = by_key(d)
    top = d["lines"][0]
    assert top["text"] == "House speaker: 6 requests not answered because the AI computer was busy with a game"
    assert (top["where"], top["layer"], top["kind"], top["count"]) == ("speaker", "agent", "problem", 6)
    assert lines["speaker.sounded"]["text"] == "House speaker: 3 quick commands went to the agent because nothing matched"
    assert lines["speaker.sounded"]["layer"] == "logos"
    assert lines["speaker.not_answered.model_off"]["count"] == 2
    assert lines["speaker.slow"]["text"] == "House speaker: 1 answer took too long to say aloud and went to the chat"
    assert lines["speaker.not_answered.agent_down"]["text"].endswith("1 request not answered because the agent could not be reached")
    assert [r["count"] for r in d["lines"]] == sorted((r["count"] for r in d["lines"]), reverse=True)     # the most first
    # A request on two lines (nearly a quick command, then the AI computer off) is one thing that went wrong.
    assert sum(r["count"] for r in d["lines"]) == 13 and d["total"] == 11
    assert d["seen"] == {"speaker": 13} and d["by_design"] == [] and d["gone"] == []
    assert d["headline"] == "11 things were not done or not answered yesterday: none the day before."


def test_what_was_not_answered_on_purpose_is_listed_apart_and_not_counted():
    t = MID + 3600
    records = [spoken("household", t, end="no_wake_word"), spoken("household", t + 1, end="no_wake_word"),
               spoken("household", t + 2, end="refused", reason="permission_off"),
               spoken("household", t + 3, end="refused"),
               spoken("household", t + 4, tried=["timer"], end="private_held", handed=True),
               spoken("household", t + 5, tried=["timer"], end="not_for_me", handed=True)]
    d = fd.digest(period="today", now=NOW, agents=AGENTS, items=fd.from_records(records), seen={"speaker": 6})
    assert d["lines"] == [] and d["total"] == 0 and d["headline"] == "Nothing failed today."
    on_purpose = by_key(d, "by_design")
    assert on_purpose["speaker.no_wake_word"]["text"] == "House speaker: 2 times something was heard without the wake word, and nothing answered"
    assert set(on_purpose) == {"speaker.no_wake_word", "speaker.refused.permission_off", "speaker.refused.voice_not_allowed",
                               "speaker.private", "speaker.not_for_me"}
    assert all(r["kind"] == "by_design" for r in d["by_design"])


def test_runs_routine_steps_and_the_homelab_gate_are_lines_too():
    t = MID - DAY + 7200
    runs = [{"start": t, "kind": "chat", "outcome": "failed", "why": "ai_off"},
            {"start": t + 1, "kind": "chat", "outcome": "failed", "why": "no_reply"},
            {"start": t + 2, "kind": "chat", "outcome": "queued", "why": "ai_off"},
            {"start": t + 3, "kind": "job", "outcome": "missed", "why": ""},
            {"start": t + 4, "kind": "job", "outcome": "failed", "why": "ai_off"},
            {"start": t + 5, "kind": "job", "outcome": "failed", "why": "ai_off"},
            {"start": t + 6, "kind": "noticeboard", "outcome": "failed", "why": ""},
            {"start": t + 7, "kind": "job", "outcome": "done", "why": ""},
            {"start": t + 8, "kind": "chat", "outcome": "stopped", "why": ""},
            # The speaker's own run, and a row that came from a request's record: counted from the records instead.
            {"start": t + 9, "kind": "voice", "outcome": "failed", "why": "model_off"},
            {"start": t + 10, "kind": "chat", "outcome": "queued", "why": "model_off", "handled": "agent"}]
    step = lambda kind, outcome, by="logos": {"kind": kind, "by": by, "outcome": outcome, "reason": f"the {SECRET} scene is gone"}  # noqa: E731
    routines = [{"id": "r00000001", "at": t, "steps": [step("say", "done"), step("scene", "failed"), step("lights", "not reached")]},
                {"id": "r00000002", "at": t + 60, "steps": [step("scene", "skipped"), step("ask_agent", "failed", "agent")]}]
    gate = [{"ts": t, "agent": "household", "event": "refused_unknown", "label": SECRET, "action": SECRET},
            {"ts": t + 1, "agent": "household", "event": "failed", "label": SECRET},
            {"ts": t + 2, "agent": "household", "event": "done"}, {"ts": t + 3, "agent": "household", "event": "asked"}]
    items = fd.from_runs("household", runs) + fd.from_routines("household", routines) + fd.from_homelab(gate)
    d = fd.digest(period="yesterday", now=NOW, agents=AGENTS, items=items)
    lines = by_key(d)
    assert lines["job.failed.ai_off"]["text"] == "Scheduled jobs: 2 jobs failed because the AI computer was off"
    assert lines["job.missed"]["text"] == "Scheduled jobs: 1 job did not run at its time"
    assert lines["chat.failed.no_reply"]["text"] == "Chat: 1 reply never came: the agent stopped without an answer"
    assert lines["chat.queued"]["count"] == 1 and lines["noticeboard.failed.unknown"]["count"] == 1
    assert lines["routine.scene"]["text"] == "Routines: 2 scene steps were not done" and lines["routine.scene"]["layer"] == "logos"
    assert lines["routine.ask_agent"]["layer"] == "agent"
    assert lines["homelab.failed"]["text"] == "Homelab: 1 approved action did not work"
    assert by_key(d, "by_design")["homelab.refused_unknown"]["text"] == "Homelab: 1 request refused: not on the menu"
    assert not any(k.startswith(("voice", "speaker")) for k in lines) and d["total"] == 11
    assert SECRET not in json.dumps(d)                    # a step's own reason and an action's label never get in


def test_a_job_that_went_round_in_circles_is_counted_by_its_reason():
    """7 Dec: a noticeboard check asked for the same missing page 34 times; Logos now stops such a job and records why
    (gateway/run_timeline.py STOPPED). The digest counts it, apart from a failure with no reason kept."""
    t = MID - DAY + 7200
    runs = [{"start": t, "kind": "job", "outcome": "failed", "why": "loop"},
            {"start": t + 1, "kind": "job", "outcome": "failed", "why": "loop"},
            {"start": t + 2, "kind": "noticeboard", "outcome": "failed", "why": "loop"},
            {"start": t + 3, "kind": "job", "outcome": "failed", "why": "cap"},
            {"start": t + 4, "kind": "chat", "outcome": "failed", "why": "loop"},      # not a reason a chat has: unknown
            {"start": t + 5, "kind": "job", "outcome": "failed", "why": ""}]
    lines = by_key(fd.digest(period="yesterday", now=NOW, agents=AGENTS, items=fd.from_runs("gary", runs)))
    assert lines["job.failed.loop"]["text"] == "Scheduled jobs: 2 jobs went round in circles and were stopped"
    assert lines["noticeboard.failed.loop"]["text"] == "Noticeboard checks: 1 check went round in circles and was stopped"
    assert lines["job.failed.cap"]["text"] == "Scheduled jobs: 1 job ran out of steps before it finished"
    assert lines["job.failed.unknown"]["count"] == 1 and lines["chat.failed.unknown"]["count"] == 1
    assert lines["job.failed.loop"]["agents"][0]["open"].endswith("kind=job&outcome=failed&why=loop")
    from gateway import run_timeline
    assert {f"job.failed.{why}" for why in run_timeline.STOPPED_WHY} <= set(fd.LINES)


def test_every_line_is_made_of_fixed_words_only():
    for key, line in fd.LINES.items():
        assert line.where in fd.WHERE_WORDS and line.layer in fd.LAYER_WORDS and line.kind in fd.KINDS, key
        assert "{" not in fd.sentence(key, 1) and "{" not in fd.sentence(key, 3) and "3" in fd.sentence(key, 3), key
    # Every reason a request's record can end with has its own line, or is one the digest leaves out on purpose.
    for why in rr.REASONS:
        rec = {"where": "speaker", "agent": "household", "at": NOW, "id": "r1-1", "reason": why,
               "outcome": next(o for o, whys in {"not_answered": ("model_off_game", "model_off", "model_testing", "agent_down", "agent_failed", "not_backed", "not_done"),
                                                 "in_chat": ("took_too_long", "private"), "refused": ("permission_off", "voice_not_allowed"),
                                                 "not_for_me": ("no_wake_word", "not_the_name", "filler", "nothing_said", "too_long", "agent_said_not_for_me"),
                                                 "unclear": ("unclear",), "handed": ("no_match", "sounded_like_one"),
                                                 "answered": ("denied_no_tool", "denied_no_family_tool"),
                                                 "done": ("claimed_no_tool",) + rr.UNDERSTOOD}.items() if why in whys)}
        keys = [k for k, *_ in fd.from_records([rec])]
        # 7 Dec: how a request Logos did was understood (by sound, by meaning, a wording learnt from a retry) is no failure.
        assert keys or why in ("no_match", "sounded_like_one") + rr.UNDERSTOOD, why
        assert all(k in fd.LINES and not k.endswith(".unknown") for k in keys), why


# ── against the period before ─────────────────────────────────────────────────────────────────

def test_the_trend_against_the_period_before():
    y, b = MID - DAY + 3600, MID - 2 * DAY + 3600
    records = ([game("household", y + i) for i in range(6)] + [game("household", b + i) for i in range(4)]       # more
               + [spoken("household", y + 50, tried=["timer"], end="off")]
               + [spoken("household", b + 50 + i, tried=["timer"], end="off") for i in range(3)]                  # fewer
               + [spoken("household", y + 60, tried=["timer"], end="down"), spoken("household", b + 60, tried=["timer"], end="down")]
               + [spoken("household", y + 70, tried=["timer"], end="failed", handed=True)]                         # new
               + [spoken("household", b + 80, tried=["timer"], end="slow", handed=True)]                           # gone
               + [game("household", MID - 3 * DAY)])                                                              # too old to count
    d = fd.digest(period="yesterday", now=NOW, agents=AGENTS, items=fd.from_records(records),
                  known_from={"speaker": NOW - 10 * DAY})
    lines = by_key(d)
    assert (lines["speaker.not_answered.model_off_game"]["before"], lines["speaker.not_answered.model_off_game"]["trend"]) == (4, "2 more than the day before")
    assert lines["speaker.not_answered.model_off"]["trend"] == "2 fewer than the day before"
    assert lines["speaker.not_answered.agent_down"]["trend"] == "the same as the day before"
    assert lines["speaker.not_answered.agent_failed"]["trend"] == "none the day before"
    assert [r["text"] for r in d["gone"]] == ["House speaker: 1 answer took too long to say aloud and went to the chat the day before, none yesterday"]
    assert (d["total"], d["total_before"]) == (9, 9)
    assert d["headline"] == "9 things were not done or not answered yesterday: the same as the day before."
    week = fd.digest(period="week", now=NOW, agents=AGENTS, items=fd.from_records(records), known_from={"speaker": NOW - 14 * DAY})
    assert by_key(week)["speaker.not_answered.model_off_game"]["count"] == 11 and "the 7 days before" in week["headline"]


def test_no_trend_when_the_records_did_not_exist_in_the_period_before():
    """A request's record began on 6 Dec: "none the day before" would be said of a day nothing was recorded on."""
    y = MID - DAY + 3600
    items = fd.from_records([game("household", y)]) + fd.from_runs("household", [{"start": y, "kind": "job", "outcome": "missed"}])
    d = fd.digest(period="yesterday", now=NOW, agents=AGENTS, items=items, known_from={"speaker": y - 60})
    lines = by_key(d)
    assert lines["speaker.not_answered.model_off_game"]["before"] is None and lines["speaker.not_answered.model_off_game"]["trend"] == ""
    assert lines["job.missed"]["trend"] == "none the day before"                 # the runs go back further
    assert d["total_before"] is None and d["headline"] == "2 things were not done or not answered yesterday."


# ── who is counted ──────────────────────────────────────────────────────────────────────────────

def test_only_the_agents_given_are_counted_and_each_line_says_whose():
    y = MID - DAY + 3600
    records = [game("household", y + i) for i in range(3)] + [game("gary", y + 10)] + [game("bela", y + 20 + i) for i in range(5)]
    d = fd.digest(period="yesterday", now=NOW, agents=AGENTS, items=fd.from_records(records))
    (line,) = d["lines"]
    assert line["count"] == 4 and d["total"] == 4
    assert line["agents"] == [
        {"agent": "household", "name": "Home", "count": 3, "open": "#/agents/household/activity?range=7&kind=voice&why=model_off_game"},
        {"agent": "gary", "name": "Gary's agent", "count": 1, "open": "#/agents/gary/activity?range=7&kind=voice&why=model_off_game"}]
    assert "bela" not in json.dumps(d)
    own = fd.digest(period="yesterday", now=NOW, agents={"bela": "Bela's agent"}, items=fd.from_records(records), links=False)
    assert own["lines"][0]["count"] == 5 and "open" not in own["lines"][0]["agents"][0]


# ── nothing to say ──────────────────────────────────────────────────────────────────────────────

def test_empty_states():
    none = fd.digest(period="yesterday", now=NOW, agents=AGENTS, items=[])
    assert none["lines"] == none["by_design"] == none["gone"] == none["context"] == [] and none["total"] == 0
    assert none["headline"] == "Nothing failed yesterday: nothing was asked, and nothing ran."
    quiet = fd.digest(period="week", now=NOW, agents=AGENTS, items=[], seen={"speaker": 40})
    assert quiet["headline"] == "Nothing failed in the last 7 days." and quiet["seen"] == {"speaker": 40}
    assert fd.digest(period="nonsense", now=NOW, agents=AGENTS, items=[])["period"] == "yesterday"
    assert fd.digest(period="today", now=NOW, agents={}, items=fd.from_records([game("household", NOW - 60)]))["total"] == 0


def test_beside_the_lines_the_ai_computer_and_the_misheard_count():
    day = lambda n: time.strftime("%Y-%m-%d", time.localtime(MID - n * DAY + 3600))        # noqa: E731
    model = {day(1): {"off_min": 95.0}, day(2): {"off_min": 20.0}, day(0): {"off_min": 500.0}}
    d = fd.digest(period="yesterday", now=NOW, agents=AGENTS, items=[], model_days=model)
    assert d["context"] == [{"key": "ai_off", "minutes": 95, "before": 20,
                             "text": "The AI computer was off for 1 h 35 min: 1 h 15 min more than the day before"}]
    assert d["total"] == 0                                                   # said beside the lines, never counted
    from gateway import voice_learn
    weeks = {voice_learn.week(NOW): {"turns": 120, "misheard": 5}, voice_learn.week(NOW - 7 * DAY): {"turns": 90, "misheard": 9}}
    w = fd.digest(period="week", now=NOW, agents=AGENTS, items=[], misheard=weeks)
    assert w["context"][0]["text"].startswith("House speaker: 5 of 120 requests since Monday sounded misheard")
    assert "last week: 9 of 90" in w["context"][0]["text"]
    assert fd.digest(period="yesterday", now=NOW, agents=AGENTS, items=[], misheard=weeks)["context"] == []   # kept by the week


# ── the route: who sees whose failures ──────────────────────────────────────────────────────────

@pytest.fixture
def digest_api(api, tmp_path, monkeypatch):  # noqa: F811
    """The dashboard's route over the timeline tests' two agents (alex manages Logos and has an agent of their own;
    alex and sam share the household agent), with a record store, and this machine's own settings out of reach."""
    monkeypatch.setenv("HOME", str(tmp_path / "nowhere"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    store = rr.Records(None, clock=lambda: NOW + 3600)
    for row in ([game("household", NOW - 1800 + i, sounded=True) for i in range(2)] + [game("alex", NOW - 900 + i) for i in range(3)]
                + [rr.clean({**rr.chat_record(agent="household", at=NOW - 600, seconds=0.1, tried=["timer"], model={"on": False}), "at": NOW - 600})]
                + [game("household", NOW - 12 * DAY)]):
        store.rows.append(row)
    api.records = store
    return api


def test_a_person_sees_their_own_agents_failures_and_the_admin_sees_all(digest_api, tmp_path):
    status, sam = digest_api("u-sam", "/api/v2/failure-digest?period=today")
    assert status == 200 and [a["name"] for a in sam["agents"]] == ["household"]
    lines = by_key(sam)
    assert lines["speaker.not_answered.model_off_game"]["count"] == 2            # the household speaker's, not alex's three
    assert lines["speaker.sounded"]["count"] == 2
    assert {a["agent"] for r in sam["lines"] for a in r["agents"]} == {"household"} and "alex" not in json.dumps(sam["lines"])
    # On the shared agent: its jobs, and sam's own chat (waiting for the AI computer); not alex's chat that got no answer.
    assert lines["chat.queued"]["count"] == 1 and "chat.failed.no_reply" not in lines
    assert sorted(k for k in lines if k.startswith("job.")) == ["job.failed.unknown", "job.queued"]
    assert sam["seen"] == {"speaker": 2}
    status, alex = digest_api("u-alex", "/api/v2/failure-digest?period=today")
    assert status == 200 and [(a["name"], a["yours"]) for a in alex["agents"]] == [("alex", True), ("household", True)]
    game_line = by_key(alex)["speaker.not_answered.model_off_game"]
    assert game_line["count"] == 5 and [(a["agent"], a["count"]) for a in game_line["agents"]] == [("alex", 3), ("household", 2)]
    assert game_line["agents"][0]["open"] == "#/agents/alex/activity?range=1&kind=voice&why=model_off_game"
    assert alex["total"] > sam["total"]
    for body in (sam, alex):                              # counts and fixed words: nothing that was said
        assert SECRET not in json.dumps(body)
    # Whoever manages Logos sees an agent that is not theirs too; its person's own failures stay out of sam's.
    T.DEFS["bela"] = {"display_name": "Bela's agent", "owners": ["bela"]}
    try:
        digest_api.records.rows.append(game("bela", NOW - 300))
        assert by_key(digest_api("u-alex", "/api/v2/failure-digest?period=today")[1])["speaker.not_answered.model_off_game"]["count"] == 6
        assert by_key(digest_api("u-sam", "/api/v2/failure-digest?period=today")[1])["speaker.not_answered.model_off_game"]["count"] == 2
    finally:
        del T.DEFS["bela"]


def test_the_route_defaults_to_yesterday_and_knows_when_its_records_began(digest_api):
    status, body = digest_api("u-alex", "/api/v2/failure-digest?period=fortnight")
    assert status == 200 and body["period"] == "yesterday" and body["before_words"] == "the day before"
    # The job that did not run the day before NOW (the fixture gives both agents the same runs).
    assert [(a["agent"], a["count"]) for a in by_key(body)["job.missed"]["agents"]] == [("alex", 1), ("household", 1)]
    status, week = digest_api("u-alex", "/api/v2/failure-digest?period=week")
    assert by_key(week)["speaker.not_answered.model_off_game"]["before"] == 1   # 12 days ago: in the 7 days before
    digest_api.records.rows.pop()                                           # no record older than today
    assert by_key(digest_api("u-alex", "/api/v2/failure-digest?period=week")[1])["speaker.not_answered.model_off_game"]["before"] is None


def test_an_agent_that_cannot_be_read_is_named_not_counted_as_fine(digest_api, monkeypatch):
    async def unread(app, runtime, name):
        return None, None
    monkeypatch.setattr(ah, "refresh", unread)
    status, body = digest_api("u-sam", "/api/v2/failure-digest?period=today")
    assert status == 200 and body["unread"] == ["Household agent"]
    assert by_key(body)["speaker.not_answered.model_off_game"]["count"] == 2     # the speaker's records are Logos's own


# ── the agent's tool ────────────────────────────────────────────────────────────────────────────

def test_the_agent_gets_its_own_count_in_words(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "nowhere"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    now = time.time()
    y = fd.midnight(now) - DAY + 3600
    store = rr.Records(None)
    store.rows += [game("household", y - DAY), game("household", y), game("household", y + 1), game("gary", y + 2)]
    runs = ro.Store({"HOME": str(tmp_path / "nowhere"), "XDG_CONFIG_HOME": str(tmp_path / "config")}, "household", clock=lambda: y)
    rid = runs.run_start("a0123456789", "speaker", "phrase", [{"kind": "scene"}, {"kind": "say"}])
    runs.run_step("a0123456789", rid, 0, "failed", f"the {SECRET} scene is gone")
    history = ah.History(tmp_path / "logos")
    history.store("household", {"runs": [{"start": y, "end": y + 5, "kind": "job", "outcome": "failed", "why": "ai_off"}]}, {}, 3)

    async def go():
        app = web.Application()
        app[rr.KEY], app["activity_history"] = store, history
        return (await fd.agent_digest(app, "household", "Home", "yesterday"),
                await fd.agent_digest(app, "household", "Home", "week"),
                await fd.agent_digest(app, "nobody", "Nobody", "yesterday"))
    out, week, nobody = asyncio.run(go())
    assert out["done"] and out["period"] == "Yesterday"
    assert out["not_done_or_not_answered"] == [
        "House speaker: 2 requests not answered because the AI computer was busy with a game (1 more than the day before)",
        "Scheduled jobs: 1 job failed because the AI computer was off (none the day before)",
        "Routines: 1 scene step was not done (none the day before)"]
    assert out["summary"].startswith("4 things were not done or not answered yesterday")
    assert "no words" in out["tell"] and "not counted yet" not in out["tell"] and "not counted yet" in week["tell"]
    assert nobody["not_done_or_not_answered"] == [] and nobody["summary"].startswith("Nothing failed yesterday")
    assert SECRET not in json.dumps([out, week]) and "open" not in json.dumps(out)


def test_the_agents_tool_asks_for_a_period_through_the_same_door(tmp_path, monkeypatch):
    from tests.unit import test_fast_home as tfh
    from tests.unit.test_request_record import door
    monkeypatch.setenv("HOME", str(tmp_path / "nowhere"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    f, _ = tfh.fast(tmp_path)
    store = rr.Records(None)
    recent = max(fd.midnight(time.time()), time.time() - 60)             # today, even just after midnight
    store.rows += [game("household", recent), game("gary", recent)]
    ((status, out), (_, last)), _ = door(f, tmp_path, monkeypatch, {"agent": "household", "op": "requests", "period": "today"},
                                         {"agent": "household", "op": "requests"}, records=store)
    assert status == 200 and out["period"] == "Today so far"
    assert out["not_done_or_not_answered"] == ["House speaker: 1 request not answered because the AI computer was busy with a game"]
    assert "requests" in last and "not_done_or_not_answered" not in last          # without a period: the last ones, as before
    # The plugin sends a period only from its own list.
    p = tfh._plugin(monkeypatch, tmp_path)
    sent = []
    monkeypatch.setattr(p, "_post", lambda body, timeout=4.0, conf=None: sent.append(body) or {"done": True})
    p.recent_requests({"period": "week"})
    p.recent_requests({"period": SECRET})
    assert sent == [{"op": "requests", "period": "week"}, {"op": "requests"}]
