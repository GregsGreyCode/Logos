"""The time, the date, the speaker's volume and "never mind", answered at the speaker without the model (3 Dec)."""
import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import speaker_basics as sb
from gateway import tts
from gateway import voice_converse as vc


@pytest.fixture(autouse=True)
def _fresh_follow_ups():
    vc._chains.clear()
    yield
    vc._chains.clear()


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    (tmp_path / "logos").mkdir(exist_ok=True)
    return tmp_path


def kind(text, names=("home",)):
    got = sb.match(text, names)
    return got.kind if got else None


# ── the words ────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text", ["What time is it?", "what's the time", "What's the time now?", "what is the time",
                                  "Tell me the time, please", "could you tell me the time", "And what time is it?",
                                  "Quelle heure est-il ?", "quelle heure il est", "Il est quelle heure ?",
                                  "t'as l'heure ?"])
def test_the_time_is_understood(text):
    assert kind(text) == "time"


@pytest.mark.parametrize("text", ["What day is it?", "what day is it today", "What's the date?", "what's the date today",
                                  "what is the date", "what's today's date", "what date is it",
                                  "On est quel jour ?", "on est quel jour aujourd'hui", "quel jour sommes-nous",
                                  "quelle est la date d'aujourd'hui", "c'est quel jour aujourd'hui"])
def test_the_date_is_understood(text):
    assert kind(text) == "date"


@pytest.mark.parametrize("text", ["What day is it tomorrow?", "what day is tomorrow", "what's the date tomorrow",
                                  "what's tomorrow's date", "Demain c'est quel jour ?", "quel jour sommes-nous demain",
                                  "on sera quel jour demain"])
def test_tomorrow_is_understood(text):
    assert kind(text) == "tomorrow"


@pytest.mark.parametrize("text,want", [
    ("Volume up", ("volume_up", None)), ("turn the volume up", ("volume_up", None)), ("Louder", ("volume_up", None)),
    ("a bit louder please", ("volume_up", None)), ("increase the volume", ("volume_up", None)),
    ("monte le son", ("volume_up", None)), ("plus fort", ("volume_up", None)), ("augmente le volume", ("volume_up", None)),
    ("volume down", ("volume_down", None)), ("turn the volume down", ("volume_down", None)),
    ("Quieter", ("volume_down", None)), ("a little softer", ("volume_down", None)), ("lower the volume", ("volume_down", None)),
    ("baisse le son", ("volume_down", None)), ("moins fort", ("volume_down", None)),
    ("Set the volume to 40 percent", ("volume_set", 40)), ("set the volume to 40%", ("volume_set", 40)),
    ("volume 60", ("volume_set", 60)), ("volume to forty five", ("volume_set", 45)), ("set volume to a hundred", ("volume_set", 100)),
    ("mets le volume à 30", ("volume_set", 30)), ("volume à cinquante", ("volume_set", 50)),
    ("volume à 20 pour cent", ("volume_set", 20)),
    ("mute", ("mute", None)), ("mute yourself", ("mute", None)), ("coupe le son", ("mute", None)),
    ("unmute", ("unmute", None)), ("remets le son", ("unmute", None)),
])
def test_the_volume_is_understood(text, want):
    got = sb.match(text)
    assert got is not None and (got.kind, got.level) == want


@pytest.mark.parametrize("text", ["Stop", "stop.", "Cancel", "never mind", "Nevermind", "forget it", "okay stop",
                                  "Home, never mind", "nothing", "laisse tomber", "annule", "arrête", "c'est rien",
                                  "oublie ça"])
def test_a_stop_is_understood(text):
    assert kind(text) == "stop"


@pytest.mark.parametrize("text,want", [
    ("pause", "music_pause"), ("Pause the music, please", "music_pause"), ("pause it", "music_pause"),
    ("Mets en pause", "music_pause"), ("mets la musique en pause", "music_pause"),
    ("resume", "music_resume"), ("resume the music", "music_resume"), ("continue the music", "music_resume"),
    ("unpause", "music_resume"), ("Reprends la musique", "music_resume"),
    ("play", "music_more"), ("Play.", "music_more"), ("play more music", "music_more"), ("more music", "music_more"),
    ("continue playing", "music_more"), ("put the music back on", "music_more"),
    ("next", "music_next"), ("skip", "music_next"), ("next song", "music_next"), ("skip this song", "music_next"),
    ("play the next track", "music_next"), ("Suivant", "music_next"), ("chanson suivante", "music_next"),
    ("passe à la suivante", "music_next"), ("passe à la chanson suivante", "music_next"),
    ("previous", "music_previous"), ("previous track", "music_previous"), ("go back to the last song", "music_previous"),
    ("chanson précédente", "music_previous"), ("reviens à la précédente", "music_previous"),
    ("stop the music", "music_stop"), ("stop playing", "music_stop"), ("turn the music off", "music_stop"),
    ("Hey, stop the radio", "music_stop"), ("Arrête la musique", "music_stop"), ("coupe la musique", "music_stop"),
])
def test_what_the_speaker_plays_is_understood(text, want):
    assert kind(text) == want


@pytest.mark.parametrize("text", [
    "what time is my dentist appointment", "what time is it in Tokyo", "what time does the shop close",
    "what is the time difference with New York", "what day is the bin collection", "what's the date of the party",
    "what day is christmas", "what's the weather tomorrow", "set the volume of the tv to 40", "turn the tv volume up",
    "mute the tv", "turn it up", "volume", "set the volume to 140", "set the volume to loud",
    "stop the music in the kitchen", "play some jazz", "carry on", "next week", "skip the meeting", "pause the tv",
    "what's next", "continue", "go back", "previous message", "resume my book", "pause for five minutes",
    "turn the music off in the bedroom", "arrête la musique dans la cuisine", "la semaine suivante", "cancel my appointment", "cancel the timer", "never mind the lights, set a timer",
    "quelle heure est le rendez-vous", "on est quel jour pour le dentiste", "à quelle heure ferme la boulangerie",
    "baisse le son de la télé", "annule mon rendez-vous", "quel jour est la fête des mères",
    "kitchen lights off", "set a timer for 10 minutes",
])
def test_anything_more_goes_to_the_agent(text):
    assert sb.match(text) is None


# ── what is said ─────────────────────────────────────────────────────────────────────────────

def test_the_time_is_said_short_in_either_language():
    assert sb.said_time(datetime(2026, 12, 3, 7, 42)) == "It's 7:42."
    assert sb.said_time(datetime(2026, 12, 3, 19, 5)) == "It's 7:05."
    assert sb.said_time(datetime(2026, 12, 3, 15, 0)) == "It's 3 o'clock."
    assert sb.said_time(datetime(2026, 12, 3, 12, 0)) == "It's midday."
    assert sb.said_time(datetime(2026, 12, 3, 0, 0)) == "It's midnight."
    assert sb.said_time(datetime(2026, 12, 3, 19, 42), "fr") == "Il est 19 h 42."
    assert sb.said_time(datetime(2026, 12, 3, 9, 5), "fr") == "Il est 9 h 05."
    assert sb.said_time(datetime(2026, 12, 3, 15, 0), "fr") == "Il est 15 h."
    assert sb.said_time(datetime(2026, 12, 3, 0, 0), "fr") == "Il est minuit."


def test_the_date_is_said_short_in_either_language():
    thu = datetime(2026, 12, 3, 10, 0)
    assert sb.said_date(thu) == "It's Thursday the 3rd of December."
    assert sb.said_date(thu, tomorrow=True) == "Tomorrow is Friday the 4th of December."
    assert sb.said_date(datetime(2026, 12, 31, 9), tomorrow=True) == "Tomorrow is Friday the 1st of January."
    assert sb.said_date(datetime(2026, 12, 11, 9)) == "It's Friday the 11th of December."
    assert sb.said_date(datetime(2026, 12, 22, 9)) == "It's Tuesday the 22nd of December."
    assert sb.said_date(thu, "fr") == "On est le jeudi 3 décembre."
    assert sb.said_date(datetime(2026, 11, 30, 9), "fr", tomorrow=True) == "Demain, on sera le mardi 1er décembre."


def test_the_time_comes_from_the_agents_time_zone():
    ok, said, intent = sb.answer(sb.Ask("time"), {"timezone": "Pacific/Auckland"}, "pe1",
                                 now=datetime(2026, 12, 3, 21, 15))
    assert (ok, said, intent) == (True, "It's 9:15.", "basic_time")
    from zoneinfo import ZoneInfo
    assert sb.now_for({"timezone": "Pacific/Auckland"}).tzinfo == ZoneInfo("Pacific/Auckland")


# ── the volume, on the speaker that heard it ─────────────────────────────────────────────────

class FakeHA:
    def __init__(self, level=0.5, state="idle", fail=False, can=1 | 16 | 32 | 4096 | 16384):
        self.level, self.st, self.fail, self.can = level, state, fail, can
        self.calls = []

    def __call__(self, ha, method, path, data=None):
        if self.fail:
            raise OSError("unreachable")
        self.calls.append((method, path, data))
        if method == "GET":
            return {"state": self.st, "attributes": {"volume_level": self.level, "is_volume_muted": False,
                                                     "supported_features": self.can}}
        if path.endswith("volume_set"):
            self.level = data["volume_level"]
        return []


@pytest.fixture
def ha(home, monkeypatch):
    (home / "logos" / "speaker").write_text(
        "ANNOUNCE_ENTITY=assist_satellite.voice_aaaaaa_assist_satellite\n"
        "TIMER_SPEAKERS=dev-kitchen:assist_satellite.voice_bbbbbb_assist_satellite\n")
    fake = FakeHA()
    monkeypatch.setattr(sb, "_call", fake)
    monkeypatch.setattr(sb, "_ha", lambda env: {"url": "http://ha.invalid", "token": "t"})
    return fake


def test_the_media_player_is_the_speakers_own(home):
    env = {"XDG_CONFIG_HOME": str(home)}
    assert sb.player_for("dev-x", env) == ""                          # no speaker set: none
    (home / "logos" / "speaker").write_text(
        "ANNOUNCE_ENTITY=assist_satellite.voice_aaaaaa_assist_satellite\n"
        "TIMER_SPEAKERS=dev-kitchen:assist_satellite.voice_bbbbbb_assist_satellite\n")
    assert sb.player_for("dev-kitchen", env) == "media_player.voice_bbbbbb_media_player"
    assert sb.player_for("dev-hall", env) == "media_player.voice_aaaaaa_media_player"   # as a timer rings
    (home / "logos" / "speaker").write_text(
        "ANNOUNCE_ENTITY=assist_satellite.voice_aaaaaa_assist_satellite\n"
        "SPEAKER_PLAYERS=dev-kitchen:media_player.kitchen_speaker, bad:switch.x\n")
    assert sb.player_for("dev-kitchen", env) == "media_player.kitchen_speaker"
    assert sb.player_for("bad", env) == "media_player.voice_aaaaaa_media_player"


def test_louder_and_quieter_step_the_speakers_volume(ha):
    ok, said, intent = sb.answer(sb.Ask("volume_up"), {}, "dev-kitchen")
    assert (ok, said, intent) == (True, "Volume 60%.", "basic_volume_up")
    assert ha.calls[-1] == ("POST", "/api/services/media_player/volume_set",
                            {"entity_id": "media_player.voice_bbbbbb_media_player", "volume_level": 0.6})
    assert sb.answer(sb.Ask("volume_down"), {}, "dev-kitchen", "fr")[1] == "Volume à 50 %."
    ha.level = 1.0
    assert sb.answer(sb.Ask("volume_up"), {}, "dev-kitchen")[1] == "That's as loud as it goes."
    assert ha.calls[-1][0] == "GET"                                    # nothing set


def test_a_volume_is_set_and_mute_is_mute(ha):
    assert sb.answer(sb.Ask("volume_set", 40), {}, "dev-hall")[1] == "Volume 40%."
    assert ha.calls[-1][2] == {"entity_id": "media_player.voice_aaaaaa_media_player", "volume_level": 0.4}
    assert sb.answer(sb.Ask("mute"), {}, "dev-hall")[1:] == ("Muted.", "basic_mute")
    assert ha.calls[-1] == ("POST", "/api/services/media_player/volume_mute",
                            {"entity_id": "media_player.voice_aaaaaa_media_player", "is_volume_muted": True})
    assert sb.answer(sb.Ask("unmute"), {}, "dev-hall", "fr")[1] == "Le son est remis."
    assert ha.calls[-1][2]["is_volume_muted"] is False


def test_no_speaker_or_home_assistant_out_of_reach_is_said(home, monkeypatch):
    assert sb.answer(sb.Ask("volume_up"), {}, "dev-x") == (True, sb.NO_SPEAKER["en"], "basic_volume_unknown")
    (home / "logos" / "speaker").write_text("ANNOUNCE_ENTITY=assist_satellite.voice_aaaaaa_assist_satellite\n")
    monkeypatch.setattr(sb, "_ha", lambda env: {"url": "http://ha.invalid", "token": "t"})
    monkeypatch.setattr(sb, "_call", FakeHA(fail=True))
    assert sb.answer(sb.Ask("volume_up"), {}, "dev-x", "fr") == (True, sb.FAILED["fr"], "basic_volume_failed")


def test_stop_with_nothing_playing_ends_quietly_and_with_music_stops_it(ha):
    assert sb.answer(sb.Ask("stop"), {}, "dev-hall") == (True, "", "basic_stop")
    assert [c for c in ha.calls if c[0] == "POST"] == []
    ha.st = "playing"
    assert sb.answer(sb.Ask("stop"), {}, "dev-hall") == (True, "", "basic_music_stop")
    assert ha.calls[-1] == ("POST", "/api/services/media_player/media_stop",
                            {"entity_id": "media_player.voice_aaaaaa_media_player"})
    ha.can = 0                                                         # a player that can neither stop nor pause:
    assert sb.answer(sb.Ask("stop"), {}, "dev-hall")[0] is False       # the agent answers, as before


# ── what the speaker plays ───────────────────────────────────────────────────────────────────

def _posts(ha):
    return [(path.rsplit("/", 1)[1], data) for method, path, data in ha.calls if method == "POST"]


def test_pause_resume_next_and_previous_are_done_without_a_word(ha):
    player = {"entity_id": "media_player.voice_bbbbbb_media_player"}
    ha.st = "playing"
    assert sb.answer(sb.Ask("music_pause"), {}, "dev-kitchen") == (True, "", "basic_music_pause")
    assert sb.answer(sb.Ask("music_next"), {}, "dev-kitchen", "fr") == (True, "", "basic_music_next")
    assert sb.answer(sb.Ask("music_previous"), {}, "dev-kitchen") == (True, "", "basic_music_previous")
    assert sb.answer(sb.Ask("music_stop"), {}, "dev-kitchen") == (True, "", "basic_music_stop")
    ha.st = "paused"
    assert sb.answer(sb.Ask("music_resume"), {}, "dev-kitchen") == (True, "", "basic_music_resume")
    assert _posts(ha) == [("media_pause", player), ("media_next_track", player), ("media_previous_track", player),
                          ("media_stop", player), ("media_play", player)]


def test_nothing_playing_is_said_and_nothing_is_called(ha):
    for k in ("music_pause", "music_next", "music_previous", "music_stop"):
        assert sb.answer(sb.Ask(k), {}, "dev-hall") == (True, "Nothing is playing.", "basic_music_nothing")
    assert sb.answer(sb.Ask("music_resume"), {}, "dev-hall", "fr") == (True, "Rien n'est en pause.", "basic_music_nothing")
    ha.st = "playing"                                                  # already what was asked: no call, no words
    assert sb.answer(sb.Ask("music_resume"), {}, "dev-hall") == (True, "", "basic_music_resume")
    ha.st = "paused"
    assert sb.answer(sb.Ask("music_pause"), {}, "dev-hall") == (True, "", "basic_music_pause")
    assert _posts(ha) == []


def test_only_what_the_speaker_says_it_can_do(ha):
    ha.st, ha.can = "playing", 1 | 16384                               # pause and play only, as a plain voice speaker
    assert sb.answer(sb.Ask("music_next"), {}, "dev-hall") == (True, "This speaker can't skip tracks.", "basic_music_cannot")
    assert sb.answer(sb.Ask("music_previous"), {}, "dev-hall", "fr")[1] == sb.CANNOT_SKIP["fr"]
    assert _posts(ha) == []
    assert sb.answer(sb.Ask("music_stop"), {}, "dev-hall") == (True, "", "basic_music_pause")   # no stop: pausing is it
    assert _posts(ha)[-1][0] == "media_pause"
    ha.can = 4096                                                      # stop only: "pause" stops
    assert sb.answer(sb.Ask("music_pause"), {}, "dev-hall")[2] == "basic_music_stop"
    ha.can = 0
    assert sb.answer(sb.Ask("music_pause"), {}, "dev-hall") == (True, "This speaker can't do that.", "basic_music_cannot")


def test_music_with_no_speaker_or_home_assistant_out_of_reach_is_said(home, monkeypatch):
    assert sb.answer(sb.Ask("music_pause"), {}, "dev-x") == (True, sb.NO_PLAYER["en"], "basic_music_unknown")
    (home / "logos" / "speaker").write_text("ANNOUNCE_ENTITY=assist_satellite.voice_aaaaaa_assist_satellite\n")
    monkeypatch.setattr(sb, "_ha", lambda env: {"url": "http://ha.invalid", "token": "t"})
    monkeypatch.setattr(sb, "_call", FakeHA(fail=True))
    assert sb.answer(sb.Ask("music_next"), {}, "dev-x", "fr") == (True, sb.MUSIC_FAILED["fr"], "basic_music_failed")


# ── at the speaker ───────────────────────────────────────────────────────────────────────────

class Client:
    def __init__(self):
        self.started = []

    async def start_run(self, text, **kw):
        self.started.append(text)
        return "run-1"

    async def stream_events(self, run_id):
        yield SimpleNamespace(type="run_completed", text="At 3 o'clock.", terminal=True)


class Links:
    def __init__(self, client):
        self._client = client
        self.runtime = SimpleNamespace(load=lambda name: {"name": name, "model": {}, "timezone": "UTC"},
                                       runner=SimpleNamespace(http=None))

    async def health(self, name):
        pass

    async def client(self, name):
        return self._client


def _say(text, client):
    async def run():
        a = web.Application()
        a["agent_links"] = Links(client)
        vc.register(a)
        async with TestClient(TestServer(a)) as c:
            r = await c.post(vc.PATH, json={"text": text, "device_id": "pe1"},
                             headers={"Authorization": f"Bearer {vc.token()}"})
            return await r.json(), a
    return asyncio.run(run())


def test_the_time_at_the_speaker_never_reaches_the_model(home, caplog):
    caplog.set_level("INFO")
    client = Client()
    out, app = _say("What time is it?", client)
    assert client.started == []
    assert tts.unmark(out["speech"])[0].startswith("It's ") and out["continue"] is False
    assert app["voice_stats"].basics == {"basic_time": 1}
    assert "logos_voice_basics_total{kind=\"time\"} 1" in app["voice_stats"].render()
    assert "What time" not in caplog.text                      # the kind is logged, never the words
    out, _ = _say("Quelle heure est-il ?", Client())
    assert tts.unmark(out["speech"])[0].startswith("Il est ")


def test_never_mind_at_the_speaker_ends_the_turn_in_silence(home):
    client = Client()
    out, app = _say("never mind", client)
    assert client.started == [] and out["speech"] == "" and out["continue"] is False
    assert app["voice_stats"].basics == {"basic_stop": 1}


def test_next_at_the_speaker_skips_the_song_and_never_reaches_the_model(ha, caplog):
    caplog.set_level("INFO")
    ha.st = "playing"
    client = Client()
    out, app = _say("Skip this song", client)
    assert client.started == [] and out["speech"] == "" and out["continue"] is False
    assert app["voice_stats"].basics == {"basic_music_next": 1}
    assert "logos_voice_basics_total{kind=\"music_next\"} 1" in app["voice_stats"].render()
    assert _posts(ha)[-1][0] == "media_next_track" and "Skip" not in caplog.text
    for text in ("pause", "next", "previous", "resume", "stop the music"):     # none is taken for a timer or a light
        client = Client()
        _say(text, client)
        assert client.started == [], text


def test_more_than_the_time_still_goes_to_the_agent(home, monkeypatch):
    from gateway import agent_chat

    async def awake(model, http, backup=False):
        return
        yield
    monkeypatch.setattr(agent_chat, "wake_model", awake)
    monkeypatch.setattr(agent_chat, "has_backup", lambda definition: False)
    for text in ("What time is my dentist appointment?", "stop the music in the kitchen"):
        client = Client()
        out, app = _say(text, client)
        assert len(client.started) == 1 and app["voice_stats"].basics == {}
        assert tts.unmark(out["speech"])[0] == "At 3 o'clock."


def test_play_or_more_music_goes_on_with_what_is_paused_and_is_else_left_for_spotify(ha):
    """10 Dec: "play" after a pause went to the agent, which offered a scene."""
    player = {"entity_id": "media_player.voice_bbbbbb_media_player"}
    ha.st = "paused"
    assert sb.answer(sb.Ask("music_more"), {}, "dev-kitchen") == (True, "", "basic_music_resume")
    assert _posts(ha) == [("media_play", player)]
    ha.st = "idle"                                       # nothing paused on the speaker that heard it
    assert sb.answer(sb.Ask("music_more"), {}, "dev-kitchen") == (False, "", sb.MORE_ELSEWHERE)
    assert _posts(ha) == [("media_play", player)]
