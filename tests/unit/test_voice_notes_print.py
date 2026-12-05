"""Voice notes teach the voice print (5 Dec): a note recorded in Logos by a signed-in person is a labelled sample
of their voice, kept as a set of its own with its own self-test and state, and never counted towards the
house speaker's switching on. Made-up vectors only: no voices."""
import asyncio
import math
import random

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import gateway.auth.db as auth_db
from gateway import voice_id as vi
from gateway import voiceprint as vp

DIM = 192
RNG = random.Random(11)


def unit(rng):
    return vp.normalise([rng.gauss(0, 1) for _ in range(DIM)])


def near(base, rng=RNG, noise=0.6):
    return vp.normalise([b + noise * rng.gauss(0, 1) / math.sqrt(DIM) for b in base])


GARY, BELA, GUEST = unit(RNG), unit(RNG), unit(RNG)
COHORT = [unit(RNG) for _ in range(40)]
SPEAKER_COHORT = [unit(RNG) for _ in range(40)]
GOOD = {"speech": 9.0, "snr": 22, "clipped": False, "level": -24}
T0 = 1_800_000_000


def print_of(base):
    return vp.enrol([near(base) for _ in range(5)], COHORT, speaker_cohort=SPEAKER_COHORT)


def note_of(base, pieces=3, **q):
    return {"embedding": near(base), "pieces": [near(base) for _ in range(pieces)], "quality": {**GOOD, **q}}


def send(prints, owner, base, n, t0=T0, per_day=10, first=0, **q):
    out = []
    for i in range(n):
        at = t0 + (i // per_day) * 86400 + i * 60
        out.append(vi.note_sync(prints, owner, note_of(base, **q), COHORT, f"note:{owner}:{first + i}", now=at))
    return out


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(auth_db, "_DB_PATH", None)
    auth_db.init_db(tmp_path)
    auth_db.create_user("g@example.org", "gary", "x", display_name="Gary")
    auth_db.create_user("b@example.org", "bela", "x", display_name="Béla")
    monkeypatch.setenv("LOGOS_HOME", str(tmp_path / "logos"))
    vi._cohort.clear()
    yield
    vi._cohort.clear()


# ── one note ─────────────────────────────────────────────────────────

def test_a_note_from_the_persons_own_account_is_kept_as_theirs_and_tested_first():
    prints = {"gary": print_of(GARY), "bela": print_of(BELA)}
    got = vi.note_sync(prints, "gary", note_of(GARY, pieces=6), COHORT, "note:1", now=T0)
    p = prints["gary"]
    assert got["changed"] == {"gary"} and got["why"] in ("recognised", "nearest")
    assert p.note_ids == ["note:1"] and len(p.notes) == 1 + vp.NOTE_PIECES_KEPT       # the whole, and two pieces of six
    assert [m["src"] for m in p.note_meta] == [vp.NOTE] * 3 and [m["part"] for m in p.note_meta] == [0, 1, 2]
    assert p.note_trials == [{"at": float(T0), "ok": True, "score": p.note_trials[0]["score"], "id": "note:1", "src": vp.NOTE}]
    assert p.note_threshold is not None and prints["bela"].notes == []                # only the sender's print


def test_the_same_recording_twice_is_one_note():
    prints = {"gary": print_of(GARY)}
    first = note_of(GARY)
    vi.note_sync(prints, "gary", first, COHORT, "note:1", now=T0)
    again = vi.note_sync(prints, "gary", first, COHORT, "note:1", now=T0 + 5)
    assert again["why"] == "already kept" and prints["gary"].note_ids == ["note:1"] and len(prints["gary"].note_trials) == 1
    assert vi.note_key(b"abc") == vi.note_key(b"abc") != vi.note_key(b"abd") and "abc" not in vi.note_key(b"abc")


@pytest.mark.parametrize("q, why", [({"speech": 1.2}, "too short"), ({"snr": 5}, "too noisy"), ({"clipped": True}, "too noisy")])
def test_a_note_too_short_or_too_noisy_teaches_nothing(q, why):
    prints = {"gary": print_of(GARY)}
    got = vi.note_sync(prints, "gary", note_of(GARY, **q), COHORT, "note:1", now=T0)
    assert got == {"changed": set(), "states": {}, "why": why} and prints["gary"].notes == [] and prints["gary"].note_trials == []


def test_someone_without_a_voice_print_is_never_given_one():
    prints = {"bela": print_of(BELA)}
    got = vi.note_sync(prints, "gary", note_of(GARY), COHORT, "note:1", now=T0)
    assert got["why"] == "no print" and set(prints) == {"bela"} and prints["bela"].notes == []


def test_switched_off_nothing_is_learned():
    prints = {"gary": print_of(GARY)}
    prints["gary"].note_off = True
    assert vi.note_sync(prints, "gary", note_of(GARY), COHORT, "note:1", now=T0)["why"] == "switched off"
    assert prints["gary"].notes == [] and vp.Profile.from_json(prints["gary"].to_json()).note_off is True


# ── the wrong voice on the right account ─────────────────────────────

def test_someone_else_talking_into_my_phone_is_held_back_not_learned_and_not_a_miss():
    prints = {"gary": print_of(GARY), "bela": print_of(BELA)}
    send(prints, "gary", GARY, 3)
    other = vi.note_sync(prints, "gary", note_of(BELA), COHORT, "note:x", now=T0 + 999)       # sounds like Béla
    guest = vi.note_sync(prints, "gary", note_of(GUEST), COHORT, "note:y", now=T0 + 1999)     # sounds like nobody here
    p = prints["gary"]
    assert other["why"] == "someone_else" and guest["why"] in ("unlike", "stranger", "someone_else")
    assert p.note_ids == ["note:gary:0", "note:gary:1", "note:gary:2"] and prints["bela"].notes == []
    assert [t["ok"] for t in p.note_trials] == [True, True, True, None, None]
    assert p.note_progress()["held"] == 2 and p.note_progress()["hits"] == 3


def test_a_note_never_goes_into_another_persons_print_however_it_sounds():
    """A voice note in a group from one person is theirs alone: the owner is the account, and the only print
    ``note_sync`` may add to is the owner's."""
    prints = {"gary": print_of(GARY), "bela": print_of(BELA)}
    vi.note_sync(prints, "gary", note_of(BELA), COHORT, "note:1", now=T0)
    assert prints["bela"].notes == [] and prints["bela"].note_trials == [] and prints["gary"].notes == []


# ── a set of its own: nothing at the speaker changes ─────────────────

def test_notes_do_not_count_towards_the_speaker_switching_on():
    prints = {"gary": print_of(GARY)}
    before = prints["gary"].progress()
    send(prints, "gary", GARY, 60, per_day=12)
    p = prints["gary"]
    assert len(p.note_ids) >= vp.NOTE_ON_NOTES and p.note_state == vp.ACTIVE          # recognised in voice notes
    now = p.progress()
    assert (now["labelled"], now["days"], now["window"], now["hits"]) == (before["labelled"], before["days"], 0, 0)
    assert "50 more commands at the speaker" in now["missing"] and p.state == vp.LEARNING and p.review() is None
    assert p.speaker_samples == [] and p.trials == [] and len(p.samples) == p.fixed   # the speaker's set is untouched
    assert p.summary()["speaker"] == 0 and p.summary()["samples"] == p.fixed


def test_a_speaker_command_is_scored_as_before_whatever_the_notes_say():
    # Both read back from the store: it keeps samples to 5 decimals, so comparing a stored copy with one that
    # never was differs by ~1e-6, about pytest.approx's tolerance, and failed for some random draws.
    plain = vp.Profile.from_json(print_of(GARY).to_json())
    taught = vp.Profile.from_json(plain.to_json())
    prints = {"gary": taught}
    send(prints, "gary", GARY, 20)
    e = near(GARY)
    assert taught.score(e, vp.SPEAKER) == plain.score(e, vp.SPEAKER)
    assert taught.threshold_for(vp.SPEAKER) == plain.threshold_for(vp.SPEAKER)
    assert taught.score(e, vp.NOTE) != pytest.approx(plain.score(e, vp.NOTE), abs=1e-6)       # the notes' own score moved


def test_recognised_in_voice_notes_needs_notes_over_days_and_tells_the_person():
    prints = {"gary": print_of(GARY)}
    one_day = send(prints, "gary", GARY, 35, per_day=100)
    p = prints["gary"]
    assert p.note_state == vp.LEARNING and not any(g["states"] for g in one_day)
    assert "voice notes on 2 more days" in p.note_progress()["missing"]
    later = send(prints, "gary", GARY, 30, t0=T0 + 86400, per_day=15, first=100)
    assert p.note_state == vp.ACTIVE and [g["states"] for g in later if g["states"]] == [{"gary": vi.NOTES_ON}]
    title, text = vi.told(vi.NOTES_ON)
    assert "voice notes" in title and "speaker" in text


def test_it_goes_back_to_learning_when_the_notes_stop_being_recognised():
    prints = {"gary": print_of(GARY)}
    send(prints, "gary", GARY, 60, per_day=12)
    p = prints["gary"]
    assert p.note_state == vp.ACTIVE
    for i in range(8):                                      # let in, but the print as it was did not know them
        p.record_note_trial(False, 0.4, f"miss{i}", T0 + 9 * 86400 + i)
    assert p.note_review(now=T0 + 9 * 86400 + 60) == vp.LEARNING and p.note_state == vp.LEARNING


def test_another_person_of_the_house_taken_for_me_in_notes_keeps_it_learning():
    prints = {"gary": print_of(GARY), "bela": print_of(BELA)}
    send(prints, "bela", BELA, 5)
    assert vi.note_false_accepts(prints, "gary") == 0
    prints["gary"].note_threshold = -1.0                    # so loose that Béla's notes pass as Gary's
    assert vi.note_false_accepts(prints, "gary") == 5
    assert "not taking anyone else for you" in prints["gary"].note_progress(5)["missing"]


# ── at the speaker: only when the speaker's own samples say so ───────

def at_speaker(base, shift, n=8):
    """A print with ``n`` labelled commands heard at a speaker that adds ``shift`` to every voice, and ten notes."""
    room = unit(random.Random(3))
    p = print_of(base)
    for i in range(n):
        e = vp.normalise([a + shift * b for a, b in zip(near(base), room)])
        p.add_speaker(e, {**GOOD, "speech": 2.5}, "name", heard=f"c{i}", now=T0 + i * 30000)
    for i in range(10):
        p.add_note(near(base), [near(base)], GOOD, heard=f"n{i}", now=T0 + i * 40000)
    return p


def test_the_notes_are_left_out_at_the_speaker_until_it_has_heard_enough_itself():
    p = at_speaker(GARY, 0.0, n=vp.WEIGH_MIN - 1)
    assert p.weigh_notes(SPEAKER_COHORT) is False and p.speaker_set == p.samples and "notes" not in p.speaker_cohort
    assert p.note_summary()["at_speaker"] is False


def test_a_speaker_that_sounds_unlike_the_phone_keeps_the_notes_out():
    p = at_speaker(GARY, 1.5)
    assert p.weigh_notes(SPEAKER_COHORT) is False and p.speaker_set == p.samples
    assert p.speaker_cohort["notes"]["used"] is False and p.speaker_cohort["notes"]["of"] == 8


def test_whichever_way_it_goes_the_switch_on_counts_only_the_speaker(monkeypatch):
    p = at_speaker(GARY, 0.0)
    before = p.progress()
    monkeypatch.setattr(vp, "WEIGH_GAIN", -1.0)             # so the notes are surely taken
    assert p.weigh_notes(SPEAKER_COHORT) is True and len(p.speaker_set) == len(p.samples) + len(p.notes)
    now = p.progress()
    assert (now["labelled"], now["days"], now["window"]) == (before["labelled"], before["days"], before["window"]) and now["labelled"] == 8
    back = vp.Profile.from_json(p.to_json())
    assert back.speaker_notes is True and back.note_summary()["at_speaker"] is True
    assert back.score(near(GARY), vp.PHONE) == pytest.approx(p._score(p.samples, near(GARY)), abs=0.2)
    back.forget_notes()
    assert back.speaker_notes is False and back.speaker_set == back.samples


# ── the store ────────────────────────────────────────────────────────

def test_one_long_note_cannot_crowd_the_others_out():
    p = print_of(GARY)
    for i in range(45):
        p.add_note(near(GARY), [near(GARY) for _ in range(20)], GOOD, heard=f"n{i}", now=T0 + (i // 9) * 86400 + i)
    assert len(p.notes) == vp.NOTE_KEEP and len(p.note_ids) == 45                    # pieces went, every note stayed
    assert sum(1 for m in p.note_meta if m["part"]) == vp.NOTE_KEEP - 45
    for i in range(45, 80):
        p.add_note(near(GARY), [near(GARY) for _ in range(20)], GOOD, heard=f"n{i}", now=T0 + (i // 9) * 86400 + i)
    assert len(p.notes) <= vp.NOTE_KEEP and len({m["day"] for m in p.note_meta}) >= 5      # days stay spread
    assert vp.spread(list(range(10)), 2) == [0, 9] and vp.spread([1], 2) == [1] and vp.spread([1, 2, 3], 1) == [2]


def test_kept_and_read_back_and_recording_again_keeps_the_notes():
    prints = {"gary": print_of(GARY)}
    send(prints, "gary", GARY, 4)
    back = vp.Profile.from_json(prints["gary"].to_json())
    assert back.note_ids == prints["gary"].note_ids and back.note_trials == prints["gary"].note_trials
    assert back.note_threshold == prints["gary"].note_threshold and back.note_state == vp.LEARNING
    again = vp.enrol([near(GARY) for _ in range(4)], COHORT, before=back)
    assert again.note_ids == back.note_ids and len(again.samples) == 9
    old = vp.Profile.from_json({k: v for k, v in back.to_json().items() if k != "notes"})   # a print from before 5 Dec
    assert old.notes == [] and old.note_state == vp.LEARNING and old.note_off is False
    assert back.forget_notes() == 4 and back.notes == [] and back.note_trials == [] and back.note_threshold is None


def test_what_settings_is_shown_has_counts_and_no_voices():
    prints = {"gary": print_of(GARY)}
    send(prints, "gary", GARY, 4)
    s = vi._summary(prints, "gary")
    assert s["notes"]["on"] is True and s["notes"]["state"] == vp.LEARNING
    assert s["notes"]["progress"]["notes"] == 4 and s["notes"]["progress"]["hits"] == 4 and s["notes"]["progress"]["days"] == 1
    assert "26 more voice notes" in s["notes"]["progress"]["missing"]
    assert "samples" not in s["notes"] and not any(isinstance(v, list) and v and isinstance(v[0], list) for v in s["notes"].values())


# ── from the microphone button to the print ──────────────────────────

def test_a_recording_in_logos_reaches_the_senders_print_only(db, monkeypatch):
    asked = []

    async def fake(method, path, *, data=None, timeout=vi.TIMEOUT_S):
        asked.append((method, path, len(data or b"")))
        if path == "/cohort":
            return {"cohort": COHORT}
        if path == "/embed?note=1":
            return note_of(GARY)
        raise AssertionError(path)
    monkeypatch.setattr(vi, "_stt", fake)
    vi.save_print("gary", print_of(GARY))
    vi.save_print("bela", print_of(BELA))

    async def run():
        app = {}
        out = [await vi.note(app, "gary", b"recording-1"), await vi.note(app, "gary", b"recording-1"),
               await vi.note(app, "nobody", b"recording-2"), await vi.note(app, "gary", b"x" * (vi.NOTE_MAX_BYTES + 1)),
               await vi.note(app, "", b"recording-3")]
        assert vi.note_later(app, "gary", b"recording-4") is True
        await asyncio.gather(*app["voice_note_tasks"])
        return out
    out = asyncio.run(run())
    assert out[0] in ("recognised", "nearest") and out[1:] == ["already kept", "no print", "too large", "too large"]
    prints = vi.load_prints()
    assert len(prints["gary"].note_ids) == 2 and prints["bela"].notes == []
    assert [a for a in asked if a[1].startswith("/embed")] == [("POST", "/embed?note=1", 11), ("POST", "/embed?note=1", 11)]


def test_a_container_that_is_down_is_never_in_the_way(db, monkeypatch):
    async def down(method, path, *, data=None, timeout=vi.TIMEOUT_S):
        raise ConnectionError("down")
    monkeypatch.setattr(vi, "_stt", down)
    vi.save_print("gary", print_of(GARY))
    assert asyncio.run(vi.note({}, "gary", b"recording")) == "failed" and vi.load_prints()["gary"].notes == []


def test_too_many_waiting_and_the_newest_is_let_go():
    async def run():
        app = {"voice_note_tasks": {object() for _ in range(vi.NOTE_WAITING)}}
        return vi.note_later(app, "gary", b"recording")
    assert asyncio.run(run()) is False


def test_the_microphone_endpoint_hands_the_recording_on_after_the_words(monkeypatch):
    from gateway import dashboard_api as d
    seen = []
    monkeypatch.setattr(vi, "note_later", lambda app, user, audio: seen.append((user, audio)))
    d._voice_note_heard({}, {"username": "gary"}, b"audio")
    assert seen == [("gary", b"audio")]
    monkeypatch.setattr(vi, "note_later", lambda *a: 1 / 0)
    d._voice_note_heard({}, {"username": "gary"}, b"audio")           # never in the way of the words


# ── the switch ───────────────────────────────────────────────────────

def test_the_person_switches_it_off_and_forgets(db, monkeypatch):
    from gateway import dashboard_api as d
    monkeypatch.setattr(d, "_user", lambda r: {"id": "gary", "username": "gary", "display_name": "Gary", "role": "user"})
    p = print_of(GARY)
    send({"gary": p}, "gary", GARY, 3)
    vi.save_print("gary", p)

    async def run():
        app = web.Application()
        app.router.add_post("/api/v2/voiceprint/notes", vi.handle_notes)
        async with TestClient(TestServer(app)) as c:
            bad = (await c.post("/api/v2/voiceprint/notes", json={"on": "yes"})).status
            off = await (await c.post("/api/v2/voiceprint/notes", json={"on": False})).json()
            kept = len(vi.load_prints()["gary"].note_ids)
            gone = await (await c.post("/api/v2/voiceprint/notes", json={"forget": True})).json()
            return bad, off, kept, gone
    bad, off, kept, gone = asyncio.run(run())
    assert bad == 400 and off["summary"]["notes"]["on"] is False and kept == 3        # off keeps what it learned
    assert gone["summary"]["notes"]["progress"]["notes"] == 0 and gone["summary"]["notes"]["on"] is False
    assert asyncio.run(_as(lambda c: c.post("/api/v2/voiceprint/notes", json={"on": True}), "bela", monkeypatch)) == 409


async def _as(call, user, monkeypatch):
    from gateway import dashboard_api as d
    monkeypatch.setattr(d, "_user", lambda r: {"id": user, "username": user, "display_name": user, "role": "user"})
    app = web.Application()
    app.router.add_post("/api/v2/voiceprint/notes", vi.handle_notes)
    async with TestClient(TestServer(app)) as c:
        return (await call(c)).status
