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


def household_repo(repo, greg="", bere=""):
    """house (the household agent), then greg, then bere, created in that order."""
    for i, (name, extra) in enumerate((("house", "role: household\n"), ("greg", greg), ("bere", bere))):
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
    r = rt(repo, FakeRunner(listing=running("bere", "greg", "house")))
    assert r.slot("bere") == 2                 # the first deploy ups bere first: all three are numbered at once
    assert json.loads((repo / ".logos" / "agent-slots.json").read_text()) == {"house": 0, "greg": 1, "bere": 2}
    assert (r.slot("house"), r.slot("greg")) == (0, 1)
    # Kept: an agent taken away leaves the others where they were; a new one gets the next free number.
    (repo / "agents" / "greg.yaml").unlink()
    (repo / "agents" / "zoe.yaml").write_text(AGENT_YAML)
    r = rt(repo, FakeRunner(listing=running("bere", "house", "zoe")))
    assert (r.slot("zoe"), r.slot("bere"), r.slot("house")) == (3, 2, 0)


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
    household_repo(repo, greg=person, bere=person)
    jobs = {}
    for name in ("bere", "greg", "house"):               # the order a deploy ups them in
        runner = FakeRunner(listing=running("bere", "greg", "house"))
        r = rt(repo, runner)
        agent = r.load(name)
        agent.update(PERSON if name != "house" else {"matrix": {"enabled": True}, "noticeboard": True,
                                                     "calendar": {"enabled": True}, "model": {"gateway": True},
                                                     "changes": {"enabled": True}})
        agent["model"] = {**r.load(name)["model"], "gateway": True}
        agent["consolidation"] = {"enabled": True}       # no time of its own (the test definition has one)
        r.ensure_jobs(name, agent, f"logos-home-{name}")
        jobs[name] = created(runner)
    house, greg, bere = jobs["house"], jobs["greg"], jobs["bere"]
    # Model jobs: each agent at its own minutes.
    assert (house["plan-kinds"], greg["plan-kinds"], bere["plan-kinds"]) == (
        "*/15 * * * *", "5,20,35,50 * * * *", "10,25,40,55 * * * *")
    assert (greg["mail-calendar"], bere["mail-calendar"]) == ("5,20,35,50 * * * *", "10,25,40,55 * * * *")
    assert (house["noticeboard-check"], greg["noticeboard-check"], bere["noticeboard-check"]) == (
        "*/10 * * * *", "3,13,23,33,43,53 * * * *", "6,16,26,36,46,56 * * * *")
    assert (house["vault-digest"], greg["vault-digest"], bere["vault-digest"]) == (
        "*/10 * * * *", "3,13,23,33,43,53 * * * *", "6,16,26,36,46,56 * * * *")
    assert (house["consolidate"], greg["consolidate"], bere["consolidate"]) == ("0 3 * * *", "20 3 * * *", "40 3 * * *")
    assert (house["weekly-digest"], greg["weekly-digest"], bere["weekly-digest"]) == (
        "0 18 * * 0", "20 18 * * 0", "40 18 * * 0")
    assert (house["changes-daily"], house["changes-week"], house["changes-check"]) == (
        "0 16 * * *", "10 16 * * 0", "20 16 * * *")
    # Jobs that never call the model: the same for everyone.
    for job, when in (("brain-commit", "0 * * * *"), ("brain-index", "50 * * * *"),
                      ("noticeboard-urgent", "* * * * *"), ("rerun-after-outage", "*/5 * * * *")):
        assert house[job] == greg[job] == bere[job] == when, job
    assert house["model-watch"] == "* * * * *"
    # Briefings: each person's own time; bere's would go with greg's, so it goes 3 minutes later (its check too).
    assert (greg["morning-briefing"], greg["morning-briefing-check"]) == ("0 7 * * 1-5", "15 7 * * 1-5")
    assert (bere["morning-briefing"], bere["morning-briefing-check"]) == ("3 7 * * 1-5", "18 7 * * 1-5")
    assert (greg["morning-briefing-weekend"], bere["morning-briefing-weekend"]) == ("0 9 * * 0,6", "3 9 * * 0,6")
    assert "morning-briefing" not in house


def test_a_chosen_briefing_time_is_never_moved_unless_it_clashes(repo):
    household_repo(repo, greg="matrix: {enabled: true}\ncalendar: {enabled: true, person: alex}\n",
                   bere="briefing: {weekdays: '30 6 * * 1-5'}\n")
    runner = FakeRunner(listing=running("bere", "greg", "house"))
    r = rt(repo, runner)
    for n in ("house", "greg"):
        r.slot(n)
    r.ensure_jobs("bere", {**r.load("bere"), **PERSON}, "logos-home-bere")
    jobs = created(runner)
    assert (jobs["morning-briefing"], jobs["morning-briefing-weekend"]) == ("30 6 * * 1-5", "3 9 * * 0,6")


def test_explicit_schedules_in_the_definition_win(repo):
    household_repo(repo)
    runner = FakeRunner(listing=running("bere", "greg", "house"))
    r = rt(repo, runner)
    agent = {**r.load("bere"), **PERSON, "consolidation": {"schedule": "15 4 * * *"},
             "digest": {"schedule": "0 20 * * 5"}, "schedules": {"plan-kinds": "*/30 * * * *"}}
    r.ensure_jobs("bere", agent, "logos-home-bere")
    jobs = created(runner)
    assert (jobs["consolidate"], jobs["weekly-digest"], jobs["plan-kinds"]) == ("15 4 * * *", "0 20 * * 5", "*/30 * * * *")
    assert jobs["mail-calendar"] == "10,25,40,55 * * * *"         # the rest still at its slot


def test_routines_page_shows_the_times_the_jobs_run(repo):
    household_repo(repo, greg="matrix: {enabled: true}\ncalendar: {enabled: true, person: alex}\n",
                   bere="matrix: {enabled: true}\ncalendar: {enabled: true, person: sam}\n")
    r = rt(repo, FakeRunner(listing=running("bere", "greg", "house")))
    r.slot("bere")
    view = dashboard_api.routines_view(r, "bere")
    assert view["digest"] == {"enabled": True, "time": "18:40", "day": 0}
    assert view["briefing"]["weekdays"] == "07:00" and view["briefing"]["runs"] == {"weekdays": "07:03", "weekends": "09:03"}
    assert "runs" not in dashboard_api.routines_view(r, "greg")["briefing"]
    assert dashboard_api.routines_view(r, "greg")["digest"]["time"] == "18:20"


def test_moving_one_briefing_puts_back_the_jobs_of_an_agent_it_moved(repo):
    """greg (earlier slot) moves his weekday briefing away from 07:00: bere's, which went at 07:03 to avoid
    his, now goes at her own 07:00, and her jobs are put back at once (not only her Routines card)."""
    from gateway import agent_runtime as ar
    household_repo(repo, greg="matrix: {enabled: true}\ncalendar: {enabled: true, person: alex}\n",
                   bere="matrix: {enabled: true}\ncalendar: {enabled: true, person: sam}\n")
    runner = FakeRunner(listing=running("bere", "greg", "house"))
    r = rt(repo, runner)
    r.slot("bere")
    before = dashboard_api.briefing_runs(r, "greg")
    assert before["bere"]["weekdays"] == "3 7 * * 1-5" and "greg" not in before
    ar.save_routines(r.env, "greg", {"briefing": {"enabled": True, "weekdays": "30 6 * * 1-5",
                                                  "weekends": "0 9 * * 0,6"}})
    runner.calls.clear()
    assert dashboard_api.refresh_moved_briefings(r, "greg", before) == ["bere"]
    jobs = created(runner)
    assert (jobs["morning-briefing"], jobs["morning-briefing-weekend"]) == ("0 7 * * 1-5", "3 9 * * 0,6")
    assert dashboard_api.routines_view(r, "bere")["briefing"].get("runs") == {"weekends": "09:03"}
    # Nothing moved: nobody else's jobs are touched.
    runner.calls.clear()
    assert dashboard_api.refresh_moved_briefings(r, "greg", dashboard_api.briefing_runs(r, "greg")) == []
    assert created(runner) == {}
