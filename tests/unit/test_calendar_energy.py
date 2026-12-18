"""F52 Energy budget: a calendar that protects your energy (gateway/calendar_service.py).

Alex and Sam share a household; Zed lives in another one. December 2026 starts on a Tuesday: the week of 7 to 13
December runs Monday to Sunday, its weekend is Saturday 12 and Sunday 13.
"""
import datetime as dt
import json

import pytest

pytest.importorskip("vobject")

from tests.unit.test_calendar_service import FakeDAV, cs     # noqa: E402  (the service, loaded from its file)

NOW = dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.timezone.utc)   # Tuesday 1 December
D = dt.date


def people():
    return {"alex": {"label": "Alex", "timezone": "Europe/London", "own": "/alex/personal/",
                     "shared": ["/household/calendar/"]},
            "sam": {"label": "Sam", "timezone": "Europe/London", "own": "/sam/personal/",
                    "shared": ["/household/calendar/"]},
            "zed": {"label": "Zed", "timezone": "Europe/London", "own": "/zed/personal/",
                    "shared": ["/household-b/calendar/"]}}


def agents():
    mine = lambda p: {"path": f"/{p}/personal/", "label": p.capitalize()}
    shared = {"household": {"path": "/household/calendar/", "label": "Household"},
              "other": {"path": "/household/other/", "label": "Other"}}
    return {
        "alex": {"token": "ta", "timezone": "Europe/London", "person": "alex",
                 "full": {"personal": mine("alex"), **shared}, "read": {"sam": mine("sam")}, "busy": {}},
        "sam": {"token": "ts", "timezone": "Europe/London", "person": "sam",
                "full": {"personal": mine("sam"), **shared}, "read": {"alex": mine("alex")}, "busy": {}},
        "household": {"token": "th", "timezone": "Europe/London", "full": dict(shared),
                      "busy": {"alex": {"paths": ["/alex/personal/"], "label": "Alex"},
                               "sam": {"paths": ["/sam/personal/"], "label": "Sam"}}},
        "edit:alex": {"token": "ea", "timezone": "Europe/London", "person": "alex", "editor": True,
                      "full": {"personal": mine("alex"), **shared, "sam": mine("sam")}, "read": {}, "busy": {}},
        "edit:sam": {"token": "es", "timezone": "Europe/London", "person": "sam", "editor": True,
                     "full": {"personal": mine("sam"), **shared, "alex": mine("alex")}, "read": {}, "busy": {}},
        "person:alex": {"token": "ra", "timezone": "Europe/London", "read_only": True,
                        "full": {"personal": mine("alex"), **shared, "sam": mine("sam")}, "read": {}, "busy": {}},
        "zed": {"token": "tz", "timezone": "Europe/London", "person": "zed",
                "full": {"personal": mine("zed"), "household": {"path": "/household-b/calendar/", "label": "Household"}},
                "read": {}, "busy": {}},
    }


@pytest.fixture
def svc():
    dav = FakeDAV()
    dav.cals = {p: {} for p in ("/alex/personal/", "/sam/personal/", "/zed/personal/", "/household/calendar/",
                                "/household/other/", "/household-b/calendar/", "/household-b/other/")}
    return cs.Service(dav, agents(), log=lambda m: None, clock=lambda: NOW, people=people())


def turn_on(svc, who="alex", **rules):
    svc.set_energy(f"edit:{who}" if f"edit:{who}" in svc.agents else who,
                   {"on": True, "rules": {k: ({"n": v} if isinstance(v, int) else v) for k, v in rules.items()}})


def out_ev(day, frm="19:00", to="22:00", tag="normal", tz=cs.ZoneInfo("Europe/London")):
    return {"start": dt.datetime.combine(day, dt.time.fromisoformat(frm), tz),
            "end": dt.datetime.combine(day, dt.time.fromisoformat(to), tz), "all_day": False, "energy": tag}


RULES = cs.energy_defaults()["rules"]
LON = cs.ZoneInfo("Europe/London")
LO, HI = D(2026, 11, 23), D(2027, 1, 10)


def outs(*days, tag="normal", **kw):
    return [cs.outing(out_ev(d, tag=tag, **kw), LON, RULES) for d in days]


def rules_of(found):
    return sorted(b["rule"] for b in found)


# ── the rules, one at a time ────────────────────────────────────────────────────────────────────────────────────

def only(rule, **n):
    r = {k: {"on": k == rule or k == "heavy", "n": v["n"]} for k, v in RULES.items()}
    if n:
        r[rule]["n"] = n["n"]
    return r


def test_outings_a_week():
    found = cs.assess(only("week"), outs(D(2026, 12, 7), D(2026, 12, 9), D(2026, 12, 11)), LO, HI)
    assert found == []                                                  # 3 of 3: full, not over
    found = cs.assess(only("week"), outs(D(2026, 12, 7), D(2026, 12, 9), D(2026, 12, 11), D(2026, 12, 13)), LO, HI)
    assert rules_of(found) == ["week"] and found[0]["total"] == 4
    assert cs.breach_words(found[0]) == "4 this week (7–13 Dec), your budget is 3"
    assert cs.breach_words(found[0], own=False) == "4 this week (7–13 Dec), budget 3"


def test_heavy_counts_double_and_light_half():
    big = cs.outing(out_ev(D(2026, 12, 12), "12:00", "23:00", "heavy"), LON, RULES)
    found = cs.assess(only("week"), outs(D(2026, 12, 7), D(2026, 12, 9)) + [big], LO, HI)
    assert found[0]["total"] == 4                                        # 1 + 1 + 2
    light = outs(D(2026, 12, 8), D(2026, 12, 10), tag="light")
    assert cs.assess(only("week"), outs(D(2026, 12, 7), D(2026, 12, 9)) + light, LO, HI) == []   # 3: within
    found = cs.assess(only("week"), outs(D(2026, 12, 7), D(2026, 12, 9), D(2026, 12, 11)) + light[:1], LO, HI)
    assert cs.breach_words(found[0]).startswith("3½ this week")
    r = {**only("week"), "heavy": {"on": False, "n": 2}}                 # switched off: a big event counts 1
    assert cs.assess(r, outs(D(2026, 12, 7), D(2026, 12, 9)) + [cs.outing(out_ev(D(2026, 12, 12), tag="heavy"), LON, r)], LO, HI) == []


def test_days_in_a_row():
    found = cs.assess(only("row"), outs(D(2026, 12, 10), D(2026, 12, 11), D(2026, 12, 12)), LO, HI)
    assert rules_of(found) == ["row"]
    assert cs.breach_words(found[0]) == "3 days out in a row, Thu–Sat"
    assert cs.assess(only("row"), outs(D(2026, 12, 10), D(2026, 12, 11), D(2026, 12, 13)), LO, HI) == []


def test_a_trip_over_several_days_is_days_out_but_one_outing():
    trip = cs.outing({"start": D(2026, 12, 9), "end": D(2026, 12, 12), "all_day": True, "energy": "heavy"}, LON, RULES)
    assert trip["days"] == [D(2026, 12, 9), D(2026, 12, 10), D(2026, 12, 11)] and trip["weight"] == 2
    found = cs.assess(only("row"), [trip], LO, HI)
    assert cs.breach_words(found[0]) == "3 days out in a row, Wed–Fri"
    assert cs.assess(only("week"), [trip], LO, HI) == []                 # one trip counts 2, not 2 a day


def test_free_weekday_evenings():
    found = cs.assess(only("evenings"), outs(D(2026, 12, 7), D(2026, 12, 8), D(2026, 12, 9), D(2026, 12, 10)), LO, HI)
    assert rules_of(found) == ["evenings"]
    assert cs.breach_words(found[0]) == "only 1 weekday evening free in the week of 7–13 Dec, you keep 2"
    lunches = outs(D(2026, 12, 7), D(2026, 12, 8), D(2026, 12, 9), D(2026, 12, 10), frm="12:00", to="13:00")
    assert cs.assess(only("evenings"), lunches, LO, HI) == []            # a lunch out leaves the evening free


def test_one_day_of_each_weekend_free():
    found = cs.assess(only("weekend"), outs(D(2026, 12, 12), D(2026, 12, 13)), LO, HI)
    assert rules_of(found) == ["weekend"]
    assert cs.breach_words(found[0]) == "out both days of the weekend 12–13 Dec"
    assert cs.assess(only("weekend"), outs(D(2026, 12, 12)), LO, HI) == []


def test_a_quiet_weekend_a_month():
    lo, hi = D(2026, 11, 23), D(2027, 1, 10)
    busy = outs(D(2026, 12, 5), D(2026, 12, 12), D(2026, 12, 19), D(2026, 12, 26))
    assert cs.assess(only("quiet"), busy[:3], lo, hi) == []             # 26–27 is still quiet
    found = cs.assess(only("quiet"), busy, lo, hi)
    assert rules_of(found) == ["quiet"] and cs.breach_words(found[0]) == "no quiet weekend left in December"
    m = cs.month_quiet(RULES, busy[:3], D(2026, 12, 1), D(2026, 12, 1))
    assert m["free_weekends"] == ["2026-12-26"] and m["suggest"] == "2026-12-26" and not m["short"]


def test_recovery_after_a_big_event():
    r = only("recovery")
    big = cs.outing(out_ev(D(2026, 12, 12), "12:00", "23:00", "heavy"), LON, r)
    found = cs.assess(r, [big] + outs(D(2026, 12, 13)), LO, HI)
    assert rules_of(found) == ["recovery"]
    assert cs.breach_words(found[0]) == "out on Sun 13 Dec, too soon after a big event (Sat 12)"
    assert cs.assess(r, [big] + outs(D(2026, 12, 14)), LO, HI) == []


def test_a_rest_day_kept_free():
    rest = cs.outing({"start": D(2026, 12, 12), "end": D(2026, 12, 14), "all_day": True, "energy": "rest"}, LON, RULES)
    assert rest["weight"] == 0 and rest["tag"] == "rest"
    off = {k: {"on": False, "n": v["n"]} for k, v in RULES.items()}     # kept free even with every rule off
    found = cs.assess(off, [rest] + outs(D(2026, 12, 13)), LO, HI)
    assert [cs.breach_words(b) for b in found] == ["Sun 13 Dec is a rest day you kept free"]


def test_what_counts_and_what_is_guessed():
    assert cs.classify({"start": NOW, "end": NOW, "all_day": False}) == ("normal", True)     # untagged timed: a guess
    assert cs.classify({"all_day": True, "start": D(2026, 12, 1), "end": D(2026, 12, 2)}) == ("", False)
    assert cs.classify({"all_day": False, "transparent": True}) == ("", False)
    assert cs.classify({"all_day": False, "energy": "home"}) == ("home", False)
    assert cs.classify({"all_day": True, "energy": "heavy"}) == ("heavy", False)
    assert cs.classify({"all_day": False, "cancelled": True, "energy": "heavy"}) == ("", False)
    assert cs.outing({"start": NOW, "end": NOW + dt.timedelta(hours=1), "all_day": False, "energy": "home"}, LON, RULES) is None


def test_settings_are_checked():
    s = cs.clean_energy({"on": True, "rules": {"week": {"n": 2}, "row": {"on": False}}})
    assert s["on"] and s["rules"]["week"] == {"on": True, "n": 2} and s["rules"]["row"]["on"] is False
    assert s["rules"]["evenings"] == {"on": True, "n": 2}                # the rest from the defaults
    for bad in ({"on": "yes"}, {"rules": {"week": {"n": 0}}}, {"rules": {"week": {"n": 99}}}, {"rules": {"nope": {}}},
                {"rules": {"week": {"n": True}}}, [], {"rules": []}):
        with pytest.raises(cs.Refused):
            cs.clean_energy(bad)
    assert cs.energy_defaults()["on"] is False                          # off until the person switches it on


# ── through the service ─────────────────────────────────────────────────────────────────────────────────────────

def test_off_by_default_nothing_is_said(svc):
    for d in (10, 11, 12):
        out = svc.add_event("alex", "personal", "Out", f"2026-12-{d:02d} 19:00", energy="normal")
    assert "energy_warning" not in out
    assert svc.energy_load("alex", "2026-12-10")["people"][0] == {"person": "Alex", "key": "alex", "on": False}


def test_add_still_saves_and_says_the_warning(svc):
    turn_on(svc)
    for d, title in ((7, "Work drinks"), (10, "Cinema"), (11, "Dinner")):
        assert "energy_warning" not in svc.add_event("alex", "personal", title, f"2026-12-{d:02d} 19:00", energy="normal")
    out = svc.add_event("alex", "personal", "Party", "2026-12-12 20:00", energy="normal")
    assert out["added"]["energy"] == "normal"
    assert out["energy_warning"] == "4 this week (7–13 Dec), your budget is 3; 3 days out in a row, Thu–Sat"
    assert "offer another date" in out["energy_note"] and "They decide" in out["energy_note"]
    assert len(svc.list_events("alex", "2026-12-12")["events"]) == 1     # saved all the same


def test_the_tag_lives_in_the_event_and_can_be_corrected(svc):
    turn_on(svc)
    added = svc.add_event("alex", "personal", "Wedding", "2026-12-12", energy="heavy")["added"]
    ics = next(iter(svc.dav.cals["/alex/personal/"].values()))[0]
    assert "X-LOGOS-ENERGY:heavy" in ics
    ev = svc.list_events("alex", "2026-12-12")["events"][0]
    assert ev["energy"] == "heavy" and "energy_guessed" not in ev
    svc.update_event("alex", added["id"], energy="light")
    assert svc.list_events("alex", "2026-12-12")["events"][0]["energy"] == "light"
    svc.update_event("alex", added["id"], energy="")                     # '' takes the tag off
    assert "energy" not in svc.list_events("alex", "2026-12-12")["events"][0]      # all day, untagged: nothing
    with pytest.raises(cs.Refused):
        svc.add_event("alex", "personal", "x", "2026-12-12", energy="exhausting")


def test_a_phone_event_without_a_tag_is_a_guess_to_confirm(svc):
    turn_on(svc)
    svc.dav.cals["/alex/personal/"]["p.ics"] = (cs.build_event("p@phone", "Book club", dt.datetime(2026, 12, 8, 19, tzinfo=dt.timezone.utc),
                                                              dt.datetime(2026, 12, 8, 21, tzinfo=dt.timezone.utc), False), '"1"')
    svc.dav.n += 1
    ev = svc.list_events("alex", "2026-12-08")["events"][0]
    assert (ev["energy"], ev["energy_guessed"]) == ("normal", True)
    week = svc.energy_load("alex", "2026-12-08")["people"][0]["weeks"][0]
    assert (week["outings"], week["guessed"]) == (1, 1)


def test_a_parcel_delivery_from_an_email_is_not_an_outing():
    """18 Dec: a delivery slot added from an email, with no kind, counted as a guessed outing and broke the week's
    budget. One from an email titled as a delivery or collection counts for nothing; a tag still wins."""
    ev = lambda title, **kw: {**out_ev(D(2026, 12, 8), "14:47", "15:47", tag=""), "title": title, **kw}
    assert cs.classify(ev("Parcel delivery", from_email=True)) == ("", False)
    assert cs.classify(ev("Collection: returned package", from_email=True)) == ("", False)
    assert cs.classify(ev("Parcel delivery")) == ("normal", True)            # on a phone: still asked about
    assert cs.classify(ev("Dentist check-up", from_email=True)) == ("normal", True)
    assert cs.classify(ev("Parcel delivery", from_email=True, energy="friends_out")) == ("friends_out", False)


def test_an_emailed_delivery_slot_takes_nothing_from_the_week(svc):
    turn_on(svc)
    got = svc.propose_event("alex", "personal", "Parcel delivery", "2026-12-08 14:47", "2026-12-08 15:47",
                            source="email from a shop", sender="orders@shop.example", sure=True)
    assert got["automatic"]
    svc.add_event("alex", "personal", "Book club", "2026-12-09 19:00")
    ev = [e for e in svc.list_events("alex", "2026-12-08")["events"] if e["title"] == "Parcel delivery"][0]
    assert "energy" not in ev
    week = svc.energy_load("alex", "2026-12-08")["people"][0]["weeks"][0]
    assert (week["outings"], week["guessed"]) == (1, 1)                   # the book club only
    assert [e["title"] for e in svc.untagged_events("alex")["events"]] == ["Book club"]
    # The same title added by hand is not from an email: still a guess to confirm.
    svc.add_event("alex", "personal", "Parcel delivery", "2026-12-10 10:00")
    assert svc.energy_load("alex", "2026-12-08")["people"][0]["weeks"][0]["outings"] == 2


def test_the_mail_job_tags_a_delivery_as_an_errand(svc):
    turn_on(svc)
    got = svc.propose_event("alex", "personal", "Bin collection", "2026-12-08 07:00", source="email from the council",
                            sender="bins@council.example", energy="errand", sure=True)
    assert got["added"]["energy"] == "errand"
    ev = svc.list_events("alex", "2026-12-08")["events"][0]
    assert ev["energy"] == "errand" and not ev.get("energy_guessed")
    assert svc.energy_load("alex", "2026-12-08")["people"][0]["weeks"][0]["outings"] == 0


def test_household_counts_for_everyone_in_it_and_other_for_no_one(svc):
    # 2 Dec: no "who goes". Household is both of you; your own calendar is you; Other is no one.
    turn_on(svc, "alex")
    turn_on(svc, "sam")
    svc.add_event("alex", "household", "Dinner at friends'", "2026-12-08 19:00", energy="friends_out")
    svc.add_event("alex", "household", "Party", "2026-12-09 19:00", energy="friends_out", who=["alex"])  # who: left out
    svc.add_event("alex", "other", "Cousin's recital", "2026-12-10 19:00", energy="friends_out")
    svc.add_event("alex", "personal", "Drinks", "2026-12-11 19:00", energy="friends_out")
    load = {p["key"]: p["weeks"][0]["outings"] for p in svc.energy_load("household", "2026-12-08")["people"]}
    assert load == {"alex": 2, "sam": 2}            # 12 Dec: the household agent sees Household plans only
    assert svc.energy_load("alex", "2026-12-08", person="alex")["people"][0]["weeks"][0]["outings"] == 3   # alex's own: all


def test_each_kind_is_weighed_by_each_persons_own_weights(svc):
    turn_on(svc, "alex")
    svc.set_energy("edit:alex", {"weights": {"call": "light", "work": "none"}})
    turn_on(svc, "sam")
    for title, kind, day in (("Parcel", "errand", "08"), ("Call mum", "call", "09"), ("Work drinks", "work", "10")):
        svc.add_event("alex", "household", title, f"2026-12-{day} 18:00", f"2026-12-{day} 19:00", energy=kind)
    load = {p["key"]: p["weeks"][0]["outings"] for p in svc.energy_load("household", "2026-12-08")["people"]}
    assert load == {"alex": 0.5, "sam": 2}          # an errand is nothing; alex: a call is light, work nothing
    with pytest.raises(cs.Refused):
        svc.set_energy("edit:alex", {"weights": {"call": "huge"}})
    assert svc.energy_settings("alex")["weights"]["errand"] == "none"


def test_a_long_time_with_friends_counts_as_a_big_event(svc):
    turn_on(svc, "alex", heavy=2)
    svc.add_event("alex", "personal", "Friends over", "2026-12-08 18:00", "2026-12-08 23:30", energy="friends_home")
    svc.add_event("alex", "personal", "Coffee", "2026-12-09 10:00", "2026-12-09 11:30", energy="friends_out")
    load = svc.energy_load("alex", "2026-12-08")["people"][0]
    assert load["weeks"][0]["outings"] == 3          # 5½ hours at ours: big (2), coffee: an outing (1)
    svc.set_energy("edit:alex", {"rules": {"long": {"n": 6}}})
    assert svc.energy_load("alex", "2026-12-08")["people"][0]["weeks"][0]["outings"] == 2


def test_a_household_event_warns_for_each_member(svc):
    turn_on(svc, "alex", week=1)
    turn_on(svc, "sam", week=1)
    svc.add_event("sam", "personal", "Sam's football", "2026-12-08 19:00", energy="normal")
    out = svc.add_event("alex", "household", "Dinner", "2026-12-10 19:00", energy="normal")
    assert "energy_warning" not in out              # 12 Dec: Sam's football is Sam's own; Household alone is 1 of 1
    out = svc.add_event("household", "household", "Lunch", "2026-12-12 12:00", energy="normal")
    assert out["energy_warning"] == ("Alex: 2 this week (7–13 Dec), budget 1; Sam: 2 this week (7–13 Dec), budget 1")


def test_moving_an_event_does_not_count_it_twice(svc):
    turn_on(svc, week=2)
    a = svc.add_event("alex", "personal", "A", "2026-12-07 19:00", energy="normal")["added"]
    svc.add_event("alex", "personal", "B", "2026-12-09 19:00", energy="normal")
    assert "energy_warning" not in svc.update_event("alex", a["id"], start="2026-12-08 19:00")
    assert svc.energy_check("alex", "personal", "2026-12-08 20:00", energy="normal", event_id=a["id"])["fine"]
    assert not svc.energy_check("alex", "personal", "2026-12-10 19:00", energy="normal")["fine"]


def test_energy_check_says_before_saving_and_saves_nothing(svc):
    turn_on(svc, week=1)
    svc.add_event("alex", "personal", "A", "2026-12-07 19:00", energy="normal")
    got = svc.energy_check("alex", "personal", "2026-12-08 19:00")
    assert got["warning"] == "2 this week (7–13 Dec), budget is 1".replace("budget is", "your budget is")
    assert got["counts_as"] == "an outing (a guess: say which)"
    assert svc.energy_check("alex", "personal", "2026-12-08 19:00", energy="home")["fine"]
    assert len(svc.list_events("alex", "2026-12-07", "2026-12-13")["events"]) == 1


def test_find_free_time_keeps_inside_the_budget_then_says_what_else(svc):
    turn_on(svc, week=2, evenings={"on": False}, quiet={"on": False}, weekend={"on": False})
    svc.add_event("alex", "personal", "A", "2026-12-08 19:00", energy="normal")
    svc.add_event("alex", "personal", "B", "2026-12-09 19:00", energy="normal")
    got = svc.find_free_time("alex", "2026-12-10", "2026-12-15", 60, "18:00", "22:00")
    days = [s["from"][:10] for s in got["free"]]
    assert days == ["2026-12-14", "2026-12-15"]                          # the week of 7–13 is full
    assert [s["from"][:10] for s in got["also_possible"]][:2] == ["2026-12-10", "2026-12-11"]
    assert "3 this week (7–13 Dec), your budget is 2" in got["also_possible"][0]["over"]
    assert "energy budget of Alex" in got["energy"]
    light = svc.find_free_time("alex", "2026-12-10", "2026-12-10", 60, "18:00", "22:00", energy="light")
    assert "also_possible" in light and not light["free"]                # 2½ is still over 2


def test_find_free_time_is_unchanged_without_a_budget(svc):
    got = svc.find_free_time("alex", "2026-12-10", "2026-12-10", 60, "18:00", "22:00")
    assert "also_possible" not in got and "energy" not in got and len(got["free"]) == 1


def test_household_agent_plans_within_both_budgets_seeing_counts_only(svc):
    turn_on(svc, "alex", week=1)
    turn_on(svc, "sam")
    svc.add_event("alex", "personal", "Secret surprise party planning", "2026-12-08 19:00", energy="normal")
    svc.add_event("alex", "household", "Family dinner", "2026-12-09 19:00", energy="normal")
    got = svc.find_free_time("household", "2026-12-10", "2026-12-10", 60, "18:00", "22:00")
    # 12 Dec: only the Household dinner counts for Alex (1 + the new one = 2 of 1), not the personal event
    assert got["free"] == [] and got["also_possible"][0]["over"].startswith("Alex: 2 this week")
    load = svc.energy_load("household", "2026-12-08")
    text = json.dumps(load)
    assert "Secret" not in text and "counted" not in text                # counts, never titles
    assert {p["key"] for p in load["people"]} == {"alex", "sam"}
    alex = next(p for p in load["people"] if p["key"] == "alex")
    assert alex["weeks"][0]["outings"] == 1 and alex["counts"] == "shared plans only"   # 12 Dec: her own calendar is hers
    own = svc.energy_load("alex", "2026-12-08", person="alex")["people"][0]
    assert own["counted"][0]["title"] == "Secret surprise party planning"
    other = svc.energy_load("sam", "2026-12-08", person="alex")["people"][0]
    assert "counted" not in other                                       # Sam's agent: Alex's counts only


def test_another_household_sees_nothing(svc):
    turn_on(svc)
    with pytest.raises(cs.Refused):
        svc.energy_load("zed", "2026-12-08", person="alex")
    assert [p["key"] for p in svc.energy_load("zed", "2026-12-08")["people"]] == ["zed"]


def test_the_month_and_its_quiet_weekends(svc):
    turn_on(svc)
    for d in (5, 12, 19):
        svc.add_event("alex", "personal", "Out", f"2026-12-{d:02d} 19:00", energy="normal")
    month = svc.energy_load("alex", "2026-12-01", "month")["people"][0]
    assert [w["from"] for w in month["weeks"]][:2] == ["2026-11-30", "2026-12-07"] and len(month["weeks"]) == 5
    m = month["months"][0]
    assert (m["name"], m["free_weekends"], m["suggest"]) == ("December", ["2026-12-26"], "2026-12-26")
    kept = svc.protect_rest("alex", "2026-12-26", "2026-12-27")["kept_free"]
    assert kept["energy"] == "rest" and kept["title"] == "Rest days"
    m = svc.energy_load("alex", "2026-12-01", "month")["people"][0]["months"][0]
    assert m["kept_weekends"] == ["2026-12-26"] and m["suggest"] == ""
    out = svc.add_event("alex", "personal", "Boxing Day drinks", "2026-12-26 19:00", energy="normal")
    assert "Sat 26 Dec is a rest day you kept free" in out["energy_warning"]
    assert "no quiet weekend left in December" in out["energy_warning"]
    with pytest.raises(cs.Refused):
        svc.protect_rest("household", "2026-12-26")                      # a person's own calendar only


def test_only_the_person_changes_their_numbers_and_an_agent_only_suggests(svc):
    with pytest.raises(cs.Refused):
        svc.set_energy("alex", {"on": True})                             # their agent: never
    with pytest.raises(cs.Refused):
        svc.set_energy("person:alex", {"on": True})                      # the read-only key: never
    got = svc.set_energy("edit:alex", {"on": True, "rules": {"week": {"n": 4}}})
    assert got["on"] and got["rules"]["week"]["n"] == 4 and got["by"] == "alex"
    assert [m["key"] for m in got["members"]] == ["alex", "sam"]
    sug = svc.suggest_energy("alex", {"week": {"n": 2}}, "Last week felt too full")
    assert "Nothing changed" in sug["note"]
    seen = svc.energy_settings("alex")
    assert seen["rules"]["week"]["n"] == 4 and seen["suggestion"]["why"] == "Last week felt too full"
    with pytest.raises(cs.Refused):
        svc.suggest_energy("household", {"week": {"n": 2}})              # not a person's own agent
    with pytest.raises(cs.Refused):
        svc.suggest_energy("alex", {"week": {"n": 99}})
    used = svc.set_energy("edit:alex", suggestion="use")
    assert used["rules"]["week"]["n"] == 2 and used["suggestion"] is None
    svc.suggest_energy("alex", {"week": {"n": 5}}, "Felt fine")
    assert svc.set_energy("edit:alex", suggestion="dismiss")["rules"]["week"]["n"] == 2


def test_drafts_keep_what_they_take(svc):
    turn_on(svc, week=1)
    svc.add_event("alex", "personal", "A", "2026-12-07 19:00", energy="normal")
    d = svc.propose_event("alex", "personal", "Concert", "2026-12-10 20:00", source="your screenshot", energy="heavy")["draft"]
    assert d["energy"] == "heavy"
    added = svc.accept_draft("alex", d["id"])["added"]
    assert added["energy"] == "heavy" and added["energy_warning"].startswith("3 this week")


def test_the_new_tools_over_rpc(svc):
    turn_on(svc)
    call = lambda agent, name, args: json.loads(cs.handle_rpc(svc, agent, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                                                           "params": {"name": name, "arguments": args}})["result"]["content"][0]["text"])
    assert call("alex", "energy_load", {"start": "2026-12-08"})["people"][0]["on"]
    assert call("alex", "energy_check", {"calendar": "personal", "start": "2026-12-08 19:00", "energy": "light"})["fine"]
    assert call("alex", "protect_rest", {"start": "2026-12-19"})["kept_free"]["title"] == "Rest day"
    res = cs.handle_rpc(svc, "alex", {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                      "params": {"name": "set_energy", "arguments": {"settings": {"on": False}}}})["result"]
    assert res["isError"]                                                 # an agent cannot, even by asking directly
    names = {t["name"] for t in cs.TOOLS}
    assert {"energy_settings", "set_energy"}.isdisjoint(names)           # the person's own, never an agent's tools


def test_an_agent_fills_in_what_kind_of_plan_only_where_nothing_is_said(svc):
    # 2 Dec: saved without a kind, the agent fills it in from the title and location; never over a choice.
    a = svc.add_event("alex", "personal", "Dinner with Jo", "2026-12-08 19:00", location="Bistro")["added"]
    svc.add_event("alex", "personal", "Gym", "2026-12-09 07:00", energy="errand")
    svc.add_event("alex", "household", "Friends over", "2026-12-10 19:00")
    svc.add_event("alex", "other", "Cousin's recital", "2026-12-11 19:00")
    peek = svc.untagged_events("alex", peek=True)
    assert peek["waiting"] == 1 and peek["fingerprint"]
    (one,) = svc.untagged_events("alex")["events"]
    assert (one["id"], one["title"], one["location"]) == (a["id"], "Dinner with Jo", "Bistro")
    assert [e["title"] for e in svc.untagged_events("household")["events"]] == ["Friends over"]
    assert svc.set_kind("alex", a["id"], "date")["kind"] == "date"
    assert svc.untagged_events("alex", peek=True) == {"waiting": 0, "fingerprint": ""}
    with pytest.raises(cs.Refused, match="already"):
        svc.set_kind("alex", a["id"], "work")                           # never over what is said
    with pytest.raises(cs.Refused):
        svc.set_kind("alex", a["id"].replace("personal", "household"), "date")   # not a calendar it fills in
    with pytest.raises(cs.Refused):
        svc.set_kind("alex", a["id"], "party")


def test_a_repeating_event_gets_its_kind_as_a_whole(svc):
    r = svc.add_event("alex", "personal", "Pottery class", "2026-12-07 18:00", repeat="weekly", until="2027-01-31")["added"]
    svc.set_kind("alex", r["id"], "friends_out")
    week = [e for e in svc.list_events("alex", "2026-12-07", "2026-12-20")["events"] if e["title"] == "Pottery class"]
    assert len(week) == 2 and all(e["energy"] == "friends_out" and not e.get("energy_guessed") for e in week)


def test_other_shows_no_kind_of_plan_and_never_warns(svc):
    # 2 Dec: no energy line for Other: its events are not counted, guessed or asked about.
    turn_on(svc, "alex", week=1)
    svc.add_event("alex", "personal", "Dinner", "2026-12-08 19:00", energy="friends_out")
    svc.add_event("alex", "other", "Train tickets", "2026-12-09 19:00")
    got = {e["title"]: e for e in svc.list_events("alex", "2026-12-07", "2026-12-13")["events"]}
    assert "energy" not in got["Train tickets"] and "energy_guessed" not in got["Train tickets"]
    assert got["Dinner"]["energy"] == "friends_out"
    assert not svc.energy_check("alex", "other", "2026-12-10 19:00").get("warning")


def test_time_off_the_budget_counts_for_nothing(svc):
    """9 Dec: a holiday or visitors, marked off: what happens on those days breaks no rule and the week says so."""
    turn_on(svc)
    for d in (7, 8, 10, 11):
        svc.add_event("alex", "personal", "Out", f"2026-12-{d:02d} 19:00", energy="normal")
    week = lambda: svc.energy_load("alex", "2026-12-07", "week")["people"][0]
    assert week()["weeks"][0]["over"] and week()["over"]
    st = svc.set_energy("edit:alex", {"off": [{"from": "2026-12-07", "to": "2026-12-13"}]})
    assert st["off"] == [{"from": "2026-12-07", "to": "2026-12-13"}]
    w = week()
    assert w["over"] == [] and w["weeks"][0]["outings"] == 0 and len(w["weeks"][0]["off_days"]) == 7
    assert "energy_warning" not in svc.add_event("alex", "personal", "More", "2026-12-12 19:00", energy="normal")
    # part of a week: only the days outside it count
    svc.set_energy("edit:alex", {"off": [{"from": "2026-12-07", "to": "2026-12-08"}]})
    w = week()["weeks"][0]
    assert w["outings"] == 3 and w["off_days"] == ["2026-12-07", "2026-12-08"]
    # other settings leave it alone; an empty list clears it; nonsense is refused
    assert svc.set_energy("edit:alex", {"rules": {"week": {"n": 5}}})["off"] == [{"from": "2026-12-07", "to": "2026-12-08"}]
    for bad in ([{"from": "2026-12-09", "to": "2026-12-08"}], [{"from": "soon", "to": "later"}], "december",
                [{"from": "2026-01-01", "to": "2027-06-01"}]):
        with pytest.raises(cs.Refused):
            svc.set_energy("edit:alex", {"off": bad})
    assert svc.set_energy("edit:alex", {"off": []})["off"] == []


def test_a_week_says_its_free_evenings_against_what_you_keep(svc):
    turn_on(svc, evenings=3)
    for d in (7, 8, 9):
        svc.add_event("alex", "personal", "Out", f"2026-12-{d:02d} 19:00", energy="light")
    w = svc.energy_load("alex", "2026-12-07", "week")["people"][0]["weeks"][0]
    assert (w["free_evenings"], w["evenings_aim"], w["evenings_short"]) == (2, 3, True)
    turn_on(svc, evenings={"on": False})
    w = svc.energy_load("alex", "2026-12-07", "week")["people"][0]["weeks"][0]
    assert w["evenings_aim"] is None and not w["evenings_short"]


def test_fewer_outings_while_an_event_type_is_on(svc):
    """9 Dec: an event type of the person's own lowers the budget while it is on; its name is theirs alone."""
    svc.dav.cals["/alex/cycle/"] = {}
    svc.agents["edit:alex"]["full"]["cycle"] = {"path": "/alex/cycle/", "label": "Cycle", "extra": True, "owner": "alex"}
    turn_on(svc)
    turn_on(svc, "sam")
    st = svc.set_energy("edit:alex", {"during": {"cycle": 1}})
    assert st["during"] == {"cycle": 1} and st["types"] == [{"key": "cycle", "name": "Cycle"}]
    svc.add_event("edit:alex", "cycle", "On", "2026-12-08", "2026-12-10")         # Tue 8 to Thu 10, all day
    assert "energy_warning" not in svc.add_event("alex", "personal", "Dinner", "2026-12-08 19:00", energy="normal")
    out = svc.add_event("alex", "personal", "Cinema", "2026-12-10 19:00", energy="normal")
    assert out["energy_warning"] == "2 outings during Cycle (8–10 Dec), you keep it to 1"
    assert "energy_warning" not in svc.add_event("alex", "personal", "Later", "2026-12-12 12:00", "2026-12-12 13:00", energy="normal")
    me = svc.energy_load("alex", "2026-12-07", "week")["people"][0]
    assert me["weeks"][0]["over"] and "during Cycle" in me["weeks"][0]["during"] and any("Cycle" in w for w in me["over"])
    # 12 Dec: someone else sees none of it: not over, no type's name (her own calendar and types are hers)
    seen = [p for p in svc.energy_load("sam", "2026-12-07", "week")["people"] if p["key"] == "alex"][0]
    assert not seen["over"] and not seen["weeks"][0].get("over") and "Cycle" not in json.dumps(seen)
    # a household event on those days warns Alex's side only if the shared plans alone go over
    out = svc.add_event("sam", "household", "Friends over", "2026-12-09 19:00", energy="normal")
    assert "energy_warning" not in out
    for bad in ({"cycle": 9}, {"Not A Key": 1}, ["cycle"], {"cycle": True}):
        with pytest.raises(cs.Refused):
            svc.set_energy("edit:alex", {"during": bad})
    assert svc.set_energy("edit:alex", {"during": {}})["during"] == {}


def test_another_persons_own_calendar_never_counts_or_makes_them_over(svc):
    """12 Dec: someone else's budget is theirs; only the Household plans count towards it."""
    turn_on(svc, "alex", week=1)
    turn_on(svc, "sam", week=1)
    for d in (7, 8, 9):
        svc.add_event("sam", "personal", "Sam's own", f"2026-12-{d:02d} 19:00", energy="normal")
    seen = svc.energy_load("alex", "2026-12-07", person="sam")["people"][0]
    assert seen["counts"] == "shared plans only" and seen["weeks"][0]["outings"] == 0 and seen["over"] == []
    assert "Sam's own" not in json.dumps(seen) and "counted" not in seen
    mine = svc.energy_load("sam", "2026-12-07", person="sam")["people"][0]       # Sam's own agent sees it all
    assert mine["weeks"][0]["outings"] == 3 and mine["over"] and "counts" not in mine


def test_shared_plans_count_for_both_people(svc):
    turn_on(svc, "alex", week=1)
    turn_on(svc, "sam", week=1)
    svc.add_event("alex", "household", "Dinner", "2026-12-08 19:00", energy="normal")
    svc.add_event("alex", "household", "Cinema", "2026-12-09 19:00", energy="normal")
    by = lambda who: {p["key"]: p for p in svc.energy_load(who, "2026-12-07")["people"]}
    for who in ("alex", "household"):
        got = by(who)
        assert got["alex"]["weeks"][0]["outings"] == 2 and got["sam"]["weeks"][0]["outings"] == 2
        assert got["alex"]["over"] and got["sam"]["over"]
    assert "counts" not in by("alex")["alex"] and by("alex")["sam"]["counts"] == "shared plans only"
    assert by("household")["alex"]["counts"] == "shared plans only"


def test_the_warning_for_someone_else_follows_the_same_rule(svc):
    turn_on(svc, "alex", week=2)
    turn_on(svc, "sam", week=2)
    for d in (7, 8, 9):
        svc.add_event("sam", "personal", "Sam's own", f"2026-12-{d:02d} 19:00", energy="normal")
    out = svc.add_event("alex", "household", "Dinner", "2026-12-10 19:00", energy="normal")
    assert "energy_warning" not in out              # Sam has 4 in all, but 1 of 2 shared
    svc.add_event("alex", "household", "Lunch", "2026-12-11 12:00", energy="normal")
    out = svc.add_event("alex", "household", "Brunch", "2026-12-12 11:00", energy="normal")
    assert "Sam: 3 this week" in out["energy_warning"] and "Sam's own" not in out["energy_warning"]
    # the check agrees, and an event in Sam's own calendar never warns Alex's agent about Sam
    assert not svc.energy_check("alex", "household", "2026-12-13 12:00", energy="normal")["fine"]
    assert svc.energy_check("edit:alex", "sam", "2026-12-13 12:00", energy="normal")["fine"]


def test_find_free_time_never_shows_someones_own_calendar_to_another_agent(svc):
    """12 Dec: also_possible for the household agent counts shared plans only; Alex's own agent still counts all."""
    turn_on(svc, "alex", week=2)
    for d in (7, 8):
        svc.add_event("alex", "personal", "Alex's own", f"2026-12-{d:02d} 19:00", energy="normal")
    got = svc.find_free_time("household", "2026-12-10", "2026-12-10", 60, "18:00", "22:00")
    assert got["free"] and "also_possible" in got and not got["also_possible"]     # 0 shared: inside the budget
    assert "Alex's own" not in json.dumps(got)
    mine = svc.find_free_time("alex", "2026-12-10", "2026-12-10", 60, "18:00", "22:00")
    assert mine["free"] == [] and mine["also_possible"][0]["over"].startswith("3 this week")


def test_the_agent_changes_a_kind_itself_when_told():
    """18 Dec: told "that's a delivery", the agent said it was worth noting for whoever maintains the job."""
    from pathlib import Path
    rules = " ".join((Path(__file__).resolve().parents[2] / "souls" / "_shared" / "calendar.md").read_text().split())
    assert "When your person says an event is not an outing" in rules
    assert "change its kind yourself: `update_event` with `energy`" in rules
    assert "Never tell them to report it" in rules
