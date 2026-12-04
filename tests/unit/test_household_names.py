"""Names known automatically (4 Dec): the names Logos already has (people, agents, birthdays, anniversaries,
places in the calendars), gathered by the dashboard (gateway/household_words_api.py) and used by speech-to-text
to put a near miss right (gateway/household_words.py: fix_names) or, for Whisper, as hotwords. Also the chat's
one-tap correction ("Always": POST /api/v2/household-words/fix) and leaving a name out. Made-up names only."""
import asyncio
import datetime as dt
import json
import types

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import household_words as hw
from gateway import household_words_api as api
from gateway import stt, voice

NAMES = ["Lina", "Élodie", "Annelise", "Saint-Malo", "Wren", "Quill", "Katrine", "Robin", "Maximilien", "Le Mans"]


# ── putting a near miss right ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("heard, meant", [
    ("Tell Leena dinner is ready.", "Tell Lina dinner is ready."),           # sounds the same, two letters off
    ("Lyna said hello", "Lina said hello"),
    ("Is that Leena's coat?", "Is that Lina's coat?"),                       # a possessive keeps its 's
    ("LEENA, now!", "LINA, now!"),                                           # shouting stays shouting
    ("Catrine phoned", "Katrine phoned"),
    ("Maximilian came", "Maximilien came"),                                  # a long name: one letter off
    ("We drive to Saint-Mallo.", "We drive to Saint-Malo."),
    ("Anne Lise is coming", "Annelise is coming"),                           # two words heard for one name
    ("Elodie is here", "Élodie is here"),                                        # spelled right but for its accents
    ("Robyn rang", "Robin rang"),
])
def test_a_near_miss_of_a_known_name_is_put_right(heard, meant):
    assert hw.fix_names(heard, NAMES) == meant


@pytest.mark.parametrize("text", [
    "The Linen is broken.",                       # a common word, however close
    "Line and Lime are words.",
    "Maria came, then Moira.",                     # a common name, or one that does not sound the same
    "Mina called.",                                # one letter off a 4-letter name but not the same sound
    "Mila called.",
    "Katrina phoned.",                             # a different name, one letter off but another sound
    "ask leena now",                               # not capitalised: Parakeet capitalises the names it hears
    "Wrens are birds and Quills are pens.",        # common words
    "See leena.com or @Leena or /Leena",           # a link, an address
    "Lina, Élodie and Robin are here.",              # already right: left alone, case and all
    "Rob and Ann came.",                           # short words are never names to it
    "Le Man race",                                 # a short window that does not sound the same
    "",
])
def test_ordinary_words_and_other_names_are_left_alone(text):
    assert hw.fix_names(text, NAMES) == text


def test_two_names_as_close_leave_it_alone():
    assert hw.fix_names("Marian phoned", ["Marion", "Marina"]) == "Marian phoned"


def test_common_capitalised_words_never_become_names():
    # Every common word, capitalised at the start of a sentence, next to a household of names made from common words'
    # near misses: none of them changes.
    names = ["Hause", "Wather", "Peeple", "Thingz", "Lamon", "Mondey", "Carrots", "Meison", "Bonjur"]
    text = " ".join(f"{w.capitalize()}." for w in ["house", "water", "people", "things", "lemon", "monday", "carrot",
                                                     "maison", "bonjour", "there", "where", "would", "could", "should",
                                                     "about", "these", "those", "matin", "demain", "toujours"])
    assert hw.fix_names(text, names) == text


def test_the_common_words_list_is_there_and_has_no_given_names():
    common = hw.common_words()
    assert len(common) > 40000
    assert {"house", "maison", "kitchen", "mirror", "would", "bonjour"} <= common
    assert not {"leena", "zoey", "alex", "emma", "julie"} & common


def test_without_the_common_words_nothing_is_changed():
    assert hw.fix_names("Tell Leena", NAMES, common=frozenset()) == "Tell Leena"


def test_the_household_words_win():
    words = [{"word": "Élodie", "heard_as": ["Melody"]}]
    # A place called Melody is not used: the household words say Melody is heard for Élodie.
    assert hw.put_right("Melody and Melodi came", words, ["Melody"]) == "Élodie and Melodi came"
    # A word they put right is not changed again by a name close to it.
    assert hw.put_right("Ask Melody", [{"word": "Coralie", "heard_as": ["Melody"]}], ["Melodie"]) == "Ask Coralie"
    # And they are names too: a near miss of one is put right.
    assert hw.put_right("Tell Leena", [{"word": "Lina", "heard_as": []}], []) == "Tell Lina"


def test_names_are_cleaned_once_each_and_capped():
    assert hw.clean_names(["Lina", "lina", "", "x", 5, "  Wren  ", "123"]) == ["Lina", "Wren"]
    assert len(hw.clean_names([f"Name{chr(97 + i % 26)}{i}" for i in range(500)])) == hw.MAX_NAMES


def test_whisper_hotwords_have_the_names_after_the_words_capped():
    words = [{"word": "Zoé", "heard_as": ["Zoey"]}]
    assert hw.hotwords(words, names=["Lina", "zoé", "Wren"]) == "Zoé, Lina, Wren"
    long = hw.hotwords(words, names=[f"Name{i}" for i in range(300)])
    assert long.startswith("Zoé, Name0") and len(long) <= hw.HOTWORDS_MAX_CHARS


def test_whisper_fallback_is_told_the_names_and_parakeet_puts_a_near_miss_right(monkeypatch):
    calls = []

    class Model:
        def __init__(self, *a, **kw):
            pass

        def transcribe(self, path, **kw):
            calls.append(kw)
            return [types.SimpleNamespace(text=" Did Leena call? ")], types.SimpleNamespace(language="en", duration=1.0)

    monkeypatch.setitem(__import__("sys").modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Model))
    monkeypatch.setattr(voice, "decode", lambda path: [0.0] * 1600)
    w = voice.Transcriber("/none", idle_s=0, words=lambda: [], names=lambda: ["Lina", "Wren"], engine="whisper")
    assert w.transcribe("x.ogg")["text"] == "Did Lina call?"
    assert calls[-1]["hotwords"] == "Lina, Wren"


def test_the_voice_service_reads_the_names_from_its_file(tmp_path):
    f = tmp_path / "words.json"
    f.write_text(json.dumps({"words": [{"word": "Zoé", "heard_as": ["Zoey"]}], "names": ["Lina", "lina", "Wren"]}))
    watched = hw.Watched(str(f))
    assert watched.names() == ["Lina", "Wren"] and watched.entries()[0]["word"] == "Zoé"


def test_the_speaker_keeps_the_names_it_is_sent():
    class Rec:
        def create_stream(self):
            return types.SimpleNamespace(accept_waveform=lambda *a: None, result=types.SimpleNamespace(text="Call Leena"))

        def decode_stream(self, st):
            pass
    ears = stt.Ears("/none", "/none", "/none")
    ears._words = Rec()
    assert ears.transcribe([0.0]) == "Call Leena"
    ears.set_household([], ["Lina"])
    assert ears.transcribe([0.0]) == "Call Lina"


# ── gathering the names (gateway/household_words_api.py) ─────────────────────────────────────

def test_the_names_in_a_calendar_event():
    assert api.event_names({"calendar": "birthdays", "title": "Alex Martin's birthday"}) == [("Alex", "birthday"), ("Martin", "birthday")]
    assert api.event_names({"calendar": "birthdays", "title": "x", "birthday": "Robin"}) == [("Robin", "birthday")]
    assert api.event_names({"calendar": "anniversaries", "title": "Wedding of Samir and Jolien"}) == [("Samir", "anniversary"), ("Jolien", "anniversary")]
    # An ordinary event: only its place, only the words that look like names (not the street, not the postcode).
    assert api.event_names({"calendar": "household", "title": "Dinner with Quentin", "notes": "Ask Bertrand",
                            "location": "12 Rue Lafayette, Kitchen Street, Montélimar AB1 2CD"}) == [("Lafayette", "place"), ("Montélimar", "place")]
    assert api.event_names({"calendar": "personal", "title": "Dentist"}) == []


class Host:
    def __init__(self, runtime):
        pass

    def service_url(self):
        return "http://calendar"

    def reader_token(self, user, kind=""):
        return {"alex": "t-alex", "sam": "t-sam"}.get(user, "")


def test_calendar_events_are_read_a_year_ahead_with_each_persons_own_key(monkeypatch):
    from gateway import calendar_host
    monkeypatch.setattr(calendar_host, "CalendarHost", Host)
    asked = []

    def post(url, body, token):
        args = json.loads(body)["params"]["arguments"]
        asked.append((token, args["start"], args["end"]))
        ev = {"title": "Picnic", "start": "2027-01-02", "location": "Brocéliande"}
        return {"result": {"content": [{"type": "text", "text": json.dumps({"events": [ev]})}]}}
    got = api.calendar_events(None, ["alex", "nobody", "sam"], post=post, today=dt.date(2026, 12, 4))
    assert {t for t, *_ in asked} == {"t-alex", "t-sam"}
    alex = [a for a in asked if a[0] == "t-alex"]
    assert alex[0][1] == "2026-10-05" and alex[-1][2] >= "2027-12-05"
    assert all((dt.date.fromisoformat(e) - dt.date.fromisoformat(s)).days < 92 for _, s, e in asked)
    assert [u for u, _ in got] == ["alex", "sam"]                  # the same event once for each person


def _gather(monkeypatch, events, agents=None, people=None, walls=None):
    from gateway import households
    monkeypatch.setattr(api, "_people_rows", lambda env: people if people is not None else
                        [{"username": "alex", "display_name": "Alex Durand"}, {"username": "sam", "display_name": "sam"}])
    monkeypatch.setattr(api, "calendar_events", lambda runtime, users, post=None, today=None: events)
    monkeypatch.setattr(households, "homes", lambda env, agents: walls)
    rt = types.SimpleNamespace(env={}, defined=lambda: sorted(agents or {}), load=lambda n: (agents or {})[n])
    return api.gather(rt, {})


def test_gather_people_agents_birthdays_and_places_once_each(monkeypatch):
    agents = {"alex": {"display_name": "Wren", "speaker_name": "Wren", "owners": ["alex"]},
              "household": {"display_name": "Household agent", "role": "household", "speaker_name": "Quill",
                            "speaker_wake": ["Hey Quill", "OK Pippin"], "owners": ["alex", "sam"]}}
    events = [("alex", {"calendar": "birthdays", "title": "Zélie's birthday"}),
              ("alex", {"calendar": "household", "title": "x", "location": "Brocéliande"}),
              ("sam", {"calendar": "household", "title": "y", "location": "Carnac, Brocéliande"}),
              ("sam", {"calendar": "household", "title": "z", "location": "Carnac"}),
              ("sam", {"calendar": "household", "title": "z", "location": "Carnac"}),
              ("sam", {"calendar": "personal", "title": "w", "location": "ALEX"})]
    recs = _gather(monkeypatch, events, agents)
    assert [(r["name"], r["from"]) for r in recs] == [
        ("Alex", "person"), ("Durand", "person"), ("Sam", "person"), ("Wren", "agent"), ("Quill", "agent"),
        ("Pippin", "agent"), ("Zélie", "birthday"), ("Carnac", "place"), ("Brocéliande", "place")]
    assert all(r["homes"] is None for r in recs)                    # no households here: everyone's


def test_gather_keeps_each_households_own(monkeypatch):
    events = [("alex", {"calendar": "household", "title": "x", "location": "Brocéliande"}),
              ("sam", {"calendar": "household", "title": "y", "location": "Carnac"})]
    recs = _gather(monkeypatch, events, walls={"alex": "household", "sam": "rivers"})
    seen = lambda hid: [r["name"] for r in api.shown_to(recs, hid)]  # noqa: E731
    assert "Carnac" not in seen("household") and "Brocéliande" in seen("household")
    assert "Brocéliande" not in seen("rivers") and "Carnac" in seen("rivers")
    assert seen(None) == []


def test_what_speech_to_text_gets_capped_without_those_left_out_or_the_household_words():
    recs = [{"name": f"Place{chr(97 + i % 26)}{i}", "from": "place", "homes": None} for i in range(400)]
    recs[:0] = [{"name": "Melody", "from": "place", "homes": None}, {"name": "Carnac", "from": "place", "homes": None},
                {"name": "Zoé", "from": "person", "homes": None}]
    out = api.for_services(recs, ["carnac"], [{"word": "Élodie", "heard_as": ["Melody"]}, {"word": "Zoé", "heard_as": []}])
    assert len(out) == hw.MAX_NAMES and not {"Melody", "Carnac", "Zoé"} & set(out)


# ── one-tap correction from the chat, and leaving a name out ─────────────────────────────────

def test_fix_adds_what_was_heard_and_undo_takes_it_back():
    saved = [{"word": "Zoé", "heard_as": ["Zoey"]}, {"word": "Anaïs", "heard_as": ["Annie"]}]
    out, undo = api.fix(saved, "Leena", "Lina")
    assert out[0] == {"word": "Lina", "heard_as": ["Leena"]} and undo == {"created": True, "moved_from": "", "word": "Lina"}
    assert api.unfix(out, "Leena", "Lina", created=True) == saved
    out, undo = api.fix(saved, "Annie", "Zoé")                                  # moved from another word
    assert out[0]["heard_as"] == ["Zoey", "Annie"] and out[1]["heard_as"] == [] and undo["moved_from"] == "Anaïs"
    assert api.unfix(out, "Annie", "Zoé", moved_from="Anaïs") == saved
    out, undo = api.fix(saved, "Zoey", "Zoé")
    assert undo.get("already") and out == saved
    # An automatic word (a person's name) gets its own spelling.
    out, undo = api.fix([], "Sammy", "sam", automatic=[{"word": "Sam"}])
    assert out == [{"word": "Sam", "heard_as": ["Sammy"]}]
    for heard, word in (("Zoé", "Zoe"), ("lina", "Lina"), ("", "Lina"), ("one two three four", "Lina")):
        with pytest.raises(ValueError):
            api.fix(saved, heard, word)
    with pytest.raises(ValueError):
        api.fix(saved, "Sam", "Samuel", automatic=[{"word": "Sam"}])             # a household word is never changed
    with pytest.raises(ValueError):
        api.fix([{"word": f"W{i}", "heard_as": []} for i in range(hw.MAX_WORDS)], "Leena", "Lina")


def test_the_chat_fix_and_the_names_page(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "people_words", lambda env=None: ["Sam"])
    monkeypatch.setattr(api, "gather", lambda runtime, *a, **k: [
        {"name": "Carnac", "from": "place", "homes": None}, {"name": "Zélie", "from": "birthday", "homes": None},
        {"name": "Elsewhere", "from": "place", "homes": ["rivers"]}])
    env = {"HOME": str(tmp_path)}
    rt = types.SimpleNamespace(env=env, defined=lambda: [], load=lambda n: {})
    monkeypatch.setattr(api, "_runtime", lambda app: rt)
    monkeypatch.setattr(api, "_home_of", lambda app, user: "household")
    import gateway.dashboard_api as dash
    monkeypatch.setattr(dash, "_user", lambda r: {"id": "u1", "username": "sam", "display_name": "Sam", "role": "user"})
    synced = []

    async def fake_sync(app):
        synced.append(1)
    monkeypatch.setattr(api, "sync_now", fake_sync)
    app = web.Application()
    api.register(app)

    async def run():
        async with TestClient(TestServer(app)) as c:
            csrf = {"X-CSRF-Token": "t"}
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            got = {}
            got["first"] = await (await c.get(api.PATH)).json()
            got["names"] = await (await c.get(api.PATH + "/names")).json()
            r = await c.post(api.PATH + "/fix", json={"heard": "Leena", "word": "Lina"}, headers=csrf)
            got["fix"] = (r.status, await r.json(), hw.load(hw.path(env)))
            r = await c.post(api.PATH + "/fix", json={"heard": "Leena", "word": "Lina", "undo": True, "created": True}, headers=csrf)
            got["undo"] = (r.status, hw.load(hw.path(env)))
            r = await c.post(api.PATH + "/fix", json={"heard": "Sam", "word": "Samuel"}, headers=csrf)
            got["refused"] = (r.status, (await r.json())["message"])
            got["no_csrf"] = (await c.post(api.PATH + "/fix", json={"heard": "a", "word": "b"})).status
            r = await c.post(api.PATH + "/names", json={"name": "Carnac", "leave_out": True}, headers=csrf)
            got["left"] = await r.json()
            got["file"] = hw.load_excluded(hw.path(env))
            got["after"] = await (await c.get(api.PATH)).json()
            r = await c.post(api.PATH + "/names", json={"name": "carnac", "leave_out": False}, headers=csrf)
            got["back"] = await r.json()
            await asyncio.sleep(0)
            return got
    got = asyncio.run(run())
    assert got["first"]["names"] == {"count": 2, "left_out": 0}
    assert got["names"] == {"names": [{"name": "Carnac", "from": "place"}, {"name": "Zélie", "from": "birthday"}], "left_out": []}
    assert got["fix"][0] == 200 and got["fix"][1]["created"] and got["fix"][2] == [{"word": "Lina", "heard_as": ["Leena"]}]
    assert got["undo"] == (200, [])
    assert got["refused"][0] == 400 and "household word" in got["refused"][1]
    assert got["no_csrf"] == 403
    assert got["left"]["left_out"] == [{"name": "Carnac", "from": "place"}] and got["file"] == ["Carnac"]
    assert got["after"]["names"] == {"count": 1, "left_out": 1}
    assert got["back"]["left_out"] == [] and len(got["back"]["names"]) == 2
    assert len(synced) == 4                                                    # each change sent at once


def test_saving_the_words_keeps_the_names_left_out(tmp_path):
    f = tmp_path / "hw.json"
    hw.save(f, [], ["Carnac"])
    hw.save(f, [{"word": "Zoé", "heard_as": ["Zoey"]}])
    assert hw.load_excluded(f) == ["Carnac"] and hw.load(f)[0]["word"] == "Zoé"


def test_sync_sends_the_names_with_the_words_and_never_logs_them(tmp_path, caplog):
    env = {"HOME": str(tmp_path)}
    hw.save(hw.path(env), [{"word": "Zoé", "heard_as": ["Zoey"]}], ["Carnac"])
    rt = types.SimpleNamespace(env=env, defined=lambda: [], load=lambda n: {})
    got = {}
    recs = [{"name": "Carnac", "from": "place", "homes": None}, {"name": "Brocéliande", "from": "place", "homes": None}]
    import gateway.household_words_api as m
    orig = m.people_words
    try:
        m.people_words = lambda env=None: []
        caplog.set_level("DEBUG")
        done = api.sync(rt, {}, env, stt_send=lambda e, n: got.update(stt=n), voice_write=lambda e, n: got.update(voice=n) or True,
                        agent_volume=lambda v: True, names=recs)
    finally:
        m.people_words = orig
    assert got == {"stt": ["Brocéliande"], "voice": ["Brocéliande"]} and done["names"] == 1
    assert "Brocéliande" not in caplog.text
