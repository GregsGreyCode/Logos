"""Event alerts and reminders, sent by Logos at their time (Mira, 2 Dec; gateway/calendar_alerts.py)."""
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


def keys(events, user="bere", since=NOW - 30, now=NOW):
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
    shared = ev(calendar="household", id="household/b.ics", who=["bere"])
    assert keys([shared], "greg") and keys([shared], "bere")                  # Household: always both of them
    going = ev(calendar="other", id="other/c.ics", who=["bere"])
    assert keys([going], "bere") and not keys([going], "greg")                # only who goes
    assert not keys([ev(calendar="greg", id="greg/d.ics")], "bere")           # another person's: theirs to ring
    assert not keys([ev(calendar="birthdays", id="birthdays/e.ics")], "bere")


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
        return ["bere", "greg"]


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
    events = {"bere": [ev(start="2026-12-02 15:00", alert=0, reminder=True, title="Test")],
              "greg": [ev(calendar="other", id="other/b.ics", who=["bere"])]}
    monkeypatch.setattr(ca, "events_for", lambda rt, agents, u, now: (events[u], TZ))
    app = {"push_store": Store(tmp_path)}
    assert asyncio.run(ca.check_once(app, NOW)) == 1
    assert sent == [("bere", "calendar_alerts", "Test")]                      # Greg is not going to the one in Other
    assert asyncio.run(ca.check_once(app, NOW + 20)) == 0                     # sent once
    kept = json.loads((tmp_path / "calendar-alerts.json").read_text())
    assert kept["last"] == NOW + 20 and len(kept["sent"]) == 1
    fresh = {"push_store": Store(tmp_path)}                                   # the dashboard restarted
    assert asyncio.run(ca.check_once(fresh, NOW + 40)) == 0 and len(sent) == 1
