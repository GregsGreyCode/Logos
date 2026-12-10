"""Music at the speaker from a person's own Spotify (gateway/speaker_music.py, gateway/spotify.py; docs/music.md)."""
import asyncio
import json
import urllib.parse

import pytest

from gateway import speaker_music as sm, spotify


# ── the words ────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, what, form, by, whose", [
    ("play some jazz", "jazz", "", "", ""),
    ("Play Kind of Blue by Miles Davis", "kind of blue", "", "miles davis", ""),
    ("play the album Random Access Memories", "random access memories", "album", "", ""),
    ("play the song Yesterday by the Beatles", "yesterday", "track", "the beatles", ""),
    ("play my playlist Sunday morning", "sunday morning", "mine", "", ""),
    ("play my road trip playlist", "road trip", "mine", "", ""),
    ("play something by Nina Simone", "nina simone", "artist", "", ""),
    ("play jazz on Bere's Spotify", "jazz", "", "", "bere"),
    ("play jazz on my Spotify", "jazz", "", "", ""),
    ("play Daft Punk on Spotify", "daft punk", "", "", ""),
    ("could you play some Radiohead please", "radiohead", "", "", ""),
    ("put on some jazz", "jazz", "", "", ""),
    ("put on the album Blue", "blue", "album", "", ""),
    ("mets du jazz", "jazz", "", "", ""),
    ("joue l'album Discovery de Daft Punk", "discovery", "album", "daft punk", ""),
    ("joue Clair de lune", "clair de lune", "", "", ""),
    ("mets la playlist Dimanche sur le Spotify de Greg", "dimanche", "playlist", "", "greg"),
    ("je veux écouter du Stromae", "stromae", "", "", ""),
])
def test_what_to_play_is_understood(text, what, form, by, whose):
    ask = sm.match(text)
    assert ask is not None and ask.kind == "play"
    assert (ask.what, ask.form, ask.by, ask.whose) == (what, form, by, whose)


@pytest.mark.parametrize("text, form", [
    ("play some music", "any"), ("play music", "any"), ("play something", "any"), ("mets de la musique", "any"),
    ("play Spotify", "any"), ("play my liked songs", "liked"), ("joue mes titres likés", "liked"),
    ("play my music on Greg's Spotify", "liked"),
])
def test_music_with_nothing_named(text, form):
    ask = sm.match(text)
    assert ask is not None and ask.kind == "play" and ask.form == form and ask.what == ""


@pytest.mark.parametrize("text", [
    "play a game", "play the news", "play BBC Radio 4", "play jazz in the kitchen", "play that video on the TV",
    "put on the kitchen light", "put on the heating", "mets le chauffage à 20", "mets la table", "lance le minuteur",
    "what time is it", "pause", "continue", "carry on", "turn the lights on", "passe l'aspirateur",
])
def test_what_is_not_music_goes_on_to_the_agent(text):
    assert sm.match(text) is None


@pytest.mark.parametrize("text, kind, level", [
    ("what's playing", "whats_playing", None), ("what song is this?", "whats_playing", None),
    ("c'est quoi cette chanson", "whats_playing", None), ("turn the music up", "volume_up", None),
    ("baisse la musique", "volume_down", None), ("music volume 40", "volume_set", 40),
    ("set the music volume to 25 percent", "volume_set", 25),
])
def test_what_is_playing_and_its_volume(text, kind, level):
    ask = sm.match(text)
    assert ask is not None and (ask.kind, ask.level) == (kind, level)


# ── whose Spotify ────────────────────────────────────────────────────────────────────────────

GREG, BERE, SAM = sm.Person("greg", "Greg"), sm.Person("bere", "Béré"), sm.Person("sam", "Sam")


def test_the_one_who_spoke_plays_from_their_own():
    p, instead = sm.choose(sm.Ask("play", "jazz"), "bere", [GREG, BERE], [GREG, BERE], "en")
    assert p == BERE and instead is None


def test_a_name_said_wins_over_the_voice_however_it_was_spelt():
    for heard in ("bere", "berry", "beray"):
        p, instead = sm.choose(sm.Ask("play", "jazz", whose=heard), "greg", [GREG, BERE], [GREG, BERE], "en")
        assert p == BERE and instead is None, heard


def test_a_name_nobody_here_has_is_said_and_nothing_plays():
    p, instead = sm.choose(sm.Ask("play", "jazz", whose="olivia"), "greg", [GREG, BERE], [GREG, BERE], "en")
    assert p is None and instead.intent == "music_whose_unknown" and not instead.ask


def test_a_voice_not_recognised_is_asked_whose_when_two_are_connected():
    p, instead = sm.choose(sm.Ask("play", "jazz"), "", [GREG, BERE], [GREG, BERE], "en")
    assert p is None and instead.ask and instead.reply == "Whose Spotify: Greg’s or Béré’s?"
    _, fr = sm.choose(sm.Ask("play", "jazz"), "", [GREG, BERE], [GREG, BERE], "fr")
    assert fr.reply == "Quel Spotify : celui de Greg ou celui de Béré ?"


def test_a_voice_not_recognised_uses_the_only_account_there_is():
    p, instead = sm.choose(sm.Ask("play", "jazz"), "", [GREG], [GREG, BERE], "en")
    assert p == GREG and instead is None


def test_someone_recognised_but_not_connected_is_told_and_no_other_account_is_used():
    p, instead = sm.choose(sm.Ask("play", "jazz"), "sam", [GREG, BERE], [GREG, BERE, SAM], "en")
    assert p is None and instead.intent == "music_not_connected" and "Sam" in instead.reply


def test_nobody_connected_is_said():
    p, instead = sm.choose(sm.Ask("play", "jazz"), "greg", [], [GREG], "en")
    assert p is None and instead.intent == "music_nobody"


def test_the_answer_to_whose():
    ask = sm.Ask("play", "jazz")
    for heard, want in (("Greg's", GREG), ("Berry", BERE), ("on Greg's Spotify", GREG), ("celui de Béré", BERE)):
        sm._pending["spk"] = (100.0, ask, [GREG, BERE])
        assert sm.answer_whose("spk", heard, now=105.0) == (ask, want, True), heard
    sm._pending["spk"] = (100.0, ask, [GREG, BERE])
    assert sm.answer_whose("spk", "never mind", now=105.0) == (ask, None, True)
    sm._pending["spk"] = (100.0, ask, [GREG, BERE])
    assert sm.answer_whose("spk", "what time is it", now=105.0) == (None, None, False)
    assert "spk" not in sm._pending                      # asked once: anything else drops the question
    sm._pending["spk"] = (100.0, ask, [GREG, BERE])
    assert sm.answer_whose("spk", "Greg", now=100.0 + sm.ASK_KEEP_S + 1) == (None, None, False)


def test_what_is_said_names_the_account_only_when_there_are_several():
    found = {"title": "Kind of Blue", "by": "Miles Davis", "kind": "album"}
    assert sm.said_playing(found, None, "en") == "Playing Kind of Blue by Miles Davis."
    assert sm.said_playing(found, GREG, "en") == "Playing Kind of Blue by Miles Davis, on Greg’s Spotify."
    assert sm.said_playing(found, BERE, "fr") == "Je lance Kind of Blue de Miles Davis, sur le Spotify de Béré."
    assert sm.said_playing({"title": "Sunday", "kind": "playlist"}, None, "en") == "Playing the playlist Sunday."


# ── Spotify, played by a stand-in ────────────────────────────────────────────────────────────

class Fake:
    """Spotify's answers, and what it was asked."""

    def __init__(self):
        self.calls, self.devices = [], [{"id": "d1", "name": "Echo Studio", "type": "Speaker", "is_active": False}]
        self.player = None
        self.premium = True
        self.search = {"tracks": {"items": [{"uri": "spotify:track:t1", "name": "So What", "artists": [{"name": "Miles Davis"}]}]},
                       "artists": {"items": [{"uri": "spotify:artist:a1", "name": "Miles Davis"}]},
                       "albums": {"items": [{"uri": "spotify:album:b1", "name": "Kind of Blue", "artists": [{"name": "Miles Davis"}]}]},
                       "playlists": {"items": [None, {"uri": "spotify:playlist:p1", "name": "Jazz Classics"}]}}
        self.playlists = [{"uri": "spotify:playlist:own1", "name": "Sunday Morning"}]
        self.liked = [{"track": {"uri": "spotify:track:l1"}}, {"track": {"uri": "spotify:track:l2"}}]

    def __call__(self, method, url, data, headers):
        u = urllib.parse.urlsplit(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        body = json.loads(data) if data and headers.get("Content-Type") == "application/json" else None
        self.calls.append((method, u.path, q, body, headers.get("Authorization", "")))
        if u.path == "/api/token":
            f = dict(urllib.parse.parse_qsl(data.decode()))
            if f.get("refresh_token") == "dead":
                return 400, b'{"error": "invalid_grant"}'
            return 200, json.dumps({"access_token": "at-" + f.get("refresh_token", f.get("code", "")), "expires_in": 3600,
                                    "refresh_token": "rt-new" if f["grant_type"] == "authorization_code" else ""}).encode()
        path = u.path[len("/v1"):]
        if path == "/me":
            return 200, json.dumps({"id": "u1", "display_name": "Greg P", "product": "premium" if self.premium else "free"}).encode()
        if path == "/me/player/devices":
            return 200, json.dumps({"devices": self.devices}).encode()
        if path == "/me/player" and method == "GET":
            return (200, json.dumps(self.player).encode()) if self.player else (204, b"")
        if path == "/search":
            return 200, json.dumps({k: v for k, v in self.search.items() if k[:-1] in q["type"].split(",")}).encode()
        if path == "/me/playlists":
            return 200, json.dumps({"items": self.playlists}).encode()
        if path == "/me/tracks":
            return 200, json.dumps({"items": self.liked}).encode()
        if path == "/me/player/play":
            if not self.premium:
                return 403, b'{"error": {"status": 403, "message": "Player command failed", "reason": "PREMIUM_REQUIRED"}}'
            if q.get("device_id") and q["device_id"] not in [d["id"] for d in self.devices]:
                return 404, b'{"error": {"status": 404, "reason": "NO_ACTIVE_DEVICE"}}'
            return 204, b""
        return 204, b""

    def did(self, method, path):
        return [c for c in self.calls if c[0] == method and c[1] == "/v1" + path]


@pytest.fixture
def env(tmp_path):
    e = {"XDG_CONFIG_HOME": str(tmp_path), "HOME": str(tmp_path)}
    spotify.set_app_id(e, "0123456789abcdef0123456789abcdef")
    for u in ("greg", "bere"):
        spotify._write(spotify._login_file(e, u), {"refresh_token": "rt-" + u, "access_token": "at-" + u,
                                                   "expires": 9e12, "name": u.capitalize(), "premium": True})
    spotify.set_player(e, None, "Echo Studio", "d1")
    return e


def test_it_plays_on_the_households_speaker_from_that_persons_account(env):
    f = Fake()
    got = sm.play(env, sm.Ask("play", "kind of blue", by="miles davis"), BERE, spotify.player(env, None), True, "en", f)
    assert got.reply == "Playing So What by Miles Davis, on Béré’s Spotify." and got.intent == "music_play"
    (_, _, q, body, auth), = f.did("PUT", "/me/player/play")
    assert q == {"device_id": "d1"} and body == {"uris": ["spotify:track:t1"]} and auth == "Bearer at-bere"


def test_a_name_that_is_exactly_an_artist_or_an_album_plays_that(env):
    f = Fake()
    assert sm.play(env, sm.Ask("play", "miles davis"), GREG, spotify.player(env, None), False, "en", f).reply == "Playing Miles Davis."
    assert f.did("PUT", "/me/player/play")[-1][3] == {"context_uri": "spotify:artist:a1"}
    assert sm.play(env, sm.Ask("play", "kind of blue"), GREG, spotify.player(env, None), False, "en", f).reply \
        == "Playing Kind of Blue by Miles Davis."
    assert f.did("PUT", "/me/player/play")[-1][3] == {"context_uri": "spotify:album:b1"}


def test_a_kind_of_music_plays_a_playlist_of_it_and_their_own_playlist_wins(env):
    f = Fake()
    assert sm.play(env, sm.Ask("play", "jazz"), GREG, spotify.player(env, None), False, "en", f).reply \
        == "Playing the playlist Jazz Classics."
    assert sm.play(env, sm.Ask("play", "sunday morning"), GREG, spotify.player(env, None), False, "en", f).reply \
        == "Playing the playlist Sunday Morning."
    assert f.did("PUT", "/me/player/play")[-1][3] == {"context_uri": "spotify:playlist:own1"}
    assert sm.play(env, sm.Ask("play", "sunday", form="mine"), GREG, spotify.player(env, None), False, "en", f).intent == "music_play"
    assert sm.play(env, sm.Ask("play", "no such list", form="mine"), GREG, spotify.player(env, None), False, "en", f).intent \
        == "music_not_found"


def test_liked_songs_and_music_with_nothing_named(env):
    f = Fake()
    assert sm.play(env, sm.Ask("play", form="liked"), GREG, spotify.player(env, None), False, "en", f).reply == "Playing your liked songs."
    assert f.did("PUT", "/me/player/play")[-1][3] == {"uris": ["spotify:track:l1", "spotify:track:l2"]}
    f.player = {"is_playing": False, "device": {"id": "d1", "name": "Echo Studio"}, "item": {"name": "So What", "artists": []}}
    assert sm.play(env, sm.Ask("play", form="any"), GREG, spotify.player(env, None), False, "en", f).reply == "Playing music."
    assert f.did("PUT", "/me/player/play")[-1][3] is None            # goes on with what was there


def test_a_speaker_spotify_no_longer_lists_is_tried_by_its_kept_id_and_said_when_it_does_not_wake(env):
    f = Fake()
    f.devices = []
    got = sm.play(env, sm.Ask("play", "jazz"), GREG, spotify.player(env, None), False, "en", f)
    assert got.intent == "music_no_device" and "Echo Studio" in got.reply
    assert f.did("PUT", "/me/player/play")[-1][2] == {"device_id": "d1"}


def test_not_premium_and_a_login_that_ended_are_said(env):
    f = Fake()
    f.premium = False
    assert sm.play(env, sm.Ask("play", "jazz"), GREG, spotify.player(env, None), False, "en", f).intent == "music_premium"
    login = spotify.login(env, "greg")
    login.update(refresh_token="dead", expires=0)
    spotify._write(spotify._login_file(env, "greg"), login)
    got = sm.play(env, sm.Ask("play", "jazz"), GREG, spotify.player(env, None), True, "en", Fake())
    assert got.intent == "music_sign_in" and got.reply.startswith("Greg’s Spotify needs connecting again")
    assert spotify.stale(env, "greg")


def test_pause_next_and_the_volume_go_to_the_account_that_is_playing(env):
    f = Fake()
    assert not sm.control(env, None, [GREG, BERE], "music_pause", "en", http=f).handled      # nothing plays: not ours
    assert not sm.control(env, None, [GREG, BERE], "whats_playing", "en", http=f).handled    # a question for the agent
    assert sm.control(env, None, [GREG, BERE], "volume_up", "en", http=f).reply == "Nothing is playing."
    f.player = {"is_playing": True, "device": {"id": "d1", "name": "Echo Studio", "volume_percent": 40},
                "item": {"name": "So What", "artists": [{"name": "Miles Davis"}]}}
    assert sm.control(env, None, [GREG, BERE], "music_pause", "en", http=f).intent == "music_pause"
    assert len(f.did("PUT", "/me/player/pause")) == 1
    assert sm.control(env, None, [GREG], "music_next", "en", http=f).handled and f.did("POST", "/me/player/next")
    assert sm.control(env, None, [GREG], "whats_playing", "en", http=f).reply == "That's So What by Miles Davis."
    assert sm.control(env, None, [GREG], "volume_up", "en", http=f).reply == "Music at 50%."
    assert f.did("PUT", "/me/player/volume")[-1][2] == {"volume_percent": "50", "device_id": "d1"}
    assert sm.control(env, None, [GREG], "volume_set", "fr", level=20, http=f).reply == "Musique à 20 %."


# ── signing in ───────────────────────────────────────────────────────────────────────────────

def test_sign_in_keeps_a_login_only_for_whoever_started_it(tmp_path):
    e = {"XDG_CONFIG_HOME": str(tmp_path), "HOME": str(tmp_path)}
    with pytest.raises(spotify.Refused):
        spotify.set_app_id(e, "not-an-id")
    spotify.set_app_id(e, "0123456789ABCDEF0123456789abcdef")
    cid = spotify.app_id(e)
    url = spotify.start(cid, "greg", "https://logos.example/api/v2/spotify/callback", now=1000.0)
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert q["client_id"] == cid and q["code_challenge_method"] == "S256" and "user-modify-playback-state" in q["scope"]
    with pytest.raises(spotify.Refused):                 # someone else's browser came back with it
        spotify.finish(e, cid, q["state"], "code1", "bere", http=Fake(), now=1001.0)
    url = spotify.start(cid, "greg", "https://logos.example/api/v2/spotify/callback", now=1000.0)
    state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))["state"]
    f = Fake()
    assert spotify.finish(e, cid, state, "code1", "greg", http=f, now=1001.0) == {"name": "Greg P", "premium": True, "since": 1001}
    assert f.calls[0][1] == "/api/token"
    path = spotify._login_file(e, "greg")
    assert path.stat().st_mode & 0o777 == 0o600 and spotify.connected(e, "greg") and not spotify.connected(e, "bere")
    with pytest.raises(spotify.Refused):                 # a state is used once
        spotify.finish(e, cid, state, "code1", "greg", http=Fake(), now=1002.0)
    assert spotify.disconnect(e, "greg") and spotify.account(e, "greg") is None
    assert spotify.login(e, "../app") == {} and spotify.login(e, "app") == {}


# ── the speaker's turn ───────────────────────────────────────────────────────────────────────

class Rt:
    def __init__(self, env):
        self.env = env


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def house(env, monkeypatch):
    monkeypatch.setattr(sm, "household", lambda rt, agent, definition: (None, [GREG, BERE, SAM]))
    sm._pending.clear()
    return env


def test_at_the_speaker_by_voice_by_name_and_by_asking(house):
    f, rt = Fake(), Rt(house)
    got = run(sm.at_speaker(None, rt, "household", {}, "play some jazz", "spk", "bere", "en", f))
    assert got.reply == "Playing the playlist Jazz Classics, on Béré’s Spotify."
    got = run(sm.at_speaker(None, rt, "household", {}, "play some jazz on Greg's Spotify", "spk", "bere", "en", f))
    assert got.reply.endswith("on Greg’s Spotify.") and f.calls[-1][4] == "Bearer at-greg"
    got = run(sm.at_speaker(None, rt, "household", {}, "play some jazz", "spk", "", "en", f))
    assert got.ask and got.intent == "music_whose" and not f.did("PUT", "/me/player/play")[2:]
    got = run(sm.at_speaker(None, rt, "household", {}, "Berry's", "spk", "", "en", f))
    assert got.reply == "Playing the playlist Jazz Classics, on Béré’s Spotify." and f.calls[-1][4] == "Bearer at-bere"
    got = run(sm.at_speaker(None, rt, "household", {}, "play some jazz", "spk", "sam", "en", f))
    assert got.intent == "music_not_connected"
    assert not run(sm.at_speaker(None, rt, "household", {}, "what's the weather", "spk", "greg", "en", f)).handled


def test_at_the_speaker_with_nothing_set_up(tmp_path, monkeypatch):
    e = {"XDG_CONFIG_HOME": str(tmp_path), "HOME": str(tmp_path)}
    monkeypatch.setattr(sm, "household", lambda rt, agent, definition: (None, [GREG]))
    got = run(sm.at_speaker(None, Rt(e), "household", {}, "play some jazz", "spk", "greg", "en", Fake()))
    assert got.intent == "music_not_set_up"
    assert not run(sm.at_speaker(None, Rt(e), "household", {}, "what's playing", "spk", "greg", "en", Fake())).handled
    spotify.set_app_id(e, "0123456789abcdef0123456789abcdef")
    assert run(sm.at_speaker(None, Rt(e), "household", {}, "play some jazz", "spk", "greg", "en", Fake())).intent == "music_nobody"
    spotify._write(spotify._login_file(e, "greg"), {"refresh_token": "rt", "access_token": "at", "expires": 9e12})
    assert run(sm.at_speaker(None, Rt(e), "household", {}, "play some jazz", "spk", "greg", "en", Fake())).intent == "music_no_speaker"


def test_a_stop_with_nothing_on_the_speaker_itself_pauses_the_spotify_music(house):
    f = Fake()
    assert not run(sm.instead_of_basic(None, Rt(house), "household", {}, "music_stop", "en", f)).handled
    f.player = {"is_playing": True, "device": {"id": "d1", "name": "Echo Studio"}, "item": {"name": "So What"}}
    got = run(sm.instead_of_basic(None, Rt(house), "household", {}, "music_stop", "en", f))
    assert got.handled and got.reply == "" and f.did("PUT", "/me/player/pause")


@pytest.mark.parametrize("text", ["play", "Play.", "play more music", "more music", "play some more",
                                  "play more", "continue playing", "put the music back on"])
def test_play_alone_or_more_music_is_a_request_for_music_not_the_agents(text):
    """10 Dec: these went to the agent, which offered to turn on a scene."""
    ask = sm.match(text)
    assert ask is not None and ask.kind == "play" and ask.form == "any"
