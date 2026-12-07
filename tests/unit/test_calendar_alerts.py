"""Event alerts and reminders, sent by Logos at their time (2 Dec; gateway/calendar_alerts.py)."""
import asyncio
import datetime as dt
import json
from zoneinfo import ZoneInfo

from gateway import calendar_alerts as ca

TZ = ZoneInfo("Europe/London")
NOW = dt.datetime(2026, 12, 2, 15, 0, tzinfo=TZ).timestamp()


def ev(**kw):
    return {"id": "personal/a.ics", "calendar": "personal", "title": "Dentist", "start": "2026-12-02 15:30",
            "end": "2026-12-02 16:30", "all_day": False, "alert": 30, **kw}


def keys(events, user="bela", since=NOW - 30, now=NOW):
    return [k for k, _, _ in ca.due(events, user, since, now, TZ)]


def test_an_alert_is_due_once_its_time_has_come():
    assert keys([ev()]) == ["personal/a.ics|2026-12-02 15:30|30"]          # 15:30 - 30 min = now
    assert keys([ev()], since=NOW, now=NOW + 30) == []                        # already past the window
    assert keys([ev(alert=10)]) == []                                         # not yet: 15:20
    assert keys([ev(alert=None)]) == [] and keys([ev(busy=True)]) == []


def test_a_reminder_rings_at_its_time_and_a_late_one_is_dropped():
    r = ev(start="2026-12-02 15:00", alert=0, reminder=True)
    assert len(keys([r])) == 1
    assert keys([r], since=NOW - 3600, now=NOW + ca.LATE_SECONDS + 60) == []   # Logos was down: not sent late


def test_whose_alert_it_is():
    shared = ev(calendar="household", id="household/b.ics", who=["bela"])
    assert keys([shared], "gary") and keys([shared], "bela")                  # Household: always both of them
    going = ev(calendar="other", id="other/c.ics", who=["bela"])
    assert keys([going], "bela") and not keys([going], "gary")                # only who goes
    assert not keys([ev(calendar="gary", id="gary/d.ics")], "bela")           # another person's: theirs to ring
    assert not keys([ev(calendar="birthdays", id="birthdays/e.ics")], "bela")


def test_the_alert_says_what_and_when():
    m = ca.message(ev(), dt.datetime(2026, 12, 2, 15, 30, tzinfo=TZ), NOW)
    assert m == {"title": "Dentist", "body": "In 30 min, at 15:30", "link": "#/calendar/day/2026-12-02",
                 "room": "cal-personal/a.ics"}
    assert ca.message(ev(), dt.datetime(2026, 12, 2, 16, 0, tzinfo=TZ), NOW)["body"] == "In 1 hour, at 16:00"
    assert ca.message(ev(reminder=True), dt.datetime(2026, 12, 2, 15, 0, tzinfo=TZ), NOW)["body"] == "Reminder · 15:00"
    assert ca.message(ev(all_day=True), dt.datetime(2026, 12, 3, 0, 0, tzinfo=TZ), NOW)["body"] == "Tomorrow, all day"


class Store:
    def __init__(self, folder):
        self.folder = folder

    def usernames(self):
        return ["bela", "gary"]


def test_check_once_sends_each_alert_once_and_remembers_across_restarts(tmp_path, monkeypatch):
    from gateway import agent_chat, push
    from gateway.auth import db as auth_db
    import gateway.dashboard_api as dash
    sent = []

    async def send_to(app, username, group, message):
        sent.append((username, group, message["title"]))
        return 1

    async def visible(request, username):
        return {"x": {}}
    monkeypatch.setattr(push, "send_to", send_to)
    monkeypatch.setattr(dash, "_visible_agents", visible)
    monkeypatch.setattr(agent_chat, "runtime_of", lambda b: object())
    monkeypatch.setattr(auth_db, "get_user_by_username", lambda u: {"id": 1, "status": "active"})
    events = {"bela": [ev(start="2026-12-02 15:00", alert=0, reminder=True, title="Test")],
              "gary": [ev(calendar="other", id="other/b.ics", who=["bela"])]}
    monkeypatch.setattr(ca, "events_for", lambda rt, agents, u, now: (events[u], TZ, []))
    app = {"push_store": Store(tmp_path)}
    assert asyncio.run(ca.check_once(app, NOW)) == 1
    assert sent == [("bela", "calendar_alerts", "Test")]                      # Gary is not going to the one in Other
    assert asyncio.run(ca.check_once(app, NOW + 20)) == 0                     # sent once
    kept = json.loads((tmp_path / "calendar-alerts.json").read_text())
    assert kept["last"] == NOW + 20 and len(kept["sent"]) == 1
    fresh = {"push_store": Store(tmp_path)}                                   # the dashboard restarted
    assert asyncio.run(ca.check_once(fresh, NOW + 40)) == 0 and len(sent) == 1


class OneStore(Store):
    def usernames(self):
        return ["bela"]


def _clocked(folder, monkeypatch, calendar, calendars=(), down=()):
    """check_once with the real events_for over a fake calendar (events by start date, as the service reads them)."""
    from gateway import agent_chat, home, push
    from gateway.auth import db as auth_db
    import gateway.dashboard_api as dash
    sent, reads = [], []

    async def send_to(app, username, group, message):
        sent.append((username, message["title"], message["body"]))
        return 1

    async def visible(request, username):
        return {"x": {"owners": [username], "definition": {"timezone": "Europe/London"}}}

    def calendar_range(runtime, agent, definition, username, start, end, post=None):
        reads.append((start, end))
        if down:
            return {"error": "calendar_unavailable", "message": "restarting"}
        return {"events": [e for e in calendar if start <= e["start"][:10] <= end], "calendars": calendars}
    monkeypatch.setattr(push, "send_to", send_to)
    monkeypatch.setattr(dash, "_visible_agents", visible)
    monkeypatch.setattr(agent_chat, "runtime_of", lambda b: object())
    monkeypatch.setattr(auth_db, "get_user_by_username", lambda u: {"id": 1, "status": "active"})
    monkeypatch.setattr(home, "calendar_range", calendar_range)
    folder.mkdir(exist_ok=True)
    return {"push_store": OneStore(folder)}, sent, reads


def _run_clock(app, start, stop, step=ca.CHECK_SECONDS):
    """A fake clock: a check every ``step`` seconds from ``start`` to ``stop``; the times something was sent."""
    fired, t = [], start
    while t <= stop:
        if asyncio.run(ca.check_once(app, t)):
            fired.append(t)
        t += step
    return fired


def test_an_alert_two_days_ahead_rings_at_its_time(tmp_path, monkeypatch):
    """4 Dec: only today and tomorrow were read, so an alert set two days before never rang."""
    party = ev(id="personal/p.ics", title="Party", start="2026-12-04 15:00", end="2026-12-04 18:00", alert=2 * 1440)
    app, sent, reads = _clocked(tmp_path, monkeypatch, [party])
    assert _run_clock(app, NOW - 300, NOW + 300) == [NOW]              # 2 Dec 14:55 to 15:05; its time is 15:00
    assert sent == [("bela", "Party", "Fri 4 Dec at 15:00")]
    assert reads[0] == ("2026-12-01", "2026-12-10")                   # yesterday to a week and a day ahead


def test_an_alert_a_week_ahead_rings_at_its_time_and_once(tmp_path, monkeypatch):
    trip = ev(id="personal/t.ics", title="Trip", start="2026-12-09 15:00", end="2026-12-09 18:00", alert=7 * 1440)
    app, sent, _ = _clocked(tmp_path, monkeypatch, [trip])
    assert _run_clock(app, NOW - 120, NOW + 120) == [NOW]
    assert sent == [("bela", "Trip", "Wed 9 Dec at 15:00")]
    assert _run_clock(app, NOW + 150, NOW + 3600, step=600) == []      # never twice


def test_a_day_ahead_says_tomorrow(tmp_path, monkeypatch):
    dinner = ev(id="personal/d.ics", title="Dinner", start="2026-12-03 19:00", alert=1440)
    app, sent, _ = _clocked(tmp_path, monkeypatch, [dinner])
    at = NOW + 4 * 3600                                               # 2 Dec 19:00
    assert _run_clock(app, at - 60, at + 60) == [at]
    assert sent == [("bela", "Dinner", "Tomorrow at 19:00")]


def test_a_long_alert_missed_while_down_comes_a_little_late_never_much_later(tmp_path, monkeypatch):
    trip = ev(id="personal/t.ics", title="Trip", start="2026-12-09 15:00", end="2026-12-09 18:00", alert=7 * 1440)
    app, sent, _ = _clocked(tmp_path / "a", monkeypatch, [trip])
    asyncio.run(ca.check_once(app, NOW - 3600))                       # a look an hour before; then Logos was down
    assert asyncio.run(ca.check_once(app, NOW + 5 * 3600)) == 1       # five hours late: still nearly a week's notice
    app, sent, _ = _clocked(tmp_path / "b", monkeypatch, [trip])
    asyncio.run(ca.check_once(app, NOW - 3600))
    assert asyncio.run(ca.check_once(app, NOW + 3 * 86400)) == 0      # three days late: dropped
    short = ev(start="2026-12-02 15:30", alert=30)                    # 30 minutes ahead: 15 minutes late at most
    assert keys([short], since=NOW - 3600, now=NOW + 20 * 60) == []
    assert keys([short], since=NOW - 3600, now=NOW + 10 * 60) == ["personal/a.ics|2026-12-02 15:30|30"]


def test_an_event_type_of_theirs_alerts_and_one_only_seen_does_not():
    """7 Dec review: an alert in an event type (a further calendar, keyed by its own name) never rang."""
    training = ev(calendar="training-ab12", id="training-ab12/t.ics")
    assert keys([training]) == []                                             # not one of theirs
    assert [k for k, _, _ in ca.due([training], "bela", NOW - 30, NOW, TZ, ("training-ab12",))] == [
        "training-ab12/t.ics|2026-12-02 15:30|30"]


def test_their_own_and_shared_event_types_are_read_from_the_calendar_list(tmp_path, monkeypatch):
    calendars = [{"key": "personal", "name": "Your own calendar"},
                 {"key": "training-ab12", "name": "Training", "extra": True, "mine": True},
                 {"key": "choir-cd34", "name": "Choir", "extra": True, "shared": True},
                 {"key": "climbing-ef56", "name": "Climbing", "extra": True}]          # only seen: never rings
    evs = [ev(calendar=k, id=f"{k}/a.ics", title=k) for k in ("training-ab12", "choir-cd34", "climbing-ef56")]
    app, sent, _ = _clocked(tmp_path, monkeypatch, evs, calendars)
    assert asyncio.run(ca.check_once(app, NOW)) == 2
    assert sorted(t for _, t, _ in sent) == ["choir-cd34", "training-ab12"]


def test_an_alert_due_while_the_calendar_was_down_is_sent_at_the_next_look(tmp_path, monkeypatch):
    """7 Dec review: the calendar service restarts (an event type added); the 15:00 look could not read it."""
    down = [True]
    r = ev(start="2026-12-02 15:00", alert=0, reminder=True, title="Call school")
    app, sent, _ = _clocked(tmp_path, monkeypatch, [r], down=down)
    assert asyncio.run(ca.check_once(app, NOW - 30)) == 0
    assert asyncio.run(ca.check_once(app, NOW)) == 0                         # due now, but not read
    down.clear()
    assert asyncio.run(ca.check_once(app, NOW + 30)) == 1 and sent[0][1] == "Call school"
    assert asyncio.run(ca.check_once(app, NOW + 60)) == 0 and len(sent) == 1  # once


def test_a_phone_alert_that_failed_is_tried_again_a_few_times(tmp_path, monkeypatch):
    from gateway import push
    r = ev(start="2026-12-02 15:00", alert=0, reminder=True, title="Call school")
    app, sent, _ = _clocked(tmp_path, monkeypatch, [r])
    real, fails = push.send_to, [1]

    async def flaky(app_, username, group, message):
        if fails:
            fails.pop()
            raise RuntimeError("push service")
        return await real(app_, username, group, message)
    monkeypatch.setattr(push, "send_to", flaky)
    assert asyncio.run(ca.check_once(app, NOW)) == 0
    assert asyncio.run(ca.check_once(app, NOW + 30)) == 1 and len(sent) == 1
    assert asyncio.run(ca.check_once(app, NOW + 60)) == 0
    # one that always fails is given up after SEND_TRIES, not tried every look until it is too late
    app, sent, _ = _clocked(tmp_path / "b", monkeypatch, [r])
    tries = []

    async def broken(app_, username, group, message):
        tries.append(1)
        raise RuntimeError("push service")
    monkeypatch.setattr(push, "send_to", broken)
    _run_clock(app, NOW, NOW + 600)
    assert len(tries) == ca.SEND_TRIES
