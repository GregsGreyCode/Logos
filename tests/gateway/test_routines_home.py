"""The one Routines page's listing (GET /api/v2/routines, gateway/routines_api.handle_all, 7 Dec): whose routines a
person sees follows the Activity timeline's rule, and an admin's view of someone else's agent names nothing they chose.
Made-up people and agents (the two households of test_admin_capabilities)."""
from __future__ import annotations

import os

from gateway import routines as ro
from gateway import routines_api
from tests.gateway.test_admin_capabilities import ANN, BOB, GARY, SAM, hit, two  # noqa: F401  (two: a fixture)

ROUTES = [("GET", routines_api.ALL_PATH, routines_api.handle_all)]
LISTING = """
  aaaaaaaaaaaa [active]
    Name:      morning-briefing
    Schedule:  0 7 * * 1-5
    Last run:  2026-12-04T07:00:05  ok
  bbbbbbbbbbbb [paused]
    Name:      plant-watering
    Schedule:  every day at 18:00
    Last run:  2026-12-04T18:00:02  error
"""


def _tea(agent):
    st = ro.Store(dict(os.environ), agent)
    a = st.create({"name": "Tea time", "trigger": {"kind": "phrase", "phrases": ["tea time"]},
                   "steps": [{"kind": "wait", "seconds": 180}, {"kind": "say", "text": "Your teas are ready"}]},
                  {"kind": "person", "name": agent})
    rid = st.run_start(a["id"], "speaker", "phrase", a["steps"])
    st.run_step(a["id"], rid, 0, "done")
    st.run_step(a["id"], rid, 1, "failed", "there was nowhere to say it")
    return a


def _names(out):
    return {a["name"]: a for a in out["agents"]}


def test_a_member_sees_their_own_agent_and_the_households_and_no_one_elses(two):
    _tea("bob")
    _tea("ann")
    s, out = hit(ROUTES, BOB, "GET", "/api/v2/routines")
    assert s == 200
    seen = _names(out)
    assert set(seen) == {"bob", "household"}                      # not Ann's: Bob is no admin
    assert seen["bob"]["yours"] and seen["household"]["yours"] and seen["household"]["household"]
    tea = seen["bob"]["spoken"][0]
    assert tea["name"] == "Tea time" and tea["trigger"]["phrases"] == ["tea time"]
    assert tea["last"]["steps"][1]["outcome"] == "failed" and "runs" not in tea


def test_an_admin_sees_the_others_agents_of_their_household_without_what_was_chosen(two):
    _tea("bob")
    s, out = hit(ROUTES, ANN, "GET", "/api/v2/routines")      # Ann: household admin of "household"
    seen = _names(out)
    assert s == 200 and set(seen) == {"ann", "bob", "household"}   # never the other household's
    assert not seen["bob"]["yours"] and seen["ann"]["yours"]
    tea = seen["bob"]["spoken"][0]
    assert set(tea) == {"id", "enabled", "steps", "last"}         # no name, no phrases, no words
    assert [s["kind"] for s in tea["steps"]] == ["wait", "say"] and tea["last"]["steps"][0]["outcome"] == "done"
    assert set(_names(hit(ROUTES, SAM, "GET", "/api/v2/routines")[1])) == {"sam", "tom", "household-rivers"}
    assert set(_names(hit(ROUTES, GARY, "GET", "/api/v2/routines")[1])) >= {"ann", "bob", "sam", "tom", "household"}


def test_jobs_someone_asked_for_are_not_named_to_an_admin(two):
    two.runtime.sbx = lambda name, cmd: LISTING
    seen = _names(hit(ROUTES, ANN, "GET", "/api/v2/routines")[1])
    own = {j["name"]: j for j in seen["ann"]["timed"]["jobs"]}
    assert own["plant-watering"]["label"] == "plant-watering" and own["plant-watering"]["last_ok"] is False
    other = seen["bob"]["timed"]["jobs"]
    assert sorted(j["label"] for j in other) == sorted(["Morning briefing (weekdays)", routines_api.ASKED_FOR])
    assert all(j["name"] in ("", "morning-briefing") for j in other)


def test_an_agent_that_does_not_answer_still_lists_its_spoken_routines(two):
    _tea("bob")
    seen = _names(hit(ROUTES, BOB, "GET", "/api/v2/routines")[1])
    assert seen["bob"]["timed"]["jobs"] is None and len(seen["bob"]["spoken"]) == 1
