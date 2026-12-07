"""The house speaker learns (2 Dec, stage 1): opt-in clips and who they may belong to, retention, mistakes marked
by themselves, household words from corrections, the wake words' tuning bounds, and who may see what."""
import asyncio
import math
import os
import random
import stat
import time

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import gateway.auth.db as auth_db
from gateway import household_words as hw
from gateway import stt
from gateway import voice_id as vi
from gateway import voice_learn as vl
from gateway import voiceprint as vp
from gateway import wake
from gateway import wake_tune as wt

DIM = 192
RNG = random.Random(11)


def unit(rng):
    return vp.normalise([rng.gauss(0, 1) for _ in range(DIM)])


def near(base, rng, noise=0.6):
    return vp.normalise([b + noise * rng.gauss(0, 1) / math.sqrt(DIM) for b in base])


ALEX, SAM = unit(RNG), unit(RNG)
COHORT = [unit(RNG) for _ in range(40)]


def print_of(base, active=True):
    p = vp.enrol([near(base, RNG) for _ in range(5)], COHORT, speaker_cohort=COHORT)
    p.state = vp.ACTIVE if active else vp.LEARNING
    return p


def who_for(user, e, speech=2.5, row_id=1):
    return vi.Who(vp.ME, user, user.capitalize(), 0.9,
                  heard={"id": row_id, "at": time.time(), "embedding": e, "speech": speech, "snr": 20})


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path), "XDG_STATE_HOME": str(tmp_path / "state"), "XDG_CONFIG_HOME": str(tmp_path / "config")}


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(auth_db, "_DB_PATH", None)
    auth_db.init_db(tmp_path)
    auth_db.create_user("a@example.org", "alex", "x", display_name="Alex")
    auth_db.create_user("s@example.org", "sam", "x", display_name="Sam")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    vi._speaker_cohort[:] = COHORT
    vl._recent.clear()
    yield
    vi._speaker_cohort.clear()
    vl._recent.clear()


PCM = b"\x01\x00" * 16000          # one second


# ── whose voice: only a clear, ACTIVE match ──────────────────────────────────────────────────

def test_a_clear_match_of_an_active_print_is_theirs():
    prints = {"alex": print_of(ALEX), "sam": print_of(SAM)}
    assert vl.recognised(prints, who_for("alex", prints["alex"].centre)) == "alex"


def test_a_print_still_learning_keeps_nothing():
    prints = {"alex": print_of(ALEX, active=False)}
    assert vl.recognised(prints, who_for("alex", prints["alex"].centre)) is None


def test_a_borderline_match_keeps_nothing():
    prints = {"alex": print_of(ALEX)}
    e = prints["alex"].centre
    s = prints["alex"].score(e, vp.SPEAKER)
    prints["alex"].speaker_threshold = s - vp.LEARN_MARGIN + 0.02      # above the strictness, short of the margin
    assert vl.recognised(prints, who_for("alex", e)) is None
    prints["alex"].speaker_threshold = s - vp.LEARN_MARGIN - 0.01
    assert vl.recognised(prints, who_for("alex", e)) == "alex"


def test_a_close_second_person_keeps_nothing():
    twin = print_of(ALEX)                                   # a second print of nearly the same voice
    prints = {"alex": print_of(ALEX), "sam": twin}
    e = prints["alex"].centre
    prints["alex"].speaker_threshold = 0.5
    assert prints["alex"].score(e, vp.SPEAKER) - twin.score(e, vp.SPEAKER) < vp.APART
    assert vl.recognised(prints, who_for("alex", e)) is None


def test_unknown_unsure_or_short_keeps_nothing():
    prints = {"alex": print_of(ALEX)}
    e = prints["alex"].centre
    assert vl.recognised(prints, None) is None
    assert vl.recognised(prints, vi.Who(vp.UNSURE, None, heard={"embedding": e, "speech": 3})) is None
    assert vl.recognised(prints, vi.Who(vp.OTHER, None, heard={"embedding": e, "speech": 3})) is None
    assert vl.recognised(prints, who_for("alex", e, speech=1.0)) is None


# ── keeping, opt-in, retention ───────────────────────────────────────────────────────────────

def test_nothing_is_kept_for_someone_who_did_not_opt_in(env):
    assert vl.add_clip("alex", PCM, {"heard": "lights off"}, env) is None
    assert vl.clips("alex", env) == []
    vl.set_opt_in("alex", True, env)
    got = vl.add_clip("alex", PCM, {"heard": "lights off", "agent": "home", "wake": "name"}, env)
    assert got and vl.clips("alex", env)[0]["heard"] == "lights off" and vl.clips("alex", env)[0]["seconds"] == 1.0
    folder = vl.root(env) / "clips" / "alex"
    assert stat.S_IMODE(os.stat(folder).st_mode) == 0o700
    for f in folder.iterdir():
        assert stat.S_IMODE(os.stat(f).st_mode) == 0o600
    assert vl.audio("alex", got["id"], env)[:4] == b"RIFF"
    assert vl.audio("sam", got["id"], env) is None                  # another person's clip is not found


def test_old_clips_go_after_ninety_days_and_caps_keep_corrected_ones(env, monkeypatch):
    vl.set_opt_in("alex", True, env)
    now = time.time()
    old = vl.add_clip("alex", PCM, {"heard": "old"}, env, now=now - 91 * 86400)
    vl.add_clip("alex", PCM, {"heard": "new"}, env, now=now)
    assert [c["heard"] for c in vl.clips("alex", env)] == ["new"]
    assert not (vl.root(env) / "clips" / "alex" / f"{old['id']}.wav").exists()

    monkeypatch.setattr(vl, "MAX_CLIPS", 3)
    first = vl.add_clip("alex", PCM, {"heard": "first"}, env, now=now + 1)
    vl.correct("alex", first["id"], "the first", env)
    for i in range(3):
        vl.add_clip("alex", PCM, {"heard": f"more {i}"}, env, now=now + 2 + i)
    kept = [c["heard"] for c in vl.clips("alex", env)]
    assert len(kept) == 3 and "first" in kept and "new" not in kept   # the corrected one outlives older plain ones

    monkeypatch.setattr(vl, "MAX_BYTES", 2 * len(vl.to_wav(PCM)))
    vl.add_clip("alex", PCM, {"heard": "last"}, env, now=now + 10)
    assert len(vl.clips("alex", env)) == 2
    assert len(list((vl.root(env) / "clips" / "alex").glob("*.wav"))) == 2


def test_delete_one_and_all(env):
    vl.set_opt_in("alex", True, env)
    a = vl.add_clip("alex", PCM, {"heard": "a"}, env)
    vl.add_clip("alex", PCM, {"heard": "b"}, env)
    assert vl.delete("alex", a["id"], env) and not vl.delete("alex", a["id"], env)
    assert vl.delete_all("alex", env) == 1 and vl.clips("alex", env) == []
    assert list((vl.root(env) / "clips" / "alex").iterdir()) == []


def test_a_turn_is_kept_only_for_an_opted_in_clearly_recognised_person(db, monkeypatch):
    prints = {"alex": print_of(ALEX), "sam": print_of(SAM)}
    for u, p in prints.items():
        auth_db.set_voice_print(u, p.to_json())
    fetched = []

    async def fetch(row_id):
        fetched.append(row_id)
        return PCM

    async def run(who, device="pe1"):
        app = {"voice_learn_fetch": fetch}
        vl.note_turn(app, device=device, text="kitchen lights off", agent="home", who=who, wake="name", outcome="ok")
        await asyncio.gather(*list(vl._TASKS))

    asyncio.run(run(who_for("alex", prints["alex"].centre)))
    assert vl.clips("alex") == [] and fetched == []                 # not opted in: not even fetched
    vl.set_opt_in("alex", True)
    asyncio.run(run(vi.Who(vp.UNSURE, None, heard={"id": 2, "embedding": prints["alex"].centre, "speech": 3}), "pe2"))
    assert vl.clips("alex") == [] and fetched == []                 # not recognised: never kept
    asyncio.run(run(who_for("sam", prints["sam"].centre), "pe3"))
    assert vl.clips("sam") == [] and vl.clips("alex") == []         # recognised, but Sam did not opt in
    asyncio.run(run(who_for("alex", prints["alex"].centre), "pe4"))
    got = vl.clips("alex")
    assert len(got) == 1 and got[0]["heard"] == "kitchen lights off" and got[0]["wake"] == "name"
    assert vl.weeks()[vl.week()]["kept"] == 1 and vl.weeks()[vl.week()]["turns"] == 4


# ── mistakes ─────────────────────────────────────────────────────────────────────────────────

def test_said_again_and_asked_again():
    assert vl.said_again("turn on the kitchen lights", "turn on the kitchen light")
    assert vl.said_again("call zoey", "no, I said call Zoé")
    assert not vl.said_again("what's the weather", "thanks")
    assert not vl.said_again("what's the weather", "add milk to the list")
    assert vl.asked_again("Did you mean the lounge?") and vl.asked_again("Sorry, I didn't catch that.")
    assert not vl.asked_again("The lounge lights are off.")


def test_a_repeat_or_undo_marks_the_turn_before_and_did_you_mean_marks_this_one(db):
    vl.set_opt_in("alex", True)
    c = vl.add_clip("alex", PCM, {"heard": "turn of the kitchen"})
    t0 = time.time()
    if vl.week(t0) != vl.week(t0 + 400):          # minutes before the week changes: start early enough that
        t0 -= 600                                  # every turn below falls in one week (failed Sunday 23:5x, 6 Dec)
    prev = vl.note_turn({}, device="pe1", text="turn of the kitchen", agent="home", now=t0)
    prev["user"], prev["clip"] = "alex", c["id"]
    vl.note_turn({}, device="pe1", text="turn off the kitchen", agent="home", now=t0 + 5)
    assert vl.clips("alex")[0]["signals"] == ["repeated"] and vl.clips("alex")[0]["misheard"]
    late = vl.note_turn({}, device="pe1", text="what's on today", agent="home", now=t0 + 100)
    vl.note_turn({}, device="pe1", text="what's on today", agent="home", now=t0 + 130)
    assert not late["misheard"]                                      # too late to count as a repeat
    q = vl.note_turn({}, device="pe2", text="lights in the loo", agent="home", outcome="ok",
                     answer="Did you mean the lounge?", now=t0 + 200)
    assert q["misheard"] and "asked" in q["signals"]
    fast = vl.note_turn({}, device="pe3", text="bedroom off", agent="home", now=t0 + 300)
    vl.note_turn({}, device="pe3", text="no, the lounge", agent="home", intent="undo", now=t0 + 360)
    assert "undo" in fast["signals"]
    assert vl.weeks()[vl.week(t0)]["misheard"] == 3


def test_a_correction_is_the_gold_label_and_repeated_mishearings_become_household_words(env):
    assert vl.mishearings("call zoey now", "call Zoé now") == [("Zoé", "zoey")]
    assert vl.mishearings("lights off", "lights off") == []
    assert vl.learn_words("call zoey", "call Zoé", env) == []              # once is not enough
    assert vl.learn_words("ring zoey back", "ring Zoé back", env) == ["Zoé"]
    words = hw.load(hw.path(env))
    assert words == [{"word": "Zoé", "heard_as": ["zoey"]}]
    p = [x for x in vl.proposals(env) if x["added"]]
    assert len(p) == 1
    assert vl.remove_proposal(p[0]["key"], env) and hw.load(hw.path(env)) == []
    vl.learn_words("call zoey", "call Zoé", env)
    assert hw.load(hw.path(env)) == []                                    # removed: never proposed again


def test_removing_a_learned_word_keeps_what_the_admin_typed(env):
    # 7 Dec review: the word was in Settings › Household words already: nothing learned, so nothing to take back
    hw.save(hw.path(env), [{"word": "Zoé", "heard_as": ["zoey"]}])
    vl.learn_words("call zoey", "call Zoé", env)
    assert vl.learn_words("ring zoey back", "ring Zoé back", env) == []
    assert [x for x in vl.proposals(env) if x["added"]] == []
    hw.save(hw.path(env), [{"word": "Zoé", "heard_as": ["Zoë"]}])
    vl.learn_words("call zoey", "call Zoé", env)                              # appended to the admin's word
    (p,) = [x for x in vl.proposals(env) if x["added"]]
    assert vl.remove_proposal(p["key"], env) and hw.load(hw.path(env)) == [{"word": "Zoé", "heard_as": ["Zoë"]}]


def test_learned_words_are_capped(env, monkeypatch):
    monkeypatch.setattr(vl, "MAX_PROPOSALS", 1)
    for _ in range(2):
        vl.learn_words("hi zoey", "hi Zoé", env)
        vl.learn_words("hi wren", "hi Quill", env)
    assert [e["word"] for e in hw.load(hw.path(env))] == ["Zoé"]


# ── wake words ───────────────────────────────────────────────────────────────────────────────

def test_wake_events_are_numbers_only_capped_and_owner_only(tmp_path, monkeypatch):
    path = str(tmp_path / "events.json")
    monkeypatch.setattr(wake, "KEEP_EVENTS", 3)
    for i in range(5):
        wake.note_event(path, {"kind": "maybe", "id": "hey_finn", "loud": -40.0}, now=1000.0 + i)
    rows = wake.read_json(path)["events"]
    assert len(rows) == 3 and set(rows[0]) == {"kind", "id", "loud", "at"}
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    wake.note_event(path, {"kind": "maybe", "id": "x"}, now=1000.0 + wake.EVENTS_S + 10)
    assert len(wake.read_json(path)["events"]) == 1                      # a month on, the old ones are gone


def _ev(kind, day, pid="hey_finn"):
    return {"kind": kind, "id": pid, "at": 1_750_000_000 + day * 86400}


def test_tuning_never_moves_on_one_event_nor_on_one_day():
    assert wt.decide(0.10, False, {}, [_ev("retry", 0)], []) is None
    assert wt.decide(0.10, False, {}, [_ev("retry", 0)] * 5, []) is None              # one day only
    step = wt.decide(0.10, False, {}, [_ev("retry", 0), _ev("words", 1), _ev("recheck", 1)], [])
    assert step == {"threshold": 0.08, "boost": wake.BOOST, "why": "missed"}
    assert wt.decide(0.10, False, {}, [_ev("retry", 0), _ev("words", 1), _ev("recheck", 1)], [_ev("false", 1)] * 2) is None


def test_tuning_stays_within_hard_bounds():
    misses = [_ev("retry", d) for d in range(6)]
    cur = {}
    for _ in range(30):
        step = wt.decide(0.10, False, cur, misses, [])
        if step is None:
            break
        cur = step
    low, high, bmin, bmax = wt.bounds(0.10, False)
    assert cur["threshold"] == low >= wake.LENIENT_THRESHOLD + 0.02 and cur["boost"] == bmax < wake.LENIENT_BOOST
    bare = {}
    for _ in range(30):
        step = wt.decide(0.25, True, bare, misses, [])
        if step is None:
            break
        bare = step
    assert bare["threshold"] >= wt.BARE_FLOOR and bare["threshold"] >= 0.25 - wt.MAX_DROP - 1e-9
    falses = [_ev("false", d) for d in range(6)]
    for _ in range(30):
        step = wt.decide(0.10, False, cur, [], falses)
        if step is None:
            break
        cur = step
    assert cur["boost"] == wake.BOOST and cur["threshold"] == high <= wake.MAX_THRESHOLD


def test_tune_takes_one_step_a_day_and_apply_clamps_an_edited_file(env):
    folder = wt._dir(env)
    folder.mkdir(parents=True)
    phrases = [{"phrase": "Hey Finn", "agent": "finn", "threshold": 0.10}]
    now = 1_750_000_000 + 10 * 86400
    for d in range(3):
        wt.record("words", "hey_finn", env, now=now - d * 86400 - 60)
    steps = wt.tune(phrases, env, now=now)
    assert [s["threshold"] for s in steps] == [0.08]
    assert wt.tune(phrases, env, now=now + 3600) == []                    # once a day at most, and the evidence is used up
    assert wt.apply(phrases, env)[0]["threshold"] == 0.08
    import json
    (folder / wt.TUNING_FILE).write_text(json.dumps({"phrases": {"hey_finn": {"threshold": 0.001, "boost": 9}}}))
    got = wt.apply(phrases, env)[0]
    assert got["threshold"] == wt.bounds(0.10, False)[0] and got["boost"] == wt.MAX_BOOST
    st = wt.status(phrases, env, now=now)[0]
    assert st["misses"] == 3 and st["lowest"] == wt.bounds(0.10, False)[0] and st["threshold"] == st["lowest"]


def test_wake_misses_seen_in_the_words_and_false_wakes(env):
    wt._dir(env).mkdir(parents=True)
    phrases = [{"phrase": "Hey Finn", "agent": "finn", "threshold": 0.1}, {"phrase": "Hey Home", "agent": "household", "threshold": 0.1}]
    assert vl.wake_signals("Hey Finn, what's on today?", phrases, None, False, env=env) == [("words", "hey_finn")]
    assert vl.wake_signals("Hey Finn, what's on today?", phrases, None, True, env=env) == []        # a follow-up
    assert vl.wake_signals("Hey Finn what's on", phrases, {"id": "hey_home", "agent": "household"}, False, env=env) \
        == [("words", "hey_finn")]
    assert vl.wake_signals("Hey Finn what's on", phrases, {"id": "hey_finn", "agent": "finn"}, False, env=env) == []
    assert vl.wake_signals("what's on, finn", phrases, None, False, env=env) == []                  # not at the start
    assert vl.wake_signals("[nothing heard]", [], {"id": "hey_home", "agent": "household"}, False, env=env) == [("false", "hey_home")]
    assert vl.wake_signals("I'm not talking to you", phrases, {"id": "hey_home", "agent": "household"}, False, env=env) \
        == [("false", "hey_home")]
    assert wt.misses_since(0, env) == {"hey_finn": 2}


# ── the speech-to-text container holds audio only while asked, once, briefly ────────────────

def test_the_container_holds_speech_only_while_someone_opted_in():
    h = stt.Heard()
    rid = h.add("lights off", None, {}, audio=PCM)
    assert h.take_audio(rid) is None                                       # nobody opted in: never held
    h.set_keep(True)
    rid = h.add("lights off", None, {}, audio=PCM)
    assert all("audio" not in r and "pcm" not in r for r in h.find())      # never in /heard
    assert h.take_audio(rid) == PCM and h.take_audio(rid) is None          # handed over once
    rid = h.add("lights on", None, {}, audio=PCM, now=time.time() - stt.AUDIO_KEEP_S - 1)
    assert h.take_audio(rid) is None                                       # two minutes on, gone
    rid = h.add("lights on", None, {}, audio=PCM)
    h.set_keep(False)
    assert h.take_audio(rid) is None                                       # switched off: dropped at once


# ── the API: only your own clips; an admin sees the wake words ───────────────────────────────

def api(steps, monkeypatch, user="alex", role="user"):
    from gateway import dashboard_api as d
    monkeypatch.setattr(d, "_user", lambda r: {"id": user, "username": user, "display_name": user, "role": role})

    async def run():
        app = web.Application()
        app.router.add_get("/v", vl.handle_get)
        app.router.add_put("/v", vl.handle_put)
        app.router.add_delete("/v/clips", vl.handle_delete_all)
        app.router.add_get("/v/clips/{id}/audio", vl.handle_audio)
        app.router.add_patch("/v/clips/{id}", vl.handle_patch)
        app.router.add_delete("/v/clips/{id}", vl.handle_delete)
        app.router.add_post("/v/clips/{id}/not-me", vl.handle_not_me)
        app.router.add_delete("/v/words/{key}", vl.handle_remove_proposal)
        app.router.add_get("/v/wake", vl.handle_wake)
        app.router.add_post("/v/wake/reset", vl.handle_wake_reset)
        async with TestClient(TestServer(app)) as c:
            return await steps(c)
    return asyncio.run(run())


def test_each_person_sees_plays_and_changes_only_their_own_clips(db, monkeypatch):
    vl.set_opt_in("alex", True)
    mine = vl.add_clip("alex", PCM, {"heard": "call zoey"})

    async def as_sam(c):
        got = await (await c.get("/v")).json()
        return got, (await c.get(f"/v/clips/{mine['id']}/audio")).status, \
            (await c.patch(f"/v/clips/{mine['id']}", json={"said": "x"})).status, \
            (await c.delete(f"/v/clips/{mine['id']}")).status, (await c.post(f"/v/clips/{mine['id']}/not-me")).status
    got, play, fix, gone, notme = api(as_sam, monkeypatch, user="sam")
    assert got["on"] is False and got["clips"] == [] and (play, fix, gone, notme) == (404, 404, 404, 404)
    assert len(vl.clips("alex")) == 1

    async def as_alex(c):
        got = await (await c.get("/v")).json()
        audio = await c.get(f"/v/clips/{mine['id']}/audio")
        body = await audio.read()
        fixed = await (await c.patch(f"/v/clips/{mine['id']}", json={"said": "call Zoé"})).json()
        bad = await c.get("/v/clips/..%2Fsam/audio")
        return got, audio.status, audio.headers["Content-Type"], body[:4], fixed, bad.status
    got, status, ctype, riff, fixed, bad = api(as_alex, monkeypatch)
    assert got["on"] is True and [c["heard"] for c in got["clips"]] == ["call zoey"]
    assert status == 200 and ctype == "audio/wav" and riff == b"RIFF" and bad == 404
    assert fixed["clip"]["said"] == "call Zoé" and fixed["clip"]["misheard"]


def test_learned_words_are_only_for_their_household(db, monkeypatch):
    # 7 Dec review: everyone's learned words were shown, and anyone could take one out of another household's list
    from gateway import household_words_api as hwa

    def household_for(app, user, asked=""):
        mine = {"alex": "north", "sam": "south"}[user["username"]]
        if asked and asked != mine:
            raise hwa.NoHousehold("That is not your household's list.")
        return {"id": mine, "name": "", "choices": [], "several": True}
    monkeypatch.setattr(hwa, "household_for", household_for)
    monkeypatch.setattr(hwa, "_env_of", lambda app: os.environ)
    for _ in range(2):
        vl.learn_words("call zoey", "call Zoé", household="north")
    (key,) = [p["key"] for p in vl.proposals() if p["added"]]

    async def steps(c):
        got = await (await c.get("/v")).json()
        return got["proposals"], (await c.delete(f"/v/words/{key}")).status
    assert api(steps, monkeypatch, user="sam") == ([], 404)
    assert hw.load(hw.path(None, "north")) == [{"word": "Zoé", "heard_as": ["zoey"]}]
    seen, status = api(steps, monkeypatch, user="alex")
    assert [p["word"] for p in seen] == ["Zoé"] and status == 200 and hw.load(hw.path(None, "north")) == []


def test_switching_off_can_delete_what_is_kept(db, monkeypatch):
    vl.set_opt_in("alex", True)
    vl.add_clip("alex", PCM, {"heard": "a"})

    async def steps(c):
        bad = await c.put("/v", json={"on": "yes"})
        off = await (await c.put("/v", json={"on": False, "delete": True})).json()
        return bad.status, off
    bad, off = api(steps, monkeypatch)
    assert bad == 400 and off == {"on": False, "deleted": 1} and vl.clips("alex") == [] and not vl.opted_in("alex")


def test_not_me_deletes_the_clip_and_tells_the_voice_print(db, monkeypatch):
    p = print_of(ALEX)
    row = {"id": 4, "at": time.time(), "embedding": p.centre, "speech": 2.5, "snr": 20}
    key = vi.hkey(row)
    p.add_speaker(p.centre, row, "name", heard=key)
    auth_db.set_voice_print("alex", p.to_json())
    before = vp.Profile.from_json(auth_db.get_voice_prints()["alex"])
    vl.set_opt_in("alex", True)
    c = vl.add_clip("alex", PCM, {"heard": "x", "hkey": key, "score": 0.91})

    async def steps(cl):
        r = await cl.post(f"/v/clips/{c['id']}/not-me")
        return r.status, await r.json()
    status, body = api(steps, monkeypatch)
    after = vp.Profile.from_json(auth_db.get_voice_prints()["alex"])
    assert status == 200 and body["ok"] and vl.clips("alex") == []
    assert before.has_heard(key) and not after.has_heard(key)              # what it added is taken out
    assert 0.91 in after.impostors                                         # and it counts as a voice taken for Alex
    assert after.threshold_for(vp.SPEAKER) >= 0.91 + 0.03 - 1e-9 or after.threshold_for(vp.SPEAKER) == vp.CEILING


def test_everyone_sees_the_wake_words_but_only_an_admin_their_tuning(db, monkeypatch):
    rows = [{"phrase": "Hey Quill", "agent": "quill", "threshold": 0.1}, {"phrase": "Quill", "agent": "quill", "threshold": 0.25}]
    monkeypatch.setattr(vl, "_wake_phrases", lambda app: rows)

    async def steps(c):
        r = await c.get("/v/wake")
        return r.status, await r.json(), (await c.post("/v/wake/reset")).status
    status, body, reset = api(steps, monkeypatch)
    assert status == 200 and reset == 403
    assert body == {"admin": False, "phrases": [{"phrase": "Hey Quill", "agent": "quill"}, {"phrase": "Quill", "agent": "quill"}]}

    async def admin(c):
        r = await c.get("/v/wake")
        return r.status, await r.json()
    status, body = api(admin, monkeypatch, role="admin")
    assert status == 200 and body["admin"] is True and [p["phrase"] for p in body["phrases"]] == ["Hey Quill", "Quill"]
    assert all("threshold" in p and "lowest" in p for p in body["phrases"])


def test_metrics_say_how_the_speaker_is_doing(env):
    vl.count("turns", env, n=10)
    vl.count("misheard", env, n=2)
    vl.set_opt_in("alex", True, env)
    vl.add_clip("alex", PCM, {"heard": "a"}, env)
    text = vl.render(env)
    assert "logos_voice_misheard_ratio 0.2000" in text and "logos_voice_clips_kept 1" in text
    assert vl.doing(env, "alex")["rate"] == 0.2


def test_the_containers_http_door_needs_its_token_for_learn_and_clip():
    import json
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer
    h = stt.Heard()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), stt.make_http("tok", h, lambda p: {}, lambda *a: []))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def call(method, path, body=None, token="tok"):
        req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
    try:
        assert call("POST", "/learn", {"keep": True}, token="wrong")[0] == 401 and not h.keep_audio
        assert call("POST", "/learn", {"keep": True}) == (200, b'{"keep": true}') and h.keep_audio
        rid = h.add("lights off", None, {}, audio=PCM)
        assert call("GET", f"/clip?id={rid}", token="wrong")[0] == 401
        assert call("GET", f"/clip?id={rid}") == (200, PCM)
        assert call("GET", f"/clip?id={rid}")[0] == 404
    finally:
        srv.shutdown()
