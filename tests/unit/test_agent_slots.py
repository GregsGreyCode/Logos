"""Each agent's own time slot for its routine work (gateway/agent_slots.py, 4 Dec)."""
from __future__ import annotations

import json
import os
import re

import pytest

from gateway import agent_slots as slots
from gateway import dashboard_api
from tests.unit.test_agent_runtime import AGENT_YAML, LISTING, FakeRunner, repo, rt  # noqa: F401  (repo is a fixture)

PERSON = {"matrix": {"enabled": True}, "noticeboard": True, "calendar": {"enabled": True, "person": "sam"},
          "mail": {"enabled": True, "person": "sam", "calendar": True}, "model": {"gateway": True}}


def household_repo(repo, gary="", bela=""):
    """house (the household agent), then gary, then bela, created in that order."""
    for i, (name, extra) in enumerate((("house", "role: household\n"), ("gary", gary), ("bela", bela))):
        path = repo / "agents" / f"{name}.yaml"
        path.write_text(AGENT_YAML + extra)
        os.utime(path, (1_000_000 + i, 1_000_000 + i))
    return repo


def running(*names):
    return "NAME  NAMESPACE  CREATED  PHASE\n" + "".join(f"{n}  openshell  now  Ready\n" for n in names)


def created(runner):
    """{job name: schedule} of the cron jobs created."""
    out = {}
    for c in runner.matching("openshell", "sandbox", "exec"):
        m = re.search(r'cron create --name (\S+) .*?"([^"]+)"(?: "\$\(cat\)")?$', c[-1])
        if m:
            out[m.group(1)] = m.group(2)
    return out


# ── the slot ────────────────────────────────────────────────────────────

def test_household_first_then_people_in_creation_order_and_kept(repo):
    household_repo(repo)
    r = rt(repo, FakeRunner(listing=running("bela", "gary", "house")))
    assert r.slot("bela") == 2                 # the first deploy ups bela first: all three are numbered at once
    assert json.loads((repo / ".logos" / "agent-slots.json").read_text()) == {"house": 0, "gary": 1, "bela": 2}
    assert (r.slot("house"), r.slot("gary")) == (0, 1)
    # Kept: an agent taken away leaves the others where they were; a new one gets the next free number.
    (repo / "agents" / "gary.yaml").unlink()
    (repo / "agents" / "zoe.yaml").write_text(AGENT_YAML)
    r = rt(repo, FakeRunner(listing=running("bela", "house", "zoe")))
    assert (r.slot("zoe"), r.slot("bela"), r.slot("house")) == (3, 2, 0)


def test_a_person_first_seen_alone_never_takes_the_households_slot(repo):
    r = rt(repo)
    assert r.slot("alpha") == 1
    assert slots.assign(r.env, "home", lambda: [("home", True, 0.0)]) == 0
    assert slots.assign(r.env, "home2", lambda: [("home2", True, 0.0)]) == 2    # a second household: next free


# ── offsets ─────────────────────────────────────────────────────────────

def test_fifteen_minute_jobs():
    assert [slots.shift("*/15 * * * *", s) for s in range(3)] == [
        "*/15 * * * *", "5,20,35,50 * * * *", "10,25,40,55 * * * *"]
    # More than three agents fill the gaps, evenly, and never on top of the first three.
    firsts = [slots.spread(s, 15) for s in range(6)]
    assert firsts == [0, 5, 10, 2, 7, 12] and len(set(firsts)) == 6
    assert slots.shift("*/10 * * * *", 1) == "3,13,23,33,43,53 * * * *"


def test_hourly_daily_and_weekly_jobs():
    assert [slots.shift("50 * * * *", s) for s in range(4)] == ["50 * * * *", "10 * * * *", "30 * * * *", "0 * * * *"]
    assert [slots.shift("0 3 * * *", s) for s in range(4)] == ["0 3 * * *", "20 3 * * *", "40 3 * * *", "10 3 * * *"]
    assert [slots.shift("0 18 * * 0", s) for s in range(3)] == ["0 18 * * 0", "20 18 * * 0", "40 18 * * 0"]
    assert slots.shift("50 18 * * 0", 1) == "10 19 * * 0"           # into the next hour, same day
    assert slots.shift("50 23 * * 0", 1) == "10 23 * * 0"           # never into Monday: stays in its hour
    assert slots.shift("* * * * *", 2) == "* * * * *" and slots.shift("0 7 * * 1-5", 0) == "0 7 * * 1-5"


def test_explicit_schedules_win_and_jobs_without_the_model_keep_their_times():
    agent = {"schedules": {"mail-calendar": "1,31 * * * *"}}
    assert slots.job_schedule(agent, "mail-calendar", "*/15 * * * *", 2) == "1,31 * * * *"
    assert slots.job_schedule({}, "mail-calendar", "*/15 * * * *", 2) == "10,25,40,55 * * * *"
    assert slots.job_schedule({}, "weekly-digest", "0 18 * * 0", 1, explicit="0 19 * * 6") == "0 19 * * 6"
    assert slots.job_schedule({}, "lists-mirror", "*/15 * * * *", 2) == "*/15 * * * *"
    assert slots.job_schedule({}, "brain-index", "50 * * * *", 2) == "50 * * * *"


def test_briefings_move_only_when_they_would_go_together():
    assert slots.briefing_time("0 7 * * 1-5", ["30 6 * * 1-5"]) == "0 7 * * 1-5"
    assert slots.briefing_time("0 7 * * 1-5", ["0 7 * * 1-5"]) == "3 7 * * 1-5"
    assert slots.briefing_time("0 7 * * 1-5", ["0 7 * * 1-5", "3 7 * * 1-5"]) == "6 7 * * 1-5"


# ── what each agent gets ────────────────────────────────────────────────

def test_each_agents_cron_jobs(repo):
    person = "matrix: {enabled: true}\ncalendar: {enabled: true, person: someone}\n"
    household_repo(repo, gary=person, bela=person)
    jobs = {}
    for name in ("bela", "gary", "house"):               # the order a deploy ups them in
        runner = FakeRunner(listing=running("bela", "gary", "house"))
        r = rt(repo, runner)
        agent = r.load(name)
        agent.update(PERSON if name != "house" else {"matrix": {"enabled": True}, "noticeboard": True,
                                                     "calendar": {"enabled": True}, "model": {"gateway": True},
                                                     "changes": {"enabled": True}})
        agent["model"] = {**r.load(name)["model"], "gateway": True}
        agent["consolidation"] = {"enabled": True}       # no time of its own (the test definition has one)
        r.ensure_jobs(name, agent, f"logos-home-{name}")
        jobs[name] = created(runner)
    house, gary, bela = jobs["house"], jobs["gary"], jobs["bela"]
    # Model jobs: each agent at its own minutes.
    assert (house["plan-kinds"], gary["plan-kinds"], bela["plan-kinds"]) == (
        "*/15 * * * *", "5,20,35,50 * * * *", "10,25,40,55 * * * *")
    assert (gary["mail-calendar"], bela["mail-calendar"]) == ("5,20,35,50 * * * *", "10,25,40,55 * * * *")
    assert (house["noticeboard-check"], gary["noticeboard-check"], bela["noticeboard-check"]) == (
        "*/10 * * * *", "3,13,23,33,43,53 * * * *", "6,16,26,36,46,56 * * * *")
    assert (house["vault-digest"], gary["vault-digest"], bela["vault-digest"]) == (
        "*/10 * * * *", "3,13,23,33,43,53 * * * *", "6,16,26,36,46,56 * * * *")
    assert (house["consolidate"], gary["consolidate"], bela["consolidate"]) == ("0 3 * * *", "20 3 * * *", "40 3 * * *")
    assert (house["weekly-digest"], gary["weekly-digest"], bela["weekly-digest"]) == (
        "0 18 * * 0", "20 18 * * 0", "40 18 * * 0")
    assert (house["changes-daily"], house["changes-week"], house["changes-check"]) == (
        "0 16 * * *", "10 16 * * 0", "20 16 * * *")
    # Jobs that never call the model: the same for everyone.
    for job, when in (("brain-commit", "0 * * * *"), ("brain-index", "50 * * * *"),
                      ("noticeboard-urgent", "* * * * *"), ("rerun-after-outage", "*/5 * * * *")):
        assert house[job] == gary[job] == bela[job] == when, job
    assert house["model-watch"] == "* * * * *"
    # Briefings: each person's own time; bela's would go with gary's, so it goes 3 minutes later (its check too).
    assert (gary["morning-briefing"], gary["morning-briefing-check"]) == ("0 7 * * 1-5", "15 7 * * 1-5")
    assert (bela["morning-briefing"], bela["morning-briefing-check"]) == ("3 7 * * 1-5", "18 7 * * 1-5")
    assert (gary["morning-briefing-weekend"], bela["morning-briefing-weekend"]) == ("0 9 * * 0,6", "3 9 * * 0,6")
    assert "morning-briefing" not in house


def test_a_chosen_briefing_time_is_never_moved_unless_it_clashes(repo):
    household_repo(repo, gary="matrix: {enabled: true}\ncalendar: {enabled: true, person: alex}\n",
                   bela="briefing: {weekdays: '30 6 * * 1-5'}\n")
    runner = FakeRunner(listing=running("bela", "gary", "house"))
    r = rt(repo, runner)
    for n in ("house", "gary"):
        r.slot(n)
    r.ensure_jobs("bela", {**r.load("bela"), **PERSON}, "logos-home-bela")
    jobs = created(runner)
    assert (jobs["morning-briefing"], jobs["morning-briefing-weekend"]) == ("30 6 * * 1-5", "3 9 * * 0,6")


def test_explicit_schedules_in_the_definition_win(repo):
    household_repo(repo)
    runner = FakeRunner(listing=running("bela", "gary", "house"))
    r = rt(repo, runner)
    agent = {**r.load("bela"), **PERSON, "consolidation": {"schedule": "15 4 * * *"},
             "digest": {"schedule": "0 20 * * 5"}, "schedules": {"plan-kinds": "*/30 * * * *"}}
    r.ensure_jobs("bela", agent, "logos-home-bela")
    jobs = created(runner)
    assert (jobs["consolidate"], jobs["weekly-digest"], jobs["plan-kinds"]) == ("15 4 * * *", "0 20 * * 5", "*/30 * * * *")
    assert jobs["mail-calendar"] == "10,25,40,55 * * * *"         # the rest still at its slot


def test_routines_page_shows_the_times_the_jobs_run(repo):
    household_repo(repo, gary="matrix: {enabled: true}\ncalendar: {enabled: true, person: alex}\n",
                   bela="matrix: {enabled: true}\ncalendar: {enabled: true, person: sam}\n")
    r = rt(repo, FakeRunner(listing=running("bela", "gary", "house")))
    r.slot("bela")
    view = dashboard_api.routines_view(r, "bela")
    assert view["digest"] == {"enabled": True, "time": "18:40", "day": 0}
    assert view["briefing"]["weekdays"] == "07:00" and view["briefing"]["runs"] == {"weekdays": "07:03", "weekends": "09:03"}
    assert "runs" not in dashboard_api.routines_view(r, "gary")["briefing"]
    assert dashboard_api.routines_view(r, "gary")["digest"]["time"] == "18:20"


def test_moving_one_briefing_puts_back_the_jobs_of_an_agent_it_moved(repo):
    """gary (earlier slot) moves his weekday briefing away from 07:00: bela's, which went at 07:03 to avoid
    his, now goes at her own 07:00, and her jobs are put back at once (not only her Routines card)."""
    from gateway import agent_runtime as ar
    household_repo(repo, gary="matrix: {enabled: true}\ncalendar: {enabled: true, person: alex}\n",
                   bela="matrix: {enabled: true}\ncalendar: {enabled: true, person: sam}\n")
    runner = FakeRunner(listing=running("bela", "gary", "house"))
    r = rt(repo, runner)
    r.slot("bela")
    before = dashboard_api.briefing_runs(r, "gary")
    assert before["bela"]["weekdays"] == "3 7 * * 1-5" and "gary" not in before
    ar.save_routines(r.env, "gary", {"briefing": {"enabled": True, "weekdays": "30 6 * * 1-5",
                                                  "weekends": "0 9 * * 0,6"}})
    runner.calls.clear()
    assert dashboard_api.refresh_moved_briefings(r, "gary", before) == ["bela"]
    jobs = created(runner)
    assert (jobs["morning-briefing"], jobs["morning-briefing-weekend"]) == ("0 7 * * 1-5", "3 9 * * 0,6")
    assert dashboard_api.routines_view(r, "bela")["briefing"].get("runs") == {"weekends": "09:03"}
    # Nothing moved: nobody else's jobs are touched.
    runner.calls.clear()
    assert dashboard_api.refresh_moved_briefings(r, "gary", dashboard_api.briefing_runs(r, "gary")) == []
    assert created(runner) == {}
