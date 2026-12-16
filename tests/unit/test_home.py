"""gateway/home.py: what the Home screen shows besides the noticeboard (story S6.11)."""
import json

import pytest

from gateway import home


def test_own_agent_is_the_one_that_is_yours_alone():
    agents = {"household": {"owners": ["gary", "bela"]}, "gary": {"owners": ["gary"]}}
    assert home.own_agent(agents, "gary") == "gary"
    assert home.own_agent({"household": {"owners": ["gary", "bela"]}}, "bela") == "household"
    assert home.own_agent({}, "gary") is None


def test_rpc_result_unwraps_a_tool_answer_and_raises_on_refusal():
    ok = {"result": {"content": [{"type": "text", "text": json.dumps({"events": [1]})}]}}
    assert home.rpc_result(ok) == {"events": [1]}
    with pytest.raises(ValueError):
        home.rpc_result({"result": {"isError": True, "content": [{"type": "text", "text": "Not done"}]}})
    with pytest.raises(ValueError):
        home.rpc_result({"error": {"message": "unknown tool"}})


def test_recent_brain_changes_keeps_the_last_day_newest_first():
    now = 1_000_000.0
    listing = {"changes": [{"path": "a.md", "when": now - 3600}, {"path": "b.md", "when": now - 100},
                           {"path": "old.md", "when": now - 3 * 86400}]}
    assert [c["path"] for c in home.recent_brain_changes(listing, now)] == ["b.md", "a.md"]


def test_calendar_today_asks_for_today_and_tomorrow_with_the_agents_token(monkeypatch):
    from gateway import calendar_host

    class Host:
        def __init__(self, rt):
            pass

        def token_for(self, name):
            return "tok-agent"

        def reader_token(self, name, kind=""):
            return "tok-reader" if name == "gary" and not kind else ""

        def service_url(self):
            return "http://svc/mcp"

    monkeypatch.setattr(calendar_host, "CalendarHost", Host)
    monkeypatch.setattr(calendar_host, "uses_calendar", lambda d: True)
    monkeypatch.setattr(home, "today_in", lambda tz, now=None: __import__("datetime").date(2026, 11, 19))
    seen = []

    def post(url, body, token):
        req = json.loads(body)
        seen.append((token, req["params"]["name"], req["params"]["arguments"]))
        answer = ({"events": [{"title": "Dentist", "calendar": "bela"}]} if req["params"]["name"] == "list_events"
                  else {"calendars": [{"name": "personal", "shows": "Your own calendar"}, {"name": "bela", "shows": "Béla"}]})
        return {"result": {"content": [{"type": "text", "text": json.dumps(answer)}]}}

    out = home.calendar_today(object(), "gary", {"timezone": "Europe/London"}, "gary", post=post)
    assert out == {"date": "2026-11-19", "events": [{"title": "Dentist", "calendar": "bela"}], "busy": [],
                   "calendars": {"personal": "Your own calendar", "bela": "Béla"},
                   "listed": [{"key": "personal", "name": "Your own calendar", "busy_only": False},
                              {"key": "bela", "name": "Béla", "busy_only": False}]}
    assert seen[0] == ("tok-reader", "list_events", {"start": "2026-11-19", "end": "2026-11-20"})   # the person's key
    seen.clear()
    home.calendar_today(object(), "dev", {"timezone": "UTC"}, "review", post=post)
    assert seen[0][0] == "tok-agent"             # no calendar account: what the agent sees
    failing = home.calendar_today(object(), "gary", {}, "gary", post=lambda *a: (_ for _ in ()).throw(OSError("down")))
    assert failing["error"] == "calendar_unavailable"


# ── Home's widgets (22 Nov) ────────────────────────────────────────────────────────────

def tool(answer):
    return {"result": {"content": [{"type": "text", "text": json.dumps(answer)}]}}


def test_coming_up_asks_from_tomorrow_for_two_weeks(monkeypatch):
    from gateway import calendar_host

    class Host:
        def __init__(self, rt): pass
        def token_for(self, name): return "tok-agent"
        def reader_token(self, name, kind=""): return "" if kind else "tok-reader"
        def service_url(self): return "http://svc/mcp"
    monkeypatch.setattr(calendar_host, "CalendarHost", Host)
    monkeypatch.setattr(calendar_host, "uses_calendar", lambda d: True)
    monkeypatch.setattr(home, "today_in", lambda tz, now=None: __import__("datetime").date(2026, 11, 22))
    seen = []

    def post(url, body, token):
        req = json.loads(body)
        seen.append(req["params"]["arguments"])
        return tool({"events": [{"title": "Sam's birthday"}]} if req["params"]["name"] == "list_events" else {"calendars": []})
    out = home.calendar_coming(object(), "gary", {}, "gary", post=post)
    assert seen[0] == {"start": "2026-11-23", "end": "2026-12-06"} and out["events"][0]["title"] == "Sam's birthday"
    assert out["from"] == "2026-11-23"           # tomorrow (4 Dec): a day is shown whole or not at all


def test_home_is_told_each_calendars_colour_so_an_event_type_is_not_grey(monkeypatch):
    """4 Dec: an event type (a further calendar, here in red) had a grey dot in Coming up. Home's answers now
    list the calendars as the Calendar screen gets them, with an event type's colour, whatever types are added later."""
    from gateway import calendar_host

    class Host:
        def __init__(self, rt): pass
        def token_for(self, name): return "tok-agent"
        def reader_token(self, name, kind=""): return "" if kind else "tok-reader"
        def service_url(self): return "http://svc/mcp"
    monkeypatch.setattr(calendar_host, "CalendarHost", Host)
    monkeypatch.setattr(calendar_host, "uses_calendar", lambda d: True)
    cals = {"calendars": [{"name": "x-sport-1", "shows": "Sport", "extra": True, "colour": "#ff0000", "mine": True},
                          {"name": "household", "shows": "Household (shared by everyone)"},
                          {"name": "personal", "shows": "Your own calendar"}]}
    post = lambda url, body, token: tool({"events": []} if json.loads(body)["params"]["name"] == "list_events" else cals)
    want = [{"key": "personal", "name": "Your own calendar", "busy_only": False},
            {"key": "household", "name": "Household", "busy_only": False},
            {"key": "x-sport-1", "name": "Sport", "busy_only": False, "extra": True, "colour": "#ff0000", "mine": True}]
    assert home.calendar_coming(object(), "gary", {}, "gary", post=post)["listed"] == want
    assert home.calendar_today(object(), "gary", {}, "gary", post=post)["listed"] == want
    assert home.calendar_range(object(), "gary", {}, "gary", "2026-12-01", "2026-12-31", post=post)["calendars"] == want


def test_lights_go_through_the_shared_agent_and_list_rooms_only(monkeypatch):
    from gateway import house_host
    agents = {"household": {"owners": ["gary", "bela"], "definition": {"house": {"enabled": True}}},
              "gary": {"owners": ["gary"], "definition": {"house": {"enabled": True}}},
              "bela": {"owners": ["bela"], "definition": {}}}
    assert home.house_agent(agents, "gary") == "household" and home.house_agent(agents, "bela") == "household"
    assert home.house_agent({"gary": agents["gary"]}, "gary") == "gary" and home.house_agent({"gary": agents["gary"]}, "bela") is None

    class Host:
        def __init__(self, rt): pass
        def token_for(self, name): return "tok" if name == "household" else ""
        def url(self): return "http://house/mcp"
    monkeypatch.setattr(house_host, "HouseHost", Host)
    calls = []

    def post(url, body, token):
        req = json.loads(body)
        calls.append((token, req["params"]["name"], req["params"]["arguments"]))
        if req["params"]["name"] == "list_lights":
            return tool({"rooms": [{"room": "Lounge", "kind": "room", "on": "2 of 3", "lights": [
                {"state": "on", "brightness": 40}, {"state": "on", "brightness": 61}, {"state": "off"}]},
                {"room": "TV Wall", "kind": "zone", "on": "1 of 1"}]})
        return tool({"done": True})
    assert home.lights(object(), "household", post=post) == {"rooms": [{"room": "Lounge", "on": 2, "of": 3, "brightness": 50}]}
    home.set_lights(object(), "household", ["everything"], False, post=post)
    assert calls[-1] == ("tok", "set_lights", {"targets": ["everything"], "on": False})
    home.set_lights(object(), "household", ["Lounge"], True, post=post, brightness=30)
    assert calls[-1] == ("tok", "set_lights", {"targets": ["Lounge"], "on": True, "brightness": 30})
    assert home.lights(object(), "gary", post=post) == {"error": "no_house"}


def test_lights_say_which_rooms_take_a_colour_and_send_one(monkeypatch):
    from gateway import house_host

    class Host:
        def __init__(self, rt): pass
        def token_for(self, name): return "tok"
        def url(self): return "http://house/mcp"
    monkeypatch.setattr(house_host, "HouseHost", Host)
    calls = []

    def post(url, body, token):
        req = json.loads(body)
        calls.append(req["params"]["arguments"])
        if req["params"]["name"] == "list_lights":
            return tool({"rooms": [
                {"room": "Lounge", "kind": "room", "on": "1 of 3", "lights": [
                    {"name": "Strip", "state": "off", "can": "colour"},
                    {"name": "Ceiling", "state": "on", "brightness": 40, "kelvin": 2700, "can": "white"},
                    {"name": "Lamp", "state": "on", "brightness": 40}]},
                {"room": "Hall", "kind": "room", "on": "1 of 1", "lights": [{"name": "Bulb", "state": "on", "brightness": 50}]},
                {"room": "Office", "kind": "room", "on": "1 of 1", "lights": [
                    {"name": "Desk", "state": "on", "brightness": 50, "rgb": [255, 0, 0], "can": "colour"}]}]})
        return tool({"done": "on"})
    rooms = {r["room"]: r for r in home.lights(object(), "household", post=post)["rooms"]}
    assert rooms["Lounge"]["can"] == "colour" and rooms["Lounge"]["now"] == {"kelvin": 2700}
    assert rooms["Lounge"]["lights"] == [{"name": "Strip", "can": "colour", "on": False},
                                         {"name": "Ceiling", "can": "white", "on": True, "kelvin": 2700}]
    assert "can" not in rooms["Hall"] and "lights" not in rooms["Hall"]
    assert rooms["Office"]["now"] == {"rgb": [255, 0, 0]}
    home.set_lights(object(), "household", ["Office"], True, post=post, rgb=[0, 0, 255])
    assert calls[-1] == {"targets": ["Office"], "on": True, "rgb": [0, 0, 255], "able_only": True}
    home.set_lights(object(), "household", ["Lounge"], True, post=post, kelvin=4000)
    assert calls[-1] == {"targets": ["Lounge"], "on": True, "kelvin": 4000, "able_only": True}


def test_lights_list_each_rooms_scenes_and_set_one(monkeypatch):
    """6 Dec: Home's Lights widget offers a room's saved scenes in the room's sheet."""
    from gateway import house_host

    class Host:
        def __init__(self, rt): pass
        def token_for(self, name): return "tok"
        def url(self): return "http://house/mcp"
    monkeypatch.setattr(house_host, "HouseHost", Host)
    calls, refuse = [], []

    def post(url, body, token):
        req = json.loads(body)
        calls.append((req["params"]["name"], req["params"]["arguments"]))
        if req["params"]["name"] == "list_lights":
            return tool({"rooms": [{"room": "Lounge", "kind": "room", "on": "0 of 1", "lights": [{"name": "Lamp", "state": "off"}]},
                                   {"room": "Hall", "kind": "room", "on": "0 of 1", "lights": [{"name": "Bulb", "state": "off"}]}]})
        if req["params"]["name"] == "list_scenes":
            if refuse:
                return {"result": {"isError": True, "content": [{"type": "text", "text": "No scenes here."}]}}
            return tool({"scenes": [{"room": "lounge", "scenes": ["Movie", "Relax"], "recent": ["Relax", "Gone"]},
                                    {"room": "Garden", "scenes": ["Party"]}]})
        return tool({"activated": {"scene": "Relax", "room": "Lounge"}})
    rooms = {r["room"]: r for r in home.lights(object(), "household", post=post)["rooms"]}
    assert rooms["Lounge"]["scenes"] == ["Movie", "Relax"] and "scenes" not in rooms["Hall"]      # by room, whatever the capitals
    assert rooms["Lounge"]["recent"] == ["Relax"]                         # set lately, and still one of its scenes
    assert ("list_scenes", {"recent": True}) in calls                     # asked for by name: no special token needed
    assert home.set_scene(object(), "household", "Relax", "Lounge", post=post) == {"activated": {"scene": "Relax", "room": "Lounge"}}
    assert calls[-1] == ("activate_scene", {"scene": "Relax", "room": "Lounge"})
    refuse.append(1)                                     # no scenes for this agent: the rooms are still listed
    assert [r["room"] for r in home.lights(object(), "household", post=post)["rooms"]] == ["Lounge", "Hall"]
    assert all("scenes" not in r for r in home.lights(object(), "household", post=post)["rooms"])


def test_the_shared_lists_are_read_live_and_ticked_off_or_put_back(monkeypatch):
    from gateway import house_host

    class Host:
        def __init__(self, rt): pass
        def token_for(self, name): return "tok" if name == "household" else ""
        def url(self): return "http://house/mcp"
    monkeypatch.setattr(house_host, "HouseHost", Host)
    calls = []

    def post(url, body, token):
        req = json.loads(body)
        calls.append((token, req["params"]["name"], req["params"]["arguments"]))
        name = req["params"]["name"]
        if name == "list_items":
            return tool({"lists": [{"list": "Shopping", "id": "todo.shopping", "open": ["pasta", {"item": "oat milk", "due": "2026-11-25", "details": "the barista one"}]},
                                   {"list": "To-do", "id": "todo.todo", "open": []}]})
        if name == "tick_items" and req["params"]["arguments"]["items"] == ["two things"]:
            return {"result": {"isError": True, "content": [{"type": "text", "text": "'two things' could be A, B. Say which."}]}}
        return tool({"ok": True})
    got = home.lists(object(), "household", post=post)
    assert got == {"lists": [
        {"name": "Shopping", "id": "todo.shopping", "items": [{"text": "pasta", "due": "", "details": ""},
                                                               {"text": "oat milk", "due": "2026-11-25", "details": "the barista one"}]},
        {"name": "To-do", "id": "todo.todo", "items": []}]}
    assert home.tick_item(object(), "household", "Shopping", "pasta", post=post) == {"ok": True}
    assert calls[-1] == ("tok", "tick_items", {"list": "Shopping", "items": ["pasta"]})
    assert home.tick_item(object(), "household", "Shopping", "pasta", done=False, post=post) == {"ok": True}
    assert calls[-1] == ("tok", "add_items", {"list": "Shopping", "items": ["pasta"]})        # added again: it goes back on
    refused = home.tick_item(object(), "household", "Shopping", "two things", post=post)
    assert refused["error"] == "refused" and "Say which" in refused["message"]
    assert home.lists(object(), "gary", post=post) == {"error": "no_house"}
    assert home.tick_item(object(), "gary", "Shopping", "pasta", post=post) == {"error": "no_house"}


def test_weather_sends_only_rounded_coordinates():
    asked = []

    def get(url):
        asked.append(url)
        return {"current": {"temperature_2m": 9.4, "weather_code": 61, "is_day": 0},
                "daily": {"weather_code": [61, 3], "temperature_2m_max": [11, 12], "temperature_2m_min": [4, 6],
                          "precipitation_probability_max": [80, 20]}}
    out = home.weather(51.52345, -1.03789, get=get)
    assert "latitude=51.52" in asked[0] and "longitude=-1.04" in asked[0] and "51.523" not in asked[0]
    assert out == {"now": {"temp": 9.4, "code": 61, "day": False}, "today": {"code": 61, "high": 11, "low": 4, "rain": 80},
                   "tomorrow": {"code": 3, "high": 12, "low": 6, "rain": 20}}
    found = home.places("Exampleton", get=lambda url: {"results": [{"name": "Exampleton", "admin1": "England", "country": "United Kingdom",
                                                                  "latitude": 51.50238, "longitude": -0.99947}]})
    assert found == [{"name": "Exampleton, England, United Kingdom", "lat": 51.5, "lon": -1.0}]


def test_the_calendar_lists_span_is_one_of_three():
    # The Calendar's List (2 Dec): two weeks, four weeks or three months, kept with the login
    from gateway import dashboard_api as d
    assert all(d._pref_ok("calendar_list", v) for v in ("2w", "4w", "3m"))
    assert not any(d._pref_ok("calendar_list", v) for v in ("1w", "", None, 28, ["4w"], "3M"))


def test_where_on_screen_messages_appear_is_one_of_four_corners():
    # Settings › Notifications › On screen (2 Dec): the corner, and whether an update reloads by itself
    from gateway import dashboard_api as d
    assert all(d._pref_ok("notice_corner", v) for v in ("tr", "tl", "br", "bl"))
    assert not any(d._pref_ok("notice_corner", v) for v in ("", "top", "TR", None, 1, ["tr"], "center"))
    assert d._pref_ok("update_reload", "ask") and d._pref_ok("update_reload", "auto")
    assert not any(d._pref_ok("update_reload", v) for v in ("", "always", True, None))


def test_phone_hand_is_right_or_left():
    # Settings › Layout › Phone hand (5 Dec): left moves the thumb controls to the left on a phone
    from gateway import dashboard_api as d
    assert d._pref_ok("hand", "right") and d._pref_ok("hand", "left")
    assert not any(d._pref_ok("hand", v) for v in ("", "Left", "both", True, None))


def test_side_menu_is_icons_or_open():
    # Settings › Layout › Side menu: a rail of icons that opens over the page, or kept open
    from gateway import dashboard_api as d
    assert d._pref_ok("side_menu", "icons") and d._pref_ok("side_menu", "open")
    assert not any(d._pref_ok("side_menu", v) for v in ("", "Icons", "closed", True, None))


def test_widget_and_place_preferences_are_checked():
    from gateway import dashboard_api as d
    assert d._pref_ok("widgets", ["next", "weather"]) and d._pref_ok("widgets", [])
    assert not d._pref_ok("widgets", ["next", "next"]) and not d._pref_ok("widgets", ["tiles"]) and not d._pref_ok("widgets", "next")
    assert d._pref_ok("weather_place", {"name": "Exampleton", "lat": 51.5, "lon": -1.0}) and d._pref_ok("weather_place", None)
    assert not d._pref_ok("weather_place", {"name": "x", "lat": 91, "lon": 0})
    assert not d._pref_ok("weather_place", {"name": "x", "lat": 1, "lon": 2, "extra": 1})


def test_the_signs_place_in_the_band_is_checked():
    # The Las Vegas sign's centre and width (2 Dec), fractions of the free space between the date and the buttons
    from gateway import dashboard_api as d
    assert d._pref_ok("band_place", {"marquee": {"c": 0.5, "w": 0.4}}) and d._pref_ok("band_place", {"marquee": {"c": 0, "w": 1}})
    assert d._pref_ok("band_place", {})
    assert not d._pref_ok("band_place", {"marquee": {"c": 1.2, "w": 0.4}}) and not d._pref_ok("band_place", {"marquee": {"c": 0.5, "w": 0}})
    assert not d._pref_ok("band_place", {"marquee": {"c": 0.5, "w": 0.4, "x": 1}}) and not d._pref_ok("band_place", {"marquee": {"c": True, "w": 0.4}})
    assert not d._pref_ok("band_place", {"weather": {"c": 0.5, "w": 0.4}}) and not d._pref_ok("band_place", {"marquee": {"c": float("nan"), "w": 0.4}})
    assert not d._pref_ok("band_place", [0.5, 0.4]) and not d._pref_ok("band_place", {"marquee": {"c": "0.5", "w": 0.4}})


def test_weather_has_a_list_of_places_in_your_order():
    import asyncio
    from gateway import dashboard_api as d
    b, p = {"name": "Exampleton", "lat": 51.5, "lon": -1.0}, {"name": "Testburg", "lat": 40.0, "lon": 10.0}
    assert d._pref_ok("weather_places", [b, p]) and d._pref_ok("weather_places", [])
    assert not d._pref_ok("weather_places", [b, dict(b)])                   # the same place twice
    assert not d._pref_ok("weather_places", [b, None]) and not d._pref_ok("weather_places", b)
    assert not d._pref_ok("weather_places", [{"name": f"P{i}", "lat": i, "lon": i} for i in range(d.MAX_WEATHER_PLACES + 1)])
    # the one place chosen before there could be more still shows; the list wins once there is one, even empty
    assert d.weather_places_of({"weather_place": b}) == [b]
    assert d.weather_places_of({"weather_place": b, "weather_places": [p, b]}) == [p, b]
    assert d.weather_places_of({"weather_place": b, "weather_places": []}) == []
    asked = []

    def fetch(lat, lon):
        asked.append((lat, lon))
        if lat > 50:
            raise OSError("no answer")
        return {"now": {"temp": 3}, "today": {}, "tomorrow": {}}
    cache = {}
    out = asyncio.run(d.weather_for([p, b], cache, fetch=fetch))
    assert [o["place"] for o in out] == ["Testburg", "Exampleton"]                 # in your order
    assert out[0]["now"]["temp"] == 3 and out[1]["error"] == "weather_unavailable"  # one that fails does not hide the others
    asyncio.run(d.weather_for([p], cache, fetch=fetch))
    assert asked.count((40.0, 10.0)) == 1                                    # kept 20 minutes


def test_notifications_are_read_one_by_one_and_kept_through_other_settings(monkeypatch):
    from gateway import dashboard_api as d
    store = {}
    monkeypatch.setattr(d.auth_db, "get_user_settings", lambda uid: {"ui_prefs": store.get(uid, "{}")}, raising=False)
    monkeypatch.setattr(d.auth_db, "update_user_settings", lambda uid, ui_prefs: store.__setitem__(uid, ui_prefs), raising=False)
    d._mark_read("u1", ["brain:Sun Nov 22 2026", "mx:$e1"])
    d._mark_read("u1", ["mx:$e1", "ai:123"])
    assert d._read_ids("u1") == ["brain:Sun Nov 22 2026", "mx:$e1", "ai:123"]
    d._mark_read("u1", [f"x{i}" for i in range(500)])
    assert len(d._read_ids("u1")) == d.READ_KEEP and d._read_ids("u1")[-1] == "x499"
    out = d._mark_read("u1", [], everything=True)
    assert out["read_ids"] == [] and out["seen_until"] > 0 and d._seen_until("u1") == out["seen_until"]


# ── Routines (22 Nov) ────────────────────────────────────────────────────────────────

def test_routine_times_and_days_become_the_definition_keys():
    from gateway import dashboard_api as d
    assert d.cron_at("07:30", "1-5") == "30 7 * * 1-5" and d.time_of("30 7 * * 1-5") == "07:30" and d.time_of("*/10 * * * *") == ""
    allowed = {"briefing": {}, "digest": {}, "changes": {}}
    got = d.routines_choice({"briefing": {"enabled": True, "weekdays": "06:45", "weekends": "09:30"},
                             "digest": {"enabled": False, "day": 5, "time": "19:00"},
                             "changes": {"enabled": True, "time": "09:55"}}, allowed)
    assert got["briefing"] == {"enabled": True, "weekdays": "45 6 * * 1-5", "weekends": "30 9 * * 0,6"}
    assert got["digest"] == {"enabled": False, "schedule": "0 19 * * 5"}
    assert got["changes"] == {"enabled": True, "daily": "55 9 * * *", "week": "5 10 * * 0", "check": "15 10 * * *"}
    for bad in ({"digest": {"enabled": True, "day": 9, "time": "19:00"}}, {"briefing": {"enabled": True, "weekdays": "25:00", "weekends": "09:00"}},
                {"changes": {"enabled": True, "time": "10:00"}}):
        with pytest.raises((ValueError, KeyError)):
            d.routines_choice(bad, {"digest": {}, "briefing": {}})   # an agent without changes cannot get them
    # 7 Dec review: the check and the week's roll-up stay after the daily post, the same day
    late = d.routines_choice({"changes": {"enabled": True, "time": "23:39"}}, allowed)["changes"]
    assert late == {"enabled": True, "daily": "39 23 * * *", "week": "49 23 * * 0", "check": "59 23 * * *"}
    with pytest.raises(d.ChoiceRefused) as e:
        d.routines_choice({"changes": {"enabled": True, "time": "23:50"}}, allowed)
    assert str(e.value) == "What changed goes at 23:39 at the latest."


def test_choices_are_kept_and_laid_over_the_definition(tmp_path):
    from gateway import agent_runtime as ar
    env = {"LOGOS_HOME": str(tmp_path)}
    ar.save_routines(env, "bela", {"briefing": {"weekdays": "30 6 * * 1-5"}, "nonsense": {"x": 1}})
    ar.save_routines(env, "bela", {"digest": {"enabled": False}})
    assert ar.load_routines(env) == {"bela": {"briefing": {"weekdays": "30 6 * * 1-5"}, "digest": {"enabled": False}}}
    agent = {"briefing": {"weekends": "0 9 * * 0,6"}, "calendar": {"person": "bela"}, "matrix": {"enabled": True}}
    ar.merge(agent, {k: v for k, v in ar.load_routines(env)["bela"].items() if k in ar.ROUTINE_KEYS})
    assert ar.briefing(agent) == {"weekdays": "30 6 * * 1-5", "weekends": "0 9 * * 0,6", "speaker": False}
    assert agent["digest"] == {"enabled": False}


def test_tips_seen_is_a_list_of_known_screens():
    from gateway.dashboard_api import _pref_ok
    assert _pref_ok("tips_seen", []) and _pref_ok("tips_seen", ["home", "routines"])
    assert not _pref_ok("tips_seen", ["home", "home"]) and not _pref_ok("tips_seen", "home")
    # sets of tips are added over time (gateway/ui/tips.js SETS): any short name is kept, so a newer page's list is never refused
    assert _pref_ok("tips_seen", ["home", "home.phone", "chat.2", "brainPage", "elsewhere"])
    assert not any(_pref_ok("tips_seen", v) for v in (["Home"], ["home.phone.x"], ["a b"], [""], [1], ["x" * 60], ["<b>"], ["k%d" % i for i in range(201)]))


def test_every_set_of_tips_is_seen_in_the_screen_checks_stand_in_and_valid_for_the_server():
    """A new set of tips shows a card over its screen in every screen check unless the stand-in server says it was seen."""
    import re
    from pathlib import Path
    from gateway.dashboard_api import _pref_ok
    repo = Path(__file__).resolve().parents[2]
    keys = re.findall(r"\{ key: '([^']+)', screen: '", (repo / "gateway/ui/tips.js").read_text())
    assert len(keys) >= 20 and len(set(keys)) == len(keys) and _pref_ok("tips_seen", keys)
    fixture = re.search(r"'tips_seen': \[([^\]]*)\]", (repo / "tests/ui/serve.py").read_text()).group(1)
    assert sorted(re.findall(r"'([^']+)'", fixture)) == sorted(keys)


# ── The Calendar screen (27 Nov) ─────────────────────────────────────────────────────────

class _CalHost:
    def __init__(self, rt): pass
    def token_for(self, name): return "tok-agent"
    def reader_token(self, name, kind=""): return "" if kind else "tok-reader" if name in ("gary", "bela") else ""
    def service_url(self): return "http://svc/mcp"


def _cal_post(seen):
    def post(url, body, token):
        req = json.loads(body)
        seen.append((token, req["params"]["name"], req["params"]["arguments"]))
        if req["params"]["name"] == "list_events":
            return tool({"events": [{"id": "household/a.ics", "calendar": "household", "title": "Bins", "start": "2026-11-30", "all_day": True}]})
        return tool({"calendars": [{"name": "bela", "shows": "Béla"}, {"name": "household", "shows": "Household (shared by everyone)"},
                                   {"name": "personal", "shows": "Your own calendar"}]})
    return post


def test_calendar_range_reads_with_the_persons_own_key_in_one_call(monkeypatch):
    from gateway import calendar_host
    monkeypatch.setattr(calendar_host, "CalendarHost", _CalHost)
    monkeypatch.setattr(calendar_host, "uses_calendar", lambda d: True)
    monkeypatch.setattr(home, "today_in", lambda tz, now=None: __import__("datetime").date(2026, 11, 27))
    seen = []
    out = home.calendar_range(object(), "gary", {}, "gary", "2026-10-26", "2026-12-06", post=_cal_post(seen))
    assert seen[0] == ("tok-reader", "list_events", {"start": "2026-10-26", "end": "2026-12-06"})
    assert [s[1] for s in seen] == ["list_events", "list_calendars"]
    assert out["today"] == "2026-11-27" and out["start"] == "2026-10-26" and out["end"] == "2026-12-06"
    assert out["events"][0]["title"] == "Bins" and out["busy"] == []
    # yours first, then Household (its "(shared by everyone)" dropped), then the others
    assert [(c["key"], c["name"]) for c in out["calendars"]] == [("personal", "Your own calendar"), ("household", "Household"), ("bela", "Béla")]


def test_calendar_range_falls_back_to_what_the_agent_sees_and_says_when_there_is_none(monkeypatch):
    from gateway import calendar_host
    monkeypatch.setattr(calendar_host, "CalendarHost", _CalHost)
    uses = {"v": True}
    monkeypatch.setattr(calendar_host, "uses_calendar", lambda d: uses["v"])
    seen = []
    home.calendar_range(object(), "household", {}, "guest", "2026-11-01", "2026-11-30", post=_cal_post(seen))
    assert seen[0][0] == "tok-agent"             # no calendar account of their own
    uses["v"] = False
    assert home.calendar_range(object(), "household", {}, "guest", "2026-11-01", "2026-11-30", post=_cal_post([])) == {"error": "no_calendar"}
    down = home.calendar_range(object(), "gary", {}, "gary", "2026-11-01", "2026-11-30", post=lambda *a: (_ for _ in ()).throw(OSError("down")))
    assert down["error"] == "calendar_unavailable"


def test_calendar_range_refuses_odd_ranges_before_asking_anyone(monkeypatch):
    from gateway import calendar_host
    monkeypatch.setattr(calendar_host, "CalendarHost", _CalHost)
    asked = []
    for start, end in (("2026-11-30", "2026-11-01"), ("nope", "2026-11-01"), ("2026-01-01", "2026-12-31"), ("", "")):
        assert home.calendar_range(object(), "gary", {}, "gary", start, end, post=lambda *a: asked.append(a)) == {"error": "bad_range"}
    assert asked == []
    assert home.parse_range("2026-11-01", "2026-11-01") and home.parse_range("2026-10-26", "2026-12-26")   # 62 days is fine


def test_calendar_endpoint_answers_once_per_range_and_keeps_it_a_minute(monkeypatch):
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from gateway import dashboard_api as d
    monkeypatch.setattr(d, "_user", lambda r: {"id": "u1", "username": "bela", "display_name": "Béla", "role": "user"})

    async def visible(request, username):
        return {"bela": {"owners": ["bela"], "definition": {"timezone": "Europe/Paris"}},
                "household": {"owners": ["gary", "bela"], "definition": {}}}
    monkeypatch.setattr(d, "_visible_agents", visible)
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: object())
    calls = []

    def fake_range(runtime, agent, definition, username, start, end):
        calls.append((agent, username, start, end))
        return {"start": start, "end": end, "today": "2026-11-27", "events": [], "busy": [], "calendars": []}
    monkeypatch.setattr(home, "calendar_range", fake_range)
    monkeypatch.setattr(home, "changeable", lambda rt, username, post=None: None)      # no editor key: as her agent may

    async def run():
        app = web.Application()
        app.router.add_get("/api/v2/calendar", d.handle_calendar)
        async with TestClient(TestServer(app)) as c:
            bad = await c.get("/api/v2/calendar?start=2026-12-01&end=2026-11-01")
            first = await (await c.get("/api/v2/calendar?start=2026-10-26&end=2026-12-06")).json()
            again = await (await c.get("/api/v2/calendar?start=2026-10-26&end=2026-12-06")).json()
            week = await (await c.get("/api/v2/calendar?start=2026-11-23&end=2026-11-29")).json()
            return bad.status, first, again, week
    status, first, again, week = asyncio.run(run())
    assert status == 400
    assert first == again and first["agent"] == "bela"           # "Add" goes to her own agent
    assert calls == [("bela", "bela", "2026-10-26", "2026-12-06"), ("bela", "bela", "2026-11-23", "2026-11-29")]
    assert week["start"] == "2026-11-23"
    assert first["can_change"] == []                             # her agent has no calendar of hers in this setup


def test_changes_go_through_your_own_agent_with_your_own_calendar_only():
    mine = {"owners": ["bela"], "definition": {"calendar": {"enabled": True, "person": "bela"}}}
    shared = {"owners": ["gary", "bela"], "definition": {"calendar": {"enabled": True, "free_busy": {"bela": "Béla"}}}}
    gary_agent = {"owners": ["gary"], "definition": {"calendar": {"enabled": True, "person": "gary"}}}
    assert home.calendar_writer({"bela": mine, "household": shared, "gary": gary_agent}, "bela") == "bela"
    assert home.calendar_writer({"household": shared, "gary": gary_agent}, "bela") is None      # never the shared one, nor Gary's
    odd = {"owners": ["bela"], "definition": {"calendar": {"enabled": True, "person": "gary"}}}
    assert home.calendar_writer({"x": odd}, "bela") is None                                   # her agent, but Gary's calendar


def test_birthdays_on_the_calendar_screen_go_through_the_birthday_tools(monkeypatch):
    # 30 Nov: add, change and remove birthdays from the Calendar screen, not only through an agent.
    from gateway import calendar_host
    monkeypatch.setattr(calendar_host, "CalendarHost", _CalHost)
    seen = []

    def post(url, body, token):
        req = json.loads(body)
        seen.append((req["params"]["name"], req["params"]["arguments"]))
        return tool({"ok": True})
    home.calendar_change(object(), "bela", "add", {"calendar": "birthdays", "title": "Jo", "start": "06-03"}, post=post)
    home.calendar_change(object(), "bela", "update", {"id": "birthdays/b.ics", "title": "Jo M", "start": "1990-06-04"}, post=post)
    home.calendar_change(object(), "bela", "cancel", {"id": "birthdays/b.ics"}, post=post)
    home.calendar_change(object(), "bela", "add", {"calendar": "personal", "title": "Yoga", "start": "2026-12-01"}, post=post)
    assert seen == [("add_birthday", {"name": "Jo", "date": "06-03"}),
                    ("change_birthday", {"id": "birthdays/b.ics", "name": "Jo M", "date": "1990-06-04"}),
                    ("remove_birthday", {"id": "birthdays/b.ics"}),
                    ("add_event", {"calendar": "personal", "title": "Yoga", "start": "2026-12-01"})]
    for args in ({"id": "personal/a.ics", "calendar": "birthdays"}, {"id": "birthdays/b.ics", "calendar": "household"}):
        out = home.calendar_change(object(), "bela", "update", args, post=post)
        assert out["error"] == "refused" and "stays in Birthdays" in out["message"]
    assert len(seen) == 4
    # Anniversaries (30 Nov): their own calendar and tools
    home.calendar_change(object(), "bela", "add", {"calendar": "anniversaries", "title": "Our wedding", "start": "2019-07-06"}, post=post)
    home.calendar_change(object(), "bela", "update", {"id": "anniversaries/a.ics", "start": "07-07"}, post=post)
    home.calendar_change(object(), "bela", "cancel", {"id": "anniversaries/a.ics"}, post=post)
    assert seen[4:] == [("add_anniversary", {"name": "Our wedding", "date": "2019-07-06"}),
                        ("change_anniversary", {"id": "anniversaries/a.ics", "date": "07-07"}),
                        ("remove_anniversary", {"id": "anniversaries/a.ics"})]
    for args in ({"id": "anniversaries/a.ics", "calendar": "birthdays"}, {"id": "personal/x.ics", "calendar": "anniversaries"}):
        assert home.calendar_change(object(), "bela", "update", args, post=post)["error"] == "refused"
    assert len(seen) == 7


def test_change_arguments_are_checked_before_anything_is_sent():
    assert home.change_args("add", {"calendar": "household", "title": " Bins ", "start": "2026-11-30", "x": 1}) == \
        {"calendar": "household", "title": "Bins", "start": "2026-11-30"}
    assert home.change_args("update", {"id": "personal/a.ics", "title": "Dentist", "location": ""}) == \
        {"id": "personal/a.ics", "title": "Dentist", "location": ""}
    assert home.change_args("cancel", {"id": "household/a.ics", "title": "ignored"}) == {"id": "household/a.ics"}
    # Whose calendar it is the calendar service checks (30 Nov: Béla may write in Gary's); here only the shape.
    assert home.change_args("add", {"calendar": "gary", "title": "x", "start": "2026-11-30"})["calendar"] == "gary"
    assert home.change_args("update", {"id": "gary/a.ics", "calendar": "personal"})["calendar"] == "personal"
    for action, body in (("add", {"calendar": "../x", "title": "x", "start": "2026-11-30"}), ("add", {"calendar": "personal", "title": " "}),
                         ("add", {"title": "x"}), ("update", {"id": "a/../b", "calendar": "Gary's"}),
                         ("cancel", {"id": "a.ics"}), ("delete_all", {})):
        with pytest.raises(ValueError):
            home.change_args(action, body)


def test_a_change_uses_the_agents_key_and_passes_a_refusal_on_in_plain_words(monkeypatch):
    from gateway import calendar_host
    monkeypatch.setattr(calendar_host, "CalendarHost", _CalHost)
    seen = []

    def post(url, body, token):
        req = json.loads(body)
        seen.append((token, req["params"]["name"], req["params"]["arguments"]))
        if req["params"]["name"] == "cancel_event":
            return {"result": {"isError": True, "content": [{"type": "text", "text": "Not done: This is a repeating event."}]}}
        return tool({"added": {"id": "personal/n.ics"}})
    out = home.calendar_change(object(), "bela", "add", {"calendar": "personal", "title": "Yoga", "start": "2026-12-01 18:00"}, post=post)
    assert out == {"added": {"id": "personal/n.ics"}} and seen[0][:2] == ("tok-agent", "add_event")
    out = home.calendar_change(object(), "bela", "cancel", {"id": "personal/r.ics"}, post=post)
    assert out == {"error": "refused", "message": "This is a repeating event."}


def test_calendar_change_endpoint_refuses_without_your_own_agent_and_forgets_what_it_kept(monkeypatch):
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from gateway import dashboard_api as d
    monkeypatch.setattr(d, "_user", lambda r: {"id": "u1", "username": "bela", "display_name": "Béla", "role": "user"})
    agents = {"household": {"owners": ["gary", "bela"], "definition": {"calendar": {"enabled": True}}}}

    async def visible(request, username):
        return agents
    monkeypatch.setattr(d, "_visible_agents", visible)
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: object())
    done = []
    def change(rt, agent, action, args, post=None, username=""):
        done.append((agent, action, args))
        return {"added": {}} if agent else {"error": "no_calendar", "message": "x"}
    monkeypatch.setattr(home, "calendar_change", change)

    async def run():
        app = web.Application()
        app.router.add_post("/api/v2/calendar/{action}", d.handle_calendar_change)
        app["calendar_cache"] = {("gary", "a", "b"): (0, {})}
        async with TestClient(TestServer(app)) as c:
            none = await c.post("/api/v2/calendar/add", json={"calendar": "personal", "title": "Yoga", "start": "2026-12-01"})
            agents["bela"] = {"owners": ["bela"], "definition": {"calendar": {"enabled": True, "person": "bela"}}}
            bad = await c.post("/api/v2/calendar/add", json={"calendar": "Gary's", "title": "Yoga", "start": "2026-12-01"})
            good = await c.post("/api/v2/calendar/add", json={"calendar": "personal", "title": "Yoga", "start": "2026-12-01"})
            return none.status, bad.status, good.status, app["calendar_cache"]
    s_none, s_bad, s_good, cache = asyncio.run(run())
    assert (s_none, s_bad, s_good) == (403, 400, 200)
    assert done[-1] == ("bela", "add", {"calendar": "personal", "title": "Yoga", "start": "2026-12-01"}) and cache == {}


def test_your_own_changes_use_your_editor_key_even_in_someone_elses_calendar(monkeypatch):
    # 30 Nov: Béla as herself may write in Gary's calendar (one household); the service decides, with her
    # editor key, never her agent's key (her agent must ask Gary's agent through the noticeboard).
    from gateway import calendar_host

    class Host(_CalHost):
        def reader_token(self, name, kind=""):
            return "tok-edit-bela" if (name, kind) == ("bela", calendar_host.EDITOR) else ""
    monkeypatch.setattr(calendar_host, "CalendarHost", Host)
    seen = []

    def post(url, body, token):
        req = json.loads(body)
        seen.append((token, req["params"]["name"]))
        if req["params"]["name"] == "list_calendars":
            return tool({"calendars": [{"name": "gary", "access": "read and change"},
                                       {"name": "birthdays", "access": "read and change"},
                                       {"name": "personal", "access": "read and change"},
                                       {"name": "sam", "access": "read only (see, never change)"}]})
        return tool({"added": {"id": "gary/n.ics"}})
    out = home.calendar_change(object(), "bela", "add", {"calendar": "gary", "title": "Dinner", "start": "2026-12-01 19:00"},
                               post=post, username="bela")
    assert out == {"added": {"id": "gary/n.ics"}} and seen[-1] == ("tok-edit-bela", "add_event")
    assert home.changeable(object(), "bela", post=post) == ["personal", "birthdays", "gary"]     # yours first
    assert home.changeable(object(), "gary", post=post) is None                     # no editor key yet: as before


def test_calendar_switches_reach_your_own_agent_for_its_briefing(monkeypatch):
    # F53: saving "calendar_hidden" writes it into your own agent's home, where the briefing reads it
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from gateway import dashboard_api as d

    class Db:
        rows = {}

        def get_user_settings(self, uid):
            return self.rows.get(uid)

        def update_user_settings(self, uid, **fields):
            self.rows.setdefault(uid, {}).update(fields)
    monkeypatch.setattr(d, "auth_db", Db())
    monkeypatch.setattr(d, "_user", lambda r: {"id": "u1", "username": "bela", "display_name": "Béla", "role": "user"})
    mine = {"owners": ["bela"], "definition": {"calendar": {"enabled": True, "person": "bela"}}}
    shared = {"owners": ["gary", "bela"], "definition": {"calendar": {"enabled": True}}}

    async def visible(request, username):
        return {"bela": mine, "household": shared}
    monkeypatch.setattr(d, "_visible_agents", visible)
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: "rt")
    told = []
    monkeypatch.setattr(home, "share_hidden", lambda rt, agent, hidden: told.append((rt, agent, hidden)))

    async def run():
        app = web.Application()
        app.router.add_put("/api/v2/me/prefs", d.handle_set_prefs)
        async with TestClient(TestServer(app)) as c:
            ok = await c.put("/api/v2/me/prefs", json={"calendar_hidden": ["birthdays"]})
            other = await c.put("/api/v2/me/prefs", json={"panel": "open"})
            bad = await c.put("/api/v2/me/prefs", json={"calendar_hidden": "birthdays"})
            await asyncio.gather(*list(app.get("calendar_hidden_tasks", ())))
            return ok.status, other.status, bad.status
    assert asyncio.run(run()) == (200, 200, 400)
    assert told == [("rt", "bela", ["birthdays"])]                 # her own agent, once; never the shared one


def test_share_hidden_writes_the_file_but_never_makes_a_volume():
    import json

    class Runner:
        def __init__(self, exists):
            self.exists = exists

        def run(self, argv):
            return type("P", (), {"returncode": 0 if self.exists else 1})()

    class Rt:
        def __init__(self, exists):
            self.runner, self.puts = Runner(exists), []

        def put(self, vol, rel, content, mode="0640"):
            self.puts.append((vol, rel, json.loads(content), mode))
    rt = Rt(True)
    assert home.share_hidden(rt, "bela", ["household", "birthdays", "household"])
    assert rt.puts == [("logos-home-bela", "calendar-hidden.json", {"hidden": ["birthdays", "household"]}, "0644")]
    rt = Rt(False)
    assert not home.share_hidden(rt, "bela", []) and rt.puts == []


def test_drafts_on_the_calendar_screen_always_use_your_own_editor_key(monkeypatch):
    # C6: only the person's own Add counts towards trusting a sender, so the dashboard never uses an agent's key here.
    from gateway import calendar_host

    class Host(_CalHost):
        def reader_token(self, name, kind=""):
            return "tok-edit" if (name, kind) == ("bela", calendar_host.EDITOR) else ""
    monkeypatch.setattr(calendar_host, "CalendarHost", Host)
    seen = []

    def post(url, body, token):
        req = json.loads(body)
        seen.append((token, req["params"]["name"], req["params"]["arguments"]))
        return tool({"ok": True})
    home.drafts(object(), "bela", post=post)
    home.draft_action(object(), "bela", "accept", "d1", "household", post=post)
    home.draft_action(object(), "bela", "undo", "d1", post=post)
    home.draft_action(object(), "bela", "forget", "a@x.example", post=post)
    assert seen == [("tok-edit", "list_drafts", {}), ("tok-edit", "accept_draft", {"id": "d1", "calendar": "household"}),
                    ("tok-edit", "undo_draft", {"id": "d1"}), ("tok-edit", "forget_sender", {"address": "a@x.example"})]
    assert home.drafts(object(), "gary", post=post) == {"error": "no_calendar"}
    assert home.draft_action(object(), "bela", "delete_all", "x", post=post)["error"] == "refused"



# ── F52 Energy budget ──

class _EnergyHost(_CalHost):
    def reader_token(self, name, kind=""):
        return {"edit:": "tok-editor", "": "tok-reader"}[kind] if name == "alex" else ""


def test_energy_goes_with_the_persons_own_keys(monkeypatch):
    from gateway import calendar_host
    monkeypatch.setattr(calendar_host, "CalendarHost", _EnergyHost)
    seen = []

    def post(url, body, token):
        req = json.loads(body)
        seen.append((token, req["params"]["name"], req["params"]["arguments"]))
        if req["params"]["name"] == "set_energy":
            return {"result": {"isError": True, "content": [{"type": "text", "text": "Not done: rule 'week': n is a whole number from 1 to 14."}]}}
        return tool({"people": [{"key": "alex", "on": True, "weeks": [{"from": "2026-11-30", "outings": 3, "budget": 3}],
                                 "months": [], "over": [], "rules": {"week": 3}}]})

    got = home.energy_month(object(), "alex", "2026-12", post=post)
    assert seen[-1] == ("tok-editor", "energy_load", {"start": "2026-12-01", "period": "month", "person": "alex"})
    assert got["on"] and got["weeks"][0]["outings"] == 3 and got["rules"] == {"week": 3}
    assert home.energy_month(object(), "alex", "2026-13", post=post) == {"error": "bad_month"}
    assert home.energy_call(object(), "nobody", "energy_settings", {}, post=post)["error"] == "no_calendar"
    refused = home.energy_call(object(), "alex", "set_energy", {"settings": {"rules": {"week": {"n": 99}}}}, post=post)
    assert refused == {"error": "refused", "message": "rule 'week': n is a whole number from 1 to 14."}


def test_energy_months_answers_a_range_in_one(monkeypatch):
    # The Calendar keeps six months either side (2 Dec): one request, each month's load by "YYYY-MM".
    from gateway import calendar_host
    monkeypatch.setattr(calendar_host, "CalendarHost", _EnergyHost)
    asked, on = [], [True]

    def post(url, body, token):
        args = json.loads(body)["params"]["arguments"]
        asked.append(args["start"])
        return tool({"people": [{"key": "alex", "on": on[0], "weeks": [{"from": args["start"], "outings": 1, "budget": 3}]}]})

    got = home.energy_months(object(), "alex", "2026-11", "2027-02", post=post)
    assert asked == ["2026-11-01", "2026-12-01", "2027-01-01", "2027-02-01"]
    assert list(got["by_month"]) == ["2026-11", "2026-12", "2027-01", "2027-02"]
    assert got["by_month"]["2027-01"]["weeks"][0]["from"] == "2027-01-01"
    on[0] = False; asked.clear()
    off = home.energy_months(object(), "alex", "2026-06", "2027-06", post=post)
    assert asked == ["2026-06-01"] and len(off["by_month"]) == 13 and not any(v["on"] for v in off["by_month"].values())
    assert home.energy_months(object(), "alex", "2026-01", "2027-06", post=post) == {"error": "bad_month"}   # 18 months
    assert home.energy_months(object(), "alex", "2026-05", "2026-04", post=post) == {"error": "bad_month"}
    assert home.energy_months(object(), "alex", "2026-5", "2026-06", post=post) == {"error": "bad_month"}


def test_energy_fields_in_a_change_are_checked():
    args = home.change_args("add", {"calendar": "household", "title": "Dinner", "start": "2026-12-08 19:00",
                                    "energy": "heavy", "who": ["alex"]})
    assert args["energy"] == "heavy" and args["who"] == ["alex"]
    assert home.change_args("update", {"id": "household/a.ics", "who": []})["who"] == []
    for bad in ({"energy": "exhausting"}, {"who": "alex"}, {"who": ["Alex's"]}):
        with pytest.raises(ValueError):
            home.change_args("add", {"calendar": "personal", "title": "x", "start": "2026-12-08", **bad})
    check = home.energy_check_args({"calendar": "personal", "start": "2026-12-08 19:00", "energy": "light", "id": "personal/a.ics",
                                    "title": "", "notes": "secret"})
    assert check == {"calendar": "personal", "start": "2026-12-08 19:00", "energy": "light", "id": "personal/a.ics"}



def test_every_kind_the_form_offers_can_be_saved():
    """4 Dec: "A date" could not be saved; the gateway's list was a copy that missed it. Every kind energy.js
    offers (and every tag it names) must pass the gateway and be one the calendar service keeps."""
    import pathlib
    import re as _re
    from gateway import calendar_service
    js = (pathlib.Path(home.__file__).parent / "ui" / "energy.js").read_text()
    tags = _re.search(r"export const TAGS = \[(.*?)\];", js, _re.S).group(1)
    offered = _re.findall(r"\['([a-z_]+)',", tags)
    assert "date" in offered
    words = _re.search(r"export const TAG_WORDS = \{(.*?)\};", js, _re.S).group(1)
    named = _re.findall(r"([a-z_]+):", words)
    for key in set(offered) | set(named):
        assert key in calendar_service.ENERGY, key
        args = home.change_args("add", {"calendar": "personal", "title": "x", "start": "2026-12-08 19:00", "energy": key})
        assert args["energy"] == key
    assert home.change_args("update", {"id": "personal/a.ics", "energy": ""})["energy"] == ""


class _TypesHost:
    """Event types (3 Dec): the host's file as a dict; who is in the household is fixed."""
    kept, calls = {}, []
    def __init__(self, rt): pass
    def people(self): return ["bela", "gary", "sam"]
    def reader_token(self, name, kind=""): return "tok-edit-" + name if kind and name in ("gary", "bela") else ""
    def service_url(self): return "http://svc/mcp"
    def new_key(self, name): return name.lower() + "-ab12"
    def types_for(self, name):
        return {"types": [{**t, "mine": t["owner"] == name} for t in self.kept.values() if name == t["owner"] or name in t["shared_with"]],
                "people": [{"username": p, "name": p.title()} for p in [name] + [q for q in ("bela", "gary") if q != name]]}
    def add_calendar(self, owner, key, name, seen_by=None, colour="", shared_with=None, agents_too=None):
        self.calls.append(("agents_too", key, agents_too))
        was = self.kept.get(key, {})
        self.kept[key] = {"key": key, "name": name, "colour": colour or was.get("colour") or "#e11d48", "owner": owner,
                          "shared_with": was.get("shared_with", []) if shared_with is None else shared_with}
    def remove_calendar(self, owner, key):
        self.calls.append(("remove", owner, key)); self.kept.pop(key)


def test_event_types_are_added_changed_and_deleted_only_by_the_person_who_made_them(monkeypatch):
    from gateway import calendar_host
    monkeypatch.setattr(calendar_host, "CalendarHost", _TypesHost)
    _TypesHost.kept, _TypesHost.calls = {}, []
    rt = object()
    assert [p["username"] for p in home.calendar_types(rt, "bela")["people"]] == ["bela", "gary"]
    assert home.calendar_types(rt, "nobody")["error"] == "no_calendar"
    for bad in ({"name": " "}, {"name": "x" * 41}, {"name": "Trips", "colour": "red"}, {"name": "Trips", "shared_with": "gary"},
                {"name": "Trips", "shared_with": ["sam"]},            # not of her household
                {"name": "household"}):                                # a name already on the screen
        assert home.calendar_type_save(rt, "bela", bad)["error"] == "refused", bad
    out = home.calendar_type_save(rt, "bela", {"name": "  Trips ", "colour": "#00AA55", "shared_with": ["bela", "gary"]})
    assert out["key"] == "trips-ab12" and out["types"] == [{"key": "trips-ab12", "name": "Trips", "colour": "#00aa55", "owner": "bela",
                                                             "shared_with": ["gary"], "mine": True}]
    assert home.calendar_type_save(rt, "bela", {"name": "trips"})["message"] == "There is already one called trips."
    # Gary has access but did not make it: he neither renames nor deletes it
    assert home.calendar_type_save(rt, "gary", {"key": "trips-ab12", "name": "Mine now"})["message"] == "Only the person who made it changes it."
    assert home.calendar_type_save(rt, "bela", {"key": "trips-ab12", "name": "Travel"})["types"][0]["shared_with"] == ["gary"]   # access kept
    assert home.calendar_type_save(rt, "bela", {"key": "trips-ab12", "name": "Travel", "shared_with": []})["types"][0]["shared_with"] == []
    # deleting: its events counted, then moved or deleted by the calendar service with her own key, then the type goes
    seen = []
    def post(url, body, token):
        req = json.loads(body)["params"]
        seen.append((token, req["name"], req["arguments"]))
        if token != "tok-edit-bela":
            return {"result": {"isError": True, "content": [{"type": "text", "text": "Not done: Only the person who made it empties or deletes it, on the Calendar screen."}]}}
        return tool({"calendar": "trips-ab12", "events": 2})
    for bad in ({"key": "trips-ab12"}, {"key": "trips-ab12", "events": "move"}, {"key": "../x", "events": "delete"}):
        assert home.calendar_type_delete(rt, "bela", bad, post=post)["error"] == "refused" and not seen
    assert home.calendar_type_delete(rt, "sam", {"key": "trips-ab12", "events": "delete"}, post=post)["error"] == "no_calendar"
    assert home.calendar_type_delete(rt, "gary", {"key": "trips-ab12", "events": "delete"}, post=post)["message"].startswith("Only the person")
    assert home.calendar_type_delete(rt, "bela", {"key": "trips-ab12", "events": "count"}, post=post) == {"calendar": "trips-ab12", "events": 2}
    assert [c[2] for c in _TypesHost.calls] == [None, None, None]        # the screen sent no agents_too: kept
    assert home.calendar_type_save(rt, "bela", {"key": "trips-ab12", "name": "Travel", "agents_too": ["sam"]})["error"] == "refused"
    assert home.calendar_type_save(rt, "bela", {"key": "trips-ab12", "name": "Travel", "agents_too": "gary"})["error"] == "refused"
    home.calendar_type_save(rt, "bela", {"key": "trips-ab12", "name": "Travel", "shared_with": ["gary"], "agents_too": ["gary", "bela"]})
    assert _TypesHost.calls[-1] == ("agents_too", "trips-ab12", ["gary"])
    _TypesHost.calls.clear()
    assert "trips-ab12" in _TypesHost.kept and _TypesHost.calls == []
    out = home.calendar_type_delete(rt, "bela", {"key": "trips-ab12", "events": "move", "to": "household"}, post=post)
    assert seen[-1] == ("tok-edit-bela", "empty_calendar", {"calendar": "trips-ab12", "to": "household"})
    assert out["types"] == [] and _TypesHost.calls == [("remove", "bela", "trips-ab12")]


def test_signout_chat_pref_values():
    from gateway import dashboard_api as d
    assert all(d._pref_ok("signout_chat", v) for v in ("ask", "keep", "drop"))
    assert not any(d._pref_ok("signout_chat", v) for v in ("", "always", True, None))


def test_where_the_calendars_add_button_was_dragged_to_is_two_fractions_or_nothing():
    from gateway import dashboard_api as d
    assert all(d._pref_ok("calendar_add_at", v) for v in (None, {"x": 0, "y": 1}, {"x": 0.25, "y": 0.613}))
    assert not any(d._pref_ok("calendar_add_at", v) for v in ("", {}, {"x": 0.5}, {"x": 0.5, "y": 1.2}, {"x": -0.1, "y": 0.5},
                                                              {"x": True, "y": 0.5}, {"x": "0.5", "y": 0.5}, {"x": 0.5, "y": 0.5, "z": 1}, [0.5, 0.5]))


def test_onboarding_prefs_and_the_mark_for_a_new_person(monkeypatch):
    """The first-run setup (docs/onboarding.md): its two prefs, and start_onboarding marks an account once, keeping
    what it has, and never an account that already has an answer."""
    import json
    from gateway import dashboard_api as d
    assert all(d._pref_ok("onboarded", v) for v in ("todo", "done", "skipped"))
    assert not any(d._pref_ok("onboarded", v) for v in ("", "new", True, None, 1, ["todo"]))
    assert all(d._pref_ok("onboard_step", v) for v in ("welcome", "chats", "appearance", "notifications"))
    assert not any(d._pref_ok("onboard_step", v) for v in ("", "Look", "step-2", "a" * 21, 3, None, ["look"], "look/../x"))

    rows = {"new": {"ui_prefs": None}, "old": {"ui_prefs": json.dumps({"hand": "left", "seen_until": 5})},
            "done": {"ui_prefs": json.dumps({"onboarded": "done"})}}

    class DB:
        @staticmethod
        def get_user_settings(uid):
            return rows.get(uid)

        @staticmethod
        def update_user_settings(uid, **fields):
            rows[uid].update(fields)

    monkeypatch.setattr(d, "auth_db", DB)
    assert d.start_onboarding("new") is True and d.prefs_of("new") == {"onboarded": "todo"}
    assert d.start_onboarding("new") is False                       # once
    assert d.start_onboarding("old") is True
    assert json.loads(rows["old"]["ui_prefs"]) == {"hand": "left", "seen_until": 5, "onboarded": "todo"}    # the rest is kept
    assert d.start_onboarding("done") is False and d.prefs_of("done") == {"onboarded": "done"}
    assert d.start_onboarding("") is False
    # Someone from before this shipped has no such pref: the page never opens the setup for them.
    rows["before"] = {"ui_prefs": json.dumps({"hand": "right"})}
    assert "onboarded" not in d.prefs_of("before")
